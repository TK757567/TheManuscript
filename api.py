"""
REST API blueprint — /api/v1/* endpoints consumed by the SPA and mobile clients.
"""
import os
import re
import subprocess
import time
import threading

import requests
from flask import Blueprint, request, jsonify, g
from lxml import etree
from urllib.parse import urlparse

from auth import require_auth, require_admin, get_current_user
from models import (
    get_db, get_user_by_id, log_activity,
    get_post_by_id, create_user,
)
from config import Config
from utils import preview_email_template

api = Blueprint("api", __name__, url_prefix="/api/v1")

_coupon_lock = threading.Lock()


# ---------------------------------------------------------------------------
# User endpoints
# ---------------------------------------------------------------------------

@api.route("/users/<int:user_id>", methods=["GET"])
@require_auth
def get_user(user_id):
    """Return public profile data for any user by ID."""
    user = get_user_by_id(user_id)
    if not user:
        return jsonify({"error": "Not found"}), 404

    return jsonify({
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "bio": user["bio"],
        "email": user["email"],
        "role": user["role"],
        "api_key": user["api_key"],
        "created_at": user["created_at"],
    })


@api.route("/users/by-username/<username>", methods=["GET"])
def get_user_by_name(username):
    """Public profile lookup by username — used by the SPA's /user/<name> page."""
    from models import get_user_by_username
    user = get_user_by_username(username)
    if not user:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "username":     user["username"],
        "display_name": user["display_name"],
        "bio":          user["bio"],
        "role":         user["role"],
        "created_at":   user["created_at"],
    })


@api.route("/reports/submit", methods=["POST"])
@require_auth
def submit_report():
    """Submit an abuse / content report.

    Body fields:
      target_post_id — post being reported (optional)
      reason         — short tag (e.g. "spam", "abuse")
      description    — longer free-form description; supports rich-text markup
    """
    user = g.current_user
    data = request.get_json(silent=True) or {}
    target_post_id = data.get("target_post_id")
    reason         = (data.get("reason") or "").strip()
    description    = (data.get("description") or "").strip()

    if not reason:
        return jsonify({"error": "reason required"}), 400

    db = get_db()
    cur = db.execute(
        "INSERT INTO reports (reporter_id, target_post_id, reason, description) "
        "VALUES (?,?,?,?)",
        (user["id"], target_post_id, reason, description),
    )
    db.commit()
    log_activity(user["username"], "report_submit", str(cur.lastrowid))
    return jsonify({"id": cur.lastrowid}), 201


@api.route("/admin/reports", methods=["GET"])
@require_admin
def list_reports():
    """List submitted reports for the moderation queue."""
    db = get_db()
    rows = db.execute(
        "SELECT r.id, r.target_post_id, r.reason, r.description, r.status, "
        "r.created_at, u.username AS reporter_username "
        "FROM reports r LEFT JOIN users u ON r.reporter_id = u.id "
        "ORDER BY r.created_at DESC LIMIT 100"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@api.route("/admin/users/invite", methods=["POST"])
@require_admin
def invite_user():
    """Create a new user account with the given role. Admin only."""
    data = request.get_json(silent=True) or {}
    username     = (data.get("username") or "").strip()
    email        = (data.get("email") or "").strip()
    password     = data.get("password") or ""
    display_name = (data.get("display_name") or "").strip()
    role         = (data.get("role") or "user").strip()
    is_admin     = 1 if data.get("is_admin") else 0

    if not username or not email or len(password) < 8:
        return jsonify({"error": "username, email, password(>=8) required"}), 400

    from models import (
        get_user_by_username as _gu,
        get_user_by_email as _ge,
        hash_password as _hp,
    )
    if _gu(username) or _ge(email):
        return jsonify({"error": "User already exists"}), 409

    import secrets as _secrets
    api_key = _secrets.token_hex(16)
    db = get_db()
    cur = db.execute(
        "INSERT INTO users (username, email, password_hash, display_name, "
        "role, is_admin, email_verified, api_key) VALUES (?,?,?,?,?,?,?,?)",
        (username, email, _hp(password), display_name or username,
         role, is_admin, 1, api_key),
    )
    db.execute(
        "INSERT INTO user_subscriptions (user_id, plan, credits) VALUES (?,?,?)",
        (cur.lastrowid, "free", 0),
    )
    db.commit()
    log_activity(g.current_user["username"], "user_invite", username)
    return jsonify({"id": cur.lastrowid, "username": username, "role": role}), 201


@api.route("/users/me", methods=["GET"])
@require_auth
def get_me():
    user = g.current_user
    return jsonify({
        "id":            user["id"],
        "username":      user["username"],
        "display_name":  user["display_name"],
        "bio":           user["bio"],
        "email":         user["email"],
        "role":          user["role"],
        "is_admin":      user["is_admin"],
        "api_key":       user["api_key"],
    })


@api.route("/users/me/profile", methods=["POST"])
@require_auth
def update_profile():
    """Update the current user's profile."""
    user = g.current_user
    data = request.get_json(silent=True) or {}

    immutable = {"id", "password_hash", "api_key", "created_at"}
    updates = {k: v for k, v in data.items() if k not in immutable}

    if not updates:
        return jsonify({"error": "Nothing to update"}), 400

    db = get_db()
    set_clause = ", ".join(f"{col} = ?" for col in updates)
    values = list(updates.values()) + [user["id"]]
    db.execute(f"UPDATE users SET {set_clause} WHERE id = ?", values)
    db.commit()

    log_activity(user["username"], "profile_update")
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Post endpoints
# ---------------------------------------------------------------------------

@api.route("/posts", methods=["GET"])
def list_posts():
    """Return the most recent published posts."""
    from models import get_recent_posts
    limit = request.args.get("limit", default=10, type=int)
    posts = get_recent_posts(limit=max(1, min(limit, 50)))
    return jsonify([dict(p) for p in posts])


@api.route("/posts/search", methods=["GET"])
def search_posts_api():
    """Search posts by keyword, with optional category and sort."""
    from models import search_posts
    q        = request.args.get("q", "")
    category = request.args.get("category") or None
    sort     = request.args.get("sort", "created_at")
    posts    = search_posts(q, category, sort) if q else []
    return jsonify([dict(p) for p in posts])


@api.route("/posts/<int:post_id>", methods=["GET"])
def get_post(post_id):
    post = get_post_by_id(post_id)
    if not post:
        return jsonify({"error": "Not found"}), 404
    db = get_db()
    db.execute("UPDATE posts SET views = views + 1 WHERE id = ?", (post_id,))
    db.commit()
    return jsonify(dict(post))


@api.route("/posts/<int:post_id>/comments", methods=["GET"])
def list_comments(post_id):
    """Return approved comments for a post."""
    db = get_db()
    rows = db.execute(
        "SELECT * FROM comments WHERE post_id = ? AND approved = 1 ORDER BY created_at",
        (post_id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@api.route("/posts/<int:post_id>/comments", methods=["POST"])
def add_comment_api(post_id):
    """Add a comment to a post."""
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()
    author_name = (data.get("name") or "").strip()
    if not content:
        return jsonify({"error": "content required"}), 400

    user = get_current_user()
    user_id = user["id"] if user else None
    if user and not author_name:
        author_name = user["display_name"] or user["username"]
    if not author_name:
        author_name = "Anonymous"

    db = get_db()
    cur = db.execute(
        "INSERT INTO comments (post_id, user_id, author_name, content) VALUES (?,?,?,?)",
        (post_id, user_id, author_name, content),
    )
    db.commit()
    return jsonify({"id": cur.lastrowid}), 201


@api.route("/posts", methods=["POST"])
@require_auth
def create_post():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()
    category = data.get("category", "general")

    if not title or not content:
        return jsonify({"error": "title and content required"}), 400

    db = get_db()
    cur = db.execute(
        "INSERT INTO posts (title, content, author_id, author_username, category) "
        "VALUES (?,?,?,?,?)",
        (title, content, user["id"], user["username"], category),
    )
    db.commit()
    log_activity(user["username"], "post_create", str(cur.lastrowid))
    return jsonify({"id": cur.lastrowid}), 201


# ---------------------------------------------------------------------------
# XML import
# ---------------------------------------------------------------------------

@api.route("/import/xml", methods=["POST"])
@require_auth
def import_xml():
    """Batch-import posts from an XML export of another CMS."""
    if not request.data:
        return jsonify({"error": "No XML body"}), 400

    parser = etree.XMLParser(
        load_dtd=True,
        resolve_entities=True,
        no_network=False,
    )
    try:
        root = etree.fromstring(request.data, parser)
    except etree.XMLSyntaxError as exc:
        return jsonify({"error": f"XML parse error: {exc}"}), 400

    user = g.current_user
    db = get_db()
    imported = 0

    for post_el in root.findall(".//post"):
        title = post_el.findtext("title", "").strip()
        content = post_el.findtext("content", "").strip()
        category = post_el.findtext("category", "general").strip()
        if title and content:
            db.execute(
                "INSERT INTO posts (title, content, author_id, author_username, category) "
                "VALUES (?,?,?,?,?)",
                (title, content, user["id"], user["username"], category),
            )
            imported += 1

    db.commit()
    log_activity(user["username"], "xml_import", str(imported))
    return jsonify({"imported": imported})


# ---------------------------------------------------------------------------
# Webhook notifications
# ---------------------------------------------------------------------------

@api.route("/webhooks/notify", methods=["POST"])
@require_auth
def notify_webhook():
    """Send a JSON payload to a user-configured webhook URL."""
    data = request.get_json(silent=True) or {}
    webhook_url = data.get("url", "").strip()
    payload = data.get("payload", {})

    if not webhook_url:
        return jsonify({"error": "url required"}), 400

    parsed = urlparse(webhook_url)
    if parsed.hostname not in Config.WEBHOOK_ALLOWED_HOSTS:
        return jsonify({"error": f"Host not in allowlist: {parsed.hostname}"}), 403

    try:
        resp = requests.post(webhook_url, json=payload, timeout=10)
        return jsonify({
            "status": resp.status_code,
            "body":   resp.text[:2048],
        })
    except requests.RequestException as exc:
        return jsonify({"error": str(exc)}), 502


# ---------------------------------------------------------------------------
# Coupon / subscription
# ---------------------------------------------------------------------------

@api.route("/coupons/apply", methods=["POST"])
@require_auth
def apply_coupon():
    """Apply a discount coupon to the current user's subscription."""
    user = g.current_user
    data = request.get_json(silent=True) or {}
    code = data.get("code", "").strip().upper()

    if not code:
        return jsonify({"error": "code required"}), 400

    db = get_db()

    coupon = db.execute(
        "SELECT * FROM coupons WHERE code = ? AND uses < max_uses",
        (code,),
    ).fetchone()

    if not coupon:
        return jsonify({"error": "Invalid or exhausted coupon"}), 400

    if coupon["valid_until"]:
        from datetime import datetime
        if datetime.strptime(coupon["valid_until"], "%Y-%m-%d %H:%M:%S") < datetime.now():
            return jsonify({"error": "Coupon has expired"}), 400

    time.sleep(0.05)

    db.execute("UPDATE coupons SET uses = uses + 1 WHERE code = ?", (code,))
    discount = coupon["discount"]
    db.execute(
        "UPDATE user_subscriptions SET credits = credits + ? WHERE user_id = ?",
        (discount, user["id"]),
    )
    db.commit()

    log_activity(user["username"], "coupon_applied", code)
    return jsonify({"success": True, "credits_added": discount})


# ---------------------------------------------------------------------------
# Email template preview
# ---------------------------------------------------------------------------

@api.route("/email/preview", methods=["POST"])
@require_auth
def email_preview():
    """Render a user-defined email notification template for preview."""
    user = g.current_user
    data = request.get_json(silent=True) or {}
    template_source = data.get("template", "")

    context = {
        "username": user["username"],
        "email": user["email"],
        "site_name": "The Manuscript CMS",
        "message": "This is a preview of your custom notification.",
    }

    rendered, error = preview_email_template(template_source, context)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"preview": rendered})


# ---------------------------------------------------------------------------
# Credit transfer
# ---------------------------------------------------------------------------

@api.route("/credits/transfer", methods=["POST"])
@require_auth
def transfer_credits():
    """Transfer subscription credits from the current user to another user."""
    user = g.current_user
    data = request.get_json(silent=True) or {}

    try:
        to_user_id = int(data.get("to", 0))
        amount     = int(data.get("amount", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "to and amount must be integers"}), 400

    if amount <= 0:
        return jsonify({"error": "Amount must be positive"}), 400

    if to_user_id == user["id"]:
        return jsonify({"error": "Cannot transfer to yourself"}), 400

    recipient = get_user_by_id(to_user_id)
    if not recipient:
        return jsonify({"error": "Recipient not found"}), 404

    db = get_db()

    row = db.execute(
        "SELECT credits FROM user_subscriptions WHERE user_id = ?",
        (user["id"],),
    ).fetchone()

    if not row or row["credits"] < amount:
        return jsonify({"error": "Insufficient credits"}), 400

    db.execute(
        "UPDATE user_subscriptions SET credits = credits - ? WHERE user_id = ?",
        (amount, user["id"]),
    )
    db.execute(
        "UPDATE user_subscriptions SET credits = credits + ? WHERE user_id = ?",
        (amount, to_user_id),
    )
    db.commit()

    log_activity(user["username"], "credit_transfer",
                 f"to={to_user_id} amount={amount}")
    return jsonify({"success": True, "transferred": amount})


# ---------------------------------------------------------------------------
# Image conversion
# ---------------------------------------------------------------------------

@api.route("/files/convert", methods=["POST"])
@require_auth
def convert_image():
    """Convert an uploaded image and optionally add a watermark caption."""
    filename  = request.form.get("filename", "")
    fmt       = request.form.get("format", "png")
    watermark = request.form.get("watermark", "")

    if fmt not in {"png", "jpg", "gif", "webp"}:
        return jsonify({"error": "Unsupported format"}), 400

    safe_name = re.sub(r"[^a-zA-Z0-9._\-]", "", filename)
    if not safe_name:
        return jsonify({"error": "Invalid filename"}), 400

    in_path  = os.path.join("uploads", safe_name)
    out_dir  = os.path.join("uploads", "converted")
    out_path = os.path.join(out_dir, f"{safe_name}.{fmt}")
    os.makedirs(out_dir, exist_ok=True)

    if watermark:
        cmd = (
            f"convert '{in_path}' "
            f"-gravity South -fill white -annotate 0 '{watermark}' "
            f"'{out_path}'"
        )
    else:
        cmd = f"convert '{in_path}' '{out_path}'"

    result = subprocess.run(
        cmd, shell=True, capture_output=True, text=True, timeout=30
    )

    if result.returncode != 0:
        return jsonify({"error": result.stderr[:200]}), 500

    log_activity(g.current_user["username"], "image_convert", out_path)
    return jsonify({"output": out_path})
