import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.routers.capybara import router
from src import capybara_agent, local_ai
from src.local_ai import LocalAIServiceError


@pytest.mark.parametrize(("message", "intent", "action", "params"), [
    ("Mẹo chống đẩy", "QA_FITNESS_APP", None, {}),
    ("Mở Live HUD ở đâu?", "QA_FITNESS_APP", None, {}),
    ("Squat có làm đau gối không?", "QA_FITNESS_APP", None, {}),
    ("Nếu bị đau cổ tay khi tập thì sao?", "QA_FITNESS_APP", None, {}),
    ("Đầu gối là gì?", "QA_FITNESS_APP", None, {}),
    ("Hôm nay, tôi không còn đau gối", "INJURY_REPORT", "remove_injury_restriction", {"joint": "knee"}),
    ("Mình hết đau lưng dưới rồi", "INJURY_REPORT", "remove_injury_restriction", {"joint": "lower_back"}),
    ("Hôm nay mình hết đau gối rồi, đừng giảm tải 30% nhé", "QA_FITNESS_APP", None, {}),
    ("Bạn mình đau đầu gối", "QA_FITNESS_APP", None, {}),
    ("Đừng dời lịch thứ 4 sang thứ 5", "QA_FITNESS_APP", None, {}),
    ("Không cần giảm tải 30%", "QA_FITNESS_APP", None, {}),
    ("Chưa cần giảm tải 30%", "QA_FITNESS_APP", None, {}),
    ("Giảm tải nghĩa là gì?", "QA_FITNESS_APP", None, {}),
    ("Chỉ mình cách đổi lịch tập", "QA_FITNESS_APP", None, {}),
    ("Đau đầu gối", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "knee"}),
    ("Toi dau goi khi squat", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "knee"}),
    ("Cổ tay mình bị nhức sau khi tập", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "wrist"}),
    ("Vai mình đau", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "shoulder"}),
    ("Đau vùng thắt lưng", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "lower_back"}),
    ("Đau cổ và vai gáy", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "neck"}),
    ("Mình bị đau cổ chân", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "ankle"}),
    ("Mỏi khuỷu tay khi chống đẩy", "INJURY_REPORT", "swap_exercise_for_injury", {"joint": "elbow"}),
    ("Đau gối và nhức cổ tay", "INJURY_REPORT", None, {}),
    ("Đau gối và cổ tay", "INJURY_REPORT", None, {}),
    ("Mình bị đau quá", "INJURY_REPORT", None, {}),
    ("Đau gối, dời lịch sang thứ 5", "INJURY_REPORT", None, {"joint": "knee"}),
    ("Dời lịch hôm nay", "RESCHEDULE_DELOAD", None, {"from_day": "Thứ 4"}),
    ("Dời lịch sang thứ 6", "RESCHEDULE_DELOAD", None, {"to_day": "Thứ 6"}),
    ("Dời thứ tư qua thứ năm", "RESCHEDULE_DELOAD", "move_workout_day", {"from_day": "Thứ 4", "to_day": "Thứ 5"}),
    ("Doi lich hom nay sang ngay mai", "RESCHEDULE_DELOAD", "move_workout_day", {"from_day": "Thứ 4", "to_day": "Thứ 5"}),
    ("Chuyển buổi tập t4 sang CN", "RESCHEDULE_DELOAD", "move_workout_day", {"from_day": "Thứ 4", "to_day": "Chủ Nhật"}),
    ("Dời lịch thứ 4 sang thứ tư", "RESCHEDULE_DELOAD", None, {"from_day": "Thứ 4", "to_day": "Thứ 4"}),
    ("Dời sang thứ 5 buổi thứ 4", "RESCHEDULE_DELOAD", "move_workout_day", {"from_day": "Thứ 4", "to_day": "Thứ 5"}),
    ("Dời lịch thứ 4 hay thứ 5", "RESCHEDULE_DELOAD", None, {}),
    ("Hoán đổi thứ 4 và thứ 5", "RESCHEDULE_DELOAD", "move_workout_day", {"from_day": "Thứ 4", "to_day": "Thứ 5"}),
    ("Giảm tải 30%", "RESCHEDULE_DELOAD", "apply_instant_deload", {"percentage": 0.3}),
    ("Cho mình giảm tải", "RESCHEDULE_DELOAD", None, {}),
    ("Giam khoi luong 12,5 phan tram", "RESCHEDULE_DELOAD", "apply_instant_deload", {"percentage": 0.125}),
    ("Giảm tải -10%", "RESCHEDULE_DELOAD", None, {}),
    ("Giảm tải 100%", "RESCHEDULE_DELOAD", None, {}),
    ("Giảm tải 30", "RESCHEDULE_DELOAD", None, {}),
    ("Giảm tải 20% hay 30%", "RESCHEDULE_DELOAD", None, {}),
    ("Dời lịch thứ 4 sang thứ 5 và giảm tải", "RESCHEDULE_DELOAD", None, {}),
])
def test_offline_intents(message, intent, action, params):
    result = capybara_agent.classify_intent(message, today=date(2026, 11, 18))
    assert result.intent == intent
    assert result.action == action
    assert result.params.model_dump(exclude_none=True) == params
    assert result.reply.endswith("🦫✨")


def test_move_does_not_treat_next_monday_as_part_of_this_week():
    result = capybara_agent.classify_intent("Dời lịch hôm nay sang ngày mai", today=date(2026, 11, 22))
    assert result.params.from_day == "Chủ Nhật"
    assert result.params.to_day is None
    assert result.action is None
    assert "trong tuần này" in result.reply


def test_move_to_day_after_tomorrow_cannot_cross_into_next_week():
    result = capybara_agent.classify_intent("Dời lịch thứ 7 sang ngày mốt", today=date(2026, 12, 19))
    assert result.params.from_day == "Thứ 7"
    assert result.params.to_day is None
    assert result.action is None
    assert "trong tuần này" in result.reply


def test_disconnected_ollama_reports_a_connection_error(monkeypatch):
    def disconnected(*_args, **_kwargs):
        raise local_ai.requests.ConnectionError

    monkeypatch.setattr(local_ai.requests, "post", disconnected)
    with pytest.raises(LocalAIServiceError, match="Chưa kết nối được Ollama"):
        capybara_agent.respond_to_message("Mẹo chống đẩy")


def test_local_library_classification_has_a_fitsense_answer():
    result = capybara_agent.classify_intent("Xem thư viện ở đâu?")
    assert "Mở mục Thư viện" in result.reply


def test_local_ai_sends_system_and_user_messages_for_chat(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    sent = {}

    class Response:
        status_code = 200

        def json(self):
            return {"message": {"content": "{}"}, "done_reason": "stop"}

    def post(url, **kwargs):
        assert url == "http://127.0.0.1:11434/api/chat"
        assert "headers" not in kwargs
        sent.update(kwargs)
        return Response()

    monkeypatch.setattr(local_ai.requests, "post", post)
    response = local_ai.complete_with_ollama(
        "Mẹo chống đẩy", system_prompt="Capybara", max_tokens=320, timeout=(2.0, 5.0),
    )
    assert response == "{}"
    assert sent["json"]["model"] == "qwen3.5:4b"
    assert sent["json"]["messages"] == [
        {"role": "system", "content": "Capybara"}, {"role": "user", "content": "Mẹo chống đẩy"},
    ]
    assert sent["json"]["format"] == "json"
    assert sent["json"]["options"]["num_predict"] == 320
    assert sent["json"]["think"] is False
    assert sent["timeout"] == (2.0, 5.0)


def test_qwen_answers_with_capybara_system_prompt(monkeypatch):
    calls = []

    def complete(message, **kwargs):
        calls.append((message, kwargs))
        return json.dumps({"intent": "QA_FITNESS_APP", "reply": "Mở mục Thư viện để xem bài tập. 🦫✨ "})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    reply = capybara_agent.respond_to_message("Xem thư viện ở đâu?")
    assert reply.reply == "Mở mục Thư viện để xem bài tập. 🦫✨"
    assert calls[0][0] == "Xem thư viện ở đâu?"
    assert "Capybara" in calls[0][1]["system_prompt"]
    assert calls[0][1]["timeout"] == (3.0, 120.0)
    assert calls[0][1]["response_schema"]["required"] == ["intent", "reply"]


@pytest.mark.parametrize("bad_payload", [
    "not json",
    '{"intent": "UNKNOWN", "reply": "Xin chào"}',
    '{"intent": "QA_FITNESS_APP", "reply": 29}',
    '{"intent": "QA_FITNESS_APP", "reply": "🦫✨ "}',
    '{"intent": "QA_FITNESS_APP", "reply": "Đã dời", "action": "move_workout_day"}',
])
def test_invalid_qwen_output_reports_an_error(monkeypatch, bad_payload):
    monkeypatch.setattr(capybara_agent, "complete_with_ollama", lambda *_a, **_kw: bad_payload)
    message = "Mẹo chống đẩy"
    with pytest.raises(LocalAIServiceError):
        capybara_agent.respond_to_message(message)


def test_qwen_timeout_reports_an_error(monkeypatch):

    def timeout(*_args, **_kwargs):
        raise LocalAIServiceError("timeout")

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", timeout)
    with pytest.raises(LocalAIServiceError, match="timeout"):
        capybara_agent.respond_to_message("Mẹo chống đẩy")


def test_ollama_interprets_natural_deload_and_ignores_requests_for_other_days(monkeypatch):
    monkeypatch.setattr(
        capybara_agent, "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({
            "intent": "RESCHEDULE_DELOAD", "reply": "Capy sẽ xem trước mức giảm một phần tư.",
            "skill": "deload_today", "params": {"percentage": 0.25},
        }),
    )
    result = capybara_agent.respond_to_message("Giảm tải cho mình một phần tư nhé")
    assert result.action == "apply_instant_deload"
    assert result.params.percentage == 0.25
    assert result.response_mode == "ollama"
    result = capybara_agent.respond_to_message("Giảm tải một phần tư cho ngày mốt")
    assert result.action is None
    assert "hôm nay" in result.reply


def test_ollama_leg_pain_report_asks_for_details_instead_of_changing_plan(monkeypatch):
    monkeypatch.setattr(
        capybara_agent, "complete_with_ollama",
        lambda *_a, **_kw: json.dumps({
            "intent": "INJURY_REPORT", "skill": "legs_today", "reply": "Capy sẽ bỏ bài chân.",
        }),
    )
    result = capybara_agent.respond_to_message("Tôi bị đau chân khi nhảy")
    assert "Bạn đang đau ở đâu trên chân" in result.reply
    assert result.response_mode == "ollama"
    assert result.action is None
    assert result.skill is None


def test_ollama_leg_request_keeps_definition_and_day_limit_accurate(monkeypatch):
    calls = []

    def complete(message, **_kwargs):
        calls.append(message)
        return '{"intent":"QA_FITNESS_APP","reply":"Đã chỉnh lịch tập cho ngày mốt."}'

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    messages = ["Bỏ bài chân là gì?", "Tạm bỏ bài chân ngày mốt"]
    definition, outside_today = [capybara_agent.respond_to_message(message) for message in messages]
    assert calls == messages
    assert "xem những bài bị ảnh hưởng" in definition.reply
    assert "buổi hôm nay" in outside_today.reply
    for result in (definition, outside_today):
        assert result.response_mode == "ollama"
        assert result.action is None
        assert result.skill is None


def test_qwen_can_request_clarification_but_cannot_supply_a_schedule_action(monkeypatch):
    monkeypatch.setattr(
        capybara_agent, "complete_with_ollama",
        lambda *_a, **_kw: '{"intent": "RESCHEDULE_DELOAD", "reply": "Đã sửa lịch"}',
    )
    result = capybara_agent.respond_to_message("Sắp lại giáo án giúp mình")
    assert result.intent == "RESCHEDULE_DELOAD"
    assert result.action is None
    assert result.params.model_dump(exclude_none=True) == {}
    assert "Bạn muốn" in result.reply


@pytest.mark.parametrize(("message", "skill", "params", "expected"), [
    ("Capy ơi, mình chỉ hỏi thôi, đừng giảm tải 30%", "deload_today", {"percentage": 0.3}, "giữ nguyên"),
    ("Mình vẫn tập như lịch, khỏi giảm tải 30%.", "deload_today", {"percentage": 0.3}, "giữ nguyên"),
    ('Ví dụ: "giảm tải 30%". Giải thích câu này.', "deload_today", {"percentage": 0.3}, "Giảm tải là"),
    ("Giảm tải −30%", "deload_today", {"percentage": 0.3}, "bao nhiêu phần trăm"),
    ("Giảm tải 20–30%", "deload_today", {"percentage": 0.3}, "bao nhiêu phần trăm"),
    ("Giảm tải 1/0", "deload_today", {"percentage": 0.3}, "bao nhiêu phần trăm"),
    ("Giảm tải một chút", "deload_today", {"percentage": 0.3}, "bao nhiêu phần trăm"),
    ("Dời lịch thứ 4 hay thứ 5?", "move_workout", {"from_day": "Thứ 4", "to_day": "Thứ 5"}, "ngày nào"),
    ("Dời từ thứ 4 sang thứ 5 và giảm tải 30%", "move_workout", {}, "trước"),
    ("Nghỉ 2 hay 3 ngày", "rest_days", {"rest_days": 3, "week": "next"}, "một con số"),
    ("🦫???", "shoulder_today", {}, "chưa hiểu"),
])
def test_unclear_or_read_only_message_cannot_become_a_model_proposal(monkeypatch, message, skill, params, expected):
    calls = []

    def complete(prompt, **_options):
        calls.append(prompt)
        return json.dumps({"intent": "QA_FITNESS_APP", "reply": "Model chọn nhầm thao tác.", "skill": skill, "params": params})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    reply = capybara_agent.respond_to_message(message, today=date(2026, 12, 16))
    assert calls == [message]
    assert reply.action is None and reply.skill is None
    assert expected in reply.reply


def test_qwen_is_called_for_clear_requests_without_overriding_local_actions(monkeypatch):
    calls = []

    def complete(message, **kwargs):
        calls.append(message)
        return '{"intent":"QA_FITNESS_APP","reply":"Đã hiểu."}'

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", complete)
    assert capybara_agent.respond_to_message("Đau đầu gối").params.joint == "knee"
    assert capybara_agent.respond_to_message("Giảm tải 30%").params.percentage == 0.3
    assert capybara_agent.respond_to_message("Đừng giảm tải 30%").action is None
    assert calls == ["Đau đầu gối", "Giảm tải 30%", "Đừng giảm tải 30%"]


def test_chat_endpoint_preserves_dispatcher_contract(monkeypatch):
    monkeypatch.setattr(capybara_agent, "complete_with_ollama", lambda *_a, **_kw: '{"intent":"QA_FITNESS_APP","reply":"Đã hiểu."}')
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    response = client.post("/api/capybara/chat", json={"message": "Dời thứ 4 sang thứ 5"})
    assert response.status_code == 200
    assert response.json() == {
        "persisted": False, "persistence_error": None,
        "action_required": True, "mood": "thinking",
        "applied": False, "diff": None, "action_result": None, "preview": None,
        "skill": None, "response_mode": "ollama",
        "intent": "RESCHEDULE_DELOAD", "action": "move_workout_day",
        "params": {"joint": None, "from_day": "Thứ 4", "to_day": "Thứ 5", "percentage": None,
                   "rest_days": None, "week": None, "rest_day": None},
        "reply": "Bạn đăng nhập để Capy cập nhật lịch tập nhé. 🦫✨",
    }
    assert client.post("/api/capybara/chat", json={"message": "  "}).status_code == 422
    assert client.post("/api/capybara/chat", json={"message": "a" * 1001}).status_code == 422


def test_ollama_answers_hypothetical_and_non_action_questions_safely(monkeypatch):
    for msg, expected in [
        ("Cách tập squat đúng kỹ thuật?", "Giữ lưng trung lập và hạ hông sâu vừa sức."),
        ("Tại sao tập squat lại đau lưng?", "Có thể do võng lưng hoặc thiếu gồng core."),
        ("Nếu bị đau cổ tay khi chống đẩy thì sao?", "Nếu thấy đau khi tập, bạn nên dừng động tác gây đau."),
        ("Bạn mình hôm nay không còn đau gối nữa", "Tuyệt vời! Bạn ấy có thể quay lại tập nhẹ nhàng."),
    ]:
        monkeypatch.setattr(
            capybara_agent,
            "complete_with_ollama",
            lambda *_a, text=expected, **_kw: json.dumps({"intent": "QA_FITNESS_APP", "reply": text, "action": None}),
        )
        res = capybara_agent.respond_to_message(msg)
        assert res.response_mode == "ollama"
        assert res.action is None
        assert res.skill is None
        assert expected in res.reply


def test_offline_catalog_qa_symptom_expansion_and_multiturn_move():
    squat_qa = capybara_agent.classify_intent("Cách tập squat đúng?")
    assert squat_qa.response_mode == "offline"
    assert squat_qa.intent == "QA_FITNESS_APP"
    assert "Squat" in squat_qa.reply

    wrist_tired = capybara_agent.classify_intent("Mỏi cổ tay quá", today=date(2026, 11, 18))
    assert wrist_tired.intent == "INJURY_REPORT"
    assert wrist_tired.action == "swap_exercise_for_injury"
    assert wrist_tired.params.joint == "wrist"

    turn1 = capybara_agent.classify_intent("Đổi lịch tập giúp mình", today=date(2026, 11, 18))
    assert turn1.action is None
    turn2 = capybara_agent.classify_intent("Thứ 6 sang Thứ 7", today=date(2026, 11, 18), move_context=turn1.params)
    assert turn2.action == "move_workout_day"
    assert turn2.params.from_day == "Thứ 6"
    assert turn2.params.to_day == "Thứ 7"

    prevent = capybara_agent.classify_intent(
        "Hướng dẫn hít đất đúng kỹ thuật để không bị đau cổ tay và võng lưng",
        today=date(2026, 12, 14),
    )
    assert prevent.intent == "QA_FITNESS_APP"
    assert prevent.action is None
    assert prevent.skill is None

    make_rest = capybara_agent.classify_intent(
        "Đổi Thứ 6 tuần này thành ngày nghỉ phục hồi giúp tôi",
        today=date(2026, 12, 14),
    )
    assert make_rest.intent == "RESCHEDULE_DELOAD"
    assert make_rest.skill == "rest_days"
    assert make_rest.params.specific_rest_days == ["Thứ 6"]
    assert make_rest.params.week == "current"
