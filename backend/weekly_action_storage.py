"""Lưu lịch FastAPI theo tài khoản và tuần, không dùng chung với Streamlit."""
from datetime import date, timedelta
from functools import wraps
from hashlib import sha256
from pathlib import Path
import json
import os
import tempfile
from threading import RLock
from src.capybara_actions import validate_schedule

STORE = Path(__file__).resolve().parents[1] / 'data' / 'private' / 'api_weekly_plans'


PLAN_LOCK = RLock()


def synchronized_plan(operation):
    @wraps(operation)
    def wrapped(*args, **kwargs):
        with PLAN_LOCK:
            return operation(*args, **kwargs)

    return wrapped


def plan_path(email, today=None):
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    key = sha256(email.strip().lower().encode()).hexdigest()
    return STORE / f'{key}_{monday.isoformat()}.json'


def read_plan(email, today=None):
    path = plan_path(email, today)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    validate_schedule(data)
    return data


def save_plan(email, plan, today=None):
    validate_schedule(plan)
    path = plan_path(email, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(plan, stream, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def week_meta_path(email, today=None):
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    key = sha256(email.strip().lower().encode()).hexdigest()
    return STORE / f'{key}_{monday.isoformat()}.meta.json'


def read_week_number(email, today=None):
    path = week_meta_path(email, today)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        week_number = data.get('week_number')
        return week_number if isinstance(week_number, int) and week_number >= 1 else None
    except (OSError, ValueError, TypeError):
        return None


def save_week_number(email, week_number, today=None):
    path = week_meta_path(email, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({'week_number': int(week_number)}, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
