"""SCRUM-26: Muscle Recovery Matrix & Anatomical Heatmap Engine.

Implements physiological muscle recovery tracking per FitSense CT Architecture
(Sections D6, P5, 4.1):
  - Large muscle groups (48h): chest, back, quads, hamstrings, glutes
  - Small / core muscle groups (24h): shoulders, biceps, triceps, core, calves
  - Dose-response stress: scaled by completed volume vs. exercise baseline and RPE,
    with 100% weight on primary muscles and 50% on secondary muscles.
  - Chronological repair at 1 / T_rec per hour across sessions plus DOMS soreness.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape as html_escape
import math
from typing import Any, Iterable

from src.exercise_library import INJURIES, load_catalog, normalize, resolve_exercise
from src.planner_generation import restriction_label_to_injury

LARGE_RECOVERY_HOURS = 48
SMALL_RECOVERY_HOURS = 24
DEFAULT_FULL_REPS = 50.0
DEFAULT_FULL_SECONDS = 150.0
TIMED_ONLY_EXERCISES = frozenset({"plank", "side_plank", "wall_sit"})
DIFFICULTY_DEFAULT_FULL_REPS: dict[str, float] = {
    "beginner": 60.0,
    "intermediate": 45.0,
    "advanced": 35.0,
}

# (full_reps, full_seconds) yielding 1.0 primary fatigue load at baseline RPE 6.
EXERCISE_VOLUME_BASELINES: dict[str, tuple[float | None, float | None]] = {
    "pull_up": (25.0, None),
    "pull_ups": (25.0, None),
    "diamond_push_up": (35.0, None),
    "burpee": (35.0, None),
    "burpees": (35.0, None),
    "hamstring_walkout": (36.0, None),
    "inverted_row": (40.0, None),
    "inverted_rows": (40.0, None),
    "push_up": (45.0, None),
    "bench_dip": (45.0, None),
    "split_squat": (45.0, None),
    "single_leg_bridge": (45.0, None),
    "self_resisted_curl": (45.0, None),
    "superman": (45.0, 120.0),
    "lunge": (50.0, None),
    "lunges": (50.0, None),
    "reverse_lunge": (50.0, None),
    "band_row": (50.0, None),
    "band_triceps": (50.0, None),
    "band_biceps_curl": (50.0, None),
    "band_face_pull": (50.0, None),
    "band_pull_apart": (50.0, None),
    "knee_push_up": (55.0, None),
    "standing_w_raise": (55.0, None),
    "squat": (60.0, None),
    "incline_push_up": (60.0, None),
    "glute_bridge": (60.0, None),
    "plank_shoulder_tap": (60.0, None),
    "bird_dog": (60.0, None),
    "dead_bug": (60.0, None),
    "chair_squat": (65.0, None),
    "calf_raise": (75.0, None),
    "wall_push_up": (80.0, None),
    "mountain_climber": (100.0, 150.0),
    "mountain_climbers": (100.0, 150.0),
    "jumping_jack": (120.0, 180.0),
    "march_in_place": (180.0, 300.0),
    "plank": (None, 150.0),
    "side_plank": (None, 120.0),
    "wall_sit": (None, 150.0),
}

RPE_MULTIPLIERS: dict[int, float] = {
    1: 0.50,
    2: 0.60,
    3: 0.70,
    4: 0.80,
    5: 0.90,
    6: 1.00,
    7: 1.12,
    8: 1.25,
    9: 1.40,
    10: 1.55,
}

# 10 anatomical muscle groups aligned with data/exercises.json & CT Section P5
MUSCLE_SPECS: tuple[dict[str, Any], ...] = (
    {
        "muscle_key": "chest",
        "name": "Ngực (Chest)",
        "short_name": "Ngực",
        "size_group": "large",
        "recovery_hours": LARGE_RECOVERY_HOURS,
        "views": ("front",),
    },
    {
        "muscle_key": "back",
        "name": "Lưng & Xô (Back)",
        "short_name": "Lưng & Xô",
        "size_group": "large",
        "recovery_hours": LARGE_RECOVERY_HOURS,
        "views": ("back",),
    },
    {
        "muscle_key": "quads",
        "name": "Đùi trước (Quads)",
        "short_name": "Đùi trước",
        "size_group": "large",
        "recovery_hours": LARGE_RECOVERY_HOURS,
        "views": ("front",),
    },
    {
        "muscle_key": "hamstrings",
        "name": "Đùi sau (Hamstrings)",
        "short_name": "Đùi sau",
        "size_group": "large",
        "recovery_hours": LARGE_RECOVERY_HOURS,
        "views": ("back",),
    },
    {
        "muscle_key": "glutes",
        "name": "Mông (Glutes)",
        "short_name": "Mông",
        "size_group": "large",
        "recovery_hours": LARGE_RECOVERY_HOURS,
        "views": ("back",),
    },
    {
        "muscle_key": "shoulders",
        "name": "Vai (Shoulders)",
        "short_name": "Vai",
        "size_group": "small",
        "recovery_hours": SMALL_RECOVERY_HOURS,
        "views": ("front", "back"),
    },
    {
        "muscle_key": "biceps",
        "name": "Tay trước (Biceps)",
        "short_name": "Tay trước",
        "size_group": "small",
        "recovery_hours": SMALL_RECOVERY_HOURS,
        "views": ("front",),
    },
    {
        "muscle_key": "triceps",
        "name": "Tay sau (Triceps)",
        "short_name": "Tay sau",
        "size_group": "small",
        "recovery_hours": SMALL_RECOVERY_HOURS,
        "views": ("back",),
    },
    {
        "muscle_key": "core",
        "name": "Bụng & Core",
        "short_name": "Bụng & Core",
        "size_group": "small",
        "recovery_hours": SMALL_RECOVERY_HOURS,
        "views": ("front",),
    },
    {
        "muscle_key": "calves",
        "name": "Bắp chân (Calves)",
        "short_name": "Bắp chân",
        "size_group": "small",
        "recovery_hours": SMALL_RECOVERY_HOURS,
        "views": ("back", "front"),
    },
)

MUSCLE_SPEC_BY_KEY: dict[str, dict[str, Any]] = {
    spec["muscle_key"]: spec for spec in MUSCLE_SPECS
}

# Normalize exercise IDs that differ slightly between HUD/demo data and exercises.json
EXERCISE_ID_ALIASES: dict[str, str] = {
    "pushup": "push_up",
    "push-up": "push_up",
    "standard_push_up": "push_up",
    "jumping_jacks": "jumping_jack",
    "calf_raises": "calf_raise",
    "dips": "bench_dip",
    "bench_dips": "bench_dip",
    "bodyweight_squat": "squat",
    "forearm_plank": "plank",
}

# Fallback muscle maps for exercises not yet in exercises.json
EXTRA_EXERCISE_MUSCLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "mountain_climbers": (("core",), ("shoulders", "quads")),
    "mountain_climber": (("core",), ("shoulders", "quads")),
    "lunge": (("quads", "glutes"), ("hamstrings", "calves")),
    "lunges": (("quads", "glutes"), ("hamstrings", "calves")),
    "wall_sit": (("quads",), ("glutes", "calves")),
    "diamond_push_up": (("triceps", "chest"), ("shoulders", "core")),
    "inverted_row": (("back",), ("biceps", "shoulders")),
    "inverted_rows": (("back",), ("biceps", "shoulders")),
    "pull_up": (("back",), ("biceps", "shoulders")),
    "pull_ups": (("back",), ("biceps", "shoulders")),
    "burpee": (("quads", "chest", "core"), ("shoulders", "triceps", "calves")),
    "burpees": (("quads", "chest", "core"), ("shoulders", "triceps", "calves")),
}

# Passive recovery / stretching exercises do not induce muscular fatigue
PASSIVE_RECOVERY_KEYWORDS = (
    "stretch",
    "gian co",
    "child pose",
    "child's pose",
    "cat-cow",
    "foam roll",
    "cool down",
    "cooldown",
    "shakeout",
)

MUSCLE_TEXT_ALIASES: dict[str, tuple[str, ...]] = {
    "chest": ("nguc", "chest", "pec", "pectoral"),
    "back": ("lung", "xo", "back", "lat", "cot song"),
    "quads": ("dui truoc", "quad", "quadricep"),
    "hamstrings": ("dui sau", "hamstring", "gan kheo"),
    "glutes": ("mong", "glute"),
    "shoulders": ("vai", "shoulder", "deltoid"),
    "biceps": ("tay truoc", "bicep"),
    "triceps": ("tay sau", "tricep"),
    "core": ("bung", "core", "abs", "cot loi"),
    "calves": ("bap chan", "bap chuoi", "calf", "calves"),
}

# Soreness / DOMS feedback mapping -> list of (muscle_key, relative_scale)
SORENESS_SEVERITY_LOAD: dict[str, float] = {
    "normal": 0.30,
    "moderate": 0.50,
    "intense": 0.70,
}

# Color & status thresholds shared across Backend, Web SPA, and Streamlit
TIER_FATIGUED_COLOR = "#EF4444"
TIER_RECOVERING_COLOR = "#F59E0B"
TIER_READY_COLOR = "#22C55E"
TIER_INJURED_COLOR = "#64748B"

# Mapping from the 6 official Profile injury restrictions -> affected Heatmap muscle groups
INJURY_TO_MUSCLES: dict[str, tuple[str, ...]] = {
    "shoulder": ("shoulders",),
    "lower_back": ("back",),
    "knee": ("quads", "hamstrings"),
    "ankle": ("calves",),
    "wrist": ("biceps", "triceps"),
    "neck": ("shoulders", "back"),
}

_CACHED_CATALOG: list[dict[str, Any]] | None = None


def _default_catalog() -> list[dict[str, Any]]:
    global _CACHED_CATALOG
    if _CACHED_CATALOG is None:
        try:
            _CACHED_CATALOG = load_catalog()
        except Exception:
            _CACHED_CATALOG = []
    return _CACHED_CATALOG


def classify_recovery_status(recovery_pct: int) -> dict[str, str]:
    """Map recovery percentage (0..100) to uniform tier, Vietnamese status, and hex color."""
    pct = max(0, min(100, int(recovery_pct)))
    if pct < 50:
        return {
            "tier": "fatigued",
            "status": "Mỏi cơ / Cần nghỉ",
            "color": TIER_FATIGUED_COLOR,
        }
    if pct < 85:
        return {
            "tier": "recovering",
            "status": "Đang hồi phục",
            "color": TIER_RECOVERING_COLOR,
        }
    return {
        "tier": "ready",
        "status": "Sẵn sàng tập",
        "color": TIER_READY_COLOR,
    }


def format_countdown(remaining_seconds: int) -> str:
    """Format remaining recovery seconds into a concise Vietnamese countdown string."""
    sec = max(0, int(remaining_seconds))
    if sec <= 0:
        return "Đã phục hồi 100%"
    if sec < 60:
        return "Còn < 1p"
    total_minutes = (sec + 59) // 60
    hours, minutes = divmod(total_minutes, 60)
    if hours == 0:
        return f"Còn {minutes}p"
    if minutes == 0:
        return f"Còn {hours}h"
    return f"Còn {hours}h {minutes:02d}p"


def _round_hours_left(remaining_seconds: int) -> int | float:
    if remaining_seconds <= 0:
        return 0
    hours = round(remaining_seconds / 3600.0, 1)
    return int(hours) if hours == int(hours) else hours


def rpe_intensity_factor(rpe: Any) -> float:
    """Scale fatigue load by RPE (1..10); defaults to 1.00 at baseline RPE 6."""
    if isinstance(rpe, bool) or rpe is None:
        return 1.00
    try:
        val = float(rpe)
    except (TypeError, ValueError):
        return 1.00
    if not math.isfinite(val):
        return 1.00
    clamped = max(1.0, min(10.0, val))
    low = int(math.floor(clamped))
    high = int(math.ceil(clamped))
    if low == high:
        return RPE_MULTIPLIERS[low]
    frac = clamped - low
    return RPE_MULTIPLIERS[low] + (RPE_MULTIPLIERS[high] - RPE_MULTIPLIERS[low]) * frac


def _non_negative_float(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        val = float(value)
    except (TypeError, ValueError):
        return 0.0
    return val if math.isfinite(val) and val > 0 else 0.0


def _canonical_exercise_id(exercise_id: str) -> str:
    norm_id = normalize(exercise_id).replace(" ", "_").replace("-", "_")
    return EXERCISE_ID_ALIASES.get(norm_id, norm_id)


def _parse_datetime(record: dict[str, Any], now: datetime) -> datetime | None:
    """Parse completion timestamp from ISO, Vietnamese datetime, or actual_date fields."""
    for key in ("completed_at", "finished_at", "evaluated_at", "created_at", "timestamp"):
        raw = record.get(key)
        if not raw:
            continue
        text = str(raw).strip()
        if not text:
            continue
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone().replace(tzinfo=None)
            return dt
        except ValueError:
            pass
        for fmt in (
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%H:%M %d/%m/%Y",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
        ):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue

    raw_date = record.get("actual_date") or record.get("date")
    if raw_date:
        text = str(raw_date).strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                parsed_date = datetime.strptime(text, fmt).date()
                if parsed_date == now.date():
                    return now
                return datetime(parsed_date.year, parsed_date.month, parsed_date.day, 12, 0, 0)
            except ValueError:
                continue

    return None


def _is_passive_recovery(exercise_id: str, exercise_name: str) -> bool:
    combined = normalize(f"{exercise_id} {exercise_name}")
    return any(kw in combined for kw in PASSIVE_RECOVERY_KEYWORDS)


def _expand_muscle_codes(codes: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    expanded: list[str] = []
    for raw in codes:
        code = normalize(raw).replace(" ", "_")
        if code == "hip_flexors":
            for mapped in ("core", "quads"):
                if mapped not in expanded:
                    expanded.append(mapped)
        elif code in MUSCLE_SPEC_BY_KEY and code not in expanded:
            expanded.append(code)
    return expanded


def _muscles_from_text(text_value: Any) -> list[str]:
    if isinstance(text_value, (list, tuple, set)):
        found: list[str] = []
        for item in text_value:
            for m in _muscles_from_text(item):
                if m not in found:
                    found.append(m)
        return found
    norm = normalize(text_value or "")
    if not norm or norm in ("khong", "none", "toan than", "toan than & tim mach"):
        return []
    found = []
    for key, aliases in MUSCLE_TEXT_ALIASES.items():
        if key == norm or any(alias in norm for alias in aliases):
            if key not in found:
                found.append(key)
    return found


def _resolve_exercise_muscles(
    exercise_id: str,
    exercise_name: str,
    catalog: list[dict[str, Any]],
    *,
    primary_hint: Any = None,
    secondary_hint: Any = None,
    muscle_tags_hint: Any = None,
) -> tuple[list[str], list[str], str, str, str]:
    """Resolve an exercise to (primary, secondary, display_name, canonical_id, difficulty)."""
    canonical_id = _canonical_exercise_id(exercise_id)
    if _is_passive_recovery(exercise_id, exercise_name):
        return [], [], exercise_name or exercise_id, canonical_id, ""

    by_id = {ex["id"]: ex for ex in catalog if isinstance(ex, dict) and ex.get("id")}
    matched = by_id.get(canonical_id)
    if matched is None and exercise_id:
        matched = resolve_exercise(exercise_id, catalog)
    if matched is None and exercise_name:
        matched = resolve_exercise(exercise_name, catalog)

    if matched is not None:
        matched_id = _canonical_exercise_id(str(matched.get("id") or canonical_id))
        primary = _expand_muscle_codes(matched.get("primary_muscles", []))
        secondary = [
            m for m in _expand_muscle_codes(matched.get("secondary_muscles", []))
            if m not in primary
        ]
        return (
            primary,
            secondary,
            str(matched.get("name") or exercise_name or matched_id),
            matched_id,
            str(matched.get("difficulty") or ""),
        )

    if canonical_id in EXTRA_EXERCISE_MUSCLES:
        p_raw, s_raw = EXTRA_EXERCISE_MUSCLES[canonical_id]
        primary = _expand_muscle_codes(p_raw)
        secondary = [m for m in _expand_muscle_codes(s_raw) if m not in primary]
        return primary, secondary, exercise_name or exercise_id, canonical_id, ""

    primary = _muscles_from_text(primary_hint)
    secondary = [m for m in _muscles_from_text(secondary_hint) if m not in primary]
    if not primary and muscle_tags_hint:
        primary = _muscles_from_text(muscle_tags_hint)

    if not primary and exercise_name:
        primary = _muscles_from_text(exercise_name)

    return primary, secondary, exercise_name or exercise_id, canonical_id, ""


def _compute_exercise_stress(
    canonical_id: str,
    *,
    reps: float = 0.0,
    duration_sec: float = 0.0,
    is_timed: bool = False,
    rpe: Any = None,
    difficulty: str = "",
) -> float:
    """Compute relative fatigue stress (0..1.5) from actual volume and RPE."""
    full_reps, full_seconds = EXERCISE_VOLUME_BASELINES.get(canonical_id, (None, None))
    use_time = (
        bool(is_timed)
        or canonical_id in TIMED_ONLY_EXERCISES
        or (reps <= 0 and duration_sec > 0 and full_seconds is not None)
    )
    if use_time:
        # Legacy records for timed holds occasionally store held seconds in `reps`.
        actual_sec = duration_sec if duration_sec > 0 else (reps if canonical_id in TIMED_ONLY_EXERCISES else 0.0)
        if actual_sec <= 0:
            return 0.0
        volume_ratio = actual_sec / (full_seconds or DEFAULT_FULL_SECONDS)
    else:
        if reps <= 0:
            return 0.0
        ref_reps = full_reps or DIFFICULTY_DEFAULT_FULL_REPS.get(normalize(difficulty), DEFAULT_FULL_REPS)
        volume_ratio = reps / ref_reps

    return min(1.5, volume_ratio * rpe_intensity_factor(rpe))


def _extract_workout_muscle_loads(
    record: dict[str, Any],
    catalog: list[dict[str, Any]],
) -> dict[str, tuple[float, str]]:
    """Return {muscle_key: (load_weight, dominant_exercise_label)} for one session."""
    if not isinstance(record, dict):
        return {}

    loads: dict[str, tuple[float, float, str]] = {}

    def _add_load(muscles: list[str], delta_weight: float, label: str) -> None:
        if delta_weight <= 0:
            return
        for m in muscles:
            prev = loads.get(m)
            if prev is None:
                loads[m] = (min(1.0, delta_weight), delta_weight, label)
            else:
                prev_total, prev_dom, prev_label = prev
                new_total = min(1.0, prev_total + delta_weight)
                if delta_weight >= prev_dom:
                    loads[m] = (new_total, delta_weight, label)
                else:
                    loads[m] = (new_total, prev_dom, prev_label)

    def _apply_exercise(
        ex_id: str,
        ex_name: str,
        *,
        reps: float,
        duration_sec: float,
        is_timed: bool,
        rpe: Any,
        primary_hint: Any = None,
        secondary_hint: Any = None,
        muscle_tags_hint: Any = None,
    ) -> None:
        primary, secondary, label, canonical_id, difficulty = _resolve_exercise_muscles(
            ex_id,
            ex_name,
            catalog,
            primary_hint=primary_hint,
            secondary_hint=secondary_hint,
            muscle_tags_hint=muscle_tags_hint,
        )
        if not primary and not secondary:
            return
        stress = _compute_exercise_stress(
            canonical_id,
            reps=reps,
            duration_sec=duration_sec,
            is_timed=is_timed,
            rpe=rpe,
            difficulty=difficulty,
        )
        if stress <= 0:
            return
        _add_load(primary, min(1.0, stress), label)
        _add_load(secondary, min(0.75, stress * 0.5), label)

    sub_exercises = record.get("exercises")
    raw_sets = record.get("sets")
    reps_num = _non_negative_float(record.get("reps"))
    active_num = _non_negative_float(record.get("active_seconds"))
    dur_num = _non_negative_float(record.get("duration_sec") or record.get("duration_seconds"))
    record_rpe = record.get("rpe")

    # Case A: Structured multi-exercise session
    if isinstance(sub_exercises, list) and len(sub_exercises) > 0:
        single_fallback_dur = active_num if active_num > 0 else dur_num
        for ex in sub_exercises:
            if not isinstance(ex, dict):
                continue
            ex_id = str(ex.get("id") or ex.get("exercise_id") or "")
            ex_name = str(ex.get("name") or ex.get("exercise_name") or ex_id)
            ex_reps = _non_negative_float(ex.get("reps"))
            ex_dur = _non_negative_float(ex.get("duration_sec") or ex.get("duration_seconds"))
            ex_is_timed = bool(ex.get("is_timed"))
            canonical_id = _canonical_exercise_id(ex_id)
            if ex_reps <= 0 and ex_dur <= 0:
                if (
                    len(sub_exercises) == 1
                    and (ex_is_timed or canonical_id in TIMED_ONLY_EXERCISES)
                    and single_fallback_dur > 0
                ):
                    ex_dur = single_fallback_dur
                else:
                    continue
            ex_rpe = ex.get("rpe") if ex.get("rpe") is not None else record_rpe
            _apply_exercise(
                ex_id,
                ex_name,
                reps=ex_reps,
                duration_sec=ex_dur,
                is_timed=ex_is_timed,
                rpe=ex_rpe,
                primary_hint=ex.get("primary_muscle") or ex.get("primary_muscles"),
                secondary_hint=ex.get("secondary_muscle") or ex.get("secondary_muscles"),
            )
        if loads:
            return {m: (total, label) for m, (total, _, label) in loads.items()}

    # Case B: Multi-exercise Live HUD session with `sets` array (sum reps across sets)
    if isinstance(raw_sets, list) and raw_sets:
        reps_by_id: dict[str, float] = {}
        order: list[str] = []
        for entry in raw_sets:
            if not isinstance(entry, dict):
                continue
            set_reps = _non_negative_float(entry.get("reps"))
            ex_id = str(entry.get("exercise_id") or "").strip()
            if set_reps <= 0 or not ex_id:
                continue
            if ex_id not in reps_by_id:
                reps_by_id[ex_id] = 0.0
                order.append(ex_id)
            reps_by_id[ex_id] += set_reps
        for ex_id in order:
            _apply_exercise(
                ex_id,
                "",
                reps=reps_by_id[ex_id],
                duration_sec=0.0,
                is_timed=False,
                rpe=record_rpe,
            )
        if loads:
            return {m: (total, label) for m, (total, _, label) in loads.items()}

    # Case C: Single-exercise workout record fallback
    ex_id = str(record.get("exercise_id") or "")
    ex_name = str(record.get("exercise_name") or record.get("session_name") or ex_id)
    canonical_id = _canonical_exercise_id(ex_id)
    is_timed = bool(record.get("is_timed")) or canonical_id in TIMED_ONLY_EXERCISES
    fallback_dur = active_num if active_num > 0 else dur_num
    _apply_exercise(
        ex_id,
        ex_name,
        reps=reps_num,
        duration_sec=fallback_dur if is_timed else dur_num,
        is_timed=is_timed,
        rpe=record_rpe,
        primary_hint=record.get("primary_muscle") or record.get("primary_muscles"),
        secondary_hint=record.get("secondary_muscle") or record.get("secondary_muscles"),
        muscle_tags_hint=record.get("muscle_tags"),
    )
    return {m: (total, label) for m, (total, _, label) in loads.items()}


def _extract_soreness_loads(evaluation: dict[str, Any]) -> dict[str, float]:
    """Map post-workout DOMS soreness labels to affected muscles and fatigue load."""
    if not isinstance(evaluation, dict):
        return {}
    soreness = evaluation.get("soreness") or evaluation.get("muscle_soreness") or []
    if not isinstance(soreness, list):
        return {}
    severity = str(evaluation.get("doms_severity") or "moderate").lower()
    base_load = SORENESS_SEVERITY_LOAD.get(severity, 0.50)

    loads: dict[str, float] = {}
    for item in soreness:
        norm = normalize(item)
        if not norm or "khong dau moi" in norm:
            continue
        if "goi" in norm:
            for mk in ("quads", "hamstrings"):
                loads[mk] = max(loads.get(mk, 0.0), base_load)
            continue
        if "co tay" in norm:
            for mk in ("triceps", "biceps"):
                loads[mk] = max(loads.get(mk, 0.0), round(base_load * 0.7, 2))
            continue
        if "co chan" in norm or "mat ca" in norm:
            loads["calves"] = max(loads.get("calves", 0.0), round(base_load * 0.85, 2))
            continue
        if "vai gay" in norm:
            for mk in ("shoulders", "back"):
                loads[mk] = max(loads.get(mk, 0.0), round(base_load * 0.65, 2))
            continue
        if "vai" in norm:
            loads["shoulders"] = max(loads.get("shoulders", 0.0), base_load)
            continue
        for mk in _muscles_from_text(norm):
            loads[mk] = max(loads.get(mk, 0.0), base_load)
    return loads


def _extract_injured_muscles(restrictions: Iterable[Any] | str | None) -> dict[str, list[str]]:
    """Map active Profile injury restrictions to affected Heatmap muscle keys and Vietnamese labels."""
    if not restrictions:
        return {}
    items = [restrictions] if isinstance(restrictions, str) else list(restrictions)
    injured_map: dict[str, list[str]] = {}
    for raw in items:
        injury_key = restriction_label_to_injury(raw)
        if not injury_key or injury_key not in INJURY_TO_MUSCLES:
            continue
        label = INJURIES.get(injury_key, injury_key)
        for mkey in INJURY_TO_MUSCLES[injury_key]:
            reasons = injured_map.setdefault(mkey, [])
            if label not in reasons:
                reasons.append(label)
    return injured_map


def compute_muscle_recovery(
    history: list[dict[str, Any]] | None,
    evaluations: list[dict[str, Any]] | None = None,
    *,
    catalog: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
    restrictions: Iterable[Any] | str | None = None,
) -> list[dict[str, Any]]:
    """Compute physiological recovery matrix for all 10 anatomical muscle groups.

    Args:
        history: Workout history list (newest or oldest first).
        evaluations: Optional post-workout evaluation history (for DOMS soreness).
        catalog: Exercise catalog (defaults to data/exercises.json).
        now: Reference timestamp for deterministic unit testing.
        restrictions: Optional active injury restrictions from User Profile.
    """
    ref_now = now or datetime.now()
    if ref_now.tzinfo is not None:
        ref_now = ref_now.astimezone().replace(tzinfo=None)
    ex_catalog = catalog if catalog is not None else _default_catalog()
    injured_map = _extract_injured_muscles(restrictions)

    workout_fatigue: dict[str, float] = {spec["muscle_key"]: 0.0 for spec in MUSCLE_SPECS}
    cur_fatigue_time: dict[str, datetime | None] = {spec["muscle_key"]: None for spec in MUSCLE_SPECS}
    soreness_fatigue: dict[str, float] = {spec["muscle_key"]: 0.0 for spec in MUSCLE_SPECS}
    active_loads: dict[str, list[dict[str, Any]]] = {spec["muscle_key"]: [] for spec in MUSCLE_SPECS}
    last_trained: dict[str, datetime | None] = {spec["muscle_key"]: None for spec in MUSCLE_SPECS}
    last_exercise: dict[str, str | None] = {spec["muscle_key"]: None for spec in MUSCLE_SPECS}
    soreness_flagged: dict[str, bool] = {spec["muscle_key"]: False for spec in MUSCLE_SPECS}

    # 1. Collect & chronologically accumulate physiological fatigue (decays at 1 / T_rec)
    timeline_events: list[tuple[datetime, int, dict[str, tuple[float, str]]]] = []
    for idx, record in enumerate(history or []):
        if not isinstance(record, dict):
            continue
        event_dt = _parse_datetime(record, ref_now)
        if event_dt is None:
            continue
        if (ref_now - event_dt).total_seconds() < 0:
            # Ignore future workout records
            continue
        muscle_loads = _extract_workout_muscle_loads(record, ex_catalog)
        if muscle_loads:
            timeline_events.append((event_dt, idx, muscle_loads))

    timeline_events.sort(key=lambda item: (item[0], item[1]))

    for event_dt, _, muscle_loads in timeline_events:
        for muscle_key, (delta_load, ex_label) in muscle_loads.items():
            spec = MUSCLE_SPEC_BY_KEY.get(muscle_key)
            if spec is None or delta_load <= 0:
                continue
            t_rec = float(spec["recovery_hours"])
            prev_dt = cur_fatigue_time[muscle_key]
            if prev_dt is not None:
                elapsed_hours = max(0.0, (event_dt - prev_dt).total_seconds() / 3600.0)
                workout_fatigue[muscle_key] = max(0.0, workout_fatigue[muscle_key] - elapsed_hours / t_rec)
            workout_fatigue[muscle_key] = min(1.0, workout_fatigue[muscle_key] + delta_load)
            cur_fatigue_time[muscle_key] = event_dt
            last_trained[muscle_key] = event_dt
            last_exercise[muscle_key] = ex_label

    for spec in MUSCLE_SPECS:
        mkey = spec["muscle_key"]
        prev_dt = cur_fatigue_time[mkey]
        if prev_dt is not None and workout_fatigue[mkey] > 0:
            elapsed_hours = max(0.0, (ref_now - prev_dt).total_seconds() / 3600.0)
            workout_fatigue[mkey] = max(0.0, workout_fatigue[mkey] - elapsed_hours / float(spec["recovery_hours"]))
        else:
            workout_fatigue[mkey] = 0.0

    # 2. Blend recent post-workout soreness feedback (separate DOMS timeline)
    for ev in evaluations or []:
        if not isinstance(ev, dict):
            continue
        ev_dt = _parse_datetime(ev, ref_now)
        if ev_dt is None:
            continue
        delta_hours = (ref_now - ev_dt).total_seconds() / 3600.0
        if delta_hours < 0:
            continue

        s_loads = _extract_soreness_loads(ev)
        for muscle_key, s_weight in s_loads.items():
            spec = MUSCLE_SPEC_BY_KEY.get(muscle_key)
            if spec is None:
                continue
            t_rec = float(spec["recovery_hours"])
            residual = max(0.0, s_weight - (delta_hours / t_rec))
            if residual > 0:
                soreness_flagged[muscle_key] = True
                soreness_fatigue[muscle_key] = max(soreness_fatigue[muscle_key], residual)

    # 3. Assemble final recovery entries with consolidated active_loads
    results: list[dict[str, Any]] = []
    for spec in MUSCLE_SPECS:
        mkey = spec["muscle_key"]
        t_rec = int(spec["recovery_hours"])
        workout_rem_sec = max(0, round(workout_fatigue[mkey] * t_rec * 3600.0))
        soreness_rem_sec = max(0, round(soreness_fatigue[mkey] * t_rec * 3600.0))

        if workout_rem_sec > 0:
            w_end = ref_now + timedelta(seconds=workout_rem_sec)
            active_loads[mkey].append({
                "kind": "workout",
                "ends_at": w_end.isoformat(timespec="seconds"),
                "remaining_seconds": workout_rem_sec,
                "recovery_hours": t_rec,
            })
        if soreness_rem_sec > 0:
            s_end = ref_now + timedelta(seconds=soreness_rem_sec)
            active_loads[mkey].append({
                "kind": "soreness",
                "ends_at": s_end.isoformat(timespec="seconds"),
                "remaining_seconds": soreness_rem_sec,
                "recovery_hours": t_rec,
            })

        total_fatigue = min(1.0, max(workout_fatigue[mkey], soreness_fatigue[mkey]))
        remaining_seconds = max(workout_rem_sec, soreness_rem_sec)
        if remaining_seconds <= 0:
            recovery_pct = 100
            recovery_ends_at = None
        else:
            recovery_pct = max(0, min(99, round((1.0 - total_fatigue) * 100)))
            recovery_ends_at = (ref_now + timedelta(seconds=remaining_seconds)).isoformat(timespec="seconds")

        hours_left = _round_hours_left(remaining_seconds)
        tier_info = classify_recovery_status(recovery_pct)
        trained_dt = last_trained[mkey]
        injury_reasons = list(injured_map.get(mkey, []))
        is_injured = bool(injury_reasons)

        if is_injured:
            results.append({
                "muscle_key": mkey,
                "name": spec["name"],
                "short_name": spec["short_name"],
                "size_group": spec["size_group"],
                "recovery_hours_needed": t_rec,
                "recovery_pct": 0,
                "fatigue_pct": 100,
                "hours_left": 0,
                "remaining_seconds": 0,
                "countdown_text": "Đang bảo vệ",
                "recovery_ends_at": None,
                "active_loads": [],
                "status": "Chấn thương",
                "tier": "injured",
                "color": TIER_INJURED_COLOR,
                "is_injured": True,
                "injury_reasons": injury_reasons,
                "last_trained_at": trained_dt.isoformat(timespec="seconds") if trained_dt else None,
                "last_exercise": last_exercise[mkey],
                "soreness_reported": soreness_flagged[mkey],
                "views": list(spec["views"]),
            })
        else:
            results.append({
                "muscle_key": mkey,
                "name": spec["name"],
                "short_name": spec["short_name"],
                "size_group": spec["size_group"],
                "recovery_hours_needed": t_rec,
                "recovery_pct": recovery_pct,
                "fatigue_pct": 100 - recovery_pct,
                "hours_left": hours_left,
                "remaining_seconds": remaining_seconds,
                "countdown_text": format_countdown(remaining_seconds),
                "recovery_ends_at": recovery_ends_at,
                "active_loads": active_loads[mkey],
                "status": tier_info["status"],
                "tier": tier_info["tier"],
                "color": tier_info["color"],
                "is_injured": False,
                "injury_reasons": [],
                "last_trained_at": trained_dt.isoformat(timespec="seconds") if trained_dt else None,
                "last_exercise": last_exercise[mkey],
                "soreness_reported": soreness_flagged[mkey],
                "views": list(spec["views"]),
            })

    return results


def build_heatmap_recommendation(muscles: list[dict[str, Any]]) -> str:
    """Generate a concise, actionable Vietnamese training recommendation."""
    injured = [m["short_name"] for m in muscles if m.get("is_injured") or m.get("tier") == "injured"]
    non_injured = [m for m in muscles if not (m.get("is_injured") or m.get("tier") == "injured")]
    fatigued = [m["short_name"] for m in non_injured if m["recovery_pct"] < 50]
    recovering = [m["short_name"] for m in non_injured if 50 <= m["recovery_pct"] < 85]
    ready = [m["short_name"] for m in non_injured if m["recovery_pct"] >= 85]

    if injured:
        if fatigued and ready:
            return (
                f"Nhóm cơ {', '.join(injured[:3])} đang ở trạng thái Chấn thương (Đang bảo vệ) và "
                f"{', '.join(fatigued[:3])} cần nghỉ phục hồi; hôm nay ưu tiên tập các nhóm cơ an toàn như {', '.join(ready[:4])}."
            )
        if recovering and ready:
            return (
                f"Nhóm cơ {', '.join(injured[:3])} đang được bảo vệ do chấn thương và "
                f"{', '.join(recovering[:3])} đang hồi phục; hôm nay nên tập {', '.join(ready[:4])}."
            )
        if ready:
            return (
                f"Nhóm cơ {', '.join(injured[:3])} đang ở trạng thái Chấn thương (Đang bảo vệ) — tránh tác động trực tiếp; "
                f"hôm nay bạn có thể tập các nhóm cơ sẵn sàng như {', '.join(ready[:4])}."
            )
        return (
            f"Nhóm cơ {', '.join(injured[:3])} đang được bảo vệ do chấn thương và các nhóm cơ khác đang hồi phục — "
            "hãy ưu tiên nghỉ ngơi và giãn cơ nhẹ không ảnh hưởng vùng đau!"
        )

    all_fully_recovered = all(
        (m.get("remaining_seconds") or 0) <= 0 and m.get("recovery_pct", 100) >= 100
        for m in muscles
    )

    if not fatigued and not recovering:
        if all_fully_recovered:
            return "Toàn bộ 10 nhóm cơ đã phục hồi 100% — bạn có thể tự tin thực hiện bất kỳ giáo án nào hôm nay!"
        return "Toàn bộ 10 nhóm cơ đã sẵn sàng tập (≥85%) — bạn có thể tự tin thực hiện giáo án hôm nay!"
    if fatigued and ready:
        return (
            f"Nhóm cơ {', '.join(fatigued[:3])} đang cần nghỉ phục hồi; "
            f"hôm nay ưu tiên tập {', '.join(ready[:4])} để tối ưu hiệu quả sinh lý."
        )
    if recovering and ready:
        return (
            f"Nhóm cơ {', '.join(recovering[:3])} đang trong pha hồi phục; "
            f"nên tập nhóm cơ đã sẵn sàng như {', '.join(ready[:4])}."
        )
    return "Nhiều nhóm cơ đang phục hồi tích cực — hãy ưu tiên ngày nghỉ chủ động, giãn cơ nhẹ và ngủ đủ giấc!"


def build_recovery_heatmap_svg(
    muscles: list[dict[str, Any]],
    *,
    theme: str = "dark",
) -> str:
    """Render an anatomical front/back muscle recovery heatmap SVG (XSS-safe, no DOM IDs)."""
    by_key = {m["muscle_key"]: m for m in muscles if isinstance(m, dict) and m.get("muscle_key")}

    is_light = theme == "light"
    bg_fill = "#F8FAFC" if is_light else "#0F172A"
    bg_stroke = "#E2E8F0" if is_light else "#1E293B"
    body_fill = "#E2E8F0" if is_light else "#1E293B"
    body_stroke = "#94A3B8" if is_light else "#475569"
    label_color = "#1E293B" if is_light else "#E2E8F0"
    sub_color = "#64748B" if is_light else "#94A3B8"

    def _m_style(key: str) -> tuple[str, str, str, str]:
        item = by_key.get(key)
        if not item:
            return TIER_READY_COLOR, "0.62", f"{key}: 100%", "ready"
        if item.get("is_injured") or item.get("tier") == "injured":
            color = str(item.get("color", TIER_INJURED_COLOR))
            reasons = ", ".join(str(r) for r in (item.get("injury_reasons") or []) if r)
            suffix = f": {reasons}" if reasons else ""
            tip = f"{item.get('name', key)} — Chấn thương (Đang bảo vệ{suffix})"
            return color, "0.78", html_escape(tip), "injured"
        pct = int(item.get("recovery_pct", 100))
        color = str(item.get("color", TIER_READY_COLOR))
        tier = str(item.get("tier") or classify_recovery_status(pct)["tier"])
        opacity = "0.88" if pct < 50 else ("0.78" if pct < 85 else "0.58")
        tip = (
            f"{item.get('name', key)} — {pct}% "
            f"({item.get('countdown_text', '')}, chu kỳ {item.get('recovery_hours_needed', 24)}h)"
        )
        return color, opacity, html_escape(tip), tier

    def _body_silhouette(cx: int) -> str:
        return (
            f'<g pointer-events="none" fill="{body_fill}" stroke="{body_stroke}" stroke-width="2.2" stroke-linejoin="round">'
            f'<ellipse cx="{cx}" cy="64" rx="22" ry="27"/>'
            f'<path d="M{cx-12} 87 L{cx-12} 108 L{cx+12} 108 L{cx+12} 87 Z"/>'
            f'<path d="M{cx-32} 106 Q{cx} 98 {cx+32} 106 L{cx+44} 138 '
            f'Q{cx+36} 182 {cx+30} 214 L{cx+36} 266 Q{cx} 288 {cx-36} 266 '
            f'L{cx-30} 214 Q{cx-36} 182 {cx-44} 138 Z"/>'
            f'<path d="M{cx-34} 108 Q{cx-60} 112 {cx-66} 152 L{cx-82} 240 '
            f'Q{cx-84} 254 {cx-73} 258 Q{cx-64} 258 {cx-60} 244 L{cx-40} 174 L{cx-32} 140 Z"/>'
            f'<path d="M{cx+34} 108 Q{cx+60} 112 {cx+66} 152 L{cx+82} 240 '
            f'Q{cx+84} 254 {cx+73} 258 Q{cx+64} 258 {cx+60} 244 L{cx+40} 174 L{cx+32} 140 Z"/>'
            f'<path d="M{cx-35} 264 Q{cx-44} 296 {cx-40} 348 L{cx-28} 454 '
            f'Q{cx-24} 472 {cx-11} 470 L{cx-6} 454 L{cx-6} 352 Q{cx-3} 312 {cx} 290 Z"/>'
            f'<path d="M{cx+35} 264 Q{cx+44} 296 {cx+40} 348 L{cx+28} 454 '
            f'Q{cx+24} 472 {cx+11} 470 L{cx+6} 454 L{cx+6} 352 Q{cx+3} 312 {cx} 290 Z"/>'
            f"</g>"
        )

    def _region(key: str, shapes: str) -> str:
        color, opacity, tip, tier = _m_style(key)
        return (
            f'<g data-muscle="{key}" data-tier="{html_escape(tier)}" fill="{color}" fill-opacity="{opacity}" '
            f'stroke="{color}" stroke-width="1.5">'
            f"<title>{tip}</title>{shapes}</g>"
        )

    # Front anatomical regions (centered at x = 135)
    front_regions = "".join([
        _region("shoulders", '<ellipse cx="89" cy="126" rx="15" ry="18"/><ellipse cx="181" cy="126" rx="15" ry="18"/>'),
        _region("chest", '<rect x="101" y="120" width="68" height="40" fill="transparent" stroke="none" pointer-events="all"/><path d="M101 124 Q118 118 133 128 L133 158 Q114 166 99 152 Z"/><path d="M169 124 Q152 118 137 128 L137 158 Q156 166 171 152 Z"/>'),
        _region("biceps", '<ellipse cx="77" cy="170" rx="10" ry="24" transform="rotate(14 77 170)"/><ellipse cx="193" cy="170" rx="10" ry="24" transform="rotate(-14 193 170)"/>'),
        _region("core", '<rect x="115" y="166" width="40" height="84" rx="14"/>'),
        _region("quads", '<ellipse cx="114" cy="328" rx="17" ry="48"/><ellipse cx="156" cy="328" rx="17" ry="48"/>'),
        _region("calves", '<ellipse cx="115" cy="416" rx="10" ry="30"/><ellipse cx="155" cy="416" rx="10" ry="30"/>'),
    ])

    # Back anatomical regions (centered at x = 385)
    back_regions = "".join([
        _region("shoulders", '<ellipse cx="339" cy="126" rx="15" ry="18"/><ellipse cx="431" cy="126" rx="15" ry="18"/>'),
        _region("back", '<path d="M352 114 Q385 104 418 114 L424 162 Q408 214 385 224 Q362 214 346 162 Z"/>'),
        _region("triceps", '<ellipse cx="327" cy="170" rx="10" ry="25" transform="rotate(14 327 170)"/><ellipse cx="443" cy="170" rx="10" ry="25" transform="rotate(-14 443 170)"/>'),
        _region("glutes", '<ellipse cx="367" cy="264" rx="20" ry="22"/><ellipse cx="403" cy="264" rx="20" ry="22"/>'),
        _region("hamstrings", '<ellipse cx="364" cy="336" rx="16" ry="44"/><ellipse cx="406" cy="336" rx="16" ry="44"/>'),
        _region("calves", '<ellipse cx="365" cy="416" rx="12" ry="33"/><ellipse cx="405" cy="416" rx="12" ry="33"/>'),
    ])

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 520" role="img" '
        f'aria-label="Mô hình giải phẫu bảng nhiệt phục hồi 10 nhóm cơ">'
        f'<rect width="520" height="520" rx="18" fill="{bg_fill}" stroke="{bg_stroke}" stroke-width="1.5"/>'
        f"{_body_silhouette(135)}{_body_silhouette(385)}"
        f"{front_regions}{back_regions}"
        f'<text x="135" y="498" font-size="14" font-weight="700" text-anchor="middle" fill="{label_color}">Mặt trước (Front)</text>'
        f'<text x="385" y="498" font-size="14" font-weight="700" text-anchor="middle" fill="{label_color}">Mặt sau (Back)</text>'
        f'<text x="260" y="24" font-size="11.5" font-weight="600" text-anchor="middle" fill="{sub_color}">Cơ lớn: 48h · Cơ nhỏ &amp; Core: 24h</text>'
        f"</svg>"
    )


def build_recovery_heatmap(
    history: list[dict[str, Any]] | None,
    evaluations: list[dict[str, Any]] | None = None,
    *,
    catalog: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
    theme: str = "dark",
    restrictions: Iterable[Any] | str | None = None,
) -> dict[str, Any]:
    """Build the complete API/UI payload for Muscle Heatmap & Recovery Matrix."""
    ref_now = now or datetime.now()
    if ref_now.tzinfo is not None:
        ref_now = ref_now.astimezone().replace(tzinfo=None)

    muscles = compute_muscle_recovery(
        history,
        evaluations,
        catalog=catalog,
        now=ref_now,
        restrictions=restrictions,
    )
    injured = [m for m in muscles if m.get("is_injured") or m.get("tier") == "injured"]
    non_injured = [m for m in muscles if not (m.get("is_injured") or m.get("tier") == "injured")]
    ready = [m for m in non_injured if m["recovery_pct"] >= 85]
    recovering = [m for m in non_injured if 50 <= m["recovery_pct"] < 85]
    fatigued = [m for m in non_injured if m["recovery_pct"] < 50]
    avg_pct = round(sum(m["recovery_pct"] for m in muscles) / len(muscles), 1) if muscles else 100.0

    return {
        "muscles": muscles,
        "ready_muscles": ready,
        "recovering_muscles": recovering,
        "fatigued_muscles": fatigued,
        "injured_muscles": injured,
        "summary": {
            "total_muscles": len(muscles),
            "ready_count": len(ready),
            "recovering_count": len(recovering),
            "fatigued_count": len(fatigued),
            "injured_count": len(injured),
            "avg_recovery_pct": avg_pct,
            "large_recovery_hours": LARGE_RECOVERY_HOURS,
            "small_recovery_hours": SMALL_RECOVERY_HOURS,
        },
        "recommendation": build_heatmap_recommendation(muscles),
        "svg": build_recovery_heatmap_svg(muscles, theme=theme),
        "updated_at": ref_now.isoformat(timespec="seconds"),
    }


def _merge_session_record(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge two records with the same session_id without losing exercise or muscle metadata."""
    merged = dict(base)
    for key, val in incoming.items():
        if val is None or val == "" or val == [] or val == {}:
            continue
        if key not in merged or merged[key] in (None, "", [], {}):
            merged[key] = val
    return merged


def collect_streamlit_history(state: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract workout history & evaluations from Streamlit session_state for recovery calculation."""
    merged_by_sid: dict[str, dict[str, Any]] = {}
    anonymous_records: list[dict[str, Any]] = []

    results = state.get("workout_results")
    if isinstance(results, dict):
        for sid, rec in results.items():
            if not isinstance(rec, dict):
                continue
            sid_str = str(rec.get("session_id") or rec.get("id") or sid).strip()
            item = dict(rec)
            item.setdefault("id", sid_str)
            item.setdefault("session_id", sid_str)
            if sid_str:
                merged_by_sid[sid_str] = (
                    _merge_session_record(merged_by_sid[sid_str], item)
                    if sid_str in merged_by_sid
                    else item
                )
            else:
                anonymous_records.append(item)

    events = state.get("workout_event_history")
    if isinstance(events, list):
        for ev in events:
            if not isinstance(ev, dict):
                continue
            sid_str = str(ev.get("session_id") or ev.get("id") or "").strip()
            if sid_str:
                merged_by_sid[sid_str] = (
                    _merge_session_record(merged_by_sid[sid_str], ev)
                    if sid_str in merged_by_sid
                    else dict(ev)
                )
            else:
                anonymous_records.append(dict(ev))

    history = list(merged_by_sid.values()) + anonymous_records

    evaluations: list[dict[str, Any]] = []
    eval_hist = state.get("evaluation_history")
    if isinstance(eval_hist, list):
        evaluations.extend(e for e in eval_hist if isinstance(e, dict))

    eval_map = state.get("evaluations_by_session")
    if isinstance(eval_map, dict):
        for ev in eval_map.values():
            if isinstance(ev, dict) and ev not in evaluations:
                evaluations.append(ev)

    return history, evaluations
