const share = document.querySelector("[data-share-profile]");
share?.addEventListener("click", async () => {
  const status = document.querySelector("[data-share-status]");
  try {
    await navigator.clipboard.writeText(share.dataset.shareProfile);
    status.textContent = "Ссылка скопирована.";
  } catch {
    const fallback = document.querySelector("[data-share-fallback]");
    fallback.hidden = false;
    fallback.focus();
    fallback.select();
    status.textContent = "Скопируйте ссылку из поля.";
  }
});
