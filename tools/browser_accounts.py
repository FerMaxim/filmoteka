from email import policy
from email.parser import BytesParser
from pathlib import Path
import subprocess
import sys
import os

from tools.browser_auth_layout import assert_primary_button_centered


def check_accounts(page, url, artifacts):
    inbox = Path(os.environ["FILMOTEKA_BROWSER_INBOX"])
    address = "browser-new@example.invalid"
    origin = url + "/catalog/?page=1"
    page.goto(origin)
    page.get_by_role("link", name="Моя библиотека").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Регистрация").click()

    def send_and_open(mode):
        existing = set(inbox.glob("*.log"))
        dialog.get_by_label("Электронная почта").fill(address)
        for width in [390, 1440]:
            page.set_viewport_size({"width": width, "height": 960})
            assert_primary_button_centered(
                dialog.get_by_role("button", name="Получить ссылку")
            )
            page.screenshot(path=str(artifacts / f"guest-{mode}-{width}.png"))
        dialog.get_by_role("button", name="Получить ссылку").click()
        dialog.get_by_role("status").get_by_text(
            "Если запрос доступен", exact=False
        ).wait_for()
        subprocess.run(
            [sys.executable, "manage.py", "deliver_account_mail"],
            check=True,
            timeout=20,
        )
        (message,) = set(inbox.glob("*.log")) - existing
        body = (
            BytesParser(policy=policy.default)
            .parsebytes(message.read_bytes())
            .get_content()
        )
        link = next(
            line
            for line in body.splitlines()
            if line.startswith(url + "/accounts/finish/#")
        )
        page.goto(link)
        proof = page.get_by_role("button", name="Продолжить")
        for width in [390, 1440]:
            page.set_viewport_size({"width": width, "height": 960})
            assert_primary_button_centered(proof)
        proof.click()
        finish = page.get_by_role(
            "button",
            name="Создать аккаунт" if mode == "register" else "Сохранить пароль",
        )
        for width in [390, 1440]:
            page.set_viewport_size({"width": width, "height": 960})
            assert_primary_button_centered(finish)
            page.screenshot(path=str(artifacts / f"finish-{mode}-{width}.png"))

    send_and_open("register")
    page.get_by_role("main").get_by_label("Логин").fill("browser-registered")
    page.locator("[name=new_password1]").fill("Paper-Cinema-739!")
    page.locator("[name=new_password2]").fill("Paper-Cinema-739!")
    page.get_by_role("button", name="Создать аккаунт").click()
    page.wait_for_url(origin)
    page.get_by_role("button", name="Выйти").click()
    page.goto(origin)
    page.get_by_role("link", name="Войти", exact=True).click()
    dialog.get_by_role("button", name="Забыли пароль?").click()
    send_and_open("reset")
    page.locator("[name=new_password1]").fill("Blue-Screen-842!")
    page.locator("[name=new_password2]").fill("Blue-Screen-842!")
    page.get_by_role("button", name="Сохранить пароль").click()
    page.locator("main input[name=username]").fill("browser-registered")
    page.locator("main input[name=password]").fill("Blue-Screen-842!")
    page.locator("main button[type=submit]").click()
    page.wait_for_url(origin)
    page.get_by_role("button", name="Выйти").click()
