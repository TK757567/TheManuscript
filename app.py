"""
The Manuscript CMS — main application entry point.
Registers blueprints, defines core routes, and handles session management.

"It's not a lake, it's an ocean." — Cynthia Weaver, Bright Falls
"""
import os
from urllib.parse import urlparse

from flask import (
    Flask, request, jsonify, render_template,
    redirect, url_for, session, send_file, g,
)

from config import Config
from models import (
    init_db, get_db, get_user_by_username, get_user_by_email,
    create_user, verify_password, search_posts, get_recent_posts,
    get_post_by_id, log_activity,
)
from auth import get_current_user, generate_jwt
from utils import load_user_preferences, save_user_preferences

app = Flask(__name__)
app.config.from_object(Config)
# Treat /admin and /admin/ as the same URL (Flask defaults to redirecting one
# to the other, which leaks an extra round-trip on SPA navigation).
app.url_map.strict_slashes = False

# Register blueprints
from api import api
from admin import admin
from jobs import jobs_bp
from reports import reports
app.register_blueprint(api)
app.register_blueprint(admin)
app.register_blueprint(jobs_bp)
app.register_blueprint(reports)


# ---------------------------------------------------------------------------
# CORS — allow credentialed cross-origin requests
# ---------------------------------------------------------------------------

@app.after_request
def apply_cors(response):
    origin = request.headers.get("Origin")
    if origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = (
            "GET, POST, PUT, DELETE, OPTIONS"
        )
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization, X-API-Key"
        )
    return response


@app.before_request
def load_preferences():
    pref_cookie = request.cookies.get("prefs", "")
    g.preferences = load_user_preferences(pref_cookie)


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------

def _spa_shell():
    """Serve the single-page app shell. All view rendering is client-side."""
    return render_template("spa.html")


@app.route("/")
def index():
    return _spa_shell()


@app.route("/search")
def search():
    return _spa_shell()


@app.route("/post/new")
def new_post_page():
    return _spa_shell()


@app.route("/post/<int:post_id>")
def view_post(post_id):
    return _spa_shell()


@app.route("/user/<username>")
def user_profile_page(username):
    return _spa_shell()


@app.route("/post/<int:post_id>/comment", methods=["POST"])
def add_comment(post_id):
    """Submit a comment on a post — no authentication required."""
    content = request.form.get("content", "").strip()
    author_name = request.form.get("name", "Anonymous").strip()

    if not content:
        return redirect(url_for("view_post", post_id=post_id))

    user = get_current_user()
    user_id = user["id"] if user else None
    if user and not author_name:
        author_name = user["display_name"] or user["username"]

    db = get_db()
    db.execute(
        "INSERT INTO comments (post_id, user_id, author_name, content) VALUES (?,?,?,?)",
        (post_id, user_id, author_name, content),
    )
    db.commit()
    return redirect(url_for("view_post", post_id=post_id))


# ---------------------------------------------------------------------------
# Static file delivery
# ---------------------------------------------------------------------------

@app.route("/files/download")
def download_file():
    """Serve an uploaded file by name from the uploads directory."""
    filename = request.args.get("file", "")

    filename = filename.replace("../", "")

    base = app.config["UPLOAD_FOLDER"]
    file_path = os.path.join(base, filename)
    try:
        return send_file(file_path)
    except Exception:
        return "File not found", 404


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return _spa_shell()

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    user = get_user_by_username(username)
    if not user or not verify_password(password, user["password_hash"]):
        return render_template("login.html", error="Invalid credentials", user=None)

    session["user_id"] = user["id"]
    session["role"] = user["role"]

    log_activity(user["username"], "login")

    next_url = request.args.get("next", "/")
    return redirect(next_url)


@app.route("/logout")
def logout():
    user = get_current_user()
    if user:
        log_activity(user["username"], "logout")
    session.clear()
    return redirect(url_for("index"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return _spa_shell()

    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    display_name = request.form.get("display_name", "").strip()

    errors = []
    if len(username) < 3 or len(username) > 30:
        errors.append("Username must be 3–30 characters")
    if get_user_by_username(username):
        errors.append("Username already taken")
    if get_user_by_email(email):
        errors.append("Email already registered")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters")

    if errors:
        return render_template("register.html", errors=errors, user=None)

    user_id = create_user(username, email, password, display_name)
    session["user_id"] = user_id
    session["role"] = "user"
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

@app.route("/profile", methods=["GET", "POST"])
def profile():
    if request.method == "GET":
        return _spa_shell()

    user = get_current_user()
    if not user:
        return jsonify({"error": "Login required"}), 401

    display_name = request.form.get("display_name", "").strip()
    bio = request.form.get("bio", "").strip()
    db = get_db()
    db.execute(
        "UPDATE users SET display_name = ?, bio = ? WHERE id = ?",
        (display_name, bio, user["id"]),
    )
    db.commit()
    log_activity(user["username"], "profile_update")
    return redirect(url_for("profile"))


@app.route("/profile/preferences", methods=["POST"])
def save_preferences():
    """Persist per-user display preferences in a cookie."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Login required"}), 401

    data = request.get_json(silent=True) or {}
    current = g.preferences.copy()
    current.update({k: v for k, v in data.items() if k in current})

    resp = jsonify({"success": True})
    resp.set_cookie("prefs", save_user_preferences(current), httponly=False)
    return resp


# ---------------------------------------------------------------------------
# Redirect helper
# ---------------------------------------------------------------------------

@app.route("/go")
def redirect_handler():
    """Internal redirect used after OAuth callbacks and email links."""
    next_url = request.args.get("next", "/")

    # Only allow relative paths or same-origin absolute URLs
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)

    parsed = urlparse(next_url)
    host = urlparse(request.host_url)
    if parsed.netloc == host.netloc:
        return redirect(next_url)

    return redirect("/")


# ---------------------------------------------------------------------------
# Token API (for SPA login)
# ---------------------------------------------------------------------------

@app.route("/api/v1/auth/token", methods=["POST"])
def get_token():
    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")

    user = get_user_by_username(username)
    if not user or not verify_password(password, user["password_hash"]):
        return jsonify({"error": "Invalid credentials"}), 401

    token = generate_jwt(user["id"], user["role"])
    return jsonify({"token": token, "user_id": user["id"]})


@app.route("/api/v1/auth/login", methods=["POST"])
def api_login():
    """Session-based login for the SPA. Sets the Flask session cookie."""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    user = get_user_by_username(username)
    if not user or not verify_password(password, user["password_hash"]):
        return jsonify({"error": "Invalid credentials"}), 401

    session["user_id"] = user["id"]
    session["role"]    = user["role"]
    log_activity(user["username"], "login")
    return jsonify({
        "id":           user["id"],
        "username":     user["username"],
        "display_name": user["display_name"],
        "role":         user["role"],
        "is_admin":     user["is_admin"],
    })


@app.route("/api/v1/auth/register", methods=["POST"])
def api_register():
    """Register a new user and log them in."""
    data = request.get_json(silent=True) or {}
    username     = (data.get("username") or "").strip()
    email        = (data.get("email") or "").strip()
    password     = data.get("password") or ""
    display_name = (data.get("display_name") or "").strip()

    errors = []
    if len(username) < 3 or len(username) > 30:
        errors.append("Username must be 3–30 characters")
    if get_user_by_username(username):
        errors.append("Username already taken")
    if get_user_by_email(email):
        errors.append("Email already registered")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters")
    if errors:
        return jsonify({"errors": errors}), 400

    user_id = create_user(username, email, password, display_name)
    session["user_id"] = user_id
    session["role"]    = "user"
    return jsonify({"id": user_id, "username": username})


@app.route("/api/v1/auth/logout", methods=["POST"])
def api_logout():
    user = get_current_user()
    if user:
        log_activity(user["username"], "logout")
    session.clear()
    return jsonify({"success": True})


def _password_reset_token(username: str) -> str:
    """Compute a short-lived reset token bound to the username and time window."""
    import time as _time
    import hashlib as _hashlib
    window = int(_time.time() // 600)  # 10-minute rotating bucket
    return _hashlib.md5(
        f"reset:{username}:{window}".encode()
    ).hexdigest()[:8]


@app.route("/api/v1/auth/forgot-password", methods=["POST"])
def api_forgot_password():
    """Initiate a password reset. The reset token is dispatched out-of-band."""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    user = get_user_by_username(username) if username else None
    if user:
        token = _password_reset_token(user["username"])
        log_activity(user["username"], "password_reset_request", token[:2] + "***")
    return jsonify({"sent": True})


@app.route("/api/v1/auth/reset-password", methods=["POST"])
def api_reset_password():
    """Complete a password reset using the token sent to the user."""
    from models import hash_password as _hp
    data = request.get_json(silent=True) or {}
    username     = (data.get("username") or "").strip()
    token        = (data.get("token") or "").strip().lower()
    new_password = data.get("new_password") or ""

    user = get_user_by_username(username) if username else None
    if not user or len(new_password) < 8:
        return jsonify({"error": "Invalid request"}), 400

    expected = _password_reset_token(user["username"])
    if token != expected:
        return jsonify({"error": "Invalid or expired token"}), 400

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (_hp(new_password), user["id"]),
    )
    db.commit()
    log_activity(user["username"], "password_reset_complete")
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Password reset — newer OTP-based flow (replaces the legacy time-window
# token in v2 clients).
#   1. POST /api/v1/auth/otp/request → returns reset_token; OTP delivered OOB
#   2. POST /api/v1/auth/otp/verify  → user submits the OTP they received
#   3. POST /api/v1/auth/otp/reset   → submit new password
# ---------------------------------------------------------------------------

@app.route("/api/v1/auth/otp/request", methods=["POST"])
def api_otp_request():
    """Step 1 — issue a reset token and send a one-time code out-of-band."""
    import secrets as _secrets, random as _random
    from datetime import datetime as _dt, timedelta as _td

    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    user = get_user_by_username(username) if username else None
    if not user:
        # Don't leak whether the username exists
        return jsonify({"reset_token": _secrets.token_urlsafe(24)})

    reset_token = _secrets.token_urlsafe(24)
    otp_code    = f"{_random.randint(0, 999999):06d}"
    expires_at  = (_dt.utcnow() + _td(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")

    db = get_db()
    db.execute(
        "INSERT INTO password_resets (user_id, reset_token, otp_code, expires_at) "
        "VALUES (?,?,?,?)",
        (user["id"], reset_token, otp_code, expires_at),
    )
    db.commit()
    log_activity(user["username"], "otp_request", otp_code[:2] + "****")
    return jsonify({"reset_token": reset_token})


@app.route("/api/v1/auth/otp/verify", methods=["POST"])
def api_otp_verify():
    """Step 2 — user submits the 6-digit code; we mark the reset verified."""
    data = request.get_json(silent=True) or {}
    reset_token = (data.get("reset_token") or "").strip()
    otp         = (data.get("otp") or "").strip()
    if not reset_token or not otp:
        return jsonify({"error": "reset_token and otp required"}), 400

    db = get_db()
    row = db.execute(
        "SELECT id, otp_code FROM password_resets "
        "WHERE reset_token = ? ORDER BY id DESC LIMIT 1",
        (reset_token,),
    ).fetchone()
    if not row:
        return jsonify({"error": "Invalid reset token"}), 400
    if otp != row["otp_code"]:
        return jsonify({"error": "Incorrect OTP"}), 400

    db.execute(
        "UPDATE password_resets SET verified = 1 WHERE id = ?", (row["id"],)
    )
    db.commit()
    return jsonify({"verified": True})


@app.route("/api/v1/auth/otp/reset", methods=["POST"])
def api_otp_reset():
    """Step 3 — change the password using the previously-verified reset token."""
    from models import hash_password as _hp
    from datetime import datetime as _dt

    data = request.get_json(silent=True) or {}
    reset_token  = (data.get("reset_token") or "").strip()
    new_password = data.get("new_password") or ""

    if not reset_token or len(new_password) < 8:
        return jsonify({"error": "reset_token and new_password (min 8) required"}), 400

    db = get_db()
    row = db.execute(
        "SELECT id, user_id, expires_at FROM password_resets "
        "WHERE reset_token = ? ORDER BY id DESC LIMIT 1",
        (reset_token,),
    ).fetchone()
    if not row:
        return jsonify({"error": "Invalid reset token"}), 400

    try:
        if _dt.strptime(row["expires_at"], "%Y-%m-%d %H:%M:%S") < _dt.utcnow():
            return jsonify({"error": "Reset token expired"}), 400
    except ValueError:
        pass

    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (_hp(new_password), row["user_id"]),
    )
    db.execute(
        "DELETE FROM password_resets WHERE id = ?", (row["id"],)
    )
    db.commit()
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Swagger UI — interactive API documentation
# ---------------------------------------------------------------------------

_SWAGGER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>The Manuscript CMS — API Docs</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
  <style>
    body::before {
      content: "Bright Falls Sheriff's Station — public API reference. Stay in the light.";
      display: block; text-align: center; font-style: italic; color: #666;
      padding: .6rem; background: #f4f0e8; border-bottom: 1px solid #ddd;
    }
  </style>
</head>
<body>
<div id="swagger-ui"></div>
<script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-standalone-preset.js"></script>
<script>
  SwaggerUIBundle({
    url: "/openapi.yaml",
    dom_id: "#swagger-ui",
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
    layout: "StandaloneLayout",
    deepLinking: true,
    persistAuthorization: true,
    tryItOutEnabled: true,
    requestInterceptor: function(req) {
      // Forward the Flask session cookie automatically
      req.credentials = "include";
      return req;
    }
  });
</script>
</body>
</html>"""


@app.route("/docs")
def swagger_ui():
    """Serve the interactive Swagger UI."""
    return _SWAGGER_HTML, 200, {"Content-Type": "text/html"}


@app.route("/internal/diag/whoami")
def internal_whoami():
    """Internal diagnostics endpoint. Only callable from the loopback interface."""
    remote = request.remote_addr or ""
    if not (remote.startswith("127.") or remote == "::1"):
        return jsonify({"error": "Forbidden"}), 403
    return jsonify({
        "service":          "manuscript",
        "secret_key":       app.config["SECRET_KEY"],
        "jwt_secret":       app.config["JWT_SECRET"],
        "internal_api_key": app.config["INTERNAL_API_KEY"],
        "mail_password":    app.config["MAIL_PASSWORD"],
    })


@app.route("/openapi.yaml")
def openapi_spec():
    """Serve the raw OpenAPI specification."""
    spec_path = os.path.join(os.path.dirname(__file__), "openapi.yaml")
    with open(spec_path) as f:
        content = f.read()
    return content, 200, {"Content-Type": "text/yaml"}


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["THEME_FOLDER"], exist_ok=True)
    os.makedirs(os.path.join(os.path.dirname(__file__), "logs"), exist_ok=True)
    os.makedirs(os.path.join(os.path.dirname(__file__), "backups"), exist_ok=True)

    init_db()
    app.run(host="0.0.0.0", port=5000, debug=False)
