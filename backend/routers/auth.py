"""Authentication and User Session Router."""

import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
from time import monotonic, time as wall_time
from typing import Any
from fastapi import APIRouter, HTTPException, Request, Response
import requests

from backend.schemas import (
    GoogleAuthRequest,
    GoogleCompleteRegistrationRequest,
    LoginRequest,
    RegisterRequest,
)
from src.auth_view import is_valid_email, validate_login_inputs, validate_registration_inputs
from src.profile import load_profile, quarantine_corrupt_profile, save_profile
from backend.routers import progress as progress_mod
from backend.routers.progress import (
    ensure_user_progress_loaded,
    load_user_progress_state,
    reset_progress_state,
    seed_demo_progress_data,
)

logger = logging.getLogger("fitsense.auth")
router = APIRouter(prefix="/api/auth", tags=["Authentication"])
DEMO_EMAIL = "demo@fitsense.vn"

USERS_FILE = Path(__file__).resolve().parents[2] / "data" / "private" / "users.json"
OAUTH_CONFIG_FILE = Path(__file__).resolve().parents[2] / "data" / "private" / "oauth_config.json"
SESSIONS_FILE = Path(__file__).resolve().parents[2] / "data" / "private" / "sessions.json"
DEFAULT_GOOGLE_CLIENT_ID = "211629740739-utd4fhgshgoddif6puq44bq69tl5up8m.apps.googleusercontent.com"
_USERS_LOCK = threading.RLock()


@router.get("/config")
def get_auth_config():
    """Return public authentication configuration."""
    import os
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    if not client_id and OAUTH_CONFIG_FILE.exists():
        try:
            with OAUTH_CONFIG_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
                client_id = data.get("google_client_id", "").strip()
        except Exception:
            pass
    using_default = (not client_id) or (client_id == DEFAULT_GOOGLE_CLIENT_ID)
    if not client_id:
        client_id = DEFAULT_GOOGLE_CLIENT_ID
    return {
        "google_client_id": client_id,
        "google_auth_enabled": bool(client_id),
        "is_default_client_id": using_default,
    }


_CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,200}\.apps\.googleusercontent\.com$")
_SESSION_TTL_SECONDS = 7 * 86400
_MAX_ACTIVE_SESSIONS = 512


def _is_local_request(request: Request | None) -> bool:
    if request is None or os.getenv("FITSENSE_ALLOW_LOCAL_GOOGLE_AUTH") == "1":
        return True
    host = request.client.host if request.client else None
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _verify_google_access_token(access_token: str, expected_email: str) -> None:
    try:
        resp = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=5,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=401, detail="Không thể xác thực Google access token.") from exc
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Google access token không hợp lệ hoặc đã hết hạn.")
    info = resp.json() if resp.content else {}
    verified_email = str(info.get("email") or "").strip().lower()
    if not verified_email or verified_email != expected_email or info.get("email_verified") is False:
        raise HTTPException(status_code=401, detail="Email trong Google access token không khớp.")


@router.post("/config")
def set_auth_config(payload: dict[str, Any], request: Request = None):
    """Set and persist Google OAuth Client ID."""
    caller_email = resolve_authenticated_session(request)[0] if request is not None else None
    if not _is_local_request(request) and not caller_email:
        raise HTTPException(status_code=403, detail="Cần đăng nhập hoặc thao tác từ máy cục bộ để cấu hình OAuth.")
    client_id = str(payload.get("google_client_id", "")).strip()
    if client_id and not _CLIENT_ID_PATTERN.fullmatch(client_id):
        raise HTTPException(status_code=422, detail="Định dạng Google OAuth Client ID không hợp lệ.")
    with _USERS_LOCK:
        _atomic_write_json(OAUTH_CONFIG_FILE, {"google_client_id": client_id})
    return {
        "success": True,
        "google_client_id": client_id,
        "google_auth_enabled": bool(client_id),
        "message": "Đã lưu cấu hình Google OAuth Client ID thành công!",
    }

# Legacy process-wide session dict kept for older routers; per-client auth uses SESSION_TOKENS.
CURRENT_SESSION = {
    "user_email": None,
    "is_logged_in": False,
}

SESSION_COOKIE_NAME = "fitsense_session"
SESSION_HEADER_NAME = "X-FitSense-Session"
NO_COOKIE_HEADER_NAME = "X-FitSense-No-Cookie"
SESSION_TOKENS: dict[str, dict[str, Any]] = {}
_SESSION_LOCK = threading.RLock()


def extract_session_token(request: Request | None) -> str | None:
    """Extract a client's opaque session token from headers or cookies."""
    if request is None:
        return None
    header_token = request.headers.get(SESSION_HEADER_NAME)
    if header_token and header_token.strip():
        return header_token.strip()
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        bearer = auth_header[7:].strip()
        if bearer:
            return bearer
    if request.headers.get(NO_COOKIE_HEADER_NAME) == "1":
        return None
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


def _read_sessions_disk() -> dict[str, dict[str, Any]]:
    if not SESSIONS_FILE.exists():
        return {}
    try:
        raw = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Could not read persisted sessions file; starting cleanly.")
        return {}
    if not isinstance(raw, dict):
        return {}
    now_epoch = wall_time()
    valid: dict[str, dict[str, Any]] = {}
    for tok, rec in raw.items():
        if not isinstance(tok, str) or not isinstance(rec, dict):
            continue
        if not rec.get("is_logged_in"):
            continue
        email = rec.get("user_email")
        if not isinstance(email, str) or not email.strip():
            continue
        created_epoch = rec.get("created_epoch")
        if created_epoch is not None:
            try:
                if (now_epoch - float(created_epoch)) > _SESSION_TTL_SECONDS:
                    continue
            except (TypeError, ValueError):
                continue
        valid[tok] = {
            "user_email": email.strip().lower(),
            "is_logged_in": True,
            "created_epoch": float(created_epoch) if created_epoch is not None else now_epoch,
        }
    return valid


def _persist_session_upsert_locked(token: str, record: dict[str, Any]) -> None:
    disk = _read_sessions_disk()
    disk[token] = {
        "user_email": record["user_email"],
        "is_logged_in": True,
        "created_epoch": float(record.get("created_epoch") or wall_time()),
    }
    while len(disk) > _MAX_ACTIVE_SESSIONS:
        disk.pop(next(iter(disk)), None)
    try:
        _atomic_write_json(SESSIONS_FILE, disk)
    except OSError:
        logger.exception("Failed to persist session token to %s", SESSIONS_FILE)


def _persist_session_delete_locked(token: str) -> None:
    if not SESSIONS_FILE.exists():
        return
    disk = _read_sessions_disk()
    if token not in disk:
        return
    disk.pop(token, None)
    try:
        _atomic_write_json(SESSIONS_FILE, disk)
    except OSError:
        logger.exception("Failed to delete persisted session token from %s", SESSIONS_FILE)


def _prune_sessions_locked(now: float | None = None) -> None:
    now = monotonic() if now is None else now
    expired = [
        tok for tok, rec in SESSION_TOKENS.items()
        if "created_at" in rec and (now - rec["created_at"]) > _SESSION_TTL_SECONDS
    ]
    for tok in expired:
        SESSION_TOKENS.pop(tok, None)
    while len(SESSION_TOKENS) > _MAX_ACTIVE_SESSIONS:
        oldest_key = next(iter(SESSION_TOKENS))
        SESSION_TOKENS.pop(oldest_key, None)


def issue_client_session(email: str, response: Response) -> str:
    """Create a dedicated server-side session bound to this client."""
    normalized = email.strip().lower()
    token = secrets.token_urlsafe(32)
    with _SESSION_LOCK:
        _prune_sessions_locked()
        SESSION_TOKENS[token] = {
            "user_email": normalized,
            "is_logged_in": True,
            "created_at": monotonic(),
            "created_epoch": wall_time(),
        }
        _persist_session_upsert_locked(token, SESSION_TOKENS[token])
        CURRENT_SESSION["user_email"] = normalized
        CURRENT_SESSION["is_logged_in"] = True

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=_SESSION_TTL_SECONDS,
        path="/",
    )
    load_user_progress_state(normalized)
    return token


def resolve_authenticated_session(request: Request | None) -> tuple[str | None, str | None]:
    """Resolve authenticated user email strictly from the request's client token.

    Never falls back to the process-wide ``CURRENT_SESSION`` so concurrent clients
    cannot inherit or overwrite each other's identity.
    """
    token = extract_session_token(request)
    if not token:
        return None, None
    now = monotonic()
    now_epoch = wall_time()
    with _SESSION_LOCK:
        record = SESSION_TOKENS.get(token)
        if record is None:
            disk_rec = _read_sessions_disk().get(token)
            if disk_rec is not None:
                age = max(0.0, now_epoch - float(disk_rec.get("created_epoch") or now_epoch))
                record = {
                    "user_email": disk_rec["user_email"],
                    "is_logged_in": True,
                    "created_at": now - age,
                    "created_epoch": disk_rec["created_epoch"],
                }
                SESSION_TOKENS[token] = record
        if not record or not record.get("is_logged_in"):
            return None, None
        created_at = record.get("created_at")
        created_epoch = record.get("created_epoch")
        expired_mono = created_at is not None and (now - created_at) > _SESSION_TTL_SECONDS
        expired_wall = created_epoch is not None and (now_epoch - float(created_epoch)) > _SESSION_TTL_SECONDS
        if expired_mono or expired_wall:
            SESSION_TOKENS.pop(token, None)
            _persist_session_delete_locked(token)
            return None, None
        email = record.get("user_email")
    if not isinstance(email, str) or not email.strip():
        return None, None
    return email.strip().lower(), token


def resolve_request_user_email(request: Request | None, fallback_email: str | None = None) -> str | None:
    """Resolve token session strictly, allowing CURRENT_SESSION only when no token sessions exist."""
    if request is not None and extract_session_token(request) is not None:
        return resolve_authenticated_session(request)[0]
    if request is not None and request.headers.get(NO_COOKIE_HEADER_NAME) == "1":
        return None
    with _SESSION_LOCK:
        if SESSION_TOKENS:
            return None
        if CURRENT_SESSION.get("is_logged_in") and CURRENT_SESSION.get("user_email"):
            return str(CURRENT_SESSION["user_email"]).strip().lower()
    if isinstance(fallback_email, str) and fallback_email.strip():
        return fallback_email.strip().lower()
    return None


def revoke_client_session(request: Request | None, response: Response) -> str | None:
    """Revoke only the calling client's session token (and legacy global if un-tokenized)."""
    token = extract_session_token(request)
    revoked_email = None
    with _SESSION_LOCK:
        if token:
            record = SESSION_TOKENS.pop(token, None)
            if record:
                revoked_email = record.get("user_email")
            _persist_session_delete_locked(token)
        if token is None or (revoked_email and CURRENT_SESSION.get("user_email") == revoked_email):
            CURRENT_SESSION["user_email"] = None
            CURRENT_SESSION["is_logged_in"] = False

    cookie_token = request.cookies.get(SESSION_COOKIE_NAME) if request is not None else None
    if token is None or request is None or cookie_token == token:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return revoked_email


def _legacy_sha256_password(raw_password: str) -> str:
    salt = "fitsense_hcmus_salt_2026"
    return hashlib.sha256(f"{raw_password}:{salt}".encode("utf-8")).hexdigest()


def _hash_password(raw_password: str) -> str:
    """Hash password with per-user random salt and scrypt."""
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(
        raw_password.encode("utf-8"),
        salt=salt.encode("ascii"),
        n=16384,
        r=8,
        p=1,
        dklen=32,
    ).hex()
    return f"scrypt${salt}${derived}"


def _verify_password(raw_password: str, stored_hash: str) -> tuple[bool, bool]:
    """Verify scrypt or legacy SHA-256 hash; returns (matched, needs_upgrade)."""
    if not stored_hash or not isinstance(stored_hash, str):
        return False, False
    if stored_hash.startswith("scrypt$"):
        parts = stored_hash.split("$")
        if len(parts) != 3:
            return False, False
        _, salt, expected_hex = parts
        actual_hex = hashlib.scrypt(
            raw_password.encode("utf-8"),
            salt=salt.encode("ascii"),
            n=16384,
            r=8,
            p=1,
            dklen=32,
        ).hex()
        return hmac.compare_digest(actual_hex, expected_hex), False
    matched = hmac.compare_digest(_legacy_sha256_password(raw_password), stored_hash)
    return matched, matched


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as stream:
            tmp_path = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def load_users() -> dict[str, Any]:
    with _USERS_LOCK:
        if not USERS_FILE.exists():
            return {}
        try:
            with USERS_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Invalid users registry structure")
            return data
        except (OSError, ValueError) as exc:
            logger.exception("Failed to load users registry from %s", USERS_FILE)
            raise HTTPException(
                status_code=500,
                detail="Không thể đọc dữ liệu tài khoản. Vui lòng thử lại sau.",
            ) from exc


def save_users(users: dict[str, Any]) -> None:
    with _USERS_LOCK:
        _atomic_write_json(USERS_FILE, users)


def sync_user_display_name(email: str, name: str) -> None:
    norm = (email or "").strip().lower()
    clean_name = (name or "").strip()
    if not norm or not clean_name:
        return
    with _USERS_LOCK:
        if not USERS_FILE.exists():
            return
        try:
            users = load_users()
        except HTTPException:
            return
        rec = users.get(norm)
        if isinstance(rec, dict) and rec.get("name") != clean_name:
            rec["name"] = clean_name
            save_users(users)


def _safe_load_profile(email: str) -> dict[str, Any] | None:
    try:
        return load_profile(email)
    except ValueError:
        logger.warning("Corrupt profile JSON encountered during auth for %s; quarantining.", email)
        try:
            quarantine_corrupt_profile(email)
        except Exception:
            logger.exception("Failed to quarantine corrupt profile for %s", email)
        return None


@router.get("/me")
def get_current_user(request: Request):
    token = extract_session_token(request)
    if token is not None:
        email, active_token = resolve_authenticated_session(request)
        if not email:
            return {
                "is_logged_in": False,
                "user": None,
            }
    elif request.headers.get(NO_COOKIE_HEADER_NAME) == "1":
        return {
            "is_logged_in": False,
            "user": None,
        }
    else:
        with _SESSION_LOCK:
            if SESSION_TOKENS:
                return {
                    "is_logged_in": False,
                    "user": None,
                }
            if not CURRENT_SESSION.get("is_logged_in") or not CURRENT_SESSION.get("user_email"):
                return {
                    "is_logged_in": False,
                    "user": None,
                }
            email = CURRENT_SESSION["user_email"]
            active_token = None

    ensure_user_progress_loaded(email)
    profile = _safe_load_profile(email)
    if not profile:
        profile = {
            "name": email.split("@")[0].capitalize(),
            "email": email,
            "age": 22,
            "gender": "Nam",
            "height_cm": 170.0,
            "weight_kg": 65.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Tăng cơ & Sức mạnh",
            "fitness_level": "Beginner (Người mới bắt đầu)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        }
        save_profile(email, profile)

    result = {
        "is_logged_in": True,
        "user": profile,
    }
    if active_token:
        result["session_token"] = active_token
    return result


@router.post("/login")
def login(payload: LoginRequest, response: Response):
    email = payload.email.strip().lower()
    password = payload.password or ""

    errors = validate_login_inputs(email, password)
    if errors:
        raise HTTPException(status_code=400, detail=" ".join(errors))

    with _USERS_LOCK:
        users = load_users()
        user_record = users.get(email)

        # If user exists in persistent user storage
        if user_record:
            expected_hash = user_record.get("password_hash")
            if not expected_hash:
                raise HTTPException(
                    status_code=401,
                    detail="Tài khoản này sử dụng đăng nhập Google. Vui lòng chọn Đăng nhập với Google!",
                )
            matched, needs_upgrade = _verify_password(password, expected_hash)
            if not matched:
                raise HTTPException(status_code=401, detail="Mật khẩu không chính xác. Vui lòng thử lại!")
            if needs_upgrade:
                user_record["password_hash"] = _hash_password(password)
                users[email] = user_record
                save_users(users)
        else:
            if os.getenv("FITSENSE_DISABLE_AUTO_PROVISION") == "1":
                raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không chính xác.")
            # Auto-provision credential record on first local login and bind password hash so future logins enforce it
            user_record = {
                "name": "Vận Động Viên Trải Nghiệm" if email == DEMO_EMAIL else email.split("@")[0].capitalize(),
                "email": email,
                "password_hash": _hash_password(password),
                "auth_provider": "local",
            }
            users[email] = user_record
            save_users(users)

    session_token = issue_client_session(email, response)

    profile = _safe_load_profile(email)
    if not profile:
        if email == DEMO_EMAIL:
            profile = {
                "name": "Vận Động Viên Trải Nghiệm",
                "email": DEMO_EMAIL,
                "age": 22,
                "gender": "Nam",
                "height_cm": 172.0,
                "weight_kg": 65.0,
                "days_per_week": 4,
                "session_duration_minutes": 35,
                "goal": "Sức bền & Tăng cơ Calisthenics",
                "fitness_level": "Intermediate (Người đã có nền tảng)",
                "environment": "Tại nhà / Phòng riêng",
                "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
                "equipment": ["Thảm yoga/thể dục", "Xà đơn gắn cửa"],
            }
        else:
            profile = {
                "name": user_record.get("name") if user_record else email.split("@")[0].capitalize(),
                "email": email,
                "age": 22,
                "gender": "Nam",
                "height_cm": 170.0,
                "weight_kg": 65.0,
                "days_per_week": 4,
                "session_duration_minutes": 45,
                "goal": "Tăng cơ & Sức mạnh",
                "fitness_level": "Beginner (Người mới bắt đầu)",
                "environment": "Tại nhà (Home Workout)",
                "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
                "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
            }
        if email == DEMO_EMAIL:
            profile["name"] = "Vận Động Viên Trải Nghiệm"
        save_profile(email, profile)
    elif email == DEMO_EMAIL and (not profile.get("name") or profile.get("name", "").strip().lower() == "demo"):
        profile["name"] = "Vận Động Viên Trải Nghiệm"
        save_profile(email, profile)

    load_user_progress_state(email)

    return {
        "success": True,
        "message": f"Chào mừng {profile.get('name')} trở lại với FitSense!",
        "user": profile,
        "session_token": session_token,
    }


@router.post("/register")
def register(payload: RegisterRequest, response: Response):
    email = payload.email.strip().lower()
    name = payload.name.strip()
    password = payload.password

    with _USERS_LOCK:
        users = load_users()
        errors = validate_registration_inputs(name, email, password, existing_users=users)
        if errors:
            raise HTTPException(status_code=400, detail=" ".join(errors))

        # Save credentials
        users[email] = {
            "name": name,
            "email": email,
            "password_hash": _hash_password(password),
            "auth_provider": "local",
        }
        save_users(users)

    # Initialize profile
    profile = {
        "name": name,
        "email": email,
        "age": payload.age or 22,
        "gender": payload.gender or "Nam",
        "height_cm": payload.height_cm or 170.0,
        "weight_kg": payload.weight_kg or 65.0,
        "days_per_week": payload.days_per_week or 4,
        "session_duration_minutes": payload.session_duration_minutes or 45,
        "goal": payload.goal or "Tăng cơ & Sức mạnh",
        "fitness_level": payload.fitness_level or "Beginner (Người mới bắt đầu)",
        "environment": payload.environment or "Tại nhà (Home Workout)",
        "restrictions": payload.restrictions or ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": payload.equipment or ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    }
    save_profile(email, profile)

    session_token = issue_client_session(email, response)
    load_user_progress_state(email)

    return {
        "success": True,
        "message": "Đăng ký tài khoản FitSense thành công!",
        "user": profile,
        "session_token": session_token,
    }


@router.post("/google")
def google_auth(payload: GoogleAuthRequest, response: Response, request: Request = None):
    """Google Sign-In. Direct login if user exists; otherwise flags as new user."""
    email = payload.email.strip().lower()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Địa chỉ Google Email không hợp lệ.")
    if payload.access_token:
        _verify_google_access_token(payload.access_token, email)
    elif not _is_local_request(request):
        raise HTTPException(status_code=401, detail="Yêu cầu Google access token hợp lệ.")

    with _USERS_LOCK:
        users = load_users()
        existing_profile = _safe_load_profile(email)

    if email in users or existing_profile:
        # Existing account -> Sign in immediately
        prev_email = CURRENT_SESSION.get("user_email")
        session_token = issue_client_session(email, response)
        load_user_progress_state(email)

        profile = existing_profile or {
            "name": payload.name or email.split("@")[0].capitalize(),
            "email": email,
            "age": 22,
            "gender": "Nam",
            "height_cm": 170.0,
            "weight_kg": 65.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Tăng cơ & Sức mạnh",
            "fitness_level": "Beginner (Người mới bắt đầu)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        }
        if payload.avatar_url:
            profile["avatar_url"] = payload.avatar_url
            save_profile(email, profile)
        elif not existing_profile:
            save_profile(email, profile)

        return {
            "success": True,
            "is_new_user": False,
            "message": f"Đăng nhập thành công với tài khoản Google ({email})!",
            "user": profile,
            "session_token": session_token,
        }

    # Brand new Google user -> Request onboarding information
    return {
        "success": True,
        "is_new_user": True,
        "google_data": {
            "email": email,
            "name": payload.name or email.split("@")[0].capitalize(),
            "avatar_url": payload.avatar_url,
            "google_id": payload.google_id,
        },
    }


@router.post("/google/complete-registration")
def google_complete_registration(payload: GoogleCompleteRegistrationRequest, response: Response, request: Request = None):
    """Completes registration for a new Google authenticated user."""
    email = payload.email.strip().lower()
    name = payload.name.strip()

    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Email không hợp lệ.")
    if payload.access_token:
        _verify_google_access_token(payload.access_token, email)
    elif not _is_local_request(request):
        raise HTTPException(status_code=401, detail="Yêu cầu Google access token hợp lệ.")

    with _USERS_LOCK:
        users = load_users()
        if email in users:
            raise HTTPException(status_code=409, detail="Email này đã được đăng ký tài khoản.")
        users[email] = {
            "name": name,
            "email": email,
            "auth_provider": "google",
            "avatar_url": payload.avatar_url,
        }
        save_users(users)

    profile = {
        "name": name,
        "email": email,
        "avatar_url": payload.avatar_url,
        "age": payload.age,
        "gender": payload.gender,
        "height_cm": payload.height_cm,
        "weight_kg": payload.weight_kg,
        "days_per_week": payload.days_per_week,
        "session_duration_minutes": payload.session_duration_minutes,
        "goal": payload.goal,
        "fitness_level": payload.fitness_level,
        "environment": payload.environment,
        "restrictions": payload.restrictions,
        "equipment": payload.equipment,
    }
    save_profile(email, profile)

    session_token = issue_client_session(email, response)
    load_user_progress_state(email)

    return {
        "success": True,
        "message": "Hoàn tất đăng ký tài khoản Google thành công!",
        "user": profile,
        "session_token": session_token,
    }


@router.post("/logout")
def logout(request: Request, response: Response):
    revoked_email = revoke_client_session(request, response)
    with _SESSION_LOCK:
        should_reset = (not SESSION_TOKENS) or (
            revoked_email is not None and progress_mod._CURRENT_PROGRESS_EMAIL == revoked_email
        )
    if should_reset:
        reset_progress_state()
    return {"success": True, "message": "Đã đăng xuất thành công."}
