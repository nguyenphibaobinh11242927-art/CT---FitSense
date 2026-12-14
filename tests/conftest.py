"""Pytest configuration isolating file-based storage away from data/private/."""

from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def _isolate_private_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import backend.weekly_action_storage as weekly_action_storage
    from backend.routers import auth, progress, session
    import src.capybara_history as capybara_history
    import src.profile as profile_mod

    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(auth, "OAUTH_CONFIG_FILE", tmp_path / "oauth_config.json")
    monkeypatch.setattr(auth, "SESSIONS_FILE", tmp_path / "sessions.json", raising=False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS_FILE", tmp_path / "active_sessions.json", raising=False)
    monkeypatch.setattr(profile_mod, "PROFILE_DIR", tmp_path / "profiles")
    monkeypatch.setattr(weekly_action_storage, "STORE", tmp_path / "api_weekly_plans")
    monkeypatch.setattr(progress, "PROGRESS_STORE", tmp_path / "api_progress")
    monkeypatch.setattr(capybara_history, "DEFAULT_HISTORY_DIR", tmp_path / "capybara_chat")
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_STUDIO_API_KEY", raising=False)
