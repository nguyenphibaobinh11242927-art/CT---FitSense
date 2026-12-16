from copy import deepcopy
from datetime import date, timedelta
import json

import pytest
from fastapi.testclient import TestClient

from backend import weekly_action_storage
from backend.main import app
from backend.routers import auth, capybara, planner, progress
from src.adaptive_weekly_plan import DAYS
from src import capybara_agent

EMAIL_A = "a@example.test"
EMAIL_B = "b@example.test"
TOKEN_A = {"X-FitSense-Session": "token-a"}
TOKEN_B = {"X-FitSense-Session": "token-b"}
CHAT = "/api/capybara/chat"


@pytest.fixture
def env(monkeypatch, tmp_path):
    today = date.today()
    wednesday = today + timedelta(days=2 - today.weekday())

    class TestDate(date):
        @classmethod
        def today(cls):
            return wednesday

    plan = [{"day": day, "is_rest": i != 2, "exercises": []} for i, day in enumerate(DAYS)]
    plan[2]["exercises"] = [{"id": "squat", "name": "Squat", "sets": 3, "reps": 10}]
    monkeypatch.setattr(capybara, "date", TestDate)
    def ollama_reply(prompt, **_options):
        message = prompt
        context = {}
        if prompt.startswith("{"):
            payload = json.loads(prompt)
            message = payload["message"]
            for field in ("rest", "move"):
                if params := payload.get(f"pending_{field}_preferences"):
                    context[f"{field}_context"] = capybara_agent.IntentParams(**params)
        reply = capybara_agent.classify_intent(message, today=wednesday, **context)
        return reply.model_dump_json(include={"intent", "reply", "skill", "params"})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", ollama_reply)
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path)
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path)
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(capybara, "_REST_CONTEXT", {})
    monkeypatch.setattr(auth, "SESSION_TOKENS", {
        "token-a": {"user_email": EMAIL_A, "is_logged_in": True},
        "token-b": {"user_email": EMAIL_B, "is_logged_in": True},
    })
    monkeypatch.setattr(auth, "CURRENT_SESSION", {"user_email": EMAIL_B, "is_logged_in": True})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {EMAIL_A: plan, EMAIL_B: plan})
    monkeypatch.setattr(capybara, "load_profile", lambda _email: {"equipment": ["Thảm yoga/thể dục"]})
    saved_chat = []
    monkeypatch.setattr(capybara, "append_chat_exchange", lambda *args: saved_chat.append(args))
    return TestClient(app), plan, saved_chat


def test_knee_swap_uses_real_chat_route(env):
    client, plan, history = env
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "đau đầu gối"})
    assert response.status_code == 200
    reply = response.json()
    assert reply["applied"] is False
    assert reply["diff"]["changes"][0]["new_exercise"]["id"] == "glute_bridge"
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    accepted = confirm(client, reply)
    assert accepted.status_code == 200
    assert accepted.json()["applied"] is True
    assert weekly_action_storage.read_plan(EMAIL_A)[2]["exercises"][0]["id"] == "glute_bridge"
    assert plan[2]["exercises"][0]["id"] == "squat"
    assert history[0][0] == EMAIL_A
    assert history[0][2]["diff"] == reply["diff"]


def test_move_is_visible_in_planner_and_isolated_by_request(env):
    client, plan, _history = env
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "dời lịch thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json()["applied"] is False
    assert confirm(client, response.json()).json()["applied"] is True
    schedule_a = client.get("/api/planner/week", headers=TOKEN_A).json()["schedule"]
    schedule_b = client.get("/api/planner/week", headers=TOKEN_B).json()["schedule"]
    assert schedule_a[2]["is_rest"] is True
    assert schedule_a[3]["exercises"] == plan[2]["exercises"]
    assert schedule_b[2]["exercises"] == plan[2]["exercises"]
    assert weekly_action_storage.read_plan(EMAIL_A)[3]["exercises"] == plan[2]["exercises"]
    assert weekly_action_storage.read_plan(EMAIL_B) is None


def test_deload_once(env):
    client, _plan, _history = env
    first = client.post(CHAT, headers=TOKEN_A, json={"message": "giảm tải 30%"})
    assert first.json()["applied"] is False
    assert confirm(client, first.json()).json()["applied"] is True
    second = client.post(CHAT, headers=TOKEN_A, json={"message": "giảm tải 30%"})
    assert second.json()["applied"] is False
    assert weekly_action_storage.read_plan(EMAIL_A)[2]["exercises"][0]["reps"] == 7


@pytest.mark.parametrize("headers", [{}, {"X-FitSense-Session": "invalid"}])
def test_unauthenticated_action_never_updates_a_plan(env, headers):
    client, _plan, history = env
    response = client.post(CHAT, headers=headers, json={"message": "dời lịch thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json()["applied"] is False
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    assert weekly_action_storage.read_plan(EMAIL_B) is None
    assert history == []


def test_expected_account_conflict_is_rejected(env):
    client, _plan, _history = env
    headers = {**TOKEN_A, "X-FitSense-User": EMAIL_B}
    assert client.post(CHAT, headers=headers, json={"message": "dời lịch thứ 4 sang thứ 5"}).status_code == 409
    assert weekly_action_storage.read_plan(EMAIL_A) is None


@pytest.mark.parametrize("message", ["Mở thư viện ở đâu?", "Đừng giảm tải 30%"])
def test_non_action_keeps_plan_untouched(env, message):
    client, _plan, _history = env
    response = client.post(CHAT, headers=TOKEN_A, json={"message": message})
    assert response.status_code == 200
    assert response.json()["applied"] is None
    assert weekly_action_storage.read_plan(EMAIL_A) is None


@pytest.mark.parametrize("status", ["in_progress", "completed"])
def test_move_protects_started_or_completed_days(env, status):
    client, plan, _history = env
    plan[2]["workout_status"] = status
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "dời lịch thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json()["applied"] is False
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_failed_write_keeps_the_last_plan(env, monkeypatch):
    client, plan, _history = env
    weekly_action_storage.save_plan(EMAIL_A, plan)

    def fail_write(*args):
        raise OSError("write failed")

    monkeypatch.setattr(weekly_action_storage, "save_plan", fail_write)
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "dời lịch thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json()["preview"]
    assert confirm(client, response.json()).status_code == 503
    assert planner.get_user_schedule(EMAIL_A) == plan
    assert weekly_action_storage.read_plan(EMAIL_A) == plan


def test_single_chat_route(env):
    client, _plan, _history = env
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert list(response.json()["paths"][CHAT]) == ["post"]
    assert [
        route.endpoint for route in capybara.router.routes
        if route.path == CHAT and "POST" in route.methods
    ] == [capybara.chat_with_capybara]


def confirm(client, reply, headers=TOKEN_A, apply=True):
    return client.post(CHAT + "/confirm", headers=headers, json={
        "draft_id": reply["preview"]["id"], "apply": apply,
    })


def test_shoulder_message_previews_today_and_keeps_unrelated_exercises(env):
    client, plan, _history = env
    plan[2]["exercises"].insert(0, {"id": "push_up", "name": "Hít đất", "sets": 3, "reps": 10})
    message = "nay tôi bị đau vai, có thể đổi tất cả các bài tập hôm nay liên quan tới vai thành các bài khác không"
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert reply["intent"] == "INJURY_REPORT"
    assert reply["action"] == "swap_exercise_for_injury"
    assert reply["params"]["joint"] == "shoulder"
    assert reply["applied"] is False
    assert reply["diff"]["changes"][0]["old_exercise"]["id"] == "push_up"
    assert reply["diff"]["changes"][0]["status"] == "replaced"
    assert [entry["id"] for entry in plan[2]["exercises"]] == ["push_up", "squat"]
    assert confirm(client, reply).json()["applied"] is True
    updated = planner.get_user_schedule(EMAIL_A)
    updated_ids = [entry["id"] for entry in updated[2]["exercises"]]
    assert "push_up" not in updated_ids
    assert "squat" in updated_ids


def test_leg_pain_clarifies_then_leg_removal_previews_only_todays_workout(env):
    client, plan, _history = env
    plan[2]["exercises"].append({"id": "push_up", "name": "Hít đất", "sets": 3, "reps": 10})
    message = "Tôi đang bị đau chân. Hãy giúp tôi chỉnh sửa lịch trình sao cho hợp lý"
    pain = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert pain["intent"] == "INJURY_REPORT"
    assert "Bạn đang đau ở đâu trên chân" in pain["reply"]
    assert pain["preview"] is None

    message = "Hãy gỡ các bài tập chân đi giúp tôi"
    later = client.post(CHAT, headers=TOKEN_A, json={"message": f"{message} vào tuần sau"}).json()
    assert later["preview"] is None
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert reply["skill"] == "legs_today"
    assert [change["old_exercise"]["id"] for change in reply["diff"]["changes"]] == ["squat"]
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    assert confirm(client, reply).json()["applied"] is True
    updated = planner.get_user_schedule(EMAIL_A)
    assert [exercise["id"] for exercise in updated[2]["exercises"]] == ["push_up"]
    next_template = capybara.generate_next_week_schedule(updated)
    assert sorted(ex["id"] for day in next_template for ex in day["exercises"]) == ["push_up", "squat"]


@pytest.mark.parametrize("is_rest", [False, True])
def test_leg_pain_and_hypothetical_never_use_todays_workout_preview(env, monkeypatch, is_rest):
    client, plan, _history = env
    if is_rest:
        plan[2].update(is_rest=True, exercises=[])
    calls = []

    def ollama_reply(prompt, **_options):
        calls.append(json.loads(prompt)["message"])
        return '{"intent":"INJURY_REPORT","skill":"legs_today","reply":"Capy sẽ rà buổi hôm nay."}'

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", ollama_reply)
    for message, intent, expected in [
        ("cảm thấy bị đau chân", "INJURY_REPORT", "Bạn đang đau ở đâu trên chân"),
        ("chan minh hoi dau", "INJURY_REPORT", "Bạn đang đau ở đâu trên chân"),
        ("lỡ hôm khác bị đau chân thì sao", "QA_FITNESS_APP", "Nếu thấy đau chân khi tập"),
        ("ngày khác đau chân thì sao?", "QA_FITNESS_APP", "Nếu thấy đau chân khi tập"),
        ("Có nên cho chân nghỉ khi bị đau chân không?", "QA_FITNESS_APP", "Nếu thấy đau chân khi tập"),
    ]:
        response = client.post(CHAT, headers=TOKEN_A, json={"message": message})
        assert response.status_code == 200
        reply = response.json()
        assert calls[-1] == message
        assert reply["intent"] == intent
        assert expected in reply["reply"]
        assert reply["response_mode"] == "ollama"
        assert reply["skill"] is None
        assert reply["preview"] is None
    assert len(calls) == 5
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_rest_days_follow_up_and_week_specific_storage(env, monkeypatch):
    client, _plan, _history = env
    planner.USER_SCHEDULES[EMAIL_A] = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    before = deepcopy(planner.USER_SCHEDULES[EMAIL_A])
    assert sum(day["is_rest"] for day in before) == 3
    message = "tôi thấy 1 tuần nghỉ 3 ngày là nhiều, tôi cập nhật lại lịch sao cho 1 tuần nghỉ 1 ngày thôi"
    first = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert first["params"]["rest_days"] == 1
    assert "tuần này hay tuần sau" in first["reply"]
    assert first["preview"] is None

    isolated = client.post(CHAT, headers=TOKEN_B, json={"message": "Tuần sau"}).json()
    assert isolated["skill"] is None
    second = client.post(CHAT, headers=TOKEN_A, json={"message": "Tuần sau"}).json()
    assert "giữ ngày nào" in second["reply"]
    proposal = client.post(CHAT, headers=TOKEN_A, json={"message": "Chủ Nhật nhé"}).json()
    assert proposal["preview"] is not None, proposal
    assert proposal["applied"] is False
    assert planner.USER_SCHEDULES[EMAIL_A] == before
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    assert confirm(client, proposal).json()["applied"] is True
    assert confirm(client, proposal).status_code == 409
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    next_plan = weekly_action_storage.read_plan(EMAIL_A, date.today() + timedelta(days=7))
    assert [day["day"] for day in next_plan if day["is_rest"]] == ["Chủ Nhật"]
    assert sorted(ex["name"] for day in next_plan for ex in day["exercises"]) == sorted(
        ex["name"] for day in before for ex in day["exercises"]
    )


    class FollowingWeek(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=7)

    monkeypatch.setattr(weekly_action_storage, "date", FollowingWeek)
    assert planner.get_user_schedule(EMAIL_A) == next_plan

def test_user_cannot_apply_another_accounts_or_stale_draft(env):
    client, plan, _history = env
    message = "dời lịch thứ 4 sang thứ 5"
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert confirm(client, reply, headers=TOKEN_B).status_code == 409
    plan[2]["exercises"][0]["reps"] = 99
    assert confirm(client, reply).status_code == 409
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_cancel_discards_draft_without_writing(env):
    client, _plan, _history = env
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": "dời lịch thứ 4 sang thứ 5"}).json()
    assert confirm(client, reply, apply=False).json()["applied"] is False
    assert confirm(client, reply).status_code == 409
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_typed_confirmation_still_requires_the_button(env):
    client, _plan, _history = env
    original = client.post(CHAT, headers=TOKEN_A, json={"message": "Dời lịch thứ 4 sang thứ 5"}).json()
    assert original["preview"]
    typed = client.post(CHAT, headers=TOKEN_A, json={"message": "ok áp dụng luôn"}).json()
    assert typed["preview"] == original["preview"]
    assert typed["applied"] is False
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    assert confirm(client, typed).json()["applied"] is True


def test_reading_the_schedule_does_not_complete_a_pending_move(env, monkeypatch):
    client, _plan, _history = env
    client.post(CHAT, headers=TOKEN_A, json={"message": "Dời lịch thứ 4"})

    def complete(*_args, **_kwargs):
        return json.dumps({
            "intent": "RESCHEDULE_DELOAD", "skill": "move_workout", "reply": "Dời buổi tập.",
            "params": {"from_day": "Thứ 4", "to_day": "Thứ 5"},
        })

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": "Cho mình xem kế hoạch thứ 5"}).json()
    assert reply["action"] is None
    assert reply["preview"] is None
    assert "Thứ 5 tuần này: Nghỉ" in reply["reply"]
    assert weekly_action_storage.read_plan(EMAIL_A) is None


@pytest.mark.parametrize("message", ["Tuần này mình tập 2 buổi rồi.", "Tuần sau mình không tập 4 buổi"])
def test_reporting_or_negating_training_never_changes_rest_days(env, monkeypatch, message):
    client, _plan, _history = env
    planner.USER_SCHEDULES[EMAIL_A] = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    monkeypatch.setattr(
        capybara_agent, "complete_with_ollama",
        lambda *_args, **_kwargs: json.dumps({
            "intent": "RESCHEDULE_DELOAD", "skill": "rest_days", "reply": "Capy sẽ đổi lịch.",
            "params": {"week": "current", "rest_days": 5},
        }),
    )

    reply = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert reply["skill"] is None
    assert reply["preview"] is None
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_calendar_date_reads_the_matching_week(env):
    client, plan, _history = env
    this_thursday = capybara.date.today() + timedelta(days=1)
    next_thursday = this_thursday + timedelta(days=7)
    next_plan = deepcopy(plan)
    next_plan[3].update(is_rest=False, exercises=[{
        "id": "glute_bridge", "name": "Glute Bridge", "sets": 3, "reps": 10,
    }])
    weekly_action_storage.save_plan(EMAIL_A, next_plan, next_thursday)

    reply = client.post(CHAT, headers=TOKEN_A, json={"message": f"Cho mình xem lịch tập thứ 5 ngày {next_thursday:%d/%m}"}).json()
    assert f"Thứ 5 tuần sau ({next_thursday:%d/%m/%Y}): Glute Bridge" in reply["reply"]
    assert reply["preview"] is None
    conflict = client.post(CHAT, headers=TOKEN_A, json={"message": f"Cho mình xem lịch tập thứ 4 ngày {next_thursday:%d/%m}"}).json()
    assert "Bạn muốn xem lịch theo thứ hay theo ngày" in conflict["reply"]
    assert conflict["preview"] is None


@pytest.mark.parametrize("follow_up", [False, True])
def test_move_to_day_after_tomorrow(env, follow_up):
    client, _plan, _history = env
    if follow_up:
        initial = client.post(CHAT, headers=TOKEN_A, json={"message": "Dời lịch thứ 4"}).json()
        assert initial["preview"] is None
    message = "Ngày mốt" if follow_up else "Dời lịch thứ 4 sang ngày mốt"

    reply = client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()
    assert reply["action"] == "move_workout_day"
    assert reply["preview"]
    assert (reply["params"]["from_day"], reply["params"]["to_day"]) == ("Thứ 4", "Thứ 6")
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_deload_respects_request_to_keep_sets(env, monkeypatch):
    client, _plan, _history = env
    monkeypatch.setattr(
        capybara_agent, "complete_with_ollama",
        lambda *_args, **_kwargs: '{"intent":"QA_FITNESS_APP","reply":"Capy sẽ giữ nguyên lịch."}',
    )

    reply = client.post(CHAT, headers=TOKEN_A, json={"message": "Giảm tải 30%, không giảm số hiệp"}).json()
    assert reply["preview"]
    assert reply["params"]["percentage"] == 0.3
    change = reply["diff"]["changes"][0]
    assert (change["old_exercise"]["reps"], change["new_exercise"]["reps"]) == (10, 7)
    assert change["old_exercise"]["sets"] == change["new_exercise"]["sets"] == 3
    assert weekly_action_storage.read_plan(EMAIL_A) is None


def test_brief_and_weekly_review_use_auth_account_data(env):
    client, _plan, _history = env
    today = capybara.date.today()
    progress._progress_path(EMAIL_A).write_text(json.dumps({
        "workout_history": [{
            "exercise_id": "squat", "reps": 20, "status": "completed",
            "actual_date": today.isoformat(), "duration_sec": 120, "completion_rate": 90,
        }],
    }), encoding="utf-8")
    for headers, count in [(TOKEN_A, 1), (TOKEN_B, 0)]:
        reply = client.post(CHAT, headers=headers, json={"message": "Tuần này mình tập được mấy buổi?"}).json()
        assert reply["skill"] == "weekly_review"
        assert f"hoàn thành {count} buổi" in reply["reply"]
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": "Hôm nay tập gì? Nhóm cơ nào còn hồi phục?"}).json()
    assert reply["skill"] == "workout_brief"
    assert "Squat" in reply["reply"]
    assert "Đùi trước" in reply["reply"]


def test_ollama_can_route_an_unrecognized_request_to_a_draft(env, monkeypatch):
    client, _plan, _history = env
    planner.USER_SCHEDULES[EMAIL_A] = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    calls = []

    def complete(prompt, **kwargs):
        calls.append(prompt)
        return json.dumps({
            "intent": "RESCHEDULE_DELOAD",
            "reply": "Đã hiểu",
            "skill": "rest_days",
            "params": {"rest_days": 1, "week": "next", "rest_day": "Chủ Nhật"},
        })

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "Sắp lại giáo án giúp mình"})
    assert response.status_code == 200
    reply = response.json()
    assert [json.loads(prompt)["message"] for prompt in calls] == ["Sắp lại giáo án giúp mình"]
    assert reply["response_mode"] == "ollama"
    assert reply["preview"]
    assert reply["applied"] is False
    assert weekly_action_storage.read_plan(EMAIL_A, date.today() + timedelta(days=7)) is None


def test_natural_chat_uses_the_provider_then_requires_confirmation(env, monkeypatch):
    from src import local_ai

    client, _plan, _history = env
    calls = []

    class Response:
        status_code = 200

        def json(self):
            return {"message": {"content": json.dumps({
                "intent": "INJURY_REPORT", "skill": "legs_today", "reply": "Capy sẽ xem lại các bài dùng chân.",
            })}}

    def post(url, **kwargs):
        prompt = json.loads(kwargs["json"]["messages"][-1]["content"])
        assert "Lịch tuần này" in prompt["fit_sense_context"]
        calls.append((url, prompt["message"]))
        return Response()

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setattr(capybara_agent, "complete_with_ollama", local_ai.complete_with_ollama)
    monkeypatch.setattr(local_ai.requests, "post", post)
    natural = "Bữa nay cho hai chân nằm chơi, mình chỉ muốn tập phần còn lại"
    question = "Bỏ bài chân là gì?"
    wrong_day = "Tạm bỏ bài chân ngày mốt"
    for message in (question, wrong_day):
        assert client.post(CHAT, headers=TOKEN_A, json={"message": message}).json()["preview"] is None
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": natural}).json()
    assert calls == [(f"{local_ai.OLLAMA_BASE_URL}/api/chat", message) for message in (question, wrong_day, natural)]
    assert reply["response_mode"] == "ollama"
    assert reply["diff"]["changes"][0]["old_exercise"]["id"] == "squat"
    assert weekly_action_storage.read_plan(EMAIL_A) is None
    assert confirm(client, reply).json()["applied"] is True


def test_ollama_error_does_not_reply_save_history_or_discard_an_existing_preview(env, monkeypatch):
    client, _plan, history = env
    reply = client.post(CHAT, headers=TOKEN_A, json={"message": "Hãy gỡ các bài tập chân"}).json()
    calls = []

    def unavailable(message, **_options):
        calls.append(json.loads(message)["message"])
        raise capybara_agent.LocalAIServiceError("Ollama chưa phản hồi.")

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", unavailable)
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "Giảm tải 30%"})
    assert calls == ["Giảm tải 30%"]
    assert response.status_code == 503
    assert response.json() == {"detail": "Ollama chưa phản hồi."}
    assert len(history) == 1
    assert confirm(client, reply).json()["applied"] is True


def test_multiturn_move_and_contextual_no_change_replies(env):
    client, plan, _history = env
    monkeypatch_move = client.post(CHAT, headers=TOKEN_A, json={"message": "Đổi lịch tập giúp mình"}).json()
    assert monkeypatch_move["preview"] is None
    follow = client.post(CHAT, headers=TOKEN_A, json={"message": "Thứ 4 sang Thứ 5"}).json()
    assert follow["action"] == "move_workout_day"
    assert follow["preview"] is not None
    assert confirm(client, follow).json()["applied"] is True

    # Completed day deload gives specific reason instead of generic message
    planner.USER_SCHEDULES[EMAIL_A][2]["is_rest"] = False
    planner.USER_SCHEDULES[EMAIL_A][2]["exercises"] = [{"id": "squat", "name": "Squat", "sets": 3, "reps": 10}]
    planner.USER_SCHEDULES[EMAIL_A][2]["workout_status"] = "completed"
    deload_done = client.post(CHAT, headers=TOKEN_A, json={"message": "giảm tải 30%"}).json()
    assert deload_done["applied"] is False
    assert "hoàn thành" in deload_done["reply"].lower()

    # Wrist pain when schedule has no wrist-heavy exercise suggests safe alternatives
    wrist_safe = client.post(CHAT, headers=TOKEN_A, json={"message": "mỏi cổ tay"}).json()
    assert wrist_safe["applied"] is False
    assert "cổ tay" in wrist_safe["reply"].lower()
    assert "Lịch hiện tại đã phù hợp" not in wrist_safe["reply"]


def test_convert_specific_day_to_rest_day_chat_and_confirm(env):
    client, _plan, _history = env
    planner.USER_SCHEDULES[EMAIL_A][4] = {
        "day": "Thứ 6",
        "is_rest": False,
        "focus": "Lower Body",
        "exercises": [{"id": "glute_bridge", "name": "Glute Bridge", "sets": 3, "reps": 12}],
    }
    reply = client.post(
        CHAT,
        headers=TOKEN_A,
        json={"message": "Đổi Thứ 6 tuần này thành ngày nghỉ phục hồi giúp tôi"},
    ).json()
    assert reply["skill"] == "rest_days"
    assert reply["params"]["specific_rest_days"] == ["Thứ 6"]
    assert reply["preview"] is not None
    assert confirm(client, reply).json()["applied"] is True
    updated = planner.get_user_schedule(EMAIL_A)
    assert updated[4]["is_rest"] is True
    assert updated[4]["exercises"] == []
