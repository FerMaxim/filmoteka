from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import connections
from django.test import Client
from django.utils import timezone

from catalog import kinopoisk, provider
from catalog.models import ExternalRef, ProviderAttempt, SearchCache, Work

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("preview", [False, True])
def test_public_catalog_keeps_imported_works_private(client, settings, preview):
    settings.KINOPOISK_SYNTHETIC_GUEST = preview
    local = Work.objects.create(title="Маяк локальный", kind="film")
    imported = Work.objects.create(title="Маяк импортированный", kind="film")
    now = timezone.now()
    ExternalRef.objects.create(
        work=imported,
        provider=kinopoisk.PROVIDER,
        external_id="9000001",
        fetched_at=now,
        expires_at=now + timedelta(days=1),
    )

    for url in ("/catalog/", "/catalog/?q=Маяк"):
        response = client.get(url)
        assert response.status_code == 200
        assert (b"external-results" in response.content) == (preview and "?" in url)
        assert local.title in response.content.decode()
        assert imported.title not in response.content.decode()
    assert client.get(f"/works/{local.pk}/").status_code == 200
    assert client.get(f"/works/{imported.pk}/").status_code == 404
    assert ProviderAttempt.objects.count() == 0


def test_synthetic_guest_hit_expiry_and_revocation(client, settings):
    payload, _ = provider.search("горизонт")
    assert payload["items"]
    assert ProviderAttempt.objects.count() == 1
    route = "/catalog/external/?q=%20ГОРИЗОНТ%20"
    assert client.get(route).status_code == 302
    settings.KINOPOISK_SYNTHETIC_GUEST = True
    with patch("catalog.kinopoisk.fetch", side_effect=AssertionError):
        hit = client.get(route)
        assert "Синтетический горизонт" in hit.content.decode()
        assert "<img" not in hit.content.decode()
        assert "/catalog/import/" not in hit.content.decode()
        assert client.post("/catalog/import/", {}).status_code == 302
        assert (
            "Локальные произведения доступны"
            in client.get(route + "&external_page=2").content.decode()
        )
        assert client.get(route + "&external_page=99").status_code == 422
        SearchCache.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        assert "Синтетический горизонт" not in client.get(route).content.decode()
        settings.KINOPOISK_DATA_APPROVED = False
        assert client.get(route).status_code == 302
    assert ProviderAttempt.objects.count() == 1


def test_actor_budget_preserves_shared_capacity():
    now = timezone.now()
    scope = kinopoisk.scope()
    ProviderAttempt.objects.bulk_create(
        [
            ProviderAttempt(scope=scope, actor="reader-a", created_at=now)
            for _ in range(30)
        ]
    )
    with pytest.raises(provider.LocalDenied):
        provider.reserve("reader-a")
    provider.reserve("reader-b")
    assert ProviderAttempt.objects.filter(scope=scope).count() == 31


@pytest.mark.django_db(transaction=True)
def test_parallel_guest_and_authenticated_cache_reads(settings, django_user_model):
    settings.KINOPOISK_SYNTHETIC_GUEST = True
    provider.search("горизонт")
    user = django_user_model.objects.create_user("cache-reader")
    gate = Barrier(2)

    def read(authenticated):
        try:
            client = Client()
            if authenticated:
                client.force_login(user)
            gate.wait(timeout=10)
            return client.get("/catalog/external/?q=горизонт").content.decode()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        guest, signed_in = pool.map(read, [False, True])
    assert "Синтетический горизонт" in guest and "Синтетический горизонт" in signed_in
    assert "/catalog/import/" not in guest and "/catalog/import/" in signed_in
    assert ProviderAttempt.objects.count() == 1
