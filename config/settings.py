import os
from urllib.parse import urlparse, unquote, parse_qs
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "development-only-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() in {"1", "true", "yes"}
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

# Render supplies the service hostname; trust only that exact HTTPS origin.
render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if render_host and render_host.endswith(".onrender.com") and "/" not in render_host and ":" not in render_host:
    ALLOWED_HOSTS.append(render_host)
else:
    render_host = ""

# Railway's internal probe uses this hostname; application domains are explicitly configured.
if os.getenv("RAILWAY_ENVIRONMENT") and "healthcheck.railway.app" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("healthcheck.railway.app")

if not DEBUG and SECRET_KEY in {"development-only-change-me", "build-only-placeholder", "replace-with-a-long-random-secret", ""}:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be configured in production.")

INSTALLED_APPS = [
    "common.admin_site.CommerceHubAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "accounts.apps.AccountsConfig",
    "catalog.apps.CatalogConfig",
    "inventory.apps.InventoryConfig",
    "cart.apps.CartConfig",
    "coupons.apps.CouponsConfig",
    "orders.apps.OrdersConfig",
    "payments.apps.PaymentsConfig",
    "dashboard.apps.DashboardConfig",
    "reports.apps.ReportsConfig",
    "common.apps.CommonConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.MultiFactorSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "disabled").lower()
if PAYMENT_PROVIDER not in {"disabled", "mock", "razorpay"}:
    raise ImproperlyConfigured("Invalid PAYMENT_PROVIDER.")
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
if PAYMENT_PROVIDER == "razorpay" and (not RAZORPAY_KEY_ID.startswith("rzp_test_") or not RAZORPAY_KEY_SECRET):
    raise ImproperlyConfigured("Razorpay TEST MODE credentials are required.")
SIMULATED_WEBHOOK_SECRET = os.getenv("SIMULATED_WEBHOOK_SECRET", "")
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()]

if render_host:
    CSRF_TRUSTED_ORIGINS.append(f"https://{render_host}")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "commercehub"),
        "USER": os.getenv("POSTGRES_USER", "commercehub"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "commercehub"),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(os.getenv("POSTGRES_CONN_MAX_AGE", "60")),
    }
}

database_url = os.getenv("DATABASE_URL", "")
if database_url:
    try:
        parsed = urlparse(database_url)
        if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or not parsed.path.strip("/"):
            raise ValueError()
        options = parse_qs(parsed.query)
        DATABASES["default"].update(NAME=unquote(parsed.path.lstrip("/")), USER=unquote(parsed.username or ""),
            PASSWORD=unquote(parsed.password or ""), HOST=parsed.hostname, PORT=parsed.port or 5432)
        if "sslmode" in options:
            DATABASES["default"]["OPTIONS"] = {"sslmode": options["sslmode"][0]}
    except (ValueError, TypeError):
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL.") from None

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.getenv("DJANGO_MEDIA_ROOT", str(BASE_DIR / "media")))
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

EMAIL_BACKEND = os.getenv(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)

EMAIL_HOST = os.getenv("DJANGO_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("DJANGO_EMAIL_USE_TLS", "false").lower() == "true"
EMAIL_USE_SSL = os.getenv("DJANGO_EMAIL_USE_SSL", "false").lower() == "true"
EMAIL_TIMEOUT = int(os.getenv("DJANGO_EMAIL_TIMEOUT", "10"))
INVOICE_EMAIL_DELIVERY_ENABLED = os.getenv("INVOICE_EMAIL_DELIVERY_ENABLED", "false").lower() == "true"
# A separate purpose-specific relay; no arbitrary mail backend or SMTP credentials here.
MAIL_RELAY_ENABLED = os.getenv("MAIL_RELAY_ENABLED", "false").lower() == "true"
MAIL_RELAY_URL = os.getenv("MAIL_RELAY_URL", "")
MAIL_RELAY_PRIVATE_KEY = os.getenv("MAIL_RELAY_PRIVATE_KEY", "")
RELAY_CLAIM_TOKEN = os.getenv("RELAY_CLAIM_TOKEN", "")
INVOICE_EMAIL_NOT_BEFORE = os.getenv("INVOICE_EMAIL_NOT_BEFORE", "")

if EMAIL_USE_SSL and EMAIL_USE_TLS:
    raise ImproperlyConfigured("Email TLS and SSL are mutually exclusive.")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
EMAIL_PUBLIC_ORIGIN = os.getenv("EMAIL_PUBLIC_ORIGIN", f"https://{render_host}" if render_host else "").rstrip("/")
if EMAIL_PUBLIC_ORIGIN:
    origin = urlparse(EMAIL_PUBLIC_ORIGIN)
    if origin.scheme not in ({"http", "https"} if DEBUG else {"https"}) or not origin.hostname or origin.path or origin.query or origin.fragment or origin.username or origin.password:
        raise ImproperlyConfigured("EMAIL_PUBLIC_ORIGIN must be a trusted application origin.")
if not DEBUG and EMAIL_BACKEND in {"django.core.mail.backends.console.EmailBackend", "django.core.mail.backends.filebased.EmailBackend"}:
    raise ImproperlyConfigured("Do not use plaintext reset-token output in production.")
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "webmaster@localhost")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "CommerceHub API",
    "DESCRIPTION": "Production-oriented e-commerce management platform.",
    "VERSION": "0.1.0",
    "SECURITY": [{"cookieAuth": []}],
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "cookieAuth": {
                "type": "apiKey",
                "in": "cookie",
                "name": "sessionid",
                "description": "Django session cookie. CSRF token is required for unsafe methods.",
            }
        }
    },
}

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
X_FRAME_OPTIONS = "DENY"

SECURE_REFERRER_POLICY = "no-referrer"
SECURE_CONTENT_TYPE_NOSNIFF = True
