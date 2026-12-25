if ('serviceWorker' in navigator) {
  const scriptEl = document.currentScript;
  const swSrc = (scriptEl && scriptEl.dataset && scriptEl.dataset.swSrc) || '/qr/sw.js';
  const swScope = (scriptEl && scriptEl.dataset && scriptEl.dataset.swScope) || '/qr/';
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(swSrc, { scope: swScope }).catch(() => {});
  });
}
