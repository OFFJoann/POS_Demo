"""
Backend SQLite personalizado que enruta cada conexión a la base de datos en
memoria del visitante actual (thread-local).

Garantiza que un mismo hilo de trabajo (worker thread de Gunicorn) nunca
reutiliza la conexión de otro visitante: antes de cualquier cursor verifica
la clave de base de datos del contexto actual y, si cambió, cierra físicamente
la conexión anterior (BaseDatabaseWrapper.close) y abre una nueva hacia la
base en memoria del visitante activo.
"""
from django.db.backends.base.base import BaseDatabaseWrapper as _BaseWrapper
from django.db.backends.sqlite3.base import (  # noqa: F401
    Database,
    DatabaseFeatures,
    DatabaseClient,
    DatabaseSchemaEditor,
    DatabaseIntrospection,
    DatabaseOperations,
    DatabaseCreation,
    DatabaseWrapper as SqliteDatabaseWrapper,
)

from demo_core.runtime import current_db_key


class DatabaseWrapper(SqliteDatabaseWrapper):
    def get_connection_params(self):
        params = super().get_connection_params()
        params['database'] = current_db_key()
        params['uri'] = True
        params['check_same_thread'] = False
        return params

    def close(self):
        # Forzamos cierre real del descriptor sqlite3 (sin la excepción de
        # "in-memory" de Django) para liberar memoria al terminar cada request.
        _BaseWrapper.close(self)
        self._demo_conn_key = None

    def _sync_connection_key(self):
        key = current_db_key()
        if self.connection is not None and getattr(self, '_demo_conn_key', None) != key:
            self.close()
        self._demo_conn_key = key

    def connect(self):
        self._sync_connection_key()
        super().connect()
        self._demo_conn_key = current_db_key()

    def ensure_connection(self):
        self._sync_connection_key()
        super().ensure_connection()
        self._demo_conn_key = current_db_key()

    def _cursor(self, name=None):
        self._sync_connection_key()
        return super()._cursor(name=name)
