import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Query, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import BASE_DIR
from .database import create_user, get_meta_value, get_user_by_email, get_user_by_id, set_meta_value

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = int(os.getenv("JWT_EXPIRE_DAYS", "7"))
DOWNLOAD_TOKEN_EXPIRE_SECONDS = 60

_SECRET_FILE = BASE_DIR / ".jwt_secret"
_CACHED_SECRET: Optional[str] = None
_bearer_scheme = HTTPBearer(auto_error=False)


def _get_jwt_secret() -> str:
    global _CACHED_SECRET
    env_secret = os.getenv("JWT_SECRET", "").strip()
    if env_secret:
        return env_secret
    if _CACHED_SECRET:
        return _CACHED_SECRET
    try:
        db_secret = get_meta_value("jwt_secret")
        if db_secret:
            _CACHED_SECRET = db_secret.strip()
            return _CACHED_SECRET
    except Exception:
        pass
    if _SECRET_FILE.exists():
        stored = _SECRET_FILE.read_text(encoding="utf-8").strip()
        if stored:
            _CACHED_SECRET = stored
            try:
                set_meta_value("jwt_secret", _CACHED_SECRET)
            except Exception:
                pass
            return _CACHED_SECRET
    generated = secrets.token_urlsafe(48)
    try:
        set_meta_value("jwt_secret", generated)
    except Exception:
        pass
    _SECRET_FILE.write_text(generated, encoding="utf-8")
    try:
        os.chmod(_SECRET_FILE, 0o600)
    except OSError:
        pass
    _CACHED_SECRET = generated
    return _CACHED_SECRET


def seed_owner_account():
    """Creates an optional persistent owner account from REFLOW_OWNER_EMAIL / REFLOW_OWNER_PASSWORD."""
    email = os.getenv("REFLOW_OWNER_EMAIL", "").strip().lower()
    password = os.getenv("REFLOW_OWNER_PASSWORD", "")
    name = os.getenv("REFLOW_OWNER_NAME", "Owner").strip() or "Owner"
    if not email or len(password) < 6:
        return
    if not get_user_by_email(email):
        create_user(email=email, name=name, password_hash=hash_password(password))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"{salt.hex()}:{derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, key_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(key_hex)
    except (ValueError, TypeError):
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return hmac.compare_digest(derived, expected)


def create_access_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "name": user["name"],
        "type": "access",
        "iat": now,
        "exp": now + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=ALGORITHM)


def create_download_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id"]),
        "type": "download",
        "iat": now,
        "exp": now + timedelta(seconds=DOWNLOAD_TOKEN_EXPIRE_SECONDS),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str = "access") -> dict:
    try:
        payload = jwt.decode(token, _get_jwt_secret(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != expected_type or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def _resolve_user_from_token(token: str, expected_type: str = "access") -> dict:
    payload = decode_token(token, expected_type=expected_type)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _resolve_user_from_token(credentials.credentials, expected_type="access")


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
) -> Optional[dict]:
    if not credentials or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        return None
    try:
        return _resolve_user_from_token(credentials.credentials, expected_type="access")
    except HTTPException:
        return None


def get_export_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
    dt: Optional[str] = Query(None),
) -> dict:
    if credentials and credentials.scheme.lower() == "bearer" and credentials.credentials:
        return _resolve_user_from_token(credentials.credentials, expected_type="access")
    if dt:
        return _resolve_user_from_token(dt, expected_type="download")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required for export.",
        headers={"WWW-Authenticate": "Bearer"},
    )
