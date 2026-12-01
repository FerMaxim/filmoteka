from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import connections
from django.test import Client
from django.utils import timezone

from accounts.enrollment import deliver_next_link
from accounts.models import EmailChange, MailIdentity, MailRequest, User
from accounts.settings_views import confirm_address

pytestmark = pytest.mark.django_db
PASSWORD = "Paper-Cinema-731!"
NEW_PASSWORD = "Digital-Cinema-927!"
SETTINGS = "/me/account/"
CONFIRM = "/accounts/email/confirm/"


def request_email(client, address, password=PASSWORD):
    return client.post(
        SETTINGS, {"action": "email", "email": address, "password": password}
    )


def token_from(message):
    return message.body.split("#", 1)[1]


def test_email_confirmation_owner_replacement_and_notification(client, mailoutbox):
    old = "before@example.invalid"
    owner = User.objects.create_user("owner-email", old, PASSWORD)
    MailIdentity.objects.create(email=old, user=owner)
    outsider = User.objects.create_user("outside")
    address = "new@example.invalid"
    assert client.get(SETTINGS).status_code == 302
    client.force_login(owner)
    assert request_email(client, address, "invalid").status_code == 422
    assert not EmailChange.objects.exists()
    assert request_email(client, address).status_code == 303
    assert deliver_next_link()
    first_token = token_from(mailoutbox[-1])
    assert mailoutbox[-1].to == [address]
    owner.refresh_from_db()
    assert owner.email == old and MailIdentity.objects.get(user=owner).email == old
    assert request_email(client, "FINAL@example.invalid").status_code == 303
    assert deliver_next_link()
    second_token = token_from(mailoutbox[-1])
    assert client.post(CONFIRM, {"token": first_token}).status_code == 400
    other = Client()
    other.force_login(outsider)
    assert other.post(CONFIRM, {"token": second_token}).status_code == 400
    restricted = Client(enforce_csrf_checks=True)
    restricted.force_login(owner)
    assert restricted.post(CONFIRM, {"token": second_token}).status_code == 403
    assert client.post(CONFIRM, {"token": second_token}).status_code == 303
    assert client.post(CONFIRM, {"token": second_token}).status_code == 400
    owner.refresh_from_db()
    assert (
        owner.email
        == MailIdentity.objects.get(user=owner).email
        == "final@example.invalid"
    )
    assert MailIdentity.objects.get(email=old).user_id is None
    assert deliver_next_link()
    assert mailoutbox[-1].to == [old]
    assert "email изменён" in mailoutbox[-1].subject


def test_email_change_reply_is_the_same_for_free_and_claimed_addresses(
    client, mailoutbox
):
    owner = User.objects.create_user("requester", password=PASSWORD)
    claimed = User.objects.create_user("existing", email="busy@example.invalid")
    identity = MailIdentity.objects.create(email=claimed.email, user=claimed)
    client.force_login(owner)

    def visible_reply(address):
        reply = request_email(client, address)
        assert reply.status_code == 303
        page = client.get(reply.headers["Location"])
        return reply.headers["Location"], page.context["status_message"]

    claimed_reply = visible_reply(claimed.email)
    assert deliver_next_link()
    assert not mailoutbox
    assert visible_reply("free@example.invalid") == claimed_reply
    assert deliver_next_link()
    token = token_from(mailoutbox[-1])

    # The address can become occupied after the confirmation mail was sent.
    claimed.email = "free@example.invalid"
    claimed.save(update_fields=["email"])
    assert client.post(CONFIRM, {"token": token}).status_code == 400
    identity.refresh_from_db()
    owner.refresh_from_db()
    assert identity.user_id == claimed.pk
    assert owner.email == ""


def test_password_rotation_and_stale_email_request(client, mailoutbox):
    owner = User.objects.create_user("old-account", password=PASSWORD)
    client.force_login(owner)
    second = Client()
    second.force_login(owner)
    assert request_email(client, "new@example.invalid").status_code == 303
    assert deliver_next_link()
    token = token_from(mailoutbox[-1])
    data = {
        "action": "password",
        "new_password1": NEW_PASSWORD,
        "new_password2": NEW_PASSWORD,
    }
    assert client.post(SETTINGS, {**data, "old_password": "wrong"}).status_code == 422
    assert second.get(SETTINGS).status_code == 200
    key = client.session.session_key
    assert client.post(SETTINGS, {**data, "old_password": PASSWORD}).status_code == 303
    assert client.session.session_key != key
    assert second.get(SETTINGS).status_code == 302
    assert client.post(CONFIRM, {"token": token}).status_code == 400
    assert request_email(client, "new@example.invalid", NEW_PASSWORD).status_code == 303
    assert deliver_next_link()
    assert (
        client.post(CONFIRM, {"token": token_from(mailoutbox[-1])}).status_code == 303
    )
    assert not MailRequest.objects.exists()


def test_delivery_failure_retains_job_and_expired_confirmation_fails(
    client, mailoutbox
):
    owner = User.objects.create_user("delivery-account", password=PASSWORD)
    client.force_login(owner)
    assert request_email(client, "new@example.invalid").status_code == 303
    with patch("accounts.settings_views.send_mail", side_effect=OSError):
        assert deliver_next_link()
    assert MailRequest.objects.filter(mode="change").count() == 1
    assert not deliver_next_link()
    MailRequest.objects.update(next_attempt_at=timezone.now())
    assert deliver_next_link()
    EmailChange.objects.filter(user=owner).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert (
        client.post(CONFIRM, {"token": token_from(mailoutbox[-1])}).status_code == 400
    )
    assert not MailIdentity.objects.filter(user=owner).exists()


@pytest.mark.django_db(transaction=True)
def test_two_accounts_cannot_confirm_same_address():
    owners = [
        User.objects.create_user(f"email-race-{i}", password=PASSWORD) for i in range(2)
    ]
    address = "shared@example.invalid"
    for owner in owners:
        client = Client()
        client.force_login(owner)
        assert request_email(client, address).status_code == 303
    gate = Barrier(2)

    def confirm(owner):
        try:
            nonce = EmailChange.objects.get(user=owner).nonce
            gate.wait(timeout=10)
            return confirm_address(owner, nonce)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm, owners)) == [False, True]
    assert User.objects.filter(email=address).count() == 1
    assert MailIdentity.objects.get(email=address).user_id is not None
