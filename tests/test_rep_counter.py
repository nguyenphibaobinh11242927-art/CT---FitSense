import unittest

from src.fsm_rep_counter import RepCounterFSM


class RepCounterFSMTests(unittest.TestCase):
    """Kiểm tra bộ đếm squat."""
    def test_10_complete_reps(self):
        """Chỉ tăng số lần sau khi hoàn thành đủ một chu kỳ squat."""
        counter = RepCounterFSM()
        squat_angles = (170, 145, 90, 120, 165)

        for _ in range(10):
            for angle in squat_angles:
                result = counter.update(angle)

        self.assertEqual(result["rep_count"], 10)
        self.assertEqual(result["state"], RepCounterFSM.STATE_UP)

    def test_incomplete_reps(self):
        """Squat chưa đạt độ sâu yêu cầu thì không được tính."""
        counter = RepCounterFSM()
        counter.update(170)
        counter.update(120)

        result = counter.update(165)
        self.assertEqual(result["rep_count"], 0)
        self.assertFalse(result["rep_incremented"])

    def test_tracking_loss_discards_partial_rep_and_preserves_total(self):
        squat = (170, 145, 90, 120, 165)
        for interruption in range(1, len(squat)):
            with self.subTest(interruption=interruption):
                counter = RepCounterFSM()
                for angle in squat * 2 + squat[:interruption]:
                    counter.update(angle)
                for angle in (None, None, 145, 90, 120, 165):
                    counter.update(angle)
                    self.assertEqual(counter.rep_count, 2)
                for angle in squat:
                    counter.update(angle)
                self.assertEqual(counter.rep_count, 3)

    def test_reset_counter(self):
        """Reset đưa số lần và trạng thái về ban đầu."""
        counter = RepCounterFSM()
        for angle in (170, 145, 90, 120, 165): counter.update(angle)

        counter.reset()
        self.assertEqual(counter.rep_count, 0)
        self.assertEqual(counter.state, RepCounterFSM.STATE_UP)

    def test_rejects_invalid_threshold_order(self):
        """Thứ tự ngưỡng sai phải báo lỗi."""
        with self.assertRaises(ValueError):
            RepCounterFSM(down_thresh = 110, going_up_thresh = 100)


class TestScrum24Boundaries(unittest.TestCase):
    def test_depth_boundary(self):
        for depth, expected in ((89, 1), (90, 1), (91, 0)):
            with self.subTest(depth=depth):
                counter = RepCounterFSM()
                for angle in (170, 145, depth, 120, 160):
                    result = counter.update(angle)
                self.assertEqual(result["rep_count"], expected)

    def test_invalid_angle(self):
        for angle in (-1, 181, float("nan")):
            with self.subTest(angle=angle):
                counter = RepCounterFSM()
                with self.assertRaises(ValueError):
                    counter.update(angle)
                self.assertEqual(counter.rep_count, 0)

    def test_camera_absent_at_start(self):
        counter = RepCounterFSM()
        for angle in (None, None, 90, 120, 160):
            self.assertFalse(counter.update(angle)["rep_incremented"])
        self.assertEqual(counter.rep_count, 0)
        for angle in (145, 90, 120, 160):
            counter.update(angle)
        self.assertEqual(counter.rep_count, 1)

    def test_fast_direct_up_down_up_transitions(self):
        counter = RepCounterFSM()
        for angle in (170, 88, 165):
            result = counter.update(angle)
        self.assertEqual(result["rep_count"], 1)
        self.assertEqual(counter.state, RepCounterFSM.STATE_UP)

    def test_pushup_elbow_thresholds_count_soft_lockout_reps(self):
        counter = RepCounterFSM(
            up_thresh=148.0,
            going_down_thresh=145.5,
            going_up_thresh=112.0,
            down_thresh=98.0,
        )
        for _ in range(5):
            for angle in (152, 128, 92, 125, 150):
                result = counter.update(angle)
        self.assertEqual(result["rep_count"], 5)
        self.assertEqual(counter.state, RepCounterFSM.STATE_UP)


if __name__ == "__main__":
    unittest.main()
