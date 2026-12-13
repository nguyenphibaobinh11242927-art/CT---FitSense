"""Lưu lịch FastAPI theo tài khoản và tuần, không dùng chung với Streamlit."""
from copy import deepcopy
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
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_latest_plan_with_monday(email, today=None):
    """Return (schedule, plan_monday) for the newest valid saved plan <= current week."""
    today = today or date.today()
    current_monday = today - timedelta(days=today.weekday())
    current = read_plan(email, today)
    if current is not None:
        return current, current_monday
    if not STORE.exists():
        return None, None
    key = sha256(email.strip().lower().encode()).hexdigest()
    prefix = f'{key}_'
    candidates = []
    for path in STORE.glob(f'{prefix}*.json'):
        if path.name.endswith('.meta.json'):
            continue
        date_part = path.stem[len(prefix):]
        try:
            plan_monday = date.fromisoformat(date_part)
        except ValueError:
            continue
        if plan_monday <= current_monday:
            candidates.append((plan_monday, path))
    for plan_monday, path in sorted(candidates, key=lambda row: row[0], reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            validate_schedule(data)
        except (OSError, ValueError, TypeError):
            continue
        return data, plan_monday
    return None, None


def read_latest_plan(email, today=None):
    """Return this week's saved plan, or carry forward the newest prior week's plan with completion reset."""
    today = today or date.today()
    current_monday = today - timedelta(days=today.weekday())
    data, plan_monday = read_latest_plan_with_monday(email, today)
    if data is None:
        return None
    if plan_monday == current_monday:
        return data
    carried = deepcopy(data)
    for day in carried:
        day['is_completed'] = False
        day.pop('workout_status', None)
        day.pop('instant_deload_applied', None)
    return carried


def week_meta_path(email, today=None):
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    key = sha256(email.strip().lower().encode()).hexdigest()
    return STORE / f'{key}_{monday.isoformat()}.meta.json'


def read_week_meta(email, today=None):
    path = week_meta_path(email, today)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def read_week_number(email, today=None):
    data = read_week_meta(email, today)
    if not data:
        return None
    week_number = data.get('week_number')
    return week_number if isinstance(week_number, int) and week_number >= 1 else None


def read_latest_week_number(email, today=None):
    """Return current week number or newest prior persisted week number."""
    current = read_week_number(email, today)
    if current is not None:
        return current
    if not STORE.exists():
        return None
    today = today or date.today()
    current_monday = today - timedelta(days=today.weekday())
    key = sha256(email.strip().lower().encode()).hexdigest()
    prefix = f'{key}_'
    candidates = []
    for path in STORE.glob(f'{prefix}*.meta.json'):
        date_part = path.name[len(prefix):-len('.meta.json')]
        try:
            meta_monday = date.fromisoformat(date_part)
        except ValueError:
            continue
        if meta_monday <= current_monday:
            candidates.append((meta_monday, path))
    for _, path in sorted(candidates, key=lambda row: row[0], reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            week_number = data.get('week_number')
            if isinstance(week_number, int) and week_number >= 1:
                return week_number
        except (OSError, ValueError, TypeError):
            continue
    return None


def save_week_number(email, week_number, today=None, restructure_summary=None):
    path = week_meta_path(email, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'week_number': int(week_number)}
    if isinstance(restructure_summary, dict):
        payload['restructure_summary'] = restructure_summary
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
