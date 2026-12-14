"""Regression tests for workout rep-counting, profile auth guard, default IDs, and Capybara next-week rollover."""

from datetime import date, timedelta
from copy import deepcopy
from time import monotonic

from fastapi.testclient import TestClient

from backend.main import app
from backend import weekly_action_storage
from backend.routers import auth, capybara, planner, session as session_router
from src.capybara_agent import IntentParams


def test_custom_vietnamese_bicep_curl_counts_reps_via_elbow_fsm():
    assert session_router._uses_elbow_angle("custom", "Gập tay trước với tạ đơn") is True
    assert session_router._uses_elbow_angle("calf_raise", "Nhón bắp chân") is False

    client = TestClient(app)
    start = client.post("/api/session/start", json={
        "exercise_id": "custom",
        "exercise_name": "Gập tay trước với tạ đơn",
        "target_reps": 10,
        "mode": "ai",
    })
    assert start.status_code == 200
    sid = start.json()["session_id"]

    # Elbow FSM thresholds: up >= 142, down <= 110 (knee FSM would NOT count 150 -> 100 -> 150)
    r1 = client.post("/api/session/fsm-rep", json={"session_id": sid, "angle": 150.0, "landmark_type": "elbow", "frame_id": 1})
    r2 = client.post("/api/session/fsm-rep", json={"session_id": sid, "angle": 100.0, "landmark_type": "elbow", "frame_id": 2})
    r3 = client.post("/api/session/fsm-rep", json={"session_id": sid, "angle": 150.0, "landmark_type": "elbow", "frame_id": 3})
    assert r1.status_code == 200 and r2.status_code == 200 and r3.status_code == 200
    assert r3.json()["rep_incremented"] is True
    assert r3.json()["rep_count"] == 1


def test_unauthenticated_profile_put_cannot_overwrite_registered_user():
    client = TestClient(app)
    email = "protected.user@fitsense.vn"
    reg = client.post("/api/auth/register", json={
        "name": "Original Owner",
        "email": email,
        "password": "Password123",
    })
    assert reg.status_code == 200
    owner_tok = reg.json()["session_token"]

    anon = TestClient(app)
    attempt = anon.put("/api/profile", json={
        "name": "Tampered Name",
        "email": email,
        "weight_kg": 120.0,
        "height_cm": 190.0,
    })
    assert attempt.status_code == 401

    owner_prof = client.get("/api/profile", headers={"X-FitSense-Session": owner_tok}).json()
    assert owner_prof["name"] == "Original Owner"


def test_default_exercises_ids_resolve_in_catalog():
    client = TestClient(app)
    defaults = client.get("/api/session/default-exercises").json()["exercises"]
    for ex in defaults:
        detail = client.get(f"/api/exercises/{ex['id']}")
        assert detail.status_code == 200, f"Default exercise ID {ex['id']} not found in catalog"


def test_capybara_next_week_confirm_persists_week_number(monkeypatch):
    client = TestClient(app)
    email = "capy.nextweek@fitsense.vn"
    reg = client.post("/api/auth/register", json={
        "name": "Capy Week Tester",
        "email": email,
        "password": "Password123",
    })
    tok = reg.json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    sunday = date(2026, 12, 13)
    next_monday = date(2026, 12, 14)
    monkeypatch.setattr(planner, "_today", lambda: sunday)
    monkeypatch.setattr(capybara, "date", type("FakeDate", (date,), {"today": classmethod(lambda cls: sunday)}))

    client.post("/api/planner/reset", headers=headers)
    weekly_action_storage.save_week_number(email, 1, sunday)
    planner.USER_WEEK_NUMBERS[email] = 1

    orig_next = capybara._target_schedule(email, sunday, True)
    updated_next = deepcopy(orig_next)
    updated_next[0]["ai_reason"] = "Capybara next-week edit"
    draft_id = "d" * 24
    capybara._PENDING_PLANS[tok] = capybara.PlanDraft(
        id=draft_id,
        expires_at=monotonic() + 600,
        issued_date=sunday,
        next_week=True,
        original=deepcopy(orig_next),
        updated=updated_next,
        changes=[{"target_day": "Thứ 2", "old_day": orig_next[0], "new_day": updated_next[0]}],
        action="move_workout_day",
        params=IntentParams(week="next"),
    )

    confirm = client.post("/api/capybara/chat/confirm", headers=headers, json={"draft_id": draft_id, "apply": True})
    assert confirm.status_code == 200
    assert weekly_action_storage.read_week_number(email, next_monday) == 2

    # When next Monday arrives, planner reports week_number == 2
    monkeypatch.setattr(planner, "_today", lambda: next_monday)
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()
    planner._LOADED_PLAN_WEEKS.clear()
    week_res = client.get("/api/planner/week", headers=headers).json()
    assert week_res["week_number"] == 2


def test_google_ai_studio_gemini_provider_routing_and_error_handling(monkeypatch):
    from unittest.mock import Mock
    import pytest
    import src.local_ai as local_ai

    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-123")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    assert local_ai.active_ai_provider() == "gemini"
    assert "gemini-3.5-flash-lite" in local_ai.active_ai_model_label()

    ok_resp = Mock(
        status_code=200,
        **{
            "json.return_value": {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"thought": True, "text": "internal reasoning"},
                                {"text": '{"intent":"QA_FITNESS_APP","reply":"Xin chào!"}'},
                            ]
                        },
                    }
                ]
            }
        },
    )
    post_mock = Mock(return_value=ok_resp)
    monkeypatch.setattr(local_ai.requests, "post", post_mock)

    out = local_ai.complete_with_ollama(
        "Chào Capy",
        system_prompt="Trả lời ngắn gọn",
        response_schema={"type": "object"},
        max_tokens=200,
    )
    assert out == '{"intent":"QA_FITNESS_APP","reply":"Xin chào!"}'
    called_url = post_mock.call_args.args[0]
    called_kwargs = post_mock.call_args.kwargs
    assert called_url.endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert called_kwargs["headers"]["x-goog-api-key"] == "test-fake-key-123"
    assert called_kwargs["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert called_kwargs["json"]["generationConfig"]["responseJsonSchema"] == {"type": "object"}
    assert called_kwargs["json"]["systemInstruction"]["parts"][0]["text"] == "Trả lời ngắn gọn"

    # Auth error handling
    monkeypatch.setattr(local_ai.requests, "post", Mock(return_value=Mock(status_code=403)))
    with pytest.raises(local_ai.LocalAIServiceError, match="API key Google AI Studio"):
        local_ai.complete_with_ollama("hello")


def test_capybara_multiturn_chat_memory_and_earlier_notes(monkeypatch):
    import json
    from unittest.mock import Mock
    import src.capybara_agent as capybara_agent
    import src.capybara_history as capybara_history
    import src.local_ai as local_ai

    # 1. Verify Gemini contents builder drops leading model greeting and alternates cleanly
    contents = local_ai._build_gemini_contents(
        "Capy nhớ mình tên gì không?",
        [
            {"role": "assistant", "content": "Xin chào!"},
            {"role": "user", "content": "Mình tên Dũng, có tạ đơn 5kg."},
            {"role": "assistant", "content": "Chào Dũng! 🦫✨"},
        ],
    )
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert "Dũng" in contents[0]["parts"][0]["text"]
    assert contents[-1]["parts"][0]["text"] == "Capy nhớ mình tên gì không?"

    # 2. Verify /api/capybara/chat passes last 20 turns as chat_history AND retains earlier details in context
    client = TestClient(app)
    email = "memory.tester@fitsense.vn"
    reg = client.post("/api/auth/register", json={
        "name": "Memory Tester",
        "email": email,
        "password": "Password123",
    })
    tok = reg.json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    seeded = [
        {"role": "user", "content": "Mình tên Dũng, ở nhà có cặp tạ đơn 5kg và không thích bài burpee."},
        {"role": "assistant", "content": "Capy ghi nhớ rồi nhé Dũng! 🦫✨"},
    ]
    for i in range(12):
        seeded.append({"role": "user", "content": f"Câu hỏi phụ số {i}"})
        seeded.append({"role": "assistant", "content": f"Trả lời phụ số {i} 🦫✨"})
    capybara_history.save_chat_history(email, seeded)

    captured = {}

    def fake_complete(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["chat_history"] = kwargs.get("chat_history")
        return json.dumps({"intent": "QA_FITNESS_APP", "reply": "Bạn tên Dũng, có tạ đơn 5kg và không thích burpee! 🦫✨"})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_complete)

    res = client.post("/api/capybara/chat", headers=headers, json={"message": "Capy nhớ mình có tạ mấy kg không?"})
    assert res.status_code == 200
    assert len(captured["chat_history"]) == 20
    assert "tạ đơn 5kg" in captured["prompt"]
    assert "burpee" in captured["prompt"]

    # 3. Verify clearing history wipes chat memory
    clr = client.delete("/api/capybara/history", headers=headers)
    assert clr.status_code == 200
    captured.clear()
    res2 = client.post("/api/capybara/chat", headers=headers, json={"message": "Xin chào Capy"})
    assert res2.status_code == 200
    assert captured["chat_history"] is None
    assert "tạ đơn 5kg" not in captured["prompt"]


def test_capybara_rest_all_except_thursday_and_smart_why_reply(monkeypatch, tmp_path):
    """Capybara must support 'nghỉ cả tuần trừ thứ 5', preserve smart AI replies on 'Tại sao...', and tag gemini mode."""
    import json
    from copy import deepcopy
    from datetime import date
    from fastapi.testclient import TestClient

    from backend import weekly_action_storage
    from backend.main import app
    from backend.routers import auth, capybara, planner
    from src import capybara_agent, capybara_history

    monday = date(2026, 12, 14)

    class MondayDate(date):
        @classmethod
        def today(cls):
            return monday

    monkeypatch.setattr(capybara, "date", MondayDate)
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "plans")
    monkeypatch.setattr(capybara_history, "DEFAULT_HISTORY_DIR", tmp_path / "chat_history")
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(capybara, "_REST_CONTEXT", {})
    monkeypatch.setattr(capybara, "_MOVE_CONTEXT", {})

    email = "thursday.only@fitsense.vn"
    token = "tok-thursday-only"
    monkeypatch.setattr(auth, "SESSION_TOKENS", {token: {"user_email": email, "is_logged_in": True}})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {email: deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)})
    monkeypatch.setenv("AI_PROVIDER", "gemini")

    client = TestClient(app)
    headers = {"X-FitSense-Session": token}

    # 1. "Tôi muốn nghỉ cả tuần này trừ thứ 5" -> keeps ONLY Thứ 5 as workout, 6 rest days
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({
            "intent": "RESCHEDULE_DELOAD",
            "reply": "Capy sẽ xem trước lịch tuần này chỉ tập Thứ 5 và nghỉ 6 ngày còn lại nhé. 🦫✨",
            "skill": "rest_days",
            "params": {"week": "current", "rest_days": 6, "train_days": ["Thứ 5"]},
        }),
    )
    res1 = client.post("/api/capybara/chat", headers=headers, json={"message": "Tôi muốn nghỉ cả tuần này trừ thứ 5"})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["response_mode"] == "gemini"
    assert body1["preview"] is not None
    assert "chỉ tập Thứ 5" in body1["reply"]
    assert "nghỉ 6 ngày" in body1["reply"]

    # Confirm and verify ONLY Thứ 5 has exercises and all other 6 days are rest
    conf = client.post(
        "/api/capybara/chat/confirm",
        headers=headers,
        json={"draft_id": body1["preview"]["id"], "apply": True},
    )
    assert conf.status_code == 200
    assert conf.json()["applied"] is True
    saved = planner.get_user_schedule(email)
    workout_days = [d["day"] for d in saved if not d.get("is_rest")]
    rest_days = [d["day"] for d in saved if d.get("is_rest")]
    assert workout_days == ["Thứ 5"]
    assert len(rest_days) == 6
    assert saved[3]["exercises"]  # Thứ 5 still has its workout

    # 2. Choosing a day that was originally REST ("Thứ 4") relocates a real workout onto Thứ 4
    planner.USER_SCHEDULES[email] = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    weekly_action_storage.save_plan(email, deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE), monday)
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({
            "intent": "RESCHEDULE_DELOAD",
            "reply": "Capy sẽ xem trước lịch tuần này chỉ tập Thứ 4 nhé. 🦫✨",
            "skill": "rest_days",
            "params": {"week": "current", "rest_days": 6, "train_days": ["Thứ 4"]},
        }),
    )
    res_wed = client.post("/api/capybara/chat", headers=headers, json={"message": "Tôi muốn nghỉ cả tuần này trừ thứ 4"})
    assert res_wed.status_code == 200
    body_wed = res_wed.json()
    assert body_wed["preview"] is not None
    conf_wed = client.post(
        "/api/capybara/chat/confirm",
        headers=headers,
        json={"draft_id": body_wed["preview"]["id"], "apply": True},
    )
    assert conf_wed.json()["applied"] is True
    saved_wed = planner.get_user_schedule(email)
    assert [d["day"] for d in saved_wed if not d.get("is_rest")] == ["Thứ 4"]
    assert len(saved_wed[2]["exercises"]) > 0

    # 3. Pure "Tại sao..." question must keep Gemini's smart explanation instead of canned generic fallback
    smart_reason = "Vì trước đó bạn chỉ giữ Thứ 4 làm ngày tập nên Thứ 5 đã chuyển sang ngày nghỉ. Bạn muốn đổi sang tập Thứ 5 không?"
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({"intent": "RESCHEDULE_DELOAD", "reply": smart_reason}),
    )
    res_why = client.post("/api/capybara/chat", headers=headers, json={"message": "Tại sao thứ 5 lại nghỉ vậy?"})
    assert res_why.status_code == 200
    assert smart_reason in res_why.json()["reply"]
    assert "Capy có thể giúp bạn tìm hiểu" not in res_why.json()["reply"]

    # 4. "Tại sao thứ 5 lại nghỉ trong khi tôi muốn tập thứ 5 và nghỉ tất cả các ngày còn lại" -> builds corrected preview
    monkeypatch.setattr(
        capybara_agent,
        "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({
            "intent": "RESCHEDULE_DELOAD",
            "reply": "Xin lỗi bạn! Capy sẽ xem trước lại lịch chỉ tập Thứ 5 và nghỉ các ngày còn lại nhé. 🦫✨",
            "skill": "rest_days",
            "params": {"week": "current", "rest_days": 6, "train_days": ["Thứ 5"]},
        }),
    )
    res_fix = client.post(
        "/api/capybara/chat",
        headers=headers,
        json={"message": "Tại sao thứ 5 lại nghỉ trong khi tôi muốn tập thứ 5 và nghỉ tất cả các ngày còn lại"},
    )
    assert res_fix.status_code == 200
    assert res_fix.json()["preview"] is not None
    assert "chỉ tập Thứ 5" in res_fix.json()["reply"]



