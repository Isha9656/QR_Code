if ('serviceWorker' in navigator) {
  const scriptSrc = document.currentScript && document.currentScript.src;
  const scopeUrl = scriptSrc ? new URL('./', scriptSrc) : new URL('/qr/', window.location.origin);
  const swUrl = new URL('sw.js', scopeUrl);
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(swUrl.pathname, { scope: scopeUrl.pathname }).catch(() => {});
  });
}
