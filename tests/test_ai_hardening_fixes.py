"""Regression tests covering AI intent hardening, weekly muscle edits, context, planner level filtering, and 503 retry."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
import json
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from backend import weekly_action_storage
from backend.main import app
from backend.routers import auth, capybara, planner, progress, session
from src import capybara_agent, local_ai
from src.adaptive_weekly_plan import DAYS
from src.capybara_actions import (
    adjust_schedule_exercises,
    restore_exercises_for_recovered_injury,
    swap_exercise_for_injury,
)
from src.exercise_library import load_catalog
from src.local_ai import LocalAIServiceError
from src.planner_generation import generate_ai_schedule


WED = date(2026, 12, 16)


def _mock_llm(payload_dict: dict):
    return lambda *_a, **_kw: json.dumps(payload_dict, ensure_ascii=False)


def test_screenshot1_capability_question_not_hijacked_by_legs_today(monkeypatch):
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "INJURY_REPORT",
            "skill": "legs_today",
            "reply": "Có chứ, Capy có thể hỗ trợ đổi lịch hoặc chọn ngày tập trong tuần. Bạn muốn chỉnh buổi nào?",
        }),
    )
    res = capybara_agent.respond_to_message(
        "bạn có thể chỉnh lịch các buổi khác trong tuần không",
        today=WED,
    )
    assert res.skill is None
    assert res.action is None
    assert "ngày nghỉ" not in res.reply.lower()


def test_b4_and_a5_reject_misrouted_adjust_or_profile_skills(monkeypatch):
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "RESCHEDULE_DELOAD",
            "skill": "adjust_exercise",
            "params": {"exercise_edit": {"mode": "skip_muscle_week", "muscle_group": "legs"}},
            "reply": "Bạn mở mục Kế hoạch rồi bấm Tạo lịch bằng AI nhé.",
        }),
    )
    res_b4 = capybara_agent.respond_to_message("tạo lại giáo án AI mới cho tuần này giúp tôi", today=WED)
    assert res_b4.action is None

    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "RESCHEDULE_DELOAD",
            "skill": "update_profile",
            "params": {"profile_patch": {"equipment_add": ["band"]}},
            "reply": "Với dây kháng lực, bạn có thể tập Band Row hoặc Pull-apart cho nhóm cơ lưng rất tốt.",
        }),
    )
    res_a5 = capybara_agent.respond_to_message("tôi mới mua dây kháng lực thì tập bài nào tốt cho lưng?", today=WED)
    assert res_a5.action is None
    assert "Band Row" in res_a5.reply


@pytest.mark.parametrize(("message", "expected_action", "expected_key"), [
    ("tập mãi mà cân nặng không giảm thì phải làm sao", None, None),
    ("tôi mới mua dây kháng lực thì tập bài nào tốt cho lưng?", None, None),
    ("tôi bị đau đầu gối, có nên đổi bài squat không", "swap_exercise_for_injury", "knee"),
    ("tôi bị đau lưng dưới, lịch tập tuần này đổi như thế nào giúp tôi", "swap_exercise_for_injury", "lower_back"),
    ("tôi không muốn bỏ tập hôm nay dù hơi đau vai, đổi bài nhẹ hơn giúp tôi", "swap_exercise_for_injury", "shoulder"),
    ("tôi bị đau đầu gối nên chỉ muốn tập ngực và bụng", "swap_exercise_for_injury", "knee"),
    ("bạn tôi hay rủ tập cùng nhưng hôm nay tôi bị đau gối", "swap_exercise_for_injury", "knee"),
])
def test_hardened_regex_traps_online_and_offline(monkeypatch, message, expected_action, expected_key):
    def fake_complete(prompt, **_kw):
        if expected_action is None:
            return json.dumps({"intent": "QA_FITNESS_APP", "reply": "Hãy kiểm soát calo và tập đều đặn nhé. 🦫✨"})
        return json.dumps({
            "intent": "INJURY_REPORT",
            "skill": "report_injury",
            "params": {"joint": expected_key},
            "reply": "Capy sẽ xem trước điều chỉnh an toàn cho bạn.",
        })

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_complete)
    res = capybara_agent.respond_to_message(message, today=WED)
    assert res.action == expected_action
    if expected_key:
        assert res.params.joint == expected_key
    else:
        assert "giữ nguyên lịch tập" not in res.reply.lower()
        assert "hỗ trợ tự động thêm dụng cụ" not in res.reply.lower()


def test_offline_classify_supports_adjust_exercise_and_natural_rest_and_profile_help():
    res_a2 = capybara_agent.classify_intent("bỏ giúp tôi các bài tập chân trong tuần này", today=WED)
    assert res_a2.action == "adjust_exercise"
    assert res_a2.params.exercise_edit.mode == "skip_muscle_week"
    assert res_a2.params.exercise_edit.muscle_group == "legs"

    res_a3 = capybara_agent.classify_intent("bạn chỉnh sửa lại hồ sơ giúp tôi với", today=WED)
    assert res_a3.intent == "QA_FITNESS_APP"
    assert "cân nặng" in res_a3.reply.lower()

    res_b5_swap = capybara_agent.classify_intent("đổi bài Squat thể dục ở Thứ 5 sang bài khác giúp tôi", today=WED)
    assert res_b5_swap.action == "adjust_exercise"
    assert res_b5_swap.params.exercise_edit.mode == "swap_exercise"
    assert res_b5_swap.params.exercise_edit.exercise_id == "squat"
    assert res_b5_swap.params.exercise_edit.target_day == "Thứ 5"

    res_b5_rem = capybara_agent.classify_intent("bỏ bài Plank chạm vai ở Thứ 6 giúp tôi", today=WED)
    assert res_b5_rem.action == "adjust_exercise"
    assert res_b5_rem.params.exercise_edit.mode == "remove_exercise"
    assert res_b5_rem.params.exercise_edit.exercise_id == "plank_shoulder_tap"
    assert res_b5_rem.params.exercise_edit.target_day == "Thứ 6"

    res_b6 = capybara_agent.classify_intent("bỏ các bài tập ngực tuần này giúp tôi", today=WED)
    assert res_b6.action == "adjust_exercise"
    assert res_b6.params.exercise_edit.mode == "skip_muscle_week"
    assert res_b6.params.exercise_edit.muscle_group == "chest"

    res_b8_rep = capybara_agent.classify_intent("tăng rep bài hít đất lên 20", today=WED)
    assert res_b8_rep.action == "adjust_exercise"
    assert res_b8_rep.params.exercise_edit.mode == "set_reps"
    assert res_b8_rep.params.exercise_edit.exercise_id == "push_up"
    assert res_b8_rep.params.exercise_edit.target_reps == 20

    res_b8_ovr = capybara_agent.classify_intent("tăng tải 20% buổi tập hôm nay giúp tôi", today=WED)
    assert res_b8_ovr.action == "adjust_exercise"
    assert res_b8_ovr.params.exercise_edit.mode == "set_reps"
    assert res_b8_ovr.params.exercise_edit.overload_pct == pytest.approx(0.20)

    res_b12 = capybara_agent.classify_intent("tuần này tôi muốn tập Thứ 2, Thứ 4, Thứ 6", today=WED)
    assert res_b12.skill == "rest_days"
    assert res_b12.params.train_days == ["Thứ 2", "Thứ 4", "Thứ 6"]
    assert res_b12.params.rest_days == 4

    res_b13 = capybara_agent.classify_intent("cho tôi nghỉ Thứ 5 và Thứ 7 tuần này", today=WED)
    assert res_b13.skill == "rest_days"
    assert res_b13.params.specific_rest_days == ["Thứ 5", "Thứ 7"]


def test_false_preview_claim_blocked_on_qa(monkeypatch):
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "QA_FITNESS_APP",
            "reply": "Capy sẽ xem trước việc gỡ bỏ hạn chế cho bạn nhé.",
        }),
    )
    res = capybara_agent.respond_to_message("Có nên gỡ hết hạn chế không?", today=WED)
    assert res.action is None
    assert "xem trước" not in res.reply.lower()


def test_hud_prefix_stripped_and_history_not_hijacked_by_brief_skills(monkeypatch):
    res_hud = capybara_agent.classify_intent(
        "[Đang tập HUD: Squat thể dục, hiệp 1/3, 5/15 reps] tôi bị đau đầu gối quá, đổi bài giúp tôi",
        today=WED,
    )
    assert res_hud.action == "swap_exercise_for_injury"
    assert res_hud.params.joint == "knee"

    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "QA_FITNESS_APP",
            "skill": "workout_brief",
            "reply": "Hôm qua bạn đã tập Squat và Glute Bridge trong lịch tuần này.",
        }),
    )
    res_yest = capybara_agent.respond_to_message("Hôm qua tôi tập bài gì rồi?", today=WED)
    assert res_yest.skill is None
    assert "Squat" in res_yest.reply

    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        _mock_llm({
            "intent": "QA_FITNESS_APP",
            "skill": "weekly_review",
            "reply": "Hiện chưa có dữ liệu chi tiết của tuần trước.",
        }),
    )
    res_last = capybara_agent.respond_to_message("Tuần trước tôi tập mấy buổi?", today=WED)
    assert res_last.skill is None


def test_restore_default_mat_exercises_after_recovery_and_respect_equipment_removal():
    catalog = load_catalog()
    schedule = [{"day": day, "is_rest": i != 4, "exercises": []} for i, day in enumerate(DAYS)]
    schedule[4]["exercises"] = [
        {"id": "superman", "name": "Superman giữ tĩnh (Superman Hold)", "sets": 3, "reps": 15},
    ]
    swapped, sdiff = swap_exercise_for_injury(
        schedule, "lower_back", catalog, today_index=2, equipment=set(), max_difficulty="Beginner",
    )
    assert len(sdiff) == 1
    assert swapped[4]["exercises"][0]["id"] != "superman"
    assert swapped[4]["exercises"][0]["injury_swap_origin"]["equipment_snapshot"] == []

    # Equipment unchanged (still bodyweight-only default): pre-existing superman restores cleanly
    restored, rdiff = restore_exercises_for_recovered_injury(
        swapped, "lower_back", catalog, today_index=2, equipment=set(),
    )
    assert len(rdiff) == 1
    assert restored[4]["exercises"][0]["id"] == "superman"

    # If user explicitly had mat and then removed mat after swap, do NOT restore mat exercise
    swapped_mat, _ = swap_exercise_for_injury(
        schedule, "lower_back", catalog, today_index=2, equipment={"mat"}, max_difficulty="Beginner",
    )
    blocked, bdiff = restore_exercises_for_recovered_injury(
        swapped_mat, "lower_back", catalog, today_index=2, equipment=set(),
    )
    assert bdiff == []
    assert blocked[4]["exercises"][0]["id"] != "superman"


def test_adjust_schedule_exercises_skip_muscle_week_and_single_edits():
    catalog = load_catalog()
    schedule = [{"day": day, "is_rest": i not in (3, 4), "exercises": []} for i, day in enumerate(DAYS)]
    schedule[3]["exercises"] = [
        {"id": "squat", "name": "Squat thể dục", "sets": 3, "reps": 15},
        {"id": "wall_push_up", "name": "Hít đất vào tường", "sets": 3, "reps": 12},
    ]
    schedule[4]["exercises"] = [
        {"id": "plank_shoulder_tap", "name": "Plank chạm vai", "sets": 3, "reps": 20},
    ]

    # Skip legs across the week from Wednesday (idx=2)
    leg_free, ldiff = adjust_schedule_exercises(
        schedule, "skip_muscle_week", catalog, today_index=2, equipment=set(),
        muscle_groups={"quads", "hamstrings", "calves", "glutes", "hip_flexors"},
        max_difficulty="Beginner",
    )
    assert len(ldiff) == 1
    assert leg_free[3]["exercises"][0]["id"] != "squat"

    # Remove single exercise leaving day empty turns it to Rest
    removed, rdiff = adjust_schedule_exercises(
        schedule, "remove_exercise", catalog, today_index=2, equipment=set(),
        target_day="Thứ 6", exercise_id="plank_shoulder_tap",
    )
    assert len(rdiff) == 1 and rdiff[0]["status"] == "removed"
    assert removed[4]["is_rest"] is True and removed[4]["exercises"] == []

    # Set exact reps
    adjusted, adiff = adjust_schedule_exercises(
        schedule, "set_reps", catalog, today_index=2, equipment=set(),
        exercise_id="wall_push_up", target_reps=20,
    )
    assert len(adiff) == 1 and adjusted[3]["exercises"][1]["reps"] == 20


def test_beginner_ai_planner_filters_out_intermediate_primary_and_derives_day_focus():
    catalog = load_catalog()
    profile = {
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "days_per_week": 3,
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    }

    def llm_returns_intermediate(_prompt: str) -> str:
        days = []
        for d in range(1, 8):
            if d == 1:
                exs = [
                    {"exercise_id": "push_up", "sets": 3, "reps": 10, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                    {"exercise_id": "split_squat", "sets": 3, "reps": 12, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                ]
            elif d == 3:
                exs = [
                    {"exercise_id": "squat", "sets": 3, "reps": 15, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                    {"exercise_id": "calf_raise", "sets": 3, "reps": 15, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                ]
            elif d == 5:
                exs = [
                    {"exercise_id": "wall_push_up", "sets": 3, "reps": 12, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                    {"exercise_id": "standing_w_raise", "sets": 3, "reps": 15, "hold_seconds": 0, "rest_seconds": 60, "alternative": None},
                ]
            else:
                exs = []
            days.append({"day": d, "exercises": exs})
        return json.dumps({"goal": "endurance", "days": days})

    sched = generate_ai_schedule(profile, "endurance", catalog, llm_returns_intermediate)
    active_days = [d for d in sched if not d["is_rest"]]
    assert len(active_days) == 3
    for d in active_days:
        for ex in d["exercises"]:
            assert ex["difficulty"] == "Beginner"
    assert active_days[1]["focus"].startswith("Thân dưới:")
    assert active_days[2]["focus"].startswith("Thân trên:")
    assert active_days[1]["focus"] != active_days[2]["focus"]


def test_complete_with_gemini_retries_transient_503(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    sleeps = []
    monkeypatch.setattr(local_ai.time, "sleep", lambda sec: sleeps.append(sec))

    r503 = Mock(status_code=503)
    r200 = Mock(
        status_code=200,
        json=lambda: {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"ok":1}'}]}}]},
    )
    with patch.object(local_ai.requests, "post", side_effect=[r503, r503, r200]) as post_mock:
        out = local_ai.complete_with_gemini("test")
    assert out == '{"ok":1}'
    assert post_mock.call_count == 3
    assert sleeps == [1.0, 2.5]

    with patch.object(local_ai.requests, "post", return_value=r503):
        with pytest.raises(LocalAIServiceError, match="quá tải"):
            local_ai.complete_with_gemini("test")


def test_chat_context_includes_bmi_sets_reps_and_abandoned_session_unlocks_today(monkeypatch, tmp_path):
    email = "ctx.hardening@example.test"
    token = "ctx-hardening-token"
    headers = {"X-FitSense-Session": token, "X-FitSense-User": email}

    class TestDate(date):
        @classmethod
        def today(cls):
            return WED

    plan = [{"day": day, "is_rest": i != 2, "exercises": []} for i, day in enumerate(DAYS)]
    plan[2]["exercises"] = [{"id": "squat", "name": "Squat thể dục", "sets": 4, "reps": 15}]
    plan[2]["workout_status"] = "in_progress"

    captured_prompts = []

    def fake_complete(prompt, **_kw):
        captured_prompts.append(prompt)
        return json.dumps({"intent": "QA_FITNESS_APP", "reply": "Capy thấy rõ BMI và lịch của bạn."})

    monkeypatch.setattr(capybara, "date", TestDate)
    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_complete)
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path)
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path)
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(auth, "SESSION_TOKENS", {token: {"user_email": email, "is_logged_in": True}})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {email: deepcopy(plan)})
    monkeypatch.setattr(capybara, "load_profile", lambda _e: {
        "name": "Tester",
        "weight_kg": 68.0,
        "height_cm": 172.0,
        "age": 24,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "equipment": [],
        "restrictions": [],
    })
    monkeypatch.setattr(capybara, "append_chat_exchange", lambda *_a: None)

    client = TestClient(app)
    resp = client.post("/api/capybara/chat", headers=headers, json={"message": "BMI của tôi là bao nhiêu?"})
    assert resp.status_code == 200
    assert captured_prompts
    assert "BMI=23.0" in captured_prompts[0]
    assert "4x15" in captured_prompts[0]
    assert "Tiến độ & Phục hồi" in captured_prompts[0]

    # Start + finish a real session with abandoned outcome and ensure today's day unlocks back to planned
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})
    monkeypatch.setattr(session, "ACTIVE_SESSIONS_FILE", tmp_path / "active_sessions.json")
    monkeypatch.setattr(progress, "record_workout", lambda **kw: {"id": "w-ab", **kw})

    started = client.post("/api/session/start", headers=headers, json={
        "exercise_id": "squat",
        "day": "Thứ 4",
        "target_reps": 15,
        "sets": 4,
        "mode": "manual",
    })
    assert started.status_code == 200
    sess_id = started.json()["session_id"]

    fin = client.post("/api/session/finish", headers=headers, json={
        "session_id": sess_id,
        "exercise_id": "squat",
        "day": "Thứ 4",
        "outcome": "abandoned",
        "completed_reps": 5,
        "duration_seconds": 30,
    })
    assert fin.status_code == 200
    assert planner.USER_SCHEDULES[email][2]["workout_status"] == "planned"
