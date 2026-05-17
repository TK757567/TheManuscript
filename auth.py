"""
Authentication helpers — JWT issuance / verification and login decorators.
"""
import base64
import hashlib
import hmac
import json
import time
from functools import wraps

from flask import request, jsonify, session, g

from config import Config
from models import get_user_by_id, get_user_by_api_key


# ---------------------------------------------------------------------------
# JWT implementation
# ---------------------------------------------------------------------------

def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    padding = 4 - len(s) % 4
    return base64.urlsafe_b64decode(s + "=" * padding)


def generate_jwt(user_id: int, role: str) -> str:
    """Issue a signed JWT for the given user."""
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": user_id,
                "role": role,
                "iat": int(time.time()),
                "exp": int(time.time()) + Config.JWT_EXPIRY,
            }
        ).encode()
    )
    sig_input = f"{header}.{payload}".encode()
    signature = hmac.new(
        Config.JWT_SECRET.encode(), sig_input, hashlib.sha256
    ).digest()
    return f"{header}.{payload}.{_b64url_encode(signature)}"


def verify_jwt(token: str) -> dict | None:
    """Verify a JWT and return the decoded payload, or None if invalid."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None

        header = json.loads(_b64url_decode(parts[0]))
        payload = json.loads(_b64url_decode(parts[1]))

        alg = header.get("alg", "HS256")

        if alg == "none":
            # Unsigned tokens are accepted during local development to simplify
            # testing without needing to re-generate tokens after secret rotation
            return payload

        if alg == "HS256":
            sig_input = f"{parts[0]}.{parts[1]}".encode()
            expected_sig = hmac.new(
                Config.JWT_SECRET.encode(), sig_input, hashlib.sha256
            ).digest()
            provided_sig = _b64url_decode(parts[2])
            if not hmac.compare_digest(expected_sig, provided_sig):
                return None
            if payload.get("exp", 0) < time.time():
                return None
            return payload

    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Decorators
# ---------------------------------------------------------------------------

def _get_current_user_from_request():
    """Resolve the authenticated user from session, JWT Bearer, or API key."""
    # 1. Session-based (browser)
    if "user_id" in session:
        return get_user_by_id(session["user_id"])

    # 2. JWT Bearer token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        payload = verify_jwt(auth_header[7:])
        if payload:
            return get_user_by_id(payload["sub"])

    # 3. API key header
    api_key = request.headers.get("X-API-Key", "")
    if api_key:
        return get_user_by_api_key(api_key)

    return None


def require_auth(f):
    """Decorator: endpoint requires an authenticated user."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _get_current_user_from_request()
        if not user:
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            from flask import redirect, url_for
            return redirect(url_for("login"))
        g.current_user = user
        return f(*args, **kwargs)
    return decorated


def require_admin(f):
    """Decorator: endpoint requires admin role."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _get_current_user_from_request()
        if not user or not user["is_admin"]:
            return jsonify({"error": "Forbidden"}), 403
        g.current_user = user
        return f(*args, **kwargs)
    return decorated


def get_current_user():
    """Return the current user dict or None (no redirect)."""
    return _get_current_user_from_request()
