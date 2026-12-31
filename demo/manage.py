#!/usr/bin/env python
"""Utilidad de línea de comandos para la demo aislada (siempre settings_demo)."""
import os
import sys


def main():
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings_demo'
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            'No se pudo importar Django. Instala los requisitos de demo/requirements.txt.'
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
