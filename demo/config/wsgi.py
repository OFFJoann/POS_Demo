"""
Configuración WSGI para la demo (settings_demo + precalentado de plantilla RAM).
"""
import os
import sys
import traceback

os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings_demo'

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()

_SKIP_COMMANDS = {
    'collectstatic', 'check', 'migrate', 'makemigrations', 'test',
    'shell', 'dbshell', 'showmigrations', 'sqlmigrate', 'seed_demo',
}
if not (set(sys.argv[1:]) & _SKIP_COMMANDS):
    try:
        from demo_core.runtime import ensure_template
        ensure_template()
    except Exception:
        traceback.print_exc(file=sys.stderr)
        raise
