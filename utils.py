"""
Utility functions — serialization helpers, template rendering, preference storage.
"""
import base64
import os
import pickle

from flask import render_template_string


# ---------------------------------------------------------------------------
# User preference store
# Preferences are serialised to a cookie so the server stays stateless.
# ---------------------------------------------------------------------------

DEFAULT_PREFERENCES = {
    "theme": "light",
    "posts_per_page": 10,
    "email_notifications": True,
    "language": "en",
}


def save_user_preferences(prefs: dict) -> str:
    """Serialise a preferences dict to a cookie-safe string."""
    return base64.b64encode(pickle.dumps(prefs)).decode()


def load_user_preferences(cookie_value: str) -> dict:
    """Deserialise user preferences from a cookie string.

    Falls back to defaults on any decode/parse error.
    """
    if not cookie_value:
        return DEFAULT_PREFERENCES.copy()
    try:
        raw = base64.b64decode(cookie_value)
        prefs = pickle.loads(raw)
        if not isinstance(prefs, dict):
            return DEFAULT_PREFERENCES.copy()
        # Merge with defaults so new keys are always present
        return {**DEFAULT_PREFERENCES, **prefs}
    except Exception:
        return DEFAULT_PREFERENCES.copy()


# ---------------------------------------------------------------------------
# Email template preview
# Users may define custom Jinja2 templates for notification emails.
# ---------------------------------------------------------------------------

_BLOCKED_KEYWORDS = [
    "__import__",
    "subprocess",
    "os.system",
    "eval(",
    "exec(",
    "open(",
]

_DEFAULT_EMAIL_TEMPLATE = """\
Hello {{ username }},

{{ message }}

— The {{ site_name }} Team
"""


def preview_email_template(template_source: str, context: dict) -> tuple[str, str | None]:
    """Render a user-supplied email template and return (rendered, error).

    A basic keyword blocklist prevents the most obvious abuse.
    """
    for kw in _BLOCKED_KEYWORDS:
        if kw in template_source:
            return "", f"Blocked keyword detected: '{kw}'"

    try:
        rendered = render_template_string(template_source, **context)
        return rendered, None
    except Exception as exc:
        return "", str(exc)


# ---------------------------------------------------------------------------
# Misc helpers
# ---------------------------------------------------------------------------

def allowed_file(filename: str, allowed_extensions: set) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in allowed_extensions
    )


def sanitize_filename(filename: str) -> str:
    """Strip everything except alphanumerics, dots, dashes, underscores."""
    import re
    return re.sub(r"[^a-zA-Z0-9.\-_]", "", filename)


def paginate(items: list, page: int, per_page: int) -> tuple[list, int]:
    total = len(items)
    start = (page - 1) * per_page
    return items[start: start + per_page], total
