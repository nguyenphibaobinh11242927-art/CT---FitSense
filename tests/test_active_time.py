from src.active_time import ActiveTimeTracker
from src.progress_analytics import qualifies_for_streak


def test_active_time_excludes_rest_pause_and_tracking_loss_at_600_601_boundary():
    tracker = ActiveTimeTracker()

    tracker.start_or_resume(now=0)
    tracker.pause(now=300)
    tracker.start_or_resume(now=420)
    tracker.pause(now=720)

    active_seconds = tracker.get_active_seconds(now=720)
    assert active_seconds == 600
    assert not qualifies_for_streak(20, active_seconds)

    tracker.start_or_resume(now=720)
    tracker.pause(now=721)
    active_seconds = tracker.get_active_seconds(now=721)
    assert active_seconds == 601
    assert qualifies_for_streak(20, active_seconds)
