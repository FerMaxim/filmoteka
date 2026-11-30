from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email


def smtp_settings(env):
    origin = env.get("FILMOTEKA_PUBLIC_ORIGIN", "").rstrip("/")
    try:
        parts = urlsplit(origin)
        parts.port  # Validate the optional port.
    except ValueError:
        raise ImproperlyConfigured("Invalid FILMOTEKA_PUBLIC_ORIGIN.") from None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path
        or "?" in origin
        or "#" in origin
        or not origin.isascii()
        or any(char.isspace() or ord(char) < 32 or char == "\\" for char in origin)
    ):
        raise ImproperlyConfigured("FILMOTEKA_PUBLIC_ORIGIN must be an HTTPS origin.")

    sender = env.get("FILMOTEKA_MAIL_FROM", "")
    try:
        validate_email(sender)
    except ValidationError:
        raise ImproperlyConfigured("Set a valid FILMOTEKA_MAIL_FROM.") from None
    host = env.get("FILMOTEKA_SMTP_HOST", "").strip()
    user = env.get("FILMOTEKA_SMTP_USER", "")
    password = env.get("FILMOTEKA_SMTP_PASSWORD", "")
    if not (host and user and password):
        raise ImproperlyConfigured("SMTP host, user and password are required.")
    security = env.get("FILMOTEKA_SMTP_SECURITY", "starttls")
    if security not in {"starttls", "tls"}:
        raise ImproperlyConfigured("SMTP security must be starttls or tls.")
    try:
        port = int(
            env.get("FILMOTEKA_SMTP_PORT", "587" if security == "starttls" else "465")
        )
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise ImproperlyConfigured("Invalid FILMOTEKA_SMTP_PORT.")
    return {
        "ACCOUNT_MAIL_ENABLED": True,
        "ACCOUNT_PUBLIC_ORIGIN": origin,
        "DEFAULT_FROM_EMAIL": sender,
        "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "EMAIL_HOST": host,
        "EMAIL_PORT": port,
        "EMAIL_HOST_USER": user,
        "EMAIL_HOST_PASSWORD": password,
        "EMAIL_USE_TLS": security == "starttls",
        "EMAIL_USE_SSL": security == "tls",
        "EMAIL_TIMEOUT": 5,
    }
