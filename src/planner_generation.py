"""Connect SCRUM-12 plan validation to FitSense profiles and weekly schedules."""

import re
from collections.abc import Callable
from copy import deepcopy
from typing import Any, Literal

from src.exercise_library import EQUIPMENT, INJURIES, MUSCLES, compatible_replacements, normalize, resolve_exercise
from src.profile import NO_RESTRICTIONS
from src.workout_planner import GOALS, Exercise, WorkoutPlanError, generate_workout_plan


DEFAULT_DAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ Nhật"]
_PROFILE_GOALS = {
    "Tăng cơ": "endurance",
    "Sức bền": "endurance",
    "Dẻo dai": "flexibility",
    "Đốt mỡ": "fat_loss",
    "Giảm mỡ": "fat_loss",
}
INJURY_RESTRICTION_LABELS = {
    "knee": "Khớp gối yếu (Tránh Squat quá sâu, Jumping)",
    "wrist": "Cổ tay đau (Hạn chế Push-up sàn phẳng)",
    "shoulder": "Khớp vai đau (Tránh Dips, chống đẩy nặng vai)",
    "lower_back": "Đau lưng / Thắt lưng (Tránh ưỡn lưng, bật nhảy)",
    "neck": "Đau cổ / Vai gáy (Tránh tì gập cổ, kéo sát mặt)",
    "ankle": "Đau cổ chân (Tránh bật nhảy, nhón bắp chân)",
}
_PROFILE_RESTRICTIONS = {
    "Khớp gối yếu": "knee",
    "Cổ tay đau": "wrist",
    "Khớp vai đau": "shoulder",
    "Đau vai": "shoulder",
    "Đau lưng / Thắt lưng": "lower_back",
    "Đau lưng dưới": "lower_back",
    "Đau lưng": "lower_back",
    "Đau cổ / Vai gáy": "neck",
    "Đau cổ": "neck",
    "Đau cổ chân": "ankle",
    "Cổ chân yếu": "ankle",
}
_PROFILE_EQUIPMENT = {
    "Thảm yoga/thể dục": "mat",
    "Dây kháng lực (Resistance Band)": "band",
    "Ghế tựa / Điểm tựa cao": "chair",
}

# Preferred workout-day indices (0 = Thứ 2 .. 6 = Chủ Nhật) for balanced recovery spacing
PREFERRED_WORKOUT_INDICES: dict[int, tuple[int, ...]] = {
    2: (0, 3),                # Thứ 2, Thứ 5
    3: (0, 2, 4),             # Thứ 2, Thứ 4, Thứ 6
    4: (0, 1, 3, 4),          # Thứ 2, Thứ 3, Thứ 5, Thứ 6
    5: (0, 1, 2, 4, 5),       # Thứ 2, Thứ 3, Thứ 4, Thứ 6, Thứ 7
    6: (0, 1, 2, 3, 4, 5),    # Thứ 2 .. Thứ 7 (nghỉ Chủ Nhật)
}

# Curated split templates using canonical catalog IDs
_SPLIT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "key": "push",
        "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
        "reason": "Tập trung nhóm cơ đẩy thân trên; xây dựng sức mạnh ngực, vai và tay sau.",
        "muscle_groups": {"chest", "triceps", "shoulders"},
        "exercise_ids": ("push_up", "bench_dip", "plank"),
    },
    {
        "key": "lower",
        "focus": "Thân dưới & Mông (Lower Body)",
        "reason": "Phát triển sức mạnh đùi trước, cơ mông và bắp chân cân đối.",
        "muscle_groups": {"quads", "glutes", "calves"},
        "exercise_ids": ("squat", "glute_bridge", "calf_raise"),
    },
    {
        "key": "pull",
        "focus": "Thân trên: Lưng xô & Tay trước (Pull Focus)",
        "reason": "Cân bằng cơ kéo thân trên, cải thiện tư thế đứng thẳng chống gù lưng.",
        "muscle_groups": {"back", "biceps", "shoulders"},
        "exercise_ids": ("standing_w_raise", "superman", "self_resisted_curl"),
    },
    {
        "key": "fullbody_core",
        "focus": "Toàn thân & Core ổn định (Fullbody & Core)",
        "reason": "Tăng cường sức bền tim mạch và độ vững của cơ lõi toàn thân.",
        "muscle_groups": {"core", "calves", "quads"},
        "exercise_ids": ("jumping_jack", "plank_shoulder_tap", "dead_bug"),
    },
    {
        "key": "upper_control",
        "focus": "Thân trên: Vai, Lưng & Core (Upper Control)",
        "reason": "Bổ sung kích thích thân trên đa góc độ, ổn định khớp vai và cơ bụng.",
        "muscle_groups": {"chest", "back", "core"},
        "exercise_ids": ("incline_push_up", "band_row", "side_plank"),
    },
    {
        "key": "lower_posterior",
        "focus": "Thân dưới: Đùi sau, Mông & Thăng bằng (Posterior Chain)",
        "reason": "Tăng cường chuỗi cơ sau (mông, đùi sau) và kiểm soát khớp gối an toàn.",
        "muscle_groups": {"glutes", "hamstrings", "core"},
        "exercise_ids": ("reverse_lunge", "single_leg_bridge", "bird_dog"),
    },
)


def profile_goal_id(label: str) -> str | None:
    return _PROFILE_GOALS.get(label.split(" & ", 1)[0], label if label in GOALS else None)


def extract_days_per_week(profile: dict | None) -> int | None:
    """Return validated integer days_per_week in [2, 6] if present in profile, else None."""
    if not isinstance(profile, dict):
        return None
    raw = profile.get("days_per_week")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        n = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        n = int(raw.strip())
    else:
        return None
    return n if 2 <= n <= 6 else None


def restriction_label_to_injury(raw: Any) -> str | None:
    """Map a Profile restriction label (or code) to one of the 6 supported injury keys."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned == NO_RESTRICTIONS:
        return None
    if cleaned in INJURIES:
        return cleaned
    prefix = cleaned.split(" (", 1)[0].strip()
    if prefix in _PROFILE_RESTRICTIONS:
        return _PROFILE_RESTRICTIONS[prefix]
    folded = normalize(cleaned)
    raw_lower = cleaned.casefold()
    # Match compound phrases ("cổ tay", "cổ chân", "vai gáy") before generic tokens.
    if "co tay" in folded or "wrist" in folded:
        return "wrist"
    if "co chan" in folded or "mat ca" in folded or "ankle" in folded:
        return "ankle"
    if (
        "vai gay" in folded
        or "co / vai gay" in folded
        or "neck" in folded
        or bool(re.search(r"\bcổ(?! (?:tay|chân)\b)", raw_lower))
        or "dau co" in folded
        or "moi co" in folded
    ):
        return "neck"
    if "vai" in folded or "shoulder" in folded:
        return "shoulder"
    if "lung" in folded or "cot song" in folded or "lower_back" in folded or "lower back" in folded:
        return "lower_back"
    if "goi" in folded or "knee" in folded:
        return "knee"
    return None


def apply_profile_injury_change(
    profile: dict[str, Any] | None,
    injury: str,
    *,
    mode: Literal["add", "remove"],
) -> tuple[dict[str, Any], bool, str | None]:
    """Return (updated_profile, changed, summary_label) without mutating input profile."""
    updated = deepcopy(profile) if isinstance(profile, dict) else {}
    if injury not in INJURY_RESTRICTION_LABELS:
        return updated, False, None

    current = [str(r).strip() for r in (updated.get("restrictions") or []) if isinstance(r, str) and r.strip()]
    label_vi = INJURIES.get(injury, injury)

    if mode == "add":
        if any(restriction_label_to_injury(item) == injury for item in current):
            return updated, False, None
        cleaned = [item for item in current if item != NO_RESTRICTIONS]
        cleaned.append(INJURY_RESTRICTION_LABELS[injury])
        updated["restrictions"] = cleaned
        return updated, True, f"Thêm hạn chế '{label_vi}' vào Hồ sơ"

    remaining = [item for item in current if restriction_label_to_injury(item) != injury]
    if len(remaining) == len(current):
        return updated, False, None
    non_empty = [item for item in remaining if item != NO_RESTRICTIONS]
    updated["restrictions"] = non_empty or [NO_RESTRICTIONS]
    return updated, True, f"Gỡ hạn chế '{label_vi}' khỏi Hồ sơ"


def extract_supported_profile_filters(profile: dict | None) -> tuple[set[str] | None, set[str]]:
    """Map profile restrictions/equipment to supported catalog codes without raising."""
    if not profile:
        return None, set()
    raw_equip = profile.get("equipment")
    available: set[str] | None = None
    if isinstance(raw_equip, list):
        available = set()
        for item in raw_equip:
            if item in _PROFILE_EQUIPMENT:
                available.add(_PROFILE_EQUIPMENT[item])
                continue
            label = str(item).lower()
            if "thảm" in label:
                available.add("mat")
            if "ghế" in label or "điểm tựa" in label:
                available.add("chair")
            if "dây kháng lực" in label:
                available.add("band")

    limitations: set[str] = set()
    for raw in profile.get("restrictions", []) or []:
        injury = restriction_label_to_injury(raw)
        if injury is not None:
            limitations.add(injury)
    return available, limitations


def planner_profile_filters(profile: dict) -> tuple[set[str], set[str]]:
    injuries = set()
    for restriction in profile.get("restrictions", []):
        if restriction == NO_RESTRICTIONS:
            continue
        injury = restriction_label_to_injury(restriction)
        if injury is None:
            raise WorkoutPlanError("Thư viện AI chưa lọc được mọi hạn chế vận động trong hồ sơ của bạn.")
        injuries.add(injury)

    equipment = {_PROFILE_EQUIPMENT[item] for item in profile.get("equipment", []) if item in _PROFILE_EQUIPMENT}
    return equipment, injuries


def _is_active_workout_day(day: dict) -> bool:
    return isinstance(day, dict) and not day.get("is_rest") and bool(day.get("exercises"))


def _is_locked_day(day: dict, idx: int, min_editable_index: int) -> bool:
    if idx < min_editable_index:
        return True
    if day.get("is_completed"):
        return True
    if day.get("workout_status") in {"completed", "in_progress", "abandoned"}:
        return True
    return False


def _day_muscle_set(day: dict, catalog_by_id: dict[str, dict]) -> set[str]:
    muscles: set[str] = set()
    if not _is_active_workout_day(day):
        return muscles
    for ex in day.get("exercises") or []:
        if not isinstance(ex, dict):
            continue
        cat = catalog_by_id.get(str(ex.get("id") or ""))
        if cat:
            muscles.update(cat.get("primary_muscles") or [])
            continue
        text = str(ex.get("primary_muscle") or "").lower()
        for code, vi_label in MUSCLES.items():
            if code in text or vi_label.lower() in text:
                muscles.add(code)
    return muscles


def _format_catalog_exercise_for_day(item: dict, level: str) -> dict[str, Any]:
    is_hold = item["id"] in {"plank", "side_plank", "superman"}
    if level == "advanced":
        sets, reps, rest = 4, ("60s" if is_hold else "16"), 45
    elif level == "intermediate":
        sets, reps, rest = 3, ("45s" if is_hold else "14"), 50
    else:
        sets, reps, rest = 3, ("35s" if is_hold else "12"), 60
    return {
        "id": item["id"],
        "name": f"{item['name']} ({item['name_en']})" if item.get("name_en") else item["name"],
        "sets": sets,
        "reps": reps,
        "hold_seconds": 0,
        "rest_sec": rest,
        "primary_muscle": ", ".join(MUSCLES.get(m, m) for m in item.get("primary_muscles", [])),
        "secondary_muscle": ", ".join(MUSCLES.get(m, m) for m in item.get("secondary_muscles", [])) or "Không",
        "equipment": ", ".join(EQUIPMENT.get(e, e) for e in item.get("equipment", [])) or "Bodyweight",
        "difficulty": item.get("difficulty", "Beginner"),
        "form_tip": (item.get("steps") or ["Giữ đúng kỹ thuật và kiểm soát nhịp thở."])[0],
    }


def _build_safe_workout_day(
    day_name: str,
    idx: int,
    schedule: list[dict],
    *,
    profile: dict | None,
    catalog: list[dict] | None,
    used_template_keys: set[str],
    target_days: int,
) -> dict[str, Any]:
    available_eq, injury_limits = extract_supported_profile_filters(profile)
    level = str((profile or {}).get("fitness_level") or "Beginner").partition(" ")[0].lower()
    cat_list = list(catalog or [])
    cat_by_id = {c["id"]: c for c in cat_list if isinstance(c, dict) and c.get("id")}

    # Determine muscles trained on adjacent days to avoid back-to-back clashes
    adjacent_muscles: set[str] = set()
    for adj_idx in (idx - 1, idx + 1):
        if 0 <= adj_idx < len(schedule):
            adjacent_muscles.update(_day_muscle_set(schedule[adj_idx], cat_by_id))

    # Build profile-safe exercises from catalog before selecting split so injured regions get compatible focuses
    safe_catalog = [
        c for c in cat_list
        if isinstance(c, dict)
        and c.get("id")
        and not (set(c.get("avoid_if") or []) & injury_limits)
        and (available_eq is None or set(c.get("equipment") or []).issubset(available_eq))
    ]
    if not safe_catalog and cat_list:
        safe_catalog = [
            c for c in cat_list
            if isinstance(c, dict)
            and c.get("id")
            and not (set(c.get("avoid_if") or []) & injury_limits)
        ]
    safe_ids = {c["id"] for c in safe_catalog}

    def _template_rank(tpl: dict[str, Any]) -> tuple[int, int, int, int]:
        already_used = 1 if tpl["key"] in used_template_keys else 0
        clash = len(tpl["muscle_groups"] & adjacent_muscles)
        safe_hits = sum(1 for eid in tpl["exercise_ids"] if eid in safe_ids)
        return (0 if safe_hits > 0 else 1, -safe_hits, clash, already_used)

    ranked_templates = sorted(_SPLIT_TEMPLATES, key=_template_rank)
    chosen_tpl = ranked_templates[0]
    used_template_keys.add(chosen_tpl["key"])

    picked_ids: set[str] = set()
    exercises: list[dict[str, Any]] = []

    if safe_catalog:
        safe_by_id = {c["id"]: c for c in safe_catalog}
        for desired_id in chosen_tpl["exercise_ids"]:
            if desired_id in safe_by_id and desired_id not in picked_ids:
                picked_ids.add(desired_id)
                exercises.append(_format_catalog_exercise_for_day(safe_by_id[desired_id], level))
                continue
            orig = cat_by_id.get(desired_id)
            if orig:
                reps = compatible_replacements(
                    orig,
                    safe_catalog,
                    available_equipment=available_eq,
                    limitations=injury_limits,
                )
                cand = next((r for r in reps if r["id"] not in picked_ids), None)
                if cand:
                    picked_ids.add(cand["id"])
                    exercises.append(_format_catalog_exercise_for_day(cand, level))

        # Fill up to 2-3 exercises if restrictions filtered out some template entries
        if len(exercises) < 2:
            # Prefer exercises matching template muscles and not clashing with adjacent days
            remaining = [c for c in safe_catalog if c["id"] not in picked_ids]
            remaining.sort(
                key=lambda c: (
                    len(set(c.get("primary_muscles") or []) & adjacent_muscles),
                    0 if (set(c.get("primary_muscles") or []) & chosen_tpl["muscle_groups"]) else 1,
                    c["id"],
                )
            )
            for cand in remaining:
                if len(exercises) >= 3:
                    break
                picked_ids.add(cand["id"])
                exercises.append(_format_catalog_exercise_for_day(cand, level))

    # Ultimate fallback when no catalog was supplied: clone an existing active day's exercises
    if not exercises:
        donor = next((d for d in schedule if _is_active_workout_day(d)), None)
        if donor:
            exercises = deepcopy(donor["exercises"])
        else:
            exercises = [{
                "id": "plank",
                "name": "Plank khuỷu tay (Forearm Plank)",
                "sets": 3,
                "reps": "35s",
                "hold_seconds": 0,
                "rest_sec": 45,
                "primary_muscle": "Bụng / core",
                "secondary_muscle": "Vai",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
            }]

    day_focus = chosen_tpl["focus"]
    actual_primary = {
        m
        for ex in exercises
        for m in (cat_by_id.get(str(ex.get("id") or ""), {}).get("primary_muscles") or [])
    }
    if actual_primary and not (actual_primary & chosen_tpl["muscle_groups"]):
        upper_set = {"chest", "back", "shoulders", "biceps", "triceps"}
        lower_set = {"quads", "glutes", "hamstrings", "calves", "hip_flexors"}
        if actual_primary <= lower_set:
            day_focus = "Thân dưới an toàn (Bảo vệ khớp)"
        elif actual_primary <= upper_set:
            day_focus = "Thân trên an toàn (Bảo vệ khớp)"
        else:
            day_focus = "Core & Toàn thân an toàn (Bảo vệ khớp)"

    return {
        "day": day_name,
        "focus": day_focus,
        "is_rest": False,
        "is_completed": False,
        "workout_status": "planned",
        "ai_reason": f"{chosen_tpl['reason']} (Tự động đồng bộ {target_days} ngày tập/tuần theo hồ sơ).",
        "exercises": exercises,
    }


def _build_rest_day(day_name: str, target_days: int) -> dict[str, Any]:
    return {
        "day": day_name,
        "focus": "Nghỉ ngơi phục hồi (Rest Day)",
        "is_rest": True,
        "is_completed": False,
        "workout_status": "planned",
        "ai_reason": f"Ngày nghỉ phục hồi được đồng bộ tự động theo mục tiêu {target_days} ngày tập/tuần ({7 - target_days} ngày nghỉ).",
        "exercises": [],
    }


def _slot_spacing_score(idx: int, active_indices: set[int]) -> int:
    """Higher score = farther from existing active workout days (better spacing)."""
    if not active_indices:
        return 7
    return min(abs(idx - other) for other in active_indices)


def adjust_schedule_workout_days(
    schedule: list[dict],
    target_days: int | None,
    *,
    profile: dict | None = None,
    catalog: list[dict] | None = None,
    min_editable_index: int = 0,
) -> tuple[list[dict], list[str]]:
    """Adjust workout vs. rest days to match `target_days` without altering past or completed days.

    - Days with `idx < min_editable_index` (past days) are strictly preserved.
    - Days with `is_completed=True` or `workout_status in {"completed", "in_progress", "abandoned"}`
      are strictly preserved.
    - Existing workout days that are kept preserve their exercises, sets, reps, and alternatives.
    """
    updated = deepcopy(schedule)
    if (
        not isinstance(updated, list)
        or len(updated) != 7
        or target_days is None
        or isinstance(target_days, bool)
        or not isinstance(target_days, int)
        or not 2 <= target_days <= 6
    ):
        return updated, []

    active_indices = {i for i, d in enumerate(updated) if _is_active_workout_day(d)}
    current_count = len(active_indices)
    if current_count == target_days:
        return updated, []

    preferred = set(PREFERRED_WORKOUT_INDICES.get(target_days, (0, 1, 3, 4)))
    changes: list[str] = []

    if current_count < target_days:
        needed = target_days - current_count
        used_template_keys: set[str] = set()
        for d in updated:
            focus_low = str(d.get("focus") or "").lower()
            for tpl in _SPLIT_TEMPLATES:
                if tpl["focus"].lower() == focus_low:
                    used_template_keys.add(tpl["key"])

        while needed > 0:
            editable_rest = [
                i for i, d in enumerate(updated)
                if not _is_locked_day(d, i, min_editable_index) and not _is_active_workout_day(d)
            ]
            if not editable_rest:
                break
            # Prefer slots inside the canonical split for target_days, maximizing spacing
            editable_rest.sort(
                key=lambda i: (
                    0 if i in preferred else 1,
                    -_slot_spacing_score(i, active_indices),
                    i,
                )
            )
            slot_idx = editable_rest[0]
            day_name = updated[slot_idx].get("day") or DEFAULT_DAYS[slot_idx]
            updated[slot_idx] = _build_safe_workout_day(
                day_name,
                slot_idx,
                updated,
                profile=profile,
                catalog=catalog,
                used_template_keys=used_template_keys,
                target_days=target_days,
            )
            active_indices.add(slot_idx)
            needed -= 1
            changes.append(f"{day_name}: Thêm buổi tập ({updated[slot_idx]['focus']})")
    else:
        excess = current_count - target_days
        while excess > 0:
            editable_active = [
                i for i, d in enumerate(updated)
                if not _is_locked_day(d, i, min_editable_index) and _is_active_workout_day(d)
            ]
            if not editable_active:
                break
            # Prefer turning non-preferred slots (or densely packed later slots) into Rest Days
            def _remove_priority(i: int) -> tuple[int, int, int]:
                in_pref = 1 if i in preferred else 0
                neighbors = sum(1 for adj in (i - 1, i + 1) if adj in active_indices)
                return (in_pref, -neighbors, -i)

            editable_active.sort(key=_remove_priority)
            slot_idx = editable_active[0]
            day_name = updated[slot_idx].get("day") or DEFAULT_DAYS[slot_idx]
            updated[slot_idx] = _build_rest_day(day_name, target_days)
            active_indices.discard(slot_idx)
            excess -= 1
            changes.append(f"{day_name}: Chuyển sang Ngày nghỉ (đồng bộ {target_days} ngày/tuần)")

    return updated, changes


def generate_ai_schedule(
    profile: dict, goal: str, library: list[dict], complete: Callable[[str], str],
) -> list[dict]:
    equipment, injuries = planner_profile_filters(profile)
    days_per_week = extract_days_per_week(profile)
    by_id = {item["id"]: item for item in library}
    plan = generate_workout_plan(
        goal=goal,
        experience_level=profile.get("fitness_level", "").partition(" ")[0].lower(),
        injury_regions=injuries,
        available_equipment=equipment,
        catalog={
            exercise_id: Exercise(item["name"], item["avoid_if"], item["equipment"])
            for exercise_id, item in by_id.items()
        },
        complete=complete,
        days_per_week=days_per_week,
    )

    schedule = []
    for day in plan["days"]:
        exercises = []
        for prescription in day["exercises"]:
            exercise = _schedule_exercise(prescription, by_id)
            alternative = prescription["alternative"]
            exercise["ai_alternative"] = _schedule_exercise(alternative, by_id) if alternative else None
            exercises.append(exercise)
        schedule.append({
            "day": DEFAULT_DAYS[day["day"] - 1],
            "focus": GOALS[goal] if exercises else "Nghỉ ngơi phục hồi",
            "is_rest": not exercises,
            "ai_reason": "Giáo án AI dựa trên mục tiêu và các giới hạn tập luyện trong hồ sơ.",
            "exercises": exercises,
        })

    if days_per_week is not None:
        schedule, _ = adjust_schedule_workout_days(
            schedule,
            days_per_week,
            profile=profile,
            catalog=library,
            min_editable_index=0,
        )
    return schedule


def _schedule_exercise(prescription: dict, library: dict[str, dict]) -> dict:
    item = library[prescription["exercise_id"]]
    return {
        "id": item["id"],
        "name": item["name"],
        "sets": prescription["sets"],
        "reps": prescription["reps"],
        "hold_seconds": prescription["hold_seconds"],
        "rest_sec": prescription["rest_seconds"],
        "primary_muscle": ", ".join(MUSCLES[muscle] for muscle in item["primary_muscles"]),
        "secondary_muscle": ", ".join(MUSCLES[muscle] for muscle in item["secondary_muscles"]) or "Không",
        "equipment": ", ".join(EQUIPMENT[equipment] for equipment in item["equipment"]) or "Bodyweight",
        "difficulty": item["difficulty"],
        "form_tip": item["steps"][0],
    }
