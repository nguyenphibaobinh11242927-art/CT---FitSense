"""Live Workout AI Session and FSM Rep Counter Router."""

import base64
import json
import logging
import os
import re
import tempfile
import unicodedata
import uuid
from pathlib import Path
from threading import Lock, RLock
from time import monotonic, time as wall_time
from typing import Any
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from backend.schemas import (
    FSMRepRequest,
    SessionActivityRequest,
    SessionFinishRequest,
    SessionPauseRequest,
    SessionStartRequest,
    SessionSwitchExerciseRequest,
)
from backend.routers.exercises import get_catalog
from src.exercise_library import MUSCLES, resolve_exercise
from src.fsm_rep_counter import RepCounterFSM
from src.session_view import DEFAULT_SESSION_EXERCISES
from src.squat_correction import SquatCorrection

logger = logging.getLogger("fitsense.session")
router = APIRouter(prefix="/api/session", tags=["Workout Session"])

ACTIVE_SESSIONS: dict[str, dict[str, Any]] = {}
ACTIVE_SESSIONS_FILE = Path(__file__).resolve().parents[2] / "data" / "private" / "active_sessions.json"
_ACTIVE_SESSIONS_STORE_LOCK = RLock()
_PERSISTED_SESSION_SEQ: dict[str, int] = {}
ACTIVE_IDLE_TIMEOUT_SECONDS = 120.0
_MAX_ACTIVE_SESSIONS = 256
_FINISHED_SESSION_TTL_SECONDS = 3600.0

MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "pose_landmarker_lite.task"
_CACHED_MODEL_B64 = None

_ELBOW_EXERCISE_RE = re.compile(
    r"push_?up|dip|pull|row|chin|arm|chest|press|hit_?dat|chong_?day|tricep|bicep|curl|"
    r"(?:w_?|lateral_?|front_?|arm_?)raise|shoulder_?tap|"
    r"gap_?tay|tay_?truoc|tay_?sau|ta_?don|ta_?tay|dumbbell|hammer|keo_?day|day_?nguc|nhun_?tay",
    re.IGNORECASE,
)
_LOWER_BODY_OVERRIDE_RE = re.compile(r"calf_?raises?|nhon_?bap_?chan", re.IGNORECASE)


def _normalize_exercise_label(text: str | None) -> str:
    raw = str(text or "").strip().lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[\s\-]+", "_", stripped)


def _uses_elbow_angle(exercise_id: str | None, exercise_name: str | None = None) -> bool:
    combined = f"{_normalize_exercise_label(exercise_id)} {_normalize_exercise_label(exercise_name)}"
    if _LOWER_BODY_OVERRIDE_RE.search(combined):
        return False
    return bool(_ELBOW_EXERCISE_RE.search(combined))


def _create_fsm_for_exercise(exercise_id: str | None, exercise_name: str | None = None) -> RepCounterFSM:
    if _uses_elbow_angle(exercise_id, exercise_name):
        return RepCounterFSM(
            up_thresh=140.0,
            going_down_thresh=133.0,
            going_up_thresh=118.0,
            down_thresh=110.0,
        )
    return RepCounterFSM(
        up_thresh=152.0,
        going_down_thresh=146.0,
        going_up_thresh=105.0,
        down_thresh=92.0,
    )


@router.get("/model")
def get_session_model():
    global _CACHED_MODEL_B64
    if _CACHED_MODEL_B64 is None:
        if MODEL_PATH.exists():
            _CACHED_MODEL_B64 = base64.b64encode(MODEL_PATH.read_bytes()).decode("ascii")
        else:
            raise HTTPException(status_code=404, detail="Model file not found")
    return {"model": _CACHED_MODEL_B64}


@router.get("/default-exercises")
def get_default_exercises():
    """Trả về danh mục bài tập mặc định cho buổi tập khi chưa có giáo án tuần (SCRUM-19)."""
    normalized = []
    id_map = {
        "Squat Thể dục (Bodyweight)": "squat",
        "Chống đẩy (Push-up)": "push_up",
        "Plank Tĩnh (Core Plank)": "plank",
    }
    for ex in DEFAULT_SESSION_EXERCISES:
        item = dict(ex)
        item["id"] = ex.get("id") or id_map.get(ex.get("name"), "squat")
        normalized.append(item)
    return {"exercises": normalized}


def _prune_stale_sessions(now: float | None = None) -> None:
    now = monotonic() if now is None else now
    expired_ids = [
        sid for sid, sess in ACTIVE_SESSIONS.items()
        if sess.get("status") in ("completed", "abandoned")
        and (now - sess.get("finished_at", sess.get("created_at", now))) > _FINISHED_SESSION_TTL_SECONDS
    ]
    for sid in expired_ids:
        ACTIVE_SESSIONS.pop(sid, None)
    if len(ACTIVE_SESSIONS) > _MAX_ACTIVE_SESSIONS:
        finished = [sid for sid, sess in ACTIVE_SESSIONS.items() if sess.get("status") in ("completed", "abandoned")]
        for sid in finished:
            if len(ACTIVE_SESSIONS) <= _MAX_ACTIVE_SESSIONS:
                break
            ACTIVE_SESSIONS.pop(sid, None)
    while len(ACTIVE_SESSIONS) > _MAX_ACTIVE_SESSIONS:
        oldest_sid = next(iter(ACTIVE_SESSIONS))
        ACTIVE_SESSIONS.pop(oldest_sid, None)


def _require_session_access(session: dict, request: Request | None) -> None:
    owner_email = session.get("owner_email")
    if not owner_email or request is None:
        return
    from backend.routers.auth import resolve_request_user_email

    caller = resolve_request_user_email(request)
    if caller != owner_email:
        raise HTTPException(status_code=403, detail="Không có quyền truy cập phiên tập này.")


@router.post("/start")
def start_session(payload: SessionStartRequest, request: Request = None):
    from backend.routers.auth import resolve_request_user_email

    owner_email = resolve_request_user_email(request)
    _prune_stale_sessions()
    catalog = get_catalog()
    exercise = next((ex for ex in catalog if ex["id"] == payload.exercise_id), None) or resolve_exercise(
        payload.exercise_id, catalog
    )
    ex_name = payload.exercise_name or (exercise["name"] if exercise else payload.exercise_id)

    session_id = str(uuid.uuid4())
    exercise_index = payload.exercise_index
    current_set = payload.current_set or 1
    total_sets = payload.total_sets or 3
    if not 1 <= current_set <= total_sets:
        raise HTTPException(status_code=422, detail="Hiệp tập không hợp lệ.")

    planned_targets = {
        index: _positive_int(exercise.get("sets"), 3) * _positive_int(exercise.get("reps"), payload.target_reps)
        for index, exercise in enumerate(payload.exercise_list or [])
    }
    planned_targets[exercise_index] = payload.target_reps * total_sets
    session = ACTIVE_SESSIONS[session_id] = {
        "session_id": session_id,
        "owner_email": owner_email,
        "created_at": monotonic(),
        "created_epoch": wall_time(),
        "exercise_id": payload.exercise_id,
        "exercise_name": ex_name,
        "exercise_list": list(payload.exercise_list or []),
        "target_reps": payload.target_reps,
        "current_set": current_set,
        "total_sets": total_sets,
        "exercise_index": exercise_index,
        "planned_targets": planned_targets,
        "mode": payload.mode,
        "day": payload.day,
        "status": "active",
        "user_paused": False,
        "last_frame_id": 0,
        "active_seconds": 0.0,
        "last_activity_at": None,
        "activity_angle": None,
        "set_reps": {},
        "lock": Lock(),
        "fsm": _create_fsm_for_exercise(payload.exercise_id, ex_name),
        "correction": SquatCorrection() if payload.exercise_id == "squat" else None,
        "_last_persisted_at": monotonic(),
        "_persist_seq": 0,
    }
    _persist_session_snapshot(session)
    return {
        "success": True,
        **_summary(session),
        "exercise_name": ex_name,
        "total_sets": total_sets,
        "message": f"Đã khởi động buổi tập {ex_name}!",
    }


def _positive_int(value, default: int) -> int:
    match = re.match(r"\s*[0-9]+", str(value))
    return max(1, int(match.group())) if match else default


def _serialize_session(session: dict[str, Any]) -> dict[str, Any]:
    active_sec = _get_active_seconds(session)
    serialized: dict[str, Any] = {
        "session_id": session["session_id"],
        "owner_email": session.get("owner_email"),
        "created_epoch": float(session.get("created_epoch") or wall_time()),
        "finished_epoch": session.get("finished_epoch"),
        "exercise_id": session["exercise_id"],
        "exercise_name": session["exercise_name"],
        "exercise_list": list(session.get("exercise_list") or []),
        "target_reps": int(session["target_reps"]),
        "current_set": int(session["current_set"]),
        "total_sets": int(session["total_sets"]),
        "exercise_index": int(session["exercise_index"]),
        "planned_targets": {str(k): int(v) for k, v in (session.get("planned_targets") or {}).items()},
        "mode": session["mode"],
        "day": session.get("day"),
        "status": session["status"],
        "user_paused": bool(session.get("user_paused")),
        "last_frame_id": int(session.get("last_frame_id") or 0),
        "active_seconds": float(active_sec),
        "fsm_rep_count": int(session["fsm"].rep_count),
        "persist_seq": int(session.get("_persist_seq") or 0),
        "set_reps": [
            [int(idx), str(ex_id), int(set_num), int(reps)]
            for (idx, ex_id, set_num), reps in (session.get("set_reps") or {}).items()
        ],
    }
    if "result" in session:
        serialized["result"] = session["result"]
    return serialized


def _deserialize_session(raw: dict[str, Any]) -> dict[str, Any]:
    ex_id = str(raw["exercise_id"])
    ex_name = str(raw.get("exercise_name") or ex_id)
    fsm = _create_fsm_for_exercise(ex_id, ex_name)
    fsm.rep_count = int(raw.get("fsm_rep_count") or 0)
    planned_targets: dict[int, int] = {}
    for k, v in (raw.get("planned_targets") or {}).items():
        try:
            planned_targets[int(k)] = int(v)
        except (TypeError, ValueError):
            continue
    set_reps: dict[tuple[int, str, int], int] = {}
    for item in raw.get("set_reps") or []:
        if isinstance(item, list) and len(item) == 4:
            set_reps[(int(item[0]), str(item[1]), int(item[2]))] = int(item[3])
    restored: dict[str, Any] = {
        "session_id": str(raw["session_id"]),
        "owner_email": raw.get("owner_email"),
        "created_at": monotonic(),
        "created_epoch": float(raw.get("created_epoch") or wall_time()),
        "exercise_id": ex_id,
        "exercise_name": str(raw.get("exercise_name") or ex_id),
        "exercise_list": list(raw.get("exercise_list") or []),
        "target_reps": int(raw.get("target_reps") or 10),
        "current_set": int(raw.get("current_set") or 1),
        "total_sets": int(raw.get("total_sets") or 3),
        "exercise_index": int(raw.get("exercise_index") or 0),
        "planned_targets": planned_targets,
        "mode": str(raw.get("mode") or "ai"),
        "day": raw.get("day"),
        "status": str(raw.get("status") or "paused"),
        "user_paused": bool(raw.get("user_paused")),
        "last_frame_id": int(raw.get("last_frame_id") or 0),
        "active_seconds": float(raw.get("active_seconds") or 0.0),
        "last_activity_at": None,
        "activity_angle": None,
        "set_reps": set_reps,
        "lock": Lock(),
        "fsm": fsm,
        "correction": SquatCorrection() if ex_id == "squat" else None,
        "_last_persisted_at": monotonic(),
        "_persist_seq": int(raw.get("persist_seq") or 0),
    }
    if raw.get("finished_epoch") is not None:
        restored["finished_epoch"] = float(raw["finished_epoch"])
        restored["finished_at"] = monotonic()
    if "result" in raw:
        restored["result"] = raw["result"]
    return restored


def _read_sessions_store() -> dict[str, dict[str, Any]]:
    if not ACTIVE_SESSIONS_FILE.exists():
        return {}
    try:
        data = json.loads(ACTIVE_SESSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    now_epoch = wall_time()
    out: dict[str, dict[str, Any]] = {}
    for sid, rec in data.items():
        if not isinstance(sid, str) or not isinstance(rec, dict):
            continue
        if rec.get("status") in ("completed", "abandoned"):
            finished_epoch = rec.get("finished_epoch") or rec.get("created_epoch") or now_epoch
            if (now_epoch - float(finished_epoch)) > _FINISHED_SESSION_TTL_SECONDS:
                continue
        out[sid] = rec
    return out


def _write_session_snapshot(snapshot: dict[str, Any], seq: int | None = None, *, force: bool = False) -> None:
    sid = snapshot["session_id"]
    with _ACTIVE_SESSIONS_STORE_LOCK:
        if not force and seq is not None and seq < _PERSISTED_SESSION_SEQ.get(sid, 0):
            return
        store = _read_sessions_store()
        store[sid] = snapshot
        while len(store) > _MAX_ACTIVE_SESSIONS:
            finished = [k for k, v in store.items() if v.get("status") in ("completed", "abandoned")]
            victim = finished[0] if finished else next(iter(store))
            store.pop(victim, None)
            _PERSISTED_SESSION_SEQ.pop(victim, None)
        ACTIVE_SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=ACTIVE_SESSIONS_FILE.parent, suffix=".tmp", delete=False
            ) as stream:
                tmp_path = Path(stream.name)
                json.dump(store, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_path, ACTIVE_SESSIONS_FILE)
            if seq is not None:
                _PERSISTED_SESSION_SEQ[sid] = max(_PERSISTED_SESSION_SEQ.get(sid, 0), seq)
        except OSError:
            logger.exception("Failed persisting workout session %s", sid)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)


def _persist_session_snapshot(session: dict[str, Any], *, force: bool = True) -> None:
    seq = int(session.get("_persist_seq") or 0) + 1
    session["_persist_seq"] = seq
    snapshot = _serialize_session(session)
    _write_session_snapshot(snapshot, seq, force=force)


def _load_session_from_disk(session_id: str) -> dict[str, Any] | None:
    with _ACTIVE_SESSIONS_STORE_LOCK:
        raw = _read_sessions_store().get(session_id)
        if raw is None:
            return None
        try:
            restored = _deserialize_session(raw)
        except (KeyError, TypeError, ValueError):
            logger.warning("Ignoring malformed persisted workout session %s", session_id)
            return None
        ACTIVE_SESSIONS.setdefault(session_id, restored)
        return ACTIVE_SESSIONS[session_id]


def _session(session_id: str):
    session = ACTIVE_SESSIONS.get(session_id) or _load_session_from_disk(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên tập.")
    return session


def _require_open(session: dict) -> None:
    if session["status"] in ("completed", "abandoned"):
        raise HTTPException(status_code=409, detail="Phiên tập đã kết thúc.")


def _set_key(session: dict) -> tuple[int, str, int]:
    return session["exercise_index"], session["exercise_id"], session["current_set"]


def _summary(session: dict) -> dict:
    sets = [
        {"exercise_index": index, "exercise_id": exercise, "set": number, "reps": reps}
        for (index, exercise, number), reps in session["set_reps"].items()
    ]
    return {
        "session_id": session["session_id"],
        "mode": session["mode"],
        "status": session["status"],
        "exercise_id": session["exercise_id"],
        "exercise_index": session["exercise_index"],
        "current_set": session["current_set"],
        "target_reps": session["target_reps"],
        "total_target_reps": sum(session["planned_targets"].values()),
        "state": session["fsm"].state,
        "rep_count": session["fsm"].rep_count,
        "total_reps": session["result"]["record"]["reps"] if "result" in session else sum(entry["reps"] for entry in sets),
        "sets": sets,
    }


def _reset_tracking(session: dict) -> None:
    session["fsm"].update(None)
    if session["correction"] is not None:
        session["correction"].interrupt_tracking()


def _record_active_signal(session: dict, now: float | None = None) -> None:
    now = monotonic() if now is None else now
    last_activity_at = session["last_activity_at"]
    if last_activity_at is not None:
        session["active_seconds"] += min(
            max(0.0, now - last_activity_at),
            ACTIVE_IDLE_TIMEOUT_SECONDS,
        )
    session["last_activity_at"] = now


def _close_active_window(session: dict, now: float | None = None) -> None:
    last_activity_at = session["last_activity_at"]
    if last_activity_at is not None:
        now = monotonic() if now is None else now
        session["active_seconds"] += min(
            max(0.0, now - last_activity_at),
            ACTIVE_IDLE_TIMEOUT_SECONDS,
        )
        session["last_activity_at"] = None


def _get_active_seconds(session: dict, now: float | None = None) -> float:
    active_seconds = float(session["active_seconds"])
    last_activity_at = session["last_activity_at"]
    if last_activity_at is not None and not session["user_paused"]:
        now = monotonic() if now is None else now
        active_seconds += min(
            max(0.0, now - last_activity_at),
            ACTIVE_IDLE_TIMEOUT_SECONDS,
        )
    return active_seconds


def _open_set(session: dict, *, ready: bool = False) -> None:
    session["fsm"] = _create_fsm_for_exercise(session["exercise_id"], session.get("exercise_name"))
    session["fsm"].rep_count = session["set_reps"].get(_set_key(session), 0)
    session["correction"] = SquatCorrection() if session["exercise_id"] == "squat" else None
    if ready:
        session["status"] = "active"
    else:
        _reset_tracking(session)


@router.get("/summary/{session_id}")
def session_summary(session_id: str, request: Request = None):
    session = _session(session_id)
    _require_session_access(session, request)
    with session["lock"]:
        return _summary(session)


@router.post("/pause")
def set_session_pause(payload: SessionPauseRequest, request: Request = None):
    session = _session(payload.session_id)
    _require_session_access(session, request)
    with session["lock"]:
        _require_open(session)
        if session["user_paused"] != payload.paused:
            if payload.paused:
                _close_active_window(session)
            _reset_tracking(session)
            session["user_paused"] = payload.paused
        session["status"] = "paused" if payload.paused or session["mode"] == "ai" else "active"
        _persist_session_snapshot(session)
        return _summary(session)


@router.post("/activity")
def record_manual_activity(payload: SessionActivityRequest, request: Request = None):
    session = _session(payload.session_id)
    _require_session_access(session, request)
    with session["lock"]:
        _require_open(session)
        if payload.resting is True:
            _close_active_window(session)
            _persist_session_snapshot(session)
            return {"success": True}
        if session["mode"] != "manual" or session["user_paused"]:
            raise HTTPException(status_code=409, detail="Phiên hiện không nhận thao tác tập thủ công.")
        _record_active_signal(session)
        now = monotonic()
        if (now - float(session.get("_last_persisted_at") or 0.0)) >= 5.0:
            session["_last_persisted_at"] = now
            _persist_session_snapshot(session)
        return {"success": True}


@router.post("/switch-exercise")
def switch_session_exercise(payload: SessionSwitchExerciseRequest, request: Request = None):
    if payload.current_set > payload.total_sets:
        raise HTTPException(status_code=422, detail="Hiệp tập không hợp lệ.")
    session = _session(payload.session_id)
    _require_session_access(session, request)
    catalog = get_catalog()
    exercise = next((ex for ex in catalog if ex["id"] == payload.exercise_id), None) or resolve_exercise(
        payload.exercise_id, catalog
    )
    ex_name = payload.exercise_name or (exercise["name"] if exercise else payload.exercise_id)
    with session["lock"]:
        _require_open(session)
        index = payload.exercise_index
        if index is None:
            index = session["exercise_index"] + (payload.exercise_id != session["exercise_id"])
        session.update(
            exercise_id=payload.exercise_id, exercise_name=ex_name, target_reps=payload.target_reps,
            exercise_index=index, current_set=payload.current_set, total_sets=payload.total_sets,
        )
        session["planned_targets"][index] = payload.target_reps * payload.total_sets
        _open_set(session, ready=True)
        _persist_session_snapshot(session)
        return {
            "success": True, **_summary(session), "exercise_name": ex_name, "total_sets": payload.total_sets,
        }


@router.post("/fsm-rep")
async def process_frame_angle(
    payload: FSMRepRequest,
    background_tasks: BackgroundTasks = None,
    request: Request = None,
):
    session = _session(payload.session_id)
    _require_session_access(session, request)
    snapshot = None
    persist_seq = None
    with session["lock"]:
        _require_open(session)
        if session["mode"] != "ai" or session["user_paused"]:
            raise HTTPException(status_code=409, detail="Phiên không nhận khung hình AI lúc này.")
        if payload.exercise_index is not None and payload.exercise_index != session["exercise_index"]:
            raise HTTPException(status_code=409, detail="Khung hình không thuộc bài đang tập.")
        if payload.frame_id is not None and payload.frame_id <= session["last_frame_id"]:
            raise HTTPException(status_code=409, detail="Khung hình đã được xử lý.")
        prev_set = session["current_set"]
        feedback = _process_frame(session, payload)
        if payload.frame_id is not None:
            session["last_frame_id"] = payload.frame_id
        if feedback.get("rep_incremented") or session["current_set"] != prev_set:
            persist_seq = int(session.get("_persist_seq") or 0) + 1
            session["_persist_seq"] = persist_seq
            snapshot = _serialize_session(session)
    if snapshot is not None:
        if background_tasks is not None:
            background_tasks.add_task(_write_session_snapshot, snapshot, persist_seq)
        else:
            _write_session_snapshot(snapshot, persist_seq)
    return feedback


def _process_frame(session: dict, payload: FSMRepRequest):
    current_set = session["current_set"]
    if payload.current_set is not None:
        if not current_set <= payload.current_set <= session["total_sets"]:
            raise HTTPException(status_code=409, detail="Khung hình không thuộc hiệp đang tập.")
        if payload.current_set != current_set:
            session["current_set"] = payload.current_set
            _open_set(session)
    fsm: RepCounterFSM = session["fsm"]
    correction: SquatCorrection | None = session.get("correction")
    angle = None if payload.tracking_interrupted else payload.angle
    
    if angle is None:
        session["activity_angle"] = None
        if correction is not None:
            if payload.tracking_interrupted:
                correction.interrupt_tracking()
            correction.update(None, fsm)
        result = fsm.update(None)
        session["status"] = "paused"
        return {
            "rep_count": fsm.rep_count,
            "state": result["state"],
            "rep_incremented": False,
            "depth_pct": 0,
            "angle": None,
            "cue": None,
            "tracking_lost": correction is None or correction.tracking_lost,
            "status": session["status"],
        }
    
    # Clamp angle to [0, 180]
    clamped_angle = max(0.0, min(180.0, float(angle)))
    target_reps = int(session.get("target_reps") or 0)
    if target_reps > 0 and fsm.rep_count >= target_reps:
        session["status"] = "active"
        return {
            "rep_count": fsm.rep_count,
            "state": RepCounterFSM.STATE_UP,
            "rep_incremented": False,
            "set_target_reached": True,
            "angle": clamped_angle,
            "depth_pct": 0.0,
            "cue": None,
            "voice_event": None,
            "status": session["status"],
        }

    result = fsm.update(clamped_angle)
    shallow = correction is not None and correction.update(clamped_angle, fsm)
    session["status"] = "paused" if fsm.state == fsm.WAITING_FOR_UP else "active"
    previous_activity_angle = session["activity_angle"]
    if previous_activity_angle is None:
        session["activity_angle"] = clamped_angle
    if result["rep_incremented"] or (
        previous_activity_angle is not None
        and abs(clamped_angle - previous_activity_angle) >= 8.0
    ):
        session["activity_angle"] = clamped_angle
        _record_active_signal(session)
    
    # Calculate depth percentage relative to exercise FSM range (only 100% when bottom threshold is reached)
    if fsm.state == fsm.WAITING_FOR_UP:
        depth_pct = 0.0
    elif clamped_angle <= fsm.down_thresh:
        depth_pct = 100.0
    else:
        depth_pct = max(
            0.0,
            min(
                99.0,
                float(int((fsm.up_thresh - clamped_angle) / max(1.0, fsm.up_thresh - fsm.down_thresh) * 100.0)),
            ),
        )

    voice_cue = None
    voice_event = None
    if result["rep_incremented"]:
        session["set_reps"][_set_key(session)] = fsm.rep_count
        voice_cue = f"Tốt lắm! Lần {fsm.rep_count} hoàn thành!"
        voice_event = {"kind": "rep", "count": fsm.rep_count}
    elif shallow:
        voice_cue = "Hạ thấp hơn nếu thấy thoải mái."
        voice_event = {"kind": "shallow_squat"}
    elif result["state"] == "STATE_GOING_DOWN" and clamped_angle > 110:
        voice_cue = "Hạ thấp trọng tâm thêm một chút!"
    elif result["state"] == "STATE_DOWN":
        voice_cue = (
            "Độ sâu chuẩn! Đẩy thẳng tay lên!"
            if _uses_elbow_angle(session["exercise_id"], session.get("exercise_name"))
            else "Độ sâu chuẩn! Đẩy người đứng thẳng lên!"
        )
        
    return {
        "rep_count": fsm.rep_count,
        "state": result["state"],
        "rep_incremented": result["rep_incremented"],
        "set_target_reached": target_reps > 0 and fsm.rep_count >= target_reps,
        "angle": clamped_angle,
        "depth_pct": round(depth_pct, 1),
        "cue": voice_cue,
        "voice_event": voice_event,
        "status": session["status"],
    }


def _localize_primary_muscle(cat_ex: dict | None, fallback: str = "") -> str:
    if not cat_ex or not cat_ex.get("primary_muscles"):
        return fallback
    pm = cat_ex["primary_muscles"]
    if isinstance(pm, list):
        return ", ".join(MUSCLES.get(m, m) for m in pm)
    return MUSCLES.get(pm, str(pm))


def _is_timed_exercise(exercise_id: str = "", exercise_name: str = "", raw_reps: Any = "") -> bool:
    if isinstance(raw_reps, str) and re.match(r"^\s*\d+\s*(s|giây|sec)\b", raw_reps, re.IGNORECASE):
        return True
    combined = f"{exercise_id} {exercise_name}".lower()
    return bool(re.search(r"\b(?:plank|side_plank|wall_sit|hold|tĩnh)\b", combined))


def _build_session_exercises(
    session: dict,
    payload: SessionFinishRequest,
    summary: dict,
    total_reps: int,
    completion_rate: float,
    catalog: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = {ex["id"]: ex for ex in catalog if isinstance(ex, dict) and ex.get("id")}

    def _lookup_catalog(ex_id: str, ex_name: str = "") -> dict | None:
        return by_id.get(ex_id) or resolve_exercise(ex_id, catalog) or (resolve_exercise(ex_name, catalog) if ex_name else None)

    if isinstance(payload.exercises, list) and len(payload.exercises) > 0:
        normalized_all: list[dict[str, Any]] = []
        for item in payload.exercises:
            if not isinstance(item, dict):
                continue
            ex_id = str(item.get("id") or item.get("exercise_id") or session["exercise_id"]).strip() or session["exercise_id"]
            cat_ex = _lookup_catalog(ex_id, str(item.get("name") or ""))
            ex_name = str(item.get("name") or (cat_ex["name"] if cat_ex else ex_id))
            ex_reps = max(0, _positive_int(item.get("reps"), 0) if item.get("reps") not in (None, "", 0, "0") else 0)
            ex_dur = max(0, _positive_int(item.get("duration_sec"), 0) if item.get("duration_sec") not in (None, "", 0, "0") else 0)
            is_timed = bool(item.get("is_timed")) or (ex_dur > 0 and ex_reps == 0 and _is_timed_exercise(ex_id, ex_name))
            if is_timed:
                target_dur = max(1, _positive_int(item.get("target_duration_sec"), 30))
                comp = round(min(100.0, ex_dur / target_dur * 100.0), 1)
                entry: dict[str, Any] = {
                    "id": ex_id,
                    "name": ex_name,
                    "reps": 0,
                    "target_reps": 0,
                    "duration_sec": ex_dur,
                    "target_duration_sec": target_dur,
                    "is_timed": True,
                    "completion_rate": comp,
                    "primary_muscle": str(item.get("primary_muscle") or _localize_primary_muscle(cat_ex)),
                }
            else:
                target_reps = max(1, _positive_int(item.get("target_reps"), session["target_reps"]))
                comp = round(min(100.0, ex_reps / target_reps * 100.0), 1)
                entry = {
                    "id": ex_id,
                    "name": ex_name,
                    "reps": ex_reps,
                    "target_reps": target_reps,
                    "completion_rate": comp,
                    "primary_muscle": str(item.get("primary_muscle") or _localize_primary_muscle(cat_ex)),
                }
            if item.get("substitute"):
                entry["substitute"] = str(item["substitute"])
            normalized_all.append(entry)
        non_zero = [entry for entry in normalized_all if entry["reps"] > 0 or entry.get("duration_sec", 0) > 0]
        if non_zero:
            return non_zero
        if payload.duration_seconds > 0:
            return normalized_all

    sets_with_reps = [s for s in summary.get("sets", []) if (s.get("reps") or 0) > 0]
    if sets_with_reps:
        grouped: dict[tuple[int, str], int] = {}
        order: list[tuple[int, str]] = []
        for entry in sets_with_reps:
            key = (int(entry.get("exercise_index", 0)), str(entry.get("exercise_id") or session["exercise_id"]))
            if key not in grouped:
                grouped[key] = 0
                order.append(key)
            grouped[key] += int(entry.get("reps") or 0)

        ex_list = session.get("exercise_list") or []
        result_list: list[dict[str, Any]] = []
        for idx, ex_id in order:
            ex_reps = grouped[(idx, ex_id)]
            plan_item = ex_list[idx] if 0 <= idx < len(ex_list) and isinstance(ex_list[idx], dict) else {}
            cat_ex = _lookup_catalog(ex_id, str(plan_item.get("name") or ""))
            ex_name = str(plan_item.get("name") or (cat_ex["name"] if cat_ex else ex_id))
            target_reps = max(1, int(session.get("planned_targets", {}).get(idx) or ex_reps))
            item_dict: dict[str, Any] = {
                "id": ex_id,
                "name": ex_name,
                "reps": ex_reps,
                "target_reps": target_reps,
                "completion_rate": round(min(100.0, ex_reps / target_reps * 100.0), 1),
                "primary_muscle": str(plan_item.get("primary_muscle") or _localize_primary_muscle(cat_ex)),
            }
            if plan_item.get("substitute"):
                item_dict["substitute"] = str(plan_item["substitute"])
            result_list.append(item_dict)
        return result_list

    if total_reps > 0 or payload.duration_seconds > 0:
        cat_ex = _lookup_catalog(session["exercise_id"], session["exercise_name"])
        if total_reps == 0 and payload.duration_seconds > 0 and _is_timed_exercise(session["exercise_id"], session["exercise_name"]):
            target_dur = max(1, int(summary.get("total_target_reps") or session["target_reps"] or 30))
            return [{
                "id": session["exercise_id"],
                "name": session["exercise_name"],
                "reps": 0,
                "target_reps": 0,
                "duration_sec": payload.duration_seconds,
                "target_duration_sec": target_dur,
                "is_timed": True,
                "completion_rate": round(min(100.0, payload.duration_seconds / target_dur * 100.0), 1),
                "primary_muscle": _localize_primary_muscle(cat_ex),
            }]
        target_reps = max(1, int(summary.get("total_target_reps") or session["target_reps"] or 1))
        return [{
            "id": session["exercise_id"],
            "name": session["exercise_name"],
            "reps": total_reps,
            "target_reps": target_reps,
            "completion_rate": round(float(completion_rate), 1),
            "primary_muscle": _localize_primary_muscle(cat_ex),
        }]

    return []


@router.post("/finish")
def finish_session(payload: SessionFinishRequest, request: Request = None):
    from backend.routers.auth import resolve_request_user_email
    from backend.routers.progress import record_workout

    session = _session(payload.session_id)
    _require_session_access(session, request)
    resolved_email = resolve_request_user_email(request) or session.get("owner_email")
    with session["lock"]:
        if "result" in session:
            return session["result"]

        summary = _summary(session)
        reps = summary["total_reps"] if session["mode"] == "ai" else payload.completed_reps
        server_active_seconds = _get_active_seconds(session)
        effective_active_seconds = (
            min(payload.active_seconds, server_active_seconds)
            if payload.active_seconds is not None
            else server_active_seconds
        )
        catalog = get_catalog()
        completion_rate = min(100.0, reps / summary["total_target_reps"] * 100)
        session_exercises = _build_session_exercises(session, payload, summary, reps, completion_rate, catalog)
        timed_sec_done = sum(int(item.get("duration_sec") or 0) for item in session_exercises if item.get("is_timed"))
        if session["mode"] == "manual" and timed_sec_done > 0:
            completion_rate = min(100.0, (reps + timed_sec_done) / summary["total_target_reps"] * 100)
        est_calories = round(reps * 0.4 + (max(effective_active_seconds, timed_sec_done) / 60) * 4, 1)
        record = record_workout(
            exercise_id=session["exercise_id"],
            reps=reps,
            duration_sec=max(payload.duration_seconds, timed_sec_done),
            rpe=payload.rpe if payload.outcome == "completed" else None,
            notes=payload.feedback_notes or "",
            calories=est_calories,
            day=session["day"] or payload.day,
            completion_rate=completion_rate,
            status=payload.outcome,
            mode=session["mode"],
            sets=summary["sets"],
            exercises=session_exercises,
            active_seconds=effective_active_seconds,
            email=resolved_email,
            allow_current_fallback=False,
        )
        session["status"] = payload.outcome
        session["finished_at"] = monotonic()
        session["finished_epoch"] = wall_time()
        session["result"] = {
            "success": True, "calories_burned": est_calories, "record": record,
            "message": "Đã lưu buổi tập bỏ dở." if payload.outcome == "abandoned" else f"Đã ghi nhận {reps} reps!",
        }
        _persist_session_snapshot(session)
        if payload.outcome == "abandoned" and resolved_email:
            day_name = session.get("day") or payload.day
            if day_name:
                from backend import weekly_action_storage as action_storage
                from backend.routers import planner

                with action_storage.PLAN_LOCK:
                    schedule = planner.get_user_schedule(resolved_email)
                    day_entry = next((d for d in schedule if d.get("day") == day_name), None)
                    if day_entry and not day_entry.get("is_completed") and day_entry.get("workout_status") == "in_progress":
                        day_entry["workout_status"] = "planned"
                        planner._sync_action_plan(resolved_email, schedule)
        return session["result"]
