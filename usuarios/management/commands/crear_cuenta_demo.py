"""
Crea (o reinicia) la cuenta demo compartida con tres meses de datos de ejemplo.

    python manage.py crear_cuenta_demo

Cada ejecucion borra los datos de la cuenta y los vuelve a crear, asi que
sirve tambien para limpiarla despues de que la hayan usado varias personas.
La cuenta queda sin contrasena usable: se entra con el boton de la landing o
del login (vista `entrar_demo`).
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from usuarios.demo import correo_demo

# (dias atras, categoria, tipo, monto, descripcion) por cada mes de ejemplo
MOVIMIENTOS_MES = [
    (1, 'Salario', 'INGRESO', 2400000, 'Salario del mes'),
    (2, 'Vivienda', 'EGRESO', 850000, 'Arriendo'),
    (3, 'Internet', 'EGRESO', 79900, 'Plan de internet'),
    (4, 'Alimentación', 'EGRESO', 186500, 'Mercado de la quincena'),
    (6, 'Transporte', 'EGRESO', 40000, 'Recarga tarjeta de transporte'),
    (8, 'Comida', 'EGRESO', 18500, 'Almuerzo'),
    (10, 'Servicios Públicos', 'EGRESO', 96300, 'Luz y agua'),
    (12, 'Entretenimiento', 'EGRESO', 45000, 'Cine con amigos'),
    (14, 'Freelance', 'INGRESO', 320000, 'Pago por una pagina web'),
    (16, 'Alimentación', 'EGRESO', 162800, 'Mercado de la quincena'),
    (18, 'Transporte', 'EGRESO', 40000, 'Recarga tarjeta de transporte'),
    (20, 'Salud', 'EGRESO', 38000, 'Farmacia'),
    (22, 'Comida', 'EGRESO', 27000, 'Domicilio'),
    (25, 'Ropa y Calzado', 'EGRESO', 119900, 'Tenis'),
]

PRESUPUESTOS = [
    ('Alimentación', 400000, 'Mercado del mes'),
    ('Transporte', 150000, 'Buses y metro'),
    ('Entretenimiento', 120000, 'Salidas'),
]

PROGRAMACIONES = [
    ('Salario', 'INGRESO', 2400000, 'Salario del mes', 'MENSUAL'),
    ('Vivienda', 'EGRESO', 850000, 'Arriendo', 'MENSUAL'),
    ('Internet', 'EGRESO', 79900, 'Plan de internet', 'MENSUAL'),
]


class Command(BaseCommand):
    help = 'Crea o reinicia la cuenta demo con tres meses de datos de ejemplo.'

    def handle(self, *args, **opciones):
        correo = correo_demo()
        if not correo:
            raise CommandError('DEMO_EMAIL esta vacio: define el correo de la cuenta demo.')

        with transaction.atomic():
            usuario = self._cuenta(correo)
            self._limpiar(usuario)
            total = self._movimientos(usuario)
            self._presupuestos(usuario)
            self._programaciones(usuario)
            self._meta(usuario)

        self.stdout.write(self.style.SUCCESS(
            f'Cuenta demo lista ({correo}): {total} movimientos, '
            f'{len(PRESUPUESTOS)} presupuestos, {len(PROGRAMACIONES)} programaciones y 1 meta.'
        ))

    # ── Cuenta ──────────────────────────────────────────────────────────

    def _cuenta(self, correo):
        Usuario = get_user_model()
        usuario = Usuario.objects.filter(email__iexact=correo).first()
        if usuario is None:
            usuario = Usuario.objects.create_user(email=correo, password=None)
        if usuario.is_staff or usuario.is_superuser:
            raise CommandError('El correo de la cuenta demo pertenece a un administrador. Usa otro DEMO_EMAIL.')
        usuario.username = 'Invitado'
        usuario.first_name = 'Invitado'
        usuario.last_name = 'Demo'
        usuario.avatar = 'clasico'
        usuario.is_active = True
        usuario.set_unusable_password()
        usuario.save()
        return usuario

    def _limpiar(self, usuario):
        """Borra lo que hayan dejado los visitantes anteriores."""
        from agente_financiero.models import AccionPendiente, MensajeChat
        from ahorros.models import AhorroMeta
        from dashboard.models import ResumenMensual
        from historial.models import AccionHistorial
        from movimientos.models import Movimiento
        from notificaciones.models import Notificacion
        from presupuesto.models import Presupuesto
        from programaciones.models import Programacion

        Movimiento.objects.filter(usuario=usuario).delete()
        Presupuesto.objects.filter(usuario=usuario).delete()
        Programacion.objects.filter(usuario=usuario).delete()
        AhorroMeta.objects.filter(usuario=usuario).delete()
        MensajeChat.objects.filter(usuario=usuario).delete()
        AccionPendiente.objects.filter(usuario=usuario).delete()
        Notificacion.objects.filter(usuario=usuario).delete()
        AccionHistorial.objects.filter(usuario=usuario).delete()
        ResumenMensual.objects.filter(usuario=usuario).delete()

    # ── Datos ───────────────────────────────────────────────────────────

    def _categoria(self, nombre, tipo):
        from categorias.models import Categoria

        activas = Categoria.objects.filter(tipo=tipo, activo=True)
        categoria = activas.filter(nombre__iexact=nombre).first() or activas.first()
        if categoria is None:
            raise CommandError(f'No hay categorias activas de tipo {tipo}.')
        return categoria

    def _movimientos(self, usuario):
        from movimientos.models import Movimiento

        hoy = timezone.localdate()
        total = 0
        for meses_atras in (2, 1, 0):
            inicio = _primer_dia(hoy, meses_atras)
            for dia, categoria, tipo, monto, descripcion in MOVIMIENTOS_MES:
                fecha = inicio + timedelta(days=dia - 1)
                if fecha > hoy:
                    continue
                Movimiento.objects.create(
                    usuario=usuario,
                    categoria=self._categoria(categoria, tipo),
                    tipo=tipo,
                    monto=Decimal(monto),
                    descripcion=descripcion,
                    fecha_registro=timezone.make_aware(datetime.combine(fecha, time(12, 0))),
                )
                total += 1
        return total

    def _presupuestos(self, usuario):
        from presupuesto.models import Presupuesto

        hoy = timezone.localdate()
        inicio = hoy.replace(day=1)
        fin = _primer_dia(hoy, -1) - timedelta(days=1)
        for categoria, limite, descripcion in PRESUPUESTOS:
            Presupuesto.objects.create(
                usuario=usuario,
                categoria=self._categoria(categoria, 'EGRESO'),
                limite=Decimal(limite),
                fecha_inicio=inicio,
                fecha_fin=fin,
                is_activo=True,
                descripcion=descripcion,
            )

    def _programaciones(self, usuario):
        from programaciones.models import Programacion

        hoy = timezone.localdate()
        proxima = _primer_dia(hoy, -1)
        for categoria, tipo, monto, descripcion, frecuencia in PROGRAMACIONES:
            Programacion.objects.create(
                usuario=usuario,
                categoria=self._categoria(categoria, tipo),
                tipo=tipo,
                monto_programado=Decimal(monto),
                descripcion=descripcion,
                fecha_inicio=proxima,
                frecuencia=frecuencia,
                proxima_ejecucion=proxima,
                activo=True,
            )

    def _meta(self, usuario):
        from ahorros.services import crear_meta, registrar_aporte

        hoy = timezone.localdate()
        meta = crear_meta(usuario, {
            'categoria': self._categoria('Viajes', 'AHORRO').pk,
            'monto_meta': '2000000',
            'frecuencia': 'MENSUAL',
            'fecha_meta': '',
            'cantidad_cuotas': '8',
            'descripcion': 'Viaje a Cartagena',
        })
        for monto in (Decimal('250000'), Decimal('200000')):
            registrar_aporte(meta, monto, extraordinario=True, hoy=hoy)
        return meta


def _primer_dia(hoy, meses_atras):
    """Primer dia del mes que esta `meses_atras` antes del actual (negativo = adelante)."""
    mes = hoy.month - meses_atras
    anio = hoy.year + (mes - 1) // 12
    mes = (mes - 1) % 12 + 1
    return date(anio, mes, 1)
