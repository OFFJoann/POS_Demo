#!/bin/sh
set -e
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 1 --threads ${GUNICORN_THREADS:-16} --worker-class gthread --timeout 120 --capture-output
