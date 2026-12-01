import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import django
from playwright.sync_api import sync_playwright

from filmoteka.test_postgresql.base import validate_target, verify_identity
from tools.browser_auth_layout import assert_primary_button_centered
from tools.browser_profiles import check_creation, check_restored

marker, target = validate_target()
django.setup()
from django.db import connection  # noqa: E402
from django.core.exceptions import ImproperlyConfigured  # noqa: E402

if connection.settings_dict["ENGINE"] != "filmoteka.test_postgresql":
    raise ImproperlyConfigured("Browser checks require the guarded test backend")
with connection.cursor() as cursor:
    verify_identity(cursor, target["dbname"], target["user"], marker)

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.management import call_command  # noqa: E402
from catalog.models import ExternalRef, Work  # noqa: E402
from django.utils import timezone  # noqa: E402

url = sys.argv[1]
state = Path(sys.argv[2]) if len(sys.argv) > 2 else None
revoked = len(sys.argv) > 3 and sys.argv[3] == "revoked"
reopen = revoked or (len(sys.argv) > 3 and sys.argv[3] == "reopen")
artifacts = Path(os.environ.get("FILMOTEKA_SCREENSHOTS", "test-results/T-008"))
artifacts.mkdir(parents=True, exist_ok=True)
if not reopen:
    call_command("seed_synthetic")
    password = secrets.token_urlsafe(24)
    user = get_user_model().objects.create_user(
        username="browser-alice", password=password
    )
    work = Work.objects.get(title="Синтетический маяк")


def expire_imported_fixture():
    # Playwright owns the browser event loop. Isolate synchronous fixture writes.
    try:
        imported_work = Work.objects.get(external_refs__external_id="9000001")
        Work.objects.filter(pk=imported_work.pk).update(year=2020)
        now = timezone.now()
        ExternalRef.objects.filter(work=imported_work).update(
            fetched_at=now - timedelta(days=31), expires_at=now - timedelta(days=1)
        )
    finally:
        connection.close()


if revoked:
    imported = Work.objects.get(external_refs__external_id="9000001")
elif reopen:
    profile_owner = get_user_model().objects.get(username="browser-registered")

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    context = browser.new_context(
        storage_state=str(state) if reopen else None, reduced_motion="reduce"
    )
    page = context.new_page()
    image_requests = []
    context.route(
        "https://st.kp.yandex.net/**",
        lambda route: (
            image_requests.append(route.request.url),
            route.fulfill(status=404, body=""),
        ),
    )
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    if reopen:
        page.goto(url + "/me/library/")
        assert page.get_by_role(
            "heading", name="Моя библиотека", exact=True
        ).is_visible()
        assert page.get_by_role(
            "heading", name="Синтетический маяк", exact=True
        ).is_visible()
        if revoked:
            assert "Синтетический горизонт" not in page.content()
            assert page.get_by_role(
                "heading", name=f"Произведение №{imported.pk}", exact=True
            ).is_visible()
            assert page.get_by_text(
                "Метаданные источника временно скрыты.", exact=True
            ).is_visible()
            for width in [1440, 390]:
                page.set_viewport_size({"width": width, "height": 960})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                page.screenshot(
                    path=str(artifacts / f"revoked-library-{width}.png"), full_page=True
                )
            page.goto(url + f"/works/{imported.pk}/")
            assert "Синтетический горизонт" not in page.content()
            assert page.get_by_text("В вашей библиотеке", exact=True).is_visible()
            assert page.locator(".catalog-poster img").count() == 0
            page.goto(url + "/catalog/?q=горизонт")
            page.get_by_text(
                "Внешний поиск временно недоступен. Локальные произведения доступны.",
                exact=True,
            ).wait_for()
            assert "Синтетический горизонт" not in page.content()
            assert not image_requests
            print(
                "Revoked data: cached search hidden, local entries/session retained, provider metadata suppressed"
            )
        else:
            page.get_by_text("Моя оценка 7,3 / 10").wait_for()
            card = page.locator(".server-work").filter(has_text="Синтетический маяк")
            assert (
                card.get_by_role("button", name="Просмотрено").get_attribute(
                    "aria-pressed"
                )
                == "true"
            )
            assert (
                page.get_by_role(
                    "heading", name="Синтетический горизонт", exact=True
                ).count()
                == 1
            )
            print(
                "Library, imported catalog work and database session survived application restart"
            )
            check_restored(context, url, profile_owner.public_id)
    else:
        from tools.browser_accounts import check_accounts

        from tools.browser_ratings import check_ratings

        check_accounts(page, url, artifacts, after_sign_in=check_creation)
        page.goto(url + "/")
        page.get_by_role("link", name="Открыть каталог", exact=True).click()
        page.wait_for_url(url + "/catalog/")
        page.goto(url + "/catalog/?q=маяк")
        origin = page.url
        dialog = page.get_by_role("dialog")
        assert not dialog.is_visible()
        for width in [1440, 390]:
            page.set_viewport_size({"width": width, "height": 960})
            page.get_by_role("link", name="Войти", exact=True).click()
            assert dialog.is_visible() and page.url == origin
            assert_primary_button_centered(dialog.get_by_role("button", name="Войти"))
            page.screenshot(path=str(artifacts / f"guest-login-{width}.png"))
            dialog.get_by_role("button", name="Регистрация").click()
            assert dialog.get_by_role("heading", name="Создать аккаунт").is_visible()
            dialog.get_by_role("button", name="Вход", exact=True).click()
            dialog.get_by_role("button", name="Забыли пароль?").click()
            assert dialog.get_by_role(
                "heading", name="Восстановить пароль"
            ).is_visible()
            page.keyboard.press("Escape")
            assert not dialog.is_visible() and page.url == origin
            page.goto(url + "/accounts/login/")
            assert_primary_button_centered(
                page.get_by_role("main").get_by_role("button", name="Войти")
            )
            page.screenshot(path=str(artifacts / f"direct-login-{width}.png"))
            page.goto(origin)
        page.get_by_role("link", name="Войти", exact=True).click()
        dialog.get_by_label("Логин").fill(user.username)
        dialog.get_by_label("Пароль").fill(password)
        dialog.get_by_role("button", name="Войти").click()
        page.wait_for_url(origin)
        page.get_by_label("Название произведения").fill("маяк")
        page.get_by_role("button", name="Найти", exact=True).click()
        page.get_by_role("heading", name="Синтетический маяк").get_by_role(
            "link"
        ).click()
        page.get_by_role("button", name="Добавить в библиотеку").click()
        page.wait_for_url(url + "/me/library/")
        page.reload()
        assert page.get_by_role("heading", name=work.title).count() == 1
        page.goto(url + f"/works/{work.pk}/")
        assert page.get_by_text("В вашей библиотеке", exact=True).is_visible()
        page.goto(url + "/me/library/")
        for width in [1440, 390]:
            page.set_viewport_size({"width": width, "height": 960})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(
                path=str(artifacts / f"library-{width}.png"), full_page=True
            )
            page.goto(url + "/catalog/")
            page.screenshot(
                path=str(artifacts / f"catalog-{width}.png"), full_page=True
            )
            page.goto(url + "/me/library/")
        check_ratings(page, url, work, artifacts)
        # The production UI uses the guarded test adapter: no live key or network.
        external_requests = []
        page.on(
            "request",
            lambda request: (
                external_requests.append(request.url)
                if "/catalog/external/" in request.url
                else None
            ),
        )
        page.goto(url + "/catalog/")
        page.get_by_label("Название произведения").fill("горизонт")
        page.wait_for_timeout(200)
        assert len(external_requests) == 0  # No search as the user types.
        page.get_by_label("Название произведения").press("Enter")
        page.locator("#external-results .server-work").first.wait_for()
        assert page.locator("#external-results .server-work").count() == 3
        assert len(external_requests) == 1
        assert page.get_by_text("Synthetic Original", exact=True).is_visible()
        assert page.get_by_text("Год не указан", exact=True).is_visible()
        assert page.locator(".external-ratings dt").filter(has_text="IMDb").count() == 3
        for width in [1440, 390]:
            page.set_viewport_size({"width": width, "height": 960})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(artifacts / f"search-{width}.png"), full_page=True)
        page.get_by_role("link", name="Следующая страница Кинопоиска").click()
        page.locator("#external-results .server-work").first.wait_for()
        assert len(external_requests) == 2
        assert (
            page.get_by_role("link", name="Следующая страница Кинопоиска").count() == 0
        )
        page.goto(url + "/catalog/?q=горизонт")
        page.locator("#external-results .server-work").first.wait_for()
        page.locator("#external-results .server-work").first.get_by_role(
            "button", name="Добавить в библиотеку"
        ).click()
        page.get_by_role(
            "heading", name="Синтетический горизонт", exact=True
        ).wait_for()
        assert page.get_by_text("В вашей библиотеке", exact=True).is_visible()
        for width in [1440, 390]:
            page.set_viewport_size({"width": width, "height": 960})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(
                path=str(artifacts / f"imported-{width}.png"), full_page=True
            )
        page.reload()
        assert page.get_by_text("В вашей библиотеке", exact=True).is_visible()
        imported_url = page.url
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(expire_imported_fixture).result()
        # Force the poster to fail before the catalog module can register events.
        catalog_scripts = []
        page.route("**/static/catalog.js", lambda route: catalog_scripts.append(route))
        page.goto(url + "/catalog/?q=горизонт", wait_until="commit")
        local_poster = page.locator(".catalog-poster:has(img)").first
        poster = local_poster.locator("img")
        poster.wait_for(state="attached")
        page.wait_for_function(
            """() => {
                const image = document.querySelector('.catalog-poster img');
                return image?.complete && image.currentSrc && image.naturalWidth === 0;
            }"""
        )
        assert not poster.is_visible()
        assert local_poster.get_by_text("Постер недоступен").is_visible()
        assert len(catalog_scripts) == 1
        catalog_scripts[0].continue_()
        page.unroute("**/static/catalog.js")
        refresh = page.get_by_role(
            "button", name="Обновить данные «Синтетический горизонт»"
        )
        refresh.wait_for()
        assert not poster.is_visible()
        assert (
            page.locator(
                '#external-results .server-work [name="external_id"][value="9000001"]'
            ).count()
            == 0
        )
        for width in (390, 1440):
            page.set_viewport_size({"width": width, "height": 960})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(
                path=str(artifacts / f"catalog-refresh-{width}.png"), full_page=True
            )
        refresh.click()
        page.wait_for_url(imported_url)
        assert page.get_by_text("2024", exact=True).is_visible()
        assert page.get_by_text("В вашей библиотеке", exact=True).is_visible()
        fixture_poster = "https://st.kp.yandex.net/images/fixture-unavailable.jpg"
        page.route(
            fixture_poster,
            lambda route: route.fulfill(
                content_type="image/svg+xml",
                body='<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
            ),
        )
        page.reload()
        page.locator(".catalog-poster img").wait_for(state="visible")
        page.unroute(fixture_poster)

        page.goto(url + "/me/library/")
        page.get_by_role(
            "heading", name="Синтетический горизонт", exact=True
        ).wait_for()
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.tagName") in {
            "A",
            "BUTTON",
            "INPUT",
        }
        if state:
            context.storage_state(path=str(state))
        print(
            "Browser login, search, selection, add, reload and responsive checks passed"
        )
    if os.environ.get("FILMOTEKA_FIXTURE_GUEST_PREVIEW") == "1":
        guest = browser.new_context(reduced_motion="reduce")
        guest_page = guest.new_page()
        guest_page.on("pageerror", lambda error: errors.append(str(error)))
        guest_page.goto(url + "/catalog/?q=маяк")
        assert guest_page.get_by_role("heading", name="Синтетический маяк").is_visible()
        guest_page.goto(url + "/catalog/?q=горизонт")
        result = guest_page.locator("#external-results")
        if revoked:
            assert "Синтетический горизонт" not in guest_page.content()
            assert result.count() == 0
        else:
            result.get_by_role(
                "heading", name="Синтетический горизонт", exact=True
            ).first.wait_for()
            assert result.locator("img, form").count() == 0
            for width in (390, 1440):
                guest_page.set_viewport_size({"width": width, "height": 960})
                assert guest_page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                guest_page.screenshot(
                    path=str(artifacts / f"guest-cache-{width}.png"), full_page=True
                )
        guest.close()
        print("Guest fixture preview, local search and revocation passed")
    assert not errors, errors
    browser.close()

if not reopen:
    from catalog.models import ProviderAttempt, ExternalRef

    assert (
        ProviderAttempt.objects.count() == 3
    )  # Empty local query + page 1 + explicit page 2.
    assert ExternalRef.objects.filter(external_id="9000001").count() == 1
    print(
        f"T-008: fixture API attempts=3; live JSON=0; intercepted image attempts={len(image_requests)}; live images=0"
    )

if revoked:
    from catalog.models import ProviderAttempt
    from collection.models import Entry

    assert ProviderAttempt.objects.count() == 3
    assert Entry.objects.filter(work=imported, added=True).count() == 1
    assert Work.objects.get(pk=imported.pk).title == "Синтетический горизонт"
    print(
        "Revocation changed no stored work or personal data; additional fixture/live calls=0"
    )
