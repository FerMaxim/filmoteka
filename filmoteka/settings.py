import os
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.http.request import split_domain_port, validate_host

from .base_settings import *  # noqa: F403
from .base_settings import ALLOWED_HOSTS, LOCAL_ACCOUNTS, MIDDLEWARE, SECRET_KEY
from .smtp_settings import smtp_settings

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ["POSTGRES_HOST"],
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "OPTIONS": {"connect_timeout": 3},
    }
}

smtp_enabled = os.environ.get("FILMOTEKA_SMTP") == "1"
if smtp_enabled:
    if LOCAL_ACCOUNTS:
        raise ImproperlyConfigured("Choose either local mail or SMTP.")
    mail = smtp_settings(os.environ)
    domain, _ = split_domain_port(urlsplit(mail["ACCOUNT_PUBLIC_ORIGIN"]).netloc)
    if not domain or not validate_host(domain, ALLOWED_HOSTS):
        raise ImproperlyConfigured("The mail origin must match DJANGO_ALLOWED_HOSTS.")
    globals().update(mail)

if os.environ.get("FILMOTEKA_PRODUCTION") == "1":
    if LOCAL_ACCOUNTS or "*" in ALLOWED_HOSTS or not ALLOWED_HOSTS:
        raise ImproperlyConfigured(
            "Production requires explicit hosts and no local mail."
        )
    if (
        len(SECRET_KEY) < 50
        or len(set(SECRET_KEY)) < 5
        or SECRET_KEY.startswith("django-insecure-")
    ):
        raise ImproperlyConfigured("Production requires a strong DJANGO_SECRET_KEY.")
    SHOW_PROTOTYPE = False
    MIDDLEWARE = ["filmoteka.middleware.IngressSecurity", *MIDDLEWARE]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = int(os.environ.get("FILMOTEKA_HSTS_SECONDS", "3600"))
    if SECURE_HSTS_SECONDS < 1:
        raise ImproperlyConfigured("Production requires a positive HSTS duration.")
    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {"application": {"class": "logging.StreamHandler"}},
        "loggers": {
            "filmoteka": {
                "handlers": ["application"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }
