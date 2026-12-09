from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend import weekly_action_storage
from backend.main import app
from backend.routers import auth, capybara, planner
from src.adaptive_weekly_plan import DAYS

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
    monkeypatch.delenv("FITAI_API_KEY", raising=False)
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path)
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
    assert reply["applied"] is True
    assert reply["diff"]["changes"][0]["new_exercise"]["id"] == "glute_bridge"
    assert weekly_action_storage.read_plan(EMAIL_A)[2]["exercises"][0]["id"] == "glute_bridge"
    assert plan[2]["exercises"][0]["id"] == "squat"
    assert history[0][0] == EMAIL_A
    assert history[0][2]["diff"] == reply["diff"]


def test_move_is_visible_in_planner_and_isolated_by_request(env):
    client, plan, _history = env
    response = client.post(CHAT, headers=TOKEN_A, json={"message": "dời lịch thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json()["applied"] is True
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
    second = client.post(CHAT, headers=TOKEN_A, json={"message": "giảm tải 30%"})
    assert first.json()["applied"] is True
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
    assert response.json()["applied"] is False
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
