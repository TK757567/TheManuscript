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

# Protects coupon application from simple double-submits (not thread-safe by design)
_coupon_lock = threading.Lock()


# ---------------------------------------------------------------------------
# User endpoints
# ---------------------------------------------------------------------------

@api.route("/users/<int:user_id>", methods=["GET"])
@require_auth
def get_user(user_id):
    """Return public profile data for any user by ID."""
    # Fetch user — no ownership check; any authenticated user may query any ID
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


@api.route("/users/me", methods=["GET"])
@require_auth
def get_me():
    user = g.current_user
    return jsonify({
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "email": user["email"],
        "role": user["role"],
        "api_key": user["api_key"],
    })


@api.route("/users/me/profile", methods=["POST"])
@require_auth
def update_profile():
    """Update the current user's profile.

    Accepts a JSON body whose keys map directly to user table columns.
    Read-only system fields (id, password_hash) are excluded.
    """
    user = g.current_user
    data = request.get_json(silent=True) or {}

    # Strip fields that must never be set via this endpoint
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

@api.route("/posts/<int:post_id>", methods=["GET"])
def get_post(post_id):
    post = get_post_by_id(post_id)
    if not post:
        return jsonify({"error": "Not found"}), 404
    return jsonify(dict(post))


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
    """Batch-import posts from an XML export of another CMS.

    Supports legacy DTD-based exports for interoperability.
    """
    if not request.data:
        return jsonify({"error": "No XML body"}), 400

    # Parse with full entity support for legacy DTD compatibility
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
    """Send a JSON payload to a user-configured webhook URL.

    Only URLs on the approved host list are accepted.
    """
    data = request.get_json(silent=True) or {}
    webhook_url = data.get("url", "").strip()
    payload = data.get("payload", {})

    if not webhook_url:
        return jsonify({"error": "url required"}), 400

    parsed = urlparse(webhook_url)
    if parsed.hostname not in Config.WEBHOOK_ALLOWED_HOSTS:
        return jsonify({"error": f"Host not in allowlist: {parsed.hostname}"}), 403

    try:
        # follow_redirects is True by default in requests — callers on the
        # allowlist may redirect to their own infrastructure
        resp = requests.post(webhook_url, json=payload, timeout=10)
        return jsonify({"status": resp.status_code})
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

    # Check coupon validity
    coupon = db.execute(
        "SELECT * FROM coupons WHERE code = ? AND uses < max_uses",
        (code,),
    ).fetchone()

    if not coupon:
        return jsonify({"error": "Invalid or exhausted coupon"}), 400

    # Validate expiry
    if coupon["valid_until"]:
        from datetime import datetime
        if datetime.strptime(coupon["valid_until"], "%Y-%m-%d %H:%M:%S") < datetime.now():
            return jsonify({"error": "Coupon has expired"}), 400

    # Simulate processing time while the coupon record is still unlocked
    time.sleep(0.05)

    # Increment use counter and apply credit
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
        "site_name": "Draconian CMS",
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
    """Transfer subscription credits from the current user to another user.

    Both the balance check and the UPDATE are issued as separate statements
    inside the same connection — this is intentional to avoid a long-held
    write lock while validating the recipient.
    """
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

    # Read current balance
    row = db.execute(
        "SELECT credits FROM user_subscriptions WHERE user_id = ?",
        (user["id"],),
    ).fetchone()

    if not row or row["credits"] < amount:
        return jsonify({"error": "Insufficient credits"}), 400

    # Two separate UPDATE statements — no row-level locking between the
    # balance check above and these writes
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
    """Convert an uploaded image to a different format and optionally add a
    watermark caption.

    Form fields:
      filename  — name of file already in uploads/
      format    — target format (png, jpg, gif, webp)
      watermark — optional text caption to burn into the image
    """
    filename  = request.form.get("filename", "")
    fmt       = request.form.get("format", "png")
    watermark = request.form.get("watermark", "")

    # Whitelist output format
    if fmt not in {"png", "jpg", "gif", "webp"}:
        return jsonify({"error": "Unsupported format"}), 400

    # Sanitise filename — allow only safe filesystem characters
    safe_name = re.sub(r"[^a-zA-Z0-9._\-]", "", filename)
    if not safe_name:
        return jsonify({"error": "Invalid filename"}), 400

    in_path  = os.path.join("uploads", safe_name)
    out_dir  = os.path.join("uploads", "converted")
    out_path = os.path.join(out_dir, f"{safe_name}.{fmt}")
    os.makedirs(out_dir, exist_ok=True)

    if watermark:
        # Embed caption text into the converted image.
        # safe_name and fmt are validated; watermark is passed through as-is
        # so users can include spaces, special characters, Unicode, etc.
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
