"""Shared PostgreSQL cache, fenced leases and rolling per-key attempt budget."""

import hashlib
import json
import logging
import time
import unicodedata
import uuid
from datetime import timedelta
from django.conf import settings
from django.db import connection, transaction
from django.db.models.functions import Greatest
from django.utils import timezone
from . import kinopoisk as api
from .models import (
    ExternalRef,
    FetchLease,
    ProviderAttempt,
    ProviderBudget,
    SearchCache,
    Work,
)


class LocalDenied(api.Unavailable):
    """No provider request was made; do not change the provider backoff/cache."""


NOTICE = "Внешний поиск временно недоступен. Локальные произведения доступны."
logger = logging.getLogger("filmoteka.catalog")


def normalized_query(query):
    return " ".join(unicodedata.normalize("NFKC", query).casefold().split())


def cache_key(query, page):
    value = json.dumps(
        [api.PROVIDER, 2, normalized_query(query), page], ensure_ascii=False
    )
    return hashlib.sha256(value.encode()).hexdigest()


def reserve(actor=""):
    now = timezone.now()
    scope = api.scope()
    with transaction.atomic():
        ProviderBudget.objects.get_or_create(
            scope=scope, defaults={"pause_until": now, "next_allowed_at": now}
        )
        state = ProviderBudget.objects.select_for_update().get(pk=scope)
        cutoff = now - timedelta(hours=24)
        ProviderAttempt.objects.filter(scope=scope, created_at__lte=cutoff).delete()
        limit = min(max(settings.KINOPOISK_REQUEST_BUDGET, 0), 450)
        if (
            state.pause_until > now
            or ProviderAttempt.objects.filter(scope=scope).count() >= limit
        ):
            raise LocalDenied()
        if (
            actor
            and ProviderAttempt.objects.filter(scope=scope, actor=actor).count() >= 30
        ):
            raise LocalDenied()
        ProviderAttempt.objects.create(scope=scope, actor=actor, created_at=now)
        delay = max(0, (state.next_allowed_at - now).total_seconds())
        if delay > 1:
            raise LocalDenied()
        state.next_allowed_at = max(now, state.next_allowed_at) + timedelta(
            milliseconds=250
        )
        state.save(update_fields=["next_allowed_at"])
    if delay:
        time.sleep(delay)


def pause(status):
    seconds = {402: 86400, 429: 60, 401: 300, 403: 300}.get(status, 10)
    ProviderBudget.objects.filter(pk=api.scope()).update(
        pause_until=Greatest("pause_until", timezone.now() + timedelta(seconds=seconds))
    )


def cached(key):
    return SearchCache.objects.filter(pk=key, expires_at__gt=timezone.now()).first()


def claim(key):
    now = timezone.now()
    with transaction.atomic():
        FetchLease.objects.bulk_create(
            [FetchLease(key=key, expires_at=now)], ignore_conflicts=True
        )
        lease = FetchLease.objects.select_for_update().filter(pk=key).first()
        if lease is None or lease.expires_at > now:
            return None
        lease.token = uuid.uuid4()
        lease.expires_at = now + timedelta(seconds=15)
        lease.save()
        return lease.token


def result_for(key, *, query=None, page=1, ident=None, actor=""):
    if not settings.KINOPOISK_DATA_APPROVED:
        raise api.Unavailable()
    result = cached(key)
    if result:
        logger.info("kinopoisk cache=hit")
        return result.payload, result.fetched_at
    if not api.enabled():
        raise api.Unavailable()
    deadline = time.monotonic() + 6
    while not (token := claim(key)):
        result = cached(key)
        if result:
            return result.payload, result.fetched_at
        if time.monotonic() >= deadline:
            raise api.Unavailable()
        time.sleep(0.04)
    try:
        # Another owner may have published between the initial read and acquisition.
        result = cached(key)
        if result:
            return result.payload, result.fetched_at
        started = time.monotonic()
        status = None
        try:
            raw = api.fetch(
                query=query,
                page=page,
                ident=ident,
                before_request=lambda: reserve(actor),
            )
            status = 200
            payload = api.normalize_response(raw, ident)
        except (LocalDenied, api.TransportBusy):
            logger.info("kinopoisk cache=miss attempt=denied")
            raise
        except api.Unavailable as error:
            status = error.status
            pause(error.status)
            previous = SearchCache.objects.filter(pk=key).first()
            payload = {
                **(previous.payload if previous else {"items": [], "pages": 0}),
                "unavailable": True,
            }
        finally:
            if status is not None:
                logger.info(
                    "kinopoisk cache=miss attempt=made status=%d duration_ms=%d",
                    status,
                    (time.monotonic() - started) * 1000,
                )
        now = timezone.now()
        ttl = 10 if payload.get("unavailable") else (86400 if payload["items"] else 600)
        if ident and not payload.get("unavailable"):
            ttl = 30 * 86400
        with transaction.atomic():
            lease = FetchLease.objects.select_for_update().filter(pk=key).first()
            if lease is None or lease.token != token or lease.expires_at <= now:
                raise api.Unavailable()
            SearchCache.objects.update_or_create(
                key=key,
                defaults={
                    "payload": payload,
                    "fetched_at": now,
                    "expires_at": now + timedelta(seconds=ttl),
                },
            )
        return payload, now
    finally:
        FetchLease.objects.filter(pk=key, token=token).delete()


def synthetic_guest_preview():
    return (
        getattr(settings, "KINOPOISK_TEST_FIXTURES", False)
        and connection.settings_dict["ENGINE"] == "filmoteka.test_postgresql"
        and getattr(settings, "KINOPOISK_SYNTHETIC_GUEST", False)
    )


def synthetic_guest_enabled():
    return synthetic_guest_preview() and settings.KINOPOISK_DATA_APPROVED


def synthetic_guest_search(query, page=1):
    # This preview reads only the guarded disposable fixture database.
    if synthetic_guest_enabled():
        result = cached(cache_key(query, page))
        if result and not result.payload.get("unavailable"):
            return result.payload, ""
    return {"items": [], "pages": 0}, NOTICE


def search(query, page=1, *, actor=""):
    if not settings.KINOPOISK_DATA_APPROVED:
        return {"items": [], "pages": 0}, NOTICE
    key = cache_key(query, page)
    try:
        payload, _ = result_for(
            key, query=normalized_query(query), page=page, actor=actor
        )
        if payload.get("unavailable"):
            raise api.Unavailable()
        return payload, ""
    except api.Unavailable:
        stale = SearchCache.objects.filter(pk=key).first()
        return (stale.payload if stale else {"items": [], "pages": 0}), NOTICE


def fresh_candidate(ident, query, page):
    result = cached(cache_key(query, page))
    if result and not result.payload.get("unavailable"):
        for item in result.payload["items"]:
            if item["external_id"] == str(ident):
                return item, result.fetched_at
    return None, None


def import_work(ident, query, page, *, actor="", existing_only=False):
    if not settings.KINOPOISK_DATA_APPROVED:
        raise api.Unavailable()
    refs = ExternalRef.objects.filter(provider=api.PROVIDER, external_id=str(ident))
    ref = refs.select_related("work").first()
    if existing_only and ref is None:
        raise api.Unavailable()
    if ref and ref.expires_at > timezone.now():
        return ref.work

    item, fetched = fresh_candidate(ident, query, page)
    if item is None:
        if ref:
            return ref.work
        payload, fetched = result_for(
            "detail:v2:" + str(ident), ident=ident, actor=actor
        )
        if payload.get("unavailable"):
            raise api.Unavailable()
        item = payload["items"][0]

    fields = {
        key: item[key]
        for key in (
            "title",
            "kind",
            "year",
            "rating_kinopoisk",
            "rating_imdb",
            "poster_url",
        )
    }
    expires = fetched + timedelta(days=30)
    # Keep one Work even when two searches concurrently select the same provider ID.
    with transaction.atomic():
        key = "import:" + str(ident)
        FetchLease.objects.get_or_create(
            key=key, defaults={"expires_at": timezone.now()}
        )
        FetchLease.objects.select_for_update().get(pk=key)
        ref = refs.select_related("work").first()
        if ref:
            if ref.expires_at <= timezone.now() and fetched > ref.fetched_at:
                Work.objects.filter(pk=ref.work_id).update(**fields)
                refs.update(
                    fetched_at=fetched,
                    expires_at=expires,
                    source_type=item["source_type"],
                )
                ref.work.refresh_from_db()
            return ref.work

        if existing_only:
            raise api.Unavailable()
        work = Work.objects.create(**fields)
        refs.create(
            work=work,
            provider=api.PROVIDER,
            external_id=str(ident),
            fetched_at=fetched,
            expires_at=expires,
            source_type=item["source_type"],
        )
        return work
