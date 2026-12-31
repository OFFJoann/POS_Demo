/**
 * app.js - JavaScript principal del Sistema de Facturación
 *
 * Funcionalidades:
 * - Inicialización de DataTables
 * - Confirmaciones con SweetAlert2
 * - Búsquedas instantáneas
 * - Actualización de mesas en tiempo real
 */

(function() {
    'use strict';

    // ─── Inicialización global ────────────────────────────────────
    $(document).ready(function() {

        // Mover modales al body: evita que contenedores con z-index, transform u
        // overflow los dejen por debajo del backdrop o recorten su contenido.
        document.querySelectorAll('.modal').forEach(function(modal) {
            if (modal.parentElement !== document.body) {
                document.body.appendChild(modal);
            }
        });

        // Inicializar DataTables en tablas con clase .datatable
        initDataTables();

        // Configurar confirmaciones para botones de eliminar
        setupDeleteConfirmations();

        // Configurar auto-refresh de mesas cada 10 segundos
        setupTableAutoRefresh();

        // Inicializar tooltips de Bootstrap
        initTooltips();

        // Campos de dinero con puntos de miles (data-miles)
        initCamposMiles();

    });

    // ─── DataTables ───────────────────────────────────────────────
    function initDataTables() {
        if (typeof $.fn.DataTable !== 'undefined') {
            $('.datatable').each(function() {
                if (!$(this).hasClass('dataTable')) {
                    $(this).DataTable({
                        language: {
                            sProcessing: 'Procesando...',
                            sLengthMenu: 'Mostrar _MENU_ registros',
                            sZeroRecords: 'No se encontraron resultados',
                            sEmptyTable: 'Ningún dato disponible en esta tabla',
                            sInfo: 'Mostrando registros del _START_ al _END_ de un total de _TOTAL_ registros',
                            sInfoEmpty: 'Mostrando registros del 0 al 0 de un total de 0 registros',
                            sInfoFiltered: '(filtrado de un total de _MAX_ registros)',
                            sInfoPostFix: '',
                            sSearch: 'Buscar:',
                            sUrl: '',
                            sInfoThousands: ',',
                            sLoadingRecords: 'Cargando...',
                            oPaginate: {
                                sFirst: 'Primero',
                                sLast: 'Último',
                                sNext: 'Siguiente',
                                sPrevious: 'Anterior'
                            },
                            oAria: {
                                sSortAscending: ': Activar para ordenar la columna de manera ascendente',
                                sSortDescending: ': Activar para ordenar la columna de manera descendente'
                            }
                        },
                        pageLength: 25,
                        responsive: true,
                        autoWidth: false,
                        order: []
                    });
                }
            });
        }
    }

    // ─── Confirmaciones de eliminación ────────────────────────────
    function setupDeleteConfirmations() {
        $('[data-confirm]').on('click', function(e) {
            e.preventDefault();
            var message = $(this).data('confirm') || '¿Estás seguro?';
            var href = $(this).attr('href');

            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    title: '¿Estás seguro?',
                    text: message,
                    icon: 'warning',
                    showCancelButton: true,
                    confirmButtonColor: '#dc3545',
                    cancelButtonColor: '#6c757d',
                    confirmButtonText: 'Sí, eliminar',
                    cancelButtonText: 'Cancelar'
                }).then(function(result) {
                    if (result.isConfirmed) {
                        window.location.href = window.demoUrl ? window.demoUrl(href) : href;
                    }
                });
            } else {
                if (confirm(message)) {
                    window.location.href = window.demoUrl ? window.demoUrl(href) : href;
                }
            }
        });
    }

    // ─── Auto-refresh de mesas (cada 10 segundos) ────────────────
    function setupTableAutoRefresh() {
        var container = $('#contenedor-mesas, #contenedor-cajas');
        if (container.length === 0) return;

        function refreshMesas() {
            if (window.__DEMO_SESSION_EXPIRED) return;
            $.ajax({
                url: '/mesas/estado/',
                method: 'GET',
                dataType: 'json',
                success: function(data) {
                    if (data.mesas) {
                        data.mesas.forEach(function(mesa) {
                            var card = container.find('[data-mesa-id="' + mesa.id + '"]');
                            if (card.length) {
                                // Actualizar estado visual
                                card.removeClass('mesa-libre mesa-asignada mesa-activo mesa-parcial mesa-pagada mesa-cerrada')
                                    .addClass('mesa-' + mesa.estado);
                                card.find('.mesa-estado-badge span')
                                    .removeClass('estado-libre estado-asignada estado-activo estado-parcial estado-pagada estado-cerrada')
                                    .addClass('estado-' + mesa.estado)
                                    .text(mesa.estado_display);
                            }
                        });
                    }
                }
            });
        }

        // Actualizar cada 10 segundos
        setInterval(refreshMesas, 10000);
    }

    // ─── Tooltips ─────────────────────────────────────────────────
    function initTooltips() {
        if (typeof bootstrap !== 'undefined' && bootstrap.Tooltip) {
            var tooltipTriggerList = [].slice.call(
                document.querySelectorAll('[data-bs-toggle="tooltip"]')
            );
            tooltipTriggerList.map(function(el) {
                return new bootstrap.Tooltip(el);
            });
        }
    }

    // ─── Mostrar mensajes flash como SweetAlert ───────────────────
    function showFlashMessages() {
        var messages = window._flashMessages || [];
        if (messages.length > 0 && typeof Swal !== 'undefined') {
            messages.forEach(function(msg) {
                Swal.fire({
                    icon: msg.tags === 'error' ? 'error' :
                          msg.tags === 'warning' ? 'warning' :
                          msg.tags === 'success' ? 'success' : 'info',
                    title: msg.message,
                    timer: 3000,
                    showConfirmButton: false,
                    toast: true,
                    position: 'top-end'
                });
            });
        }
    }

    // ─── Campos de dinero con puntos de miles ─────────────────────
    // Un <input type="text" data-miles> muestra el valor como 1.250.000
    // (coma para centavos: 3.333,34) mientras se escribe. Al enviar el
    // formulario el valor viaja limpio (1250000 / 3333.34) para Django.

    // Texto escrito por el usuario -> "1.250.000" o "3.333,3".
    function formatearMiles(texto) {
        texto = String(texto).replace(/[^\d,]/g, '');
        var coma = texto.indexOf(',');
        var entero = coma === -1 ? texto : texto.slice(0, coma);
        var decimales = coma === -1 ? null : texto.slice(coma + 1).replace(/,/g, '').slice(0, 2);
        entero = entero.replace(/^0+(?=\d)/, '');
        entero = entero.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        if (decimales !== null) {
            return (entero || '0') + ',' + decimales;
        }
        return entero;
    }

    // Valor que llega del servidor ("15000.00" o "15000,00") -> "15.000".
    function desdeServidor(valor) {
        valor = String(valor || '').trim();
        if (!valor) return '';
        if (valor.indexOf(',') !== -1) {
            valor = valor.replace(/\./g, '').replace(',', '.');
        }
        var n = parseFloat(valor);
        if (isNaN(n)) return '';
        var partes = n.toFixed(2).split('.');
        return formatearMiles(partes[0] + (partes[1] === '00' ? '' : ',' + partes[1]));
    }

    // "1.250.000,5" -> "1250000.5"
    function limpiarMiles(texto) {
        return String(texto).replace(/\./g, '').replace(',', '.');
    }

    function initCamposMiles(raiz) {
        (raiz || document).querySelectorAll('input[data-miles]:not([data-miles-listo])').forEach(function (input) {
            input.setAttribute('data-miles-listo', '1');
            input.value = desdeServidor(input.value);

            input.addEventListener('input', function () {
                // Conserva el cursor contando los dígitos/coma a su izquierda.
                var pos = input.selectionStart || 0;
                var antes = input.value.slice(0, pos).replace(/[^\d,]/g, '').length;
                input.value = formatearMiles(input.value);
                var i = 0, cuenta = 0;
                while (i < input.value.length && cuenta < antes) {
                    if (/[\d,]/.test(input.value[i])) cuenta++;
                    i++;
                }
                input.setSelectionRange(i, i);
            });
        });
    }

    // Al enviar, todos los campos con miles pasan a número limpio.
    document.addEventListener('submit', function (e) {
        e.target.querySelectorAll('input[data-miles]').forEach(function (input) {
            input.value = limpiarMiles(input.value);
        });
    }, true);

    window.initCamposMiles = initCamposMiles;

})();

/* ============================================================
   Detalle de fila en modal (solo útil en móvil, funciona siempre)
   Usa celdas con data-label dentro del <tr>.
   ============================================================ */
(function () {
    function escapeHtml(s) {
        return String(s ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }
    function cellValue(td) {
        if (!td) return '';
        var v = td.getAttribute('data-value');
        if (v !== null) return v.trim();
        // prefer text; keep badges/icons meaningful
        var clone = td.cloneNode(true);
        clone.querySelectorAll('.js-row-detail, .btn-row-detail, [data-no-detail]').forEach(function(n){ n.remove(); });
        // if it contains only an image, show alt/src hint
        var img = clone.querySelector('img');
        if (img && clone.textContent.trim() === '') {
            return '<img src="' + escapeHtml(img.getAttribute('src') || '') + '" alt="' + escapeHtml(img.getAttribute('alt') || '') + '" style="max-width:120px;max-height:120px;object-fit:contain;border-radius:8px;">';
        }
        // preserve badges/html simple
        var html = clone.innerHTML.trim();
        var text = clone.textContent.replace(/\s+/g, ' ').trim();
        if (!text && !html) return '<span class="text-muted">—</span>';
        // if html has badge/span formatting, keep html but sanitize minimally by using existing DOM
        if (/<(span|strong|b|em|small|a|div|br|i|img)\b/i.test(html)) return html;
        return escapeHtml(text);
    }
    function openRowDetail(btn) {
        var tr = btn.closest('tr');
        if (!tr) return;
        var table = tr.closest('table');
        var title = btn.getAttribute('data-detail-title') || 'Detalle';
        var body = document.getElementById('modalDetalleFilaBody');
        var titleEl = document.getElementById('modalDetalleFilaTitulo');
        if (!body || !titleEl) return;
        titleEl.innerHTML = '<i class="bi bi-card-list me-2"></i>' + escapeHtml(title);

        var cells = Array.prototype.slice.call(tr.querySelectorAll('td[data-label]'));
        // fallback: use th headers
        if (cells.length === 0 && table) {
            var headers = Array.prototype.slice.call(table.querySelectorAll('thead th')).map(function(th){
                return th.textContent.replace(/\s+/g,' ').trim();
            });
            cells = Array.prototype.slice.call(tr.children).map(function(td, i){
                if (!td.getAttribute('data-label') && headers[i]) td.setAttribute('data-label', headers[i]);
                return td;
            }).filter(function(td){ return td.getAttribute('data-label'); });
        }

        var rows = [];
        cells.forEach(function (td) {
            var label = td.getAttribute('data-label');
            if (!label) return;
            if (td.classList.contains('mobile-detail-skip')) return;
            var val = cellValue(td);
            if (val === '' ) val = '<span class="text-muted">—</span>';
            rows.push('<tr><th class="text-muted fw-semibold align-top" style="width:42%;white-space:normal;">' + escapeHtml(label) + '</th><td style="white-space:normal;word-break:break-word;">' + val + '</td></tr>');
        });
        // include actions if present
        var actions = tr.querySelector('td[data-label="Acciones"], td[data-detail-actions]');
        if (actions) {
            var act = actions.cloneNode(true);
            act.querySelectorAll('.js-row-detail').forEach(function(n){ n.remove(); });
            var actHtml = act.innerHTML.trim();
            if (actHtml) {
                rows.push('<tr><th class="text-muted fw-semibold align-top">Acciones</th><td><div class="d-flex flex-wrap gap-2">' + actHtml + '</div></td></tr>');
            }
        }
        body.innerHTML = rows.join('') || '<tr><td class="text-muted p-3">Sin detalle.</td></tr>';
        var modalEl = document.getElementById('modalDetalleFila');
        if (modalEl && window.bootstrap) {
            window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
        }
    }

    document.addEventListener('click', function (e) {
        var btn = e.target.closest('.js-row-detail');
        if (!btn) return;
        e.preventDefault();
        openRowDetail(btn);
    });
})();
