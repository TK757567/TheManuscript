import os

# "A writer uses his imagination to create something new.
#  But a horror writer creates the lake — and the lake is hungry."
#                                              — Thomas Zane, The Departure
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    # Application
    SECRET_KEY = "m4nuscr1pt_s3cr3t_k3y_2024"  # Mr. Scratch says hi
    DEBUG = False
    TESTING = False

    # Database
    DATABASE = os.path.join(BASE_DIR, "manuscript.db")

    # File storage
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    THEME_FOLDER = os.path.join(BASE_DIR, "static", "themes")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "pdf", "docx", "zip"}

    # JWT — used by auth.py for token signing and verification
    JWT_SECRET = "jwt_hmac_signing_key_v1_do_not_rotate"  # balance slays the demon
    JWT_EXPIRY = 86400  # 24 hours in seconds — one full night in Bright Falls

    # Service-to-service authentication key (shared with internal workers)
    INTERNAL_API_KEY = "svc_internal_9f3b2a1c4d5e6f7a8b9c0d1e2f3a4b5c"

    # Webhook allow-list for outbound notifications
    WEBHOOK_ALLOWED_HOSTS = [
        "hooks.slack.com",
        "discord.com",
        "api.github.com",
        "webhook.site",
        "requestbin.com",
        "kbf-am640.brightfalls.wa",       # Pat Maine, Night Springs affiliate
        "oh-deer-diner.brightfalls.wa",   # Rose Marigold — order at the counter
    ]

    # Mail relay (internal SMTP) — routed through the Old Gods of Asgard
    MAIL_SERVER = "smtp.manuscript.internal"
    MAIL_PORT = 587
    MAIL_USERNAME = "noreply@manuscript.internal"
    MAIL_PASSWORD = "M4nuscr1pt_M41l_2024!"
    MAIL_FROM_NAME = "The Anderson Brothers"   # Tor & Odin — the Old Gods of Asgard

    # Pagination
    POSTS_PER_PAGE = 10
    DEFAULT_ROLE = "user"
    ADMIN_EMAIL = "admin@manuscript.internal"
