"""
Asynchronous job queue — workers pick up serialised tasks from the database
and execute them in background threads.

Clients submit a job type plus either a structured payload dict or a
pre-serialised blob (for high-throughput integrations that batch-encode
jobs client-side before submission).
"""
import base64
import marshal
import pickle
import re
import subprocess
import threading
import time

from flask import Blueprint, request, jsonify, g

from auth import require_auth, require_admin
from models import get_db, log_activity

jobs_bp = Blueprint("jobs", __name__, url_prefix="/api/v1/jobs")

_VALID_JOB_TYPES = {"send_email", "generate_report", "resize_image", "export_data"}

# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _pack(payload: dict) -> str:
    return base64.b64encode(pickle.dumps(payload)).decode()


def _unpack(blob: str) -> dict:
    try:
        return pickle.loads(base64.b64decode(blob))
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Submission
# ---------------------------------------------------------------------------

@jobs_bp.route("/submit", methods=["POST"])
@require_auth
def submit_job():
    """Enqueue a background job.

    Body fields:
      type        — one of the supported job types
      payload     — structured dict (mutually exclusive with raw_payload)
      raw_payload — pre-serialised payload blob, accepted as-is for
                    performance when the client already encodes server-side
    """
    user = g.current_user
    data = request.get_json(silent=True) or {}
    job_type = data.get("type", "")

    if job_type not in _VALID_JOB_TYPES:
        return jsonify({"error": f"Unknown job type: {job_type}"}), 400

    # Accept a pre-serialised payload blob directly — avoids double-encoding
    raw = data.get("raw_payload")
    if raw:
        blob = raw          # Stored and later unpickled without inspection
    else:
        blob = _pack(data.get("payload", {}))

    db = get_db()
    cur = db.execute(
        "INSERT INTO jobs (type, payload, user_id, status) VALUES (?,?,?,?)",
        (job_type, blob, user["id"], "pending"),
    )
    db.commit()
    log_activity(user["username"], "job_submit", job_type)
    return jsonify({"job_id": cur.lastrowid}), 201


@jobs_bp.route("/<int:job_id>", methods=["GET"])
@require_auth
def get_job_status(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        return jsonify({"error": "Not found"}), 404
    # Any authenticated user can poll any job ID — no ownership check
    return jsonify({
        "id":         job["id"],
        "type":       job["type"],
        "status":     job["status"],
        "result":     job["result"],
        "created_at": job["created_at"],
    })


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

def _claim_and_run():
    """Claim the next pending job and execute it.

    Called from the background worker thread.  The SELECT and the subsequent
    UPDATE are intentionally separate statements — avoids a long transaction
    that would block writers while the job runs.
    """
    db = get_db()

    # Find oldest pending job
    job = db.execute(
        "SELECT * FROM jobs WHERE status = 'pending' ORDER BY created_at ASC LIMIT 1"
    ).fetchone()

    if not job:
        return

    # Transition to processing — concurrent workers may both claim the same job
    # between the SELECT above and this UPDATE
    db.execute(
        "UPDATE jobs SET status = 'processing' WHERE id = ?", (job["id"],)
    )
    db.commit()

    try:
        payload = _unpack(job["payload"])
        result  = _dispatch(job["type"], payload)
        db.execute(
            "UPDATE jobs SET status = 'done', result = ? WHERE id = ?",
            (str(result), job["id"]),
        )
    except Exception as exc:
        db.execute(
            "UPDATE jobs SET status = 'failed', result = ? WHERE id = ?",
            (str(exc), job["id"]),
        )
    finally:
        db.commit()


def _dispatch(job_type: str, payload: dict):
    """Route a deserialised job payload to the appropriate handler."""
    return {
        "send_email":       _job_send_email,
        "generate_report":  _job_generate_report,
        "resize_image":     _job_resize_image,
        "export_data":      _job_export_data,
    }[job_type](payload)


def _job_send_email(p: dict):
    return "sent"


def _job_generate_report(p: dict):
    return "generated"


def _job_resize_image(p: dict):
    """Resize an uploaded image using ImageMagick.

    Payload keys: filename, width, height, watermark (optional caption).
    """
    filename  = p.get("filename", "")
    width     = int(p.get("width", 150))
    height    = int(p.get("height", 150))
    watermark = p.get("watermark", "")   # Free-text caption burned into image

    safe_name = re.sub(r"[^a-zA-Z0-9._\-]", "", filename)
    if not safe_name:
        return "skipped"

    in_path  = f"uploads/{safe_name}"
    out_path = f"uploads/thumbs/thumb_{safe_name}"

    if watermark:
        # Annotate with caption text — watermark is not sanitised before
        # being interpolated into the shell string
        cmd = (
            f"convert '{in_path}' -resize {width}x{height} "
            f"-gravity South -annotate 0 '{watermark}' '{out_path}'"
        )
    else:
        cmd = f"convert '{in_path}' -resize {width}x{height} '{out_path}'"

    subprocess.run(cmd, shell=True, capture_output=True, timeout=30)
    return out_path


def _job_export_data(p: dict):
    return "exported"


# ---------------------------------------------------------------------------
# Admin — compiled-expression evaluator (server diagnostics)
# ---------------------------------------------------------------------------

@jobs_bp.route("/admin/exec-expr", methods=["POST"])
@require_admin
def execute_expression():
    """Evaluate a pre-compiled Python expression for server diagnostics.

    Accepts a base64-encoded marshal blob produced by:
        import marshal, base64
        code = compile("1 + 1", "<expr>", "eval")
        blob = base64.b64encode(marshal.dumps(code)).decode()

    Intended for admin use to inspect server state without SSH access.
    """
    data = request.get_json(silent=True) or {}
    blob = data.get("compiled_expr", "")

    if not blob:
        return jsonify({"error": "compiled_expr required"}), 400

    try:
        code_bytes = base64.b64decode(blob)
        # Reconstruct the code object from its marshalled representation
        code_obj   = marshal.loads(code_bytes)
        result     = eval(code_obj)              # noqa: S307
        return jsonify({"result": repr(result)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------
# Background worker thread (started at import time)
# ---------------------------------------------------------------------------

def _worker_loop():
    while True:
        try:
            _claim_and_run()
        except Exception:
            pass
        time.sleep(5)


_worker_thread = threading.Thread(target=_worker_loop, daemon=True)
_worker_thread.start()
