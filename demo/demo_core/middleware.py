"""
Middleware del estado temporal por visitante.

1. Resuelve o crea un estado en memoria RAM identificado por el token `dk` que
   viaja en los enlaces, formularios y peticiones internas (nunca en cookies).
2. Fija `request.user` (administrador ficticio del estado), `request._messages`
   y el contexto thread-local que enruta la base de datos SQLite en memoria y
   la carpeta temporal de archivos multimedia.
3. Serializa con un lock por visitante la ejecución de vistas contra su SQLite
   en RAM y cierra la conexión al terminar para que ningún hilo reutilice la
   base de datos de otro visitante.
4. Reescribe `href`, `action` y `Location` internos para propagar `dk`, inyecta
   el script puente en `<head>` que limpia la barra de direcciones (para que F5
   reinicie los datos de semilla) y propaga `dk` en fetch/XHR/formularios.
5. Elimina TODAS las cookies (`Set-Cookie`) y desactiva caché de páginas HTML.
"""
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.db import connections
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse

from demo_core.messages import DemoMessageStorage
from demo_core.runtime import (
    create_state,
    get_current_state,
    get_state_by_token,
    set_current_state,
)


def add_dk_to_url(url, dk, fallback_path=None):
    if url is None:
        url = ''
    url = url.strip()
    if not url:
        if fallback_path:
            url = fallback_path
        else:
            return url
    low = url.lower()
    if low.startswith(('#', 'javascript:', 'mailto:', 'tel:', 'data:', 'http://', 'https://', '//')):
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.scheme or parts.netloc:
        return url
    if not parts.path.startswith('/'):
        return url
    if parts.path.startswith('/static/') or parts.path == '/healthz/':
        return url
    qs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != 'dk']
    if dk:
        qs.append(('dk', dk))
    new_query = urlencode(qs)
    return urlunsplit(('', '', parts.path, new_query, parts.fragment))


ATTR_RE = re.compile(
    r'(?<![\w:-])(href|action|formaction)\s*=\s*("([^"]*)"|\'([^\']*)\')',
    re.IGNORECASE,
)
SRC_MEDIA_RE = re.compile(
    r'(?<![\w:-])src\s*=\s*("(/media/[^"]*)"|\'(/media/[^\']*)\')',
    re.IGNORECASE,
)
HEAD_RE = re.compile(r'<head\b[^>]*>', re.IGNORECASE)


def _script_bootstrap(dk):
    dk_json = json.dumps(dk)
    return (
        '<script>\n'
        '(function() {\n'
        f'  window.DEMO_DK = {dk_json};\n'
        '  window.demoUrl = function(u) {\n'
        '    try {\n'
        '      if (u === null || u === undefined || u === "") { u = window.location.pathname + window.location.search; }\n'
        '      u = String(u);\n'
        '      if (/^(#|javascript:|mailto:|tel:|data:)/i.test(u)) return u;\n'
        '      var url = new URL(u, window.location.origin);\n'
        '      if (url.origin !== window.location.origin) return u;\n'
        '      if (window.DEMO_DK && url.pathname.indexOf("/static/") !== 0 && url.pathname !== "/healthz/") {\n'
        '        url.searchParams.set("dk", window.DEMO_DK);\n'
        '      }\n'
        '      return url.pathname + url.search + url.hash;\n'
        '    } catch (e) { return u; }\n'
        '  };\n'
        '  window.demoCleanUrl = function() {\n'
        '    try {\n'
        '      var url = new URL(window.location.href);\n'
        '      if (url.searchParams.has("dk")) {\n'
        '        url.searchParams.delete("dk");\n'
        '        window.history.replaceState(null, document.title, url.pathname + url.search + url.hash);\n'
        '      }\n'
        '    } catch (e) {}\n'
        '  };\n'
        '  window.demoCleanUrl();\n'
        '  window.__DEMO_SESSION_EXPIRED = false;\n'
        '  window.demoSessionExpired = function() {\n'
        '    if (window.__DEMO_SESSION_EXPIRED) return;\n'
        '    window.__DEMO_SESSION_EXPIRED = true;\n'
        '    try { if (window.Swal && Swal.isVisible && Swal.isVisible()) Swal.close(); } catch (e) {}\n'
        '    try {\n'
        '      var b = document.createElement("div");\n'
        '      b.setAttribute("role", "status");\n'
        '      b.style.cssText = "position:fixed;top:14px;left:50%;transform:translateX(-50%);z-index:99999;background:#f59e0b;color:#111827;padding:12px 20px;border-radius:12px;font-weight:700;box-shadow:0 8px 30px rgba(0,0,0,.35);max-width:92vw;text-align:center;font-family:sans-serif;";\n'
        '      b.textContent = "La sesión temporal de la demo se reinició. Cargando datos frescos...";\n'
        '      (document.body || document.documentElement).appendChild(b);\n'
        '    } catch (e) {}\n'
        '    setTimeout(function() { window.location.replace("/mesas/"); }, 1200);\n'
        '  };\n'
        '  var origFetch = window.fetch;\n'
        '  if (origFetch) {\n'
        '    window.fetch = function(input, init) {\n'
        '      try {\n'
        '        if (typeof input === "string" || input instanceof URL) {\n'
        '          input = window.demoUrl(input);\n'
        '        } else if (input && input.url) {\n'
        '          input = new Request(window.demoUrl(input.url), input);\n'
        '        }\n'
        '      } catch (e) {}\n'
        '      return origFetch.call(this, input, init).then(function(resp) {\n'
        '        if (resp && resp.status === 409) { window.demoSessionExpired(); }\n'
        '        return resp;\n'
        '      }, function(err) { throw err; });\n'
        '    };\n'
        '  }\n'
        '  var origOpen = window.XMLHttpRequest && window.XMLHttpRequest.prototype.open;\n'
        '  if (origOpen) {\n'
        '    window.XMLHttpRequest.prototype.open = function(method, url) {\n'
        '      var args = Array.prototype.slice.call(arguments);\n'
        '      var xhr = this;\n'
        '      try { args[1] = window.demoUrl(url); } catch (e) {}\n'
        '      try {\n'
        '        if (!xhr.__demo409Bound) {\n'
        '          xhr.__demo409Bound = true;\n'
        '          xhr.addEventListener("loadend", function() {\n'
        '            if (xhr.status === 409) { window.demoSessionExpired(); }\n'
        '          });\n'
        '        }\n'
        '      } catch (e) {}\n'
        '      return origOpen.apply(this, args);\n'
        '    };\n'
        '  }\n'
        '  var origWinOpen = window.open;\n'
        '  if (origWinOpen) {\n'
        '    window.open = function(url, target, features) {\n'
        '      try { if (url) url = window.demoUrl(url); } catch (e) {}\n'
        '      return origWinOpen.call(window, url, target, features);\n'
        '    };\n'
        '  }\n'
        '  document.addEventListener("submit", function(ev) {\n'
        '    var f = ev.target;\n'
        '    if (!f || !f.getAttribute) return;\n'
        '    try {\n'
        '      var action = f.getAttribute("action");\n'
        '      if (action === null || action === "") {\n'
        '        f.setAttribute("action", window.demoUrl(window.location.pathname + window.location.search));\n'
        '      } else {\n'
        '        f.setAttribute("action", window.demoUrl(action));\n'
        '      }\n'
        '      if (ev.submitter && ev.submitter.getAttribute && ev.submitter.getAttribute("formaction")) {\n'
        '        ev.submitter.setAttribute("formaction", window.demoUrl(ev.submitter.getAttribute("formaction")));\n'
        '      }\n'
        '    } catch (e) {}\n'
        '  }, true);\n'
        '  document.addEventListener("click", function(ev) {\n'
        '    var el = ev.target;\n'
        '    while (el && el.tagName !== "A") el = el.parentNode;\n'
        '    if (!el) return;\n'
        '    try {\n'
        '      var href = el.getAttribute("href");\n'
        '      if (href && !/^(#|javascript:|mailto:|tel:|data:|https?:\\/\\/)/i.test(href)) {\n'
        '        el.setAttribute("href", window.demoUrl(el.href || href));\n'
        '      }\n'
        '    } catch (e) {}\n'
        '  }, true);\n'
        '  if (document.readyState === "loading") {\n'
        '    document.addEventListener("DOMContentLoaded", window.demoCleanUrl);\n'
        '  }\n'
        '})();\n'
        '</script>\n'
    )


class DemoStateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def _is_ajax_like(self, request):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return True
        fetch_mode = request.headers.get('Sec-Fetch-Mode', '')
        if fetch_mode in ('cors', 'websocket'):
            return True
        accept = request.headers.get('Accept', '')
        if accept and 'text/html' not in accept and 'application/json' in accept:
            return True
        return False

    def _clean_response_headers(self, request, response, is_html_page):
        # Cero cookies, siempre.
        try:
            response.cookies.clear()
        except Exception:
            pass
        response.headers.pop('Set-Cookie', None)
        if not request.path.startswith('/static/'):
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
        return response

    def _postprocess(self, request, response, dk):
        # Propagar dk en redirecciones internas.
        location = response.get('Location')
        if location and 300 <= response.status_code < 400:
            if location.startswith('/') and not location.startswith('//'):
                response['Location'] = add_dk_to_url(location, dk)

        is_html = False
        ctype = response.get('Content-Type', '')
        if (
            dk
            and response.status_code == 200
            and 'text/html' in ctype.lower()
            and not getattr(response, 'streaming', False)
            and not response.get('Content-Encoding')
            and hasattr(response, 'content')
        ):
            is_html = True

        self._clean_response_headers(request, response, is_html)

        if not is_html:
            return response

        charset = response.charset or 'utf-8'
        html = response.content.decode(charset, errors='replace')
        fallback_path = request.get_full_path()

        def repl(match):
            attr = match.group(1)
            quote = match.group(2)[0]
            value = match.group(3) if match.group(3) is not None else match.group(4)
            low = value.lower().strip()
            if low.startswith(('#', 'javascript:', 'mailto:', 'tel:', 'data:', 'http://', 'https://', '//')):
                return match.group(0)
            target = value
            if value.startswith('?'):
                target = (request.path or '/') + value
            elif value and not value.startswith('/'):
                from urllib.parse import urljoin
                target = urljoin(request.path or '/', value)
            elif not value:
                target = fallback_path
            new_val = add_dk_to_url(target, dk, fallback_path=fallback_path)
            return f'{attr}={quote}{new_val}{quote}'

        html = ATTR_RE.sub(repl, html)

        def repl_src(m):
            inner = m.group(2) if m.group(2) is not None else m.group(3)
            quote = m.group(1)[0]
            return f'src={quote}{add_dk_to_url(inner, dk)}{quote}'

        html = SRC_MEDIA_RE.sub(repl_src, html)

        script = _script_bootstrap(dk)
        m_head = HEAD_RE.search(html)
        if m_head:
            pos = m_head.end()
            html = html[:pos] + '\n' + script + html[pos:]
        else:
            html = script + html

        response.content = html.encode(charset)
        if 'Content-Length' in response.headers:
            response.headers['Content-Length'] = str(len(response.content))
        return response

    def __call__(self, request):
        path = request.path

        # Estáticos, salud y favicon nunca crean estado de visitante.
        if path.startswith('/static/') or path == '/healthz/' or path == '/favicon.ico':
            if path == '/favicon.ico':
                resp = HttpResponse(status=204)
                return self._clean_response_headers(request, resp, False)
            response = self.get_response(request)
            return self._clean_response_headers(request, response, False)

        token = request.GET.get('dk')
        if not token and request.method == 'POST' and request.content_type == 'application/x-www-form-urlencoded':
            try:
                token = request.POST.get('dk')
            except Exception:
                token = None

        state = get_state_by_token(token)
        if state is None:
            # Recursos multimedia sin dk (p. ej. logo en img directa): se sirven
            # desde la plantilla sin crear un estado nuevo.
            if path.startswith('/media/'):
                prev = get_current_state()
                set_current_state(None)
                request.user = AnonymousUser()
                request.demo_state = None
                request.demo_dk = ''
                try:
                    response = self.get_response(request)
                finally:
                    set_current_state(prev)
                return self._clean_response_headers(request, response, False)

            # Peticiones AJAX sin token válido no deben crear bases infinitas.
            if token is not None and self._is_ajax_like(request):
                resp = JsonResponse(
                    {
                        'ok': False,
                        'session_expired': True,
                        'error': 'La sesión temporal expiró. Recarga la página.',
                    },
                    status=409,
                )
                return self._clean_response_headers(request, resp, False)
            if self._is_ajax_like(request):
                resp = JsonResponse(
                    {
                        'ok': False,
                        'session_expired': True,
                        'error': 'Falta identificador temporal de demostración.',
                    },
                    status=409,
                )
                return self._clean_response_headers(request, resp, False)

            # Un formulario normal con token viejo/inexistente NO debe ejecutarse
            # sobre la base semilla recién creada (podría cobrar otro pedido).
            if token is not None and request.method not in ('GET', 'HEAD'):
                resp = HttpResponseRedirect('/mesas/')
                return self._clean_response_headers(request, resp, False)

            invalid_token_get = token is not None
            state = create_state()
        else:
            invalid_token_get = False

        dk = state.dk
        prev_state = get_current_state()
        with state.lock:
            state.touch()
            set_current_state(state)
            try:
                user = User.objects.select_related('vendedor').filter(pk=state.user_id).first()
                if user is None:
                    user = User.objects.select_related('vendedor').filter(is_superuser=True).first()
                    if user is None:
                        user = User.objects.select_related('vendedor').first()
                    if user is not None:
                        state.user_id = user.pk
                request.user = user if user is not None else AnonymousUser()
                request.demo_state = state
                request.demo_dk = dk
                request._messages = DemoMessageStorage(request, state)
                try:
                    response = self.get_response(request)
                finally:
                    try:
                        request._messages.update(response)
                    except Exception:
                        pass
            finally:
                connections['default'].close()
                set_current_state(prev_state)

        # Si la pestaña tenía un dk de antes de un reinicio y la URL ya no existe
        # en la semilla (p. ej. un pedido creado por el usuario), no dejarla en un
        # 404 sin script puente: volver a /mesas/ con estado fresco y limpio.
        if invalid_token_get and response.status_code >= 400:
            resp = HttpResponseRedirect('/mesas/')
            return self._clean_response_headers(request, resp, False)

        return self._postprocess(request, response, dk)
