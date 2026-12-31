"""
Licencias en la versión de demostración.

La demo es pública y autocontenida: la licencia está SIEMPRE activa, sin límite
de vendedores y SIN realizar ninguna conexión de red externa.
"""
from datetime import timedelta

from django.utils import timezone

BANNERS = {
    'activa': ('success', 'Licencia de demostración activa.'),
}

GRACIA_DIAS = 2
DIAS_AVISO = 2


def obtener_licencia(force=False):
    """Devuelve la licencia de demostración activa (nunca consulta red)."""
    vigencia = timezone.now() + timedelta(days=365)
    payload = {
        'codigo': 'DEMO-LOCAL',
        'cliente': 'Restaurante Sabores Demo',
        'limite_vendedores': None,
    }
    return {
        'estado': 'activa',
        'color': 'success',
        'mensaje': 'Licencia de demostración activa.',
        'motivo': 'demo_local',
        'codigo': payload['codigo'],
        'cliente': payload['cliente'],
        'vigencia_hasta': vigencia,
        'limite_vendedores': None,
        'dias_restantes': 365,
        'bloqueado': False,
    }
