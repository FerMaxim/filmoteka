function revealPoster(image) {
  if (image.matches?.('.catalog-poster img') && image.complete && image.naturalWidth) {
    image.hidden = false;
  }
}

document.addEventListener('load', event => revealPoster(event.target), true);
document.querySelectorAll('.catalog-poster img').forEach(revealPoster);

const target = document.querySelector('#external-results');
if (target) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch(target.dataset.source, {credentials: 'same-origin', signal: controller.signal});
    if (!response.ok || response.redirected) throw new Error('Unavailable');
    target.innerHTML = await response.text();
    target.querySelectorAll('.catalog-poster img').forEach(revealPoster);
  } catch {
    target.textContent = 'Внешний поиск временно недоступен. Локальные произведения доступны.';
  } finally { clearTimeout(timer); }
}
