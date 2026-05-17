"""
Draconian CMS — main application entry point.
Registers blueprints, defines core routes, and handles session management.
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


_ALLOWED_HOSTS = {h.lower() for h in app.config.get("ALLOWED_HOSTS", ["draconian.internal"])}

@app.before_request
def enforce_host_header():
    """Reject requests whose Host header is not in the allowed-hosts list."""
    if request.path in ("/docs", "/openapi.yaml"):
        return
    host = request.host.lower().split(":")[0]
    if host not in _ALLOWED_HOSTS:
        return (
            jsonify({"error": "Invalid Host header.", "allowed": list(_ALLOWED_HOSTS)}),
            421,
        )


@app.before_request
def load_preferences():
    pref_cookie = request.cookies.get("prefs", "")
    g.preferences = load_user_preferences(pref_cookie)


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    posts = get_recent_posts(limit=app.config["POSTS_PER_PAGE"])
    user = get_current_user()
    return render_template("index.html", posts=posts, user=user,
                           prefs=g.preferences)


@app.route("/search")
def search():
    query = request.args.get("q", "")
    category = request.args.get("category", "")
    sort = request.args.get("sort", "created_at")
    posts = search_posts(query, category or None, sort) if query else []
    user = get_current_user()
    return render_template("search.html", query=query, posts=posts, user=user)


@app.route("/post/<int:post_id>")
def view_post(post_id):
    post = get_post_by_id(post_id)
    if not post:
        return render_template("404.html"), 404

    db = get_db()
    db.execute("UPDATE posts SET views = views + 1 WHERE id = ?", (post_id,))
    db.commit()
    comments = db.execute(
        "SELECT * FROM comments WHERE post_id = ? AND approved = 1 ORDER BY created_at",
        (post_id,),
    ).fetchall()
    user = get_current_user()
    return render_template("post.html", post=post, comments=comments, user=user)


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

    # Strip traversal sequences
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
        return render_template("login.html", user=None)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    user = get_user_by_username(username)
    if not user or not verify_password(password, user["password_hash"]):
        return render_template("login.html", error="Invalid credentials", user=None)

    # Establish session — preserves any pre-login session data intact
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
        return render_template("register.html", user=None)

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
    user = get_current_user()
    if not user:
        return redirect(url_for("login", next="/profile"))

    if request.method == "POST":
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

    prefs = g.preferences
    return render_template("profile.html", user=user, prefs=prefs)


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


# ---------------------------------------------------------------------------
# Swagger UI — interactive API documentation
# ---------------------------------------------------------------------------

_SWAGGER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Draconian CMS — API Docs</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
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
