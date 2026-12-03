"""Module Đánh giá Sau Buổi tập & Thích ứng Thể lực (Evaluation View - SCRUM-22).

Phân hệ CT D7: Post-Workout Evaluation & Adaptive AI (Yêu cầu 69 – 71).
Thu thập điểm gắng sức RPE (thang Borg 1-10, mặc định 5, kèm emoji), mức độ mỏi cơ DOMS,
hiển thị tỷ lệ hoàn thành rho khách quan do AI đối chiếu (cố định), đưa ra lời khuyên phục hồi
(bài tập giãn cơ, giờ nghỉ sinh học, bù nước) và kích hoạt thuật toán Thích ứng Tải trọng (CT 4.4).
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
from typing import Any
import math
import streamlit as st

from src.adaptive_deload import (
    adjust_exercises_for_strategy,
    compute_adaptive_adjustment as select_adaptive_strategy,
    compute_completion_ratio,
    evaluate_post_workout,
    find_next_matching_session,
    scheduled_rest_dates,
)
from src.progress_analytics import (
    compute_streak,
    last_qualified_workout_date,
    qualifies_for_streak,
)
from src.weekly_plan_storage import save_week_state


RPE_DESCRIPTIONS = {
    1: "😌 Rất nhẹ (Gần như không thấy mệt)",
    2: "🙂 Nhẹ nhàng, hít thở rất thoải mái",
    3: "😊 Vừa phải (Bắt đầu làm nóng cơ thể)",
    4: "😉 Hơi thử thách nhẹ, còn rất nhiều sức",
    5: "😤 Vừa sức lý tưởng (Nhịp tập ổn định)",
    6: "😅 Khá mệt nhưng vẫn kiểm soát kỹ thuật tốt",
    7: "😓 Nặng (Cơ bắp bắt đầu mỏi rõ rệt)",
    8: "😫 Rất mệt (Cần tập trung cao độ, thở dốc)",
    9: "🥵 Cực kỳ nặng (Gần ngưỡng chịu đựng tối đa)",
    10: "🤯 Kiệt sức hoàn toàn (Không thể làm thêm 1 rep)",
}

DOMS_SEVERITY_OPTIONS = {
    "normal": "🟢 Bình thường (Căng cơ nhẹ, phục hồi nhanh)",
    "moderate": "🟡 Vừa phải (Mỏi rõ rệt sau bài tập, cần nghỉ ngơi)",
    "intense": "🔴 Đau nhức (Căng cứng khó chịu, cần giãn cơ & chườm)",
}

SATISFACTION_OPTIONS = {
    "very_satisfied": "🌟 Rất hài lòng (Đúng kế hoạch, thể lực sung mãn)",
    "satisfied": "👍 Hài lòng (Hoàn thành tốt các hiệp chính)",
    "neutral": "😐 Bình thường (Đạt yêu cầu tối thiểu)",
    "unsatisfied": "⚡ Cần cải thiện (Đuối sức hoặc đứt quãng)",
}

RECOVERY_RECOMMENDATIONS = {
    "Cơ đùi trước (Quads)": {
        "rest_hours": 48,
        "stretch_name": "Standing Quad Stretch (Giãn cơ đùi trước đứng)",
        "guide": "Đứng thẳng một chân, gập chân kia về sau và dùng tay giữ cổ chân kéo sát mông, giữ 30 giây mỗi bên.",
    },
    "Cơ mông (Glutes)": {
        "rest_hours": 48,
        "stretch_name": "Pigeon Pose / Figure-4 Stretch (Giãn mông chữ 4)",
        "guide": "Nằm ngửa hoặc ngồi gác mắt cá chân lên đùi đối diện, ôm đùi kéo nhẹ về phía ngực, giữ 30–45 giây.",
    },
    "Cơ ngực (Chest)": {
        "rest_hours": 48,
        "stretch_name": "Doorway Chest Stretch (Giãn ngực khung cửa)",
        "guide": "Đặt cẳng tay vuông góc vào mép cửa, bước nhẹ một chân lên trước và xoay người mở rộng lồng ngực 30 giây.",
    },
    "Lưng & Cột sống": {
        "rest_hours": 48,
        "stretch_name": "Cat-Cow & Child's Pose (Tư thế đứa trẻ & Con mèo)",
        "guide": "Quỳ gối hạ mông chạm gót chân, vươn dài hai tay ra phía trước thả lỏng toàn bộ sống lưng trong 45–60 giây.",
    },
    "Khớp gối": {
        "rest_hours": 48,
        "stretch_name": "Calf & Hamstring Gentle Stretch (Thả lỏng bắp chân & gân kheo)",
        "guide": "Ngồi duỗi thẳng chân, nghiêng nhẹ người về phía mũi chân không khóa cứng gối; chườm mát nếu thấy sưng nóng.",
    },
    "Cổ tay": {
        "rest_hours": 24,
        "stretch_name": "Wrist Flexor & Extensor Stretch (Giãn duỗi cổ tay)",
        "guide": "Duỗi thẳng một tay về trước, dùng tay kia bẻ nhẹ các ngón tay ngược về sau rồi gập xuống dưới, 20 giây mỗi chiều.",
    },
    "Không đau mỏi gì đặc biệt": {
        "rest_hours": 24,
        "stretch_name": "Full Body Light Shakeout (Thả lỏng toàn thân & Hít thở sâu)",
        "guide": "Đi bộ chậm 2–3 phút, xoay nhẹ các khớp chính và hít thở sâu bằng cơ hoành để hạ nhịp tim về trạng thái nghỉ.",
    },
}


def format_session_label(result: dict, sid: str = "", index: int = 1) -> str:
    """Định dạng nhãn buổi tập gồm tên buổi tập + thời gian thực (thay cho mã UUID ngắn)."""
    mode_text = (
        "AI Vision"
        if result.get("mode") == "ai"
        else ("Chế độ Tự do" if result.get("mode") == "manual" else str(result.get("mode", "Buổi tập")))
    )
    name = (
        result.get("session_name")
        or result.get("focus")
        or f"Buổi tập {mode_text} #{index}"
    )
    timestamp = (
        result.get("finished_at")
        or result.get("timestamp")
        or result.get("created_at")
        or datetime.now().strftime("%H:%M %d/%m/%Y")
    )
    reps = result.get("reps", result.get("actual_reps", 0))
    return f"{name} · 🕒 {timestamp} ({reps} rep)"


def compute_ai_completion_rate(
    session_state: dict,
    selected_result: dict | None = None,
) -> tuple[float, str, str]:
    """AI tự tính tỉ lệ hoàn thành dựa trên dữ liệu buổi tập thực tế (CT Section 4.4).

    rho = Reps_actual / Reps_planned * 100%
    Trả về: (completion_pct, session_display_label, detail_caption)
    """
    if isinstance(selected_result, dict):
        actual = max(0, int(selected_result.get("reps", selected_result.get("actual_reps", 0))))
        default_target = 66 if selected_result.get("mode") == "manual" else 36
        target = max(1, int(selected_result.get("target_reps", default_target)))
        stored_rate = selected_result.get("completion_rate")
        if (
            isinstance(stored_rate, (int, float))
            and not isinstance(stored_rate, bool)
            and math.isfinite(stored_rate)
            and 0 <= stored_rate <= 100
        ):
            pct = float(stored_rate)
        else:
            pct = compute_completion_ratio(actual, target) * 100
        label = format_session_label(selected_result)
        detail = f"AI đối chiếu dữ liệu buổi tập: {actual}/{target} reps ({selected_result.get('mode', 'ai')})."
        return pct, label, detail

    summary = session_state.get("last_session_summary")
    if isinstance(summary, dict):
        actual = max(0, int(summary.get("actual_reps", summary.get("reps", 0))))
        target = max(1, int(summary.get("target_reps", 36)))
        stored_rate = summary.get("completion_rate")
        if (
            isinstance(stored_rate, (int, float))
            and not isinstance(stored_rate, bool)
            and math.isfinite(stored_rate)
            and 0 <= stored_rate <= 100
        ):
            pct = float(stored_rate)
        else:
            pct = compute_completion_ratio(actual, target) * 100
        label = format_session_label(summary)
        detail = f"AI đối chiếu {actual}/{target} reps ({summary.get('mode', 'HUD')})."
        return pct, label, detail

    workout_session = session_state.get("workout_session")
    if workout_session is not None and getattr(workout_session, "ai_reps", 0) > 0:
        actual = int(workout_session.ai_reps)
        target = 36
        pct = min(100.0, actual * 100.0 / target)
        now_label = datetime.now().strftime("%H:%M %d/%m/%Y")
        return pct, f"Buổi tập AI Vision hiện tại · 🕒 {now_label}", f"AI ghi nhận {actual}/{target} reps từ phiên tập."

    now_label = datetime.now().strftime("%H:%M %d/%m/%Y")
    return 0, f"Chưa ghi nhận dữ liệu buổi tập · 🕒 {now_label}", "Hãy tập qua HUD hoặc Chế độ Tự do để AI chấm tỉ lệ tự động."


def calculate_hydration_advice(duration_sec: int) -> tuple[int, str]:
    """Tính lượng nước bù khoáng khuyến nghị sau buổi tập dựa trên thời lượng vận động."""
    minutes = max(1, duration_sec // 60) if duration_sec else 20
    recommended_ml = min(800, max(300, round(minutes * 18 / 50) * 50))
    advice = (
        f"Uống từng ngụm nhỏ khoảng {recommended_ml}ml nước lọc hoặc nước điện giải "
        f"trong vòng 30 phút sau khi kết thúc buổi tập để bù khoáng và hạ nhiệt cơ thể."
    )
    return recommended_ml, advice


def get_recovery_advice(soreness_list: list[str]) -> list[dict[str, Any]]:
    """Tổng hợp lời khuyên phục hồi và bài tập giãn cơ dựa trên vùng cơ mỏi."""
    if not soreness_list:
        soreness_list = ["Không đau mỏi gì đặc biệt"]
    advice_items = []
    for s in soreness_list:
        info = RECOVERY_RECOMMENDATIONS.get(s, RECOVERY_RECOMMENDATIONS["Không đau mỏi gì đặc biệt"])
        advice_items.append({
            "target": s,
            "rest_hours": info["rest_hours"],
            "stretch_name": info["stretch_name"],
            "guide": info["guide"],
        })
    return advice_items


def _describe_adaptive_strategy(strategy_info: dict[str, Any]) -> dict[str, Any]:
    """Add UI copy to the strategy selected by the shared core helper."""
    strategy = strategy_info["strategy"]
    if strategy == "deload":
        return {
            **strategy_info,
            "title": "🩹 Khuyến nghị Giảm tải (Deload Strategy -15%) 📉",
            "action": (
                "AI phát hiện bạn đã đuối sức hoặc gặp thử thách nặng. "
                "Tự động giảm 15% số reps (hoặc bớt 1 set) và tăng thời gian nghỉ giữa hiệp thêm 15 giây "
                "cho buổi tiếp theo để phục hồi hệ thần kinh và bảo vệ khớp!"
            ),
            "badge_type": "error",
        }
    if strategy == "minor_deload":
        return {
            **strategy_info,
            "title": "🛡️ Khuyến nghị Giảm nhẹ Củng cố Thể lực (-5%) 📉",
            "action": (
                "Khối lượng tập vừa qua hơi vượt ngưỡng nhẹ. "
                "Tự động tinh chỉnh giảm nhẹ -5% số reps và tập trung chuẩn hóa kỹ thuật form động tác "
                "trước khi tăng tải ở chu kỳ kế tiếp."
            ),
            "badge_type": "warning",
        }
    if strategy == "overload":
        return {
            **strategy_info,
            "title": "🚀 Khuyến nghị Tăng tiến Tải trọng (Progressive Overload +10%) 🔥",
            "action": (
                "Xuất sắc! Bạn hoàn thành xuất sắc giáo án với cảm giác thể lực rất sung sức. "
                "Tự động tăng 2 reps/set hoặc đề xuất bài tập biến thể nâng cao cho buổi sau để bứt phá giới hạn!"
            ),
            "badge_type": "success",
        }
    return {
        **strategy_info,
        "title": "⚖️ Khuyến nghị Giữ nguyên Nhịp độ (Optimal Maintenance) 😊",
        "action": (
            "Hiệu suất vận động của bạn đạt điểm cân bằng sinh học hoàn hảo! "
            "Duy trì nguyên khối lượng và nhịp tập hiện tại để xây dựng nền tảng thể lực bền vững."
        ),
        "badge_type": "info",
    }


def compute_adaptive_adjustment(rho: float, rpe: int) -> dict[str, Any]:
    """Select the core strategy and attach its Streamlit presentation copy."""
    if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not math.isfinite(rho):
        raise ValueError("rho must be a finite number.")
    completion_ratio = compute_completion_ratio(min(100.0, max(0.0, rho)), 100.0)
    return _describe_adaptive_strategy(select_adaptive_strategy(completion_ratio, rpe))


def apply_adaptive_adjustment_to_schedule(
    schedule: list[dict],
    strategy_info: dict[str, Any],
    source_exercises: list[dict] | None = None,
    source_date: date | None = None,
) -> tuple[list[dict], int]:
    """Adjust matching exercises in the next planned session for the same muscle group."""
    if not isinstance(schedule, list):
        return schedule, 0

    updated = deepcopy(schedule)
    strategy = strategy_info.get("strategy", "maintenance")
    multiplier = strategy_info.get("multiplier", 1.0)

    if strategy == "maintenance" or multiplier == 1.0:
        return updated, 0
    if not source_exercises:
        return updated, 0

    target = find_next_matching_session(
        updated,
        source_exercises,
        source_date or date.today(),
    )
    if target is None:
        return updated, 0

    day_index, exercise_indexes = target
    day_exercises = updated[day_index].get("exercises", [])
    original = [deepcopy(day_exercises[index]) for index in exercise_indexes]
    adjusted = adjust_exercises_for_strategy(
        original,
        strategy,
        multiplier,
        strategy_info.get("rep_delta", 0),
    )
    for exercise_index, adjusted_exercise in zip(exercise_indexes, adjusted):
        day_exercises[exercise_index] = adjusted_exercise
    return updated, sum(before != after for before, after in zip(original, adjusted))


def check_is_streak_earned(
    rho: float | None,
    duration_sec: int,
    is_completed: bool = False,
    completed_reps: int = 0,
    status: str | None = None,
) -> bool:
    """Kiểm tra điều kiện tích lũy/bảo toàn chuỗi Streak theo CT Section 4.5.

    Is_Streak_Earned = True nếu (rho >= 50%) OR (T_active >= 600 giây)

    Tham số is_completed được giữ để tương thích API cũ nhưng không tự động
    cấp Streak nếu không thỏa một trong hai điều kiện tối thiểu.
    """
    result_status = status or ("completed" if is_completed else "abandoned")
    return qualifies_for_streak(rho, duration_sec, completed_reps, result_status)


def has_workout_on_date(results: dict | None, target_date: date | None = None) -> bool:
    """Chỉ trả True nếu trong `results` có buổi tập thực sự diễn ra đúng ngày `target_date`."""
    if not isinstance(results, dict) or not results:
        return False
    today = target_date or date.today()
    iso_today = today.isoformat()
    vn_today = today.strftime("%d/%m/%Y")
    for item in results.values():
        if not isinstance(item, dict):
            continue
        if item.get("actual_date") == iso_today:
            return True
        for ts_key in ("finished_at", "timestamp", "created_at"):
            ts_val = str(item.get(ts_key, ""))
            if vn_today in ts_val:
                return True
    return False


def _build_streamlit_streak_history(session_state: dict) -> list[dict[str, Any]]:
    results = session_state.get("workout_results", {})
    events = session_state.get("workout_event_history", [])
    if not isinstance(results, dict) or not isinstance(events, list):
        return []

    history = []
    for event in events:
        if not isinstance(event, dict):
            continue
        session_id = str(event.get("session_id", ""))
        result = results.get(session_id, {})
        if not isinstance(result, dict):
            result = {}

        reps = event.get("reps", result.get("completed_reps", result.get("reps", 0)))
        if isinstance(reps, str) and reps.isascii() and reps.isdigit():
            reps = int(reps)
        if type(reps) is not int or reps < 0:
            reps = 0

        completion_rate = result.get("completion_rate", event.get("completion_rate"))
        if completion_rate is None:
            target_reps = result.get("target_reps")
            if type(target_reps) is int and target_reps > 0:
                completion_rate = compute_completion_ratio(reps, target_reps) * 100

        duration = result.get(
            "active_seconds",
            result.get("duration_sec", result.get("duration_seconds", 0)),
        )
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or duration < 0
        ):
            duration = 0

        history.append({
            "session_id": session_id,
            "actual_date": event.get("actual_date"),
            "completion_rate": completion_rate,
            "active_seconds": duration,
            "reps": reps,
            "status": result.get("status", event.get("status")),
        })
    return history


def render_evaluation_view():
    """Hiển thị Màn hình Đánh giá toàn diện sau buổi tập (Post-Workout Evaluation - SCRUM-22)."""
    st.header("📝 Đánh giá Sau Buổi tập & Tối ưu Thích ứng Thể lực")
    st.caption(
        "AI tự động đối chiếu tỉ lệ hoàn thành rho, thu thập điểm gắng sức Borg RPE (1-10) "
        "và mỏi cơ DOMS để điều chỉnh tải trọng buổi tập kế tiếp."
    )

    results = st.session_state.get("workout_results", {})
    result = None
    selected_id = None

    # Kiểm tra ngày nghỉ phục hồi (Rest Day) & điều kiện hiển thị
    schedule = st.session_state.get("weekly_schedule")
    from src.adaptive_weekly_plan import DAYS
    today_name = DAYS[datetime.now().weekday()]
    today_plan = next((d for d in schedule if d.get("day") == today_name), None) if isinstance(schedule, list) else None
    is_today_rest = bool(today_plan.get("is_rest") or not today_plan.get("exercises")) if today_plan else False
    has_workout_today = bool(st.session_state.get("has_worked_out_today", False)) or has_workout_on_date(results)

    if is_today_rest and not has_workout_today:
        st.info(
            f"🛌 **Hôm nay là Ngày Nghỉ Phục Hồi Sinh Học ({today_name})**\n\n"
            "💡 **Bạn muốn tập hôm nay?** Hãy vào tab **Kế hoạch** để đổi giáo án sang có bài tập."
        )
        return

    if isinstance(results, dict) and results:
        ids = list(reversed(results))
        selected_id = st.selectbox(
            "Buổi tập cần đánh giá (Tên & Thời gian thực):",
            ids,
            format_func=lambda sid: format_session_label(results[sid], sid=sid),
            key="review_session_id",
        )
        result = results[selected_id]

    exercises_list = result.get("exercises", []) if isinstance(result, dict) else []
    scope_mode = "session"
    selected_exercise = None

    if len(exercises_list) > 1:
        scope_choice = st.radio(
            "Phạm vi khảo sát:",
            options=["📋 Toàn bộ Buổi tập", "🎯 Chi tiết Từng Bài tập trong buổi"],
            horizontal=True,
            key="eval_scope_choice",
        )
        if scope_choice == "🎯 Chi tiết Từng Bài tập trong buổi":
            scope_mode = "exercise"
            ex_options = list(range(len(exercises_list)))
            selected_idx = st.selectbox(
                "Chọn bài tập trong buổi để đánh giá:",
                ex_options,
                format_func=lambda i: f"Bài {i+1}: {exercises_list[i]['name']} ({exercises_list[i].get('reps', 0)} reps · AI: {exercises_list[i].get('completion_rate', 100)}%)",
                key="eval_selected_ex_idx",
            )
            selected_exercise = exercises_list[selected_idx]

    # Tính toán thông số buổi tập hoặc bài tập
    if selected_exercise:
        stored_rate = selected_exercise.get("completion_rate")
        completion_rate = (
            float(stored_rate)
            if isinstance(stored_rate, (int, float))
            and not isinstance(stored_rate, bool)
            and math.isfinite(stored_rate)
            and 0 <= stored_rate <= 100
            else 100.0
        )
        reps_done = int(selected_exercise.get("reps", 0))
        session_label = f"{selected_exercise['name']} ({format_session_label(result)})"
        session_detail = f"AI đối chiếu bài tập riêng: {reps_done}/{selected_exercise.get('target_reps', reps_done)} reps."
    else:
        completion_rate, session_label, session_detail = compute_ai_completion_rate(
            st.session_state, selected_result=result
        )
        reps_done = result.get("reps", 0) if result else 0

    raw_dur = None
    if isinstance(result, dict):
        raw_dur = result.get("duration_seconds")
        if raw_dur is None:
            raw_dur = result.get("duration_sec")
    duration_sec = max(0, int(raw_dur)) if raw_dur is not None else 0
    minutes = duration_sec // 60
    seconds = duration_sec % 60
    calories = result.get("calories", round(reps_done * 0.4 + 45.0, 1)) if result else round(reps_done * 0.4 + 45.0, 1)

    # Bảng tóm tắt thành tích buổi tập (Yêu cầu 69)
    with st.container(border=True):
        st.subheader("📊 Bảng Tóm tắt Thành tích (AI Performance Summary)")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("🏋️ Reps thực hiện", f"{reps_done} reps")
        m2.metric("⏱️ Thời gian tập", f"{minutes}p {seconds}s")
        m3.metric("🔥 Calo tiêu hao", f"{calories} kcal")
        m4.metric("🤖 Tỉ lệ hoàn thành mục tiêu (ρ)", f"{completion_rate}%")

        st.progress(
            max(0.0, min(1.0, completion_rate / 100.0)),
            text=f"🔒 AI Verified: {session_detail}",
        )


    col1, col2 = st.columns([1.2, 1], gap="medium")

    with col1:
        st.subheader("1. Khảo sát Cảm nhận & Mỏi cơ Sau Buổi tập")

        rpe = st.select_slider(
            "Thang đo Mức độ Gắng sức RPE (Borg Scale 1 - 10):",
            options=list(range(1, 11)),
            value=5,
            help="1: Rất nhẹ 😌 -> 5: Vừa sức 😤 -> 8: Rất mệt 😫 -> 10: Kiệt sức 🤯.",
        )

        st.info(f"📊 Mức RPE {rpe}/10: **{RPE_DESCRIPTIONS.get(rpe)}**")

        muscle_soreness = st.multiselect(
            "Bộ phận cảm thấy mỏi hoặc căng cơ nhiều nhất (DOMS):",
            options=[
                "Cơ đùi trước (Quads)",
                "Cơ mông (Glutes)",
                "Cơ ngực (Chest)",
                "Lưng & Cột sống",
                "Khớp gối",
                "Cổ tay",
                "Không đau mỏi gì đặc biệt",
            ],
            default=["Không đau mỏi gì đặc biệt"],
        )

        doms_severity_key = st.radio(
            "Mức độ mỏi cơ cục bộ:",
            options=list(DOMS_SEVERITY_OPTIONS.keys()),
            format_func=lambda k: DOMS_SEVERITY_OPTIONS[k],
            index=1,
            horizontal=True,
        )

        satisfaction_key = st.radio(
            "Mức độ hài lòng về buổi tập vừa qua:",
            options=list(SATISFACTION_OPTIONS.keys()),
            format_func=lambda k: SATISFACTION_OPTIONS[k],
            index=1,
            horizontal=True,
        )

        user_note = st.text_area(
            "Ghi chú cảm xúc & thể trạng cá nhân (tùy chọn):",
            placeholder="Ví dụ: Hôm nay cơ đùi trước căng mỏi rất đã, kỹ thuật xuống sâu ổn định 💪...",
        )

        auto_apply = st.checkbox(
            "✨ Tự động áp dụng khuyến nghị Adaptive AI vào Kế hoạch tuần tới",
            value=True,
            help="Khi chọn, bài cùng nhóm cơ ở buổi kế tiếp chưa hoàn thành sẽ được điều chỉnh theo CT 4.4.",
        )

        if st.button("💾 Gửi Đánh giá & Xem Đề xuất AI", type="primary", use_container_width=True):
            streak_history = _build_streamlit_streak_history(st.session_state)
            selected_record = next(
                (record for record in streak_history if record["session_id"] == str(selected_id)),
                None,
            )
            source_date = date.today()
            source_date_value = (
                selected_record.get("actual_date")
                if selected_record
                else result.get("actual_date") if isinstance(result, dict) else None
            )
            if source_date_value:
                try:
                    source_date = date.fromisoformat(str(source_date_value))
                except ValueError:
                    pass

            session_rate = (
                selected_record.get("completion_rate")
                if selected_record
                else result.get("completion_rate") if isinstance(result, dict) else None
            )
            streak_reps = (
                selected_record.get("reps", 0)
                if selected_record
                else result.get("completed_reps", result.get("reps", 0))
                if isinstance(result, dict)
                else reps_done
            )
            if isinstance(streak_reps, str) and streak_reps.isascii() and streak_reps.isdigit():
                streak_reps = int(streak_reps)
            if type(streak_reps) is not int or streak_reps < 0:
                streak_reps = 0

            streak_status = (
                selected_record.get("status")
                if selected_record
                else result.get("status") if isinstance(result, dict) else None
            )
            if streak_status not in ("completed", "abandoned"):
                streak_status = "abandoned"
            if session_rate is not None and (
                isinstance(session_rate, bool)
                or not isinstance(session_rate, (int, float))
                or not math.isfinite(session_rate)
                or not 0 <= session_rate <= 100
            ):
                streak_status = "abandoned"
                session_rate = 0.0
            streak_ratio = (
                float(session_rate) / 100 if session_rate is not None else 0.0
            )

            previous_history = []
            for record in streak_history:
                try:
                    record_date = date.fromisoformat(str(record.get("actual_date", "")))
                except (TypeError, ValueError):
                    continue
                if record_date < source_date:
                    previous_history.append(record)
            previous_date = source_date - timedelta(days=1)
            schedule = st.session_state.get("weekly_schedule")
            last_qualified_date = last_qualified_workout_date(
                previous_history, previous_date
            )
            current_streak = compute_streak(
                previous_history,
                previous_date,
                schedule if isinstance(schedule, list) else None,
            )["current_streak_days"]
            rest_dates = scheduled_rest_dates(
                schedule if isinstance(schedule, list) else None,
                last_qualified_date + timedelta(days=1) if last_qualified_date else source_date,
                source_date,
            )

            source_exercises = (
                [selected_exercise]
                if selected_exercise
                else result.get("exercises", []) if isinstance(result, dict) else []
            )
            schedule_target = (
                find_next_matching_session(schedule, source_exercises, source_date)
                if auto_apply and isinstance(schedule, list) and source_exercises
                else None
            )
            next_exercises = []
            if schedule_target is not None:
                day_index, exercise_indexes = schedule_target
                next_exercises = [
                    deepcopy(schedule[day_index]["exercises"][index])
                    for index in exercise_indexes
                ]

            post_workout = evaluate_post_workout(
                actual_volume=completion_rate,
                planned_volume=100.0,
                rpe=rpe,
                active_minutes=duration_sec / 60,
                current_streak=current_streak,
                last_qualified_date=last_qualified_date,
                current_date=source_date,
                exercises=next_exercises,
                completed_reps=streak_reps,
                status=streak_status,
                scheduled_rest_days=rest_dates,
                streak_completion_ratio=streak_ratio,
            )
            if source_date == date.today() and post_workout["streak_result"]["qualified"]:
                st.session_state["has_worked_out_today"] = True

            # 2. Tính toán khuyến nghị thích ứng tải trọng
            strategy_info = _describe_adaptive_strategy(post_workout["strategy"])
            if selected_exercise:
                substitute = selected_exercise.get("substitute") or "biến thể nhẹ hơn"
                if strategy_info["strategy"] in ("deload", "minor_deload"):
                    strategy_info["title"] = f"Khuyến nghị Tối ưu Động tác ({selected_exercise['name']}) 🔄"
                    strategy_info["action"] = (
                        f"Phát hiện động tác có tải trọng cao hoặc mỏi rõ rệt (RPE {rpe}/10). "
                        f"Buổi tới AI đề xuất chuyển sang biến thể nhẹ hơn: {substitute} để phục hồi khớp & bảo vệ cơ!"
                    )
                    strategy_info["badge_type"] = "warning"
                elif strategy_info["strategy"] == "overload":
                    strategy_info["title"] = f"Khuyến nghị Tăng tiến Động tác ({selected_exercise['name']}) 🔥"
                    strategy_info["action"] = (
                        f"Xuất sắc! Bạn làm chủ kỹ thuật {selected_exercise['name']} hoàn hảo (RPE {rpe}/10). "
                        f"Buổi sau đề xuất tăng 2 reps/set hoặc thử thách biến thể nâng cao để bứt phá!"
                    )
                    strategy_info["badge_type"] = "success"

            recovery_items = get_recovery_advice(muscle_soreness)
            hyd_ml, hyd_text = calculate_hydration_advice(duration_sec)

            eval_key = f"{selected_id}_{selected_exercise['id']}" if (selected_id and selected_exercise) else (selected_id or "current")
            eval_record = {
                "session_id": selected_id or "current",
                "session_label": session_label,
                "scope": "exercise" if selected_exercise else "session",
                "exercise_id": selected_exercise.get("id") if selected_exercise else None,
                "exercise_name": selected_exercise.get("name") if selected_exercise else None,
                "completion_rate": completion_rate,
                "rpe": rpe,
                "rpe_desc": RPE_DESCRIPTIONS.get(rpe),
                "soreness": muscle_soreness,
                "doms_severity": doms_severity_key,
                "satisfaction": satisfaction_key,
                "note": user_note,
                "auto_apply": auto_apply,
                "strategy": strategy_info,
                "recovery_items": recovery_items,
                "hydration_ml": hyd_ml,
                "hydration_text": hyd_text,
                "submitted_at": datetime.now().strftime("%H:%M %d/%m/%Y"),
            }

            st.session_state["last_eval"] = eval_record
            if "evaluations_by_session" not in st.session_state:
                st.session_state["evaluations_by_session"] = {}
            st.session_state["evaluations_by_session"][eval_key] = eval_record

            # Lưu vào danh sách lịch sử đánh giá CSDL
            eval_history = st.session_state.setdefault("evaluation_history", [])
            eval_history.insert(0, eval_record)

            # Cập nhật kết quả buổi tập hoặc bài tập nếu có
            if selected_exercise:
                selected_exercise["rpe"] = rpe
            elif result is not None:
                result["rpe"] = rpe
                result["evaluation"] = eval_record

            # 3. Tự động áp dụng vào kế hoạch tuần nếu người dùng đồng ý (cho session scope)
            modified_count = 0
            if auto_apply:
                if isinstance(schedule, list):
                    updated_schedule, modified_count = apply_adaptive_adjustment_to_schedule(
                        schedule,
                        strategy_info,
                        source_exercises=source_exercises,
                        source_date=source_date,
                    )
                    st.session_state["weekly_schedule"] = updated_schedule
                    save_week_state(st.session_state)

            if modified_count > 0:
                st.success(
                    f"🎉 Đã ghi nhận phản hồi vào hồ sơ thể lực và tự động điều chỉnh {modified_count} "
                    f"bài tập trong Kế hoạch tuần! CappyHeo đang đồng hành cùng bạn nhé 🥰"
                )
            else:
                st.success("🎉 Đã ghi nhận phản hồi vào hồ sơ thể lực thành công! CappyHeo rất tự hào về bạn 🥰")

    with col2:
        st.subheader("2. Khuyến nghị Tự động của Adaptive AI")

        eval_key = f"{selected_id}_{selected_exercise['id']}" if (selected_id and selected_exercise) else (selected_id or "current")
        eval_by_session = st.session_state.get("evaluations_by_session", {})
        current_session_eval = eval_by_session.get(eval_key) if eval_key else st.session_state.get("last_eval")

        if not current_session_eval:
            target_scope_name = f"Bài tập '{selected_exercise['name']}'" if selected_exercise else "Buổi tập này"
            st.info(
                f"ℹ️ **{target_scope_name} chưa gửi khảo sát đánh giá.**\n\n"
                "Khung khuyến nghị và bài tập phục hồi sẽ tự động hiển thị sau khi bạn chọn mức RPE, "
                "nhóm cơ mỏi bên cạnh và bấm **💾 Gửi Đánh giá & Cập nhật Kế hoạch**!"
            )

        else:
            comp = current_session_eval.get("completion_rate", completion_rate)
            user_rpe = current_session_eval.get("rpe", rpe)
            soreness_selected = current_session_eval.get("soreness", muscle_soreness)
            strat = current_session_eval.get("strategy") or compute_adaptive_adjustment(comp, user_rpe)

            with st.container(border=True):
                if strat["strategy"] == "deload":
                    st.error(f"{strat['title']}")
                    st.write(f"- **Chỉ số:** Hoàn thành **{comp}%** · Độ gắng sức **RPE {user_rpe}/10** 😮‍💨.")
                    st.write(f"- **Hành động AI:** {strat['action']}")
                elif strat["strategy"] == "minor_deload":
                    st.warning(f"{strat['title']}")
                    st.write(f"- **Chỉ số:** Hoàn thành **{comp}%** · Độ gắng sức **RPE {user_rpe}/10** 😐.")
                    st.write(f"- **Hành động AI:** {strat['action']}")
                elif strat["strategy"] == "overload":
                    st.success(f"{strat['title']}")
                    st.write(f"- **Chỉ số:** Hoàn thành **{comp}%** · Độ gắng sức **RPE {user_rpe}/10** 💪.")
                    st.write(f"- **Hành động AI:** {strat['action']}")
                else:
                    st.info(f"{strat['title']}")
                    st.write(f"- **Chỉ số:** Hoàn thành **{comp}%** · Độ gắng sức **RPE {user_rpe}/10** ✨.")
                    st.write(f"- **Hành động AI:** {strat['action']}")

            # Khối Lời khuyên Phục hồi cá nhân hóa từ AI (Yêu cầu 69)
            with st.container(border=True):
                st.subheader("🧘 Lời khuyên Phục hồi Sinh học (Recovery Advice)")
                rec_items = get_recovery_advice(soreness_selected)
                for item in rec_items:
                    st.markdown(f"**• {item['target']}** (Nghỉ sinh học khuyến nghị: **{item['rest_hours']}h**):")
                    st.caption(f"👉 *{item['stretch_name']}:* {item['guide']}")

                hyd_ml, hyd_text = calculate_hydration_advice(duration_sec)
                st.info(f"💧 **Nhắc nhở bù nước:** {hyd_text}")
