
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, OperationalError, transaction
import hashlib
import json
import uuid
from inventario.models import (
    CodigoBarras,
    Insumo,
    LoteInsumo,
    LugarConsumo,
    MovimientoInventario,
)
from django.db.models import F
from .models import (
    ConfiguracionDespachoRapido,
    DespachoRapido,
    DetalleDespachoRapido,
)


CENTAVO = Decimal("0.01")
MAX_CANTIDAD = Decimal("9999999999.99")


class ErrorDespachoRapido(Exception):
    """Error de validación del despacho rápido."""
    pass


def redondear(valor):
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def normalizar_carrito(carrito):
    """
    Recibe:
    [
        {"codigo": "CODIGO-001", "cantidad": "2.00"},
        {"codigo": "CODIGO-002", "cantidad": "3.00"}
    ]

    Agrupa códigos repetidos sin modificar el inventario.
    """

    if not isinstance(carrito, list) or not carrito:
        raise ErrorDespachoRapido(
            "El carrito no contiene materiales."
        )

    if len(carrito) > 100:
        raise ErrorDespachoRapido(
            "El carrito supera el límite de 100 líneas."
        )

    cantidades = defaultdict(lambda: Decimal("0.00"))

    for item in carrito:

        if not isinstance(item, dict):
            raise ErrorDespachoRapido(
                "El carrito contiene un registro inválido."
            )

        codigo = str(item.get("codigo") or "").strip()

        if not codigo:
            raise ErrorDespachoRapido(
                "Existe un producto sin código de barras."
            )

        max_longitud = CodigoBarras._meta.get_field(
            "codigo"
        ).max_length

        if len(codigo) > max_longitud:
            raise ErrorDespachoRapido(
                "Un código de barras supera la longitud permitida."
            )

        valor = item.get("cantidad")

        if isinstance(valor, bool) or valor is None:
            raise ErrorDespachoRapido(
                "La cantidad debe ser numérica."
            )

        try:
            cantidad = Decimal(str(valor))
        except (InvalidOperation, ValueError, TypeError):
            raise ErrorDespachoRapido(
                f"Cantidad inválida para el código {codigo}."
            )

        if not cantidad.is_finite() or cantidad <= 0:
            raise ErrorDespachoRapido(
                f"La cantidad de {codigo} debe ser mayor que cero."
            )

        if (
            cantidad > MAX_CANTIDAD
            or cantidad != redondear(cantidad)
        ):
            raise ErrorDespachoRapido(
                f"Cantidad fuera del rango permitido: {codigo}."
            )

        cantidades[codigo] += cantidad

        if cantidades[codigo] > MAX_CANTIDAD:
            raise ErrorDespachoRapido(
                f"Cantidad acumulada excesiva: {codigo}."
            )

    return dict(cantidades)



def calcular_huella_solicitud(
    *,
    bodeguero_id,
    lugar_id,
    cantidades,
):
    """
    Genera una huella estable del contenido del despacho.

    El orden de los productos no altera la huella.
    Los importes se calcularán nuevamente en el servidor.
    """

    datos = {
        "bodeguero_id": int(bodeguero_id),
        "lugar_id": int(lugar_id),
        "carrito": [
            {
                "codigo": codigo,
                "cantidad": str(cantidad),
            }
            for codigo, cantidad in sorted(cantidades.items())
        ],
    }

    contenido = json.dumps(
        datos,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    return hashlib.sha256(
        contenido.encode("utf-8")
    ).hexdigest()


@transaction.atomic
def _confirmar_despacho_rapido_transaccional(
    *,
    bodeguero,
    lugar_id,
    carrito,
    clave_idempotencia=None,
):
    """
    Confirma un despacho rápido.

    No acepta precios, IVA ni stock enviados
    desde el navegador: todos se consultan
    nuevamente en la base de datos.
    """

    # 1. Validar usuario responsable.

    rol = getattr(
        getattr(bodeguero, "rol", None),
        "nombre_rol",
        None
    )

    if (
        not getattr(bodeguero, "is_authenticated", False)
        or rol != "Bodeguero"
        or not getattr(bodeguero, "estado", True)
    ):
        raise ErrorDespachoRapido(
            "Solo un Bodeguero activo puede confirmar despachos."
        )

    # 2. Validar lugar de consumo.

    if isinstance(lugar_id, LugarConsumo):
        lugar_id = lugar_id.pk

    lugar = LugarConsumo.objects.filter(
        pk=lugar_id,
        estado=True
    ).first()

    if lugar is None:
        raise ErrorDespachoRapido(
            "Seleccione un lugar de consumo válido y activo."
        )

    # 3. Validar el carrito.

    cantidades = normalizar_carrito(carrito)
    
    # 3.1. Comprobar idempotencia de la solicitud.

    clave_uuid = None
    huella_solicitud = ""

    if clave_idempotencia is not None:

        try:
            clave_uuid = uuid.UUID(
                str(clave_idempotencia)
            )
        except (ValueError, TypeError, AttributeError):
            raise ErrorDespachoRapido(
                "La clave de confirmación no es válida."
            )

        huella_solicitud = calcular_huella_solicitud(
            bodeguero_id=bodeguero.pk,
            lugar_id=lugar.pk,
            cantidades=cantidades,
        )

        despacho_existente = (
            DespachoRapido.objects
            .filter(clave_idempotencia=clave_uuid)
            .first()
        )

        if despacho_existente is not None:

            if (
                despacho_existente.huella_solicitud
                != huella_solicitud
            ):
                raise ErrorDespachoRapido(
                    "Esta clave ya fue utilizada para "
                    "confirmar un despacho diferente."
                )

            return despacho_existente


    registros = {
        registro.codigo: registro
        for registro in (
            CodigoBarras.objects
            .select_for_update()
            .select_related("lote__insumo")
            .filter(codigo__in=cantidades.keys())
        )
    }

    cantidades_por_lote = defaultdict(
        lambda: Decimal("0.00")
    )

    lotes_ids = set()
    insumos_ids = set()

    for codigo, cantidad in cantidades.items():

        registro = registros.get(codigo)

        if registro is None or not registro.activo:
            raise ErrorDespachoRapido(
                f"Código inexistente o inactivo: {codigo}."
            )

        lote = registro.lote

        cantidades_por_lote[lote.pk] += cantidad

        lotes_ids.add(lote.pk)
        insumos_ids.add(lote.insumo_id)

    # 4. Bloquear los productos y lotes durante
    # la operación, cuando el motor de BD lo permite.

    insumos = (
        Insumo.objects
        .select_for_update()
        .filter(pk__in=insumos_ids)
        .in_bulk()
    )

    lotes = (
        LoteInsumo.objects
        .select_for_update()
        .filter(pk__in=lotes_ids)
        .in_bulk()
    )

    cantidades_por_insumo = defaultdict(
        lambda: Decimal("0.00")
    )

    lineas = []

    for lote_id in sorted(cantidades_por_lote):

        lote = lotes.get(lote_id)

        if lote is None:
            raise ErrorDespachoRapido(
                "Uno de los lotes ya no existe."
            )

        insumo = insumos.get(lote.insumo_id)
        cantidad = cantidades_por_lote[lote_id]

        if insumo is None or not insumo.estado:
            raise ErrorDespachoRapido(
                "El producto no está activo."
            )

        if not lote.activo or lote.provisional:
            raise ErrorDespachoRapido(
                f"El lote {lote.numero_lote} no está habilitado."
            )

        if lote.stock_actual < cantidad:
            raise ErrorDespachoRapido(
                f"Stock insuficiente en el lote {lote.numero_lote}."
            )

        cantidades_por_insumo[insumo.pk] += cantidad

        costo = Decimal(insumo.costo_adquisicion)
        referencia = Decimal(insumo.valor_referencial)

        if costo < 0 or referencia < 0:
            raise ErrorDespachoRapido(
                "El producto tiene valores económicos inválidos."
            )

        lineas.append({
            "insumo": insumo,
            "lote": lote,
            "cantidad": cantidad,
            "costo": costo,
            "referencia": referencia,
            "subtotal_costo": redondear(cantidad * costo),
            "subtotal_referencial": redondear(
                cantidad * referencia
            ),
        })

    # 5. Comprobar también el stock general.
    # Puede haber varios lotes del mismo producto.

    for insumo_id, cantidad in cantidades_por_insumo.items():

        insumo = insumos[insumo_id]

        if insumo.stock < cantidad:
            raise ErrorDespachoRapido(
                f"Stock general insuficiente: "
                f"{insumo.nombre_insumo}."
            )

    # 6. Consultar IVA vigente.

    configuracion = (
        ConfiguracionDespachoRapido.objects
        .select_for_update()
        .filter(pk=1)
        .first()
    )

    if configuracion is None:
        raise ErrorDespachoRapido(
            "El Administrador debe configurar el IVA."
        )

    iva_porcentaje = configuracion.iva_porcentaje

    if not Decimal("0") <= iva_porcentaje <= Decimal("100"):
        raise ErrorDespachoRapido(
            "La configuración del IVA es inválida."
        )

    subtotal_costo = sum(
        (linea["subtotal_costo"] for linea in lineas),
        Decimal("0.00")
    )

    subtotal_referencial = sum(
        (linea["subtotal_referencial"] for linea in lineas),
        Decimal("0.00")
    )

    iva_valor = redondear(
        subtotal_referencial
        * iva_porcentaje
        / Decimal("100")
    )

    total_referencial = subtotal_referencial + iva_valor

    # 7. Crear encabezado.
    # No se requieren datos personales del receptor.

    despacho = DespachoRapido.objects.create(
    bodeguero=bodeguero,
    destinatario="",
    lugar=lugar,
    clave_idempotencia=clave_uuid,
    huella_solicitud=huella_solicitud,
    iva_porcentaje=iva_porcentaje,
    subtotal_costo=subtotal_costo,
    subtotal_referencial=subtotal_referencial,
    iva_valor=iva_valor,
    total_referencial=total_referencial,
)

    # 8. Registrar detalles, descuentos y Kardex.

    for linea in lineas:

        insumo = linea["insumo"]
        lote = linea["lote"]
        cantidad = linea["cantidad"]

        stock_anterior = insumo.stock

        # Descuento condicionado para impedir
        # que el stock quede negativo.

        lote_actualizado = (
            LoteInsumo.objects
            .filter(
                pk=lote.pk,
                activo=True,
                provisional=False,
                stock_actual__gte=cantidad
            )
            .update(
                stock_actual=F("stock_actual") - cantidad
            )
        )

        if lote_actualizado != 1:
            raise ErrorDespachoRapido(
                f"No fue posible descontar el lote "
                f"{lote.numero_lote}."
            )

        insumo_actualizado = (
            Insumo.objects
            .filter(
                pk=insumo.pk,
                estado=True,
                stock__gte=cantidad
            )
            .update(
                stock=F("stock") - cantidad
            )
        )

        if insumo_actualizado != 1:
            raise ErrorDespachoRapido(
                f"No fue posible descontar "
                f"{insumo.nombre_insumo}."
            )

        insumo.stock = stock_anterior - cantidad

        DetalleDespachoRapido.objects.create(
            despacho=despacho,
            insumo=insumo,
            lote=lote,
            cantidad=cantidad,
            costo_unitario=linea["costo"],
            valor_referencial_unitario=linea["referencia"],
            subtotal_costo=linea["subtotal_costo"],
            subtotal_referencial=linea["subtotal_referencial"],
        )

        MovimientoInventario.objects.create(
            insumo=insumo,
            usuario=bodeguero,
            tipo_movimiento="SALIDA",
            cantidad=cantidad,
            stock_anterior=stock_anterior,
            stock_actual=insumo.stock,
            lote=lote,
            despacho_rapido=despacho,
            observacion=(
                f"Despacho rápido {despacho.codigo}. "
                f"Lote: {lote.numero_lote}. "
                f"Lugar: {lugar.nombre}."
            ),
        )

    return despacho



def confirmar_despacho_rapido(
    *,
    bodeguero,
    lugar_id,
    carrito,
    clave_idempotencia=None,
):
    """
    Confirma un despacho y controla conflictos de BD.

    Si otra solicitud guardó la misma clave, intenta
    recuperar el despacho existente sin descontar
    nuevamente las existencias.
    """

    try:
        return _confirmar_despacho_rapido_transaccional(
            bodeguero=bodeguero,
            lugar_id=lugar_id,
            carrito=carrito,
            clave_idempotencia=clave_idempotencia,
        )

    except IntegrityError:

        # No recuperar despachos sin clave de idempotencia.
        if clave_idempotencia is None:
            raise

        try:
            clave_uuid = uuid.UUID(str(clave_idempotencia))
        except (ValueError, TypeError, AttributeError):
            raise ErrorDespachoRapido(
                "La clave de confirmación no es válida."
            )

        # La transacción anterior ya se revirtió.
        # Ahora podemos consultar si otra solicitud
        # confirmó el mismo despacho.

        existente = (
            DespachoRapido.objects
            .filter(clave_idempotencia=clave_uuid)
            .first()
        )

        if existente is None:
            # No fue un conflicto recuperable de clave.
            raise

        cantidades = normalizar_carrito(carrito)

        huella = calcular_huella_solicitud(
            bodeguero_id=bodeguero.pk,
            lugar_id=lugar_id,
            cantidades=cantidades,
        )

        if existente.huella_solicitud != huella:
            raise ErrorDespachoRapido(
                "La clave ya fue utilizada para "
                "un despacho diferente."
            )

        # La solicitud coincide con el despacho existente.
        return existente

    except OperationalError as error:

        mensaje = str(error).lower()

        if (
            "database is locked" in mensaje
            or "database table is locked" in mensaje
            or "database schema is locked" in mensaje
        ):
            raise ErrorDespachoRapido(
                "La base de datos está ocupada por otra "
                "operación. No se pudo verificar la "
                "confirmación del despacho. Revise el "
                "historial antes de volver a intentarlo."
            ) from error

        raise
