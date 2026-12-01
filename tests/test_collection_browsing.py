from datetime import timedelta

import pytest
from django.utils import timezone

from catalog.models import ExternalRef, Work
from collection.models import Entry, Rating
from collection.services import add_to_library

pytestmark = pytest.mark.django_db


def test_library_sorting_and_type(client, django_user_model, settings):
    owner = django_user_model.objects.create_user("sorting-owner")
    other = django_user_model.objects.create_user("sorting-other")
    client.force_login(owner)

    works = [
        Work.objects.create(title=title, kind=kind)
        for title, kind in (
            ("Ноль", "film"),
            ("Альфа", "film"),
            ("Бета", "film"),
            ("Без оценки", "film"),
            ("Сериал", "series"),
            ("Скрытый фильм", "film"),
        )
    ]
    for work, score in zip(works[:5], (0, 8, 8, None, 10), strict=True):
        entry = add_to_library(owner=owner, work=work)
        if score is not None:
            Rating.objects.create(entry=entry, impression=score, total=score)
    add_to_library(owner=other, work=works[-1])

    def shown(query):
        response = client.get(f"/me/library/?{query}")
        assert response.status_code == 200
        return [entry.work.title for entry in response.context["page"]]

    assert shown("kind=film&sort=rating") == ["Альфа", "Бета", "Ноль", "Без оценки"]
    assert shown("kind=film&sort=added") == ["Без оценки", "Бета", "Альфа", "Ноль"]
    assert shown("filter=rated&kind=film&sort=title") == ["Альфа", "Бета", "Ноль"]
    assert shown("kind=anime&sort=added") == []
    assert len(shown("kind=unknown&sort=bogus")) == 5
    settings.KINOPOISK_DATA_APPROVED = False
    now = timezone.now()
    ExternalRef.objects.create(
        work=works[2],
        external_id="98125",
        fetched_at=now,
        expires_at=now + timedelta(days=1),
    )
    assert "Бета" not in shown("kind=film")
    assert shown("kind=other") == [f"Произведение №{works[2].pk}"]


def test_added_date_is_recorded_once(django_user_model):
    owner = django_user_model.objects.create_user("dated-owner")
    work = Work.objects.create(title="Фильм с датой", kind="film")
    entry = add_to_library(owner=owner, work=work)
    assert entry.added_at is not None
    assert add_to_library(owner=owner, work=work).added_at == entry.added_at


def test_pagination_keeps_kind_and_order_when_switching_tabs(client, django_user_model):
    owner = django_user_model.objects.create_user("page-owner")
    client.force_login(owner)
    works = Work.objects.bulk_create(
        [Work(title=f"Фильм {i:02}", kind="film") for i in range(25)]
    )
    Entry.objects.bulk_create(
        [Entry(owner=owner, work=work, favorite=True, added=True) for work in works]
    )
    url = "/me/library/?filter=favorite&kind=film&sort=added&page=2"
    response = client.get(url)
    assert [entry.work_id for entry in response.context["page"]] == [works[-1].pk]
    html = response.content.decode()
    assert 'href="?filter=favorite&amp;kind=film&amp;sort=added&amp;page=1"' in html
    assert 'href="?filter=rated&amp;kind=film&amp;sort=added"' in html
    assert client.get("/me/library/?kind=film").context["page"].paginator.count == 25


def test_restricted_library_query_count_does_not_grow_with_page(
    client, django_user_model, settings, django_assert_num_queries
):
    settings.KINOPOISK_DATA_APPROVED = False
    owner = django_user_model.objects.create_user("restricted-page")
    client.force_login(owner)
    works = Work.objects.bulk_create(
        [Work(title=f"Фильм {i:02}", kind="film") for i in range(24)]
    )
    Entry.objects.bulk_create(
        [Entry(owner=owner, work=work, added=True) for work in works]
    )
    now = timezone.now()
    ExternalRef.objects.create(
        work=works[0],
        external_id="98126",
        fetched_at=now,
        expires_at=now,
    )
    with django_assert_num_queries(4):
        response = client.get("/me/library/")
    assert response.status_code == 200
    assert "Фильм 00" not in response.content.decode()
    assert f"Произведение №{works[0].pk}" in response.content.decode()
