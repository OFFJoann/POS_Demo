"""
Datos semilla ficticios y coherentes para la demo pública.

Se ejecuta al construir la plantilla SQLite en RAM (por proceso). Cada visitante
recibe una copia aislada de esa plantilla; no toca archivos de producción.
"""
import io
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.caja.models import AperturaCaja, CategoriaEgreso, CierreCaja, Egreso, MovimientoCajaMenor
from apps.configuracion.models import Configuracion
from apps.creditos.models import Abono, Cliente, Credito, Cuota
from apps.creditos.services import _facturar_abono, recalcular_cuotas, _recalcular_saldo
from apps.inventario.models import ConsumoInterno, MovimientoInventario, SnapshotInventario
from apps.mesas.models import DetallePedido, Mesa, Pedido, SolicitudPedido
from apps.productos.models import Categoria, ComboComponente, Producto, UnidadMedida
from apps.usuarios.models import Vendedor
from apps.ventas.models import Factura, Pago
from apps.ventas.services import comisiones_por_vendedor


def aware(d, h=0, m=0, s=0):
    tz = timezone.get_current_timezone()
    return datetime.combine(d, time(h, m, s), tzinfo=tz)


class Command(BaseCommand):
    help = 'Carga datos ficticios para la plantilla en memoria RAM de la demo.'

    def handle(self, *args, **options):
        if Producto.objects.exists():
            self.stdout.write('Semilla ya cargada; no se duplica.')
            return
        self.rng = random.Random(20261228)
        with transaction.atomic():
            self._seed()
        self.stdout.write(self.style.SUCCESS(
            f'Semilla demo cargada: {Producto.objects.count()} productos, {Factura.objects.count()} facturas, {Credito.objects.count()} créditos.'
        ))

    def _seed(self):
        now = timezone.now()
        hoy = timezone.localdate()
        admin_user, admin_v, vendedores = self._crear_usuarios()
        self.admin_user = admin_user
        self._crear_configuracion()
        cats, unidades, productos, combos = self._crear_productos()
        mesas = self._crear_mesas()
        cats_egreso = self._crear_categorias_egreso()
        clientes = self._crear_clientes(hoy)

        # Cajas: 27 días cerrados + 1 día limpio (consolidado) + hoy abierta
        cajas = []
        for off in range(28, 0, -1):
            if off == 15:
                continue  # día sin caja para poder probar consolidado manual
            d = hoy - timedelta(days=off)
            cajas.append({'day': d, 'ap': aware(d, 8, 0, off % 20), 'ci': aware(d, 20, 30, off % 30), 'activa': False})
        ap_hoy = aware(hoy, 8, 0)
        if now - ap_hoy < timedelta(minutes=30):
            ap_hoy = max(aware(hoy, 0, 5), now - timedelta(minutes=20))
        cajas.append({'day': hoy, 'ap': ap_hoy, 'ci': None, 'activa': True})

        caja_objs = []
        for c in cajas:
            caja_objs.append(AperturaCaja(usuario=admin_user, activa=c['activa'], fecha_cierre=c['ci']))
        AperturaCaja.objects.bulk_create(caja_objs)
        for c, obj in zip(cajas, caja_objs):
            c['obj'] = obj
            AperturaCaja.objects.filter(pk=obj.pk).update(fecha_apertura=c['ap'], fecha_cierre=c['ci'])

        # Mapa stock en memoria (no combos)
        stock = {p.pk: int(p.stock_actual) for p in productos}
        comps = {}
        for cc in ComboComponente.objects.select_related('producto').all():
            comps.setdefault(cc.combo_id, []).append((cc.producto_id, int(cc.cantidad)))

        movs = []
        snaps = []
        consumo_rows = []
        factura_num = 0
        vendedores_fact = [v for v in vendedores if v.perm_facturar] or [admin_v]

        def add_mov(pid, tipo, cant, prev, nuevo, motivo, desc, usuario, ts):
            movs.append((MovimientoInventario(
                producto_id=pid, tipo=tipo, cantidad=Decimal(cant), stock_anterior=Decimal(prev),
                stock_nuevo=Decimal(nuevo), motivo=motivo, descripcion=desc, usuario=usuario,
            ), ts))

        def descontar(lineas, pedido, ts):
            req = {}
            for prod, qty in lineas:
                if prod.es_combo:
                    for cpid, cq in comps.get(prod.pk, []):
                        req[cpid] = req.get(cpid, 0) + cq * qty
                else:
                    req[prod.pk] = req.get(prod.pk, 0) + qty
            for pid, q in sorted(req.items()):
                prev = stock.get(pid, 0)
                if prev < q:
                    # reposición defensiva
                    rep = q - prev + 10
                    stock[pid] = prev + rep
                    add_mov(pid, 'entrada', rep, prev, stock[pid], 'Reposición automática demo', 'Ajuste defensivo de semilla', admin_user, ts - timedelta(seconds=30))
                    prev = stock[pid]
                stock[pid] = prev - q
                add_mov(pid, 'venta', q, prev, stock[pid], f'Venta Pedido #{pedido.pk}', 'Descuento automático por venta', None, ts)

        # snapshots y ventas por caja
        activos = [p for p in productos if p.estado == 'activo' and not p.es_combo]
        normales = [m for m in mesas if m.tipo == 'mesa']
        caja_mesa = [m for m in mesas if m.tipo == 'caja' and m.numero in (1, 2)]

        def crear_venta(caja_info, lineas, metodo, mesero, ts, cliente_correo=''):
            nonlocal factura_num
            mesa = self.rng.choice(normales + caja_mesa)
            subtotal = sum(Decimal(q) * Decimal(p.precio_venta) for p, q in lineas)
            descuento = Decimal('0')
            if metodo not in ('credito', 'cortesia') and subtotal > Decimal('50000') and self.rng.random() < 0.12:
                descuento = Decimal(self.rng.choice([1000, 2000, 3000]))
            total = subtotal - descuento
            if metodo == 'cortesia':
                total = Decimal('0')
            pedido = Pedido.objects.create(
                mesa=mesa, mesero=mesero, subtotal=(Decimal('0') if metodo == 'cortesia' else subtotal),
                descuento=(Decimal('0') if metodo == 'cortesia' else descuento), total=total,
                saldo_pendiente=Decimal('0'), estado='pagado',
                fecha_apertura=ts - timedelta(minutes=self.rng.randint(10, 35)), fecha_cierre=ts,
                sesion_inicio=ts - timedelta(minutes=self.rng.randint(10, 35)),
            )
            for prod, q in lineas:
                if metodo == 'cortesia':
                    pu, sub, com, cort = Decimal('0'), Decimal('0'), Decimal('0'), True
                else:
                    pu = Decimal(prod.precio_venta)
                    sub = Decimal(q) * pu
                    com = Decimal(q) * Decimal(prod.comision)
                    cort = False
                DetallePedido.objects.create(
                    pedido=pedido, producto=prod, cantidad=Decimal(q), precio_unitario=pu,
                    subtotal=sub, comision=com, es_cortesia=cort,
                )
            factura_num += 1
            if metodo == 'credito':
                valor_recibido, cambio = Decimal('0'), Decimal('0')
            elif metodo == 'transferencia':
                valor_recibido, cambio = total, Decimal('0')
            elif metodo == 'cortesia':
                valor_recibido, cambio = Decimal('0'), Decimal('0')
            else:
                valor_recibido = Decimal(((int(total) // 10000) + 1) * 10000)
                if valor_recibido < total:
                    valor_recibido = total
                cambio = valor_recibido - total
            fac = Factura(
                numero=factura_num, pedido=pedido, mesa=mesa, mesero=mesero, metodo_pago=metodo,
                subtotal=pedido.subtotal, descuento=pedido.descuento, total=total,
                valor_recibido=valor_recibido, cambio=cambio, es_parcial=False, saldo_pendiente=Decimal('0'),
                es_abono=False, correo_cliente=cliente_correo,
            )
            fac._skip_inventory_deduction = True
            fac.save()
            if metodo != 'credito':
                Pago.objects.create(factura=fac, pedido=pedido, metodo=metodo, monto=total,
                                    valor_recibido=valor_recibido, cambio=cambio, usuario=admin_user)
            # backdate
            Pedido.objects.filter(pk=pedido.pk).update(
                fecha_apertura=ts - timedelta(minutes=15), created_at=ts - timedelta(minutes=15),
                updated_at=ts, fecha_cierre=ts,
            )
            DetallePedido.objects.filter(pedido=pedido).update(created_at=ts - timedelta(minutes=5))
            Factura.objects.filter(pk=fac.pk).update(created_at=ts)
            Pago.objects.filter(factura=fac).update(created_at=ts)
            descontar(lineas, pedido, ts)
            return fac, pedido

        # Egresos y caja menor
        saldo_cm = Decimal('0')
        fondo = MovimientoCajaMenor.objects.create(tipo='ingreso', valor=Decimal('500000'), motivo='Fondo inicial de caja menor', caja=caja_objs[0], usuario=admin_user)
        MovimientoCajaMenor.objects.filter(pk=fondo.pk).update(created_at=cajas[0]['ap'] - timedelta(days=1))
        saldo_cm = Decimal('500000')

        # Crear ventas históricas y de hoy
        credit_links = []  # (spec_key, factura, ts)
        spec_defs = self._credit_specs(clientes, hoy)

        for c in cajas:
            ap, ci = c['ap'], c['ci']
            caja = c['obj']
            # snapshot apertura
            for pid, cant in stock.items():
                snaps.append(SnapshotInventario(caja=caja, momento='apertura', producto_id=pid, cantidad=int(cant)))
            # reposición
            for p in self.rng.sample(activos, min(8, len(activos))):
                prev = stock[p.pk]
                rep = self.rng.randint(15, 40)
                stock[p.pk] = prev + rep
                add_mov(p.pk, 'entrada', rep, prev, stock[p.pk], 'Reposición de mercado', 'Ingreso de mercadería', admin_user, ap + timedelta(minutes=self.rng.randint(2, 15)))
            # consumos internos
            for _ in range(2):
                p = self.rng.choice(activos)
                if stock[p.pk] > 5:
                    prev = stock[p.pk]
                    q = self.rng.randint(1, 2)
                    stock[p.pk] = prev - q
                    ts_c = ap + timedelta(minutes=self.rng.randint(40, 180))
                    emp = self.rng.choice(vendedores)
                    ci_row = ConsumoInterno.objects.create(producto=p, cantidad=Decimal(q), empleado=emp, motivo='Consumo interno de personal', usuario=admin_user)
                    ConsumoInterno.objects.filter(pk=ci_row.pk).update(created_at=ts_c)
                    add_mov(p.pk, 'salida', q, prev, stock[p.pk], f'Consumo interno: {emp}', '', admin_user, ts_c)

            # egresos
            end_eg = (ci - timedelta(minutes=20)) if ci else min(now - timedelta(minutes=5), ap + timedelta(hours=2))
            n_eg = 2 if ci else 3
            for i in range(n_eg):
                ts_e = ap + timedelta(minutes=30 + i * 45)
                if ts_e >= end_eg:
                    ts_e = end_eg - timedelta(minutes=2)
                valor = Decimal(self.rng.randint(15, 90) * 1000)
                desde_cm = (self.rng.random() < 0.35 and saldo_cm - valor >= Decimal('80000'))
                if desde_cm:
                    saldo_cm -= valor
                eg = Egreso.objects.create(
                    caja=caja, metodo_pago=self.rng.choice(['efectivo', 'transferencia']),
                    categoria=self.rng.choice(cats_egreso), valor=valor,
                    motivo=self.rng.choice(['Compra de hielo', 'Verduras y mercado', 'Domicilio proveedor', 'Aseo y papelería']),
                    descripcion='', usuario=admin_user, desde_caja_menor=desde_cm,
                )
                Egreso.objects.filter(pk=eg.pk).update(created_at=ts_e)
                if desde_cm:
                    mv = MovimientoCajaMenor.objects.create(tipo='egreso', valor=valor, motivo=eg.motivo, caja=caja, egreso=eg, usuario=admin_user)
                    MovimientoCajaMenor.objects.filter(pk=mv.pk).update(created_at=ts_e)
            # ingreso caja menor ocasional
            if c['day'].day % 9 == 0:
                ing = Decimal('200000')
                saldo_cm += ing
                mv = MovimientoCajaMenor.objects.create(tipo='ingreso', valor=ing, motivo='Reposición de fondo de caja menor', caja=caja, usuario=admin_user)
                MovimientoCajaMenor.objects.filter(pk=mv.pk).update(created_at=ap + timedelta(minutes=3))

            # ventas del día
            sale_end = (ci - timedelta(minutes=20)) if ci else min(now - timedelta(minutes=4), ap + timedelta(hours=5))
            n_sales = self.rng.randint(18, 28) if ci else self.rng.randint(8, 14)
            sale_start = ap + timedelta(minutes=20)
            if sale_end <= sale_start + timedelta(minutes=10):
                sale_end = sale_start + timedelta(minutes=10)
            for j in range(n_sales):
                frac = j / max(1, n_sales - 1)
                ts = sale_start + timedelta(seconds=int(frac * (sale_end - sale_start).total_seconds()))
                lineas = self._pick_lines(activos, combos, stock, comps)
                if not lineas:
                    continue
                metodo = self.rng.choices(['efectivo', 'transferencia', 'cortesia'], weights=[62, 33, 5], k=1)[0]
                crear_venta(c, lineas, metodo, self.rng.choice(vendedores_fact), ts)

            # venta crédito por spec de este día (origen de créditos)
            for spec in spec_defs:
                if spec['offset'] == (hoy - c['day']).days:
                    lineas = self._pick_lines(activos, combos, stock, comps, min_total=30000)
                    ts = ap + timedelta(minutes=55 + spec['idx'] * 7)
                    if ci and ts >= sale_end:
                        ts = sale_end - timedelta(minutes=5)
                    if (not ci) and ts >= min(now - timedelta(minutes=5), sale_end):
                        ts = min(now - timedelta(minutes=5), sale_end)
                    fac, ped = crear_venta(c, lineas, 'credito', self.rng.choice(vendedores_fact), ts, cliente_correo=spec['cliente'].correo)
                    credit_links.append((spec, fac, ts))

            # snapshot cierre
            if ci is not None:
                for pid, cant in stock.items():
                    snaps.append(SnapshotInventario(caja=caja, momento='cierre', producto_id=pid, cantidad=int(cant)))

        # Persistir movimientos y snapshots
        MovimientoInventario.objects.bulk_create([m for m, _ in movs], batch_size=1000)
        for m, ts in movs:
            MovimientoInventario.objects.filter(pk=m.pk).update(created_at=ts)
        SnapshotInventario.objects.bulk_create(snaps, batch_size=1000)
        # snapshot created_at: poner cerca de apertura/cierre de su caja
        for s in SnapshotInventario.objects.select_related('caja').all():
            if s.momento == 'apertura':
                ts = s.caja.fecha_apertura + timedelta(seconds=2)
            else:
                ts = (s.caja.fecha_cierre or timezone.now()) - timedelta(seconds=2)
            SnapshotInventario.objects.filter(pk=s.pk).update(created_at=ts)

        # Ajustar stock final de productos y estados bajos/agotados
        activos_normales = [p for p in productos if not p.es_combo and p.estado == 'activo']
        for i, p in enumerate(activos_normales[:5]):
            stock[p.pk] = max(1, min(int(p.stock_minimo) - 1, 5))
        for p in productos:
            if p.estado == 'agotado' and not p.es_combo:
                stock[p.pk] = 0

        # Ventas parciales hoy (descuentan stock real como en la app)
        self._crear_ventas_parciales(mesas, vendedores_fact, productos, ap_hoy, now, admin_user, factura_num, stock)
        factura_num = Factura.objects.aggregate(m=Max('numero'))['m'] or factura_num

        for p in productos:
            if p.es_combo:
                Producto.objects.filter(pk=p.pk).update(stock_actual=0)
            else:
                Producto.objects.filter(pk=p.pk).update(stock_actual=int(stock.get(p.pk, 0)))

        # Mesas abiertas hoy (5 activas, sin descuento stock)
        self._crear_pedidos_abiertos(mesas, vendedores_fact, productos, ap_hoy, now, admin_user)

        # Créditos y abonos
        self._crear_creditos(credit_links, spec_defs, clientes, cajas, admin_user, hoy, now)

        # Cierres históricos (calculados desde datos reales)
        for c in cajas:
            if c['ci'] is None:
                continue
            caja = AperturaCaja.objects.get(pk=c['obj'].pk)
            comisiones = comisiones_por_vendedor(caja.fecha_apertura, caja.fecha_cierre)
            total_com = sum((x['total'] or 0) for x in comisiones)
            detalle = [{
                'id': x['id'], 'nombre': x['nombre'], 'apellidos': x['apellidos'],
                'total': float(x['total'] or 0), 'items': float(x['items'] or 0),
                'lineas': [{'producto': l['producto'], 'cantidad': float(l['cantidad'] or 0), 'comision': float(l['comision'] or 0)} for l in x['lineas']],
            } for x in comisiones]
            esperado = caja.dinero_esperado
            diff = Decimal('0') if (caja.pk % 7) else Decimal(self.rng.choice([-1000, 0, 2000]))
            conteo = esperado + diff
            cierre = CierreCaja.objects.create(
                caja=caja, usuario=admin_user, monto_inicial=Decimal('0'),
                total_ventas_efectivo=caja.total_ventas_efectivo,
                total_ventas_transferencia=caja.total_ventas_transferencia,
                total_ventas_credito=caja.total_ventas_credito,
                total_abonos_efectivo=caja.total_abonos_efectivo,
                total_abonos_transferencia=caja.total_abonos_transferencia,
                total_ventas=caja.total_ventas,
                total_egresos=caja.total_egresos,
                total_egresos_efectivo=caja.total_egresos_efectivo,
                total_egresos_transferencia=caja.total_egresos_transferencia,
                dinero_esperado=esperado,
                total_comisiones=total_com,
                comisiones_detalle=detalle,
                efectivo_conteo=conteo,
                diferencia=conteo - esperado,
                observaciones='Cierre sin novedades.' if diff == 0 else 'Diferencia menor por cambio.',
            )
            CierreCaja.objects.filter(pk=cierre.pk).update(fecha_cierre=c['ci'])

        # asegurar 1 sola caja abierta
        abiertas = list(AperturaCaja.objects.filter(activa=True).order_by('-fecha_apertura'))
        for extra in abiertas[1:]:
            AperturaCaja.objects.filter(pk=extra.pk).update(activa=False, fecha_cierre=now - timedelta(minutes=1))

    def _crear_usuarios(self):
        full = {campo: True for _k, (campo, _l, _d) in Vendedor.PERMISOS.items()}
        user = User.objects.create(username='1000000001', first_name='Usuario', last_name='Demo', email='demo@ejemplo.com', is_staff=True, is_superuser=True, is_active=True)
        user.set_unusable_password(); user.save()
        admin_v = Vendedor.objects.create(usuario=user, nombre='Usuario', apellidos='Demo', cedula='1000000001', email='demo@ejemplo.com', telefono='3000000001', activo=True, es_receptor_pedidos=True, tour_completado=True, totp_secret='', **full)
        # Vendedor.save() sincroniza flags base; reasegurar staff/superuser/password unusable
        User.objects.filter(pk=user.pk).update(is_staff=True, is_superuser=True, is_active=True)
        u = User.objects.get(pk=user.pk); u.set_unusable_password(); u.save(update_fields=['password'])

        vendedores = [admin_v]
        perfiles = [
            ('Carlos', 'Mendoza', '1000000002', {'facturar','ver_facturas'}, True),
            ('Lucia', 'Rios', '1000000003', {'facturar','cobrar','caja','ver_totales_caja','ver_facturas','credito','trasladar_mesas'}, False),
            ('Andres', 'Pardo', '1000000004', {'facturar','cobrar','cambiar_precio','descuento','cortesia','credito','trasladar_mesas','cancelar_pedido','ver_facturas','eliminar_productos'}, True),
            ('Mariana', 'Torres', '1000000005', {'facturar','productos','inventario','reportes','ver_facturas','eliminar_productos'}, False),
            ('Diego', 'Salazar', '1000000006', {'facturar','cobrar','cambiar_precio','descuento','cortesia','credito','trasladar_mesas','cancelar_pedido','productos','inventario','reportes','caja','ver_totales_caja','ver_facturas','modificar_otros_pedidos','eliminar_productos'}, False),
            ('Sofia', 'Vargas', '1000000007', {'facturar','cambiar_precio','ver_facturas'}, False),
            ('Julian', 'Campos', '1000000008', {'cobrar','caja','facturar','ver_facturas'}, False),
            ('Valeria', 'Nunez', '1000000009', {'facturar','trasladar_mesas','ver_facturas','cancelar_pedido'}, True),
        ]
        for nombre, apellidos, cedula, permisos, receptor in perfiles:
            flags = {campo: False for _k, (campo, _l, _d) in Vendedor.PERMISOS.items()}
            for code in permisos:
                campo = Vendedor.PERMISOS[code][0]
                flags[campo] = True
            v = Vendedor.objects.create(nombre=nombre, apellidos=apellidos, cedula=cedula, email=f'{nombre.lower()}.{apellidos.lower()}@ejemplo.com', telefono=f'300{self.rng.randint(1000000,9999999)}', activo=True, tour_completado=True, totp_secret='', es_receptor_pedidos=receptor, **flags)
            uv = v.usuario
            uv.set_unusable_password(); uv.is_active = True; uv.save(update_fields=['password','is_active'])
            vendedores.append(v)
        return user, admin_v, vendedores

    def _crear_configuracion(self):
        config = Configuracion.objects.create(
            pk=1, nombre_empresa='Restaurante de Sabores', nit='900.123.456-7',
            direccion='Calle Ficticia 12 # 34-56, Bogotá (Datos de prueba)', telefono='(601) 555-0100',
            habilitar_caja_menor=True,
        )
        # Sin logo (se usa icono de tienda en la UI). QR de consignaci?n de ejemplo.
        try:
            from PIL import Image, ImageDraw
            qr_img = Image.new('RGB', (220, 220), 'white')
            qd = ImageDraw.Draw(qr_img)
            for y in range(10, 210, 20):
                for x in range(10, 210, 20):
                    if (x*y) % 3 == 0:
                        qd.rectangle((x, y, x+14, y+14), fill='black')
            qd.rectangle((20,20,70,70), outline='black', width=4)
            qd.rectangle((150,20,200,70), outline='black', width=4)
            qd.rectangle((20,150,70,200), outline='black', width=4)
            qbuf = io.BytesIO(); qr_img.save(qbuf, format='PNG')
            config.qr_consignacion.save('qr_demo.png', ContentFile(qbuf.getvalue()), save=False)
            config.save()
        except Exception:
            config.save()

    def _crear_productos(self):
        categorias = []
        for i, (n, desc) in enumerate([
            ('Entradas', 'Entradas y para compartir'),
            ('Platos fuertes', 'Platos principales de la casa'),
            ('Bebidas', 'Bebidas frías y calientes'),
            ('Postres', 'Postres y dulces'),
            ('Combos', 'Combos especiales'),
            ('Adiciones', 'Acompañamientos y extras'),
        ], start=1):
            categorias.append(Categoria(nombre=n, descripcion=desc, activo=True, orden=i))
        Categoria.objects.bulk_create(categorias)
        cats = {c.nombre: c for c in Categoria.objects.all()}

        unidades = [UnidadMedida(nombre='Unidad', abreviatura='und'), UnidadMedida(nombre='Porción', abreviatura='por'), UnidadMedida(nombre='Vaso', abreviatura='vas'), UnidadMedida(nombre='Plato', abreviatura='plt')]
        UnidadMedida.objects.bulk_create(unidades)
        u = {x.abreviatura: x for x in UnidadMedida.objects.all()}

        data = [
            ('P001','Empanadas de carne', 'Entradas','und',4500,2000,300,20,90,'activo'),
            ('P002','Arepa con queso', 'Entradas','und',6000,2500,300,15,80,'activo'),
            ('P003','Patacón con hogao', 'Entradas','por',12000,5000,500,10,60,'activo'),
            ('P004','Sopa del día', 'Entradas','plt',14000,6000,600,10,50,'activo'),
            ('P101','Bandeja paisa demo', 'Platos fuertes','plt',32000,15000,1500,10,45,'activo'),
            ('P102','Pechuga a la plancha', 'Platos fuertes','plt',28000,13000,1200,10,40,'activo'),
            ('P103','Arroz con pollo', 'Platos fuertes','plt',24000,10000,1000,10,35,'activo'),
            ('P104','Lomo de cerdo', 'Platos fuertes','plt',30000,14000,1300,8,30,'activo'),
            ('P105','Hamburguesa de la casa', 'Platos fuertes','und',26000,11000,1000,10,38,'activo'),
            ('P106','Pizza personal', 'Platos fuertes','und',22000,9000,900,8,32,'activo'),
            ('P107','Pasta napolitana', 'Platos fuertes','plt',25000,10000,1000,8,28,'activo'),
            ('P108','Mojarra frita', 'Platos fuertes','plt',34000,16000,1500,6,20,'activo'),
            ('P109','Ensalada especial', 'Platos fuertes','plt',20000,8000,800,8,25,'activo'),
            ('P110','Costillas BBQ', 'Platos fuertes','plt',36000,17000,1600,6,18,'activo'),
            ('B001','Limonada natural', 'Bebidas','vas',8000,2000,200,15,120,'activo'),
            ('B002','Jugo de mora', 'Bebidas','vas',8500,2200,200,15,100,'activo'),
            ('B003','Gaseosa 400ml', 'Bebidas','und',5000,2200,100,30,200,'activo'),
            ('B004','Agua botella', 'Bebidas','und',4000,1200,100,20,150,'activo'),
            ('B005','Cerveza nacional', 'Bebidas','und',9000,4500,300,20,90,'activo'),
            ('B006','Tinto tradicional', 'Bebidas','vas',3000,600,100,20,180,'activo'),
            ('B007','Chocolate caliente', 'Bebidas','vas',7000,2500,200,10,70,'activo'),
            ('B008','Té frío de la casa', 'Bebidas','vas',7500,2000,200,10,60,'activo'),
            ('D001','Brownie con helado', 'Postres','por',12000,5000,500,8,35,'activo'),
            ('D002','Flan de caramelo', 'Postres','por',9000,3500,400,8,30,'activo'),
            ('D003','Tres leches', 'Postres','por',11000,4500,400,8,28,'activo'),
            ('D004','Ensalada de frutas', 'Postres','por',10000,4000,400,8,25,'activo'),
            ('D005','Helado artesanal', 'Postres','por',8000,3000,300,10,40,'activo'),
            ('A001','Papas fritas', 'Adiciones','por',9000,3000,300,10,70,'activo'),
            ('A002','Arroz extra', 'Adiciones','por',4000,1000,100,10,90,'activo'),
            ('A003','Ensalada del día', 'Adiciones','por',6000,2000,200,10,65,'activo'),
            ('A004','Tostadas', 'Adiciones','por',3500,800,100,10,80,'activo'),
            # bajos stock
            ('B101','Jugo especial mango', 'Bebidas','vas',9500,3000,300,12,6,'activo'),
            ('B102','Soda saborizada', 'Bebidas','vas',9000,2800,250,15,4,'activo'),
            ('P111','Salmón demo', 'Platos fuertes','plt',42000,22000,1800,10,3,'activo'),
            ('D006','Cheesecake frutos rojos', 'Postres','por',14000,6000,500,8,2,'activo'),
            ('A005','Aguacate extra', 'Adiciones','por',5000,2000,150,10,1,'activo'),
            # agotados
            ('P112','Pasta especial chef', 'Platos fuertes','plt',29000,12000,1200,8,0,'agotado'),
            ('B103','Malteada vainilla', 'Bebidas','vas',12000,4500,400,10,0,'agotado'),
            ('D007','Postre de temporada', 'Postres','por',13000,5500,500,6,0,'agotado'),
            # inactivos
            ('X001','Producto retirado sopa', 'Entradas','plt',15000,7000,500,5,12,'inactivo'),
            ('X002','Bebida descontinuada', 'Bebidas','und',6000,2500,200,5,8,'inactivo'),
        ]
        productos = []
        for codigo, nombre, cat, un, pv, costo, com, smin, stock, estado in data:
            productos.append(Producto(codigo=codigo, nombre=nombre, categoria=cats[cat], unidad=u[un], precio_venta=pv, costo=costo, comision=com, stock_minimo=smin, stock_actual=stock, es_combo=False, estado=estado))
        Producto.objects.bulk_create(productos)
        prods = list(Producto.objects.filter(es_combo=False).order_by('codigo'))

        # Combos
        combo_defs = [
            ('C001','Combo almuerzo demo','Combos','plt',28000,12000,900,[('P103',1),('B001',1),('A003',1)]),
            ('C002','Combo hamburguesa demo','Combos','und',34000,14500,1100,[('P105',1),('A001',1),('B003',1)]),
            ('C003','Combo desayuno demo','Combos','plt',18000,7000,700,[('P002',1),('B006',1),('A002',1)]),
        ]
        combos = []
        for codigo, nombre, cat, un, pv, costo, com, _parts in combo_defs:
            combos.append(Producto(codigo=codigo, nombre=nombre, categoria=cats[cat], unidad=u[un], precio_venta=pv, costo=costo, comision=com, stock_minimo=0, stock_actual=0, es_combo=True, estado='activo'))
        Producto.objects.bulk_create(combos)
        prod_by_code = {p.codigo: p for p in Producto.objects.all()}
        for codigo, nombre, cat, un, pv, costo, com, parts in combo_defs:
            combo = prod_by_code[codigo]
            for pc, qty in parts:
                ComboComponente.objects.create(combo=combo, producto=prod_by_code[pc], cantidad=qty)
        combos = list(Producto.objects.filter(es_combo=True).order_by('codigo'))
        self._asignar_imagenes_productos(prods + combos)
        return cats, u, prods, combos


    def _asignar_imagenes_productos(self, productos):
        # Genera una imagen PNG ficticia para cada producto (demo, en media temporal).
        try:
            from PIL import Image, ImageDraw
        except Exception:
            return
        paleta = {
            'Entradas': ((214, 130, 48), (255, 243, 224)),
            'Platos fuertes': ((176, 58, 46), (253, 237, 236)),
            'Bebidas': ((41, 128, 185), (235, 245, 251)),
            'Postres': ((155, 89, 182), (245, 238, 248)),
            'Combos': ((39, 174, 96), (234, 250, 241)),
            'Adiciones': ((127, 140, 141), (244, 246, 247)),
        }
        for prod in productos:
            try:
                cat = prod.categoria.nombre if prod.categoria_id else 'Productos'
                bg, fg = paleta.get(cat, ((52, 73, 94), (236, 240, 241)))
                img = Image.new('RGB', (600, 600), bg)
                d = ImageDraw.Draw(img)
                d.rectangle((24, 24, 576, 576), outline=fg, width=6)
                d.rectangle((60, 150, 540, 450), outline=fg, width=3)
                d.ellipse((170, 190, 430, 410), outline=fg, width=6)
                d.ellipse((210, 230, 390, 370), outline=fg, width=3)
                d.line((300, 150, 300, 120), fill=fg, width=4)
                d.line((260, 125, 340, 125), fill=fg, width=4)
                nombre = (prod.nombre or 'Producto')[:26]
                codigo = prod.codigo or ''
                d.text((70, 70), codigo, fill=fg)
                d.text((70, 480), nombre, fill=fg)
                d.text((70, 505), cat, fill=fg)
                buf = io.BytesIO()
                img.save(buf, format='PNG', optimize=True)
                prod.imagen.save(f"{prod.codigo.lower()}_demo.png", ContentFile(buf.getvalue()), save=True)
            except Exception:
                continue
    def _crear_mesas(self):
        mesas = []
        for n in range(1, 21):
            mesas.append(Mesa(tipo='mesa', numero=n, estado='libre', activa=True))
        for n in (1, 2, 9999):
            mesas.append(Mesa(tipo='caja', numero=n, estado='libre', activa=(n != 9999)))
        Mesa.objects.bulk_create(mesas)
        return list(Mesa.objects.all())

    def _crear_categorias_egreso(self):
        nombres = ['Servicios públicos','Compras de insumos','Aseo y limpieza','Domicilios','Mantenimiento','Papelería','Transporte','Nómina apoyo','Arriendo','Otros']
        CategoriaEgreso.objects.bulk_create([CategoriaEgreso(nombre=n) for n in nombres])
        return list(CategoriaEgreso.objects.all())

    def _crear_clientes(self, hoy):
        data = [
            ('María Fernanda López','1010001001','maria.lopez@ejemplo.com','3115551001'),
            ('Carlos Andrés Ruiz','1010001002','carlos.ruiz@ejemplo.com','3115551002'),
            ('Laura Valentina Gómez','1010001003','laura.gomez@ejemplo.com','3115551003'),
            ('Jorge Iván Pérez','1010001004','jorge.perez@ejemplo.com','3115551004'),
            ('Diana Marcela Torres','1010001005','diana.torres@ejemplo.com','3115551005'),
            ('Santiago Ramírez','1010001006','santiago.ramirez@ejemplo.com','3115551006'),
            ('Paula Andrea Castro','1010001007','paula.castro@ejemplo.com','3115551007'),
            ('Nicolás Herrera','1010001008','nicolas.herrera@ejemplo.com','3115551008'),
            ('Camila Rodríguez','1010001009','camila.rodriguez@ejemplo.com','3115551009'),
            ('Felipe Morales','1010001010','felipe.morales@ejemplo.com','3115551010'),
            ('Cliente Sin Correo','1010001011','','3115551011'),
            ('Empresa Demo SAS','9009998881','compras@empresademo.example','6015552000'),
        ]
        clientes = []
        for i, (nombre, cedula, correo, tel) in enumerate(data):
            clientes.append(Cliente(nombre=nombre, cedula=cedula, correo=correo, telefono=tel))
        Cliente.objects.bulk_create(clientes)
        # backdate
        for i, c in enumerate(Cliente.objects.order_by('id')):
            Cliente.objects.filter(pk=c.pk).update(creado_en=aware(hoy - timedelta(days=40 - i), 10, 0))
        return list(Cliente.objects.order_by('id'))

    def _pick_lines(self, activos, combos, stock, comps, min_total=0):
        pool = [p for p in activos if stock.get(p.pk, 0) > 5]
        if not pool:
            pool = activos[:]
        self.rng.shuffle(pool)
        lines = []
        for p in pool[:self.rng.randint(2, 4)]:
            qty = 1 if p.precio_venta > 25000 else self.rng.randint(1, 2)
            lines.append((p, qty))
        if not lines:
            p = activos[0]
            lines.append((p, 1))
        total = sum(q * p.precio_venta for p, q in lines)
        if min_total and total < min_total:
            p = max(activos, key=lambda x: x.precio_venta)
            lines.append((p, 2))
        return lines

    def _credit_specs(self, clientes, hoy):
        specs = []
        # pagos/activos/vencidos/preexistentes con fechas de recordatorio
        defs = [
            ('pagado', 20, 'mensual', 2, 'full'),
            ('pagado', 12, 'quincenal', 3, 'full'),
            ('activo', 10, 'mensual', 3, 'partial_future'),
            ('activo', 5, 'quincenal', 4, 'partial_future'),
            ('vencido', 25, 'mensual', 4, 'cuota2'),
            ('vencido', 18, 'mensual', 3, 'none'),
            ('activo', 8, 'mensual', 3, 'none', 'vence_hoy'),      # cuota vence hoy
            ('activo', 7, 'quincenal', 3, 'none', 'vence_manana'),  # cuota vence mañana
            ('activo', 0, 'mensual', 2, 'today_partial'),            # venta de hoy a crédito
        ]
        for idx, d in enumerate(defs):
            role, off, freq, n, mode = d[0], d[1], d[2], d[3], d[4]
            tag = d[5] if len(d) > 5 else ''
            specs.append({
                'idx': idx,
                'role': role,
                'offset': off,
                'frecuencia': freq,
                'n': n,
                'abono_mode': mode,
                'tag': tag,
                'cliente': clientes[idx % len(clientes)],
            })
        return specs

    def _crear_pedidos_abiertos(self, mesas, vendedores_fact, productos, ap_hoy, now, admin_user):
        activos = [p for p in productos if p.estado == 'activo' and not p.es_combo and p.stock_actual > 0]
        mesa_libres = [m for m in mesas if m.tipo == 'mesa' and m.numero <= 5]
        start = ap_hoy + timedelta(minutes=20)
        end = now - timedelta(minutes=6)
        if end <= start:
            start = ap_hoy + timedelta(minutes=1)
            end = now - timedelta(minutes=1)
        for i, mesa in enumerate(mesa_libres):
            ts = start + timedelta(minutes=i * 8)
            if ts > end:
                ts = end
            mesero = vendedores_fact[i % len(vendedores_fact)]
            lineas = self._pick_lines(activos, [], {p.pk: p.stock_actual for p in productos}, {})
            pedido = Pedido.objects.create(mesa=mesa, mesero=mesero, subtotal=Decimal('0'), descuento=Decimal('0'), total=Decimal('0'), saldo_pendiente=Decimal('0'), estado='activo', sesion_inicio=ts)
            detalles = []
            for prod, q in lineas[:3]:
                detalles.append(DetallePedido(pedido=pedido, producto=prod, cantidad=Decimal(q), precio_unitario=Decimal(prod.precio_venta), subtotal=Decimal(q)*Decimal(prod.precio_venta), comision=Decimal(q)*Decimal(prod.comision), es_cortesia=False))
            DetallePedido.objects.bulk_create(detalles)
            pedido.calcular_totales()
            Pedido.objects.filter(pk=pedido.pk).update(fecha_apertura=ts, created_at=ts, updated_at=ts, sesion_inicio=ts, estado='activo')
            Mesa.objects.filter(pk=mesa.pk).update(estado='activo')
            # solicitud atendida (no pendiente) para coherencia
            sol = SolicitudPedido.objects.create(pedido=pedido, mesa=mesa, solicitante=mesero, estado='atendida', mensaje='Pedido enviado a cocina', version=1)
            SolicitudPedido.objects.filter(pk=sol.pk).update(created_at=ts + timedelta(minutes=1), updated_at=ts + timedelta(minutes=1))
            for d in DetallePedido.objects.filter(pedido=pedido):
                d.solicitud = sol
                d.save(update_fields=['solicitud'])
                DetallePedido.objects.filter(pk=d.pk).update(created_at=ts + timedelta(seconds=30))

    def _crear_ventas_parciales(self, mesas, vendedores_fact, productos, ap_hoy, now, admin_user, factura_num_start, stock):
        activos = [p for p in productos if p.estado == 'activo' and not p.es_combo and stock.get(p.pk, 0) > 5]
        parciales = [m for m in mesas if m.tipo == 'mesa' and m.numero in (6, 7)]
        start = ap_hoy + timedelta(minutes=35)
        factura_num = Factura.objects.aggregate(m=Max('numero'))['m'] or factura_num_start
        for i, mesa in enumerate(parciales):
            ts = start + timedelta(minutes=i * 20)
            if ts >= now - timedelta(minutes=3):
                ts = now - timedelta(minutes=4)
            mesero = vendedores_fact[(i+1) % len(vendedores_fact)]
            lineas = self._pick_lines(activos, [], {p.pk: p.stock_actual for p in productos}, {})
            subtotal = sum(Decimal(q)*Decimal(p.precio_venta) for p, q in lineas[:3])
            total = subtotal
            pago_monto = (total * Decimal('0.5')).quantize(Decimal('1'))
            saldo = total - pago_monto
            pedido = Pedido.objects.create(mesa=mesa, mesero=mesero, subtotal=subtotal, descuento=Decimal('0'), total=total, saldo_pendiente=saldo, estado='parcial', sesion_inicio=ts - timedelta(minutes=15))
            for prod, q in lineas[:3]:
                DetallePedido.objects.create(pedido=pedido, producto=prod, cantidad=Decimal(q), precio_unitario=Decimal(prod.precio_venta), subtotal=Decimal(q)*Decimal(prod.precio_venta), comision=Decimal(q)*Decimal(prod.comision), es_cortesia=False)
            factura_num += 1
            fac = Factura(numero=factura_num, pedido=pedido, mesa=mesa, mesero=mesero, metodo_pago='efectivo', subtotal=subtotal, descuento=Decimal('0'), total=pago_monto, valor_recibido=pago_monto, cambio=Decimal('0'), es_parcial=True, saldo_pendiente=saldo, es_abono=False)
            fac._skip_inventory_deduction = True
            fac.save()
            Pago.objects.create(factura=fac, pedido=pedido, metodo='efectivo', monto=pago_monto, valor_recibido=pago_monto, cambio=Decimal('0'), usuario=admin_user)
            Pedido.objects.filter(pk=pedido.pk).update(fecha_apertura=ts - timedelta(minutes=15), created_at=ts - timedelta(minutes=15), updated_at=ts, sesion_inicio=ts - timedelta(minutes=15), estado='parcial', saldo_pendiente=saldo)
            DetallePedido.objects.filter(pedido=pedido).update(created_at=ts - timedelta(minutes=10))
            Factura.objects.filter(pk=fac.pk).update(created_at=ts)
            Pago.objects.filter(factura=fac).update(created_at=ts)
            Mesa.objects.filter(pk=mesa.pk).update(estado='parcial')
            # descuento stock por primer pago parcial (como hace la app)
            for d in DetallePedido.objects.filter(pedido=pedido):
                prod = d.producto
                if prod.es_combo:
                    continue
                prev = int(stock.get(prod.pk, prod.stock_actual))
                q = int(d.cantidad)
                nuevo = max(0, prev - q)
                stock[prod.pk] = nuevo
                Producto.objects.filter(pk=prod.pk).update(stock_actual=nuevo)
                mi = MovimientoInventario.objects.create(producto=prod, tipo='venta', cantidad=Decimal(q), stock_anterior=Decimal(prev), stock_nuevo=Decimal(nuevo), motivo=f'Venta Pedido #{pedido.pk}', descripcion='Descuento automático por venta', usuario=None)
                MovimientoInventario.objects.filter(pk=mi.pk).update(created_at=ts)

    def _crear_creditos(self, credit_links, spec_defs, clientes, cajas, admin_user, hoy, now):
        # mapa de specs por offset+cliente para enlazar
        links_by_key = {}
        for spec, fac, ts in credit_links:
            links_by_key[spec['idx']] = (fac, ts)

        created = []
        for spec in spec_defs:
            link = links_by_key.get(spec['idx'])
            if not link:
                continue
            fac, ts_venta = link
            monto = Decimal(fac.total)
            credito = Credito.objects.create(
                factura=fac, cliente=spec['cliente'], cuotas_total=spec['n'], frecuencia=spec['frecuencia'],
                monto_total=monto, saldo_pendiente=monto, estado='activo', observaciones='Venta a crédito demo', es_preexistente=False,
            )
            Credito.objects.filter(pk=credito.pk).update(creado_en=ts_venta)
            # cuotas
            fechas = self._fechas_cuotas(spec, hoy)
            base = (monto / Decimal(spec['n'])).quantize(Decimal('0.01'))
            acum = Decimal('0')
            cuotas = []
            for i in range(1, spec['n'] + 1):
                mcu = base if i < spec['n'] else (monto - acum)
                acum += mcu
                cuotas.append(Cuota(credito=credito, numero=i, fecha_vencimiento=fechas[i-1], monto=mcu, monto_pagado=Decimal('0'), estado='pendiente'))
            Cuota.objects.bulk_create(cuotas)
            created.append((spec, credito, ts_venta))

        # Abonos
        for spec, credito, ts_venta in created:
            if spec['abono_mode'] == 'full':
                self._aplicar_abono(credito, credito.monto_total, 'transferencia', admin_user, ts_venta + timedelta(days=2), 'Abono total demo')
            elif spec['abono_mode'] == 'partial_future':
                monto = (credito.monto_total * Decimal('0.3')).quantize(Decimal('1'))
                self._aplicar_abono(credito, monto, 'efectivo', admin_user, ts_venta + timedelta(days=1), 'Abono parcial demo')
            elif spec['abono_mode'] == 'cuota2':
                cuota2 = credito.cuotas.order_by('numero').first()
                if cuota2 and credito.cuotas.count() >= 2:
                    cuota2 = credito.cuotas.order_by('numero')[1]
                    self._aplicar_abono(credito, Decimal(cuota2.monto), 'efectivo', admin_user, ts_venta + timedelta(days=1), 'Pago cuota 2', cuota=cuota2)
            elif spec['abono_mode'] == 'today_partial':
                monto = (credito.monto_total * Decimal('0.25')).quantize(Decimal('1'))
                ts_ab = min(now - timedelta(minutes=3), aware(hoy, max(9, now.hour), min(59, now.minute), 0))
                if ts_ab <= ts_venta:
                    ts_ab = ts_venta + timedelta(minutes=30)
                self._aplicar_abono(credito, monto, 'transferencia', admin_user, ts_ab, 'Abono registrado hoy')

        # Créditos preexistentes (sin factura)
        pre = [
            (clientes[9], Decimal('260000'), 'Saldo anterior cliente frecuente', 'partial'),
            (clientes[10], Decimal('180000'), 'Crédito anotado manualmente', 'none'),
            (clientes[11], Decimal('320000'), 'Cuenta previa empresa', 'paid'),
            (clientes[8], Decimal('150000'), 'Saldo anterior pagado', 'paid2'),
        ]
        for i, (cliente, monto, obs, mode) in enumerate(pre):
            c = Credito.objects.create(factura=None, cliente=cliente, cuotas_total=0, frecuencia='mensual', monto_total=monto, saldo_pendiente=monto, estado='activo', observaciones=obs, es_preexistente=True)
            Credito.objects.filter(pk=c.pk).update(creado_en=aware(hoy - timedelta(days=30 - i*3), 11, 0))
            if mode == 'partial':
                self._aplicar_abono(c, Decimal('100000'), 'efectivo', admin_user, aware(hoy - timedelta(days=6), 14, 0), 'Abono de crédito anotado')
            elif mode in ('paid', 'paid2'):
                self._aplicar_abono(c, monto, 'transferencia', admin_user, aware(hoy - timedelta(days=4 - i), 15, 0), 'Pago total crédito anotado')

        # Recalcular todos
        for c in Credito.objects.all():
            recalcular_cuotas(c)
            _recalcular_saldo(c)

    def _fechas_cuotas(self, spec, hoy):
        n = spec['n']
        if spec['tag'] == 'vence_hoy':
            base = hoy
        elif spec['tag'] == 'vence_manana':
            base = hoy + timedelta(days=1)
        elif spec['role'] == 'vencido':
            base = hoy - timedelta(days=20)
        elif spec['role'] == 'pagado':
            base = hoy - timedelta(days=25)
        else:
            base = hoy + timedelta(days=10)
        fechas = []
        for i in range(n):
            if spec['frecuencia'] == 'quincenal':
                fechas.append(base + timedelta(days=15*i))
            else:
                # mensual aproximado por 30 días para control demo
                fechas.append(base + timedelta(days=30*i))
        # asegurar recordatorio vence/antes
        if spec['tag'] == 'vence_hoy':
            fechas[0] = hoy
        if spec['tag'] == 'vence_manana':
            fechas[0] = hoy + timedelta(days=1)
        return fechas

    def _aplicar_abono(self, credito, monto, metodo, usuario, ts, observacion='', cuota=None):
        credito.refresh_from_db()
        monto = min(Decimal(monto), credito.saldo_pendiente)
        if monto <= 0:
            return None
        ab = Abono.objects.create(credito=credito, cuota=cuota, monto=monto, metodo=metodo, usuario=usuario, observacion=observacion, es_preexistente=credito.es_preexistente)
        fac = _facturar_abono(credito, monto, metodo, usuario, observacion=observacion)
        if fac is not None:
            Abono.objects.filter(pk=ab.pk).update(factura=fac)
            Factura.objects.filter(pk=fac.pk).update(created_at=ts)
            Pedido.objects.filter(pk=fac.pedido_id).update(fecha_apertura=ts - timedelta(minutes=1), fecha_cierre=ts, created_at=ts - timedelta(minutes=1), updated_at=ts)
            Pago.objects.filter(factura=fac).update(created_at=ts)
        Abono.objects.filter(pk=ab.pk).update(creado_en=ts)
        credito.refresh_from_db()
        recalcular_cuotas(credito)
        _recalcular_saldo(credito)
        return ab
