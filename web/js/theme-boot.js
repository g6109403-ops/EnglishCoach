// Applique le thème avant le premier rendu (évite le flash blanc en mode sombre).
(function () {
  try {
    var t = localStorage.getItem('theme') || 'auto';
    if (t === 'auto') t = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', t);
  } catch (e) { /* ignore */ }
})();
