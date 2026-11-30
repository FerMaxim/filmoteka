const dialog = document.querySelector("[data-rating-dialog]");
const opener = document.querySelector("[data-open-rating]");
if (dialog && opener) {
  opener.addEventListener("click", () => dialog.showModal());
  dialog.querySelector("[data-close-rating]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => opener.focus({ preventScroll: true }));
}

function applyState(section, state) {
  for (const input of section.querySelectorAll('input[name="version"]')) {
    input.value = state.version;
  }
  if (!state.marks) return;
  for (const button of section.querySelectorAll('button[name="mark"]')) {
    button.setAttribute("aria-pressed", String(state.marks[button.value]));
  }
}

function removeFilteredCard(section, state) {
  const list = section.closest("[data-library-filter]");
  const filter = list?.dataset.libraryFilter;
  if (!list || !(filter ? state.marks?.[filter] === false : !state.in_library)) return;
  const next = section.nextElementSibling || section.previousElementSibling;
  const focus = next?.querySelector("h2 a") || document.querySelector("#library-heading");
  focus.focus({ preventScroll: true });
  section.remove();
  if (!list.childElementCount) document.querySelector("[data-library-empty]").hidden = false;
}

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches("[data-mark-form], [data-rating-form]")) return;
  event.preventDefault();
  const section = form.closest("[data-personal]");
  if (section.hasAttribute("aria-busy")) return;
  const status = form.querySelector("[data-rating-status]") ||
    section.querySelector("[data-library-status]") ||
    document.querySelector("[data-library-status]");
  const body = new FormData(form);
  const mark = form.hasAttribute("data-mark-form");
  if (mark) {
    const button = event.submitter;
    if (!button) return;
    body.set("mark", button.value);
    body.set("value", String(button.getAttribute("aria-pressed") !== "true"));
  }
  section.setAttribute("aria-busy", "true");
  status.textContent = "";
  try {
    const response = await fetch(form.action, {
      method: "POST", body, credentials: "same-origin", redirect: "error",
    });
    const state = await response.json();
    if (response.status === 409) {
      applyState(section, state);
      status.textContent = mark
        ? "Отметки изменились в другой вкладке. Проверьте их и повторите действие."
        : "Оценка изменилась в другой вкладке. Повторное сохранение заменит её вашими введёнными значениями.";
      return;
    }
    if (!response.ok) {
      status.textContent = state.error || "Изменение не сохранилось. Попробуйте ещё раз.";
      return;
    }
    applyState(section, state);
    if (mark) {
      status.textContent = "Отметка обновлена.";
      removeFilteredCard(section, state);
    } else {
      form.querySelector("[data-total]").value = state.total.replace(".", ",");
      section.querySelector("[data-rating-summary]").textContent = state.total.replace(".", ",") + " / 10";
      status.textContent = "Оценка сохранена.";
    }
  } catch {
    status.textContent = "Изменение не сохранилось. Проверьте вход и попробуйте ещё раз.";
  } finally {
    section.removeAttribute("aria-busy");
  }
});
