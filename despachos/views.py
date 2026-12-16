"""Vistas de la aplicación despachos de ECUMINERALES.

Organización: consultas y paneles, vistas de órdenes, operaciones de despacho,
comprobantes PDF, reporte semanal y correcciones administrativas.
Las reglas de negocio y los servicios existentes se conservan en sus módulos.
"""

# =====================================================================
# 1. IMPORTACIONES
# =====================================================================

# Biblioteca estándar de Python.
import json
import os
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from xml.sax.saxutils import escape

# Componentes de Django.
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.core import signing
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_http_methods, require_POST

# Generación de documentos PDF con ReportLab.
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

# Modelos y permisos de otras aplicaciones del proyecto.
from inventario.models import Insumo, LoteInsumo, MovimientoInventario
from polvorin.models import EntregaPolvorin
from reportes.models import Auditoria
from usuarios.decorators import rol_requerido
from usuarios.models import Usuario

# Formularios, modelos y servicios propios de despachos.
from .forms import OrdenTiroForm
from .models import Despacho, DetalleDespacho, MaterialOrden, OrdenTiro
from .servicios_anulacion import ErrorAnulacionDespacho, anular_despacho_con_reintegro
from .servicios_lotes import ErrorDespachoLotes, confirmar_despacho_por_lotes


# =====================================================================
# 2. CONSTANTES Y CONFIGURACIÓN DEL REPORTE
# =====================================================================


# Colores y etiquetas del reporte semanal.
COLOR_AZUL_MARCA = colors.HexColor('#243b80')
COLOR_GRIS_GRUPO = colors.HexColor('#d9d9d9')
COLOR_CREMA_GRUPO = colors.HexColor('#fdebd0')
COLOR_VERDE_GRUPO = colors.HexColor('#d9ead3')
COLOR_NARANJA_SALDO = colors.HexColor('#f5a623')
COLOR_GRIS_CLARO_LABEL = colors.HexColor('#f2f2f2')

DIAS_SEMANA = ['Lunes', 'Martes', 'Miercoles', 'Jueves', 'Viernes', 'Sabado', 'Domingo']
TIPO_MOVIMIENTO_ENTRADA = 'ENTRADA'

# Configuración heredada: se mantiene por compatibilidad con otros módulos.
PRODUCTOS_EXPLOSIVOS = [
    {'nombre_insumo': 'FULMINANTE', 'nombre': 'FULMINANTE', 'color': COLOR_GRIS_GRUPO},
    {'nombre_insumo': 'RIODIN', 'nombre': 'RIODIN', 'color': COLOR_CREMA_GRUPO},
    {'nombre_insumo': 'EMULNOR', 'nombre': 'EMULNOR', 'color': COLOR_CREMA_GRUPO},
    {'nombre_insumo': 'MECHA_NEGRA', 'nombre': 'MECHA NEGRA', 'color': COLOR_VERDE_GRUPO},
]

# Mínimo de filas visuales del reporte por día; NO es un límite de consulta.
MOVIMIENTOS_POR_DIA = 5


# =====================================================================
# 3. PANELES Y CONSULTAS
# =====================================================================


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def panel_bodeguero(request):
    """Muestra las órdenes pendientes y los materiales registrados de cada una."""

    ordenes = OrdenTiro.objects.filter(
        estado='PENDIENTE'
    ).order_by('-fecha_orden')

    ordenes_materiales = []

    for orden in ordenes:
        materiales = MaterialOrden.objects.filter(
            orden_tiro=orden
        ).select_related('insumo')

        ordenes_materiales.append({
            'orden': orden,
            'materiales': materiales
        })

    return render(
        request,
        'despachos/panel_bodeguero.html',
        {
            'ordenes_materiales': ordenes_materiales,
            'puede_editar_borrador': (request.user.rol.nombre_rol == 'Bodeguero'
                                       and request.user.is_active and request.user.estado)
        }
    )


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def ordenes_bodeguero(request):
    """Presenta la vista heredada de órdenes pendientes del bodeguero."""

    ordenes = OrdenTiro.objects.filter(
        estado='PENDIENTE'
    ).order_by('-fecha_orden')

    ordenes_materiales = []

    for orden in ordenes:
        materiales = MaterialOrden.objects.filter(orden_tiro=orden).select_related('insumo')

        ordenes_materiales.append({
            'orden': orden,
            'materiales': materiales
        })

    return render(request, 'despachos/ordenes_bodeguero.html', {
        'ordenes_materiales': ordenes_materiales,
            'puede_editar_borrador': (request.user.rol.nombre_rol == 'Bodeguero'
                                       and request.user.is_active and request.user.estado)
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def historial_bodeguero(request):
    """Muestra todos los despachos al administrador o los propios al bodeguero."""

    if request.user.rol.nombre_rol == 'Administrador':
        despachos = Despacho.objects.all().order_by('-fecha_despacho')
    else:
        despachos = Despacho.objects.filter(
            bodeguero=request.user
        ).order_by('-fecha_despacho')

    return render(request, 'despachos/historial_bodeguero.html', {
        'despachos': despachos
    })


@login_required
@rol_requerido(['Administrador', 'Perforista'])
def panel_perforista(request):
    """Muestra los indicadores y las cinco órdenes más recientes del usuario."""

    ordenes = OrdenTiro.objects.filter(
        perforista=request.user
    ).order_by('-fecha_orden')

    total_ordenes = ordenes.count()
    pendientes = ordenes.filter(estado='PENDIENTE').count()
    despachadas = ordenes.filter(estado='DESPACHADA').count()
    rechazadas = ordenes.filter(estado='RECHAZADA').count()

    ultimas_ordenes = ordenes[:5]

    return render(request, 'despachos/panel_perforista.html', {
        'total_ordenes': total_ordenes,
        'pendientes': pendientes,
        'despachadas': despachadas,
        'rechazadas': rechazadas,
        'ultimas_ordenes': ultimas_ordenes
    })


@login_required
@rol_requerido(['Administrador', 'Perforista'])
def mis_ordenes_perforista(request):
    """Lista y pagina las órdenes asociadas al usuario autenticado."""

    ordenes = OrdenTiro.objects.filter(
        perforista=request.user
    ).order_by('-fecha_orden')

    paginator = Paginator(ordenes, 10)
    page_number = request.GET.get('page')
    ordenes = paginator.get_page(page_number)

    return render(request, 'despachos/mis_ordenes_perforista.html', {
        'ordenes': ordenes,
        'page_obj': ordenes
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero', 'Perforista'])
def lista_ordenes(request):
    """Lista las órdenes con filtros de código, estado y fechas; pagina el resultado."""
    buscar = request.GET.get('buscar')
    estado = request.GET.get('estado')
    fecha_inicio = request.GET.get('fecha_inicio')
    fecha_fin = request.GET.get('fecha_fin')

    ordenes = OrdenTiro.objects.all().order_by('-fecha_orden')

    if buscar:
        ordenes = ordenes.filter(codigo_orden__icontains=buscar)

    if estado:
        ordenes = ordenes.filter(estado=estado)

    if fecha_inicio:
        ordenes = ordenes.filter(fecha_orden__date__gte=fecha_inicio)

    if fecha_fin:
        ordenes = ordenes.filter(fecha_orden__date__lte=fecha_fin)

    paginator = Paginator(ordenes, 10)
    page_number = request.GET.get('page')
    ordenes = paginator.get_page(page_number)

    return render(request, 'despachos/lista_ordenes.html', {
        'ordenes': ordenes,
        'buscar': buscar,
        'estado': estado,
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'page_obj': ordenes
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def lista_despachos(request):
    """Consulta los despachos por intervalo de fechas y pagina los resultados."""
    fecha_inicio = request.GET.get('fecha_inicio')
    fecha_fin = request.GET.get('fecha_fin')

    despachos = Despacho.objects.all().order_by('-fecha_despacho')

    if fecha_inicio:
        despachos = despachos.filter(fecha_despacho__date__gte=fecha_inicio)

    if fecha_fin:
        despachos = despachos.filter(fecha_despacho__date__lte=fecha_fin)

    paginator = Paginator(despachos, 10)
    page_number = request.GET.get('page')
    despachos = paginator.get_page(page_number)

    return render(request, 'despachos/lista_despachos.html', {
        'despachos': despachos,
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'page_obj': despachos
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def detalle_despacho(request, id):
    """Muestra la cabecera de un despacho y sus detalles asociados."""

    despacho = get_object_or_404(Despacho, id=id)

    detalles = DetalleDespacho.objects.filter(
        despacho=despacho
    )

    return render(
        request,
        'despachos/detalle_despacho.html',
        {
            'despacho': despacho,
            'detalles': detalles
        }
    )


# =====================================================================
# 4. GESTIÓN DE ÓRDENES
# =====================================================================


def calcular_materiales(cantidad_tiros, metros_mecha=1.8):
    """Función auxiliar heredada que devuelve los valores utilizados por la vista antigua. Se conserva sin modificar."""

    dinamita = cantidad_tiros * 1

    fulminantes = cantidad_tiros * 1

    mecha = (cantidad_tiros * float(metros_mecha)) + 2

    nitrato = cantidad_tiros * 5

    return {
        'dinamita': dinamita,
        'fulminantes': fulminantes,
        'mecha': mecha,
        'nitrato': nitrato
    }


def _opciones_materiales_orden():
    """Catálogo vigente para la revisión autorizada; conserva los filtros existentes."""
    explosivos_disponibles = Insumo.objects.filter(
        estado=True
    ).filter(
        Q(nombre_insumo__icontains='EMULNOR') |
        Q(nombre_insumo__icontains='RIODIN') |
        Q(nombre_insumo__icontains='RIOGEL') |
        Q(nombre_insumo__icontains='DINAMITA')
    ).order_by('nombre_insumo', 'id')

    mechas_disponibles = Insumo.objects.filter(
        estado=True,
        nombre_insumo__icontains='MECHA'
    ).order_by('nombre_insumo', 'id')
    return explosivos_disponibles, mechas_disponibles


def _cantidades_revision_orden(orden):
    """Valores de referencia de la orden mediante la lógica preexistente."""
    cantidad_tiros = orden.cantidad_tiros
    metros_mecha = Decimal(str(orden.metros_mecha))
    if cantidad_tiros <= 0 or metros_mecha <= 0:
        raise ValueError('Los datos de la orden deben ser mayores que cero.')
    cantidad_explosivo = Decimal(
        cantidad_tiros
    )
    cantidad_fulminante = Decimal(
        cantidad_tiros
    )
    cantidad_mecha = (
        Decimal(cantidad_tiros)
        * metros_mecha
    ).quantize(Decimal('0.01'))
    cantidad_nitrato = (
        Decimal(cantidad_tiros)
        * Decimal('5')
    )
    return (cantidad_explosivo, cantidad_fulminante, cantidad_mecha, cantidad_nitrato)


def _insumos_generados_revision():
    """Conserva la selección de referencias definida por el sistema."""
    fulminante = Insumo.objects.filter(
        estado=True,
        nombre_insumo__icontains='FULMINANTE'
    ).order_by('id').first()
    nitrato = Insumo.objects.filter(
        estado=True
    ).filter(
        Q(nombre_insumo__icontains='NITRATO') |
        Q(nombre_insumo__icontains='ANFO')
    ).order_by('id').first()
    return fulminante, nitrato


def _materiales_revision_existente(orden, data, explosivos_disponibles, mechas_disponibles):
    """Reutiliza las validaciones y reglas preexistentes, sin modificar sus valores."""
    cantidades = _cantidades_revision_orden(orden)

    explosivo_id = data.get(
        'explosivo_id'
    )

    mecha_id = data.get(
        'mecha_id'
    )

    explosivo = explosivos_disponibles.filter(
        pk=explosivo_id
    ).first() if (
        explosivo_id and explosivo_id.isdigit()
    ) else None

    mecha = mechas_disponibles.filter(
        pk=mecha_id
    ).first() if (
        mecha_id and mecha_id.isdigit()
    ) else None

    # ==============================
    # PRODUCTOS COMPLEMENTARIOS
    # ==============================

    fulminante, nitrato = _insumos_generados_revision()

    errores = []

    if explosivo is None:
        errores.append(
            'Selecciona un explosivo activo.'
        )

    if mecha is None:
        errores.append(
            'Selecciona una mecha activa.'
        )

    if fulminante is None:
        errores.append(
            'No existe un fulminante activo.'
        )

    if nitrato is None:
        errores.append(
            'No existe nitrato o ANFO activo.'
        )
    if errores:
        raise ValueError(' '.join(errores))
    return list(zip((explosivo, fulminante, mecha, nitrato), cantidades))


@login_required
@rol_requerido(['Administrador', 'Bodeguero', 'Perforista'])
def crear_orden(request):
    """Registra la solicitud y reserva la selección de materiales al bodeguero."""

    rol_actual = request.user.rol.nombre_rol

    # ==========================================
    # PRODUCTOS DISPONIBLES
    # ==========================================

    requiere_materiales = rol_actual == 'Bodeguero'
    explosivos_disponibles, mechas_disponibles = (
        _opciones_materiales_orden() if requiere_materiales else (None, None)
    )

    # ==========================================
    # PROCESAR FORMULARIO
    # ==========================================

    if request.method == 'POST':
        data = request.POST.copy()

        # --------------------------------------
        # IDENTIFICAR PERFORISTA Y BODEGUERO
        # --------------------------------------

        if rol_actual == 'Perforista':
            data['perforista'] = request.user.id

            bodeguero = Usuario.objects.filter(
                rol__nombre_rol='Bodeguero',
                estado=True
            ).order_by('id').first()

            if bodeguero is None:
                messages.error(
                    request,
                    'No existe un bodeguero activo '
                    'para recibir la orden.'
                )

                return redirect('crear_orden')

            data['bodeguero'] = bodeguero.id

        # ======================================
        # VALIDAR FECHA
        # ======================================

        fecha_orden_valor = timezone.now()

        fecha_orden_raw = data.get('fecha_orden') if rol_actual != 'Perforista' else None

        if fecha_orden_raw:
            try:
                fecha_parseada = datetime.strptime(
                    fecha_orden_raw,
                    '%Y-%m-%dT%H:%M'
                )

                if timezone.is_naive(fecha_parseada):
                    fecha_parseada = timezone.make_aware(
                        fecha_parseada,
                        timezone.get_current_timezone()
                    )

                if fecha_parseada > timezone.now():
                    messages.error(
                        request,
                        'La fecha de la orden '
                        'no puede ser futura.'
                    )

                    return redirect('crear_orden')

                fecha_orden_valor = fecha_parseada

            except ValueError:
                messages.error(
                    request,
                    'El formato de fecha no es válido.'
                )

                return redirect('crear_orden')

        # ======================================
        # VALIDAR FORMULARIO
        # ======================================

        form_orden = OrdenTiroForm(data)

        if form_orden.is_valid():
            orden = form_orden.save(commit=False)

            orden.estado = 'PENDIENTE'
            orden.fecha_orden = fecha_orden_valor

            # ==================================
            # VALIDAR CANTIDADES
            # ==================================

            cantidad_tiros = orden.cantidad_tiros

            metros_mecha = Decimal(
                str(orden.metros_mecha)
            )

            if cantidad_tiros <= 0 or metros_mecha <= 0:
                messages.error(
                    request,
                    'La cantidad de tiros y los '
                    'metros de mecha deben ser '
                    'mayores que cero.'
                )

            else:
                try:
                    materiales_orden = (
                        _materiales_revision_existente(
                            orden, data, explosivos_disponibles, mechas_disponibles
                        ) if requiere_materiales else []
                    )
                except ValueError as error:
                    messages.error(request, f'No se pudo crear la orden: {error}')
                else:
                    with transaction.atomic():
                        orden.save()
                        for insumo, cantidad in materiales_orden:
                            MaterialOrden.objects.create(
                                orden_tiro=orden, insumo=insumo, cantidad=cantidad
                            )
                        Auditoria.objects.create(
                            usuario=request.user,
                            accion='SOLICITUD DE ORDEN',
                            descripcion=(
                                f'Solicitud {orden.codigo_orden} registrada por '
                                f'{request.user.username}. Perforista: '
                                f'{orden.perforista.username}. Lugar: {orden.lugar.nombre}. '
                                + ('Materiales registrados por el bodeguero.' if requiere_materiales
                                   else 'Pendiente de revisión de materiales.')
                            )
                        )
                    messages.success(request, f'Orden {orden.codigo_orden} creada correctamente. '
                                     'Pendiente de revisión del Bodeguero.')
                    return redirect('mis_ordenes_perforista' if rol_actual == 'Perforista' else 'ordenes')

        else:
            messages.error(
                request,
                'No se pudo crear la orden. '
                'Revisa los datos del formulario.'
            )

    else:
        form_orden = OrdenTiroForm()

    # ==========================================
    # CONTEXTO PARA LAS PLANTILLAS
    # ==========================================

    contexto = {
        'form_orden': form_orden,
        'requiere_materiales': requiere_materiales,
        'explosivos_disponibles': explosivos_disponibles,
        'mechas_disponibles': mechas_disponibles,
        'explosivo_seleccionado': (
            request.POST.get('explosivo_id', '')
        ),
        'mecha_seleccionada': (
            request.POST.get('mecha_id', '')
        ),
    }

    # ==========================================
    # PLANTILLA SEGÚN EL ROL
    # ==========================================

    if rol_actual == 'Perforista':
        return render(
            request,
            'despachos/crear_orden_perforista.html',
            contexto
        )

    return render(
        request,
        'despachos/crear_orden.html',
        contexto
    )


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def aprobar_orden_bodeguero(request, id):
    """Comprueba el estado de la orden y redirige a la vista de confirmación."""

    orden = get_object_or_404(
        OrdenTiro,
        pk=id
    )

    if orden.estado not in ['PENDIENTE', 'APROBADA']:
        messages.error(
            request,
            'Esta orden no está disponible para despachar.'
        )
        return redirect('panel_bodeguero')

    if Despacho.objects.filter(orden_tiro=orden).exists():
        messages.error(
            request,
            'Esta orden ya tiene un despacho registrado.'
        )
        return redirect('panel_bodeguero')

    if not MaterialOrden.objects.filter(orden_tiro=orden).exists():
        messages.error(request, 'La orden requiere revisión de materiales por el bodeguero.')
        return redirect('panel_bodeguero')

    return redirect(
        'confirmar_despacho_lotes',
        orden_id=orden.id
    )


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def rechazar_orden_bodeguero(request, id):
    """Registra el rechazo de una orden y deja constancia en la auditoría."""

    orden = OrdenTiro.objects.get(id=id)

    orden.estado = 'RECHAZADA'

    orden.save()

    Auditoria.objects.create(
        usuario=request.user,
        accion='RECHAZO DE ORDEN',
        descripcion=f'Se rechazó la orden {orden.codigo_orden}.'
    )

    messages.warning(
        request,
        'Orden rechazada correctamente.'
    )

    return redirect('panel_bodeguero')


def _validar_cantidad_revision(valor, identificador):
    """Misma validación de cantidades para registro y edición."""
    cantidad = Decimal(valor.strip().replace(',', '.'))
    if (
        not cantidad.is_finite()
        or cantidad <= 0
        or cantidad > Decimal('99999999.99')
        or cantidad != cantidad.quantize(Decimal('0.01'))
    ):
        raise ValueError(f'Cantidad inválida para el material {identificador}.')
    return cantidad


def _editor_ot011(orden, usuario):
    """Devuelve filas editables y una versión de los datos, sin escrituras."""
    objetos = list(MaterialOrden.objects.filter(orden_tiro=orden).select_related('insumo').order_by('id'))
    opciones_por_tipo = {}
    for op in Insumo.objects.filter(estado=True).order_by('nombre_insumo', 'pk'):
        opciones_por_tipo.setdefault(op.tipo_insumo, []).append(op)
    if objetos:
        definiciones = [(m.insumo.tipo_insumo, '', opciones_por_tipo.get(m.insumo.tipo_insumo, []), m.insumo)
                        for m in objetos]
        cantidades = [m.cantidad for m in objetos]
    else:
        if usuario.rol.nombre_rol != 'Bodeguero' or not usuario.is_active or not usuario.estado:
            raise ValueError('Solo el bodeguero activo puede completar esta orden.')
        cantidades = _cantidades_revision_orden(orden)
        generados = _insumos_generados_revision()
        explosivos, mechas = _opciones_materiales_orden()
        definiciones = (
            ('DINAMITA', 'explosivo_id', list(explosivos), None),
            ('FULMINANTE', 'generado_1',
             opciones_por_tipo.get(generados[0].tipo_insumo, []) if generados[0] else [],
             generados[0]),
            ('MECHA', 'mecha_id', list(mechas), None),
            ('NITRATO', 'generado_3',
             opciones_por_tipo.get(generados[1].tipo_insumo, []) if generados[1] else [],
             generados[1]),
        )
        objetos = [MaterialOrden(orden_tiro=orden) for _ in definiciones]
    if not objetos or len(objetos) != len(cantidades):
        raise ValueError('Revise los datos de la orden.')
    filas = []
    version = [str(orden.pk), str(usuario.pk)]
    for i, (categoria, _, opciones, ref) in enumerate(definiciones):
        opciones = list(opciones)
        elegido = ref if ref is not None else (opciones[0] if len(opciones) == 1 else None)
        if elegido and not any(op.pk == elegido.pk for op in opciones):
            elegido = None
        filas.append(dict(clave=str(i), categoria=categoria, opciones=opciones,
                          nombre_insumo=f'insumo_{i}', nombre_cantidad=f'material_{i}',
                          seleccionado=str(elegido.pk) if elegido else '',
                          stock=elegido.stock if elegido else None, tiene_stock=elegido is not None,
                          cantidad=cantidades[i], calculado=cantidades[i], requerido=True))
        version.append([str(objetos[i].pk), str(ref.pk) if ref else '', str(cantidades[i]),
                        sorted(str(op.pk) for op in opciones)])
    return objetos, filas, version


def _guardar_editor_ot011(orden, usuario, datos):
    objetos, filas, version = _editor_ot011(orden, usuario)
    try:
        anterior = signing.loads(datos.get('token_formulario', ''), salt='editor.ot011', max_age=900)
    except signing.BadSignature:
        raise ValueError('Formulario vencido o inválido. Revise los datos actuales.')
    if anterior != version:
        raise ValueError('La orden cambió. Revise los datos actuales.')
    for obj, fila in zip(objetos, filas):
        clave = datos.get(fila['nombre_insumo'], '')
        opcion = next((op for op in fila['opciones'] if str(op.pk) == clave), None)
        if opcion is None:
            raise ValueError('Seleccione una opción activa de la categoría correspondiente.')
        obj.insumo = opcion
        obj.cantidad = _validar_cantidad_revision(datos.get(fila['nombre_cantidad'], ''), fila['categoria'])
    for obj in objetos:
        obj.save()
    Auditoria.objects.create(usuario=usuario, accion='EDICIÓN DE MATERIALES',
                            descripcion=f'Materiales revisados en la orden {orden.codigo_orden}.')


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def editar_materiales(request, orden_id):
    """Procesa la edición de materiales pendientes mediante las validaciones y transacción existentes."""

    orden = get_object_or_404(
        OrdenTiro,
        id=orden_id
    )

    # Solo se pueden modificar órdenes pendientes.
    if (
        orden.estado != 'PENDIENTE'
        or Despacho.objects.filter(
            orden_tiro=orden
        ).exists()
    ):
        messages.error(
            request,
            'No puedes modificar esta orden porque '
            'ya fue procesada o no está pendiente.'
        )
        return redirect('panel_bodeguero')

    if request.method == 'POST':
        try:
            with transaction.atomic():
                # Bloquear modificaciones concurrentes
                # mediante una actualización condicionada.
                actualizadas = OrdenTiro.objects.filter(
                    id=orden_id,
                    estado='PENDIENTE'
                ).update(
                    estado='PENDIENTE'
                )

                if actualizadas != 1:
                    raise ValueError(
                        'La orden ya no está pendiente.'
                    )
                orden.refresh_from_db()

                if Despacho.objects.filter(
                    orden_tiro_id=orden_id
                ).exists():
                    raise ValueError(
                        'La orden ya tiene un despacho.'
                    )

                _guardar_editor_ot011(orden, request.user, request.POST)
            messages.success(request, 'Materiales guardados. La orden sigue pendiente.')
            return redirect('panel_bodeguero')

        except (ValueError, InvalidOperation) as error:
            messages.error(
                request,
                f'No se pudieron guardar los cambios: {error}'
            )

        except DatabaseError:
            messages.error(
                request,
                'No se pudieron guardar los cambios '
                'por un problema de base de datos.'
            )

    try:
        objetos, filas, version = _editor_ot011(orden, request.user)
    except (ValueError, InvalidOperation) as error:
        messages.error(request, str(error))
        return redirect('panel_bodeguero')
    contexto = dict(orden=orden, filas_revision=filas,
                    token_formulario=signing.dumps(version, salt='editor.ot011'))
    return render(request, 'despachos/editar_materiales.html', contexto)


# =====================================================================
# 5. VISTAS DE DESPACHO
# =====================================================================


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def despachar_orden(request, id):
    """Comprueba si la orden está disponible y redirige a la confirmación existente."""

    orden = get_object_or_404(
        OrdenTiro,
        pk=id
    )

    if orden.estado not in ['PENDIENTE', 'APROBADA']:
        messages.error(
            request,
            'La orden ya fue procesada o no está disponible.'
        )
        return redirect('ordenes')

    if Despacho.objects.filter(orden_tiro=orden).exists():
        messages.error(
            request,
            'Ya existe un despacho asociado a esta orden.'
        )
        return redirect('ordenes')

    return redirect(
        'confirmar_despacho_lotes',
        orden_id=orden.id
    )


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def confirmar_despacho_lotes(request, orden_id):
    """Presenta el formulario de confirmación y delega la operación al servicio existente."""

    orden = get_object_or_404(
        OrdenTiro,
        pk=orden_id
    )

    if (
        orden.estado not in ['PENDIENTE', 'APROBADA']
        or Despacho.objects.filter(orden_tiro=orden).exists()
    ):
        messages.error(
            request,
            'La orden ya fue procesada o no está disponible.'
        )
        return redirect('panel_bodeguero')

    materiales = list(
        MaterialOrden.objects.filter(
            orden_tiro=orden
        ).select_related(
            'insumo'
        ).order_by('id')
    )

    if not materiales:
        messages.error(
            request,
            'La orden no tiene materiales configurados.'
        )
        return redirect('panel_bodeguero')

    filas_materiales = []
    asignaciones = []

    for material in materiales:
        lotes = LoteInsumo.objects.filter(
            insumo_id=material.insumo_id,
            activo=True,
            provisional=False,
            stock_actual__gt=0
        ).order_by('numero_lote', 'id')

        opciones_lotes = []

        for lote in lotes:
            nombre_campo = (
                f'cantidad_{material.id}_{lote.id}'
            )

            valor = ''

            if request.method == 'POST':
                valor = request.POST.get(
                    nombre_campo, ''
                ).strip()

                if valor not in (
                    '',
                    '0',
                    '0.0',
                    '0.00',
                    '0,0',
                    '0,00'
                ):
                    asignaciones.append({
                        'material_id': material.id,
                        'lote_id': lote.id,
                        'cantidad': valor
                    })

            opciones_lotes.append({
                'lote': lote,
                'nombre_campo': nombre_campo,
                'valor': valor
            })

        filas_materiales.append({
            'material': material,
            'opciones_lotes': opciones_lotes
        })

    if request.method == 'POST':
        try:
            despacho = confirmar_despacho_por_lotes(
                orden_id=orden.id,
                usuario=request.user,
                asignaciones=asignaciones
            )

            messages.success(
                request,
                f'Orden {orden.codigo_orden} despachada '
                f'correctamente. Despacho #{despacho.id}.'
            )

            return redirect('panel_bodeguero')

        except ErrorDespachoLotes as error:
            messages.error(
                request,
                str(error)
            )

        except DatabaseError:
            messages.error(
                request,
                'No se pudo completar el despacho '
                'por un problema de base de datos. '
                'No se confirmó la operación.'
            )

    return render(
        request,
        'despachos/confirmar_lotes.html',
        {
            'orden': orden,
            'filas_materiales': filas_materiales
        }
    )


# =====================================================================
# 6. DOCUMENTOS PDF
# =====================================================================


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def comprobante_despacho_pdf(request, id):
    """Construye el comprobante PDF con encabezado, detalle, observaciones y firmas."""

    despacho = get_object_or_404(Despacho, id=id)

    detalles = DetalleDespacho.objects.filter(
        despacho=despacho
    )

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="comprobante_despacho_'
        f'{despacho.orden_tiro.codigo_orden}.pdf"'
    )

    p = canvas.Canvas(response, pagesize=letter)
    width, height = letter

    def encabezado():
        """Dibuja el encabezado corporativo de la página."""
        logo_path = os.path.join(
            settings.BASE_DIR,
            'static',
            'img',
            'logo_ecuaminerales.jpeg'
        )

        if os.path.exists(logo_path):
            p.drawImage(
                logo_path,
                40,
                height - 90,
                width=75,
                height=55,
                preserveAspectRatio=True,
                mask='auto'
            )

        p.setFillColor(colors.HexColor('#243b80'))
        p.setFont('Helvetica-Bold', 22)

        p.drawCentredString(
            width / 2,
            height - 45,
            'ECUMINERALES S.A.'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica-Bold', 15)

        p.drawCentredString(
            width / 2,
            height - 70,
            'Comprobante de Despacho'
        )

        p.setFillColor(colors.HexColor('#555555'))
        p.setFont('Helvetica-Oblique', 9)

        p.drawCentredString(
            width / 2,
            height - 88,
            'Sistema de Control de Explosivos e Inventario'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 9)

        p.drawString(
            40,
            height - 115,
            f'Generado por: {request.user.username}'
        )

        p.drawRightString(
            width - 40,
            height - 115,
            f'Fecha emisión: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
        )

        p.setStrokeColor(colors.HexColor('#243b80'))
        p.setLineWidth(1)
        p.line(40, height - 130, width - 40, height - 130)

    def pie_pagina():
        """Dibuja el pie corporativo y la numeración."""
        p.setFont('Helvetica', 8)
        p.setFillColor(colors.grey)

        p.drawString(
            40,
            40,
            'ECUMINERALES S.A. - Sistema de control de explosivos e inventario'
        )

        p.drawRightString(
            width - 40,
            40,
            f'Página {p.getPageNumber()}'
        )

    encabezado()

    y = height - 165

    p.setFillColor(colors.HexColor('#f2f4f8'))
    p.roundRect(40, y - 95, width - 80, 105, 6, fill=True, stroke=False)

    p.setFillColor(colors.HexColor('#243b80'))
    p.setFont('Helvetica-Bold', 11)
    p.drawString(55, y - 10, 'Datos del despacho')

    p.setFillColor(colors.black)
    p.setFont('Helvetica-Bold', 9)

    p.drawString(55, y - 35, 'Orden:')
    p.drawString(55, y - 55, 'Fecha despacho:')
    p.drawString(55, y - 75, 'Bodeguero:')
    p.drawString(320, y - 35, 'Estado:')

    p.setFont('Helvetica', 9)

    p.drawString(150, y - 35, str(despacho.orden_tiro.codigo_orden))
    p.drawString(
        150,
        y - 55,
        despacho.fecha_despacho.strftime('%d/%m/%Y %H:%M')
    )
    p.drawString(150, y - 75, str(despacho.bodeguero.username))

    estado = str(despacho.estado)

    if estado == 'ENTREGADO':
        color_estado = '#198754'
    elif estado == 'PENDIENTE':
        color_estado = '#ffc107'
    elif estado == 'RECHAZADO':
        color_estado = '#dc3545'
    else:
        color_estado = '#6c757d'

    p.setFillColor(colors.HexColor(color_estado))
    p.roundRect(380, y - 42, 90, 16, 4, fill=True, stroke=False)

    if estado == 'PENDIENTE':
        p.setFillColor(colors.black)
    else:
        p.setFillColor(colors.white)

    p.setFont('Helvetica-Bold', 7)
    p.drawCentredString(425, y - 37, estado)

    y -= 125

    p.setFillColor(colors.HexColor('#243b80'))
    p.setFont('Helvetica-Bold', 11)
    p.drawString(40, y, 'Observación')

    y -= 20

    p.setFillColor(colors.black)
    p.setFont('Helvetica', 9)

    observacion = despacho.observacion or 'Sin observación'

    p.drawString(40, y, str(observacion)[:95])

    y -= 40

    p.setFillColor(colors.HexColor('#243b80'))
    p.setFont('Helvetica-Bold', 11)
    p.drawString(40, y, 'Materiales entregados')

    y -= 30

    p.setFillColor(colors.HexColor('#243b80'))
    p.rect(40, y - 6, width - 80, 22, fill=True, stroke=False)

    p.setFillColor(colors.white)
    p.setFont('Helvetica-Bold', 8)

    p.drawString(50, y, 'INSUMO')
    p.drawString(230, y, 'TIPO')
    p.drawString(350, y, 'CANTIDAD')
    p.drawString(445, y, 'UNIDAD')

    y -= 28

    contador = 0

    for detalle in detalles:
        if contador % 2 == 0:
            p.setFillColor(colors.HexColor('#f2f4f8'))
            p.rect(40, y - 5, width - 80, 20, fill=True, stroke=False)

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 8)

        p.drawString(50, y, str(detalle.insumo.nombre_insumo)[:28])
        p.drawString(230, y, str(detalle.insumo.get_tipo_insumo_display())[:18])
        p.drawRightString(390, y, str(detalle.cantidad))
        p.drawString(445, y, str(detalle.insumo.unidad_medida)[:18])

        y -= 22
        contador += 1

        if y < 180:
            pie_pagina()
            p.showPage()
            encabezado()

            y = height - 165

            p.setFillColor(colors.HexColor('#243b80'))
            p.setFont('Helvetica-Bold', 11)
            p.drawString(40, y, 'Materiales entregados')

            y -= 30

            p.setFillColor(colors.HexColor('#243b80'))
            p.rect(40, y - 6, width - 80, 22, fill=True, stroke=False)

            p.setFillColor(colors.white)
            p.setFont('Helvetica-Bold', 8)

            p.drawString(50, y, 'INSUMO')
            p.drawString(230, y, 'TIPO')
            p.drawString(350, y, 'CANTIDAD')
            p.drawString(445, y, 'UNIDAD')

            y -= 28

    y -= 65

    if y < 120:
        pie_pagina()
        p.showPage()
        encabezado()
        y = height - 260

    p.setStrokeColor(colors.black)
    p.setLineWidth(1)

    p.line(70, y, 230, y)
    p.line(340, y, 500, y)

    p.setFont('Helvetica-Bold', 9)
    p.setFillColor(colors.black)

    p.drawCentredString(150, y - 18, 'Firma Bodeguero')
    p.drawCentredString(420, y - 18, 'Firma Receptor')

    p.setFont('Helvetica', 8)
    p.setFillColor(colors.grey)

    p.drawCentredString(150, y - 33,'')
    p.drawCentredString(420, y - 33, '')

    pie_pagina()

    p.showPage()
    p.save()

    return response


@login_required
def reporte_ordenes_pdf(request):
    """Genera el PDF histórico de órdenes con encabezados y numeración por página."""

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_ordenes.pdf"'

    p = canvas.Canvas(response, pagesize=letter)
    width, height = letter

    ordenes = OrdenTiro.objects.all().order_by('-fecha_orden')

    def encabezado():
        """Dibuja el encabezado corporativo de la página."""
        logo_path = os.path.join(
            settings.BASE_DIR,
            'static',
            'img',
            'logo_ecuaminerales.jpeg'
        )

        if os.path.exists(logo_path):
            p.drawImage(
                logo_path,
                40,
                height - 90,
                width=75,
                height=55,
                preserveAspectRatio=True,
                mask='auto'
            )

        p.setFillColor(colors.HexColor('#243b80'))
        p.setFont('Helvetica-Bold', 22)

        p.drawCentredString(
            width / 2,
            height - 45,
            'ECUMINERALES S.A.'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica-Bold', 15)

        p.drawCentredString(
            width / 2,
            height - 70,
            'Reporte de Órdenes de Tiro'
        )

        p.setFillColor(colors.HexColor('#555555'))
        p.setFont('Helvetica-Oblique', 9)

        p.drawCentredString(
            width / 2,
            height - 88,
            'Sistema de Control de Explosivos e Inventario'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 9)

        p.drawString(
            40,
            height - 115,
            f'Generado por: {request.user.username}'
        )

        p.drawRightString(
            width - 40,
            height - 115,
            f'Fecha: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
        )

        p.setStrokeColor(colors.HexColor('#243b80'))
        p.setLineWidth(1)
        p.line(40, height - 130, width - 40, height - 130)

    def cabecera_tabla(y):
        """Dibuja los títulos de las columnas de la tabla."""
        p.setFillColor(colors.HexColor('#243b80'))
        p.rect(40, y - 6, width - 80, 22, fill=True, stroke=False)

        p.setFillColor(colors.white)
        p.setFont('Helvetica-Bold', 8)

        p.drawString(45, y, 'CÓDIGO')
        p.drawString(120, y, 'FECHA')
        p.drawString(210, y, 'PERFORISTA')
        p.drawString(320, y, 'LUGAR')
        p.drawString(430, y, 'ESTADO')

        p.setFillColor(colors.black)

    def pie_pagina():
        """Dibuja el pie corporativo y la numeración."""
        p.setFont('Helvetica', 8)
        p.setFillColor(colors.grey)

        p.drawString(
            40,
            40,
            'ECUMINERALES S.A. - Sistema de control de explosivos e inventario'
        )

        p.drawRightString(
            width - 40,
            40,
            f'Página {p.getPageNumber()}'
        )

    encabezado()

    y = height - 165
    cabecera_tabla(y)
    y -= 28

    contador = 0

    for orden in ordenes:
        if contador % 2 == 0:
            p.setFillColor(colors.HexColor('#f2f4f8'))
            p.rect(40, y - 5, width - 80, 20, fill=True, stroke=False)

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 8)

        p.drawString(45, y, str(orden.codigo_orden)[:12])
        p.drawString(120, y, orden.fecha_orden.strftime('%d/%m/%Y %H:%M'))
        p.drawString(210, y, str(orden.perforista.username)[:18])
        p.drawString(320, y, str(orden.lugar.nombre)[:18])

        estado = str(orden.estado)

        if estado == 'DESPACHADA':
            color_estado = '#198754'
        elif estado == 'RECHAZADA':
            color_estado = '#dc3545'
        elif estado == 'PENDIENTE':
            color_estado = '#ffc107'
        else:
            color_estado = '#6c757d'

        p.setFillColor(colors.HexColor(color_estado))
        p.roundRect(430, y - 4, 90, 14, 4, fill=True, stroke=False)

        if estado == 'PENDIENTE':
            p.setFillColor(colors.black)
        else:
            p.setFillColor(colors.white)

        p.setFont('Helvetica-Bold', 7)
        p.drawCentredString(475, y, estado)

        y -= 22
        contador += 1

        if y < 80:
            pie_pagina()
            p.showPage()

            encabezado()

            y = height - 165
            cabecera_tabla(y)
            y -= 28

    pie_pagina()

    p.showPage()
    p.save()

    return response


# =====================================================================
# 7. REPORTE SEMANAL: FUNCIONES AUXILIARES
# =====================================================================


def _fmt(valor):
    """Formatea un valor numérico con separadores locales y deja en blanco los valores None."""
    if valor is None:
        return ''
    return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _lunes_de_la_semana(fecha_referencia):
    """Devuelve la fecha del lunes correspondiente a la semana de referencia."""
    return fecha_referencia - timedelta(days=fecha_referencia.weekday())


def obtener_datos_producto_dia(producto_id, fecha_dia):
    """Lee todos los movimientos históricos de un producto para una fecha y prepara las filas del reporte. No modifica el inventario."""
    movimientos_qs = MovimientoInventario.objects.filter(
        insumo_id=producto_id,
        fecha_movimiento__date=fecha_dia,
    ).order_by('fecha_movimiento', 'id')

    # Recorrer todos los registros sin truncar la consulta.
    movimientos = []
    saldo_final = None
    egreso_total = Decimal('0')
    ingreso_total = Decimal('0')
    saldo_inicial = None

    for indice, mov in enumerate(movimientos_qs):
        if indice == 0:
            saldo_inicial = mov.stock_anterior

        if mov.tipo_movimiento == TIPO_MOVIMIENTO_ENTRADA:
            movimientos.append({
                'egreso': None,
                'ingreso': mov.cantidad,
                'saldo': mov.stock_actual
            })
            ingreso_total += mov.cantidad or Decimal('0')
        else:
            movimientos.append({
                'egreso': mov.cantidad,
                'ingreso': None,
                'saldo': mov.stock_actual
            })
            egreso_total += mov.cantidad or Decimal('0')

        saldo_final = mov.stock_actual

    # Completar con celdas vacías únicamente si hay menos filas que el mínimo.
    while len(movimientos) < MOVIMIENTOS_POR_DIA:
        movimientos.append({
            'egreso': None,
            'ingreso': None,
            'saldo': None
        })

    return {
        'saldo_inicial': saldo_inicial,
        'movimientos': movimientos,
        'egreso_total': egreso_total if egreso_total else None,
        'ingreso_total': ingreso_total if ingreso_total else None,
        'saldo_final': saldo_final,
    }


def obtener_saldo_inicial_semana(producto_id, lunes_de_la_semana):
    """Obtiene el saldo histórico anterior al lunes o, si no existe, el saldo inicial del primer movimiento posterior."""
    ultimo_anterior = MovimientoInventario.objects.filter(
        insumo_id=producto_id,
        fecha_movimiento__date__lt=lunes_de_la_semana,
    ).order_by('-fecha_movimiento', '-id').first()

    if ultimo_anterior:
        return ultimo_anterior.stock_actual

    primero_semana = MovimientoInventario.objects.filter(
        insumo_id=producto_id,
        fecha_movimiento__date__gte=lunes_de_la_semana,
    ).order_by('fecha_movimiento', 'id').first()

    return primero_semana.stock_anterior if primero_semana else None


# =====================================================================
# 8. REPORTE SEMANAL: VISTAS
# =====================================================================


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def seleccionar_reporte_semanal(request):
    """Presenta los productos activos agrupados por categoría y la fecha del reporte."""
    insumos = Insumo.objects.filter(
        estado=True
    ).select_related(
        'categoria'
    ).order_by(
        'categoria__nombre_categoria',
        'nombre_insumo'
    )

    fecha = request.GET.get('fecha')

    if not fecha:
        fecha = timezone.localtime(timezone.now()).date().isoformat()

    return render(request, 'despachos/seleccionar_reporte_semanal.html', {
        'insumos': insumos,
        'fecha': fecha,
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def reporte_despachos_pdf(request):
    """Genera el reporte semanal histórico en PDF con productos seleccionados, filas variables por día y resumen de saldos."""
    # =====================================================
    # 1. OBTENER PRODUCTOS SELECCIONADOS
    # =====================================================

    productos_ids = request.GET.getlist('productos')

    if not productos_ids:
        messages.warning(
            request,
            'Debes seleccionar al menos un producto para generar el reporte.'
        )
        return redirect('seleccionar_reporte_semanal')

    # Consultar productos activos mediante sus ID
    insumos_disponibles = Insumo.objects.filter(
        id__in=productos_ids,
        estado=True
    ).select_related('categoria')

    # Crear diccionario para conservar el orden seleccionado
    insumos_por_id = {
        str(insumo.id): insumo
        for insumo in insumos_disponibles
    }

    # Mantener el orden en que se seleccionaron los productos
    insumos = [
        insumos_por_id[producto_id]
        for producto_id in productos_ids
        if producto_id in insumos_por_id
    ]

    # Validar que existan productos válidos
    if not insumos:
        messages.warning(
            request,
            'No se encontraron productos válidos para generar el reporte.'
        )
        return redirect('seleccionar_reporte_semanal')

    # =====================================================
    # 2. OBTENER FECHA Y SEMANA
    # =====================================================

    fecha_param = request.GET.get('fecha')

    if fecha_param:
        try:
            fecha_referencia = datetime.strptime(
                fecha_param, '%Y-%m-%d'
            ).date()
        except ValueError:
            fecha_referencia = timezone.localtime(
                timezone.now()
            ).date()
    else:
        fecha_referencia = timezone.localtime(
            timezone.now()
        ).date()

    lunes = _lunes_de_la_semana(fecha_referencia)

    fechas_semana = [
        lunes + timedelta(days=i)
        for i in range(7)
    ]

    # =====================================================
    # 3. CONFIGURAR RESPUESTA PDF
    # =====================================================

    response = HttpResponse(content_type='application/pdf')

    response['Content-Disposition'] = (
        f'attachment; filename="reporte_semanal_{lunes}.pdf"'
    )

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20,
        rightMargin=20,
        topMargin=24,
        bottomMargin=24
    )

    ancho_total = A4[0] - doc.leftMargin - doc.rightMargin

    styles = getSampleStyleSheet()

    estilo_titulo = ParagraphStyle(
        'TituloReporte',
        parent=styles['Heading1'],
        alignment=TA_CENTER,
        fontName='Helvetica-Bold',
        fontSize=15,
        spaceAfter=6
    )

    estilo_celda = ParagraphStyle(
        'CeldaTabla',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=6.6,
        alignment=TA_CENTER,
        leading=7.8
    )

    estilo_celda_bold = ParagraphStyle(
        'CeldaTablaBold',
        parent=estilo_celda,
        fontName='Helvetica-Bold'
    )

    estilo_numero_fila = ParagraphStyle(
        'NumeroFila',
        parent=estilo_celda,
        fontSize=6.6
    )

    estilo_label_dia = ParagraphStyle(
        'LabelDia',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.2,
        alignment=TA_LEFT,
        leading=8.4
    )

    elementos = []

    elementos.append(
        Paragraph(
            'CONTROL SEMANAL DE EXPLOSIVOS',
            estilo_titulo
        )
    )

    # =====================================================
    # 4. GENERAR PRODUCTOS DINÁMICAMENTE
    # =====================================================

    paleta_categorias = [
        COLOR_GRIS_GRUPO,
        COLOR_CREMA_GRUPO,
        COLOR_VERDE_GRUPO,
        colors.HexColor('#d9eaf7'),
        colors.HexColor('#e4dfec'),
        colors.HexColor('#fce4d6'),
        colors.HexColor('#d9ead3'),
        colors.HexColor('#eadcf8'),
    ]

    colores_categoria = {}

    productos_reporte = []

    for insumo in insumos:
        categoria_id = insumo.categoria_id

        if categoria_id not in colores_categoria:
            indice_color = (
                len(colores_categoria) % len(paleta_categorias)
            )

            colores_categoria[categoria_id] = (
                paleta_categorias[indice_color]
            )

        productos_reporte.append({
            'id': insumo.id,
            'nombre_insumo': insumo.nombre_insumo,
            'nombre': insumo.nombre_insumo,
            'color': colores_categoria[categoria_id],
        })

    # =====================================================
    # 5. CONFIGURAR COLUMNAS
    # =====================================================

    n_grupos = len(productos_reporte)

    n_columnas = 1 + n_grupos * 3

    col_label_w = 42

    col_dato_w = (
        ancho_total - col_label_w
    ) / (n_grupos * 3)

    anchos_columnas = (
        [col_label_w] +
        [col_dato_w] * (n_grupos * 3)
    )

    data = []

    estilos_tabla = [
        ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 1.3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.3),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
    ]

    # =====================================================
    # 6. ENCABEZADO DE PRODUCTOS
    # =====================================================

    fila0 = ['']

    for producto in productos_reporte:
        nombre_seguro = escape(producto['nombre'])

        fila0 += [
            Paragraph(nombre_seguro, estilo_celda_bold),
            '',
            ''
        ]

    data.append(fila0)

    col_inicio = 1

    for producto in productos_reporte:
        col_fin = col_inicio + 2

        estilos_tabla.append(
            ('SPAN', (col_inicio, 0), (col_fin, 0))
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio, 0),
                (col_fin, 0),
                producto['color']
            )
        )

        col_inicio = col_fin + 1

    # =====================================================
    # 7. SUBENCABEZADOS
    # =====================================================

    fila1 = ['']

    for _ in productos_reporte:
        fila1 += [
            Paragraph('EGRESO', estilo_celda_bold),
            Paragraph('INGRESO', estilo_celda_bold),
            Paragraph('SALDO', estilo_celda_bold)
        ]

    data.append(fila1)

    col_inicio = 1

    for producto in productos_reporte:
        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio, 1),
                (col_inicio + 1, 1),
                producto['color']
            )
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio + 2, 1),
                (col_inicio + 2, 1),
                COLOR_NARANJA_SALDO
            )
        )

        col_inicio += 3

    fila_header_repetir = 2

    # =====================================================
    # 8. ACUMULADOS SEMANALES POR ID DE PRODUCTO
    # =====================================================

    acumulado_semana = {

        producto['id']: {
            'egreso_total': Decimal('0'),
            'ingreso_total': Decimal('0'),
            'saldo_final': None
        }

        for producto in productos_reporte
    }

    # =====================================================
    # 9. SALDO INICIAL DE LA SEMANA
    # =====================================================

    fila2 = ['']

    for producto in productos_reporte:
        saldo_inicial_semana = obtener_saldo_inicial_semana(
            producto['id'],
            lunes
        )

        acumulado_semana[
            producto['id']
        ]['saldo_final'] = saldo_inicial_semana

        fila2 += [
            Paragraph('', estilo_celda),
            Paragraph('', estilo_celda),
            Paragraph(
                _fmt(saldo_inicial_semana),
                estilo_celda_bold
            )
        ]

    data.append(fila2)

    col_inicio = 1

    for producto in productos_reporte:
        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio, 2),
                (col_inicio + 1, 2),
                producto['color']
            )
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio + 2, 2),
                (col_inicio + 2, 2),
                COLOR_NARANJA_SALDO
            )
        )

        col_inicio += 3

    fila_actual = 2

    # =====================================================
    # 10. GENERAR LOS SIETE DÍAS DE LA SEMANA
    # =====================================================

    for dia_nombre, fecha_dia in zip(
        DIAS_SEMANA,
        fechas_semana
    ):
        fila_actual += 1

        texto_fecha = (
            f' &nbsp;&nbsp;&nbsp;&nbsp;'
            f'<b>FECHA:</b> {dia_nombre} '
            f'({fecha_dia.strftime("%d/%m/%Y")})'
        )

        data.append(
            [
                Paragraph(texto_fecha, estilo_label_dia)
            ] + [''] * (n_columnas - 1)
        )

        estilos_tabla.append(
            (
                'SPAN',
                (0, fila_actual),
                (-1, fila_actual)
            )
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (0, fila_actual),
                (-1, fila_actual),
                COLOR_GRIS_CLARO_LABEL
            )
        )

        # Consultar movimientos de cada producto por ID
        datos_por_producto = {

            producto['id']: obtener_datos_producto_dia(
                producto['id'],
                fecha_dia
            )

            for producto in productos_reporte
        }

        # Actualizar acumulados
        for producto in productos_reporte:
            datos_dia = datos_por_producto[
                producto['id']
            ]

            acumulado = acumulado_semana[
                producto['id']
            ]

            acumulado['egreso_total'] += (
                datos_dia['egreso_total'] or Decimal('0')
            )

            acumulado['ingreso_total'] += (
                datos_dia['ingreso_total'] or Decimal('0')
            )

            if datos_dia['saldo_final'] is not None:
                acumulado['saldo_final'] = (
                    datos_dia['saldo_final']
                )

        # Generar al menos siete filas y ampliar según los registros del día.
        filas_dia = max(
            len(datos['movimientos'])
            for datos in datos_por_producto.values()
        )
        for i in range(filas_dia):
            fila_actual += 1

            fila = [
                Paragraph(
                    str(i + 1),
                    estilo_numero_fila
                )
            ]

            for producto in productos_reporte:
                # Los productos con menos registros conservan celdas vacías.
                movimientos = datos_por_producto[producto['id']]['movimientos']
                mov = (
                    movimientos[i] if i < len(movimientos)
                    else {'egreso': None, 'ingreso': None, 'saldo': None}
                )

                fila += [

                    Paragraph(
                        _fmt(mov['egreso']),
                        estilo_celda
                    ),

                    Paragraph(
                        _fmt(mov['ingreso']),
                        estilo_celda
                    ),

                    Paragraph(
                        _fmt(mov['saldo']),
                        estilo_celda
                    )
                ]

            data.append(fila)

            col_inicio = 1

            for producto in productos_reporte:
                estilos_tabla.append(
                    (
                        'BACKGROUND',
                        (col_inicio, fila_actual),
                        (col_inicio + 2, fila_actual),
                        producto['color']
                    )
                )

                col_inicio += 3

    # =====================================================
    # 11. FILA EN BLANCO
    # =====================================================
    fila_actual += 1
    data.append([''] * n_columnas)
  # =====================================================
    # 12. RESUMEN DE SALDOS
    # =====================================================

    fila_actual += 1

    fila_saldos = [
        Paragraph('SALDOS', estilo_celda_bold)
    ]

    for producto in productos_reporte:
        acumulado = acumulado_semana[
            producto['id']
        ]

        fila_saldos += [

            Paragraph(
                escape(producto['nombre']),
                estilo_celda_bold
            ),

            '',

            Paragraph(
                _fmt(acumulado['saldo_final']),
                estilo_celda_bold
            )
        ]

    data.append(fila_saldos)

    col_inicio = 1

    for producto in productos_reporte:
        estilos_tabla.append(
            (
                'SPAN',
                (col_inicio, fila_actual),
                (col_inicio + 1, fila_actual)
            )
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio, fila_actual),
                (col_inicio + 1, fila_actual),
                producto['color']
            )
        )

        estilos_tabla.append(
            (
                'BACKGROUND',
                (col_inicio + 2, fila_actual),
                (col_inicio + 2, fila_actual),
                COLOR_NARANJA_SALDO
            )
        )

        col_inicio += 3

    # =====================================================
    # 13. CONSUMO SEMANAL
    # =====================================================

    fila_actual += 1

    fila_consumo = [
        Paragraph(
            'CONSUMO SEMANAL',
            estilo_celda_bold
        )
    ]

    for producto in productos_reporte:
        acumulado = acumulado_semana[
            producto['id']
        ]

        fila_consumo += [

            Paragraph(
                _fmt(
                    acumulado['egreso_total']
                    if acumulado['egreso_total']
                    else None
                ),
                estilo_celda
            ),

            Paragraph(
                _fmt(
                    acumulado['ingreso_total']
                    if acumulado['ingreso_total']
                    else None
                ),
                estilo_celda
            ),

            Paragraph('', estilo_celda)
        ]

    data.append(fila_consumo)

    # =====================================================
    # 14. CONSTRUIR TABLA
    # =====================================================

    tabla = Table(
        data,
        colWidths=anchos_columnas,
        repeatRows=fila_header_repetir,
        splitByRow=1
    )

    tabla.setStyle(
        TableStyle(estilos_tabla)
    )

    elementos.append(tabla)

    # =====================================================
    # 15. PIE DE PÁGINA
    # =====================================================

    def pie_pagina(canvas_obj, doc_obj):
        """Dibuja la identificación de la empresa y el número de página."""
        canvas_obj.saveState()
        canvas_obj.setFont('Helvetica', 7)
        canvas_obj.setFillColor(colors.grey)
        canvas_obj.drawString(doc_obj.leftMargin, 12, 'ECUMINERALES S.A.')
        canvas_obj.drawRightString(
            doc_obj.pagesize[0] - doc_obj.rightMargin,
            12,
            f'Página {doc_obj.page}',
        )
        canvas_obj.restoreState()

    # =====================================================
    # 16. GENERAR PDF
    # =====================================================

    doc.build(
        elementos,
        onFirstPage=pie_pagina,
        onLaterPages=pie_pagina
    )

    pdf_bytes = buffer.getvalue()

    buffer.close()

    response.write(pdf_bytes)

    return response


# =====================================================================
# 9. CORRECCIONES ADMINISTRATIVAS
# =====================================================================


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
@require_POST
def editar_fecha_despacho_ajax(request, despacho_id):
    """Actualiza la fecha del despacho y de los movimientos vinculados en una sola transacción y registra la auditoría."""
    # Validar el JSON y la fecha antes de realizar cualquier cambio.
    try:
        data = json.loads(request.body)
        fecha_raw = data.get('fecha_despacho') if isinstance(data, dict) else None
        fecha = parse_datetime(fecha_raw) if isinstance(fecha_raw, str) else None
        if fecha is None:
            raise ValueError('Fecha inválida')
        if timezone.is_naive(fecha):
            fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
    except (ValueError, TypeError, OverflowError):
        return JsonResponse({'success': False, 'error': 'Fecha inválida'})

    # Guardar la fecha y su auditoría de forma atómica.
    try:
        with transaction.atomic():
            despacho = get_object_or_404(
                Despacho.objects.select_for_update(), id=despacho_id
            )
            fecha_anterior = despacho.fecha_despacho
            despacho.fecha_despacho = fecha
            despacho.save(update_fields=['fecha_despacho'])

            MovimientoInventario.objects.filter(despacho=despacho).update(
                fecha_movimiento=fecha
            )

            Auditoria.objects.create(
                usuario=request.user,
                accion='EDICIÓN DE FECHA',
                descripcion=(
                    f'Despacho #{despacho.pk}: fecha anterior {fecha_anterior}; '
                    f'nueva fecha {fecha}.'
                ),
            )
    except DatabaseError:
        return JsonResponse({
            'success': False,
            'error': 'No se pudo actualizar la fecha por un problema de base de datos.',
        })

    return JsonResponse({
        'success': True,
        'fecha_formateada': timezone.localtime(fecha).strftime('%d/%m/%Y %H:%M'),
    })


@login_required
@require_http_methods(["GET", "POST"])
def anular_despacho(request, despacho_id):
    """Comprueba los permisos, presenta la información de anulación y delega la operación al servicio existente."""

    # ------------------------------------------
    # 1. VALIDAR PERMISOS
    # ------------------------------------------

    rol_actual = getattr(
        getattr(request.user, 'rol', None),
        'nombre_rol',
        None
    )

    autorizado = (
        request.user.is_active
        and getattr(request.user, 'estado', False)
        and (
            request.user.is_superuser
            or rol_actual == 'Administrador'
        )
    )

    if not autorizado:
        return HttpResponseForbidden(
            'No tienes permiso para anular despachos.'
        )

    # ------------------------------------------
    # 2. CONSULTAR DESPACHO
    # ------------------------------------------

    despacho = get_object_or_404(
        Despacho.objects.select_related(
            'orden_tiro',
            'bodeguero',
            'orden_tiro__perforista'
        ),
        pk=despacho_id
    )

    # ------------------------------------------
    # 3. CONSULTAR ENTREGA EN POLVORÍN
    # ------------------------------------------

    tiene_entrega_polvorin = (
        EntregaPolvorin.objects.filter(
            despacho_id=despacho.pk
        ).exists()
    )

    # ------------------------------------------
    # 4. REVISAR SI ADMITE ANULACIÓN
    # ------------------------------------------

    puede_anular = (
        despacho.estado == 'ENTREGADO'
        and not despacho.stock_reintegrado
        and despacho.orden_tiro.estado == 'DESPACHADA'
        and not tiene_entrega_polvorin
    )

    # ------------------------------------------
    # 5. CONSULTAR SALIDAS DEL KARDEX
    # ------------------------------------------

    movimientos = list(
        MovimientoInventario.objects.filter(
            despacho_id=despacho.pk,
            tipo_movimiento='SALIDA'
        ).select_related(
            'insumo',
            'lote'
        ).order_by('id')
    )

    # ------------------------------------------
    # 6. PROCESAR SOLICITUD DE ANULACIÓN
    # ------------------------------------------

    if request.method == 'POST':
        motivo = request.POST.get(
            'motivo', ''
        ).strip()

        referencia_acta = request.POST.get(
            'referencia_acta', ''
        ).strip()

        devolucion_confirmada = (
            request.POST.get(
                'devolucion_fisica_confirmada'
            ) == 'on'
        )

        try:
            despacho_anulado = (
                anular_despacho_con_reintegro(
                    despacho_id=despacho.pk,
                    usuario=request.user,
                    motivo=motivo,
                    referencia_acta=referencia_acta,
                    devolucion_fisica_confirmada=(
                        devolucion_confirmada
                    )
                )
            )

            messages.success(
                request,
                f'El despacho #{despacho_anulado.pk} '
                'fue anulado correctamente. '
                'Se registraron los movimientos '
                'de reintegro por lotes en el Kardex.'
            )

            return redirect('ordenes')

        except ErrorAnulacionDespacho as error:
            messages.error(
                request,
                str(error)
            )

        except DatabaseError:
            messages.error(
                request,
                'Ocurrió un problema de base de datos. '
                'No se completó la anulación. '
                'Verifique el estado del despacho '
                'antes de intentar nuevamente.'
            )

    # ------------------------------------------
    # 7. MOSTRAR FORMULARIO
    # ------------------------------------------

    contexto = {
        'despacho': despacho,
        'orden': despacho.orden_tiro,
        'movimientos': movimientos,
        'tiene_entrega_polvorin': tiene_entrega_polvorin,
        'puede_anular': puede_anular,
        'motivo_ingresado': (
            request.POST.get('motivo', '')
        ),
        'referencia_ingresada': (
            request.POST.get('referencia_acta', '')
        ),
    }

    return render(
        request,
        'despachos/anular_despacho.html',
        contexto
    )
