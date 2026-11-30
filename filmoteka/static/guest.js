const dialog = document.querySelector("#guest-dialog");
const title = dialog.querySelector("h2");
const titles = { login: "Вход в аккаунт", register: "Создать аккаунт", reset: "Восстановить пароль" };
const mail = dialog.querySelector("#auth-mail");
const status = dialog.querySelector("#auth-status");
let generation = 0;

function selectMode(mode) {
  generation++;
  title.textContent = titles[mode];
  dialog.querySelector("#guest-login").hidden = mode !== "login";
  mail.hidden = mode === "login";
  status.textContent = "";
  if (mail.querySelector("form")) {
    mail.querySelector("[name=mode]").value = mode;
    mail.querySelector("#auth-help").textContent = mode === "register"
      ? "По ссылке из письма вы выберете логин и зададите пароль."
      : "Введите подтверждённую почту вашего аккаунта.";
  }
  for (const button of dialog.querySelectorAll(".auth-modes button"))
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
}

document.addEventListener("click", event => {
  const trigger = event.target.closest("[data-auth], #guest-dialog [data-mode]");
  if (!trigger) return;
  event.preventDefault();
  selectMode(trigger.dataset.auth || trigger.dataset.mode);
  if (!dialog.open) dialog.showModal();
  title.focus();
});

mail.querySelector("form")?.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const current = generation;
  const submit = form.querySelector("button");
  submit.disabled = true;
  try {
    const response = await fetch(form.action, { method: "POST", body: new FormData(form) });
    if (current === generation) status.textContent = response.ok
      ? "Если запрос доступен, письмо со ссылкой придёт на указанный адрес. Если письма нет, проверьте спам или повторите запрос позже."
      : "Не удалось отправить запрос. Проверьте адрес и попробуйте позже.";
  } catch {
    if (current === generation) status.textContent = "Нет связи с сервером. Повторите отправку.";
  } finally {
    submit.disabled = false;
  }
});
dialog.addEventListener("close", () => {
  generation++;
  dialog.querySelector("[name=password]").value = "";
});
