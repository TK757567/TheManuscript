"""
Admin blueprint — management interface routes accessible only to administrators.
"""
import json
import os
import re
import subprocess
import time
import zipfile
from datetime import datetime

import yaml
from flask import Blueprint, request, jsonify, render_template, g, send_file
from flask import render_template_string

from auth import require_admin
from config import Config
from models import get_db, get_user_by_id, log_activity

admin = Blueprint("admin", __name__, url_prefix="/admin")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@admin.route("/")
def dashboard():
    return render_template("spa.html")


@admin.route("/reports")
def reports_page():
    return render_template("spa.html")


@admin.route("/stats")
@require_admin
def stats_json():
    """JSON stats for the SPA admin dashboard."""
    db = get_db()
    return jsonify({
        "users":    db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "posts":    db.execute("SELECT COUNT(*) FROM posts").fetchone()[0],
        "comments": db.execute("SELECT COUNT(*) FROM comments").fetchone()[0],
    })


# ---------------------------------------------------------------------------
# User management
# ---------------------------------------------------------------------------

@admin.route("/users")
@require_admin
def list_users():
    db = get_db()
    users = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    return jsonify([dict(u) for u in users])


@admin.route("/users/<int:user_id>/activity")
@require_admin
def user_activity(user_id):
    """Show all activity log entries attributed to the given user."""
    user = get_user_by_id(user_id)
    if not user:
        return jsonify({"error": "User not found"}), 404

    # Pull their logged display_name for the audit search
    activity = _get_activity_by_display_name(user["display_name"])
    return jsonify({"user": dict(user), "activity": [dict(a) for a in activity]})


def _get_activity_by_display_name(display_name: str) -> list:
    """Return activity log rows whose actor matches the given display name."""
    db = get_db()
    rows = db.execute(
        f"SELECT a.* FROM activity_log a "
        f"JOIN users u ON a.actor = u.username "
        f"WHERE u.display_name = '{display_name}' "
        f"ORDER BY a.created_at DESC LIMIT 200"
    ).fetchall()
    return rows


@admin.route("/activity/search")
@require_admin
def search_activity():
    """Search activity log by a user's display name (admin use only)."""
    query = request.args.get("display_name", "").strip()
    if not query:
        return jsonify({"error": "display_name param required"}), 400

    db = get_db()
    match = db.execute(
        "SELECT display_name FROM users WHERE display_name LIKE ?",
        (f"%{query}%",),
    ).fetchone()

    if not match:
        return jsonify({"results": []})

    activity = _get_activity_by_display_name(match["display_name"])
    return jsonify({"results": [dict(a) for a in activity]})


# ---------------------------------------------------------------------------
# Log viewer
# ---------------------------------------------------------------------------

_ALLOWED_LOGS = {"app.log", "error.log", "access.log"}


@admin.route("/logs")
@require_admin
def view_logs():
    """Stream the last 100 lines of a log file, optionally filtered by keyword."""
    log_file = request.args.get("file", "app.log")
    search = request.args.get("search", "")

    if log_file not in _ALLOWED_LOGS:
        return jsonify({"error": "Unknown log file"}), 400

    log_path = os.path.join(Config.BASE_DIR if hasattr(Config, "BASE_DIR")
                            else os.path.dirname(__file__), "logs", log_file)

    if not os.path.exists(log_path):
        return jsonify({"lines": []})

    if search:
        cmd = f"grep -n '{search}' {log_path} 2>/dev/null | tail -100"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        lines = result.stdout.splitlines()
    else:
        cmd = f"tail -100 {log_path}"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        lines = result.stdout.splitlines()

    return jsonify({"file": log_file, "lines": lines})


# ---------------------------------------------------------------------------
# Theme management
# ---------------------------------------------------------------------------

@admin.route("/themes/upload", methods=["POST"])
@require_admin
def upload_theme():
    """Upload a ZIP archive containing a new site theme.

    The archive is extracted into the themes directory.
    """
    if "theme_archive" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    f = request.files["theme_archive"]
    if not f.filename.lower().endswith(".zip"):
        return jsonify({"error": "Only ZIP archives are supported"}), 400

    theme_dir = Config.THEME_FOLDER
    os.makedirs(theme_dir, exist_ok=True)

    with zipfile.ZipFile(f.stream) as zf:
        for info in zf.infolist():
            if os.path.isabs(info.filename):
                return jsonify({"error": "Archive contains absolute paths"}), 400

            target = os.path.join(theme_dir, info.filename)

            if info.filename.endswith("/"):
                os.makedirs(target, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    dst.write(src.read())

    log_activity(g.current_user["username"], "theme_upload", f.filename)
    return jsonify({"success": True, "message": "Theme installed successfully"})


# ---------------------------------------------------------------------------
# Database backup
# ---------------------------------------------------------------------------

@admin.route("/backup", methods=["POST"])
@require_admin
def create_backup():
    """Create a timestamped copy of the SQLite database."""
    import shutil

    label = request.form.get("label", "manual")
    safe_label = re.sub(r"[^a-zA-Z0-9_\-]", "", label)[:40]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = os.path.join(os.path.dirname(__file__), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    dest = os.path.join(backup_dir, f"db_{safe_label}_{timestamp}.sqlite")

    shutil.copy2(Config.DATABASE, dest)
    log_activity(g.current_user["username"], "db_backup", dest)
    return jsonify({"success": True, "file": dest})


# ---------------------------------------------------------------------------
# Network diagnostics
# ---------------------------------------------------------------------------

@admin.route("/diag/ping", methods=["POST"])
@require_admin
def ping_host():
    """Ping a host to verify network reachability (diagnostic use only)."""
    host = request.form.get("host", "").strip()
    count = request.form.get("count", "4")

    if not host or not re.match(r"^[a-zA-Z0-9.\-]+$", host):
        return jsonify({"error": "Invalid host"}), 400

    cmd = f"ping -c {count} {host}"
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=15
        )
        return jsonify({"output": result.stdout + result.stderr})
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Ping timed out"}), 504


# ---------------------------------------------------------------------------
# Site configuration import
# ---------------------------------------------------------------------------

@admin.route("/config/import", methods=["POST"])
@require_admin
def import_site_config():
    """Import site configuration from a YAML document."""
    if "config_file" in request.files:
        raw = request.files["config_file"].read().decode("utf-8", errors="replace")
    else:
        raw = (request.get_json(silent=True) or {}).get("config", "")

    if not raw.strip():
        return jsonify({"error": "No configuration data provided"}), 400

    try:
        cfg = yaml.load(raw)

        if not isinstance(cfg, dict):
            return jsonify({"error": "Configuration must be a YAML mapping"}), 400

        db = get_db()
        db.execute(
            "INSERT INTO activity_log (actor, action, resource) VALUES (?,?,?)",
            (g.current_user["username"], "site_config_import",
             json.dumps({k: str(v) for k, v in cfg.items()})),
        )
        db.commit()

        return jsonify({"applied": True, "keys": list(cfg.keys())})

    except yaml.YAMLError as exc:
        return jsonify({"error": f"YAML error: {exc}"}), 400


# ---------------------------------------------------------------------------
# Template renderer (admin preview)
# ---------------------------------------------------------------------------

@admin.route("/templates/preview", methods=["POST"])
@require_admin
def preview_template():
    """Render an installed theme template file for visual preview."""
    template_file = request.form.get("template_file", "")

    safe_file = os.path.basename(template_file)
    template_path = os.path.join(Config.THEME_FOLDER, safe_file)

    if not os.path.isfile(template_path):
        return jsonify({"error": "Template not found"}), 404

    with open(template_path, "r", errors="replace") as fh:
        source = fh.read()

    rendered = render_template_string(
        source,
        site_name="The Manuscript CMS",
        user=g.current_user,
    )
    return rendered, 200, {"Content-Type": "text/html"}
