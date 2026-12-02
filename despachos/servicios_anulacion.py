"""Anulación documentada de despachos tradicionales con trazabilidad por lote.

No usar para despachos rápidos sin adaptar las relaciones del modelo.
"""

from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .models import Despacho, DetalleDespacho, OrdenTiro
from inventario.models import Insumo, LoteInsumo, MovimientoInventario
from polvorin.models import EntregaPolvorin
from reportes.models import Auditoria


class ErrorAnulacionDespacho(Exception):
    """La anulación no cumple las condiciones de seguridad."""


def anular_despacho_con_reintegro(
    *, despacho_id, usuario, motivo, referencia_acta,
    devolucion_fisica_confirmada=False,
):
    """Anula un despacho y reintegra SOLO materiales devueltos y verificados.

    Requisitos: Administrador activo; acta identificable; devolución física
    íntegra confirmada; sin entregas registradas en el Polvorín; todos los
    movimientos de salida trazados a lotes activos y no provisionales.
    Si cualquiera falla, no se modifica el inventario.
    """
    rol = getattr(getattr(usuario, 'rol', None), 'nombre_rol', None)
    if (
        not getattr(usuario, 'is_authenticated', False)
        or not getattr(usuario, 'is_active', False)
        or not getattr(usuario, 'estado', False)
        or not (getattr(usuario, 'is_superuser', False) or rol == 'Administrador')
    ):
        raise ErrorAnulacionDespacho('Solo un Administrador autorizado puede anular despachos.')

    if not isinstance(motivo, str) or not (10 <= len(motivo.strip()) <= 1000):
        raise ErrorAnulacionDespacho('Escribe un motivo de 10 a 1000 caracteres.')
    motivo = motivo.strip()

    if not isinstance(referencia_acta, str) or not (3 <= len(referencia_acta.strip()) <= 120):
        raise ErrorAnulacionDespacho('Indica la referencia del acta de devolución física.')
    referencia_acta = referencia_acta.strip()

    if devolucion_fisica_confirmada is not True:
        raise ErrorAnulacionDespacho(
            'No se puede reintegrar stock sin confirmar la devolución física completa.'
        )

    with transaction.atomic():
        despacho = (
            Despacho.objects.select_related('orden_tiro')
            .filter(pk=despacho_id)
            .first()
        )
        if despacho is None:
            raise ErrorAnulacionDespacho('El despacho no existe.')
        if despacho.estado != 'ENTREGADO' or despacho.stock_reintegrado:
            raise ErrorAnulacionDespacho('El despacho no admite una nueva anulación.')
        if despacho.orden_tiro.estado != 'DESPACHADA':
            raise ErrorAnulacionDespacho('La orden no está en estado DESPACHADA.')
        if Despacho.objects.filter(orden_tiro_id=despacho.orden_tiro_id).exclude(pk=despacho.pk).exists():
            raise ErrorAnulacionDespacho('La orden tiene otros despachos: requiere revisión manual.')
        if EntregaPolvorin.objects.filter(despacho_id=despacho.pk).exists():
            raise ErrorAnulacionDespacho(
                'Existe un registro en el Polvorín. No procede reintegro automático.'
            )

        movimientos = list(
            MovimientoInventario.objects.filter(despacho_id=despacho.pk)
            .select_related('lote', 'insumo')
            .order_by('pk')
        )
        if not movimientos or any(m.tipo_movimiento != 'SALIDA' for m in movimientos):
            raise ErrorAnulacionDespacho(
                'El despacho no contiene exclusivamente salidas originales verificables.'
            )

        por_lote = defaultdict(lambda: Decimal('0.00'))
        por_insumo = defaultdict(lambda: Decimal('0.00'))
        lotes = {}
        for movimiento in movimientos:
            cantidad = movimiento.cantidad
            if (
                movimiento.lote_id is None
                or cantidad is None
                or not cantidad.is_finite()
                or cantidad <= 0
                or movimiento.stock_anterior - cantidad != movimiento.stock_actual
            ):
                raise ErrorAnulacionDespacho(
                    'Hay movimientos sin trazabilidad de lote o con saldos inconsistentes.'
                )
            lote = movimiento.lote
            if (
                lote.insumo_id != movimiento.insumo_id
                or not lote.activo
                or lote.provisional
            ):
                raise ErrorAnulacionDespacho(
                    f'El lote {lote.numero_lote} no está habilitado para reintegro automático.'
                )
            lotes[lote.pk] = lote
            por_lote[lote.pk] += cantidad
            por_insumo[movimiento.insumo_id] += cantidad

        detalles = (
            DetalleDespacho.objects.filter(despacho_id=despacho.pk)
            .values('insumo_id')
            .annotate(total=Sum('cantidad'))
        )
        por_detalle = {fila['insumo_id']: fila['total'] for fila in detalles}
        if not por_detalle or dict(por_insumo) != por_detalle:
            raise ErrorAnulacionDespacho(
                'Los detalles del comprobante no coinciden con las salidas del Kardex.'
            )

        saldos = {}
        for insumo_id in por_insumo:
            insumo = Insumo.objects.get(pk=insumo_id)
            total_lotes = (
                LoteInsumo.objects.filter(insumo_id=insumo_id)
                .aggregate(total=Sum('stock_actual'))['total']
                or Decimal('0.00')
            )
            if insumo.stock != total_lotes:
                raise ErrorAnulacionDespacho(
                    f'El stock de {insumo.nombre_insumo} no coincide con sus lotes.'
                )
            saldos[insumo_id] = insumo.stock

        # Reclamar este despacho con actualización condicional: segunda anulación falla.
        actualizados = Despacho.objects.filter(
            pk=despacho.pk, estado='ENTREGADO', stock_reintegrado=False
        ).update(
            estado='ANULADO',
            motivo_anulacion=f'{motivo}\nActa de devolución: {referencia_acta}',
            fecha_anulacion=timezone.now(),
            anulado_por=usuario,
            stock_reintegrado=True,
        )
        if actualizados != 1:
            raise ErrorAnulacionDespacho('Otro proceso ya anuló este despacho.')

        actualizadas_orden = OrdenTiro.objects.filter(
            pk=despacho.orden_tiro_id, estado='DESPACHADA'
        ).update(estado='ANULADA')
        if actualizadas_orden != 1:
            raise ErrorAnulacionDespacho('La orden cambió de estado durante la anulación.')

        # Reponer las cantidades acumuladas para evitar sobrescribir saldos.
        for lote_id, cantidad in por_lote.items():
            lote = lotes[lote_id]
            if LoteInsumo.objects.filter(
                pk=lote_id, activo=True, provisional=False,
                stock_actual=lote.stock_actual,
            ).update(stock_actual=F('stock_actual') + cantidad) != 1:
                raise ErrorAnulacionDespacho('El saldo del lote cambió durante la anulación.')

        for insumo_id, cantidad in por_insumo.items():
            if Insumo.objects.filter(
                pk=insumo_id, stock=saldos[insumo_id]
            ).update(stock=F('stock') + cantidad) != 1:
                raise ErrorAnulacionDespacho('El saldo del producto cambió durante la anulación.')

        # El Kardex mantiene las salidas originales y añade entradas de reversión.
        saldos_kardex = dict(saldos)
        for salida in movimientos:
            insumo_id = salida.insumo_id
            anterior = saldos_kardex[insumo_id]
            actual = anterior + salida.cantidad
            saldos_kardex[insumo_id] = actual
            MovimientoInventario.objects.create(
                tipo_movimiento='ENTRADA',
                cantidad=salida.cantidad,
                stock_anterior=anterior,
                stock_actual=actual,
                observacion=(
                    f'Reversión de salida #{salida.pk} del despacho #{despacho.pk}. '
                    f'Lote: {salida.lote.numero_lote}. Acta: {referencia_acta}'
                ),
                insumo_id=insumo_id,
                lote_id=salida.lote_id,
                usuario=usuario,
                despacho_id=despacho.pk,
            )

        for insumo_id, esperado in saldos_kardex.items():
            actual = Insumo.objects.values_list('stock', flat=True).get(pk=insumo_id)
            total_lotes = (
                LoteInsumo.objects.filter(insumo_id=insumo_id)
                .aggregate(total=Sum('stock_actual'))['total']
                or Decimal('0.00')
            )
            if actual != esperado or actual != total_lotes:
                raise ErrorAnulacionDespacho('No coinciden los saldos después del reintegro.')

        Auditoria.objects.create(
            usuario=usuario,
            accion='ANULACIÓN',
            descripcion=(
                f'Anulación documentada del despacho #{despacho.pk}, '
                f'orden {despacho.orden_tiro.codigo_orden}. '
                f'Acta: {referencia_acta}. Motivo: {motivo}'
            ),
        )

        despacho.refresh_from_db()
        return despacho
