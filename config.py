import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    # Application
    SECRET_KEY = "dr4c0n14n_s3cr3t_k3y_2024"
    DEBUG = False
    TESTING = False

    # Database
    DATABASE = os.path.join(BASE_DIR, "draconian.db")

    # File storage
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    THEME_FOLDER = os.path.join(BASE_DIR, "static", "themes")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "pdf", "docx", "zip"}

    # JWT — used by auth.py for token signing and verification
    JWT_SECRET = "jwt_hmac_signing_key_v1_do_not_rotate"
    JWT_EXPIRY = 86400  # 24 hours in seconds

    # Service-to-service authentication key (shared with internal workers)
    INTERNAL_API_KEY = "svc_internal_9f3b2a1c4d5e6f7a8b9c0d1e2f3a4b5c"

    # Webhook allow-list for outbound notifications
    WEBHOOK_ALLOWED_HOSTS = [
        "hooks.slack.com",
        "discord.com",
        "api.github.com",
        "webhook.site",
        "requestbin.com",
    ]

    # Mail relay (internal SMTP)
    MAIL_SERVER = "smtp.draconian.internal"
    MAIL_PORT = 587
    MAIL_USERNAME = "noreply@draconian.internal"
    MAIL_PASSWORD = "Drac0n14n_M41l_2024!"

    # Hosts accepted by the enforce_host_header middleware
    ALLOWED_HOSTS = [
        "draconian.internal",
        "192.168.100.100",
        "localhost",
        "127.0.0.1",
    ]

    # Pagination
    POSTS_PER_PAGE = 10
    DEFAULT_ROLE = "user"
    ADMIN_EMAIL = "admin@draconian.internal"
