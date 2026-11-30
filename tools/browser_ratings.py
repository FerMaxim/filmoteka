from playwright.sync_api import expect


def check_ratings(page, url, work, artifacts):
    origin = url + f"/works/{work.pk}/"
    page.goto(origin)
    main = page.get_by_role("main")
    labels = ("Избранное", "Хочу посмотреть", "Просмотрено")
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(artifacts / f"marks-off-{width}.png"), full_page=True)
    page.evaluate("scrollTo(0, 120)")
    for label in labels:
        button = main.get_by_role("button", name=label, exact=True)
        expect(button).to_have_attribute("aria-pressed", "false")
        button.evaluate("(element) => element.focus({preventScroll: true})")
        before = page.evaluate("scrollY")
        page.keyboard.press("Space")
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(button).to_be_focused()
        assert page.evaluate("scrollY") == before
    assert page.url == origin
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 960})
        page.screenshot(path=str(artifacts / f"marks-on-{width}.png"), full_page=True)

    opener = main.get_by_role("button", name="Оценить", exact=True)
    opener.click()
    dialog = page.get_by_role("dialog", name="Моя оценка")
    dialog.get_by_label("Общее впечатление").fill("7.0")
    dialog.get_by_label("Сюжет").fill("7.5")
    dialog.get_by_label("Радость").check()
    dialog.get_by_label("Комментарий").fill(
        "Личная заметка для синтетического примера."
    )
    cookies = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
    version = dialog.locator('input[name="version"]').input_value()
    concurrent_change = page.request.post(
        url + f"/me/works/{work.pk}/rating/",
        form={"impression": "8", "version": version},
        headers={"X-CSRFToken": cookies["csrftoken"], "Referer": page.url},
    )
    assert concurrent_change.ok
    save = dialog.get_by_role("button", name="Сохранить оценку")
    save.click()
    expect(dialog.locator("[data-rating-status]")).to_contain_text("Оценка изменилась")
    expect(dialog.get_by_label("Комментарий")).to_have_value(
        "Личная заметка для синтетического примера."
    )
    save.click()
    expect(dialog.locator("[data-rating-status]")).to_have_text("Оценка сохранена.")
    expect(dialog.locator("[data-total]")).to_have_text("7,3")
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 960})
        assert dialog.evaluate(
            "(element) => element.scrollWidth <= element.clientWidth"
        )
        dialog.evaluate("(element) => { element.scrollTop = 0; }")
        dialog.screenshot(path=str(artifacts / f"rating-{width}.png"))
    dialog.evaluate("(element) => { element.scrollTop = element.scrollHeight; }")
    dialog.screenshot(path=str(artifacts / "rating-controls-390.png"))
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    assert page.url == origin

    filtered = url + "/me/library/?filter=favorite"
    page.goto(filtered)
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(
            path=str(artifacts / f"collection-before-{width}.png"), full_page=True
        )
    page.get_by_label("Тип", exact=True).select_option("film")
    page.get_by_label("Сортировка", exact=True).select_option("rating")
    page.get_by_role("button", name="Применить").click()
    page.wait_for_url("**/me/library/?filter=favorite&kind=film&sort=rating")
    filtered = page.url
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(
            path=str(artifacts / f"collection-sorted-{width}.png"), full_page=True
        )
    button = page.get_by_role("button", name="Избранное", exact=True)
    button.click()
    expect(page.get_by_label("Сортировка", exact=True)).to_have_value("rating")
    expect(page.get_by_role("heading", name="Моя библиотека")).to_be_focused()
    expect(page.get_by_text("Здесь пока пусто.", exact=False)).to_be_visible()
    assert page.url == filtered
