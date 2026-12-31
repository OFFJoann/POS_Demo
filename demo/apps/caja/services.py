"""
Servicios de la aplicación caja.

Contiene la lógica de negocio para gestión de caja.
"""
from datetime import date, datetime
from django.db.models import Sum
from .models import AperturaCaja, Egreso
from apps.ventas.models import Pago


def obtener_resumen_caja(caja):
    """
    Genera el resumen completo de una caja.

    Retorna un diccionario con todas las métricas.
    """
    ventas_efectivo = Pago.objects.filter(
        metodo='efectivo',
        created_at__gte=caja.fecha_apertura,
        created_at__lte=caja.fecha_cierre or datetime.now(),
    ).aggregate(total=Sum('monto'))['total'] or 0

    ventas_transferencia = Pago.objects.filter(
        metodo='transferencia',
        created_at__gte=caja.fecha_apertura,
        created_at__lte=caja.fecha_cierre or datetime.now(),
    ).aggregate(total=Sum('monto'))['total'] or 0

    egresos = caja.egresos.filter(desde_caja_menor=False).aggregate(
        total=Sum('valor'))['total'] or 0

    total_ventas = ventas_efectivo + ventas_transferencia
    dinero_esperado = total_ventas - egresos
    diferencia = total_ventas - egresos

    return {
        'ventas_efectivo': ventas_efectivo,
        'ventas_transferencia': ventas_transferencia,
        'total_ventas': total_ventas,
        'egresos': egresos,
        'dinero_esperado': dinero_esperado,
        'diferencia': diferencia,
    }


def obtener_caja_del_dia():
    """
    Retorna la caja abierta del día o None.
    """
    return AperturaCaja.objects.filter(
        activa=True,
        fecha_apertura__date=date.today()
    ).first()


def sincronizar_caja_menor_egreso(egreso, usuario=None):
    """Mantiene el movimiento de caja menor alineado con el egreso.

    - Si el egreso se paga desde caja menor, crea o actualiza su movimiento.
    - Si deja de pagarse desde allí, elimina el movimiento (el dinero
      vuelve a quedar disponible en el fondo).

    Si el egreso se elimina, el movimiento se borra en cascada.
    """
    from .models import MovimientoCajaMenor

    movimiento = getattr(egreso, 'movimiento_caja_menor', None)
    if egreso.desde_caja_menor:
        if movimiento:
            movimiento.valor = egreso.valor
            movimiento.motivo = egreso.motivo
            movimiento.save(update_fields=['valor', 'motivo'])
        else:
            MovimientoCajaMenor.objects.create(
                tipo='egreso',
                valor=egreso.valor,
                motivo=egreso.motivo,
                caja=egreso.caja,
                egreso=egreso,
                usuario=usuario,
            )
    elif movimiento:
        movimiento.delete()


def calcular_falta_por_cobrar():
    """
    Monto pendiente de cobro de las mesas abiertas.

    Se calcula como (total de los pedidos activos/parciales) menos lo ya
    pagado. No usa `saldo_pendiente` porque puede quedar desactualizado al
    modificar productos, cantidades o precios después de un pago parcial.
    """
    from apps.mesas.models import Pedido

    estados = ['activo', 'parcial']
    total_pedidos = Pedido.objects.filter(estado__in=estados).aggregate(
        total=Sum('total'))['total'] or 0
    pagado = Pago.objects.filter(pedido__estado__in=estados).aggregate(
        total=Sum('monto'))['total'] or 0
    return total_pedidos - pagado
