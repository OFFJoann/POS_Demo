"""
Gestión de estado temporal por visitante en memoria RAM.

Cada visitante obtiene:
  - Una base de datos SQLite en memoria (`mode=memory&cache=shared`) propia,
    clonada en caliente con `sqlite3.Connection.backup()` desde una plantilla
    semilla que también vive únicamente en memoria RAM.
  - Una conexión "keeper" abierta que mantiene viva la base de datos en RAM
    mientras el estado exista.
  - Un directorio temporal exclusivo para archivos multimedia subidos.
  - Una lista de mensajes flash y una bandeja de salida de correos simulados.

Nunca se escribe ningún archivo de base de datos en disco ni se usa ninguna
cookie de sesión o almacenamiento del navegador.
"""
import os
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

from django.conf import settings

_tls = threading.local()

_TEMPLATE_LOCK = threading.Lock()
_TEMPLATE_READY = False
_TEMPLATE_URI = None
_TEMPLATE_KEEPER = None
_TEMPLATE_MEDIA_DIR = None

_STATES_LOCK = threading.RLock()
_STATES = {}
_LAST_CLEANUP = 0.0

IDLE_DB_URI = 'file:pos_demo_idle?mode=memory&cache=shared'


def get_current_state():
    return getattr(_tls, 'state', None)


def set_current_state(state):
    _tls.state = state
    _tls.dk = state.dk if (state is not None and not state.closed) else ''


def get_current_dk():
    return getattr(_tls, 'dk', '') or ''


def current_db_key():
    override = getattr(_tls, 'db_uri_override', None)
    if override:
        return override
    state = get_current_state()
    if state is not None and not state.closed:
        return state.uri
    return IDLE_DB_URI


def current_db_uri():
    return current_db_key()


def fallback_media_root():
    path = os.path.join(tempfile.gettempdir(), 'pos_demo_fallback_media')
    return path


def current_media_root(create=True):
    override = getattr(_tls, 'media_root_override', None)
    if override:
        root = override
    else:
        state = get_current_state()
        if state is not None and not state.closed:
            root = state.media_dir
        else:
            root = fallback_media_root()
    if create:
        os.makedirs(root, exist_ok=True)
    return root


def get_template_media_dir():
    ensure_template()
    return _TEMPLATE_MEDIA_DIR


class VisitorState:
    """Estado aislado de un visitante."""

    def __init__(self):
        self.dk = secrets.token_urlsafe(32)
        self.uri = f'file:pos_demo_{uuid.uuid4().hex}?mode=memory&cache=shared'
        self.keeper = sqlite3.connect(
            self.uri,
            uri=True,
            check_same_thread=False,
            timeout=30,
            isolation_level=None,
        )
        self.media_dir = tempfile.mkdtemp(prefix='pos_demo_media_')
        self.lock = threading.RLock()
        self.messages = []
        self.outbox = []
        self.user_id = None
        self.created_at = time.time()
        self.last_access = time.monotonic()
        self.closed = False

    def touch(self):
        self.last_access = time.monotonic()

    def close_resources(self):
        try:
            self.keeper.close()
        except Exception:
            pass
        shutil.rmtree(self.media_dir, ignore_errors=True)


def ensure_template():
    """Construye una sola vez la base de datos plantilla en memoria RAM."""
    global _TEMPLATE_READY, _TEMPLATE_URI, _TEMPLATE_KEEPER, _TEMPLATE_MEDIA_DIR

    if _TEMPLATE_READY:
        return

    with _TEMPLATE_LOCK:
        if _TEMPLATE_READY:
            return

        from django.core.management import call_command
        from django.db import connections

        uri = f'file:pos_demo_template_{uuid.uuid4().hex}?mode=memory&cache=shared'
        media_dir = tempfile.mkdtemp(prefix='pos_demo_tpl_media_')
        keeper = sqlite3.connect(
            uri,
            uri=True,
            check_same_thread=False,
            timeout=60,
            isolation_level=None,
        )

        prev_uri = getattr(_tls, 'db_uri_override', None)
        prev_media = getattr(_tls, 'media_root_override', None)
        prev_state = get_current_state()
        set_current_state(None)
        _tls.db_uri_override = uri
        _tls.media_root_override = media_dir
        try:
            connections['default'].close()
            call_command('migrate', verbosity=0, interactive=False)
            call_command('seed_demo')
            connections['default'].close()
        except Exception:
            connections['default'].close()
            keeper.close()
            shutil.rmtree(media_dir, ignore_errors=True)
            raise
        finally:
            _tls.db_uri_override = prev_uri
            _tls.media_root_override = prev_media
            set_current_state(prev_state)
            connections['default'].close()

        _TEMPLATE_URI = uri
        _TEMPLATE_MEDIA_DIR = media_dir
        _TEMPLATE_KEEPER = keeper
        _TEMPLATE_READY = True


def create_state():
    """Clona la plantilla en RAM y registra un nuevo estado de visitante."""
    ensure_template()
    cleanup_expired()

    state = VisitorState()
    try:
        if _TEMPLATE_MEDIA_DIR and os.path.isdir(_TEMPLATE_MEDIA_DIR):
            shutil.copytree(_TEMPLATE_MEDIA_DIR, state.media_dir, dirs_exist_ok=True)

        src = sqlite3.connect(
            _TEMPLATE_URI,
            uri=True,
            check_same_thread=False,
            timeout=30,
            isolation_level=None,
        )
        try:
            src.backup(state.keeper)
        finally:
            src.close()

        from django.contrib.auth.models import User
        from django.db import connections

        prev_override = getattr(_tls, 'db_uri_override', None)
        _tls.db_uri_override = state.uri
        try:
            connections['default'].close()
            user_id = (
                User.objects.filter(username='1000000001')
                .values_list('id', flat=True)
                .first()
            )
            if user_id is None:
                user_id = (
                    User.objects.filter(is_superuser=True)
                    .values_list('id', flat=True)
                    .first()
                )
            state.user_id = user_id
        finally:
            connections['default'].close()
            _tls.db_uri_override = prev_override
    except Exception:
        state.closed = True
        state.close_resources()
        raise

    with _STATES_LOCK:
        _STATES[state.dk] = state
    return state


def get_state_by_token(token):
    if not token:
        return None
    with _STATES_LOCK:
        state = _STATES.get(token)
        if state is not None and not state.closed:
            state.touch()
            return state
    return None


def cleanup_expired(force=False):
    """Elimina estados inactivos (TTL) y aplica tope LRU de estados en RAM."""
    global _LAST_CLEANUP
    now = time.monotonic()
    if not force and (now - _LAST_CLEANUP) < 60:
        return
    _LAST_CLEANUP = now

    ttl_seconds = max(60.0, float(getattr(settings, 'DEMO_STATE_TTL_MINUTES', 45)) * 60.0)
    max_states = max(10, int(getattr(settings, 'DEMO_MAX_STATES', 200)))

    with _STATES_LOCK:
        active = [s for s in _STATES.values() if not s.closed]
        total = len(active)
        candidates = {}
        for s in active:
            if (now - s.last_access) > ttl_seconds:
                candidates[s.dk] = s
        if total > max_states:
            active.sort(key=lambda s: s.last_access)
            excess = total - max_states
            for s in active[:excess]:
                if (now - s.last_access) > 15:
                    candidates[s.dk] = s
        victim_tokens = list(candidates.keys())

    for token in victim_tokens:
        state = candidates[token]
        if not state.lock.acquire(timeout=0.5):
            continue
        try:
            remove = False
            with _STATES_LOCK:
                if _STATES.get(token) is state and not state.closed:
                    now2 = time.monotonic()
                    with _STATES_LOCK:
                        remaining = sum(1 for s in _STATES.values() if not s.closed)
                    if (now2 - state.last_access) > ttl_seconds or remaining > max_states:
                        _STATES.pop(token, None)
                        state.closed = True
                        remove = True
            if remove:
                state.close_resources()
        finally:
            state.lock.release()


def active_state_count():
    with _STATES_LOCK:
        return sum(1 for s in _STATES.values() if not s.closed)
