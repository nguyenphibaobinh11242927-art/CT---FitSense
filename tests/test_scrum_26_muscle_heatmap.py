"""Unit & Integration Tests for SCRUM-26: Muscle Heatmap & Recovery Matrix.

Kiểm thử toàn diện:
  1. Chu kỳ hồi phục 48h cho 5 nhóm cơ lớn & 24h cho 5 nhóm cơ nhỏ (CT D6 & P5).
  2. Công thức hồi phục tuyến tính R(t) = min(100%, delta_t / T_rec * 100%) ở các mốc 0h, 12h, 24h, 36h, 48h.
  3. Phân biệt nhóm cơ chính (100% tải mỏi) và nhóm cơ phụ (50% tải mỏi).
  4. Xử lý biên: lịch sử rỗng, bài tương lai bị loại bỏ, 0 rep, bài giãn cơ thụ động, buổi nhiều bài (exercises & HUD sets).
  5. Thang màu chuẩn (Đỏ <50%, Cam 50-84%, Xanh >=85%) & SVG giải phẫu hợp lệ, an toàn XSS.
  6. Cập nhật tự động qua REST API ngay sau POST /api/session/finish & phản hồi đau mỏi sau buổi tập.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import unittest
from fastapi.testclient import TestClient

from backend.main import app
import backend.routers.progress as progress_mod
import backend.routers.session as session_mod
import src.muscle_recovery as mr


class TestScrum26MuscleRecoveryEngine(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 14, 0, 0)

    def test_empty_history_all_10_muscles_ready_and_windows_48h_24h(self):
        """1. Lịch sử rỗng: đủ 10 nhóm cơ đều 100% sẵn sàng, đúng chuẩn 48h (lớn) / 24h (nhỏ)."""
        heatmap = mr.build_recovery_heatmap([], [], now=self.now)
        muscles = heatmap["muscles"]
        self.assertEqual(len(muscles), 10)
        by_key = {m["muscle_key"]: m for m in muscles}

        for large_key in ("chest", "back", "quads", "hamstrings", "glutes"):
            self.assertEqual(by_key[large_key]["size_group"], "large")
            self.assertEqual(by_key[large_key]["recovery_hours_needed"], 48)
            self.assertEqual(by_key[large_key]["recovery_pct"], 100)
            self.assertEqual(by_key[large_key]["hours_left"], 0)
            self.assertEqual(by_key[large_key]["color"], mr.TIER_READY_COLOR)

        for small_key in ("shoulders", "biceps", "triceps", "core", "calves"):
            self.assertEqual(by_key[small_key]["size_group"], "small")
            self.assertEqual(by_key[small_key]["recovery_hours_needed"], 24)
            self.assertEqual(by_key[small_key]["recovery_pct"], 100)
            self.assertEqual(by_key[small_key]["hours_left"], 0)
            self.assertEqual(by_key[small_key]["color"], mr.TIER_READY_COLOR)

    def test_large_muscle_48h_progression_and_color_tiers(self):
        """2. Nhóm cơ lớn (Squat tải đầy 60 reps -> Quads/Glutes 48h): mốc 0h, 12h, 24h, 42h, 48h."""
        checkpoints = [
            (0, 0, 48, "fatigued", mr.TIER_FATIGUED_COLOR),
            (12, 25, 36, "fatigued", mr.TIER_FATIGUED_COLOR),
            (24, 50, 24, "recovering", mr.TIER_RECOVERING_COLOR),
            (42, 88, 6, "ready", mr.TIER_READY_COLOR),
            (48, 100, 0, "ready", mr.TIER_READY_COLOR),
        ]
        for hours_ago, exp_pct, exp_left, exp_tier, exp_color in checkpoints:
            ts = (self.now - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
            history = [{"exercise_id": "squat", "reps": 60, "duration_sec": 300, "completed_at": ts}]
            by_key = {m["muscle_key"]: m for m in mr.compute_muscle_recovery(history, now=self.now)}

            quads = by_key["quads"]
            self.assertEqual(quads["recovery_pct"], exp_pct, f"Quads mismatch at {hours_ago}h")
            self.assertEqual(quads["hours_left"], exp_left, f"Hours left mismatch at {hours_ago}h")
            self.assertEqual(quads["tier"], exp_tier)
            self.assertEqual(quads["color"], exp_color)

            # Secondary muscle (hamstrings: 48h, 50% load -> 24h recovery)
            if hours_ago == 0:
                self.assertEqual(by_key["hamstrings"]["recovery_pct"], 50)
                self.assertEqual(by_key["hamstrings"]["hours_left"], 24)
            elif hours_ago >= 24:
                self.assertEqual(by_key["hamstrings"]["recovery_pct"], 100)

    def test_small_muscle_24h_progression_and_color_tiers(self):
        """3. Nhóm cơ nhỏ (Plank tải đầy 150s -> Core 24h): mốc 0h, 6h, 12h, 21h, 24h."""
        checkpoints = [
            (0, 0, 24, "fatigued", mr.TIER_FATIGUED_COLOR),
            (6, 25, 18, "fatigued", mr.TIER_FATIGUED_COLOR),
            (12, 50, 12, "recovering", mr.TIER_RECOVERING_COLOR),
            (21, 88, 3, "ready", mr.TIER_READY_COLOR),
            (24, 100, 0, "ready", mr.TIER_READY_COLOR),
        ]
        for hours_ago, exp_pct, exp_left, exp_tier, exp_color in checkpoints:
            ts = (self.now - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
            history = [{"exercise_id": "plank", "reps": 150, "duration_sec": 150, "completed_at": ts}]
            by_key = {m["muscle_key"]: m for m in mr.compute_muscle_recovery(history, now=self.now)}

            core = by_key["core"]
            self.assertEqual(core["recovery_pct"], exp_pct, f"Core mismatch at {hours_ago}h")
            self.assertEqual(core["hours_left"], exp_left)
            self.assertEqual(core["tier"], exp_tier)
            self.assertEqual(core["color"], exp_color)

            # Secondary small muscle (shoulders: 24h, 50% load -> 12h recovery)
            if hours_ago == 0:
                self.assertEqual(by_key["shoulders"]["recovery_pct"], 50)
                self.assertEqual(by_key["shoulders"]["hours_left"], 12)
            elif hours_ago >= 12:
                self.assertEqual(by_key["shoulders"]["recovery_pct"], 100)

    def test_edge_cases_future_zero_reps_passive_stretch_and_hud_sets(self):
        """4. Loại bỏ buổi tương lai, 0 rep, giãn cơ thụ động; cộng dồn các hiệp cùng bài trong HUD sets."""
        future_ts = (self.now + timedelta(hours=4)).isoformat(timespec="seconds")
        now_ts = self.now.isoformat(timespec="seconds")

        history = [
            # Tương lai -> bỏ qua
            {"exercise_id": "squat", "reps": 40, "duration_sec": 300, "completed_at": future_ts},
            # 0 reps & 0s -> bỏ qua
            {"exercise_id": "band_row", "reps": 0, "duration_sec": 0, "completed_at": now_ts},
            # 0 reps dù có duration_sec (không phải bài giữ tĩnh) -> bỏ qua
            {"exercise_id": "calf_raise", "reps": 0, "duration_sec": 60, "completed_at": now_ts},
            # Giãn cơ thụ động -> không gây mỏi
            {"exercise_id": "stretch", "exercise_name": "Giãn cơ toàn thân", "reps": 60, "duration_sec": 300, "completed_at": now_ts},
            # Buổi Live HUD chuyển nhiều bài (pushup alias + bench_dip, mỗi bài 12 reps -> tỷ lệ hợp lý)
            {
                "exercise_id": "bench_dip",
                "reps": 24,
                "duration_sec": 240,
                "completed_at": now_ts,
                "sets": [
                    {"exercise_index": 0, "exercise_id": "pushup", "set": 1, "reps": 6},
                    {"exercise_index": 0, "exercise_id": "pushup", "set": 2, "reps": 6},
                    {"exercise_index": 1, "exercise_id": "bench_dip", "set": 1, "reps": 12},
                ],
            },
        ]
        by_key = {m["muscle_key"]: m for m in mr.compute_muscle_recovery(history, now=self.now)}
        self.assertEqual(by_key["quads"]["recovery_pct"], 100)
        self.assertEqual(by_key["back"]["recovery_pct"], 100)
        self.assertEqual(by_key["calves"]["recovery_pct"], 100)
        # 12/45 push_up = 0.2667 (chest primary) + 0.1333 (from bench_dip secondary) -> 0.40 fatigue -> 60%
        self.assertEqual(by_key["chest"]["recovery_pct"], 60)
        # 12/45 bench_dip = 0.2667 (triceps primary) + 0.1333 (from push_up secondary) -> 0.40 fatigue -> 60%
        self.assertEqual(by_key["triceps"]["recovery_pct"], 60)

    def test_light_pushups_scale_realistically_and_respect_variants(self):
        """6. Tập ít hít đất không bị rớt thẳng về 0%; biến thể nhẹ ít mỏi hơn biến thể nặng."""
        now_ts = self.now.isoformat(timespec="seconds")

        light_5 = mr.compute_muscle_recovery(
            [{"exercise_id": "push_up", "reps": 5, "duration_sec": 45, "completed_at": now_ts}],
            now=self.now,
        )
        chest_5 = next(m for m in light_5 if m["muscle_key"] == "chest")
        self.assertEqual(chest_5["recovery_pct"], 89)
        self.assertEqual(chest_5["tier"], "ready")
        self.assertEqual(chest_5["hours_left"], 5.3)

        mod_10 = mr.compute_muscle_recovery(
            [{"exercise_id": "push_up", "reps": 10, "duration_sec": 90, "completed_at": now_ts}],
            now=self.now,
        )
        chest_10 = next(m for m in mod_10 if m["muscle_key"] == "chest")
        self.assertEqual(chest_10["recovery_pct"], 78)
        self.assertEqual(chest_10["tier"], "recovering")

        hard_36 = mr.compute_muscle_recovery(
            [{"exercise_id": "push_up", "reps": 36, "duration_sec": 300, "rpe": 8, "completed_at": now_ts}],
            now=self.now,
        )
        chest_36 = next(m for m in hard_36 if m["muscle_key"] == "chest")
        self.assertEqual(chest_36["recovery_pct"], 0)
        self.assertEqual(chest_36["hours_left"], 48)
        self.assertEqual(chest_36["tier"], "fatigued")

        wall_pct = next(
            m["recovery_pct"]
            for m in mr.compute_muscle_recovery(
                [{"exercise_id": "wall_push_up", "reps": 15, "completed_at": now_ts}],
                now=self.now,
            )
            if m["muscle_key"] == "chest"
        )
        knee_pct = next(
            m["recovery_pct"]
            for m in mr.compute_muscle_recovery(
                [{"exercise_id": "knee_push_up", "reps": 15, "completed_at": now_ts}],
                now=self.now,
            )
            if m["muscle_key"] == "chest"
        )
        std_pct = next(
            m["recovery_pct"]
            for m in mr.compute_muscle_recovery(
                [{"exercise_id": "push_up", "reps": 15, "completed_at": now_ts}],
                now=self.now,
            )
            if m["muscle_key"] == "chest"
        )
        self.assertGreater(wall_pct, knee_pct)
        self.assertGreater(knee_pct, std_pct)

    def test_rpe_scaling_and_chronological_split_session_accumulation(self):
        """7. RPE tăng tải mỏi hợp lý; nhiều buổi trong cùng ngày cộng dồn theo đúng tốc độ hồi phục 1/T_rec."""
        now_ts = self.now.isoformat(timespec="seconds")

        def chest_after(rpe):
            rows = mr.compute_muscle_recovery(
                [{"exercise_id": "push_up", "reps": 20, "rpe": rpe, "completed_at": now_ts}],
                now=self.now,
            )
            return next(m for m in rows if m["muscle_key"] == "chest")

        easy = chest_after(3)
        base = chest_after(6)
        hard = chest_after(9)
        self.assertEqual(easy["recovery_pct"], 69)
        self.assertEqual(base["recovery_pct"], 56)
        self.assertEqual(hard["recovery_pct"], 38)
        self.assertGreater(easy["recovery_pct"], base["recovery_pct"])
        self.assertGreater(base["recovery_pct"], hard["recovery_pct"])

        # Hai buổi 15 hít đất cách nhau 1 giờ -> tích lũy đúng ở tốc độ 1/48h (~31.5h, ~34%)
        split = mr.compute_muscle_recovery(
            [
                {"exercise_id": "push_up", "reps": 15, "completed_at": now_ts},
                {"exercise_id": "push_up", "reps": 15, "completed_at": (self.now - timedelta(hours=1)).isoformat(timespec="seconds")},
            ],
            now=self.now,
        )
        chest_split = next(m for m in split if m["muscle_key"] == "chest")
        self.assertEqual(chest_split["recovery_pct"], 35)
        self.assertEqual(chest_split["hours_left"], 31)
        self.assertEqual(len(chest_split["active_loads"]), 1)

    def test_timed_hud_exercise_with_zero_reps_and_zero_rep_non_timed_exercise(self):
        """8. Bài giữ tĩnh HUD (reps=0, duration_sec>0, is_timed=True) được tính đúng; bài đếm rep có 0 rep không gây mỏi."""
        now_ts = self.now.isoformat(timespec="seconds")
        history = [
            {
                "exercise_id": "plank",
                "reps": 0,
                "duration_sec": 75,
                "completed_at": now_ts,
                "exercises": [
                    {"id": "plank", "name": "Plank khuỷu tay", "reps": 0, "duration_sec": 75, "is_timed": True},
                    {"id": "push_up", "name": "Hít đất chuẩn", "reps": 0, "duration_sec": 60},
                ],
            }
        ]
        by_key = {m["muscle_key"]: m for m in mr.compute_muscle_recovery(history, now=self.now)}
        self.assertEqual(by_key["core"]["recovery_pct"], 50)
        self.assertEqual(by_key["core"]["hours_left"], 12)
        self.assertEqual(by_key["chest"]["recovery_pct"], 100)

    def test_doms_soreness_decays_over_time_and_svg_is_valid_safe(self):
        """5. DOMS soreness phản ánh ngay và suy giảm theo chu kỳ; SVG giải phẫu không chứa script/id trùng."""
        recent_eval = [{
            "soreness": ["Lưng & Cột sống"],
            "doms_severity": "moderate",
            "created_at": self.now.strftime("%d/%m/%Y %H:%M"),
        }]
        old_eval = [{
            "soreness": ["Cơ ngực (Chest)"],
            "doms_severity": "intense",
            "created_at": (self.now - timedelta(hours=50)).strftime("%d/%m/%Y %H:%M"),
        }]

        heatmap = mr.build_recovery_heatmap([], recent_eval + old_eval, now=self.now)
        by_key = {m["muscle_key"]: m for m in heatmap["muscles"]}
        self.assertEqual(by_key["back"]["recovery_pct"], 50)
        self.assertEqual(by_key["back"]["hours_left"], 24)
        self.assertTrue(by_key["back"]["soreness_reported"])
        # Soreness từ 50h trước đã hết chu kỳ 48h -> phục hồi 100%
        self.assertEqual(by_key["chest"]["recovery_pct"], 100)
        self.assertFalse(by_key["chest"]["soreness_reported"])

        svg = heatmap["svg"]
        self.assertTrue(svg.startswith("<svg "))
        self.assertTrue(svg.endswith("</svg>"))
        self.assertNotIn("<script", svg.lower())
        for key in ("chest", "back", "quads", "hamstrings", "glutes", "shoulders", "biceps", "triceps", "core", "calves"):
            self.assertIn(f'data-muscle="{key}"', svg)


class TestScrum26BackendIntegration(unittest.TestCase):
    def setUp(self):
        progress_mod.reset_progress_state()
        session_mod.ACTIVE_SESSIONS.clear()
        self.client = TestClient(app)

    def tearDown(self):
        progress_mod.reset_progress_state()
        session_mod.ACTIVE_SESSIONS.clear()

    def test_heatmap_auto_updates_immediately_after_workout_session_finish(self):
        """6. Sau khi kết thúc buổi tập qua POST /api/session/finish, GET /api/progress/heatmap tự cập nhật ngay."""
        # Trước khi tập: 100% sẵn sàng
        before = self.client.get("/api/progress/heatmap").json()
        before_map = {m["muscle_key"]: m for m in before["muscles"]}
        self.assertEqual(before_map["quads"]["recovery_pct"], 100)
        self.assertEqual(before_map["glutes"]["recovery_pct"], 100)

        # Bắt đầu và kết thúc 1 buổi Squat
        start_res = self.client.post("/api/session/start", json={
            "exercise_id": "squat",
            "target_reps": 15,
            "mode": "manual",
            "day": "Thứ 2",
        })
        self.assertEqual(start_res.status_code, 200)
        sid = start_res.json()["session_id"]

        finish_res = self.client.post("/api/session/finish", json={
            "session_id": sid,
            "exercise_id": "squat",
            "completed_reps": 15,
            "duration_seconds": 180,
            "outcome": "completed",
            "rpe": 6,
            "day": "Thứ 2",
        })
        self.assertEqual(finish_res.status_code, 200)
        self.assertIn("completed_at", finish_res.json()["record"])

        # Gọi lại /api/progress/heatmap -> Squat 15 reps (RPE 6) giảm Quads & Glutes xuống 75% (Còn 12h), Hamstrings 88%
        after = self.client.get("/api/progress/heatmap").json()
        after_map = {m["muscle_key"]: m for m in after["muscles"]}
        self.assertEqual(after_map["quads"]["recovery_pct"], 75)
        self.assertEqual(after_map["quads"]["hours_left"], 12)
        self.assertEqual(after_map["quads"]["color"], mr.TIER_RECOVERING_COLOR)
        self.assertEqual(after_map["glutes"]["recovery_pct"], 75)
        self.assertEqual(after_map["hamstrings"]["recovery_pct"], 88)
        self.assertEqual(after_map["chest"]["recovery_pct"], 100)
        self.assertIn("svg", after)
        self.assertIn('pointer-events="none"', after["svg"])
        self.assertIn('data-muscle="chest"', after["svg"])
        self.assertIn('<rect x="101" y="120" width="68" height="40" fill="transparent"', after["svg"])
        self.assertIn("summary", after)

        # Tập thêm 1 buổi Squat 45 reps ở RPE 8 -> Quads tích lũy đủ tải chạm 0% (48h, Đỏ)
        start_res_2 = self.client.post("/api/session/start", json={
            "exercise_id": "squat",
            "target_reps": 45,
            "mode": "manual",
            "day": "Thứ 2",
        })
        self.assertEqual(start_res_2.status_code, 200)
        finish_res_2 = self.client.post("/api/session/finish", json={
            "session_id": start_res_2.json()["session_id"],
            "exercise_id": "squat",
            "completed_reps": 45,
            "duration_seconds": 360,
            "outcome": "completed",
            "rpe": 8,
            "day": "Thứ 2",
        })
        self.assertEqual(finish_res_2.status_code, 200)
        heavy_map = {m["muscle_key"]: m for m in self.client.get("/api/progress/heatmap").json()["muscles"]}
        self.assertEqual(heavy_map["quads"]["recovery_pct"], 0)
        self.assertEqual(heavy_map["quads"]["hours_left"], 48)
        self.assertEqual(heavy_map["quads"]["color"], mr.TIER_FATIGUED_COLOR)

    def test_progress_view_subtitle_mentions_10_muscles_not_7(self):
        from pathlib import Path

        progress_js = (
            Path(__file__).resolve().parents[1] / "frontend" / "js" / "views" / "progress.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn("7 nhóm cơ", progress_js)
        self.assertIn("10 nhóm cơ", progress_js)

    def test_injury_restrictions_lock_affected_muscles_in_gray_protected_state(self):
        """7. Hạn chế chấn thương trong Hồ sơ khóa đúng nhóm cơ ở trạng thái Chấn thương (màu xám #64748B)."""
        expected_map = {
            "Khớp vai đau (Tránh Dips, chống đẩy nặng vai)": {"shoulders"},
            "Đau lưng / Thắt lưng (Tránh ưỡn lưng, bật nhảy)": {"back"},
            "Khớp gối yếu (Tránh Squat quá sâu, Jumping)": {"quads", "hamstrings"},
            "Đau cổ chân (Tránh bật nhảy, nhón bắp chân)": {"calves"},
            "Cổ tay đau (Hạn chế Push-up sàn phẳng)": {"biceps", "triceps"},
            "Đau cổ / Vai gáy (Tránh tì gập cổ, kéo sát mặt)": {"shoulders", "back"},
        }
        now = datetime(2026, 12, 17, 10, 0, 0)
        for label, affected in expected_map.items():
            with self.subTest(restriction=label):
                hm = mr.build_recovery_heatmap([], [], now=now, restrictions=[label])
                by_key = {m["muscle_key"]: m for m in hm["muscles"]}
                injured_keys = {m["muscle_key"] for m in hm["injured_muscles"]}
                ready_keys = {m["muscle_key"] for m in hm["ready_muscles"]}
                self.assertEqual(injured_keys, affected)
                self.assertEqual(hm["summary"]["injured_count"], len(affected))
                self.assertEqual(hm["summary"]["ready_count"], 10 - len(affected))
                self.assertTrue(affected.isdisjoint(ready_keys))
                self.assertIn("Chấn thương", hm["recommendation"])
                for key in affected:
                    row = by_key[key]
                    self.assertTrue(row["is_injured"])
                    self.assertEqual(row["tier"], "injured")
                    self.assertEqual(row["color"], mr.TIER_INJURED_COLOR)
                    self.assertEqual(row["status"], "Chấn thương")
                    self.assertEqual(row["countdown_text"], "Đang bảo vệ")
                    self.assertEqual(row["recovery_pct"], 0)
                    self.assertEqual(row["remaining_seconds"], 0)
                    self.assertEqual(row["active_loads"], [])
                    self.assertIn(f'data-muscle="{key}" data-tier="injured" fill="{mr.TIER_INJURED_COLOR}"', hm["svg"])

        # Khi gỡ bỏ chấn thương, nhóm cơ tự động quay về trạng thái 100% sẵn sàng
        cleared = mr.build_recovery_heatmap([], [], now=now, restrictions=["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"])
        self.assertEqual(cleared["summary"]["injured_count"], 0)
        self.assertEqual(cleared["summary"]["ready_count"], 10)
        shoulders = next(m for m in cleared["muscles"] if m["muscle_key"] == "shoulders")
        self.assertFalse(shoulders["is_injured"])
        self.assertEqual(shoulders["recovery_pct"], 100)
        self.assertEqual(shoulders["tier"], "ready")

    def test_frontend_injured_heatmap_and_planner_completion_contracts(self):
        """8. Kiểm tra hợp đồng UI màu xám chấn thương (#64748B) và xác nhận hoàn thành trên Planner/Dashboard."""
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        heatmap_js = (root / "frontend" / "js" / "components" / "muscle_heatmap.js").read_text(encoding="utf-8")
        dashboard_js = (root / "frontend" / "js" / "views" / "dashboard.js").read_text(encoding="utf-8")
        planner_js = (root / "frontend" / "js" / "views" / "planner.js").read_text(encoding="utf-8")
        style_css = (root / "frontend" / "css" / "style.css").read_text(encoding="utf-8")

        for token in (
            'injured: "#64748B"',
            "export function isInjuredMuscle",
            "Chấn thương / Đang bảo vệ",
            "mh-inspector-injury-note",
            "mh-pill-injured",
            "🛡️ Khóa",
        ):
            self.assertIn(token, heatmap_js)

        for token in ("hmInjured", "mh-pill-injured", "nhóm đang bảo vệ chấn thương", "ex-done-badge"):
            self.assertIn(token, dashboard_js)

        for token in ("✅ Đã xong", "✅ Đã hoàn thành", "🔁 Tập lại", "bài xong", "ex-done-badge", "badge-completed-day"):
            self.assertIn(token, planner_js)

        for token in (
            ".mh-summary-pill.is-injured",
            ".mh-pill-injured",
            ".mh-muscle-card.is-injured",
            ".day-tab.is-completed",
            ".planner-ex-card.is-completed",
            ".ex-done-badge",
        ):
            self.assertIn(token, style_css)


if __name__ == "__main__":
    unittest.main()