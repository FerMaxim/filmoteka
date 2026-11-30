from playwright.sync_api import expect

FRIEND_NOTE = "Посмотрите ради спокойного финала."
PRIVATE_NOTE = "Личное впечатление о синтетической орбите."
WORK_TITLE = "Синтетическая орбита"
DISPLAY_NAME = "Северная орбита"


def capture(page, artifacts, name):
    for width in (320, 390, 768, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(artifacts / f"{name}-{width}.png"), full_page=True)


def check_public(page, link, *, artifacts=None):
    page.goto(link)
    expect(page.get_by_role("heading", name=DISPLAY_NAME)).to_be_visible()
    expect(page.get_by_text(FRIEND_NOTE)).to_be_visible()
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
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=url)
    share = page.get_by_role("button", name="Поделиться профилем")
    share.click()
    expect(page.get_by_text("Ссылка скопирована.")).to_be_visible()
    link = page.evaluate("navigator.clipboard.readText()")
    assert link == share.get_attribute("data-share-profile")
    with page.context.browser.new_context(reduced_motion="reduce") as guest_context:
        check_public(guest_context.new_page(), link, artifacts=artifacts)


def check_restored(context, url, public_id):
    with context.browser.new_context(reduced_motion="reduce") as fresh:
        page = fresh.new_page()
        check_public(page, url + f"/p/{public_id}/")
        page.goto(url + "/accounts/login/?next=/me/profile/")
        page.locator("main [name=username]").fill("browser-registered")
        page.locator("main [name=password]").fill("Blue-Screen-842!")
        page.get_by_role("main").get_by_role("button", name="Войти").click()
        expect(page.get_by_role("heading", name=DISPLAY_NAME)).to_be_visible()
        page.get_by_role("link", name="Избранное", exact=True).click()
        expect(page.get_by_role("heading", name=WORK_TITLE)).to_be_visible()
        page.get_by_role("link", name=WORK_TITLE, exact=True).click()
        page.get_by_role("button", name="Оценить", exact=True).click()
        expect(page.get_by_label("Комментарий")).to_have_value(PRIVATE_NOTE)
    print(
        "Stage 3 profile, publication, recommendation, marks and rating survived restart"
    )
