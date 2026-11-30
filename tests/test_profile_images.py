from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connections
from django.test import Client
from PIL import Image

from accounts.models import Profile, ProfileImage
from accounts.profile_images import LIMITS, normalize_image, set_image

pytestmark = pytest.mark.django_db
AVATAR = "/me/profile/images/avatar/"
BACKGROUND = "/me/profile/images/background/"
EDIT = "/me/profile/edit/"


def upload(format="PNG", *, size=(90, 60), color="navy", mime=None, **options):
    with Image.new("RGB", size, color) as image, BytesIO() as buffer:
        image.save(buffer, format=format, **options)
        return SimpleUploadedFile(
            "fixture." + format.lower(),
            buffer.getvalue(),
            mime or f"image/{format.lower()}",
        )


@pytest.fixture
def owner(client, django_user_model):
    user = django_user_model.objects.create_user("private-user")
    client.force_login(user)
    return user


def test_replacement_reset_and_visibility(owner, client, django_user_model):
    public = f"/p/{owner.public_id}/"
    avatar = public + "images/avatar/"
    background = public + "images/background/"
    guest = Client()
    other = Client()
    other.force_login(django_user_model.objects.create_user("other-reader"))
    assert guest.post(AVATAR, {"image": upload()}).status_code == 302
    assert (
        client.post(
            AVATAR, {"image": upload(), "owner": other.session.get("_auth_user_id")}
        ).status_code
        == 422
    )
    protected = Client(enforce_csrf_checks=True)
    protected.force_login(owner)
    assert protected.post(AVATAR, {"image": upload()}).status_code == 403

    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "Private metadata"
    assert (
        client.post(
            AVATAR, {"image": upload("JPEG", size=(700, 500), exif=exif)}
        ).status_code
        == 303
    )
    first = client.get(avatar)
    assert first.status_code == 200
    assert first["Content-Type"] == "image/webp"
    assert first["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in first["Cache-Control"]
    with Image.open(BytesIO(first.content)) as saved:
        assert saved.size == (366, 512)
        assert saved.format == "WEBP" and not saved.getexif()

    assert client.post(BACKGROUND, {"image": upload("WEBP")}).status_code == 303
    assert client.get(background).status_code == 200
    assert avatar in client.get("/me/profile/").content.decode()
    assert background in client.get("/me/profile/").content.decode()
    for visitor in (guest, other):
        assert visitor.get(avatar).status_code == 404
        assert visitor.get(background).status_code == 404

    assert (
        client.post(
            EDIT, {"display_name": "Новый ник", "public_enabled": "on"}
        ).status_code
        == 303
    )
    owner.refresh_from_db()
    assert owner.username == "private-user"
    for visitor in (guest, other):
        assert avatar in visitor.get(public).content.decode()
        assert background not in visitor.get(public).content.decode()
        assert visitor.get(avatar).content == first.content
        assert visitor.get(background).status_code == 404
    type(owner).objects.filter(pk=owner.pk).update(is_active=False)
    assert guest.get(avatar).status_code == 404
    type(owner).objects.filter(pk=owner.pk).update(is_active=True)
    assert guest.head(avatar).status_code == 200
    assert guest.post(avatar, {}).status_code == 405

    assert client.post(AVATAR, {"image": upload(color="red")}).status_code == 303
    assert guest.get(avatar).content != first.content
    assert client.post(EDIT, {"display_name": "Новый ник"}).status_code == 303
    assert guest.get(avatar).status_code == 404
    assert other.get(avatar).status_code == 404
    assert client.get(avatar).status_code == 200
    for route in (AVATAR, BACKGROUND, BACKGROUND):
        assert client.post(route, {"reset": "1"}).status_code == 303
    assert not ProfileImage.objects.filter(profile_id=owner.pk).exists()
    assert client.get(avatar).status_code == client.get(background).status_code == 404


def test_invalid_body_and_failed_write_preserve_image(owner, client, monkeypatch):
    avatar = f"/p/{owner.public_id}/images/avatar/"
    assert client.post(AVATAR, {"image": upload()}).status_code == 303
    previous = client.get(avatar).content
    second = Image.new("RGB", (4, 4), "red")
    broken = upload().read()[:-12]
    for file in (
        SimpleUploadedFile("markup.svg", b"<svg/>", "image/svg+xml"),
        SimpleUploadedFile("broken.png", broken, "image/png"),
        upload(mime="image/jpeg"),
        upload(size=(4097, 1)),
        upload(size=(4096, 1954)),
        upload(save_all=True, append_images=[second], default_image=False, duration=10),
    ):
        result = client.post(AVATAR, {"image": file})
        assert result.status_code == 422
        assert b'role="alert"' in result.content
        assert client.get(avatar).content == previous
    second.close()
    assert client.post(AVATAR, {"image": [upload(), upload()]}).status_code == 422

    for endpoint, limit in ((AVATAR, 5), (BACKGROUND, 10)):
        over = SimpleUploadedFile("big.png", b"0" * (limit * 1024**2 + 1), "image/png")
        assert client.post(endpoint, {"image": over}).status_code == 422
        assert (
            client.post(
                endpoint, {"reset": "1"}, CONTENT_LENGTH=str(limit * 1024**2 + 65_537)
            ).status_code
            == 413
        )

    def fail(*args, **kwargs):
        raise IntegrityError("synthetic write failure")

    monkeypatch.setattr(ProfileImage.objects, "update_or_create", fail)
    assert client.post(AVATAR, {"image": upload()}).status_code == 503
    assert client.get(avatar).content == previous


def test_rate_limit_is_shared_across_client_addresses(owner, client):
    for i in range(12):
        assert (
            client.post(
                AVATAR, {"reset": "1"}, REMOTE_ADDR=f"192.0.2.{i + 1}"
            ).status_code
            == 303
        )
    assert (
        client.post(
            BACKGROUND, {"image": upload()}, REMOTE_ADDR="192.0.2.100"
        ).status_code
        == 429
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_replacements_keep_one_complete_raster(django_user_model):
    user = django_user_model.objects.create_user("concurrent-image-owner")
    barrier = Barrier(2)
    alternatives = [
        normalize_image(upload(color=color), LIMITS["avatar"])
        for color in ("red", "navy")
    ]

    def replace(contents):
        try:
            barrier.wait(timeout=5)
            set_image(user, "avatar", contents)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(replace, alternatives))
    profile = Profile.objects.get(user=user)
    assert bytes(profile.images.get(kind="avatar").contents) in alternatives
