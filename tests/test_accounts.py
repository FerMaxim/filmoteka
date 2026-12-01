from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.enrollment import (
    LINK_MAX_AGE,
    deliver_next_link,
    prune_unconfirmed_identities,
)
from accounts.models import MailIdentity, User

pytestmark = pytest.mark.django_db


def request_mail(
    client, mode, address="local@example.invalid", next_path="/catalog/?q=test"
):
    response = client.post(
        reverse("account-request"), {"mode": mode, "email": address, "next": next_path}
    )

    while deliver_next_link():
        pass
    return response


def last_token():
    return mail.outbox[-1].body.split("#")[1].strip()


def test_registration_reset_replay_and_sessions(client):
    route = reverse("account-finish")
    assert (
        Client(enforce_csrf_checks=True).post(reverse("account-request")).status_code
        == 403
    )
    assert request_mail(client, "register").status_code == 202
    assert not User.objects.exists()
    token = last_token()
    data = {
        "token": token,
        "username": "reader",
        "new_password1": "Blue-Paper-731!",
        "new_password2": "Blue-Paper-731!",
    }
    assert client.post(route, {**data, "new_password2": "bad"}).status_code == 422
    assert client.post(route, data).url == "/catalog/?q=test"
    assert client.post(route, data).status_code == 400
    user = User.objects.get(username="reader")
    assert MailIdentity.objects.get(user=user).email == "local@example.invalid"
    assert request_mail(client, "register").status_code == 202
    assert len(mail.outbox) == 1
    assert (
        request_mail(client, "reset", next_path="//outside.invalid").status_code == 202
    )
    token = last_token()
    reset = {
        "token": token,
        "new_password1": "Orange-Moon-914!",
        "new_password2": "Orange-Moon-914!",
    }
    other = Client()
    assert other.post(route, reset).url == "/accounts/login/?next=%2Fcatalog%2F"
    assert other.post(route, reset).status_code == 400
    assert client.get("/me/library/").status_code == 302


def test_registration_cleanup_keeps_renewed_links_and_account_addresses(client):
    from django.core.management import call_command

    now = timezone.now()
    cutoff = now - timedelta(seconds=LINK_MAX_AGE + 1)
    owner = User.objects.create_user("owner", email="owner@example.invalid")
    confirmed = MailIdentity.objects.create(
        email=owner.email, user=owner, registration_issued_at=cutoff
    )
    User.objects.create_user("legacy", email="Legacy@example.invalid")
    legacy = MailIdentity.objects.create(
        email="legacy@example.invalid", registration_issued_at=cutoff
    )
    abandoned = MailIdentity.objects.create(
        email="abandoned@example.invalid", registration_issued_at=cutoff
    )
    renewing = MailIdentity.objects.create(
        email="renewing@example.invalid", registration_issued_at=cutoff
    )
    assert request_mail(client, "register", renewing.email).status_code == 202
    renewing.refresh_from_db()
    assert renewing.registration_issued_at >= now
    token = last_token()
    call_command("deliver_account_mail")
    assert not MailIdentity.objects.filter(pk=abandoned.pk).exists()
    assert set(MailIdentity.objects.values_list("pk", flat=True)) == {
        confirmed.pk,
        legacy.pk,
        renewing.pk,
    }
    assert client.post(reverse("account-finish"), {"token": token}).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_registration_cleanup_skips_identity_locked_by_issuer(client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import connections

    renewal = Event()
    release = Event()
    identity = MailIdentity.objects.create(
        email="held@example.invalid",
        registration_issued_at=timezone.now() - timedelta(seconds=LINK_MAX_AGE + 1),
    )
    assert (
        client.post(
            reverse("account-request"), {"mode": "register", "email": identity.email}
        ).status_code
        == 202
    )

    def send(*args):
        renewal.set()
        assert release.wait(5)
        return 1

    def deliver():
        try:
            return deliver_next_link()
        finally:
            connections.close_all()

    with (
        patch("accounts.enrollment.send_mail", side_effect=send),
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        job = pool.submit(deliver)
        try:
            assert renewal.wait(5)
            prune_unconfirmed_identities()
            assert MailIdentity.objects.filter(pk=identity.pk).exists()
        finally:
            release.set()
        assert job.result(5)
    prune_unconfirmed_identities()
    assert MailIdentity.objects.filter(pk=identity.pk).exists()


def test_expiry_limits_and_legacy_access(client):
    legacy = User.objects.create_user(
        "legacy", email="old@example.invalid", password="legacy-pass"
    )
    unknown = request_mail(client, "reset", "unknown@example.invalid")
    assert request_mail(client, "reset", legacy.email).content == unknown.content
    assert unknown.status_code == 202 and not mail.outbox
    assert client.login(username="legacy", password="legacy-pass")
    for _ in range(6):
        assert request_mail(client, "register").status_code == 202
    assert len(mail.outbox) == 4
    token = last_token()
    with patch(
        "django.core.signing.time.time", return_value=timezone.now().timestamp() + 1801
    ):
        assert (
            client.post(reverse("account-finish"), {"token": token}).status_code == 400
        )
    assert (
        client.post(reverse("account-finish"), {"token": "invalid"}).status_code == 400
    )
    client.logout()
    for _ in range(12):
        assert (
            client.post(
                "/accounts/login/", {"username": "missing", "password": "wrong"}
            ).status_code
            == 422
        )
    assert (
        client.post(
            "/accounts/login/", {"username": "missing", "password": "wrong"}
        ).status_code
        == 429
    )


def test_proxy_header_requires_trusted_peer(rf, settings):
    from ipaddress import ip_network

    from accounts.limits import client_address

    settings.FILMOTEKA_TRUSTED_PROXIES = (ip_network("192.0.2.0/24"),)
    header = "203.0.113.1, 198.51.100.10, 192.0.2.20"
    direct = rf.get("/", REMOTE_ADDR="198.51.100.10", HTTP_X_FORWARDED_FOR=header)
    assert client_address(direct) == "198.51.100.10"
    forwarded = rf.get("/", REMOTE_ADDR="192.0.2.21", HTTP_X_FORWARDED_FOR=header)
    assert client_address(forwarded) == "198.51.100.10"
    forwarded.META["HTTP_X_FORWARDED_FOR"] = "bad, 192.0.2.20"
    assert client_address(forwarded) == "192.0.2.21"


def test_denied_address_does_not_spend_shared_mail_budget(rf):
    from accounts.limits import allowed
    from accounts.models import RequestWindow

    request = rf.post("/", REMOTE_ADDR="198.51.100.2")
    for _ in range(4):
        assert allowed(request, "mail", "limited@example.invalid", mailing=True)
    before = list(RequestWindow.objects.order_by("key").values_list("count", flat=True))
    assert not allowed(request, "mail", "limited@example.invalid", mailing=True)
    assert (
        list(RequestWindow.objects.order_by("key").values_list("count", flat=True))
        == before
    )
    assert allowed(request, "mail", "independent@example.invalid", mailing=True)


def test_reset_response_does_not_wait_for_delivery(client):
    from accounts.models import MailRequest

    user = User.objects.create_user("known", email="known@example.invalid")
    MailIdentity.objects.create(user=user, email=user.email)
    route = reverse("account-request")
    with patch("accounts.enrollment.send_mail", side_effect=OSError) as delivery:
        for address in [user.email, "unknown@example.invalid"]:
            result = client.post(route, {"mode": "reset", "email": address})
            assert (result.status_code, result.content) == (202, b"")
        delivery.assert_not_called()
        assert deliver_next_link()
        assert deliver_next_link()
        assert not deliver_next_link()
        assert delivery.call_count == 1
    pending = MailRequest.objects.get()
    assert pending.attempts == 1 and pending.next_attempt_at is not None
    MailRequest.objects.update(next_attempt_at=timezone.now())
    with patch("accounts.enrollment.send_mail", return_value=1) as delivery:
        assert deliver_next_link()
        delivery.assert_called_once()
    assert not MailRequest.objects.exists()


def test_delivery_uses_configured_origin_and_drops_permanent_rejection(
    client, settings, caplog
):
    from smtplib import SMTPRecipientsRefused

    from accounts.models import MailRequest

    settings.ACCOUNT_PUBLIC_ORIGIN = "https://filmoteka.example"
    address = "recipient@example.invalid"
    assert (
        client.post(
            reverse("account-request"),
            {
                "mode": "register",
                "email": address,
            },
        ).status_code
        == 202
    )
    MailRequest.objects.update(origin="http://testserver/accounts/finish/")
    error = SMTPRecipientsRefused({address: (550, b"private recipient information")})
    with patch("accounts.enrollment.send_mail", side_effect=error) as delivery:
        assert deliver_next_link()
    assert delivery.call_args.args[1].startswith(
        "https://filmoteka.example/accounts/finish/#"
    )
    assert not MailRequest.objects.exists()
    assert (
        address not in caplog.text
        and "private recipient information" not in caplog.text
    )


def concurrent_posts(payloads):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    gate = Barrier(len(payloads))
    route = reverse("account-finish")

    def finish(payload):
        try:
            gate.wait(timeout=10)
            return Client().post(route, payload).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        return sorted(pool.map(finish, payloads))


@pytest.mark.django_db(transaction=True)
def test_concurrent_one_time_reset(client):
    user = User.objects.create_user("reader", email="local@example.invalid")
    MailIdentity.objects.create(user=user, email=user.email)
    assert request_mail(client, "reset").status_code == 202
    data = {
        "token": last_token(),
        "new_password1": "New-Canvas-693!",
        "new_password2": "New-Canvas-693!",
    }
    assert concurrent_posts([data, data]) == [302, 400]
    user.refresh_from_db()
    assert user.check_password(data["new_password1"])


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_username(client):
    data = {
        "username": "same-reader",
        "new_password1": "New-Canvas-693!",
        "new_password2": "New-Canvas-693!",
    }
    payloads = []
    for address in ["first@example.invalid", "second@example.invalid"]:
        assert request_mail(client, "register", address).status_code == 202
        payloads.append({**data, "token": last_token()})
    assert concurrent_posts(payloads) == [302, 422]
    assert User.objects.filter(username=data["username"]).count() == 1
    assert MailIdentity.objects.filter(user__isnull=False).count() == 1
