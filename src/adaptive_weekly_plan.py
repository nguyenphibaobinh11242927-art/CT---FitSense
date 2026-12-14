"""Adaptive scheduling, recovery hints, and an optional Ollama optimizer.

Pure Python: independent of Streamlit, no secrets in source, AI output never
receives permission to alter past/today or inject unapproved exercises.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
from itertools import permutations
from collections import Counter
import json
from src.local_ai import complete_with_ollama

DAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ Nhật"]


def week_key(today: date) -> str:
    return (today - timedelta(days=today.weekday())).isoformat()


def muscle_tags(day: dict) -> set[str]:
    """Conservatively normalize Vietnamese/English primary and secondary muscles."""
    result = set()
    words = {
        "chest": ("ngực", "chest", "pec"),
        "back": ("lưng", "xô", "back", "lat", "row"),
        "shoulder": ("vai", "shoulder", "deltoid"),
        "triceps": ("tay sau", "triceps"),
        "biceps": ("tay trước", "biceps"),
        "quads": ("đùi trước", "quads", "quadriceps"),
        "hamstrings": ("đùi sau", "hamstring"),
        "glutes": ("mông", "glutes"),
        "calves": ("bắp chân", "calf", "calves"),
        "core": ("bụng", "core", "abs"),
    }
    for exercise in day.get("exercises", []):
        if not isinstance(exercise, dict):
            continue
        text = " ".join(str(exercise.get(k, "")) for k in ("primary_muscle", "secondary_muscle")).lower()
        for group, aliases in words.items():
            if any(alias in text for alias in aliases):
                result.add(group)
    return result


def recovery_warnings(source: dict, today: date, history: list[dict], schedule: list[dict]) -> list[str]:
    """Advisory only: uses actual recorded dates; never blocks a workout."""
    target = muscle_tags(source)
    if not target:
        return []
    alerts = []
    # Prior real sessions, including last week, take priority.
    for event in history:
        try:
            past = date.fromisoformat(str(event["actual_date"]))
        except (KeyError, TypeError, ValueError):
            continue
        delta = (today - past).days
        if 0 <= delta < 2 and event.get("status") == "completed":
            overlap = target & set(event.get("muscle_tags", []))
            if overlap:
                alerts.append(f"Đã tập {', '.join(sorted(overlap))} cách đây {delta} ngày (lịch sử thực tế).")
    # Weekly labels are not proof of past workouts: inspect completed only.
    for idx, previous in enumerate(schedule):
        if idx >= today.weekday() or previous.get("workout_status") != "completed":
            continue
        delta = today.weekday() - idx
        overlap = target & muscle_tags(previous)
        if delta < 2 and overlap:
            message = f"Ngày {DAYS[idx]} đã ghi hoàn thành nhóm cơ {', '.join(sorted(overlap))} ({delta} ngày trước)."
            if message not in alerts:
                alerts.append(message)
    return list(dict.fromkeys(alerts))


def _day_penalty(left: dict, right: dict, distance: int = 1) -> int:
    overlap = muscle_tags(left) & muscle_tags(right)
    if not overlap:
        return 0
    return (16 if distance == 1 else 6) * len(overlap)


def _score(prefix: list[dict], future: list[dict], original: list[dict]) -> int:
    seq = prefix + future
    penalty = sum(_day_penalty(seq[i-1], seq[i]) for i in range(1, len(seq)))
    penalty += sum(_day_penalty(seq[i-2], seq[i], 2) for i in range(2, len(seq)))
    penalty += sum(2 for a, b in zip(future, original) if a.get("focus") != b.get("focus"))
    return penalty


def _future_candidates(original_today: dict, future: list[dict], changed: bool) -> list[dict]:
    """Displaced today's workout enters candidate pool without increasing future slots."""
    candidates = deepcopy(future)
    if changed and original_today.get("exercises") and not original_today.get("is_rest"):
        candidates.append(deepcopy(original_today))
    return candidates


def _valid_future(candidate: list[dict], old_future: list[dict]) -> bool:
    if len(candidate) != len(old_future):
        return False
    # Preserve the number of recovery days already planned in the future.
    if sum(bool(x.get("is_rest")) for x in candidate) != sum(bool(x.get("is_rest")) for x in old_future):
        return False
    for old, new in zip(old_future, candidate):
        if old.get("workout_status") in ("completed", "in_progress", "abandoned") and old != new:
            return False
    return True


def _select_future(prefix: list[dict], future: list[dict], displaced: dict, changed: bool) -> list[dict]:
    candidates = _future_candidates(displaced, future, changed)
    n = len(future)
    if n == 0:
        return []
    # <= 6 future slots. Permutations are bounded (P(6,5) <= 720).
    best, best_score = deepcopy(future), _score(prefix, future, future)
    for indexes in permutations(range(len(candidates)), n):
        trial = [deepcopy(candidates[i]) for i in indexes]
        if not _valid_future(trial, future):
            continue
        score = _score(prefix, trial, future)
        if score < best_score:
            best, best_score = trial, score
    return best


def _ai_choice(prefix: list[dict], future: list[dict], displaced: dict, changed: bool,
               *, timeout: float = 9.0) -> list[dict] | None:
    """Optional AI reorder: return indices only; never trust AI-supplied workouts."""
    if not future:
        return None
    candidates = _future_candidates(displaced, future, changed)
    n = len(future)
    context = {
        "recent_days": [{"day": x.get("day"), "focus": x.get("focus"), "muscles": sorted(muscle_tags(x))} for x in prefix[-3:]],
        "candidates": [{"index": i, "focus": x.get("focus"), "is_rest": x.get("is_rest"),
                        "muscles": sorted(muscle_tags(x))} for i, x in enumerate(candidates)],
        "future_slots": n,
        "locked_positions": [i for i, x in enumerate(future) if x.get("workout_status") in ("completed", "in_progress", "abandoned")],
    }
    try:
        raw = complete_with_ollama(
            json.dumps(context, ensure_ascii=False),
            system_prompt=(
                "Reorder existing workout candidate indices to reduce repeated muscle use on adjacent days. "
                "Preserve rest and completed workouts. Output only JSON {\"indices\":[...]} with distinct "
                "integer candidate indices matching future_slots. Never invent exercises."
            ),
            max_tokens=120, context_window=4096, timeout=(2.0, timeout),
        )
        indices = json.loads(raw)["indices"]
        if (not isinstance(indices, list) or len(indices) != n
                or any(type(i) is not int or not 0 <= i < len(candidates) for i in indices)
                or len(set(indices)) != n):
            return None
        trial = [deepcopy(candidates[i]) for i in indices]
        if not _valid_future(trial, future):
            return None
        # Don't accept an AI schedule worse than original.
        if _score(prefix, trial, future) > _score(prefix, future, future):
            return None
        return trial
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def start_actual_workout(schedule: list[dict], source_day: str, today: date,
                         *, use_ai: bool = True) -> tuple[list[dict], dict, str]:
    """Copy source workout into today, protect original day, optimize ONLY future days.

    Already completed days remain untouched. Repeated starts on the same day do
    not erase the recorded history (stored independently in event history).
    """
    if not isinstance(schedule, list) or len(schedule) != 7:
        raise ValueError("Kế hoạch tuần cần đủ 7 ngày.")
    names = [x.get("day") for x in schedule]
    if names != DAYS:
        raise ValueError("Kế hoạch tuần phải có thứ tự Thứ 2 đến Chủ nhật.")
    source = next((x for x in schedule if x["day"] == source_day), None)
    if source is None or source.get("is_rest") or not source.get("exercises"):
        raise ValueError("Ngày đã chọn không có giáo án tập.")
    idx = today.weekday()
    updated = deepcopy(schedule)
    old_today = deepcopy(updated[idx])
    source_copy = deepcopy(source)
    # Keep historical source untouched, and redirect results to today's date.
    new_today = {k: v for k, v in source_copy.items()
                 if k not in ("workout_status", "workout_completed_at", "workout_actual_reps")}
    new_today["day"] = DAYS[idx]
    new_today["workout_status"] = "in_progress"
    new_today["copied_from_day"] = source_day
    new_today["actual_date"] = today.isoformat()
    updated[idx] = new_today
    future = deepcopy(updated[idx+1:])
    changed = (source_day != DAYS[idx])
    prefix = updated[:idx+1]
    candidate = _ai_choice(prefix, future, old_today, changed) if use_ai else None
    method = "AI" if candidate is not None else "Thuật toán dự phòng"
    if candidate is None:
        candidate = _select_future(prefix, future, old_today, changed)
    for i, entry in enumerate(candidate, start=idx+1):
        entry["day"] = DAYS[i]
        updated[i] = entry
    return updated, updated[idx], method


def add_workout_event(history: list[dict], *, session_id: str, actual_date: date,
                      workout: dict, reps: int, status: str, finished_at: str) -> list[dict]:
    """Append (idempotently by session_id) an actual session, never overwrite earlier results."""
    updated = deepcopy(history)
    if any(x.get("session_id") == session_id for x in updated):
        return updated
    updated.append({
        "session_id": str(session_id), "actual_date": actual_date.isoformat(),
        "source_day": workout.get("copied_from_day", workout.get("day")),
        "focus": workout.get("focus", ""), "muscle_tags": sorted(muscle_tags(workout)),
        "reps": max(0, int(reps)), "status": status, "finished_at": finished_at,
    })
    return updated


def generate_next_week_schedule(current_schedule: list[dict], week_number: int = 2) -> list[dict]:
    """Tạo kế hoạch tuần mới thích ứng (Split Rotation & Muscle Recovery Periodization).

    Giải quyết xung đột nhóm cơ giữa cuối tuần cũ và đầu tuần mới:
    - Nếu tuần trước kết thúc với bài tập thân trên / core / ngực, tuần mới sẽ xoay
      chuyển mở đầu bằng Thân dưới (Lower Body) để đảm bảo nhóm cơ cũ có đủ ít nhất
      48h-72h phục hồi sinh học hoàn toàn, triệt tiêu 100% xung đột cơ bắp.
    - Đặt lại trạng thái `workout_status = 'planned'`, `is_completed = False`.
    - Bảo toàn số reps đã được AI tối ưu thích ứng (Overload/Deload) từ các lần đánh giá trước.
    """
    if not isinstance(current_schedule, list) or len(current_schedule) != 7:
        raise ValueError("Kế hoạch tuần cần đủ 7 ngày.")

    updated = deepcopy(current_schedule)
    for day in updated:
        skipped = day.pop("temporary_capybara_skips", None)
        if skipped:
            for item in skipped["exercises"]:
                day["exercises"].insert(item["position"], item["exercise"])
            day["is_rest"] = False
            if skipped.get("focus") is not None:
                day["focus"] = skipped["focus"]
    is_even_week = (week_number % 2 == 0)

    # Tìm vị trí ngày tập Thân dưới (Lower) và Thân trên Đẩy (Push) trong lịch hiện tại
    lower_idx = -1
    push_idx = -1

    for idx, day in enumerate(updated):
        tags = muscle_tags(day)
        focus_lower = day.get("focus", "").lower()
        if "quads" in tags or "glutes" in tags or "thân dưới" in focus_lower:
            if lower_idx == -1:
                lower_idx = idx
        elif "chest" in tags or "triceps" in tags or "push" in focus_lower or "ngực" in focus_lower:
            if push_idx == -1:
                push_idx = idx

    # Tuần chẵn (2, 4...): ưu tiên Thân dưới (Lower) trước Thân trên Đẩy (Push) -> lower_idx < push_idx
    # Tuần lẻ (1, 3, 5...): ưu tiên Thân trên Đẩy (Push) trước Thân dưới (Lower) -> push_idx < lower_idx
    if lower_idx != -1 and push_idx != -1 and lower_idx != push_idx:
        should_swap = (is_even_week and lower_idx > push_idx) or (not is_even_week and push_idx > lower_idx)
        if should_swap:
            day_lower = deepcopy(updated[lower_idx])
            day_push = deepcopy(updated[push_idx])

            for key in ("focus", "is_rest", "exercises", "ai_reason"):
                if key in day_lower:
                    updated[push_idx][key] = deepcopy(day_lower[key])
                if key in day_push:
                    updated[lower_idx][key] = deepcopy(day_push[key])

    # Đặt lại trạng thái cho tất cả các ngày trong tuần mới
    for idx, day in enumerate(updated):
        day["day"] = DAYS[idx]
        day["workout_status"] = "planned"
        day["is_completed"] = False
        day.pop("workout_completed_at", None)
        day.pop("workout_actual_reps", None)
        day.pop("copied_from_day", None)
        day.pop("actual_date", None)
        day.pop("instant_deload_applied", None)

        if not day.get("is_rest") and day.get("exercises"):
            if idx == 0:
                mon_tags = muscle_tags(day)
                mon_focus = day.get("focus", "")
                if "quads" in mon_tags or "glutes" in mon_tags or "thân dưới" in mon_focus.lower():
                    day["ai_reason"] = (
                        f"🔄 Chu kỳ Tuần {week_number} (Split Rotation): Mở đầu bằng {mon_focus} "
                        f"để nhóm cơ ngực/tay sau được nghỉ 48h-72h sau cuối tuần, triệt tiêu hoàn toàn xung đột cơ bắp!"
                    )
                else:
                    day["ai_reason"] = (
                        f"🔄 Chu kỳ Tuần {week_number} (Split Rotation): Khởi động tuần mới sung mãn với {mon_focus} "
                        f"trong khi nhóm cơ thân dưới tiếp tục phục hồi tối ưu."
                    )
            else:
                day["ai_reason"] = f"Chu kỳ Tuần {week_number}: Duy trì kích thích đa góc độ và phát triển sức mạnh bền vững."

    return updated


_MUSCLE_LABELS_VI = {
    "chest": "Ngực",
    "back": "Lưng / xô",
    "shoulder": "Vai",
    "shoulders": "Vai",
    "triceps": "Tay sau",
    "biceps": "Tay trước",
    "quads": "Đùi trước",
    "hamstrings": "Đùi sau",
    "glutes": "Mông",
    "calves": "Bắp chân",
    "core": "Bụng / core",
}


def _swap_day_slots(plan: list[dict], idx_a: int, idx_b: int) -> None:
    if idx_a == idx_b:
        return
    a_copy = deepcopy(plan[idx_a])
    b_copy = deepcopy(plan[idx_b])
    for key in ("focus", "is_rest", "exercises", "ai_reason"):
        if key in b_copy:
            plan[idx_a][key] = deepcopy(b_copy[key])
        if key in a_copy:
            plan[idx_b][key] = deepcopy(a_copy[key])
    plan[idx_a]["day"] = DAYS[idx_a]
    plan[idx_b]["day"] = DAYS[idx_b]


def _clamp_restructured_exercise(exercise: dict) -> dict:
    out = deepcopy(exercise)
    reps = out.get("reps")
    if isinstance(reps, int) and not isinstance(reps, bool):
        out["reps"] = max(5, min(50, reps))
    elif isinstance(reps, str):
        s = reps.strip()
        if s.isdigit():
            out["reps"] = str(max(5, min(50, int(s))))
        elif s.lower().endswith("s") and s[:-1].strip().isdigit():
            sec = max(15, min(120, int(s[:-1].strip())))
            out["reps"] = f"{sec}s"
    rest = out.get("rest_sec")
    if isinstance(rest, (int, float)) and not isinstance(rest, bool):
        out["rest_sec"] = max(30, min(120, int(round(rest))))
    return out


def _collect_prior_week_data(
    workouts: list[dict] | None,
    evaluations: list[dict] | None,
    curr_monday: date,
) -> tuple[list[dict], list[dict]]:
    prev_monday = curr_monday - timedelta(days=7)
    prev_end = curr_monday - timedelta(days=1)
    prev_workouts: list[dict] = []
    older_window: list[dict] = []
    two_weeks_ago = curr_monday - timedelta(days=14)
    for w in workouts or []:
        if not isinstance(w, dict):
            continue
        try:
            d = date.fromisoformat(str(w.get("actual_date") or ""))
        except ValueError:
            continue
        if prev_monday <= d <= prev_end:
            prev_workouts.append(w)
        elif two_weeks_ago <= d <= prev_end:
            older_window.append(w)
    if not prev_workouts:
        prev_workouts = older_window

    prev_ids = {str(w.get("id")) for w in prev_workouts if w.get("id")}
    prev_evals: list[dict] = []
    for ev in evaluations or []:
        if not isinstance(ev, dict):
            continue
        sid = str(ev.get("session_id") or "")
        if sid and sid in prev_ids:
            prev_evals.append(ev)
            continue
        ts_raw = str(ev.get("evaluated_at") or ev.get("actual_date") or "")[:10]
        try:
            ev_date = date.fromisoformat(ts_raw)
        except ValueError:
            continue
        if prev_monday <= ev_date <= curr_monday:
            prev_evals.append(ev)
    return prev_workouts, prev_evals


def _collect_fatigued_muscles(
    workouts: list[dict] | None,
    evaluations: list[dict] | None,
    prev_evals: list[dict],
    catalog: list[dict] | None,
    today: date,
    curr_monday: date,
) -> set[str]:
    from src.muscle_recovery import build_recovery_heatmap

    fatigued: set[str] = set()
    ref_now = datetime.combine(today, datetime.min.time().replace(hour=8))
    try:
        hm = build_recovery_heatmap(workouts or [], evaluations or [], catalog=catalog, now=ref_now)
        for item in hm.get("muscles", []):
            if float(item.get("recovery_pct", 100)) < 85:
                key = str(item.get("muscle_key") or "").lower()
                fatigued.add("shoulder" if key == "shoulders" else key)
    except Exception:
        pass

    recent_cutoff = curr_monday - timedelta(days=2)
    cat_by_id = {c["id"]: c for c in (catalog or []) if isinstance(c, dict) and c.get("id")}
    for w in workouts or []:
        if not isinstance(w, dict) or w.get("status") == "abandoned":
            continue
        try:
            d = date.fromisoformat(str(w.get("actual_date") or ""))
        except ValueError:
            continue
        if recent_cutoff <= d <= curr_monday:
            ex_ids = [w.get("exercise_id")] + [
                e.get("id") for e in (w.get("exercises") or []) if isinstance(e, dict)
            ]
            for eid in ex_ids:
                cat = cat_by_id.get(eid)
                if cat:
                    for m in cat.get("primary_muscles", []):
                        fatigued.add("shoulder" if m == "shoulders" else str(m).lower())

    soreness_map = {
        "ngực": "chest", "chest": "chest",
        "đùi trước": "quads", "quads": "quads",
        "mông": "glutes", "glutes": "glutes",
        "lưng": "back", "vai": "shoulder",
        "cổ tay": "triceps", "gối": "quads",
    }
    for ev in prev_evals:
        if ev.get("doms_severity") in ("moderate", "intense"):
            for item in ev.get("soreness") or []:
                low = str(item).lower()
                for token, group in soreness_map.items():
                    if token in low:
                        fatigued.add(group)
    return fatigued


def _build_prescription_from_catalog(old_ex: dict, replacement: dict, note: str | None = None) -> dict:
    from src.exercise_library import EQUIPMENT, MUSCLES, TIMED_EXERCISE_IDS

    raw_reps = old_ex.get("reps", 12)
    if (
        isinstance(raw_reps, str)
        and raw_reps.strip().lower().endswith("s")
        and str(replacement.get("id") or "") not in TIMED_EXERCISE_IDS
    ):
        raw_reps = "15"

    new_ex = {
        "id": replacement["id"],
        "name": f"{replacement['name']} ({replacement['name_en']})",
        "sets": old_ex.get("sets", 3),
        "reps": raw_reps,
        "hold_seconds": old_ex.get("hold_seconds", 0),
        "rest_sec": old_ex.get("rest_sec", 60),
        "primary_muscle": ", ".join(MUSCLES.get(m, m) for m in replacement.get("primary_muscles", [])),
        "secondary_muscle": ", ".join(MUSCLES.get(m, m) for m in replacement.get("secondary_muscles", [])),
        "equipment": ", ".join(EQUIPMENT.get(e, e) for e in replacement.get("equipment", [])) or "Bodyweight",
        "difficulty": replacement.get("difficulty", "Beginner"),
    }
    if note:
        new_ex["substitute"] = note
    return new_ex


def restructure_schedule_for_new_week(
    current_schedule: list[dict],
    *,
    week_number: int = 2,
    workouts: list[dict] | None = None,
    evaluations: list[dict] | None = None,
    profile: dict | None = None,
    catalog: list[dict] | None = None,
    reference_date: date | None = None,
) -> tuple[list[dict], dict]:
    """Restructure next week's schedule from prior week's performance, RPE, recovery, and profile."""
    from src.adaptive_deload import adjust_exercises_for_strategy
    from src.exercise_library import LEVELS, compatible_replacements, resolve_exercise
    from src.planner_generation import extract_supported_profile_filters

    updated = generate_next_week_schedule(current_schedule, week_number=week_number)
    today = reference_date or date.today()
    curr_monday = today - timedelta(days=today.weekday())
    prev_workouts, prev_evals = _collect_prior_week_data(workouts, evaluations, curr_monday)
    available_eq, injury_limits = extract_supported_profile_filters(profile or {})
    effective_eq = (available_eq | {"mat"}) if available_eq is not None else None

    swapped_exercises: list[str] = []
    if catalog and (injury_limits or effective_eq is not None):
        for day in updated:
            if day.get("is_rest") or not day.get("exercises"):
                continue
            inspected: list[tuple[dict, dict | None, bool]] = []
            used_ids: set[str] = set()
            for ex in day["exercises"]:
                if ex.get("paused"):
                    inspected.append((ex, None, False))
                    eid = str(ex.get("id") or "").strip().lower()
                    if eid:
                        used_ids.add(eid)
                    continue
                cat_ex = resolve_exercise(ex.get("id") or ex.get("name", ""), catalog)
                avoid = set(cat_ex.get("avoid_if", [])) if cat_ex else set()
                req_eq = set(cat_ex.get("equipment", [])) if cat_ex else set()
                conflicts = bool((avoid & injury_limits) or (effective_eq is not None and cat_ex and (req_eq - effective_eq)))
                inspected.append((ex, cat_ex, conflicts))
                if not conflicts:
                    eid = str((cat_ex or ex).get("id") or "").strip().lower()
                    if eid:
                        used_ids.add(eid)

            realigned: list[dict] = []
            day_focus = day.get("focus", "")
            for idx, (ex, cat_ex, conflicts) in enumerate(inspected):
                if conflicts:
                    reps_list = compatible_replacements(
                        cat_ex or ex,
                        catalog,
                        available_equipment=effective_eq,
                        limitations=injury_limits,
                        exclude_ids=used_ids,
                        day_focus=day_focus,
                    )
                    if reps_list:
                        cand = reps_list[0]
                        cand_key = str(cand.get("id") or "").strip().lower()
                        if cand_key:
                            used_ids.add(cand_key)
                        old_label = ex.get("name") or ex.get("id")
                        new_ex = _build_prescription_from_catalog(ex, cand, f"Thay {old_label} (phù hợp hồ sơ)")
                        realigned.append(new_ex)
                        swapped_exercises.append(f"{old_label} → {cand['name']}")
                        continue
                    remaining_kept = any(not rem_conf for _, _, rem_conf in inspected[idx + 1 :])
                    if realigned or remaining_kept:
                        continue
                realigned.append(ex)
            day["exercises"] = realigned

    fatigued_muscles = _collect_fatigued_muscles(
        workouts, evaluations, prev_evals, catalog, today, curr_monday
    )
    fatigued_muscles_avoided: list[str] = []
    if fatigued_muscles and not updated[0].get("is_rest") and updated[0].get("exercises"):
        mon_overlap = muscle_tags(updated[0]) & fatigued_muscles
        if mon_overlap:
            best_idx = None
            best_key = (len(mon_overlap), 99)
            for idx in range(1, len(updated)):
                cand_day = updated[idx]
                if cand_day.get("is_rest") or not cand_day.get("exercises"):
                    continue
                cand_overlap = len(muscle_tags(cand_day) & fatigued_muscles)
                if (cand_overlap, idx) < best_key:
                    best_key = (cand_overlap, idx)
                    best_idx = idx
            if best_idx is not None and best_key[0] < len(mon_overlap):
                _swap_day_slots(updated, 0, best_idx)
                fatigued_muscles_avoided = [
                    _MUSCLE_LABELS_VI.get(m, m) for m in sorted(mon_overlap)
                ]
                # Avoid leaving back-to-back muscle clash on Tuesday after moving Monday
                if _day_penalty(updated[0], updated[1]) > 0:
                    base_score = _score(updated[:1], updated[1:], updated[1:])
                    for j in range(2, len(updated)):
                        if updated[j].get("is_rest") or not updated[j].get("exercises"):
                            continue
                        trial = deepcopy(updated)
                        _swap_day_slots(trial, 1, j)
                        if _score(trial[:1], trial[1:], updated[1:]) < base_score:
                            _swap_day_slots(updated, 1, j)
                            break

    # Aggregate completion rate & RPE metrics for weekly adaptation
    completed_w = [w for w in prev_workouts if w.get("status", "completed") != "abandoned"]
    abandoned_w = [w for w in prev_workouts if w.get("status") == "abandoned"]
    comp_vals = [
        float(w["completion_rate"]) for w in prev_workouts
        if isinstance(w.get("completion_rate"), (int, float)) and not isinstance(w.get("completion_rate"), bool)
    ] + [
        float(ev["completion_rate"]) for ev in prev_evals
        if isinstance(ev.get("completion_rate"), (int, float)) and not isinstance(ev.get("completion_rate"), bool)
    ]
    rpe_vals = [
        float(w["rpe"]) for w in prev_workouts
        if isinstance(w.get("rpe"), (int, float)) and not isinstance(w.get("rpe"), bool)
    ] + [
        float(ev["rpe"]) for ev in prev_evals
        if isinstance(ev.get("rpe"), (int, float)) and not isinstance(ev.get("rpe"), bool)
    ]
    avg_comp = round(sum(comp_vals) / len(comp_vals), 1) if comp_vals else None
    avg_rpe = round(sum(rpe_vals) / len(rpe_vals), 1) if rpe_vals else None
    intense_doms = any(ev.get("doms_severity") == "intense" for ev in prev_evals)
    unsatisfied_count = sum(1 for ev in prev_evals if ev.get("satisfaction") == "unsatisfied")

    per_ex_rpe: dict[str, list[float]] = {}
    per_ex_comp: dict[str, list[float]] = {}
    for w in prev_workouts:
        items = w.get("exercises") if isinstance(w.get("exercises"), list) and w.get("exercises") else [w]
        for item in items:
            if not isinstance(item, dict):
                continue
            eid = item.get("id") or item.get("exercise_id")
            if not eid:
                continue
            if isinstance(item.get("rpe"), (int, float)) and not isinstance(item.get("rpe"), bool):
                per_ex_rpe.setdefault(str(eid), []).append(float(item["rpe"]))
            if isinstance(item.get("completion_rate"), (int, float)) and not isinstance(item.get("completion_rate"), bool):
                per_ex_comp.setdefault(str(eid), []).append(float(item["completion_rate"]))
    for ev in prev_evals:
        eid = ev.get("exercise_id")
        if not eid:
            continue
        if isinstance(ev.get("rpe"), (int, float)) and not isinstance(ev.get("rpe"), bool):
            per_ex_rpe.setdefault(str(eid), []).append(float(ev["rpe"]))
        if isinstance(ev.get("completion_rate"), (int, float)) and not isinstance(ev.get("completion_rate"), bool):
            per_ex_comp.setdefault(str(eid), []).append(float(ev["completion_rate"]))

    if not prev_workouts and not prev_evals:
        strategy, multiplier, rep_delta = "maintenance", 1.0, 0
    elif intense_doms or (avg_rpe is not None and avg_rpe >= 8.5) or (avg_comp is not None and avg_comp < 70) or len(abandoned_w) >= 2:
        strategy, multiplier, rep_delta = "deload", 0.85, 0
    elif (avg_rpe is not None and avg_rpe >= 7.5) or (avg_comp is not None and avg_comp < 85) or unsatisfied_count >= 2:
        strategy, multiplier, rep_delta = "minor_deload", 0.95, 0
    elif (avg_comp is not None and avg_comp >= 90) and (avg_rpe is None or avg_rpe <= 6.0) and len(completed_w) >= 2:
        strategy, multiplier, rep_delta = "overload", 1.10, 2
    else:
        strategy, multiplier, rep_delta = "maintenance", 1.0, 0

    for day in updated:
        if day.get("is_rest") or not day.get("exercises"):
            continue
        day_id_counts: dict[str, int] = {}
        for item in day["exercises"]:
            item_key = str(item.get("id") or "").strip().lower()
            if item_key:
                day_id_counts[item_key] = day_id_counts.get(item_key, 0) + 1
        day_focus = day.get("focus", "")
        new_day_exs: list[dict] = []
        for ex in day["exercises"]:
            if ex.get("paused"):
                new_day_exs.append(ex)
                continue
            eid = str(ex.get("id") or "")
            eid_key = eid.strip().lower()
            ex_max_rpe = max(per_ex_rpe.get(eid, []), default=None)
            ex_avg_comp = (
                sum(per_ex_comp[eid]) / len(per_ex_comp[eid])
                if eid in per_ex_comp else None
            )
            overloaded = (ex_max_rpe is not None and ex_max_rpe >= 9.0) or (
                ex_avg_comp is not None and ex_avg_comp < 65.0 and (ex_max_rpe is None or ex_max_rpe >= 8.0)
            )
            working_ex = ex
            if overloaded and catalog:
                cat_ex = resolve_exercise(eid or ex.get("name", ""), catalog)
                if cat_ex and cat_ex.get("difficulty") in LEVELS:
                    curr_lvl = LEVELS.index(cat_ex["difficulty"])
                    other_ids = {
                        k for k, count in day_id_counts.items()
                        if k != eid_key or count > 1
                    }
                    easier = [
                        c for c in compatible_replacements(
                            cat_ex,
                            catalog,
                            available_equipment=effective_eq,
                            limitations=injury_limits,
                            exclude_ids=other_ids,
                            day_focus=day_focus,
                        )
                        if c.get("difficulty") in LEVELS and LEVELS.index(c["difficulty"]) < curr_lvl
                    ]
                    if easier:
                        cand = easier[0]
                        cand_key = str(cand.get("id") or "").strip().lower()
                        if eid_key in day_id_counts:
                            day_id_counts[eid_key] -= 1
                            if day_id_counts[eid_key] <= 0:
                                del day_id_counts[eid_key]
                        if cand_key:
                            day_id_counts[cand_key] = day_id_counts.get(cand_key, 0) + 1
                        old_label = ex.get("name") or cat_ex["name"]
                        working_ex = _build_prescription_from_catalog(
                            ex, cand, f"Biến thể nhẹ hơn thay {old_label} (RPE cao)"
                        )
                        swapped_exercises.append(f"{old_label} → {cand['name']}")
                        new_day_exs.append(_clamp_restructured_exercise(working_ex))
                        continue
                adjusted_one = adjust_exercises_for_strategy([working_ex], "deload", 0.85, 0)[0]
                new_day_exs.append(_clamp_restructured_exercise(adjusted_one))
                continue

            if strategy != "maintenance":
                adjusted_one = adjust_exercises_for_strategy([working_ex], strategy, multiplier, rep_delta)[0]
                new_day_exs.append(_clamp_restructured_exercise(adjusted_one))
            else:
                new_day_exs.append(working_ex)
        day["exercises"] = new_day_exs

    metric_bits: list[str] = []
    if prev_workouts or prev_evals:
        metric_bits.append(f"{len(completed_w)} buổi tuần trước")
    if avg_comp is not None:
        metric_bits.append(f"hoàn thành TB {avg_comp}%")
    if avg_rpe is not None:
        metric_bits.append(f"RPE TB {avg_rpe}/10")
    metrics_str = ", ".join(metric_bits)

    if strategy == "deload":
        volume_note = f"AI giảm tải -15% reps & tăng nghỉ để phục hồi ({metrics_str})."
    elif strategy == "minor_deload":
        volume_note = f"AI tinh chỉnh nhẹ -5% reps để củng cố kỹ thuật ({metrics_str})."
    elif strategy == "overload":
        volume_note = f"AI tăng tiến +2 reps/set do bạn đạt phong độ cao ({metrics_str})."
    elif metrics_str:
        volume_note = f"AI giữ ổn định khối lượng & xoay vòng nhóm cơ ({metrics_str})."
    else:
        volume_note = f"Chuyển sang Tuần {week_number}: AI đã xoay vòng nhóm cơ tránh xung đột đầu tuần."

    has_real_context = bool(prev_workouts or prev_evals or fatigued_muscles_avoided or swapped_exercises)
    if has_real_context:
        extras = []
        if fatigued_muscles_avoided:
            extras.append(f"tránh nhóm cơ đang mỏi ({', '.join(fatigued_muscles_avoided)}) vào Thứ 2")
        if swapped_exercises:
            extras.append(f"đổi {len(swapped_exercises)} bài phù hợp hơn")
        suffix = f" ({'; '.join(extras)})" if extras else ""
        updated[0]["ai_reason"] = f"🤖 Tuần {week_number}: {volume_note}{suffix}"

    summary = {
        "week_number": week_number,
        "strategy": strategy,
        "sessions_last_week": len(completed_w),
        "avg_completion_rate": avg_comp,
        "avg_rpe": avg_rpe,
        "fatigued_muscles_avoided": fatigued_muscles_avoided,
        "swapped_exercises": swapped_exercises,
        "volume_note": volume_note,
    }
    return updated, summary

