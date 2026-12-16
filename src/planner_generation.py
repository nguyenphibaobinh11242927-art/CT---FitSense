"""Connect SCRUM-12 plan validation to FitSense profiles and weekly schedules."""

import re
from collections.abc import Callable
from copy import deepcopy
import math
from typing import Any, Literal

from src.exercise_library import EQUIPMENT, INJURIES, MUSCLES, compatible_replacements, normalize, resolve_exercise
from src.profile import NO_EQUIPMENT, NO_RESTRICTIONS, validate_profile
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
PROFILE_LEVEL_LABELS: dict[str, str] = {
    "Beginner": "Beginner (Người mới bắt đầu)",
    "Intermediate": "Intermediate (Đã có nền tảng)",
    "Advanced": "Advanced (Thuần thục)",
}
PROFILE_GOAL_LABELS: dict[str, str] = {
    "muscle": "Tăng cơ & Sức mạnh",
    "fat_loss": "Đốt mỡ & Săn chắc toàn thân",
    "endurance": "Sức bền & Tim mạch",
    "flexibility": "Dẻo dai & Sức mạnh cốt lõi",
}
PROFILE_EQUIPMENT_LABELS: dict[str, str] = {
    "mat": "Thảm yoga/thể dục",
    "chair": "Ghế tựa / Điểm tựa cao",
    "band": "Dây kháng lực (Resistance Band)",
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


def _equipment_code_from_label(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    if raw in _PROFILE_EQUIPMENT:
        return _PROFILE_EQUIPMENT[raw]
    label = raw.casefold()
    if "thảm" in label or "mat" in label:
        return "mat"
    if "ghế" in label or "điểm tựa" in label or "chair" in label:
        return "chair"
    if "dây kháng lực" in label or "resistance band" in label or label.strip() == "band":
        return "band"
    return None


def _canonical_level_label(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    first = raw.strip().split()[0].casefold()
    for key, canonical in PROFILE_LEVEL_LABELS.items():
        if first == key.casefold():
            return canonical
    folded = normalize(raw)
    if "co ban" in folded or "moi bat dau" in folded or "beginner" in folded:
        return PROFILE_LEVEL_LABELS["Beginner"]
    if "trung cap" in folded or "intermediate" in folded or "co nen tang" in folded:
        return PROFILE_LEVEL_LABELS["Intermediate"]
    if "nang cao" in folded or "thuan thuc" in folded or "advanced" in folded:
        return PROFILE_LEVEL_LABELS["Advanced"]
    return None


def _canonical_goal_label(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = raw.strip()
    if cleaned in PROFILE_GOAL_LABELS:
        return PROFILE_GOAL_LABELS[cleaned]
    for canonical in PROFILE_GOAL_LABELS.values():
        if cleaned.casefold() == canonical.casefold():
            return canonical
    folded = normalize(cleaned)
    if "tang co" in folded or "suc manh" in folded or "muscle" in folded:
        return PROFILE_GOAL_LABELS["muscle"]
    if "dot mo" in folded or "giam mo" in folded or "san chac" in folded or "fat" in folded:
        return PROFILE_GOAL_LABELS["fat_loss"]
    if "suc ben" in folded or "tim mach" in folded or "endurance" in folded or "cardio" in folded:
        return PROFILE_GOAL_LABELS["endurance"]
    if "deo dai" in folded or "cot loi" in folded or "flex" in folded or "core" in folded:
        return PROFILE_GOAL_LABELS["flexibility"]
    return None


def _canonical_gender_label(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    folded = normalize(raw)
    if folded in {"nam", "male", "trai"}:
        return "Nam"
    if folded in {"nu", "female", "gai"}:
        return "Nữ"
    if folded in {"khac", "other"}:
        return "Khác"
    return None


def _fmt_metric(value: float | int) -> str:
    rounded = round(float(value), 1)
    return str(int(rounded)) if rounded.is_integer() else f"{rounded:.1f}"


def apply_profile_patch(
    raw_profile: dict[str, Any] | None,
    patch: dict[str, Any],
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Validate and apply partial profile updates without mutating input or email."""
    baseline = deepcopy(raw_profile) if isinstance(raw_profile, dict) else {}
    if not isinstance(patch, dict) or not patch:
        return baseline, [], []

    updated = deepcopy(baseline)
    change_lines: list[str] = []
    errors: list[str] = []

    if patch.get("name") is not None:
        raw_name = patch["name"]
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name or len(name) > 80:
            errors.append("Họ tên hiển thị phải từ 1–80 ký tự.")
        elif name != updated.get("name"):
            old_name = str(updated.get("name") or "Chưa đặt")
            updated["name"] = name
            change_lines.append(f"Họ tên: {old_name} → {name}")

    for field, low, high, label, unit in (
        ("weight_kg", 30, 200, "Cân nặng", " kg"),
        ("height_cm", 100, 230, "Chiều cao", " cm"),
    ):
        if patch.get(field) is not None:
            val = patch[field]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not low <= float(val) <= high:
                errors.append(f"{label} phải nằm trong khoảng {low}–{high}{unit}.")
            else:
                norm_val: int | float = round(float(val), 1)
                if float(norm_val).is_integer():
                    norm_val = int(norm_val)
                old_val = updated.get(field)
                if old_val is None or abs(float(old_val) - float(norm_val)) > 1e-6:
                    old_text = f"{_fmt_metric(old_val)}{unit}" if isinstance(old_val, (int, float)) and not isinstance(old_val, bool) else "Chưa đặt"
                    updated[field] = norm_val
                    change_lines.append(f"{label}: {old_text} → {_fmt_metric(norm_val)}{unit}")

    for field, low, high, label, suffix in (
        ("age", 12, 90, "Tuổi", ""),
        ("days_per_week", 2, 6, "Số ngày tập/tuần", " ngày"),
        ("session_duration_minutes", 15, 90, "Thời lượng buổi tập", " phút"),
    ):
        if patch.get(field) is not None:
            val = patch[field]
            is_valid_int = (
                not isinstance(val, bool)
                and isinstance(val, (int, float))
                and math.isfinite(val)
                and float(val).is_integer()
                and low <= int(val) <= high
            )
            if not is_valid_int:
                errors.append(f"{label} phải là số nguyên trong khoảng {low}–{high}{suffix}.")
            else:
                int_val = int(val)
                old_val = updated.get(field)
                if old_val != int_val:
                    old_text = f"{old_val}{suffix}" if isinstance(old_val, int) and not isinstance(old_val, bool) else "Chưa đặt"
                    updated[field] = int_val
                    change_lines.append(f"{label}: {old_text} → {int_val}{suffix}")

    if patch.get("gender") is not None:
        gender = _canonical_gender_label(patch["gender"])
        if gender is None:
            errors.append("Giới tính chỉ hỗ trợ Nam, Nữ hoặc Khác.")
        elif gender != updated.get("gender"):
            old_gender = str(updated.get("gender") or "Chưa đặt")
            updated["gender"] = gender
            change_lines.append(f"Giới tính: {old_gender} → {gender}")

    if patch.get("fitness_level") is not None:
        level = _canonical_level_label(patch["fitness_level"])
        if level is None:
            errors.append("Trình độ chỉ hỗ trợ Beginner, Intermediate hoặc Advanced.")
        elif level != updated.get("fitness_level"):
            old_level = str(updated.get("fitness_level") or "Chưa đặt")
            updated["fitness_level"] = level
            change_lines.append(f"Trình độ: {old_level} → {level}")

    if patch.get("goal") is not None:
        goal = _canonical_goal_label(patch["goal"])
        if goal is None:
            errors.append("Mục tiêu rèn luyện chưa khớp các lựa chọn của FitSense.")
        elif goal != updated.get("goal"):
            old_goal = str(updated.get("goal") or "Chưa đặt")
            updated["goal"] = goal
            change_lines.append(f"Mục tiêu: {old_goal} → {goal}")

    if patch.get("environment") is not None:
        raw_env = patch["environment"]
        env = raw_env.strip() if isinstance(raw_env, str) else ""
        if not env or len(env) > 80:
            errors.append("Môi trường tập luyện phải từ 1–80 ký tự.")
        elif env != updated.get("environment"):
            old_env = str(updated.get("environment") or "Chưa đặt")
            updated["environment"] = env
            change_lines.append(f"Môi trường: {old_env} → {env}")

    cur_eq = [str(item).strip() for item in (updated.get("equipment") or []) if isinstance(item, str) and item.strip()]
    old_eq_codes = [c for item in cur_eq if (c := _equipment_code_from_label(item))]
    if patch.get("equipment_bodyweight_only") is True:
        if cur_eq != [NO_EQUIPMENT] or old_eq_codes:
            updated["equipment"] = [NO_EQUIPMENT]
            change_lines.append("Dụng cụ: Chuyển sang Chỉ tập Bodyweight (bỏ hết dụng cụ)")
    elif patch.get("equipment_add") or patch.get("equipment_remove"):
        add_codes = [c for raw in (patch.get("equipment_add") or []) if (c := _equipment_code_from_label(raw) or (raw if raw in PROFILE_EQUIPMENT_LABELS else None))]
        rem_codes = {c for raw in (patch.get("equipment_remove") or []) if (c := _equipment_code_from_label(raw) or (raw if raw in PROFILE_EQUIPMENT_LABELS else None))}
        unknown_eq = [
            raw for raw in ((patch.get("equipment_add") or []) + (patch.get("equipment_remove") or []))
            if not (_equipment_code_from_label(raw) or raw in PROFILE_EQUIPMENT_LABELS)
        ]
        if unknown_eq:
            errors.append("Hệ thống chỉ hỗ trợ Thảm yoga/thể dục, Ghế tựa / Điểm tựa cao, Dây kháng lực hoặc Bodyweight.")
        else:
            new_codes: list[str] = [c for c in old_eq_codes if c not in rem_codes]
            for c in add_codes:
                if c not in new_codes:
                    new_codes.append(c)
            added_codes = [c for c in new_codes if c not in old_eq_codes]
            removed_codes = [c for c in old_eq_codes if c not in new_codes]
            if added_codes or removed_codes:
                other_items = [item for item in cur_eq if item != NO_EQUIPMENT and _equipment_code_from_label(item) is None]
                canonical_items = [PROFILE_EQUIPMENT_LABELS[c] for c in PROFILE_EQUIPMENT_LABELS if c in new_codes]
                final_eq = [*canonical_items, *other_items] or [NO_EQUIPMENT]
                updated["equipment"] = final_eq
                if added_codes:
                    change_lines.append(f"Dụng cụ: Thêm {', '.join(PROFILE_EQUIPMENT_LABELS[c] for c in added_codes)}")
                if removed_codes:
                    change_lines.append(f"Dụng cụ: Bỏ {', '.join(PROFILE_EQUIPMENT_LABELS[c] for c in removed_codes)}")

    if patch.get("restrictions_clear_all") is True:
        cur_rest = [str(r).strip() for r in (updated.get("restrictions") or []) if isinstance(r, str) and r.strip()]
        if any(item != NO_RESTRICTIONS for item in cur_rest) or not cur_rest:
            updated["restrictions"] = [NO_RESTRICTIONS]
            change_lines.append("Hạn chế: Xóa hết hạn chế chấn thương (Thể trạng khỏe mạnh)")
    elif patch.get("restrictions_add") or patch.get("restrictions_remove"):
        for rem_inj in patch.get("restrictions_remove") or []:
            key = restriction_label_to_injury(rem_inj)
            if key not in INJURY_RESTRICTION_LABELS:
                errors.append(f"Chưa hỗ trợ gỡ hạn chế '{rem_inj}' khỏi Hồ sơ.")
                continue
            updated, changed, label = apply_profile_injury_change(updated, key, mode="remove")
            if changed and label:
                change_lines.append(label)
        for add_inj in patch.get("restrictions_add") or []:
            key = restriction_label_to_injury(add_inj)
            if key not in INJURY_RESTRICTION_LABELS:
                errors.append(f"Hạn chế '{add_inj}' chưa thuộc 6 vùng lưu Hồ sơ chính thức.")
                continue
            updated, changed, label = apply_profile_injury_change(updated, key, mode="add")
            if changed and label:
                change_lines.append(label)

    if errors:
        return baseline, [], errors

    validation_errors = validate_profile(updated)
    if validation_errors:
        return baseline, [], validation_errors
    return updated, change_lines, []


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
            code = _equipment_code_from_label(item)
            if code is not None:
                available.add(code)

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


def _allowed_difficulty_set(experience_level: str) -> set[str]:
    low = str(experience_level or "").strip().lower()
    if low.startswith("beginner"):
        return {"Beginner"}
    if low.startswith("intermediate"):
        return {"Beginner", "Intermediate"}
    return {"Beginner", "Intermediate", "Advanced"}


def _derive_day_focus_and_reason(
    exercises: list[dict],
    by_id: dict[str, dict],
    goal_key: str,
    profile_goal_label: str,
) -> tuple[str, str]:
    if not exercises:
        return "Nghỉ ngơi phục hồi", "Ngày nghỉ phục hồi giúp cơ bắp tái tạo năng lượng và giảm quá tải."
    primary_muscles: list[str] = []
    for ex in exercises:
        cat = by_id.get(str(ex.get("id") or ""))
        for m in (cat.get("primary_muscles") or []) if cat else []:
            if m not in primary_muscles:
                primary_muscles.append(m)
    upper = {"chest", "back", "shoulders", "biceps", "triceps"}
    lower = {"quads", "glutes", "hamstrings", "calves", "hip_flexors"}
    pset = set(primary_muscles)
    muscle_names = [MUSCLES[m] for m in primary_muscles[:3] if m in MUSCLES]
    if pset and pset <= lower:
        focus = f"Thân dưới: {' & '.join(muscle_names[:2]) or 'Chân & Mông'}"
    elif pset and pset <= upper:
        focus = f"Thân trên: {' & '.join(muscle_names[:2]) or 'Ngực, Lưng & Vai'}"
    elif pset == {"core"}:
        focus = "Core & Ổn định cốt lõi"
    elif muscle_names:
        focus = f"Toàn thân: {', '.join(muscle_names[:2])}"
    else:
        focus = GOALS.get(goal_key, "Calisthenics")
    target_label = profile_goal_label or GOALS.get(goal_key, "Sức bền")
    muscle_summary = ", ".join(muscle_names) if muscle_names else "toàn thân"
    reason = f"Phát triển {muscle_summary} theo mục tiêu {target_label}, phù hợp thể trạng và dụng cụ trong hồ sơ."
    return focus, reason


def generate_ai_schedule(
    profile: dict, goal: str, library: list[dict], complete: Callable[[str], str],
) -> list[dict]:
    equipment, injuries = planner_profile_filters(profile)
    days_per_week = extract_days_per_week(profile)
    exp_level = profile.get("fitness_level", "").partition(" ")[0].lower()
    allowed_diffs = _allowed_difficulty_set(exp_level)
    by_id = {item["id"]: item for item in library}
    plan = generate_workout_plan(
        goal=goal,
        experience_level=exp_level,
        injury_regions=injuries,
        available_equipment=equipment,
        catalog={
            exercise_id: Exercise(item["name"], item["avoid_if"], item["equipment"])
            for exercise_id, item in by_id.items()
        },
        complete=complete,
        days_per_week=days_per_week,
    )

    profile_goal_label = str(profile.get("goal") or GOALS.get(goal) or "").strip()
    level_safe_catalog = [
        item for item in library
        if item.get("difficulty") in allowed_diffs
        and injuries.isdisjoint(item.get("avoid_if") or [])
        and set(item.get("equipment") or []).issubset(equipment)
    ]

    schedule = []
    for day in plan["days"]:
        exercises = []
        used_day_ids: set[str] = set()
        for prescription in day["exercises"]:
            chosen_presc = dict(prescription)
            orig_item = by_id.get(chosen_presc["exercise_id"])
            if (
                orig_item
                and orig_item.get("difficulty") not in allowed_diffs
                and level_safe_catalog
            ):
                reps = compatible_replacements(
                    orig_item,
                    level_safe_catalog,
                    available_equipment=equipment,
                    limitations=injuries,
                    exclude_ids=used_day_ids,
                )
                pool = reps or [c for c in level_safe_catalog if c["id"] not in used_day_ids] or level_safe_catalog
                chosen_presc["exercise_id"] = pool[0]["id"]
                if chosen_presc.get("alternative") and chosen_presc["alternative"]["exercise_id"] == chosen_presc["exercise_id"]:
                    chosen_presc["alternative"] = None
            used_day_ids.add(chosen_presc["exercise_id"])
            exercise = _schedule_exercise(chosen_presc, by_id)
            alternative = chosen_presc["alternative"]
            exercise["ai_alternative"] = _schedule_exercise(alternative, by_id) if alternative else None
            exercises.append(exercise)
        focus, ai_reason = _derive_day_focus_and_reason(exercises, by_id, goal, profile_goal_label)
        schedule.append({
            "day": DEFAULT_DAYS[day["day"] - 1],
            "focus": focus,
            "is_rest": not exercises,
            "ai_reason": ai_reason,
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
