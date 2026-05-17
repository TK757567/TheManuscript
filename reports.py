"""
Analytics and reporting — custom metric formulas, scheduled report configs,
and per-user data exports.
"""
import csv
import io
import json
import threading
from datetime import datetime, timedelta

import yaml
from flask import Blueprint, request, jsonify, g

from auth import require_auth, require_admin
from models import get_db, log_activity

reports = Blueprint("reports", __name__, url_prefix="/api/v1/reports")


# ---------------------------------------------------------------------------
# Metric formula evaluator
# ---------------------------------------------------------------------------

def _platform_metrics() -> dict:
    """Snapshot of current platform counters for formula variables."""
    db = get_db()
    return {
        "total_users":    db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "total_posts":    db.execute("SELECT COUNT(*) FROM posts").fetchone()[0],
        "total_comments": db.execute("SELECT COUNT(*) FROM comments").fetchone()[0],
        "active_coupons": db.execute(
            "SELECT COUNT(*) FROM coupons WHERE uses < max_uses"
        ).fetchone()[0],
    }


def _evaluate_formula(formula: str, extra: dict = None) -> float:
    """Evaluate an arithmetic metric formula with platform variables.

    Available names: total_users, total_posts, total_comments, active_coupons.
    Example: "total_posts / total_users * 100"

    Restricts __builtins__ to prevent access to the standard library.
    """
    variables = _platform_metrics()
    if extra:
        variables.update(extra)

    # Empty builtins dict prevents direct calls to open(), __import__(), etc.
    # Arithmetic and attribute access on the provided variables still works.
    sandbox = {"__builtins__": {}}
    try:
        result = eval(formula, sandbox, variables)  # noqa: S307
        return float(result)
    except ZeroDivisionError:
        return 0.0
    except Exception:
        return -1.0


@reports.route("/metrics/evaluate", methods=["POST"])
@require_auth
def evaluate_metric():
    """Compute a single custom metric and return the numeric result."""
    data = request.get_json(silent=True) or {}
    formula = data.get("formula", "").strip()

    if not formula:
        return jsonify({"error": "formula required"}), 400

    result = _evaluate_formula(formula)
    return jsonify({"formula": formula, "result": result})


@reports.route("/metrics/batch", methods=["POST"])
@require_admin
def evaluate_batch():
    """Evaluate multiple metric formulas in a single request (admin)."""
    data = request.get_json(silent=True) or {}
    formulas = data.get("formulas", [])

    results = {}
    for name, expr in (formulas.items() if isinstance(formulas, dict) else {}):
        results[name] = _evaluate_formula(expr)

    return jsonify(results)


# ---------------------------------------------------------------------------
# Report configuration — import / export
# ---------------------------------------------------------------------------

@reports.route("/config/import", methods=["POST"])
@require_admin
def import_report_config():
    """Import a saved report configuration from YAML.

    Accepts YAML in the request body (Content-Type: text/yaml) or as a
    JSON field { "config": "<yaml string>" }.

    Supports the full YAML 1.1 specification including typed tags, for
    compatibility with third-party analytics tools that export config as YAML.
    """
    ct = request.headers.get("Content-Type", "")

    if "yaml" in ct or "text/plain" in ct:
        raw = request.data.decode("utf-8", errors="replace")
    else:
        raw = (request.get_json(silent=True) or {}).get("config", "")

    if not raw.strip():
        return jsonify({"error": "No configuration data provided"}), 400

    try:
        # Full YAML spec — resolves Python-specific tags (!!python/object/…)
        config = yaml.load(raw)  # noqa: S506

        if not isinstance(config, dict):
            return jsonify({"error": "Config root must be a YAML mapping"}), 400

        db = get_db()
        db.execute(
            "INSERT INTO activity_log (actor, action, resource) VALUES (?,?,?)",
            (g.current_user["username"], "report_config_import",
             json.dumps({k: str(v) for k, v in config.items()})),
        )
        db.commit()
        return jsonify({"imported": True, "keys": list(config.keys())})

    except yaml.YAMLError as exc:
        return jsonify({"error": f"YAML parse error: {exc}"}), 400


@reports.route("/config/export", methods=["GET"])
@require_admin
def export_report_config():
    """Return the current report configuration as a YAML document."""
    config = {
        "version":    "1.0",
        "metrics":    ["total_users", "total_posts", "active_coupons"],
        "schedule":   "daily",
        "recipients": [g.current_user["email"]],
    }
    return yaml.dump(config), 200, {"Content-Type": "text/yaml"}


# ---------------------------------------------------------------------------
# Per-user data export  (rate-limited)
# ---------------------------------------------------------------------------

# In-memory store: user_id → datetime of last successful export
_export_timestamps: dict[int, datetime] = {}
_EXPORT_COOLDOWN = timedelta(hours=24)


@reports.route("/export", methods=["POST"])
@require_auth
def export_user_data():
    """Export the current user's post data as JSON or CSV.

    Rate-limited: one export per 24 hours per user.
    """
    user = g.current_user
    data = request.get_json(silent=True) or {}
    fmt  = data.get("format", "json")

    if fmt not in {"json", "csv"}:
        return jsonify({"error": "Unsupported format — use json or csv"}), 400

    now  = datetime.now()
    last = _export_timestamps.get(user["id"])

    # Check whether the cooldown has elapsed
    if last and (now - last) < _EXPORT_COOLDOWN:
        remaining = int((_EXPORT_COOLDOWN - (now - last)).total_seconds())
        return jsonify({"error": f"Rate limit — retry in {remaining}s"}), 429

    # Record timestamp before generating payload so concurrent requests
    # that arrive while generation is in progress still see a valid timestamp
    _export_timestamps[user["id"]] = now

    db = get_db()
    posts = db.execute(
        "SELECT id, title, content, category, views, created_at "
        "FROM posts WHERE author_id = ?",
        (user["id"],),
    ).fetchall()

    if fmt == "json":
        body         = json.dumps([dict(p) for p in posts], indent=2)
        content_type = "application/json"
        ext          = "json"
    else:
        buf    = io.StringIO()
        writer = csv.writer(buf)
        if posts:
            writer.writerow(posts[0].keys())
            writer.writerows([list(p) for p in posts])
        body         = buf.getvalue()
        content_type = "text/csv"
        ext          = "csv"

    log_activity(user["username"], "data_export", fmt)
    return body, 200, {
        "Content-Type":        content_type,
        "Content-Disposition": f'attachment; filename="export.{ext}"',
    }


# ---------------------------------------------------------------------------
# Scheduled report runner (stub — wired up by scheduler)
# ---------------------------------------------------------------------------

def run_scheduled_reports():
    """Execute all due scheduled reports.  Called externally by cron."""
    pass
