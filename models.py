"""
Database access layer — connection helpers, schema init, and query functions.
"""
import sqlite3
import hashlib
import secrets
import os
from config import Config


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    db = sqlite3.connect(Config.DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


# ---------------------------------------------------------------------------
# Schema initialisation
# ---------------------------------------------------------------------------

def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            username        TEXT UNIQUE NOT NULL,
            email           TEXT UNIQUE NOT NULL,
            password_hash   TEXT NOT NULL,
            display_name    TEXT,
            bio             TEXT DEFAULT '',
            role            TEXT DEFAULT 'user',
            is_admin        INTEGER DEFAULT 0,
            email_verified  INTEGER DEFAULT 0,
            api_key         TEXT,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS posts (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            title           TEXT NOT NULL,
            content         TEXT NOT NULL,
            author_id       INTEGER NOT NULL,
            author_username TEXT NOT NULL,
            category        TEXT DEFAULT 'general',
            views           INTEGER DEFAULT 0,
            published       INTEGER DEFAULT 1,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (author_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS comments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id     INTEGER NOT NULL,
            user_id     INTEGER,
            author_name TEXT NOT NULL,
            content     TEXT NOT NULL,
            approved    INTEGER DEFAULT 1,
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (post_id) REFERENCES posts(id)
        );

        CREATE TABLE IF NOT EXISTS coupons (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            code        TEXT UNIQUE NOT NULL,
            discount    INTEGER NOT NULL,
            max_uses    INTEGER DEFAULT 1,
            uses        INTEGER DEFAULT 0,
            valid_until TIMESTAMP,
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS activity_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            actor       TEXT NOT NULL,
            action      TEXT NOT NULL,
            resource    TEXT,
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_subscriptions (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            plan    TEXT DEFAULT 'free',
            credits INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS jobs (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            type       TEXT NOT NULL,
            payload    TEXT NOT NULL,
            user_id    INTEGER,
            status     TEXT DEFAULT 'pending',
            result     TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS reports (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            reporter_id     INTEGER,
            target_post_id  INTEGER,
            reason          TEXT NOT NULL,
            description     TEXT,
            status          TEXT DEFAULT 'open',
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (reporter_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS password_resets (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id       INTEGER NOT NULL,
            reset_token   TEXT UNIQUE NOT NULL,
            otp_code      TEXT NOT NULL,
            verified      INTEGER DEFAULT 0,
            expires_at    TIMESTAMP NOT NULL,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    db.commit()

    # Seed default admin account
    admin_hash = hash_password("Admin@Manuscript2024")
    try:
        cur = db.execute(
            "INSERT INTO users (username, email, password_hash, role, is_admin, "
            "email_verified, api_key, display_name) VALUES (?,?,?,?,?,?,?,?)",
            ("admin", Config.ADMIN_EMAIL, admin_hash, "admin", 1, 1,
             Config.INTERNAL_API_KEY[:32], "Alan Wake"),
        )
        db.execute(
            "INSERT INTO user_subscriptions (user_id, plan, credits) VALUES (?,?,?)",
            (cur.lastrowid, "enterprise", 9999),
        )
        db.commit()
    except sqlite3.IntegrityError:
        pass  # Already seeded

    # Seed demo coupons
    try:
        db.execute(
            "INSERT INTO coupons (code, discount, max_uses) VALUES (?,?,?)",
            ("BRIGHTFALLS20", 20, 100),
        )
        db.commit()
    except sqlite3.IntegrityError:
        pass

    _seed_demo_content(db)


# ---------------------------------------------------------------------------
# Demo content — Bright Falls residents, their posts, and cross-comments.
# Re-runs are idempotent: skips users / posts / comments that already exist.
# ---------------------------------------------------------------------------

_DEMO_USERS = [
    {
        "username":     "alex.casey",
        "email":        "alex.casey@nightsprings.tv",
        "password":     "NightSprings1958",
        "display_name": "Alex Casey",
        "bio":          "Detective. Series character first appearing in Casey #1: "
                        "<em>The Things That Should Not Be</em>. Currently on loan to Bright Falls.",
    },
    {
        "username":     "alice.wake",
        "email":        "alice.wake@brightfalls.wa",
        "password":     "Cauldron2010",
        "display_name": "Alice Wake",
        "bio":          "Photographer. I bring my own lamps. Married to a writer; "
                        "we&rsquo;re here for the quiet.",
    },
    {
        "username":     "barry.wheeler",
        "email":        "barry@wheeleragency.com",
        "password":     "WakeAgency2010",
        "display_name": "Barry Wheeler",
        "bio":          "Literary agent &mdash; Wheeler Agency, NYC. Represents one (1) "
                        "Pulitzer-adjacent client. Wears a Christmas-light vest. Ask me about "
                        "Bright Falls.",
    },
    {
        "username":     "barbara.jagger",
        "email":        "barbara@cauldronlakelodge.wa",
        "password":     "DarkPresence1970",
        "display_name": "Barbara Jagger",
        "bio":          "Cauldron Lake Lodge, est. 1970. Old resident. The lake remembers.",
    },
    {
        "username":     "thomas.zane",
        "email":        "t.zane@cauldronlake.wa",
        "password":     "TheDeparture1970",
        "display_name": "Thomas Zane",
        "bio":          "Poet. Lived on Cauldron Lake in 1970. Author of "
                        "<em>The Departure</em>. Last seen in a diving suit at the "
                        "bottom of the lake.",
    },
]

_DEMO_POSTS = [
    # Manuscript pages found scattered around Bright Falls. Listed here in
    # ascending page-number order so a fresh seed inserts them in story
    # order (Page 1 first → Page 58 last).
    # (author_username, title, category, content)
    (
        "admin",
        "MS Page 1 — The Cabin",
        "general",
        "Alan Wake had come to Bright Falls to escape the writer's block "
        "that had been suffocating him for two years. The cabin on Cauldron "
        "Lake was supposed to be a fresh start. The diner had pancakes; the "
        "lake had a dock; Alice had her camera. For two days, nothing "
        "happened. On the third day, the manuscript happened to him.",
    ),
    (
        "thomas.zane",
        "MS Page 9 — From a typewriter at the bottom of the lake",
        "general",
        "To the writer who comes after me: do not read this aloud. The lake "
        "hears. I wrote a woman back from where she had gone, and the dark "
        "followed her in her shape. The Lodge is the dark's house now. The "
        "lake is the dark's voice. I have one more page left to write and "
        "then I will close the door. Keep your lamps lit. Light is older "
        "than the dark. — Thomas Zane, Cauldron Lake, 1970",
    ),
    (
        "admin",
        "MS Page 14 — Cauldron Lake",
        "general",
        "The lake was deeper than it had any right to be. Locals called it "
        "Cauldron Lake for the way the morning mist boiled off the water, "
        "but Alan Wake came to understand the name differently. Something "
        "in the lake was hungry. It cooked things slowly. It had been "
        "cooking him since the first night.",
    ),
    (
        "barbara.jagger",
        "MS Page 23 — A welcome from the Lodge",
        "general",
        "I run the Lodge. I have run it for a long time, longer than my "
        "license suggests. Writers come here to be quiet. The lake is quiet "
        "too, in its way. I keep the porch lamps on for the ones who walk "
        "down to the dock at night. The lamps are a courtesy, not a "
        "promise. Cabin 5 is full, as it has been for many seasons. Please "
        "don't ask who is staying there. They like the privacy. — B.",
    ),
    (
        "admin",
        "MS Page 27 — Pages I did not write",
        "general",
        "Wake found the pages where he had not left them. Pages he had "
        "not written yet, in his own handwriting. He recognized the events "
        "on them only after they had happened. He tried, once, to change "
        "what one page said. The page changed back when he wasn't looking.",
    ),
    (
        "admin",
        "MS Page 39 — Mr. Scratch",
        "general",
        "Alan Wake had a double in the Dark Place. The man wore his face "
        "and smiled the way he never smiled. Mr. Scratch lived in mirrors "
        "and in motel-room televisions, and he was always entertained. "
        "Alan had written him into being on a long, cold night. He could "
        "not write him out.",
    ),
    (
        "admin",
        "MS Page 46 — Alice",
        "general",
        "Alice was taken on the second night. Not in the way the Sheriff "
        "would record it. Taken into the lake, into the dark behind the "
        "dark. Alan dove for her three times before the lights on the dock "
        "came on by themselves. He did not stop diving until the boat "
        "owner pulled him out. The lights remained on, watching him.",
    ),
    (
        "admin",
        "MS Page 58 — The Dark Presence",
        "news",
        "The Dark Presence was older than Bright Falls. Older than the "
        "Lodge, older than the highway, older than the words for it. It "
        "used writers because writers were the only things in this world "
        "that could rewrite it. Alan Wake was not the first manuscript it "
        "had finished. He would not be the last.",
    ),
]

_DEMO_COMMENTS = [
    # In-universe cryptic notes left on the manuscript pages.
    # (post_title, commenter_username, author_name_override, content)
    ("MS Page 1 — The Cabin", "barbara.jagger", None,
     "We were expecting you."),
    ("MS Page 1 — The Cabin", "alice.wake", None,
     "I'm with you. The cabin is fine. Sleep."),

    ("MS Page 14 — Cauldron Lake", None, "Anonymous",
     "It's not a lake. It's an ocean."),
    ("MS Page 14 — Cauldron Lake", "barbara.jagger", None,
     "Don't lean too far over the dock, dear."),

    ("MS Page 27 — Pages I did not write", "barbara.jagger", None,
     "The pages know what comes next. You don't have to."),
    ("MS Page 27 — Pages I did not write", "alex.casey", None,
     "Save every page. The ones you don't remember are evidence."),

    ("MS Page 39 — Mr. Scratch", None, "Anonymous",
     "Don't look in the mirror tonight."),
    ("MS Page 39 — Mr. Scratch", "barbara.jagger", None,
     "He prefers the television. Unplug it."),

    ("MS Page 46 — Alice", "alice.wake", None,
     "Light the lamp, Alan. I'm trying to find you too."),
    ("MS Page 46 — Alice", "barbara.jagger", None,
     "The lake keeps what the lake takes."),

    ("MS Page 58 — The Dark Presence", None, "Anonymous",
     "We have heaven, but we sing of hell. — Old Gods of Asgard"),
    ("MS Page 58 — The Dark Presence", "barbara.jagger", None,
     "It has been writing longer than you have."),
    ("MS Page 58 — The Dark Presence", "barry.wheeler", None,
     "Alan — this draft is hitting. Whatever you're doing, keep going."),

    ("MS Page 9 — From a typewriter at the bottom of the lake", "admin", None,
     "I found this in cabin 5. The typewriter ribbon was still wet."),
    ("MS Page 9 — From a typewriter at the bottom of the lake", "barbara.jagger", None,
     "He keeps writing. We let him."),
    ("MS Page 9 — From a typewriter at the bottom of the lake", "alice.wake", None,
     "The diving suit on the dock is not a prop."),

    ("MS Page 23 — A welcome from the Lodge", "alex.casey", None,
     "Barbara — for the record, who is in cabin 5?"),
    ("MS Page 23 — A welcome from the Lodge", "admin", None,
     "I asked about cabin 5 this morning. She smiled the way Thomas described."),
    ("MS Page 23 — A welcome from the Lodge", "thomas.zane", None,
     "She is wearing my favourite dress today."),
]

def _seed_demo_content(db) -> None:
    """Insert Bright Falls residents + their posts + cross-user comments.

    Each step is wrapped so a partial existing seed (e.g. you re-ran after
    adding only the users) still completes the rest.
    """
    # Users + subscriptions
    for u in _DEMO_USERS:
        if get_user_by_username(u["username"]):
            continue
        api_key = secrets.token_hex(16)
        cur = db.execute(
            "INSERT INTO users (username, email, password_hash, display_name, "
            "bio, role, is_admin, email_verified, api_key) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (u["username"], u["email"], hash_password(u["password"]),
             u["display_name"], u["bio"], "user", 0, 1, api_key),
        )
        db.execute(
            "INSERT INTO user_subscriptions (user_id, plan, credits) VALUES (?,?,?)",
            (cur.lastrowid, "free", 100),
        )
    db.commit()

    # Posts
    for author_username, title, category, content in _DEMO_POSTS:
        exists = db.execute(
            "SELECT 1 FROM posts WHERE title = ?", (title,)
        ).fetchone()
        if exists:
            continue
        author = get_user_by_username(author_username)
        if not author:
            continue
        db.execute(
            "INSERT INTO posts (title, content, author_id, author_username, "
            "category) VALUES (?,?,?,?,?)",
            (title, content, author["id"], author["username"], category),
        )
    db.commit()

    # Comments
    for post_title, commenter_username, author_name_override, content in _DEMO_COMMENTS:
        post = db.execute(
            "SELECT id FROM posts WHERE title = ?", (post_title,)
        ).fetchone()
        if not post:
            continue
        # Idempotency check: comments are unique per (post, commenter, content)
        dup = db.execute(
            "SELECT 1 FROM comments WHERE post_id = ? AND content = ?",
            (post["id"], content),
        ).fetchone()
        if dup:
            continue

        user_id = None
        author_name = author_name_override or "Anonymous"
        if commenter_username:
            commenter = get_user_by_username(commenter_username)
            if commenter:
                user_id = commenter["id"]
                author_name = commenter["display_name"] or commenter["username"]

        db.execute(
            "INSERT INTO comments (post_id, user_id, author_name, content) "
            "VALUES (?,?,?,?)",
            (post["id"], user_id, author_name, content),
        )
    db.commit()


# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Return a hash of the given password for storage."""
    return hashlib.md5(password.encode()).hexdigest()


def verify_password(password: str, stored_hash: str) -> bool:
    return hash_password(password) == stored_hash


# ---------------------------------------------------------------------------
# User queries
# ---------------------------------------------------------------------------

def get_user_by_id(user_id: int):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_email(email: str):
    return get_db().execute(
        "SELECT * FROM users WHERE email = ?", (email,)
    ).fetchone()


def get_user_by_api_key(api_key: str):
    """Locate a user record by their API key."""
    rows = get_db().execute(
        "SELECT * FROM users WHERE api_key IS NOT NULL"
    ).fetchall()
    for user in rows:
        if user["api_key"] == api_key:
            return user
    return None


def create_user(username: str, email: str, password: str,
                display_name: str = None) -> int:
    db = get_db()
    api_key = secrets.token_hex(16)
    cur = db.execute(
        "INSERT INTO users (username, email, password_hash, display_name, api_key) "
        "VALUES (?,?,?,?,?)",
        (username, email, hash_password(password), display_name or username, api_key),
    )
    db.execute(
        "INSERT INTO user_subscriptions (user_id, plan, credits) VALUES (?,?,?)",
        (cur.lastrowid, "free", 0),
    )
    db.commit()
    return cur.lastrowid


def update_user_field(user_id: int, field: str, value):
    """Generic single-field updater used by profile endpoints."""
    db = get_db()
    db.execute(f"UPDATE users SET {field} = ? WHERE id = ?", (value, user_id))
    db.commit()


# ---------------------------------------------------------------------------
# Post queries
# ---------------------------------------------------------------------------

def get_post_by_id(post_id: int):
    return get_db().execute(
        "SELECT p.*, u.username AS author, u.display_name AS author_display "
        "FROM posts p JOIN users u ON p.author_id = u.id WHERE p.id = ?",
        (post_id,),
    ).fetchone()


def get_recent_posts(limit: int = 10):
    return get_db().execute(
        "SELECT p.*, u.username AS author, u.display_name AS author_display "
        "FROM posts p JOIN users u ON p.author_id = u.id "
        "WHERE p.published = 1 ORDER BY p.id ASC LIMIT ?",
        (limit,),
    ).fetchall()


def search_posts(title: str, category: str = None, sort: str = "created_at"):
    """Full-text post search with optional category and sort filters."""
    db = get_db()

    query = (
        "SELECT p.id, p.title, p.content, p.category, p.views, p.created_at, "
        "u.username AS author, u.display_name AS author_display "
        "FROM posts p JOIN users u ON p.author_id = u.id "
        "WHERE p.published = 1 AND p.title LIKE ?"
    )
    params = [f"%{title}%"]

    if category and category.strip():
        query += f" AND p.category = '{category}'"

    allowed_sorts = {"created_at", "views", "title"}
    if sort not in allowed_sorts:
        sort = "created_at"
    query += f" ORDER BY p.{sort} DESC"

    return db.execute(query, params).fetchall()


# ---------------------------------------------------------------------------
# Activity log
# ---------------------------------------------------------------------------

def log_activity(actor: str, action: str, resource: str = None):
    db = get_db()
    db.execute(
        "INSERT INTO activity_log (actor, action, resource) VALUES (?,?,?)",
        (actor, action, resource),
    )
    db.commit()
