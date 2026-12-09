"""Pytest configuration isolating file-based storage away from data/private/."""

from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def _isolate_private_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import backend.weekly_action_storage as weekly_action_storage
    from backend.routers import auth, progress
    import src.profile as profile_mod

    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(auth, "OAUTH_CONFIG_FILE", tmp_path / "oauth_config.json")
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "api_weekly_plans")
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path / "api_progress")
