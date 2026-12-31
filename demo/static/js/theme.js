/* Demo: siempre modo oscuro (sin persistencia) */
(function () {
  function applyDark() {
    document.documentElement.setAttribute('data-theme', 'dark');
    document.documentElement.setAttribute('data-bs-theme', 'dark');
    var label = document.getElementById('themeCurrentLabel');
    if (label) label.textContent = 'Oscuro';
    var icon = document.getElementById('themeCurrentIcon');
    if (icon) icon.className = 'bi bi-moon-stars';
  }
  window.POSTheme = { apply: applyDark, get: function(){ return 'dark'; } };
  applyDark();
  document.addEventListener('DOMContentLoaded', applyDark);
})();
