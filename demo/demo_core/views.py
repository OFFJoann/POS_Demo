"""Vistas exclusivas de la demo: redirección sin login, medios por visitante y outbox simulado."""
import mimetypes
import os

from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from demo_core.runtime import get_template_media_dir


def auth_redirect(request):
    """`/acceder/`, `/acceder/2fa/`, `/salir/` y logout admin entran directo a la app."""
    return redirect('dashboard')


def serve_media(request, name=''):
    state = getattr(request, 'demo_state', None)
    if state is not None:
        root = state.media_dir
    else:
        root = get_template_media_dir()
    root_real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root_real, name or ''))
    if not full.startswith(root_real + os.sep) or not os.path.isfile(full):
        raise Http404('Archivo no encontrado')
    content_type, _ = mimetypes.guess_type(full)
    fh = open(full, 'rb')
    resp = FileResponse(fh, content_type=content_type or 'application/octet-stream', as_attachment=False)
    resp['Cache-Control'] = 'no-store, private'
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


def outbox_view(request):
    state = getattr(request, 'demo_state', None)
    mensajes = list(reversed(state.outbox)) if state is not None else []
    return render(request, 'demo_core/outbox.html', {
        'mensajes_correo': mensajes,
        'titulo_pagina': 'Bandeja de correos simulados',
    })
