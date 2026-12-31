"""Almacenamiento de archivos multimedia por visitante en carpetas temporales."""
from urllib.parse import urlencode

from django.core.files.storage import FileSystemStorage

from demo_core.runtime import current_media_root, get_current_dk


class DemoMediaStorage(FileSystemStorage):
    @property
    def location(self):
        return current_media_root(create=True)

    @property
    def base_location(self):
        return current_media_root(create=True)

    def url(self, name):
        base = super().url(name)
        dk = get_current_dk()
        if dk:
            sep = '&' if '?' in base else '?'
            return f'{base}{sep}{urlencode({"dk": dk})}'
        return base
