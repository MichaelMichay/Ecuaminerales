from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction, DatabaseError
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST
from django.shortcuts import render


from inventario.models import CodigoBarras
from usuarios.decorators import rol_requerido
from reportes.models import Auditoria
import json



from .servicios import (
    confirmar_despacho_rapido,
    ErrorDespachoRapido,
)
from .models import ConfiguracionDespachoRapido
from .forms import (
    ConfiguracionIVAForm,
    DatosDespachoRapidoForm,
)

# ============================================
# PANEL DEL BODEGUERO
# ============================================
@login_required
@rol_requerido(['Bodeguero'])
def panel_despacho_rapido(request):

    # Obtener configuración vigente del IVA.
    configuracion = (
        ConfiguracionDespachoRapido.objects
        .filter(clave=1)
        .first()
    )

    iva_configurada = configuracion is not None

    iva_porcentaje = (
        str(configuracion.iva_porcentaje)
        if iva_configurada
        else None
    )

    # Preparar formulario de destinatario y lugar.
    form_despacho = DatosDespachoRapidoForm()

    return render(
        request,
        'despacho_rapido/panel.html',
        {
            'iva_porcentaje': iva_porcentaje,
            'iva_configurada': iva_configurada,
            'form_despacho': form_despacho,
        }
    )
# ============================================
# CONFIGURACIÓN DEL IVA
# SOLO ADMINISTRADOR
# ============================================

@login_required
@rol_requerido(['Administrador'])
def configurar_iva_despacho_rapido(request):

    configuracion = (
        ConfiguracionDespachoRapido.objects
        .filter(pk=1)
        .first()
    )

    if request.method == 'POST':

        form = ConfiguracionIVAForm(
            request.POST,
            instance=configuracion
        )

        if form.is_valid():

            try:

                with transaction.atomic():

                    # Consultar la configuración vigente.
                    configuracion_actual = (
                        ConfiguracionDespachoRapido.objects
                        .select_for_update()
                        .filter(pk=1)
                        .first()
                    )

                    if configuracion_actual is None:

                        iva_anterior = None

                        configuracion_actual = (
                            ConfiguracionDespachoRapido()
                        )

                    else:

                        iva_anterior = (
                            configuracion_actual.iva_porcentaje
                        )

                    # Obtener el porcentaje validado.
                    iva_nuevo = form.cleaned_data[
                        'iva_porcentaje'
                    ]

                    # Actualizar la configuración.
                    configuracion_actual.iva_porcentaje = (
                        iva_nuevo
                    )

                    configuracion_actual.actualizado_por = (
                        request.user
                    )

                    configuracion_actual.save()

                    # Registrar auditoría.
                    Auditoria.objects.create(
                        usuario=request.user,
                        accion='CONFIGURACIÓN IVA DESPACHO RÁPIDO',
                        descripcion=(
                            f'El Administrador '
                            f'{request.user.username} '
                            f'actualizó el IVA del despacho rápido. '
                            f'Valor anterior: '
                            f'{iva_anterior if iva_anterior is not None else "Sin configurar"}%. '
                            f'Nuevo porcentaje: {iva_nuevo}%.'
                        )
                    )

                messages.success(
                    request,
                    'El porcentaje de IVA se guardó correctamente.'
                )

                return redirect(request.path)

            except DatabaseError:

                messages.error(
                    request,
                    'No fue posible actualizar el IVA '
                    'por un problema de base de datos.'
                )

        else:

            messages.error(
                request,
                'Revisa el porcentaje de IVA ingresado.'
            )

    else:

        form = ConfiguracionIVAForm(
            instance=configuracion
        )

    return render(
        request,
        'despacho_rapido/configurar_iva.html',
        {
            'form': form,
            'configuracion': configuracion
        }
    )
    
@login_required
@rol_requerido(['Bodeguero'])
@require_POST
def consultar_codigo_barras(request):

    codigo = (
        request.POST.get('codigo') or ''
    ).strip()

    # Validar el código recibido.
    if not codigo:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': 'Debe escanear un código de barras.'
            },
            status=400
        )

    if len(codigo) > 150:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': 'El código supera la longitud permitida.'
            },
            status=400
        )

    # Buscar el código y su lote.
    try:

        registro = (
            CodigoBarras.objects
            .select_related('lote__insumo')
            .get(
                codigo__iexact=codigo,
                activo=True
            )
        )

    except CodigoBarras.DoesNotExist:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': (
                    'El código no está registrado '
                    'o se encuentra inactivo.'
                )
            },
            status=404
        )

    except CodigoBarras.MultipleObjectsReturned:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': (
                    'Se encontraron códigos ambiguos. '
                    'Solicite una revisión del inventario.'
                )
            },
            status=409
        )

    lote = registro.lote
    insumo = lote.insumo

    # Verificar el producto.
    if not insumo.estado:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': 'El producto está inactivo.'
            },
            status=409
        )

    # Verificar las condiciones del lote.
    if not lote.activo or lote.provisional:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': 'El lote no está habilitado.'
            },
            status=409
        )

    if lote.stock_actual <= 0:

        return JsonResponse(
            {
                'ok': False,
                'mensaje': 'El lote no tiene stock disponible.'
            },
            status=409
        )

    # Devolver información sin descontar existencias.
    return JsonResponse(
        {
            'ok': True,
            'codigo': registro.codigo,
            'producto': {
                'id': insumo.id,
                'nombre': insumo.nombre_insumo,
                'unidad': insumo.unidad_medida,
                'valor_referencial': str(
                    insumo.valor_referencial
                ),
            },
            'lote': {
                'id': lote.id,
                'numero_lote': lote.numero_lote,
                'stock_disponible': str(
                    lote.stock_actual
                ),
            },
        }
    )
    

@login_required
@rol_requerido(['Bodeguero'])
@require_POST
def confirmar_despacho_rapido_http(request):
    """
    Recibe el carrito desde el navegador.

    El servicio se encarga de validar existencias,
    calcular valores y registrar el despacho.
    """

    # Limitar el tamaño de la solicitud.
    if len(request.body) > 32768:
        return JsonResponse(
            {
                "ok": False,
                "mensaje": "La solicitud es demasiado grande.",
            },
            status=413,
        )

    try:
        datos = json.loads(request.body)

    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {
                "ok": False,
                "mensaje": "El formato de la solicitud no es válido.",
            },
            status=400,
        )

    if not isinstance(datos, dict):
        return JsonResponse(
            {
                "ok": False,
                "mensaje": "Se esperaba un objeto JSON.",
            },
            status=400,
        )

    lugar_id = datos.get("lugar_id")
    carrito = datos.get("carrito")
    clave = datos.get("clave_idempotencia")

    if not clave:
        return JsonResponse(
            {
                "ok": False,
                "mensaje": "Falta la clave de confirmación.",
            },
            status=400,
        )

    if not lugar_id:
        return JsonResponse(
            {
                "ok": False,
                "mensaje": "Seleccione el lugar de consumo.",
            },
            status=400,
        )

    try:
        despacho = confirmar_despacho_rapido(
            bodeguero=request.user,
            lugar_id=lugar_id,
            carrito=carrito,
            clave_idempotencia=clave,
        )

    except ErrorDespachoRapido as error:
        return JsonResponse(
            {
                "ok": False,
                "mensaje": str(error),
            },
            status=409,
        )

    return JsonResponse(
        {
            "ok": True,
            "mensaje": "Despacho confirmado correctamente.",
            "despacho": {
                "id": despacho.pk,
                "codigo": despacho.codigo,
                "estado": despacho.estado,
                "lugar": despacho.lugar.nombre,
                "subtotal": str(
                    despacho.subtotal_referencial
                ),
                "iva_porcentaje": str(
                    despacho.iva_porcentaje
                ),
                "iva_valor": str(
                    despacho.iva_valor
                ),
                "total": str(
                    despacho.total_referencial
                ),
            },
        },
        status=200,
    )
@login_required
@rol_requerido(['Bodeguero'])
@require_GET
def consultar_estado_despacho_rapido(request):
    """
    Consulta si una confirmación de despacho ya fue registrada.

    No crea despachos ni modifica existencias.
    """

    from uuid import UUID

    from django.http import JsonResponse

    from .models import DespachoRapido

    clave = request.GET.get('clave_idempotencia', '').strip()

    if not clave:
        return JsonResponse({
            'ok': False,
            'mensaje': 'Debe proporcionar la clave de confirmación.'
        }, status=400)

    try:
        clave_validada = UUID(clave)
    except (ValueError, AttributeError, TypeError):
        return JsonResponse({
            'ok': False,
            'mensaje': 'La clave de confirmación no es válida.'
        }, status=400)

    despacho = (
        DespachoRapido.objects
        .filter(
            clave_idempotencia=clave_validada,
            bodeguero=request.user
        )
        .select_related('lugar')
        .first()
    )

    if despacho is None:
        return JsonResponse({
            'ok': True,
            'encontrado': False,
            'mensaje': 'No se encontró un despacho registrado con esta clave.'
        })

    return JsonResponse({
        'ok': True,
        'encontrado': True,
        'mensaje': 'Despacho localizado correctamente.',
        'despacho': {
            'id': despacho.pk,
            'codigo': despacho.codigo,
            'estado': despacho.estado,
            'lugar': despacho.lugar.nombre,
            'subtotal': str(despacho.subtotal_referencial),
            'iva_porcentaje': str(despacho.iva_porcentaje),
            'iva_valor': str(despacho.iva_valor),
            'total': str(despacho.total_referencial),
        }
    })