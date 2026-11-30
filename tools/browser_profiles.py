from base64 import b64encode
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import expect

FRIEND_NOTE = "Посмотрите ради спокойного финала."
PRIVATE_NOTE = "Личное впечатление о синтетической орбите."
WORK_TITLE = "Синтетическая орбита"
DISPLAY_NAME = "Северная орбита"


def capture(page, artifacts, name):
    for width in (320, 390, 768, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.evaluate("""async () => {
            scrollTo(0, 0);
            await Promise.all(Array.from(document.images, img => img.decode().catch(() => {})));
        }""")
        page.screenshot(path=str(artifacts / f"{name}-{width}.png"), full_page=True)


def fixture_photo(size, palette):
    with Image.new("RGB", size, palette[0]) as photo, BytesIO() as output:
        draw = ImageDraw.Draw(photo)
        width, height = size
        draw.ellipse(
            (width * 0.12, -height * 0.28, width * 0.95, height * 0.90), fill=palette[1]
        )
        draw.polygon(
            [(0, height), (width * 0.55, height * 0.38), (width, height)],
            fill=palette[2],
        )
        photo.save(output, "PNG")
        return output.getvalue()


def upload_photo(page, section, label, contents):
    block = page.get_by_role("region", name=section, exact=True)
    block.locator("input[type=file]").set_input_files(
        {"name": "synthetic.png", "mimeType": "image/png", "buffer": contents}
    )
    block.get_by_role("button", name=label).click()
    expect(block.get_by_text("Изображение сохранено.")).to_be_visible()


def check_photos(page, artifacts):
    avatar = fixture_photo((260, 260), ("#453356", "#ca9674", "#876474"))
    background = fixture_photo((1280, 720), ("#3e4157", "#ac7267", "#5d475e"))
    page.get_by_role("link", name="Редактировать профиль").click()
    upload_photo(page, "Аватар", "Загрузить аватар", avatar)
    upload_photo(page, "Фон", "Загрузить фон", background)
    capture(page, artifacts, "profile-edit")
    field = page.get_by_role("region", name="Фон", exact=True)
    field.locator("input[type=file]").set_input_files(
        {"name": "invalid.png", "mimeType": "image/png", "buffer": b"invalid"}
    )
    field.get_by_role("button", name="Заменить фон").click()
    expect(field.get_by_role("alert")).to_be_visible()
    expect(field.locator(".profile-image-preview")).to_be_visible()
    capture(page, artifacts, "profile-edit-invalid")
    field.get_by_role("button", name="Сбросить фон").click()
    expect(field.get_by_text("Изображение сброшено.")).to_be_visible()
    page.get_by_role("main").get_by_role("link", name="Мой профиль").click()
    expect(page.locator(".hero .default-art")).to_be_visible()
    page.get_by_role("link", name="Редактировать профиль").click()
    avatar_section = page.get_by_role("region", name="Аватар", exact=True)
    avatar_section.get_by_role("button", name="Сбросить аватар").click()
    expect(avatar_section.get_by_text("Изображение сброшено.")).to_be_visible()
    upload_photo(page, "Аватар", "Загрузить аватар", avatar)
    upload_photo(page, "Фон", "Загрузить фон", background)
    page.get_by_role("main").get_by_role("link", name="Мой профиль").click()
    assert_profile_images(page, own=True)
    capture(page, artifacts, "own-profile-uploaded")
    capture_reference(page, artifacts, avatar, background)


def measure_profile(page, artifacts):
    timed = page.context.new_page()
    try:
        timed.set_viewport_size({"width": 390, "height": 960})
        session = page.context.new_cdp_session(timed)
        session.send("Network.enable")
        session.send("Network.setCacheDisabled", {"cacheDisabled": True})
        session.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": 150,
                "downloadThroughput": 200_000,
                "uploadThroughput": 95_000,
            },
        )
        timed.add_init_script("""(() => {
            window.profileMetrics = {lcp_ms: null, cls: 0};
            new PerformanceObserver(list => {
                window.profileMetrics.lcp_ms = list.getEntries().at(-1).startTime;
            }).observe({type: 'largest-contentful-paint', buffered: true});
            new PerformanceObserver(list => {
                for (const entry of list.getEntries()) {
                    if (!entry.hadRecentInput) window.profileMetrics.cls += entry.value;
                }
            }).observe({type: 'layout-shift', buffered: true});
        })()""")
        timed.goto(page.url)
        assert_profile_images(timed, own=True)
        timed.wait_for_function("profileMetrics.lcp_ms !== null")
        metrics = timed.evaluate("""() => ({
            ...profileMetrics,
            image_bytes: performance.getEntriesByType('resource')
                .filter(entry => entry.name.includes('/images/'))
                .reduce((size, entry) => size + entry.encodedBodySize, 0)
        })""")
        (artifacts / "profile-performance-390.json").write_text(
            json.dumps(metrics, indent=2)
        )
    finally:
        timed.close()


def assert_profile_images(page, *, own):
    expect(page.locator(".hero .avatar img")).to_be_visible()
    assert page.locator(".hero .avatar img").evaluate(
        "async (img) => { await img.decode(); return img.naturalWidth > 0; }"
    )
    if own:
        expect(page.locator(".hero .base-scene.photo img")).to_be_visible()
        assert page.locator(".hero .base-scene.photo img").evaluate(
            "async (img) => { await img.decode(); return img.naturalWidth > 0; }"
        )
    else:
        assert page.locator(".hero .base-scene.photo img").count() == 0


def capture_reference(page, artifacts, avatar, background):
    tag = page.locator(".hero .identity small").inner_text()
    reference = Path("KB/ASSETS/DESIGN/SVET-04/Filmoteka_Svet_FINAL.html").resolve()
    with page.context.browser.new_context(reduced_motion="reduce") as context:
        sample = context.new_page()
        sample.goto(reference.as_uri())
        sample.evaluate(
            """([name, tag, title, note]) => {
                films.splice(0, films.length, {name: title, en: '', type: 'Сериал', year: ''});
                recs.clear(); recs.set(0, note);
                ratings.clear(); ratings.set(0, {scores: [8], emotions: [], comment: ''});
                saved = new Set([0]); planned.clear(); watched.clear();
                ART[0] = '';
                render();
                document.querySelector('.identity h1').textContent = name;
                document.querySelector('.identity small').textContent = tag;
                document.querySelector('.hero .avatar').textContent = name[0];
            }""",
            [DISPLAY_NAME, tag, WORK_TITLE, FRIEND_NOTE],
        )
        for uploaded in (False, True):
            if uploaded:
                sample.evaluate(
                    """([avatar, background]) => {
                        document.querySelector('.hero').classList.add('custom-background');
                        const scene = document.querySelector('.base-scene');
                        scene.className = 'base-scene photo';
                        scene.style.backgroundImage = 'url("' + background + '")';
                        const img = new Image();
                        img.src = avatar;
                        Object.assign(img.style, {width: '100%', height: '100%', objectFit: 'cover', borderRadius: 'inherit'});
                        document.querySelector('.hero .avatar').replaceChildren(img);
                    }""",
                    [
                        "data:image/png;base64," + b64encode(raw).decode()
                        for raw in (avatar, background)
                    ],
                )
            suffix = "-uploaded" if uploaded else ""
            for width in (320, 390, 768, 1280, 1440):
                sample.set_viewport_size({"width": width, "height": 960})
                sample.screenshot(
                    path=str(artifacts / f"reference-profile{suffix}-{width}.png"),
                    full_page=True,
                )


def check_public(page, link, *, artifacts=None):
    page.goto(link)
    expect(page.get_by_role("heading", name=DISPLAY_NAME)).to_be_visible()
    expect(page.get_by_text(FRIEND_NOTE)).to_be_visible()
    assert_profile_images(page, own=False)
    if artifacts is not None:
        capture(page, artifacts, "public-profile")
    page.get_by_role("link", name="Оценённые", exact=True).click()
    expect(page.get_by_role("heading", name=WORK_TITLE)).to_be_visible()
    expect(page.get_by_text("8,0 / 10", exact=True)).to_be_visible()
    assert PRIVATE_NOTE not in page.content()
    assert "browser-new@example.invalid" not in page.content()
    assert page.get_by_role("link", name="Избранное", exact=True).count() == 0


def check_creation(page, url, artifacts):
    page.goto(url + "/catalog/")
    # The separate provider scenario owns and counts fixture requests.
    external = "**/catalog/external/**"
    page.route(external, lambda route: route.fulfill(status=200, body=""))
    page.get_by_label("Название произведения").fill("орбита")
    page.get_by_role("button", name="Найти", exact=True).click()
    page.get_by_role("link", name=WORK_TITLE, exact=True).click()
    page.unroute(external)
    work_url = page.url
    page.get_by_role("button", name="Добавить в библиотеку").click()
    page.wait_for_url(url + "/me/library/")
    page.get_by_role("link", name=WORK_TITLE, exact=True).click()
    page.get_by_role("button", name="Оценить", exact=True).click()
    dialog = page.get_by_role("dialog", name="Моя оценка")
    dialog.get_by_label("Общее впечатление").fill("8.0")
    dialog.get_by_label("Комментарий").fill(PRIVATE_NOTE)
    dialog.get_by_role("button", name="Сохранить оценку").click()
    expect(dialog.get_by_text("Оценка сохранена.")).to_be_visible()
    page.keyboard.press("Escape")
    mark = page.get_by_role("button", name="Избранное", exact=True)
    mark.click()
    expect(mark).to_have_attribute("aria-pressed", "true")
    page.get_by_label("Описание рекомендации (необязательно)").fill(FRIEND_NOTE)
    page.get_by_role("button", name="Порекомендовать", exact=True).click()
    page.wait_for_url(work_url)
    expect(
        page.get_by_role("button", name="Снять рекомендацию", exact=True)
    ).to_be_visible()

    page.get_by_role("link", name="Мой профиль", exact=True).click()
    page.get_by_role("link", name="Редактировать профиль").click()
    page.get_by_label("Отображаемый ник").fill(DISPLAY_NAME)
    page.get_by_label("Открыть профиль по ссылке").check()
    page.get_by_role("button", name="Сохранить профиль").click()
    expect(page.get_by_role("heading", name=DISPLAY_NAME)).to_be_visible()
    capture(page, artifacts, "own-profile")
    check_photos(page, artifacts)
    page.set_viewport_size({"width": 390, "height": 960})
    tabs = page.get_by_role("navigation", name="Разделы профиля")
    assert tabs.get_by_role("link").count() == 5
    assert tabs.evaluate(
        "(nav) => new Set(Array.from(nav.children, link => link.offsetTop)).size === 1"
    )
    for label in (
        "Оценённые",
        "Избранное",
        "Хочу посмотреть",
        "Просмотрено",
        "Рекомендации",
    ):
        link = tabs.get_by_role("link", name=label, exact=True)
        link.focus()
        expect(link).to_be_focused()
        page.keyboard.press("Enter")
        expect(link).to_have_attribute("aria-current", "page")
    # Desktop clipboard permissions can change when the runner lacks window focus.
    page.evaluate("""async () => {
        const script = document.querySelector('script[src$="/profile-share.js"]');
        await import(script.src);
        Object.defineProperty(navigator, 'clipboard', {value: {
            writeText: async value => {
                if (window.rejectClipboard) throw new DOMException('Denied', 'NotAllowedError');
                window.copiedProfileLink = value;
            }
        }});
    }""")
    share = page.get_by_role("button", name="Поделиться профилем")
    share.press("Enter")
    expect(page.get_by_text("Ссылка скопирована.")).to_be_visible()
    link = page.evaluate("window.copiedProfileLink")
    assert link == share.get_attribute("data-share-profile")
    page.evaluate("window.rejectClipboard = true")
    share.press("Enter")
    expect(page.get_by_text("Скопируйте ссылку из поля.")).to_be_visible()
    fallback = page.get_by_label("Ссылка на профиль")
    expect(fallback).to_be_focused()
    expect(fallback).to_have_value(link)
    with page.context.browser.new_context(reduced_motion="reduce") as guest_context:
        check_public(guest_context.new_page(), link, artifacts=artifacts)
    measure_profile(page, artifacts)


def check_restored(context, url, public_id):
    with context.browser.new_context(reduced_motion="reduce") as fresh:
        page = fresh.new_page()
        check_public(page, url + f"/p/{public_id}/")
        page.goto(url + "/accounts/login/?next=/me/profile/")
        page.locator("main [name=username]").fill("browser-registered")
        page.locator("main [name=password]").fill("Blue-Screen-842!")
        page.get_by_role("main").get_by_role("button", name="Войти").click()
        expect(page.get_by_role("heading", name=DISPLAY_NAME)).to_be_visible()
        assert_profile_images(page, own=True)
        page.get_by_role("link", name="Избранное", exact=True).click()
        expect(page.get_by_role("heading", name=WORK_TITLE)).to_be_visible()
        page.get_by_role("link", name=WORK_TITLE, exact=True).click()
        page.get_by_role("button", name="Оценить", exact=True).click()
        expect(page.get_by_label("Комментарий")).to_have_value(PRIVATE_NOTE)
    print(
        "Stage 3 profile, publication, recommendation, photos, marks and rating survived restart"
    )
