from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.db import connections
from django.test import Client

from catalog.models import Work
from collection.models import Entry, Rating
from collection.rating import total_score


@pytest.mark.quick
@pytest.mark.parametrize(
    "impression, criteria, expected",
    [
        ("0", [None] * 7, "0.0"),
        ("10", ["10"] * 7, "10.0"),
        ("7.0", [None, "7.5"], "7.3"),
        ("1", ["0", "0.1", "0.2", None], "0.6"),
    ],
)
def test_p11(impression, criteria, expected):
    assert total_score(
        Decimal(impression), [Decimal(v) if v is not None else None for v in criteria]
    ) == Decimal(expected)


def submit(client, work, action, **data):
    return client.post(f"/me/works/{work.pk}/{action}/", data)


@pytest.mark.django_db
def test_library_pagination_retains_selected_tab_and_query(client, django_user_model):
    owner = django_user_model.objects.create_user("pagination-owner")
    client.force_login(owner)
    works = Work.objects.bulk_create(
        [Work(title=f"Избранное {index:02d}", kind="film") for index in range(25)]
    )
    Entry.objects.bulk_create(
        [Entry(owner=owner, work=work, favorite=True) for work in works]
    )
    outside = Work.objects.create(title="Другая вкладка", kind="series")
    Entry.objects.create(owner=owner, work=outside, watched=True)

    url = "/me/library/?filter=favorite&kind=film&sort=title"
    first = client.get(url)
    assert first.context["selected"] == "favorite"
    assert len(first.context["page"].object_list) == 24
    assert 'href="?filter=favorite&amp;kind=film&amp;sort=title&amp;page=2"' in (
        first.content.decode()
    )

    second = client.get(f"{url}&page=2")
    assert second.context["selected"] == "favorite"
    assert [entry.work_id for entry in second.context["page"]] == [works[-1].pk]
    assert 'href="?filter=favorite&amp;kind=film&amp;sort=title&amp;page=1"' in (
        second.content.decode()
    )


@pytest.mark.django_db
def test_rating_and_marks_are_independent(django_user_model):
    owner = django_user_model.objects.create_user("rating-owner")
    other = django_user_model.objects.create_user("rating-other")
    work = Work.objects.create(title="Синтетическая оценка", kind="film")
    client = Client()
    assert submit(client, work, "rating", version=1, impression=0).status_code == 302
    client.force_login(owner)
    assert (
        submit(client, work, "rating", version=1, impression="7.05").status_code == 422
    )
    assert (
        submit(
            client, work, "rating", version=1, impression=1, owner=other.pk
        ).status_code
        == 422
    )
    assert not Entry.objects.exists()
    result = submit(
        client,
        work,
        "rating",
        version=1,
        impression="7.0",
        plot="7.5",
        emotions=["joy", "comfort"],
        comment="Личная запись",
    )
    assert result.json()["total"] == "7.3"
    assert result.json()["version"] == 2
    assert (
        submit(
            client, work, "mark", version=1, mark="favorite", value="true"
        ).status_code
        == 409
    )
    result = submit(client, work, "mark", version=2, mark="favorite", value="true")
    assert result.json()["marks"] == {
        "favorite": True,
        "want_to_watch": False,
        "watched": False,
    }
    assert (
        submit(client, work, "mark", version=3, mark="favorite", value="true").json()[
            "version"
        ]
        == 3
    )
    assert work.title in client.get("/me/library/?filter=rated").content.decode()
    assert work.title not in client.get("/me/library/?filter=watched").content.decode()
    assert "Личная запись" in client.get(f"/works/{work.pk}/").content.decode()
    client.force_login(other)
    assert "Личная запись" not in client.get(f"/works/{work.pk}/").content.decode()
    assert work.title not in client.get("/me/library/?filter=favorite").content.decode()
    rating = Rating.objects.get()
    assert set(rating.emotions.values_list("pk", flat=True)) == {"joy", "comfort"}
    assert rating.entry.owner == owner
    assert not rating.entry.added


@pytest.mark.django_db(transaction=True)
def test_concurrent_rating_creation(django_user_model):
    owner = django_user_model.objects.create_user("race-owner")
    work = Work.objects.create(title="Синтетическая гонка", kind="film")
    gate = Barrier(2)

    def save(value):
        try:
            client = Client()
            client.force_login(owner)
            gate.wait(timeout=10)
            return submit(
                client, work, "rating", version=1, impression=value
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, [0, 10])) == [200, 409]
    assert Rating.objects.count() == 1
    assert Entry.objects.get().version == 2


@pytest.mark.django_db
def test_replace_existing_rating(django_user_model):
    owner = django_user_model.objects.create_user("existing-rating")
    work = Work.objects.create(title="Синтетическая оценка", kind="film")
    client = Client()
    client.force_login(owner)
    assert submit(client, work, "rating", version=1, impression="8").status_code == 200
    rating = submit(
        client,
        work,
        "rating",
        version=2,
        impression="7",
        plot="7.5",
        emotions=["joy"],
        comment="Запись",
        characters="",
        visuals="",
        sound="",
        atmosphere="",
        engagement="",
        aftertaste="",
    )
    assert rating.status_code == 200
    assert rating.json()["total"] == "7.3"
