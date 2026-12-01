import os
from ipaddress import ip_network
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = False
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ["DJANGO_ALLOWED_HOSTS"].split(",")
    if host.strip()
]
SHOW_PROTOTYPE = os.environ.get("FILMOTEKA_SHOW_PROTOTYPE") == "1"
ROOT_URLCONF = "filmoteka.urls"
INSTALLED_APPS = [
    "accounts",
    "catalog",
    "collection",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "accounts.profile_images.LimitProfileImageRequest",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
LANGUAGE_CODE = "ru"
USE_TZ = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "filmoteka/templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ]
        },
    }
]
STATICFILES_DIRS = [BASE_DIR / "filmoteka/static"]

# The direct peer must be explicitly trusted before X-Forwarded-For is used.
FILMOTEKA_TRUSTED_PROXIES = tuple(
    ip_network(value.strip(), strict=False)
    for value in os.environ.get("FILMOTEKA_TRUSTED_PROXIES", "").split(",")
    if value.strip()
)

LOCAL_ACCOUNTS = os.environ.get("FILMOTEKA_LOCAL_ACCOUNTS") == "1"
ACCOUNT_MAIL_ENABLED = LOCAL_ACCOUNTS
ACCOUNT_PUBLIC_ORIGIN = ""
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
if LOCAL_ACCOUNTS and os.environ.get("FILMOTEKA_LOCAL_INBOX"):
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = os.environ["FILMOTEKA_LOCAL_INBOX"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + name}
    for name in [
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
        "UserAttributeSimilarityValidator",
    ]
]
AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/catalog/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

# Live access and images require explicit separate confirmations by operations.
KINOPOISK_ENABLED = os.environ.get("KINOPOISK_ENABLED") == "1"
KINOPOISK_DATA_APPROVED = os.environ.get("KINOPOISK_DATA_APPROVED") == "1"
KINOPOISK_POSTERS_APPROVED = os.environ.get("KINOPOISK_POSTERS_APPROVED") == "1"
KINOPOISK_API_KEY = os.environ.get("KINOPOISK_API_KEY", "")
KINOPOISK_REQUEST_BUDGET = int(os.environ.get("KINOPOISK_REQUEST_BUDGET", "450"))
if not 0 <= KINOPOISK_REQUEST_BUDGET <= 450:
    raise ImproperlyConfigured("KINOPOISK_REQUEST_BUDGET must be between 0 and 450.")
if KINOPOISK_ENABLED and not (KINOPOISK_DATA_APPROVED and KINOPOISK_API_KEY.strip()):
    raise ImproperlyConfigured("Live Kinopoisk requires data approval and a key.")
