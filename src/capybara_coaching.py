"""Build Capybara's schedule proposals and factual answers from FitSense data."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from itertools import combinations

from src.adaptive_weekly_plan import DAYS, muscle_tags, recovery_warnings
from src.capybara_actions import ActionError, validate_schedule
from src.exercise_library import resolve_exercise
from src.muscle_recovery import compute_muscle_recovery
from src.progress_analytics import compute_streak, last_qualified_workout_date


def _editable(day, index, first_index):
    return index >= first_index and not (
        day.get("is_completed") or day.get("workout_status") in {"completed", "in_progress", "abandoned"}
    )


def review_workout_exercises(schedule, catalog, today, *, legs=False):
    index = today.weekday()
    day = schedule[index]
    if day.get("is_rest"):
        return schedule, [], "Hôm nay là ngày nghỉ, nên lịch không có bài cần rà."
    if not _editable(day, index, index):
        return schedule, [], "Buổi hôm nay đã bắt đầu hoặc hoàn thành. Capy giữ nguyên buổi này."

    updated = deepcopy(schedule)
    changes = []
    affected_exercises = []
    unknown_exercises = []
    kept_exercises = []
    previous = day.get("temporary_capybara_skips") or {}
    skipped = list(previous.get("exercises", []))
    skipped_positions = {item["position"] for item in skipped}
    muscles = {"quads", "hamstrings", "calves", "glutes", "hip_flexors"} if legs else {"shoulders"}
    position = -1
    for exercise in day["exercises"]:
        position += 1
        while position in skipped_positions:
            position += 1
        name = exercise.get("name") or exercise.get("id") or "Bài chưa có tên"
        entry = resolve_exercise(exercise.get("id") or name, catalog)
        tagged = entry and not muscles.isdisjoint(entry["primary_muscles"] + entry["secondary_muscles"])
        inferred = not legs and not entry and "shoulder" in muscle_tags({"exercises": [exercise]})
        if not entry and not inferred:
            unknown_exercises.append(name)
        if tagged or inferred:
            affected_exercises.append(name)
            skipped.append({"position": position, "exercise": exercise})
            changes.append({"target_day": day["day"], "old_exercise": exercise, "new_exercise": None, "status": "skip_today"})
        else:
            kept_exercises.append(exercise)
    if changes:
        updated[index]["exercises"] = deepcopy(kept_exercises)
        updated[index]["temporary_capybara_skips"] = {
            "exercises": deepcopy(sorted(skipped, key=lambda item: item["position"])),
            "focus": previous.get("focus", day.get("focus")),
        }
        if not kept_exercises:
            updated[index]["is_rest"] = True
            updated[index]["focus"] = "Nghỉ hôm nay"

    area = "chân" if legs else "vai"
    if affected_exercises:
        summary = f"Buổi hôm nay có các bài dùng {area}: {', '.join(affected_exercises)}."
        if not legs:
            summary += " Thư viện chưa có dữ liệu thay bài đủ tin cậy cho vai."
    else:
        summary = f"Capy chưa tìm thấy bài được gắn nhóm cơ {area} trong buổi {day['day']}."
    if unknown_exercises:
        summary += f" Các bài chưa đủ dữ liệu để rà: {', '.join(unknown_exercises)}."
    if changes:
        summary += " Bạn có thể xem và xác nhận tạm bỏ các bài đã đánh dấu khỏi buổi hôm nay."
        if not kept_exercises:
            summary += " Nếu áp dụng, buổi hôm nay sẽ chuyển thành ngày nghỉ."
    return updated, changes, summary


def schedule_rest_days(
    schedule,
    count,
    keep_day,
    first_index,
    week_start,
    history,
    *,
    train_days=None,
    specific_rest_days=None,
):
    validate_schedule(schedule)
    updated = deepcopy(schedule)
    editable = {i for i, day in enumerate(updated) if _editable(day, i, first_index)}

    def _diff():
        validate_schedule(updated)
        return updated, [
            {"target_day": before["day"], "old_day": before, "new_day": after}
            for before, after in zip(schedule, updated)
            if before != after
        ]

    if train_days is not None:
        normalized_train: list[int] = []
        for day_name in train_days:
            if day_name not in DAYS:
                raise ActionError("Ngày muốn tập không hợp lệ.")
            idx = DAYS.index(day_name)
            if idx not in normalized_train:
                normalized_train.append(idx)
        target_train = set(normalized_train)

        # Ensure every requested training day has a real workout (relocating from days becoming rest if needed).
        donors = [
            i for i in sorted(editable)
            if i not in target_train and not updated[i].get("is_rest") and updated[i].get("exercises")
        ]
        for idx in normalized_train:
            if not updated[idx].get("is_rest") and updated[idx].get("exercises"):
                continue
            if idx not in editable:
                raise ActionError(
                    f"{DAYS[idx]} đã qua hoặc buổi tập đã kết thúc nên không thể sắp lại. Bạn có muốn thử tuần sau không?"
                )
            if donors:
                donor = donors.pop(0)
                workout = deepcopy(updated[donor])
                updated[idx] = {**workout, "day": DAYS[idx]}
                updated[donor] = _rest_day(DAYS[donor])
            elif not _split_workout(updated, idx, editable, week_start, history):
                fallback = next(
                    (day for day in schedule if not day.get("is_rest") and day.get("exercises")),
                    None,
                )
                if fallback is None:
                    raise ActionError(
                        f"Lịch hiện tại chưa có bài tập để gán vào {DAYS[idx]}. Bạn có thể thêm bài ở mục Kế hoạch."
                    )
                updated[idx] = {
                    "day": DAYS[idx],
                    "is_rest": False,
                    "focus": fallback.get("focus") or "Buổi tập trong tuần",
                    "exercises": deepcopy(fallback["exercises"]),
                }

        for i in sorted(editable):
            if i not in target_train and not updated[i].get("is_rest"):
                updated[i] = _rest_day(DAYS[i])
        return _diff()

    if specific_rest_days:
        rest_targets: list[int] = []
        for day_name in specific_rest_days:
            if day_name not in DAYS:
                raise ActionError("Ngày muốn nghỉ không hợp lệ.")
            idx = DAYS.index(day_name)
            if idx not in rest_targets:
                rest_targets.append(idx)
        rest_target_set = set(rest_targets)
        for idx in rest_targets:
            if updated[idx].get("is_rest"):
                continue
            if idx not in editable:
                raise ActionError(
                    f"{DAYS[idx]} đã qua hoặc buổi tập đã bắt đầu nên không thể đổi thành ngày nghỉ. Bạn có muốn thử tuần sau không?"
                )
            updated[idx] = _rest_day(DAYS[idx])

        if count is not None:
            rest_indices = [i for i, day in enumerate(updated) if day.get("is_rest")]
            if len(rest_indices) < count:
                options = [i for i in sorted(editable, reverse=True) if not updated[i].get("is_rest")]
                missing = count - len(rest_indices)
                if len(options) < missing:
                    raise ActionError("Tuần này không còn đủ ngày có thể đổi. Bạn có muốn thử tuần sau không?")
                for i in options[:missing]:
                    updated[i] = _rest_day(DAYS[i])
            elif len(rest_indices) > count:
                to_open = len(rest_indices) - count
                for destination in (i for i in rest_indices if i in editable and i not in rest_target_set):
                    if to_open == 0:
                        break
                    if _split_workout(updated, destination, editable, week_start, history):
                        to_open -= 1
        return _diff()

    if keep_day is not None and keep_day not in DAYS:
        raise ActionError("Ngày muốn giữ nghỉ không hợp lệ.")
    keep_index = DAYS.index(keep_day) if keep_day else None

    if keep_index is not None and not updated[keep_index].get("is_rest"):
        if keep_index not in editable:
            raise ActionError("Ngày nghỉ bạn chọn đã qua hoặc buổi tập đã bắt đầu. Hãy chọn ngày khác.")
        spare = next((i for i in sorted(editable) if updated[i].get("is_rest")), None)
        if spare is None:
            raise ActionError("Lịch chưa có ngày trống để chuyển buổi của ngày bạn muốn nghỉ.")
        workout = updated[keep_index]
        updated[spare] = {**workout, "day": DAYS[spare]}
        updated[keep_index] = _rest_day(DAYS[keep_index])

    rest_indices = [i for i, day in enumerate(updated) if day.get("is_rest")]
    if count == 7:
        for i in sorted(editable):
            if not updated[i].get("is_rest"):
                updated[i] = _rest_day(DAYS[i])
        return _diff()

    if len(rest_indices) < count:
        options = [i for i in sorted(editable, reverse=True) if not updated[i].get("is_rest")]
        missing = count - len(rest_indices)
        if len(options) < missing:
            raise ActionError("Tuần này không còn đủ ngày có thể đổi. Bạn có muốn thử tuần sau không?")
        for i in options[:missing]:
            updated[i] = _rest_day(DAYS[i])
    else:
        to_open = len(rest_indices) - count
        for destination in (i for i in rest_indices if i in editable and i != keep_index):
            if to_open == 0:
                break
            if _split_workout(updated, destination, editable, week_start, history):
                to_open -= 1

    if sum(bool(day.get("is_rest")) for day in updated) != count:
        raise ActionError("Capy chưa chia được buổi tập phù hợp với các ngày còn trống và thông tin hồi phục. Bạn có muốn chọn thêm ngày nghỉ hoặc thử tuần sau không?")
    return _diff()


def _rest_day(day):
    return {"day": day, "is_rest": True, "focus": "Nghỉ ngơi phục hồi", "exercises": []}


def _split_workout(schedule, destination, editable, week_start, history):
    best = None
    for source in sorted(editable):
        original = schedule[source]
        exercises = original["exercises"]
        if original.get("is_rest") or len(exercises) < 2 or any(ex.get("paused") for ex in exercises):
            continue
        for pos, exercise in enumerate(exercises):
            receiving = {
                "day": DAYS[destination], "is_rest": False, "focus": f"Tách từ {DAYS[source]}",
                "exercises": [exercise],
            }
            remaining = {**original, "exercises": exercises[:pos] + exercises[pos + 1:]}
            if recovery_warnings(receiving, week_start + timedelta(days=destination), history, schedule):
                continue
            if recovery_warnings(remaining, week_start + timedelta(days=source), history, schedule):
                continue
            trial = list(schedule)
            trial[source], trial[destination] = remaining, receiving
            # Prefer keeping groups apart on nearby days and leave prescriptions as written.
            overlap = sum(
                len(muscle_tags(trial[i]) & muscle_tags(trial[j])) * (3 - (j - i))
                for i, j in combinations(range(7), 2)
                if j - i < 3 and {source, destination} & {i, j}
            )
            key = (overlap, -abs(source - destination), source, pos)
            if best is None or key < best[0]:
                best = key, source, remaining, receiving
    if best is None:
        return False
    _, source, remaining, receiving = best
    schedule[source], schedule[destination] = remaining, receiving
    return True


def workout_brief(schedule, workouts, evaluations, catalog, today, *, restrictions=None):
    day = schedule[today.weekday()]
    if day.get("is_rest"):
        opening = f"Hôm nay ({day['day']}) là ngày nghỉ theo giáo án."
    else:
        names = [
            str(exercise.get("name") or exercise.get("id") or "Bài tập")
            + (" (tạm ngừng)" if exercise.get("paused") else "")
            for exercise in day["exercises"]
        ]
        opening = f"Hôm nay ({day['day']}) trong lịch có: {', '.join(names) or 'chưa có bài tập'}."
    recovery = compute_muscle_recovery(
        workouts,
        evaluations,
        catalog=catalog,
        now=datetime.combine(today, datetime.now().time()),
        restrictions=restrictions,
    )
    injured = [row["short_name"] for row in recovery if row.get("is_injured") or row.get("tier") == "injured"]
    if not (workouts or evaluations):
        if injured:
            return (
                f"{opening} Heatmap đang khóa bảo vệ nhóm cơ chấn thương: {', '.join(injured)}. "
                "Chưa có dữ liệu buổi tập gần đây để tính thêm đồng hồ hồi phục."
            )
        return f"{opening} Chưa có dữ liệu buổi tập để tính hồi phục."
    unfinished = [
        f"{row['short_name']} ({row['countdown_text'].lower()})"
        for row in recovery
        if not (row.get("is_injured") or row.get("tier") == "injured") and row["remaining_seconds"] > 0
    ]
    parts = [opening]
    if injured:
        parts.append(f"Đang bảo vệ do chấn thương: {', '.join(injured)}.")
    if unfinished:
        parts.append(f"Heatmap đang ghi nhận còn hồi phục: {', '.join(unfinished)}.")
    elif not injured:
        parts.append("Không còn đồng hồ hồi phục đang chạy trên Heatmap.")
    return " ".join(parts)


def weekly_review(schedule, history, today):
    monday = today - timedelta(days=today.weekday())
    completed = sum(
        _within_week(workout.get("actual_date"), monday, today)
        and workout.get("status", "completed") == "completed"
        for workout in history
    )
    streak = compute_streak(history, reference_date=today, weekly_schedule=schedule)
    latest = last_qualified_workout_date(history, reference_date=today)
    summary = (
        f"Tuần này bạn đã hoàn thành {completed} buổi. "
        f"Chuỗi hiện tại là {streak['current_streak_days']} ngày, dài nhất {streak['longest_streak_days']} ngày."
    )
    if not streak["current_streak_days"]:
        if latest:
            summary += f" Buổi gần nhất đủ điều kiện là {latest:%d/%m}. Lịch nghỉ được tính khi kiểm tra các ngày gián đoạn."
        else:
            summary += " Chưa có buổi nào đủ điều kiện ghi chuỗi."
        summary += " Một buổi hoàn thành có rep được tính khi đạt ít nhất 50% hoặc đủ 10 phút vận động."
    return summary


def _within_week(value, monday, today):
    try:
        return monday <= date.fromisoformat(value) <= today
    except (ValueError, TypeError):
        return False
