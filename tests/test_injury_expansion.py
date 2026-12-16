"""Tests for 6 official injury regions, fallback muscle-group swaps, and preview-gated Profile sync."""

from copy import deepcopy
from datetime import date, timedelta
import json

import pytest
from fastapi.testclient import TestClient

from backend import weekly_action_storage
from backend.main import app
from backend.routers import auth, capybara, planner, progress
from src import capybara_agent, profile as profile_mod
from src.adaptive_weekly_plan import DAYS
from src.capybara_actions import restore_exercises_for_recovered_injury, swap_exercise_for_injury
from src.exercise_library import FALLBACK_PAIN_MUSCLES, INJURIES, load_catalog
from src.muscle_recovery import _extract_soreness_loads
from src.planner_generation import (
    INJURY_RESTRICTION_LABELS,
    _build_safe_workout_day,
    apply_profile_injury_change,
    extract_supported_profile_filters,
    restriction_label_to_injury,
)


def test_six_official_injuries_and_catalog_validation():
    assert set(INJURIES) == {"knee", "wrist", "shoulder", "lower_back", "neck", "ankle"}
    assert set(INJURY_RESTRICTION_LABELS) == set(INJURIES)
    catalog = load_catalog()
    assert len(catalog) == 28
    # Baseline safe movements remain completely clean across all 6 official limits
    all_limits = set(INJURIES)
    safe_all = [ex["id"] for ex in catalog if all_limits.isdisjoint(ex["avoid_if"])]
    assert {"dead_bug", "glute_bridge", "single_leg_bridge", "self_resisted_curl"} <= set(safe_all)


@pytest.mark.parametrize(("label", "expected"), [
    ("Khớp gối yếu (Tránh Squat quá sâu, Jumping)", "knee"),
    ("Cổ tay đau (Hạn chế Push-up sàn phẳng)", "wrist"),
    ("Khớp vai đau (Tránh Dips, chống đẩy nặng vai)", "shoulder"),
    ("Đau lưng / Thắt lưng (Tránh ưỡn lưng, bật nhảy)", "lower_back"),
    ("Đau cổ / Vai gáy (Tránh tì gập cổ, kéo sát mặt)", "neck"),
    ("Đau cổ chân (Tránh bật nhảy, nhón bắp chân)", "ankle"),
    ("Bắp tay săn chắc", None),
])
def test_profile_restriction_disambiguation(label, expected):
    assert restriction_label_to_injury(label) == expected
    _, parsed = extract_supported_profile_filters({"restrictions": [label]})
    assert parsed == ({expected} if expected else set())


@pytest.mark.parametrize(("phrase", "expected_joint"), [
    ("Mình bị đau cổ rồi", "neck"),
    ("Đau vai gáy quá", "neck"),
    ("Đau khớp vai", "shoulder"),
    ("Nhức cổ tay", "wrist"),
    ("Cổ chân bị sưng", "ankle"),
    ("Mỏi lưng trên", "upper_back"),
    ("Đau lưng dưới", "lower_back"),
    ("Đau cơ đùi quá", "thigh"),
    ("Mỏi khuỷu tay", "elbow"),
])
def test_vietnamese_compound_region_disambiguation(phrase, expected_joint):
    reply = capybara_agent.classify_intent(phrase, today=date(2026, 12, 16))
    assert reply.intent == "INJURY_REPORT"
    assert reply.action == "swap_exercise_for_injury"
    assert reply.params.joint == expected_joint


def test_cross_region_tier3_swap_and_recovery_restore():
    catalog = load_catalog()
    plan = [{"day": d, "is_rest": i != 2, "exercises": []} for i, d in enumerate(DAYS)]
    plan[2]["exercises"] = [
        {"id": "push_up", "name": "Hít đất", "sets": 3, "reps": 10},
        {"id": "bench_dip", "name": "Bench Dips", "sets": 3, "reps": 10},
    ]
    # Shoulder pain + bodyweight-only: chest/triceps push-ups and dips are unsafe,
    # so Tier-3 selects safe unaffected bodyweight/mat exercises without duplicates.
    swapped, diff = swap_exercise_for_injury(plan, "shoulder", catalog, 2, {"mat", "chair"})
    assert [c["status"] for c in diff] == ["replaced", "replaced"]
    ids = [ex["id"] for ex in swapped[2]["exercises"]]
    assert len(ids) == len(set(ids)) == 2
    by_id = {ex["id"]: ex for ex in catalog}
    assert all("shoulder" not in by_id[eid]["avoid_if"] for eid in ids)

    restored, rdiff = restore_exercises_for_recovered_injury(swapped, "shoulder", catalog, 2, {"mat", "chair"})
    assert len(rdiff) == 2
    assert all(c["status"] == "restored" for c in rdiff)
    assert [ex["id"] for ex in restored[2]["exercises"]] == ["push_up", "bench_dip"]


def test_fallback_elbow_pain_swaps_affected_exercises():
    catalog = load_catalog()
    by_id = {ex["id"]: ex for ex in catalog}
    plan = [{"day": d, "is_rest": i != 2, "exercises": []} for i, d in enumerate(DAYS)]
    plan[2]["exercises"] = [
        {"id": "bench_dip", "name": "Dips trên ghế", "sets": 3, "reps": 10},
        {"id": "self_resisted_curl", "name": "Gập tay trước tự kháng lực", "sets": 3, "reps": 10},
    ]
    elbow_muscles = FALLBACK_PAIN_MUSCLES["elbow"]
    swapped, diff = swap_exercise_for_injury(
        plan, "elbow", catalog, 2, set(), affected_muscles=elbow_muscles,
    )
    assert [c["status"] for c in diff] == ["replaced", "replaced"]
    for ex in swapped[2]["exercises"]:
        cat = by_id[ex["id"]]
        assert elbow_muscles.isdisjoint(cat["primary_muscles"] + cat["secondary_muscles"])


def test_capybara_chat_preview_gated_profile_add_and_remove(monkeypatch, tmp_path):
    today = date.today()
    wednesday = today + timedelta(days=2 - today.weekday())

    class TestDate(date):
        @classmethod
        def today(cls):
            return wednesday

    email = "sync.test@example.test"
    headers = {"X-FitSense-Session": "tok-sync"}
    plan = [{"day": d, "is_rest": i != 2, "exercises": []} for i, d in enumerate(DAYS)]
    plan[2]["exercises"] = [{"id": "squat", "name": "Squat", "sets": 3, "reps": 10}]

    monkeypatch.setattr(capybara, "date", TestDate)
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "plans")
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path / "progress")
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(capybara, "_REST_CONTEXT", {})
    monkeypatch.setattr(capybara, "_MOVE_CONTEXT", {})
    monkeypatch.setattr(auth, "SESSION_TOKENS", {"tok-sync": {"user_email": email, "is_logged_in": True}})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {email: deepcopy(plan)})
    monkeypatch.setattr(capybara, "append_chat_exchange", lambda *args: None)

    profile_mod.save_profile(email, {
        "name": "Sync Tester",
        "email": email,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": [profile_mod.NO_RESTRICTIONS],
        "equipment": ["Thảm yoga/thể dục"],
        "days_per_week": 3,
        "session_duration_minutes": 45,
    })

    def fake_llm(prompt, **_kw):
        msg = json.loads(prompt)["message"] if prompt.startswith("{") else prompt
        rep = capybara_agent.classify_intent(msg, today=wednesday)
        return rep.model_dump_json(include={"intent", "reply", "skill", "params"})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_llm)
    client = TestClient(app)

    # 1) Report lower_back pain -> preview must include BOTH Profile add + schedule swap, neither saved yet
    r1 = client.post("/api/capybara/chat", headers=headers, json={"message": "Mình bị đau lưng dưới"}).json()
    assert r1["applied"] is False
    assert r1["action"] == "swap_exercise_for_injury"
    assert any("Hồ sơ:" in line for line in r1["preview"]["changes"])
    assert r1["diff"]["changes"][0]["status"] == "replaced"
    assert profile_mod.load_profile(email)["restrictions"] == [profile_mod.NO_RESTRICTIONS]

    # 2) Confirm apply -> both Profile restriction and weekly schedule persist
    c1 = client.post("/api/capybara/chat/confirm", headers=headers, json={"draft_id": r1["preview"]["id"], "apply": True}).json()
    assert c1["applied"] is True
    assert INJURY_RESTRICTION_LABELS["lower_back"] in profile_mod.load_profile(email)["restrictions"]
    swapped_id = weekly_action_storage.read_plan(email, wednesday)[2]["exercises"][0]["id"]
    assert swapped_id != "squat"

    # 3) Negation trap while injured -> MUST NOT trigger deload or clear injury
    trap = client.post(
        "/api/capybara/chat",
        headers=headers,
        json={"message": "Hôm nay mình hết đau lưng rồi, đừng giảm tải 30% nhé"},
    ).json()
    assert trap["applied"] is None
    assert trap["preview"] is None

    # 4) Confirm recovery -> preview removes lower_back from Profile and restores Squat
    r2 = client.post("/api/capybara/chat", headers=headers, json={"message": "Mình hết đau lưng dưới rồi"}).json()
    assert r2["applied"] is False
    assert r2["action"] == "remove_injury_restriction"
    assert any("Gỡ hạn chế" in line for line in r2["preview"]["changes"])
    assert INJURY_RESTRICTION_LABELS["lower_back"] in profile_mod.load_profile(email)["restrictions"]

    c2 = client.post("/api/capybara/chat/confirm", headers=headers, json={"draft_id": r2["preview"]["id"], "apply": True}).json()
    assert c2["applied"] is True
    assert profile_mod.load_profile(email)["restrictions"] == [profile_mod.NO_RESTRICTIONS]
    assert weekly_action_storage.read_plan(email, wednesday)[2]["exercises"][0]["id"] == "squat"

    # 5) Recovery when no restriction is in Profile -> friendly reply without confirm card
    r3 = client.post("/api/capybara/chat", headers=headers, json={"message": "Mình hết đau cổ rồi"}).json()
    assert r3["preview"] is None
    assert r3["action"] is None


def test_expanded_soreness_evaluation_meta_and_recovery_loads():
    client = TestClient(app)
    meta = client.get("/api/progress/evaluation-meta").json()
    for opt in ("Khớp vai", "Cổ / Vai gáy", "Cổ chân"):
        assert opt in meta["soreness_options"]
    loads = _extract_soreness_loads({
        "doms_severity": "moderate",
        "soreness": ["Khớp vai", "Cổ / Vai gáy", "Cổ chân"],
    })
    assert loads["shoulders"] >= 0.5
    assert loads["back"] > 0
    assert loads["calves"] > 0


def test_bug1_equipment_chat_never_hallucinates_preview(monkeypatch):
    def lying_llm(*_a, **_kw):
        return json.dumps({
            "intent": "QA_FITNESS_APP",
            "reply": "Capy đã ghi nhận xà đơn và ghế tập mới vào Hồ sơ. Bạn xem trước rồi chọn Áp dụng nhé. 🦫✨",
        })

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", lying_llm)
    reply = capybara_agent.respond_to_message(
        "Nhà mình mới mua thêm xà đơn và ghế tập, cập nhật vào hồ sơ và thêm bài tập tương ứng vào lịch giúp mình"
    )
    assert reply.intent == "QA_FITNESS_APP"
    assert reply.action is None
    assert reply.skill is None
    assert "xà đơn" in reply.reply.lower()
    assert "Ghế tựa" in reply.reply
    assert "chọn Áp dụng" not in reply.reply


def test_bug5_declined_deload_with_technique_question_keeps_answer(monkeypatch):
    def fake_llm(*_a, **_kw):
        return json.dumps({
            "intent": "QA_FITNESS_APP",
            "reply": "Khi hít đất hãy khép khuỷu tay 45 độ và siết bụng.",
        })

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_llm)
    msg = "Hôm nay mình không mệt và không cần giảm tải 30%, chỉ cho mình mẹo tập hít đất đúng kỹ thuật thôi"
    online_res = capybara_agent.respond_to_message(msg)
    assert online_res.intent == "QA_FITNESS_APP"
    assert online_res.action is None
    assert online_res.skill is None
    assert "giữ nguyên lịch" in online_res.reply
    assert "khuỷu tay 45 độ" in online_res.reply

    offline_res = capybara_agent.classify_intent(msg)
    assert offline_res.intent == "QA_FITNESS_APP"
    assert offline_res.action is None
    assert "chống đẩy" in offline_res.reply.lower()


def test_bug2_and_bug3_paused_swap_action_result_unpause_and_form_tip(monkeypatch, tmp_path):
    today = date.today()
    wednesday = today + timedelta(days=2 - today.weekday())

    class TestDate(date):
        @classmethod
        def today(cls):
            return wednesday

    email = "paused.fix@example.test"
    headers = {"X-FitSense-Session": "tok-pause"}
    plan = [{"day": d, "is_rest": i not in {2, 4}, "exercises": []} for i, d in enumerate(DAYS)]
    plan[4]["exercises"] = [{"id": "custom_triceps", "name": "Custom Pushdown", "sets": 3, "reps": 12}]

    monkeypatch.setattr(capybara, "date", TestDate)
    monkeypatch.setattr(planner, "_today", lambda: wednesday)
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "plans")
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path / "progress")
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(auth, "SESSION_TOKENS", {"tok-pause": {"user_email": email, "is_logged_in": True}})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {email: deepcopy(plan)})
    monkeypatch.setattr(capybara, "append_chat_exchange", lambda *args: None)
    profile_mod.save_profile(email, {
        "name": "Pause Fix",
        "email": email,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": [profile_mod.NO_RESTRICTIONS],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        "days_per_week": 2,
        "session_duration_minutes": 45,
    })

    def fake_llm(prompt, **_kw):
        msg = json.loads(prompt)["message"] if prompt.startswith("{") else prompt
        return capybara_agent.classify_intent(msg, today=wednesday).model_dump_json(include={"intent", "reply", "skill", "params"})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_llm)
    client = TestClient(app)

    # Confirm paused-only swap produces structured string action_result (never None or dict)
    r1 = client.post("/api/capybara/chat", headers=headers, json={"message": "Đau gối quá"}).json()
    c1 = client.post("/api/capybara/chat/confirm", headers=headers, json={"draft_id": r1["preview"]["id"], "apply": True}).json()
    assert c1["action_result"] is not None
    assert isinstance(c1["action_result"]["old_exercise"], str)
    assert c1["action_result"]["status"] == "paused"

    # Realigning a paused day replaces/opens safely without leaving 0 playable exercises and updates form_tip
    catalog = load_catalog()
    curl_ex = next(ex for ex in catalog if ex["id"] == "self_resisted_curl")
    push_paused = {"id": "push_up", "name": "Hít đất chuẩn", "sets": 3, "reps": 10, "paused": True, "pause_reason": "temp", "form_tip": "Đặt tay dưới vai hơi rộng hơn vai"}
    replaced = planner._apply_replacement_fields(push_paused, curl_ex, "Thay thế")
    assert "paused" not in replaced
    assert "pause_reason" not in replaced
    assert replaced["form_tip"] == curl_ex["steps"][0]
    assert "vai hơi rộng hơn vai" not in replaced["form_tip"]

    # Equip-only profile update must not claim injury protection
    plan_eq = [{"day": d, "is_rest": i != 4, "exercises": []} for i, d in enumerate(DAYS)]
    plan_eq[4]["exercises"] = [
        {"id": "bench_dip", "name": "Dips trên ghế", "sets": 3, "reps": 10, "paused": True, "pause_reason": "test"},
    ]
    planner.USER_SCHEDULES[email] = deepcopy(plan_eq)
    resp = client.put("/api/profile", headers=headers, json={
        "name": "Pause Fix",
        "email": email,
        "age": 22,
        "height_cm": 170,
        "weight_kg": 65,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": [profile_mod.NO_RESTRICTIONS],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        "days_per_week": 2,
        "session_duration_minutes": 45,
    }).json()
    assert "bảo vệ bạn khỏi chấn thương" not in resp["message"]
    assert all(not ex.get("paused") for ex in planner.get_user_schedule(email)[4]["exercises"] if not planner.get_user_schedule(email)[4].get("is_rest"))


def test_bug4_rest_days_syncs_profile_and_reports_accurate_counts(monkeypatch, tmp_path):
    today = date.today()
    wednesday = today + timedelta(days=2 - today.weekday())

    class TestDate(date):
        @classmethod
        def today(cls):
            return wednesday

    email = "restdays.sync@example.test"
    headers = {"X-FitSense-Session": "tok-rest"}
    plan = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)

    monkeypatch.setattr(capybara, "date", TestDate)
    monkeypatch.setattr(planner, "_today", lambda: wednesday)
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "plans")
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path / "progress")
    monkeypatch.setattr(capybara, "_PENDING_PLANS", {})
    monkeypatch.setattr(capybara, "_REST_CONTEXT", {})
    monkeypatch.setattr(auth, "SESSION_TOKENS", {"tok-rest": {"user_email": email, "is_logged_in": True}})
    monkeypatch.setattr(planner, "USER_SCHEDULES", {email: deepcopy(plan)})
    monkeypatch.setattr(capybara, "append_chat_exchange", lambda *args: None)
    profile_mod.save_profile(email, {
        "name": "Rest Sync",
        "email": email,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": [INJURY_RESTRICTION_LABELS["shoulder"]],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        "days_per_week": 4,
        "session_duration_minutes": 45,
    })

    def fake_llm(prompt, **_kw):
        msg = json.loads(prompt)["message"] if prompt.startswith("{") else prompt
        return capybara_agent.classify_intent(msg, today=wednesday).model_dump_json(include={"intent", "reply", "skill", "params"})

    monkeypatch.setattr(capybara_agent, "complete_with_ollama", fake_llm)
    client = TestClient(app)

    preview = client.post("/api/capybara/chat", headers=headers, json={
        "message": "Tuần này mình chỉ tập Thứ 5, Thứ 7 và nghỉ các ngày còn lại",
    }).json()
    # Mon + Tue stay locked active + Thu + Sat = 4 active, 3 rest; summary must match exact counts
    assert "4 buổi tập, 3 ngày nghỉ" in preview["reply"]
    assert any("2 ngày tập/tuần" in line for line in preview["preview"]["changes"])

    # Building a new workout day under shoulder pain must pick a compatible focus (not Push Focus)
    built = _build_safe_workout_day(
        "Thứ 6",
        4,
        deepcopy(plan),
        profile={"fitness_level": "Beginner", "restrictions": [INJURY_RESTRICTION_LABELS["shoulder"]], "equipment": []},
        catalog=load_catalog(),
        used_template_keys=set(),
        target_days=3,
    )
    assert "Push" not in built["focus"]
    assert "Ngực" not in built["focus"]

    confirmed = client.post("/api/capybara/chat/confirm", headers=headers, json={
        "draft_id": preview["preview"]["id"], "apply": True,
    }).json()
    assert confirmed["applied"] is True
    assert confirmed["skill"] == "rest_days"
    assert confirmed["action_result"] is not None
    assert confirmed["action_required"] is True
    assert profile_mod.load_profile(email)["days_per_week"] == 2


def test_bug6_ankle_pain_beginner_reps_scaling_and_library_badges(monkeypatch, tmp_path):
    catalog = load_catalog()
    by_id = {ex["id"]: ex for ex in catalog}
    plan = [{"day": d, "is_rest": i != 5, "exercises": []} for i, d in enumerate(DAYS)]
    plan[5]["exercises"] = [
        {"id": "march_in_place", "name": "Đi bộ tại chỗ (March in Place)", "sets": 3, "reps": 40},
    ]
    swapped, diff = swap_exercise_for_injury(
        plan, "ankle", catalog, 2, set(), max_difficulty="Beginner (Người mới bắt đầu)",
    )
    assert diff[0]["status"] == "replaced"
    new_ex = swapped[5]["exercises"][0]
    assert new_ex["id"] != "push_up"
    assert by_id[new_ex["id"]]["difficulty"] == "Beginner"
    assert isinstance(new_ex["reps"], int) and new_ex["reps"] <= 14

    email = "ankle.lib@example.test"
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(auth, "SESSION_TOKENS", {"tok-ankle": {"user_email": email, "is_logged_in": True}})
    profile_mod.save_profile(email, {
        "name": "Ankle QA",
        "email": email,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": [INJURY_RESTRICTION_LABELS["ankle"]],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        "days_per_week": 4,
        "session_duration_minutes": 45,
    })
    client = TestClient(app)
    res = client.get("/api/exercises", headers={"X-FitSense-Session": "tok-ankle"}).json()
    warned = [ex["id"] for ex in res["exercises"] if ex["has_personal_warning"]]
    assert len(warned) == 7
