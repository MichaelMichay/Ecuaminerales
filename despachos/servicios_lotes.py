from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F, Sum

from .models import (
    OrdenTiro,
    MaterialOrden,
    Despacho,
    DetalleDespacho,
)
from inventario.models import (
    Insumo,
    LoteInsumo,
    MovimientoInventario,
)
from reportes.models import Auditoria, Notificacion
from usuarios.models import Usuario


class ErrorDespachoLotes(Exception):
    """Error de validación de un despacho por lotes."""
    pass


def validar_cantidad(valor):
    """Acepta cantidades positivas con un máximo de dos decimales."""
    try:
        cantidad = Decimal(str(valor).strip().replace(',', '.'))
    except (InvalidOperation, TypeError, ValueError):
        raise ErrorDespachoLotes('Se ingresó una cantidad inválida.')

    if not cantidad.is_finite():
        raise ErrorDespachoLotes('La cantidad debe ser un número válido.')

    if cantidad <= 0:
        raise ErrorDespachoLotes('La cantidad debe ser mayor que cero.')

    if cantidad > Decimal('9999999999.99'):
        raise ErrorDespachoLotes('La cantidad supera el límite permitido.')

    if cantidad != cantidad.quantize(Decimal('0.01')):
        raise ErrorDespachoLotes('Solo se permiten dos decimales.')

    return cantidad


def confirmar_despacho_por_lotes(*, orden_id, usuario, asignaciones):
    """
    Confirma una orden de tiro con cantidades distribuidas entre lotes.

    Cada asignación contiene: material_id, lote_id y cantidad.
    La operación completa se confirma o revierte como una sola transacción.
    """
    rol = getattr(getattr(usuario, 'rol', None), 'nombre_rol', None)

    if (
        not usuario.is_authenticated
        or not usuario.is_active
        or not usuario.estado
        or rol not in ('Administrador', 'Bodeguero')
    ):
        raise ErrorDespachoLotes('No tienes permiso para confirmar despachos.')

    if not isinstance(asignaciones, list) or not asignaciones:
        raise ErrorDespachoLotes('Debes seleccionar los lotes del despacho.')

    with transaction.atomic():
        # Evitar que una orden se confirme dos veces.
        actualizadas = OrdenTiro.objects.filter(
            pk=orden_id,
            estado__in=['PENDIENTE', 'APROBADA'],
        ).update(estado='DESPACHADA')

        if actualizadas != 1:
            raise ErrorDespachoLotes(
                'La orden no está pendiente o ya fue despachada.'
            )

        orden = OrdenTiro.objects.select_related('perforista').get(pk=orden_id)

        if Despacho.objects.filter(orden_tiro=orden).exists():
            raise ErrorDespachoLotes(
                'Esta orden ya tiene un despacho registrado.'
            )

        materiales = list(
            MaterialOrden.objects.filter(orden_tiro=orden)
            .select_related('insumo')
            .order_by('pk')
        )
        if not materiales:
            raise ErrorDespachoLotes('La orden no tiene materiales configurados.')

        materiales_por_id = {material.pk: material for material in materiales}
        cantidades_material = defaultdict(lambda: Decimal('0.00'))
        cantidades_lote = defaultdict(lambda: Decimal('0.00'))
        cantidades_insumo = defaultdict(lambda: Decimal('0.00'))
        filas = []
        combinaciones = set()
        lotes_consultados = {}

        # 1. Comprobar cada asignación y sumar por material, lote e insumo.
        for asignacion in asignaciones:
            if not isinstance(asignacion, dict):
                raise ErrorDespachoLotes('Formato de asignación inválido.')

            try:
                material_id = int(asignacion['material_id'])
                lote_id = int(asignacion['lote_id'])
            except (KeyError, ValueError, TypeError):
                raise ErrorDespachoLotes('Material o lote inválido.')

            cantidad = validar_cantidad(asignacion.get('cantidad'))
            material = materiales_por_id.get(material_id)
            if material is None:
                raise ErrorDespachoLotes(
                    'El material no pertenece a esta orden.'
                )

            combinacion = (material_id, lote_id)
            if combinacion in combinaciones:
                raise ErrorDespachoLotes(
                    'No repitas el mismo lote para un material.'
                )
            combinaciones.add(combinacion)

            if lote_id not in lotes_consultados:
                lotes_consultados[lote_id] = (
                    LoteInsumo.objects.filter(pk=lote_id).first()
                )
            lote = lotes_consultados[lote_id]

            if lote is None:
                raise ErrorDespachoLotes('El lote seleccionado no existe.')
            if lote.insumo_id != material.insumo_id:
                raise ErrorDespachoLotes(
                    'El lote no corresponde al producto solicitado.'
                )
            if not lote.activo or lote.provisional:
                raise ErrorDespachoLotes(
                    f'El lote {lote.numero_lote} no está habilitado para despachar.'
                )

            cantidades_material[material_id] += cantidad
            cantidades_lote[lote_id] += cantidad
            cantidades_insumo[material.insumo_id] += cantidad
            filas.append((material, lote, cantidad))

        # 2. Debe entregarse exactamente lo solicitado por cada material.
        for material in materiales:
            solicitada = validar_cantidad(material.cantidad)
            asignada = cantidades_material[material.pk]
            if asignada != solicitada:
                raise ErrorDespachoLotes(
                    f'{material.insumo.nombre_insumo}: '
                    f'solicitado {solicitada}, asignado {asignada}.'
                )

        # 3. Validar stock total por lote (aunque se repita en varios materiales).
        for lote_id, cantidad in cantidades_lote.items():
            lote = lotes_consultados[lote_id]
            if lote.stock_actual < cantidad:
                raise ErrorDespachoLotes(
                    f'Stock insuficiente en lote {lote.numero_lote}.'
                )

        # 4. Verificar que el producto está activo y que sus saldos cuadran.
        saldos_iniciales = {}
        for insumo_id, cantidad in cantidades_insumo.items():
            insumo = Insumo.objects.get(pk=insumo_id)
            if not insumo.estado:
                raise ErrorDespachoLotes(
                    f'El producto {insumo.nombre_insumo} '
                    'se encuentra desactivado y no puede utilizarse.'
                )

            total_lotes = (
                LoteInsumo.objects.filter(insumo_id=insumo_id)
                .aggregate(total=Sum('stock_actual'))['total']
                or Decimal('0.00')
            )
            if insumo.stock != total_lotes:
                raise ErrorDespachoLotes(
                    f'El inventario de {insumo.nombre_insumo} '
                    'presenta diferencias entre stock y lotes.'
                )
            if insumo.stock < cantidad:
                raise ErrorDespachoLotes(
                    f'Stock insuficiente de {insumo.nombre_insumo}.'
                )
            saldos_iniciales[insumo_id] = insumo.stock

        # 5. Crear el encabezado. Si falla cualquier paso, se revierte.
        despacho = Despacho.objects.create(
            orden_tiro=orden,
            bodeguero=usuario,
            estado='ENTREGADO',
            observacion='Despacho registrado por lotes.',
        )

        # 6. Descontar cada lote exactamente una vez por su cantidad acumulada.
        for lote_id, cantidad_total in cantidades_lote.items():
            lote = lotes_consultados[lote_id]
            actualizados = LoteInsumo.objects.filter(
                pk=lote_id,
                activo=True,
                provisional=False,
                stock_actual__gte=cantidad_total,
            ).update(stock_actual=F('stock_actual') - cantidad_total)

            if actualizados != 1:
                raise ErrorDespachoLotes(
                    f'No se pudo descontar el lote {lote.numero_lote}.'
                )

        # 7. Descontar el stock general UNA vez por producto.
        for insumo_id, cantidad_total in cantidades_insumo.items():

            actualizados = Insumo.objects.filter(
                pk=insumo_id,
                estado=True,
                stock__gte=cantidad_total,
            ).update(
                stock=F('stock') - cantidad_total
            )

            if actualizados != 1:
                raise ErrorDespachoLotes(
                    f'No se pudo actualizar el stock del producto ID {insumo_id}.'
                )
        # 8. Registrar saldos consecutivos por asignación en el Kardex.
        saldos_kardex = dict(saldos_iniciales)
        for material, lote, cantidad in filas:
            insumo_id = material.insumo_id
            anterior = saldos_kardex[insumo_id]
            actual = anterior - cantidad
            saldos_kardex[insumo_id] = actual

            MovimientoInventario.objects.create(
                tipo_movimiento='SALIDA',
                cantidad=cantidad,
                stock_anterior=anterior,
                stock_actual=actual,
                observacion=(
                    f'Salida por orden {orden.codigo_orden}. '
                    f'Lote: {lote.numero_lote}'
                ),
                insumo=material.insumo,
                lote=lote,
                usuario=usuario,
                despacho=despacho,
            )

        # 9. Un detalle tradicional por cada material solicitado.
        for material in materiales:
            DetalleDespacho.objects.create(
                despacho=despacho,
                insumo=material.insumo,
                cantidad=material.cantidad,
            )

        # 10. Comprobar saldos finales y emitir notificaciones de mínimo.
        for insumo_id in cantidades_insumo:
            insumo = Insumo.objects.get(pk=insumo_id)
            total_lotes = (
                LoteInsumo.objects.filter(insumo_id=insumo_id)
                .aggregate(total=Sum('stock_actual'))['total']
                or Decimal('0.00')
            )
            if (
                insumo.stock != total_lotes
                or insumo.stock != saldos_kardex[insumo_id]
            ):
                raise ErrorDespachoLotes(
                    'No coinciden los saldos finales del inventario.'
                )

            if insumo.stock <= insumo.stock_minimo:
                destinatarios = Usuario.objects.filter(
                    rol__nombre_rol__in=['Administrador', 'Bodeguero'],
                    estado=True,
                )
                for destinatario in destinatarios:
                    Notificacion.objects.create(
                        usuario=destinatario,
                        mensaje=(
                            f'El insumo {insumo.nombre_insumo} '
                            'está en stock bajo.'
                        ),
                    )

        # 11. Registrar una auditoría por confirmación.
        Auditoria.objects.create(
            usuario=usuario,
            accion='APROBACIÓN DE ORDEN',
            descripcion=(
                f'Se despachó la orden {orden.codigo_orden} '
                'con descuento y trazabilidad por lotes.'
            ),
        )

        return despacho
