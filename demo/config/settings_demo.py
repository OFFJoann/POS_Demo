"""
Configuración independiente para la versión pública de demostración.

Se basa en la estructura de la aplicación original pero fuerza:
  - SQLite en memoria RAM por visitante (sin archivos db.sqlite3 en disco).
  - Sin sesiones, sin autenticación obligatoria, sin cookies y sin CSRF.
  - Correo electrónico simulado en memoria RAM (nunca SMTP).
  - Licencia local simulada activa (cero conexiones de red externas).
  - Archivos multimedia temporales por visitante en memoria/temporal aislado.
"""
import os
import tempfile
from pathlib import Path

from .settings import *  # noqa: F401,F403,E402

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get(
    'DJANGO_SECRET_KEY',
    'pos-demo-public-key-solo-firma-interna-no-productiva-2026',
)
DEBUG = os.environ.get('DJANGO_DEBUG', 'False').strip().lower() in ('true', '1', 'yes')
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get('DJANGO_ALLOWED_HOSTS', os.environ.get('ALLOWED_HOSTS', '*')).split(',')
    if h.strip()
] or ['*']
CSRF_TRUSTED_ORIGINS = []

INSTALLED_APPS = list(INSTALLED_APPS) + ['demo_core']

# WhiteNoise antes de DemoStateMiddleware: los archivos estáticos los sirve
# WhiteNoise sin crear bases de datos de visitante. CommonMiddleware después
# para que su process_response (p. ej. APPEND_SLASH) corra ANTES de que
# DemoStateMiddleware reescriba el encabezado Location con `dk`.
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'demo_core.middleware.DemoStateMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.ventas.context_processors.caja_abierta',
                'apps.configuracion.context_processors.configuracion',
                'apps.licencias.context_processors.licencia',
                'demo_core.context_processors.demo_info',
            ],
        },
    },
]

# Base de datos: siempre nuestro backend en RAM; jamás PostgreSQL ni SQLite en disco.
DATABASES = {
    'default': {
        'ENGINE': 'demo_core.db_backend',
        'NAME': 'pos_demo_memoria_ram',
        'CONN_MAX_AGE': 0,
        'CONN_HEALTH_CHECKS': False,
        'ATOMIC_REQUESTS': False,
        'AUTOCOMMIT': True,
        'OPTIONS': {'timeout': 30},
    }
}

# Multimedia: DemoMediaStorage usa el directorio temporal exclusivo del estado.
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(tempfile.gettempdir(), 'pos_demo_media_no_compartida')
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
WHITENOISE_USE_FINDERS = True

STORAGES = {
    'default': {'BACKEND': 'demo_core.storage.DemoMediaStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}

MESSAGE_STORAGE = 'demo_core.messages.DemoMessageStorage'
# OJO: se ignora MESSAGE_STORAGE porque no hay MessageMiddleware; el middleware
# demo instancia directamente DemoMessageStorage en request._messages.

LOGIN_URL = '/acceder/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

EMAIL_BACKEND = 'demo_core.email_backend.DemoEmailBackend'
EMAIL_HOST = ''
EMAIL_PORT = 0
EMAIL_HOST_USER = ''
EMAIL_HOST_PASSWORD = ''
EMAIL_USE_TLS = False
EMAIL_USE_SSL = False
DEFAULT_FROM_EMAIL = 'Restaurante de Sabores <facturacion@ejemplo.com>'
SERVER_EMAIL = 'demo@ejemplo.com'

LICENCIA_API_URL = ''
LICENCIA_CODIGO = 'DEMO-LOCAL'
LICENCIA_SECRETO = ''

SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
X_FRAME_OPTIONS = 'SAMEORIGIN'
USE_X_FORWARDED_HOST = False
APPEND_SLASH = True
PREPEND_WWW = False

DEMO_STATE_TTL_MINUTES = float(os.environ.get('DEMO_STATE_TTL_MINUTES', '45'))
DEMO_MAX_STATES = int(os.environ.get('DEMO_MAX_STATES', '200'))

# Silenciamos únicamente las advertencias del admin que exigen Session/Auth/
# MessageMiddleware: DemoStateMiddleware ya inyecta request.user y request._messages.
SILENCED_SYSTEM_CHECKS = ['admin.E408', 'admin.E409', 'admin.E410']
