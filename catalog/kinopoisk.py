"""Bounded, server-only v2.2 adapter. No redirects, retries or image downloads."""

import json
import hashlib
from concurrent.futures import Future
from threading import BoundedSemaphore, Thread
from time import monotonic
from unicodedata import category
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from django.conf import settings

PROVIDER = "kinopoisk_unofficial"
BASE = "https://kinopoiskapiunofficial.tech/api/v2.2/films"
POSTER_HOSTS = (
    "kinopoiskapiunofficial.tech",
    "st.kp.yandex.net",
    "avatars.mds.yandex.net",
)
REQUEST_TIMEOUT = 4
_network_slot = BoundedSemaphore(1)


class Unavailable(Exception):
    def __init__(self, status=0):
        self.status = status
        super().__init__("External catalog unavailable")


class TransportBusy(Unavailable):
    """The worker handling the previous request has not stopped yet."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def enabled():
    return (
        settings.KINOPOISK_ENABLED
        and bool(settings.KINOPOISK_API_KEY)
        and settings.KINOPOISK_DATA_APPROVED
    )


def scope():
    return hashlib.sha256(settings.KINOPOISK_API_KEY.encode()).hexdigest()


def poster_url(value):
    if (
        not isinstance(value, str)
        or len(value) > 1000
        or any(
            char.isspace() or char == "\\" or category(char) in {"Cc", "Cs"}
            for char in value
        )
    ):
        return ""
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return ""
    if (
        url.scheme == "https"
        and url.hostname in POSTER_HOSTS
        and url.username is None
        and url.password is None
        and port in {None, 443}
    ):
        return value
    return ""


def number(value, low, high, integer=False):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite() or not low <= result <= high:
            return None
        if integer:
            return int(result) if result == int(result) else None
        return str(result.quantize(Decimal("0.1")))
    except (InvalidOperation, ValueError, OverflowError):
        return None


def clean_text(value, limit):
    if not isinstance(value, str) or any(
        category(char) in {"Cc", "Cs"} for char in value
    ):
        return ""
    value = value.strip()
    return value if len(value) <= limit else ""


def candidate(raw):
    if not isinstance(raw, dict):
        return None
    ident = number(raw.get("kinopoiskId"), 1, 15000000, True)
    title = next(
        (
            title
            for key in ("nameRu", "nameOriginal", "nameEn")
            if (title := clean_text(raw.get(key), 300))
        ),
        "",
    )
    if ident is None or not title:
        return None
    source_type = clean_text(raw.get("type"), 40)
    return {
        "external_id": str(ident),
        "title": title,
        "kind": {
            "FILM": "film",
            "TV_SERIES": "series",
            "MINI_SERIES": "series",
            "TV_SHOW": "series",
        }.get(source_type, "other"),
        "source_type": source_type[:40],
        "year": number(raw.get("year"), 1800, 2200, True),
        "rating_kinopoisk": number(raw.get("ratingKinopoisk"), 0, 10),
        "rating_imdb": number(raw.get("ratingImdb"), 0, 10),
        "poster_url": poster_url(raw.get("posterUrlPreview"))
        or poster_url(raw.get("posterUrl")),
    }


def fetch(query=None, page=1, ident=None, *, before_request=None):
    if not enabled():
        raise Unavailable()
    if getattr(settings, "KINOPOISK_TEST_FIXTURES", False):
        from django.db import connection

        if connection.settings_dict["ENGINE"] != "filmoteka.test_postgresql":
            raise Unavailable()
        from tests.kinopoisk_fixtures import response

        if before_request is not None:
            before_request()
        return response(query, page, ident)
    url = BASE + (
        f"/{ident}" if ident else "?" + urlencode({"keyword": query, "page": page})
    )
    request = Request(
        url,
        headers={"X-API-KEY": settings.KINOPOISK_API_KEY, "Accept": "application/json"},
    )
    if not _network_slot.acquire(blocking=False):
        raise TransportBusy()
    result = Future()

    def request_in_background():
        try:
            try:
                data = read_response(request)
            finally:
                _network_slot.release()
        except Exception as error:
            result.set_exception(error)
        else:
            result.set_result(data)

    try:
        if before_request is not None:
            before_request()
        deadline = monotonic() + REQUEST_TIMEOUT
        # A stuck DNS or socket operation must retain the only slot until it exits.
        Thread(target=request_in_background, daemon=True).start()
    except BaseException:
        _network_slot.release()
        raise
    try:
        return result.result(timeout=max(0, deadline - monotonic()))
    except TimeoutError:
        raise Unavailable() from None


def read_response(request):
    try:
        with build_opener(NoRedirect()).open(
            request, timeout=REQUEST_TIMEOUT
        ) as response:
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise Unavailable()
        return json.loads(data)
    except HTTPError as error:
        raise Unavailable(error.code) from None
    except (URLError, OSError, HTTPException, ValueError, RecursionError):
        raise Unavailable() from None


def normalize_response(raw, ident=None):
    if ident:
        result = candidate(raw)
        if not result or result["external_id"] != str(ident):
            raise Unavailable()
        return {"items": [result], "pages": 1}
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("items"), list)
        or len(raw["items"]) > 20
    ):
        raise Unavailable()
    pages = number(raw.get("totalPages"), 0, 1000, True)
    if pages is None:
        raise Unavailable()
    items = {}
    for row in raw["items"]:
        item = candidate(row)
        if item:
            items.setdefault(item["external_id"], item)
    return {"items": list(items.values()), "pages": min(pages, 20)}
