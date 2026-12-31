(function () {
  'use strict';
  var POLL_MS = 5000;
  var modalEl = null;

  // Solo memoria en RAM de la pestaña actual (jamás localStorage/sessionStorage).
  var memoria = window.__demoSolicitudesAnunciadas = window.__demoSolicitudesAnunciadas || {};

  function cargarAnunciadas() {
    return Object.assign({}, memoria);
  }

  function guardarAnunciadas(obj) {
    memoria = obj;
    window.__demoSolicitudesAnunciadas = obj;
  }

  function obtenerPendientes(silencioso) {
    if (window.__DEMO_SESSION_EXPIRED) return;
    fetch('/mesas/solicitudes/pendientes/?_=' + Date.now(), {
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
      cache: 'no-store',
      credentials: 'omit'
    })
      .then(function (r) {
        if (r.status === 409) return null;
        return r.json();
      })
      .then(function (data) {
        if (!data || !data.solicitudes) return;
        var anunciadas = cargarAnunciadas();
        var hayNuevas = false;
        data.solicitudes.forEach(function (s) {
          var versionConocida = anunciadas[s.id];
          if (versionConocida === undefined) {
            if (!silencioso) hayNuevas = true;
          } else if (s.version > versionConocida && !silencioso) {
            hayNuevas = true;
          }
          anunciadas[s.id] = s.version;
        });
        guardarAnunciadas(anunciadas);
        renderizar(data.solicitudes);
        if (hayNuevas) mostrarModal();
      })
      .catch(function () {});
  }

  function renderizar(solicitudes) {
    var body = document.getElementById('solicitudesBody');
    if (!body) return;
    if (!solicitudes.length) {
      body.innerHTML = '<p class="text-muted text-center mb-0">No hay pedidos pendientes.</p>';
      return;
    }
    var html = '';
    solicitudes.forEach(function (s) {
      var items = '';
      s.items.forEach(function (i) {
        items += '<li>' + i.cantidad + ' × ' + i.producto + (i.cortesia ? ' 🎁' : '') + '</li>';
      });
      html += '<div class="card mb-2 border-warning">'
        + '<div class="card-header d-flex justify-content-between align-items-center py-2">'
        + '<strong>' + s.mesa + '</strong>'
        + '<small class="text-muted">' + s.updated_at + ' · ' + s.solicitante + '</small>'
        + '</div>'
        + '<div class="card-body py-2">'
        + (s.mensaje ? '<p class="small text-muted mb-2"><i class="bi bi-info-circle"></i> ' + s.mensaje + '</p>' : '')
        + '<ul class="mb-2">' + items + '</ul>'
        + '<button class="btn btn-success btn-sm w-100 btn-atender" data-id="' + s.id + '">'
        + '<i class="bi bi-check-lg"></i> Marcar atendida</button>'
        + '</div></div>';
    });
    body.innerHTML = html;
    var botones = body.querySelectorAll('.btn-atender');
    for (var i = 0; i < botones.length; i++) {
      botones[i].addEventListener('click', function () {
        atender(this.getAttribute('data-id'));
      });
    }
  }

  function atender(id) {
    if (window.__DEMO_SESSION_EXPIRED) return;
    var fd = new FormData();
    fetch('/mesas/solicitudes/' + id + '/atender/', {
      method: 'POST',
      headers: {
        'X-Requested-With': 'XMLHttpRequest'
      },
      credentials: 'omit',
      body: fd
    })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (data.ok) {
        var anunciadas = cargarAnunciadas();
        delete anunciadas[id];
        guardarAnunciadas(anunciadas);
        obtenerPendientes(true);
      }
    });
  }

  function mostrarModal() {
    if (!modalEl) modalEl = document.getElementById('modalSolicitudes');
    if (!modalEl) return;
    var m = bootstrap.Modal.getOrCreateInstance(modalEl);
    m.show();
  }

  document.addEventListener('DOMContentLoaded', function () {
    modalEl = document.getElementById('modalSolicitudes');
    obtenerPendientes(true);
    setInterval(function () { obtenerPendientes(false); }, POLL_MS);
  });
})();
