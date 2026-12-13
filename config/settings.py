import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Where the settings file (.env), uploaded pictures and logs live. The
# installed system sets RUBIX_DATA_DIR (C:\ProgramData\Rubix System) so data
# stays apart from the program files; in development it is the project folder.
DATA_DIR = Path(os.environ.get("RUBIX_DATA_DIR") or BASE_DIR)

load_dotenv(DATA_DIR / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY", "django-insecure-change-me")
DEBUG = os.environ.get("DEBUG", "False") == "True"
# In DEBUG the server is reachable from other devices on the network by default;
# otherwise only localhost unless ALLOWED_HOSTS is set (comma separated).
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "*" if DEBUG else "127.0.0.1,localhost").split(",")
    if host.strip()
]

# Needed only when the site is served over HTTPS / a domain, e.g. https://pos.example.com
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts",
    "apps.dashboard",
    "apps.inventory",
    "apps.notifications",
    "apps.store",
    "apps.sales",
    "apps.accounting",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Must come before the two account middlewares below, which add messages.
    "django.contrib.messages.middleware.MessageMiddleware",
    # Other devices on the network see only the Shop, order pages and queue display.
    "apps.accounts.middleware.StaffDeviceMiddleware",
    "apps.accounts.middleware.SingleSessionMiddleware",
    "apps.accounts.middleware.ForcePasswordChangeMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Automatic daily backup, when switched on in Administration > Backup.
    "apps.store.middleware.AutoBackupMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.notifications.context_processors.notifications",
                "apps.store.context_processors.branding",
                "apps.accounts.context_processors.permissions",
                "apps.accounts.context_processors.system_version",
                "apps.inventory.context_processors.low_stock",
                "apps.sales.context_processors.credit_requests",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ.get("DB_NAME", "pos_system_db"),
        "USER": os.environ.get("DB_USER", "root"),
        "PASSWORD": os.environ.get("DB_PASSWORD", "admin"),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "3308"),
        "OPTIONS": {
            "charset": "utf8mb4",
        },
    }
}

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.EmailOrUsernameModelBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "Asia/Manila")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = DATA_DIR / "media"
# Database backups made from Administration > Backup.
BACKUP_DIR = Path(os.environ.get("BACKUP_DIR") or DATA_DIR / "backups")
# The installed system has no separate web server for files, so Django serves
# static files and uploads itself (see config/urls.py).
SERVE_FILES = os.environ.get("SERVE_FILES", "False") == "True"

# Installed system: errors go to <data>\logs\system.log.
if os.environ.get("RUBIX_DATA_DIR"):
    (DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)
    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
        "handlers": {
            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": str(DATA_DIR / "logs" / "system.log"),
                "maxBytes": 5 * 1024 * 1024,
                "backupCount": 5,
                "encoding": "utf-8",
                "formatter": "plain",
            },
        },
        "root": {"handlers": ["file"], "level": "WARNING"},
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:index"
LOGOUT_REDIRECT_URL = "accounts:login"

MESSAGE_TAGS = {
    10: "info",     # DEBUG
    20: "info",     # INFO
    25: "success",  # SUCCESS
    30: "warning",  # WARNING
    40: "danger",   # ERROR
}

SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# An account can only be logged in on one device at a time. A second login is refused
# while the first session was active within this many minutes; after that the account
# is considered abandoned (e.g. browser closed without logging out) and can log in again.
# Network access. Other devices (customers' phones, the queue TV) may open only
# these pages and pictures; the rest of the system opens only on this computer
# and on the staff devices in STAFF_DEVICE_IPS (comma separated, e.g.
# "192.168.1.21,192.168.1.22" or a range "192.168.1.0/28").
PUBLIC_PATH_PREFIXES = (
    "/shop/",                # Shop orders, order status and slips
    "/queue/",               # queue display board
    "/static/",              # styles, scripts, icons
    "/media/products/",      # product photos
    "/media/shop/",          # banners, brand and payment logos
    "/media/store/",         # store logo
    "/favicon.ico",
)
STAFF_DEVICE_IPS = [ip.strip() for ip in os.environ.get("STAFF_DEVICE_IPS", "").split(",") if ip.strip()]

SINGLE_LOGIN_IDLE_MINUTES = int(os.environ.get("SINGLE_LOGIN_IDLE_MINUTES", "10"))

# Cost Monitor: a product is flagged "low margin" when the margin on its latest
# batch, (selling price - unit cost) / selling price * 100, is below this.
LOW_MARGIN_PERCENT = float(os.environ.get("LOW_MARGIN_PERCENT", "10"))

# Secure cookies only work over HTTPS. Set USE_HTTPS=False in .env when running
# with DEBUG=False on a plain-HTTP local network, otherwise login will not stick.
USE_HTTPS = os.environ.get("USE_HTTPS", str(not DEBUG)) == "True"

if not DEBUG:
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

if USE_HTTPS:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
