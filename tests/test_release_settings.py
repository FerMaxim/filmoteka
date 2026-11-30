import re
import subprocess
import sys
from ipaddress import ip_network

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse

from filmoteka.middleware import IngressSecurity
from filmoteka.smtp_settings import smtp_settings
from tools.check import test_env as isolated_env

pytestmark = pytest.mark.quick


def smtp_environment():
    return {
        "FILMOTEKA_PUBLIC_ORIGIN": "https://filmoteka.example",
        "FILMOTEKA_MAIL_FROM": "noreply@filmoteka.example",
        "FILMOTEKA_SMTP_HOST": "smtp.example",
        "FILMOTEKA_SMTP_USER": "synthetic",
        "FILMOTEKA_SMTP_PASSWORD": "synthetic-only",
    }


def test_smtp_requires_secure_origin_and_transport():
    env = smtp_environment()
    starttls = smtp_settings(env)
    assert starttls["EMAIL_USE_TLS"] and not starttls["EMAIL_USE_SSL"]
    assert starttls["EMAIL_PORT"] == 587
    tls = smtp_settings({**env, "FILMOTEKA_SMTP_SECURITY": "tls"})
    assert tls["EMAIL_USE_SSL"] and not tls["EMAIL_USE_TLS"]
    assert tls["EMAIL_PORT"] == 465
    with pytest.raises(ImproperlyConfigured):
        smtp_settings({**env, "FILMOTEKA_PUBLIC_ORIGIN": "http://filmoteka.example"})
    with pytest.raises(ImproperlyConfigured):
        smtp_settings({**env, "FILMOTEKA_SMTP_SECURITY": "none"})


def test_production_settings_check_without_external_services():
    env = {
        **isolated_env(),
        **smtp_environment(),
        "DJANGO_SETTINGS_MODULE": "filmoteka.settings",
        "DJANGO_ALLOWED_HOSTS": "filmoteka.example",
        "FILMOTEKA_PRODUCTION": "1",
        "FILMOTEKA_SMTP": "1",
        "FILMOTEKA_SHOW_PROTOTYPE": "1",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_DB": "unused_check",
        "POSTGRES_USER": "unused_check",
        "POSTGRES_PASSWORD": "unused_check",
        "PYTHONUTF8": "1",
    }
    checked = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "ERROR"],
        text=True,
        capture_output=True,
        env=env,
        timeout=30,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert set(re.findall(r"security\.W\d+", checked.stderr)) == {
        "security.W005",
        "security.W021",
    }
    result = subprocess.run(
        [
            sys.executable,
            "manage.py",
            "shell",
            "-c",
            "from django.test import Client; "
            "client = Client(HTTP_HOST='filmoteka.example'); "
            "assert client.get('/prototype/', secure=True).status_code == 404; "
            "assert client.get('/prototype/app.js', secure=True).status_code == 404; "
            "assert client.get('/static/prototype/app.js', secure=True).status_code == 404; "
            "assert client.get('/health/live', secure=True).status_code == 200",
        ],
        text=True,
        capture_output=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_proxy_scheme_requires_trusted_peer(rf, settings):
    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    settings.FILMOTEKA_TRUSTED_PROXIES = (ip_network("192.0.2.10/32"),)
    ingress = IngressSecurity(lambda request: HttpResponse(str(request.is_secure())))
    trusted = ingress(
        rf.get("/", REMOTE_ADDR="192.0.2.10", HTTP_X_FORWARDED_PROTO="https")
    )
    direct = ingress(
        rf.get("/", REMOTE_ADDR="192.0.2.11", HTTP_X_FORWARDED_PROTO="https")
    )
    assert trusted.content == b"True"
    assert direct.content == b"False"
    assert "img-src 'self'" in direct["Content-Security-Policy"]
    unavailable_peer = ingress(
        rf.get("/", REMOTE_ADDR="", HTTP_X_FORWARDED_PROTO="https")
    )
    assert unavailable_peer.content == b"False"
