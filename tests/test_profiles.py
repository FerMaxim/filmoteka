from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connections
from django.test import Client
from django.utils import timezone

from catalog.models import ExternalRef, Work
from collection.models import Entry, Rating, Recommendation
from collection.services import VersionConflict, set_recommendation

pytestmark = pytest.mark.django_db


def test_recommendation_and_public_projection(client, django_user_model):
    owner = django_user_model.objects.create_user(
        "private-owner@example.invalid", email="private-mail@example.invalid"
    )
    other = django_user_model.objects.create_user("other-reader")
    work = Work.objects.create(title="Маяк для друзей", kind="film")
    rated = Work.objects.create(title="Город с оценкой", kind="series")
    plans = Work.objects.create(title="Только личный план", kind="film")
    imported = Work.objects.create(
        title="Скрытый импортированный заголовок", kind="film"
    )
    now = timezone.now()
    ExternalRef.objects.create(
        work=imported, external_id="98123", fetched_at=now, expires_at=now
    )
    entry = Entry.objects.create(owner=owner, work=rated, watched=True, favorite=True)
    Rating.objects.create(
        entry=entry, impression=0, total=0, plot=0, comment="Личный комментарий"
    )
    Recommendation.objects.create(
        entry=Entry.objects.create(owner=owner, work=imported)
    )
    Entry.objects.create(owner=owner, work=plans, want_to_watch=True)
    profile_url = f"/p/{owner.public_id}/"
    recommend_url = f"/me/works/{work.pk}/recommendation/"
    edit_url = "/me/profile/edit/"

    assert client.get(profile_url).status_code == 404
    assert client.post(recommend_url, {"version": 1}).status_code == 302
    client.force_login(owner)
    assert (
        client.post(recommend_url, {"version": 1, "owner": other.pk}).status_code == 422
    )
    assert client.post(recommend_url, {"version": 1}).status_code == 303
    assert client.post(recommend_url, {"version": 1}).status_code == 409
    assert (
        client.post(
            recommend_url, {"version": 2, "description": "<b>Для друга</b>"}
        ).status_code
        == 303
    )
    assert not Rating.objects.filter(entry__work=work).exists()
    profile = {
        "display_name": "Демонстрация",
        "public_enabled": "on",
    }
    assert client.post(edit_url, {**profile, "owner": other.pk}).status_code == 422
    assert (
        client.post(
            edit_url, {**profile, "avatar": "https://example.invalid/photo.jpg"}
        ).status_code
        == 422
    )
    restricted = Client(enforce_csrf_checks=True)
    restricted.force_login(owner)
    assert restricted.post(edit_url, profile).status_code == 403
    assert (
        restricted.post(recommend_url, {"version": 3, "remove": "1"}).status_code == 403
    )
    assert client.post(edit_url, profile).status_code == 303

    guest = Client()
    viewer = Client()
    viewer.force_login(other)
    for visitor in (guest, viewer):
        public = visitor.get(profile_url)
        html = public.content.decode()
        assert (
            public.status_code == 200 and "no-store" in public.headers["Cache-Control"]
        )
        for present in (
            "Демонстрация",
            work.title,
            "&lt;b&gt;Для друга&lt;/b&gt;",
        ):
            assert present in html
        for secret in (
            "private-owner",
            "private-mail",
            plans.title,
            imported.title,
        ):
            assert secret not in html
        assert visitor.get(profile_url + "favorite/").status_code == 404
        ratings = visitor.get(profile_url + "rated/").content.decode()
        assert rated.title in ratings and "0,0 / 10" in ratings
        assert "Личный комментарий" not in ratings and "Сюжет" not in ratings

    assert viewer.post(recommend_url, {"version": 1, "remove": "1"}).status_code == 303
    assert Recommendation.objects.filter(entry__owner=owner, entry__work=work).exists()
    assert not Entry.objects.filter(owner=other, work=work).exists()
    assert client.post(recommend_url, {"version": 3, "remove": "1"}).status_code == 303
    assert work.title not in guest.get(profile_url).content.decode()
    assert client.post(edit_url, {"display_name": "Изменённое имя"}).status_code == 303
    assert guest.get(profile_url + "rated/?page=2").status_code == 404
    assert client.post(edit_url, profile).status_code == 303
    assert guest.get(profile_url).status_code == 200
    owner.refresh_from_db()
    assert owner.username == "private-owner@example.invalid"


@pytest.mark.django_db(transaction=True)
def test_concurrent_recommendations_preserve_first_version(django_user_model):
    owner = django_user_model.objects.create_user("recommend-race")
    work = Work.objects.create(title="Синтетическая гонка рекомендаций", kind="film")
    gate = Barrier(2)

    def write(description):
        try:
            gate.wait(timeout=10)
            set_recommendation(
                owner=owner, work=work, version=1, description=description
            )
            return 303
        except VersionConflict:
            return 409
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, ["Первый текст", "Второй текст"])) == [303, 409]
    assert Recommendation.objects.count() == 1
    assert Entry.objects.get(owner=owner, work=work).version == 2


def test_public_pagination_without_private_entries(client, django_user_model):
    from accounts.models import Profile

    owner = django_user_model.objects.create_user("page-owner")
    Profile.objects.create(user=owner, display_name="Автор", public_enabled=True)
    other = django_user_model.objects.create_user("page-other")
    works = Work.objects.bulk_create(
        [Work(title=f"Рекомендация {i:02}", kind="film") for i in range(25)]
    )
    entries = Entry.objects.bulk_create(
        [Entry(owner=owner, work=work) for work in works]
    )
    Recommendation.objects.bulk_create(
        [Recommendation(entry=entry) for entry in entries]
    )
    Recommendation.objects.create(
        entry=Entry.objects.create(owner=other, work=works[0]),
        description="Чужой текст",
    )
    url = f"/p/{owner.public_id}/recommendations/"
    first = client.get(url)
    second = client.get(url + "?page=2")
    assert len(first.context["page"]) == 24
    assert list(second.context["page"]) == [
        {"work__title": works[-1].title, "recommendation__description": ""}
    ]
    assert "Чужой текст" not in first.content.decode()
    assert set(second.context["profile"]) == {"name", "tag"}
