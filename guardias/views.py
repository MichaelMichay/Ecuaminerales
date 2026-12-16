import csv
from datetime import date
from decimal import Decimal
from functools import wraps
from io import BytesIO
from itertools import groupby

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .forms import (
    AsignacionRapidaForm, GrupoTrabajoForm, ReclamoForm,
    RegistroActividadForm, TipoActividadForm,
)
from .models import (
    AsignacionGrupal, GrupoTrabajo, HistorialActividad, HistorialLiquidacion, LiquidacionMensual,
    ReclamoActividad, RegistroActividad, RevisionQuincenal, TipoActividad,
)
from usuarios.models import Usuario
from .presentacion import nombre_trabajador, orden_trabajadores
from .control_locomotora import actividad_manual_reservada, produccion_sin_conciliar
from .reportes_periodo import limites


# El proyecto utiliza request.user.rol.nombre_rol.
RESPONSABLES = {'Administrador', 'Encargado'}


def es_responsable(usuario):
    return bool(usuario.is_authenticated and (
        usuario.is_superuser or
        getattr(getattr(usuario, 'rol', None), 'nombre_rol', '') in RESPONSABLES
    ))


def puede_registrar(usuario):
    return es_responsable(usuario) or usuario.has_perm('guardias.add_registroactividad')


def permiso(prueba):
    def decorador(vista):
        @login_required
        @wraps(vista)
        def envuelta(request, *args, **kwargs):
            if not prueba(request.user):
                raise PermissionDenied('No dispone de permisos para esta operación.')
            return vista(request, *args, **kwargs)
        return envuelta
    return decorador


responsable = permiso(es_responsable)
registrador = permiso(puede_registrar)


def periodo(request):
    hoy = timezone.localdate()
    try:
        mes = int(request.GET.get('mes', request.POST.get('mes', hoy.month)))
        anio = int(request.GET.get('anio', request.POST.get('anio', hoy.year)))
        date(anio, mes, 1)
        if not (2000 <= anio <= 2100):
            raise ValueError
        return mes, anio
    except (TypeError, ValueError):
        return hoy.month, hoy.year


def url_mes(nombre, mes, anio):
    return f'{reverse(nombre)}?mes={mes}&anio={anio}'


def liquidacion_existente(usuario_id, fecha):
    return LiquidacionMensual.objects.filter(
        usuario_id=usuario_id, mes=fecha.month, anio=fecha.year
    ).exists()


def auditoria(registro, actor, accion, detalle):
    HistorialActividad.objects.create(
        registro=registro, actor=actor, accion=accion, detalle=detalle
    )


@responsable
def lista_actividades(request):
    return render(request, 'guardias/actividades.html', {
        'actividades': TipoActividad.objects.all().order_by('nombre')
    })


@responsable
def crear_actividad(request):
    form = TipoActividadForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Actividad creada correctamente.')
        return redirect('guardias_actividades')
    return render(request, 'guardias/crear_actividad.html', {'form': form})


@responsable
def editar_actividad(request, id):
    actividad = get_object_or_404(TipoActividad, id=id)
    form = TipoActividadForm(request.POST or None, instance=actividad)
    if request.method == 'POST' and form.is_valid():
        if 'unidad' in form.changed_data and RegistroActividad.objects.filter(tipo_actividad_id=id, produccion_locomotora__isnull=False).exists():
            form.add_error('unidad', 'No se permite cambiar la unidad de una actividad vinculada a producción histórica.')
            return render(request, 'guardias/editar_actividad.html', {'form': form, 'actividad': actividad})
        form.save()
        messages.success(request, 'Actividad actualizada correctamente. Los importes históricos no cambian.')
        return redirect('guardias_actividades')
    return render(request, 'guardias/editar_actividad.html', {'form': form, 'actividad': actividad})


def motivos_asistencia(usuarios_ids, fecha, actividad, excluir_id=None):
    """Una sola regla de incompatibilidad para formularios y consulta visual."""
    registros = RegistroActividad.objects.filter(
        usuario_id__in=usuarios_ids, fecha=fecha,
        estado__in=['PENDIENTE', 'CONFIRMADA', 'IMPUGNADA'],
    ).select_related('tipo_actividad')
    if excluir_id is not None:
        registros = registros.exclude(pk=excluir_id)
    falta = actividad.nombre.strip().casefold() == 'falta'
    motivos = {}
    for registro in registros:
        if registro.tipo_actividad.nombre.strip().casefold() == 'falta':
            motivos[registro.usuario_id] = 'FALTA REGISTRADA'
        elif falta:
            motivos.setdefault(registro.usuario_id, 'ACTIVIDAD REGISTRADA')
    return motivos


def conflictos_asistencia(usuarios_ids, fecha, actividad, excluir_id=None):
    return set(motivos_asistencia(usuarios_ids, fecha, actividad, excluir_id))


@registrador
@require_GET
@never_cache
def disponibilidad_asistencia(request):
    def entero(valor):
        numero = int(valor)
        if not 1 <= numero <= 9223372036854775807:
            raise ValueError
        return numero

    try:
        fecha = date.fromisoformat(request.GET.get('fecha', ''))
        actividad_id = entero(request.GET.get('actividad', ''))
        excluir = request.GET.get('excluir', '')
        excluir_id = entero(excluir) if excluir else None
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Fecha o actividad no valida.'}, status=400)
    actividad = get_object_or_404(TipoActividad, pk=actividad_id, activo=True)
    if excluir_id is not None:
        if not es_responsable(request.user):
            raise PermissionDenied('No dispone de permisos para corregir registros.')
        registro = get_object_or_404(RegistroActividad.objects.exclude(estado='ANULADA'), pk=excluir_id)
        if liquidacion_existente(registro.usuario_id, registro.fecha):
            raise PermissionDenied('El registro pertenece a un periodo liquidado.')
    usuarios_ids = Usuario.objects.filter(is_active=True).values_list('pk', flat=True)
    motivos = motivos_asistencia(usuarios_ids, fecha, actividad, excluir_id)
    return JsonResponse({'incompatibles': motivos})


@responsable
def lista_registros(request):
    fecha_str = request.GET.get('fecha')
    try:
        fecha_seleccionada = date.fromisoformat(fecha_str) if fecha_str else timezone.localdate()
    except ValueError:
        fecha_seleccionada = timezone.localdate()
    registros = list(RegistroActividad.objects.select_related(
        'usuario', 'tipo_actividad', 'lugar'
    ).filter(fecha=fecha_seleccionada).exclude(estado='ANULADA').order_by(*orden_trabajadores('usuario__'), 'usuario_id', '-id'))
    grupos = []
    for _, registros_usuario in groupby(registros, lambda r: r.usuario_id):
        items = list(registros_usuario)
        grupos.append({
            'usuario': items[0].usuario,
            'registros': items,
            'subtotal': sum((r.valor_total for r in items), Decimal('0.00')),
        })
    return render(request, 'guardias/registros.html', {
        'grupos': grupos,
        'anulados': HistorialActividad.objects.filter(accion='ANULACION', registro__fecha=fecha_seleccionada, registro__estado='ANULADA').select_related('registro__usuario', 'registro__tipo_actividad', 'actor').order_by(*orden_trabajadores('registro__usuario__'), 'registro__usuario_id', '-fecha', '-pk'),
        'total_generado': sum((r.valor_total for r in registros if r.estado == 'CONFIRMADA'), Decimal('0.00')),
        'total_registrado': sum((r.valor_total for r in registros), Decimal('0.00')),
        'total_registros': len(registros),
        'total_trabajadores': len(grupos),
        'fecha_seleccionada': fecha_seleccionada,
        'hoy': timezone.localdate(),
    })


@registrador
@transaction.atomic
def registrar_actividad(request):
    usuario_id = request.GET.get('usuario_id') or request.POST.get('usuario')
    fecha_param = request.GET.get('fecha')
    initial = {'fecha': fecha_param or timezone.localdate()}
    if usuario_id:
        initial['usuario'] = usuario_id
    form = RegistroActividadForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        registro = form.save(commit=False)
        if actividad_manual_reservada(registro.usuario, registro.tipo_actividad, registro.fecha):
            form.add_error('tipo_actividad', 'La remuneración por vagones se incorpora desde locomotora.')
        elif liquidacion_existente(registro.usuario_id, registro.fecha):
            form.add_error(None, 'Este trabajador ya tiene una liquidación generada para ese mes. No se pueden añadir actividades sin un ajuste formal.')
        elif conflictos_asistencia([registro.usuario_id], registro.fecha, registro.tipo_actividad):
            form.add_error('tipo_actividad', 'Existe una falta u otra actividad incompatible para esta fecha. Corrija o anule el registro anterior.')
        else:
            actividad = registro.tipo_actividad
            registro.valor_unitario = actividad.valor
            registro.valor_total = registro.cantidad * registro.valor_unitario
            registro.estado = 'CONFIRMADA' if es_responsable(request.user) else 'PENDIENTE'
            registro.registrado_por = request.user
            if registro.estado == 'CONFIRMADA':
                registro.confirmado_por = request.user
                registro.fecha_confirmacion = timezone.now()
            with transaction.atomic():
                registro.save()
                auditoria(registro, request.user, 'REGISTRO', f'Actividad individual. Estado: {registro.estado}. Tarifa: {registro.valor_unitario}')
            messages.success(request, 'Actividad registrada correctamente.')
            return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}" if es_responsable(request.user) else 'mis_ingresos')
    return render(request, 'guardias/registrar_actividad.html', {'form': form})


@registrador
@transaction.atomic
def registro_rapido(request):
    ultimo = None
    initial = {'fecha': timezone.localdate()}
    if request.method == 'GET' and request.GET.get('copiar') == 'ultima':
        ultimo = AsignacionGrupal.objects.prefetch_related('registros').order_by('-id').first()
        if ultimo:
            initial.update({
                'tipo_actividad': ultimo.tipo_actividad_id,
                'lugar': ultimo.lugar_id,
                'cantidad': ultimo.cantidad,
                'trabajadores': list(ultimo.registros.exclude(estado='ANULADA').values_list('usuario_id', flat=True)),
                'observacion': ultimo.observacion,
            })
    form = AsignacionRapidaForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        usuarios = list(data['trabajadores'])
        fecha = data['fecha']
        actividad = data['tipo_actividad']
        lugar = data['lugar']
        cantidad = data['cantidad']
        duplicados = list(RegistroActividad.objects.filter(
            usuario__in=usuarios, fecha=fecha, tipo_actividad=actividad, lugar=lugar
        ).exclude(estado='ANULADA').values_list('usuario__first_name', 'usuario__last_name'))
        bloqueados = [u.get_full_name() or str(u) for u in usuarios if liquidacion_existente(u.pk, fecha)]
        conflictos = conflictos_asistencia([u.pk for u in usuarios], fecha, actividad)
        if any(actividad_manual_reservada(u, actividad, fecha) for u in usuarios):
            form.add_error('trabajadores', 'La remuneración por vagones de locomotora se incorpora desde su módulo.')
        elif bloqueados:
            form.add_error('trabajadores', 'Mes liquidado para: ' + ', '.join(bloqueados))
        elif conflictos:
            nombres = ', '.join(nombre_trabajador(u) for u in usuarios if u.pk in conflictos)
            form.add_error('trabajadores', 'Falta o actividad incompatible para: ' + nombres + '. Retire estas personas de la seleccion o corrija el registro anterior.')
        elif duplicados and request.POST.get('permitir_duplicados') != 'si':
            form.add_error('trabajadores', 'Ya existe la misma actividad, lugar y fecha para: ' + ', '.join((' '.join(x)).strip() for x in duplicados) + '. Revise y marque «Permitir registros repetidos» solo si se trata de trabajos adicionales reales.')
        else:
            with transaction.atomic():
                asignacion = AsignacionGrupal.objects.create(
                    fecha=fecha, tipo_actividad=actividad, lugar=lugar,
                    cantidad=cantidad, valor_unitario=actividad.valor,
                    observacion=data['observacion'], creado_por=request.user,
                )
                for usuario in usuarios:
                    confirmado = es_responsable(request.user)
                    registro = RegistroActividad.objects.create(
                        usuario=usuario, tipo_actividad=actividad, lugar=lugar,
                        fecha=fecha, cantidad=cantidad,
                        valor_unitario=actividad.valor,
                        valor_total=cantidad * actividad.valor,
                        estado='CONFIRMADA' if confirmado else 'PENDIENTE',
                        observacion=data['observacion'], asignacion=asignacion,
                        registrado_por=request.user,
                        confirmado_por=request.user if confirmado else None,
                        fecha_confirmacion=timezone.now() if confirmado else None,
                    )
                    auditoria(registro, request.user, 'REGISTRO GRUPAL',
                              f'Asignación #{asignacion.pk}. Valor unitario: {actividad.valor}; cantidad: {cantidad}; estado: {registro.estado}.')
            messages.success(request, f'Se crearon {len(usuarios)} registros de actividad, uno por trabajador.')
            return redirect(f"{reverse('guardias_registros')}?fecha={fecha}" if es_responsable(request.user) else 'mis_ingresos')
    grupos = GrupoTrabajo.objects.filter(activo=True).prefetch_related('integrantes').order_by('nombre')
    grupos_json = [{
        'id': grupo.pk, 'nombre': grupo.nombre,
        'integrantes': list(grupo.integrantes.filter(is_active=True).values_list('pk', flat=True))
    } for grupo in grupos]
    return render(request, 'guardias/registro_rapido.html', {
        'form': form, 'grupos_json': grupos_json,
        'tarifas_json': {str(a.pk): str(a.valor) for a in TipoActividad.objects.filter(activo=True)},
        'selected_ids': [str(x) for x in (request.POST.getlist('trabajadores') if request.method == 'POST' else initial.get('trabajadores', []))],
    })


@responsable
def grupos_trabajo(request):
    form = GrupoTrabajoForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Grupo guardado.')
        return redirect('guardias_grupos')
    return render(request, 'guardias/grupos.html', {
        'form': form,
        'grupos': GrupoTrabajo.objects.prefetch_related('integrantes').order_by('nombre'),
    })


@responsable
def editar_grupo(request, id):
    grupo = get_object_or_404(GrupoTrabajo, pk=id)
    form = GrupoTrabajoForm(request.POST or None, instance=grupo)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Grupo actualizado.')
        return redirect('guardias_grupos')
    return render(request, 'guardias/grupos.html', {
        'form': form, 'grupo_edicion': grupo,
        'grupos': GrupoTrabajo.objects.prefetch_related('integrantes').order_by('nombre'),
    })


@responsable
@require_POST
def procesar_registro(request, id):
    accion = request.POST.get('accion')
    if accion not in ('CONFIRMADA', 'RECHAZADA'):
        raise PermissionDenied('Acción no permitida.')
    motivo = request.POST.get('motivo', '').strip()
    if accion == 'RECHAZADA' and not motivo:
        messages.error(request, 'Indique el motivo del rechazo.')
        return redirect('guardias_registros')
    with transaction.atomic():
        registro = get_object_or_404(RegistroActividad.objects.select_for_update(), pk=id)
        if registro.produccion_locomotora_id:
            messages.error(request, 'Actividad vinculada a producción: requiere revisión económica formal.')
        elif liquidacion_existente(registro.usuario_id, registro.fecha):
            messages.error(request, 'No se puede modificar una actividad con liquidación generada.')
        elif registro.estado != 'PENDIENTE':
            messages.warning(request, 'Solo se pueden resolver registros pendientes.')
        elif accion == 'CONFIRMADA' and actividad_manual_reservada(registro.usuario, registro.tipo_actividad, registro.fecha):
            messages.error(request, 'Conciliar la actividad manual por vagones antes de confirmar.')
        elif accion == 'CONFIRMADA' and conflictos_asistencia([registro.usuario_id], registro.fecha, registro.tipo_actividad, registro.pk):
            messages.error(request, 'Existe una falta u otra actividad incompatible para esta fecha.')
        else:
            registro.estado = accion
            registro.confirmado_por = request.user if accion == 'CONFIRMADA' else None
            registro.fecha_confirmacion = timezone.now() if accion == 'CONFIRMADA' else None
            if motivo:
                registro.observacion = ((registro.observacion or '') + '\nRevisión: ' + motivo).strip()
            registro.save(update_fields=['estado', 'confirmado_por', 'fecha_confirmacion', 'observacion'])
            auditoria(registro, request.user, accion, motivo or 'Confirmación administrativa')
            messages.success(request, 'Registro actualizado.')
    return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}")


@responsable
@require_POST
def anular_registro(request, id):
    motivo = request.POST.get('motivo', '').strip()
    with transaction.atomic():
        registro = get_object_or_404(RegistroActividad.objects.select_for_update(), pk=id)
        if registro.produccion_locomotora_id:
            messages.error(request, 'Actividad vinculada a producción: requiere revisión económica formal.')
        elif not motivo or len(motivo) > 1000:
            messages.error(request, 'Indique un motivo de anulacion de hasta 1000 caracteres.')
        elif liquidacion_existente(registro.usuario_id, registro.fecha):
            messages.error(request, 'No se puede anular una actividad con liquidacion generada.')
        elif registro.estado == 'ANULADA':
            messages.warning(request, 'La actividad ya fue anulada.')
        else:
            anterior = registro.estado
            registro.estado = 'ANULADA'
            registro.save(update_fields=['estado'])
            auditoria(registro, request.user, 'ANULACION', f'Estado anterior: {anterior}. Motivo: {motivo}')
            messages.success(request, 'Actividad anulada. Se conserva el historial y el valor original.')
    return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}")


@responsable
@transaction.atomic
def editar_registro(request, id):
    registro = get_object_or_404(RegistroActividad, pk=id)
    if registro.produccion_locomotora_id:
        messages.error(request, 'Actividad vinculada a producción: no se modifica desde guardias.')
        return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}")
    if registro.estado == 'ANULADA':
        messages.error(request, 'No se permite editar una actividad anulada.')
        return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}")
    if liquidacion_existente(registro.usuario_id, registro.fecha):
        messages.error(request, 'El mes ya tiene liquidación; no se permite editar el registro.')
        return redirect(f"{reverse('guardias_registros')}?fecha={registro.fecha}")
    form = RegistroActividadForm(request.POST or None, instance=registro)
    if request.method == 'POST' and form.is_valid():
        nuevo = form.save(commit=False)
        if actividad_manual_reservada(nuevo.usuario, nuevo.tipo_actividad, nuevo.fecha):
            form.add_error('tipo_actividad', 'La remuneración por vagones se incorpora desde locomotora.')
        elif liquidacion_existente(nuevo.usuario_id, nuevo.fecha):
            form.add_error(None, 'El nuevo trabajador/mes ya tiene una liquidación generada.')
        else:
            with transaction.atomic():
                original = RegistroActividad.objects.select_for_update().get(pk=id)
                if original.produccion_locomotora_id:
                    form.add_error(None, 'La actividad está vinculada a producción y no se puede editar aquí.')
                elif original.estado == 'ANULADA':
                    form.add_error(None, 'El registro fue anulado durante la edicion.')
                elif liquidacion_existente(original.usuario_id, original.fecha):
                    form.add_error(None, 'El registro fue liquidado durante la edición.')
                elif conflictos_asistencia([nuevo.usuario_id], nuevo.fecha, nuevo.tipo_actividad, original.pk):
                    form.add_error('tipo_actividad', 'Existe una falta u otra actividad incompatible para esta fecha.')
                else:
                    anterior = f'{original.usuario_id}, {original.fecha}, {original.tipo_actividad_id}, {original.cantidad}, {original.valor_total}, {original.estado}'
                    # Una corrección pendiente de revisión siempre vuelve a CONFIRMADA al hacerla un responsable.
                    nuevo.valor_unitario = nuevo.tipo_actividad.valor
                    nuevo.valor_total = nuevo.cantidad * nuevo.valor_unitario
                    nuevo.estado = 'CONFIRMADA'
                    nuevo.confirmado_por = request.user
                    nuevo.fecha_confirmacion = timezone.now()
                    nuevo.save()
                    auditoria(nuevo, request.user, 'CORRECCIÓN', f'Antes: {anterior}. Después: {nuevo.usuario_id}, {nuevo.fecha}, {nuevo.tipo_actividad_id}, {nuevo.cantidad}, {nuevo.valor_total}, {nuevo.estado}.')
                    messages.success(request, 'Actividad corregida. El historial de cambios se conservó.')
                    return redirect(f"{reverse('guardias_registros')}?fecha={nuevo.fecha}")
    return render(request, 'guardias/editar_registro.html', {'form': form, 'registro': registro})


@login_required
def mis_ingresos(request):
    mes, anio = periodo(request)
    registros = RegistroActividad.objects.filter(
        usuario=request.user, fecha__year=anio, fecha__month=mes
    ).select_related('tipo_actividad', 'lugar').order_by('fecha', 'pk')
    anulados = registros.filter(estado='ANULADA')
    registros = registros.exclude(estado='ANULADA')
    confirmados = registros.filter(estado='CONFIRMADA')
    total_confirmado = confirmados.aggregate(total=Sum('valor_total'))['total'] or Decimal('0.00')
    total_pendiente = registros.filter(estado='PENDIENTE').aggregate(total=Sum('valor_total'))['total'] or Decimal('0.00')
    liquidacion = LiquidacionMensual.objects.filter(usuario=request.user, mes=mes, anio=anio).first()
    return render(request, 'guardias/mis_ingresos.html', {
        'registros': registros,
        'anulados': anulados,
        'liquidacion': liquidacion,
        'mes': mes, 'anio': anio,
        'total_generado': total_confirmado,
        'total_pendiente': total_pendiente,
        'total_actividades': registros.count(),
        'dias_trabajados': confirmados.values('fecha').distinct().count(),
        'dias_registrados': registros.values('fecha').distinct().count(),
        'actividades_confirmadas': confirmados.count(),
        'actividades_pendientes': registros.filter(estado='PENDIENTE').count(),
        'actividades_rechazadas': registros.filter(estado='RECHAZADA').count(),
        'actividades_impugnadas': registros.filter(estado='IMPUGNADA').count(),
        'reclamos': ReclamoActividad.objects.filter(usuario=request.user, mes=mes, anio=anio),
        'revisiones': RevisionQuincenal.objects.filter(usuario=request.user, mes=mes, anio=anio),
    })


@login_required
def presentar_reclamo(request):
    mes, anio = periodo(request)
    liquidacion = LiquidacionMensual.objects.filter(usuario=request.user, mes=mes, anio=anio).first()
    if liquidacion and liquidacion.estado == 'CERRADA':
        messages.error(request, 'El mes está cerrado; solicite una revisión administrativa extraordinaria.')
        return redirect(url_mes('mis_ingresos', mes, anio))
    form = ReclamoForm(request.POST or None, usuario=request.user, mes=mes, anio=anio)
    if request.method == 'POST' and form.is_valid():
        reclamo = form.save(commit=False)
        reclamo.usuario = request.user
        reclamo.mes = mes
        reclamo.anio = anio
        reclamo.save()
        messages.success(request, 'Reclamo registrado. Queda pendiente de revisión.')
        return redirect(url_mes('mis_ingresos', mes, anio))
    return render(request, 'guardias/reclamo.html', {'form': form, 'mes': mes, 'anio': anio})


@responsable
def revision_quincenal(request):
    mes, anio = periodo(request)
    inicio, fin = limites(anio, mes, '1')
    registros = RegistroActividad.objects.filter(fecha__range=(inicio, fin)).exclude(estado='ANULADA')
    resumen = list(registros.values('usuario_id', 'usuario__first_name', 'usuario__last_name', 'usuario__username').annotate(
        actividades=Count('id'),
        confirmado=Sum('valor_total', filter=Q(estado='CONFIRMADA'), default=Decimal('0.00')),
        pendiente=Sum('valor_total', filter=Q(estado='PENDIENTE'), default=Decimal('0.00')),
    ).order_by(*orden_trabajadores('usuario__'), 'usuario_id'))
    # Una sola lectura de revisiones, conservando la revisión más reciente.
    revisiones = {}
    for revision in RevisionQuincenal.objects.filter(
        mes=mes, anio=anio, usuario_id__in=[fila['usuario_id'] for fila in resumen]
    ).order_by('-fecha_revision', '-pk'):
        revisiones.setdefault(revision.usuario_id, revision)
    for fila in resumen:
        nombre = ' '.join((fila['usuario__last_name'] + ' ' + fila['usuario__first_name']).split())
        fila['nombre_trabajador'] = (nombre or fila['usuario__username']).upper()
        fila['revision'] = revisiones.get(fila['usuario_id'])
    return render(request, 'guardias/revision_quincenal.html', {
        'resumen': resumen, 'mes': mes, 'anio': anio,
    })

@responsable
@require_POST
def registrar_revision(request):
    mes, anio = periodo(request)
    usuario = get_object_or_404(Usuario, pk=request.POST.get('usuario_id'))
    RevisionQuincenal.objects.create(
        usuario=usuario, mes=mes, anio=anio,
        revisado_por=request.user,
        observacion=request.POST.get('observacion', '').strip(),
    )
    messages.success(request, 'Revisión quincenal registrada.')
    return redirect(url_mes('guardias_revision', mes, anio))


@responsable
def reclamos_administracion(request):
    mes, anio = periodo(request)
    reclamos = ReclamoActividad.objects.filter(mes=mes, anio=anio).select_related('usuario', 'registro__tipo_actividad').order_by(*orden_trabajadores('usuario__'), 'usuario_id', '-creado_el', '-pk')
    return render(request, 'guardias/reclamos_admin.html', {'reclamos': reclamos, 'mes': mes, 'anio': anio})


@responsable
@require_POST
def resolver_reclamo(request, id):
    respuesta = request.POST.get('respuesta', '').strip()
    if not respuesta:
        messages.error(request, 'Debe indicar la resolución del reclamo.')
        return redirect('guardias_reclamos_admin')
    with transaction.atomic():
        reclamo = get_object_or_404(ReclamoActividad.objects.select_for_update(), pk=id)
        if reclamo.estado != 'ABIERTO':
            messages.warning(request, 'El reclamo ya fue resuelto.')
        else:
            reclamo.estado = 'RESUELTO'
            reclamo.respuesta = respuesta
            reclamo.resuelto_por = request.user
            reclamo.resuelto_el = timezone.now()
            reclamo.save(update_fields=['estado', 'respuesta', 'resuelto_por', 'resuelto_el'])
            messages.success(request, 'Reclamo resuelto y documentado.')
    return redirect(url_mes('guardias_reclamos_admin', reclamo.mes, reclamo.anio))


@responsable
def liquidaciones_administracion(request):
    mes, anio = periodo(request)
    liquidaciones = list(LiquidacionMensual.objects.filter(mes=mes, anio=anio).select_related('usuario').order_by(*orden_trabajadores('usuario__'), 'usuario_id'))
    pendientes = RegistroActividad.objects.filter(fecha__month=mes, fecha__year=anio, estado__in=['PENDIENTE', 'IMPUGNADA']).count()
    reclamos = ReclamoActividad.objects.filter(mes=mes, anio=anio, estado='ABIERTO').count()
    return render(request, 'guardias/liquidaciones_admin.html', {
        'mes': mes, 'anio': anio, 'liquidaciones': liquidaciones,
        'pendientes': pendientes, 'reclamos_abiertos': reclamos,
        'total': sum((l.total_generado for l in liquidaciones), Decimal('0.00')),
        'cierre_disponible': bool(liquidaciones) and all(l.estado == 'CERRADA' for l in liquidaciones) and not pendientes and not reclamos,
    })


@responsable
@require_POST
def generar_liquidaciones(request):
    mes, anio = periodo(request)
    hoy = timezone.localdate()
    if (anio, mes) >= (hoy.year, hoy.month):
        messages.error(request, 'Solo se pueden generar liquidaciones después de finalizar el mes.')
        return redirect(url_mes('guardias_liquidaciones', mes, anio))
    with transaction.atomic():
        registros = RegistroActividad.objects.filter(fecha__year=anio, fecha__month=mes)
        if produccion_sin_conciliar(mes, anio):
            messages.error(request, 'Hay producción de locomotora por revisar o incorporar. Concilie antes de liquidar.')
        elif registros.exclude(estado__in=['CONFIRMADA', 'RECHAZADA', 'ANULADA']).exists():
            messages.error(request, 'Hay actividades pendientes o impugnadas. Resuélvalas primero.')
        elif ReclamoActividad.objects.filter(mes=mes, anio=anio, estado='ABIERTO').exists():
            messages.error(request, 'Hay reclamos abiertos. Resuélvalos primero.')
        elif LiquidacionMensual.objects.filter(mes=mes, anio=anio, estado='CERRADA').exists():
            messages.error(request, 'El mes ya tiene liquidaciones cerradas.')
        else:
            resumen = list(registros.filter(estado='CONFIRMADA').values('usuario_id').annotate(
                cantidad=Count('id'), total=Sum('valor_total')
            ))
            creadas = 0
            for fila in resumen:
                _, creada = LiquidacionMensual.objects.get_or_create(
                    usuario_id=fila['usuario_id'], mes=mes, anio=anio,
                    defaults={
                        'total_actividades': fila['cantidad'],
                        'total_generado': fila['total'],
                        'estado': 'ABIERTA',
                    },
                )
                if creada:
                    creadas += 1
            messages.success(request, f'Se generaron {creadas} liquidaciones nuevas. Las existentes se conservaron sin cambios.')
    return redirect(url_mes('guardias_liquidaciones', mes, anio))


@responsable
@require_POST
def reabrir_liquidacion(request, liquidacion_id):
    motivo = request.POST.get('motivo', '').strip()
    if not motivo:
        messages.error(request, 'Se requiere motivo documentado para reabrir una liquidación.')
        return redirect('guardias_liquidaciones')
    with transaction.atomic():
        liquidacion = get_object_or_404(
            LiquidacionMensual.objects.select_for_update(), pk=liquidacion_id
        )
        if liquidacion.estado != 'IMPUGNADA':
            messages.error(request, 'Solo se pueden reabrir liquidaciones impugnadas.')
        elif LiquidacionMensual.objects.filter(mes=liquidacion.mes, anio=liquidacion.anio, estado='CERRADA').exists():
            messages.error(request, 'No se puede reabrir una liquidación de un mes cerrado.')
        else:
            HistorialLiquidacion.objects.create(
                usuario=liquidacion.usuario, mes=liquidacion.mes, anio=liquidacion.anio,
                total_anterior=liquidacion.total_generado,
                estado_anterior=liquidacion.estado,
                observacion_trabajador=liquidacion.observacion_impugnacion or '',
                motivo_reapertura=motivo, actor=request.user,
            )
            liquidacion.delete()  # La liquidación, NO los registros diarios: ahora pueden corregirse.
            messages.success(request, 'Liquidación reabierta. Revise y corrija registros antes de regenerarla.')
    return redirect(url_mes('guardias_liquidaciones', liquidacion.mes, liquidacion.anio))


@login_required
@require_POST
def aceptar_liquidacion(request, liquidacion_id):
    with transaction.atomic():
        liquidacion = get_object_or_404(
            LiquidacionMensual.objects.select_for_update(), pk=liquidacion_id, usuario=request.user
        )
        if liquidacion.estado != 'ABIERTA':
            messages.warning(request, 'La liquidación ya fue procesada.')
        else:
            liquidacion.estado = 'ACEPTADA'
            liquidacion.fecha_aceptacion = timezone.now()
            liquidacion.save(update_fields=['estado', 'fecha_aceptacion'])
            messages.success(request, 'Liquidación aceptada.')
    return redirect(url_mes('mis_ingresos', liquidacion.mes, liquidacion.anio))


@login_required
@require_POST
def impugnar_liquidacion(request, liquidacion_id):
    observacion = request.POST.get('observacion_impugnacion', '').strip()
    with transaction.atomic():
        liquidacion = get_object_or_404(
            LiquidacionMensual.objects.select_for_update(), pk=liquidacion_id, usuario=request.user
        )
        if liquidacion.estado != 'ABIERTA':
            messages.warning(request, 'La liquidación ya fue procesada.')
        elif not observacion:
            messages.error(request, 'Debe explicar el motivo de la impugnación.')
        else:
            liquidacion.estado = 'IMPUGNADA'
            liquidacion.observacion_impugnacion = observacion
            liquidacion.fecha_impugnacion = timezone.now()
            liquidacion.save(update_fields=['estado', 'observacion_impugnacion', 'fecha_impugnacion'])
            messages.success(request, 'Liquidación impugnada y enviada para revisión.')
    return redirect(url_mes('mis_ingresos', liquidacion.mes, liquidacion.anio))


@responsable
@require_POST
def cerrar_liquidaciones(request):
    mes, anio = periodo(request)
    with transaction.atomic():
        liquidaciones = LiquidacionMensual.objects.select_for_update().filter(mes=mes, anio=anio)
        if produccion_sin_conciliar(mes, anio):
            messages.error(request, 'Hay producción de locomotora por revisar o incorporar. No se puede cerrar.')
        elif not liquidaciones.exists():
            messages.error(request, 'Primero debe generar las liquidaciones.')
        elif liquidaciones.exclude(estado='ACEPTADA').exists():
            messages.error(request, 'Todas las liquidaciones deben estar ACEPTADAS antes del cierre. Revise las impugnadas.')
        elif ReclamoActividad.objects.filter(mes=mes, anio=anio, estado='ABIERTO').exists():
            messages.error(request, 'Existen reclamos abiertos.')
        else:
            liquidaciones.update(estado='CERRADA', fecha_cierre=timezone.now())
            messages.success(request, 'Mes cerrado. El informe de Contabilidad está disponible.')
    return redirect(url_mes('guardias_liquidaciones', mes, anio))


def liquidaciones_cerradas(mes, anio):
    liquidaciones = LiquidacionMensual.objects.filter(mes=mes, anio=anio).select_related('usuario').order_by(*orden_trabajadores('usuario__'), 'usuario_id')
    if not liquidaciones.exists() or liquidaciones.exclude(estado='CERRADA').exists():
        raise PermissionDenied('El informe solo puede emitirse cuando todas las liquidaciones del período estén cerradas.')
    return liquidaciones


@responsable
def reporte_contabilidad_csv(request):
    mes, anio = periodo(request)
    liquidaciones = liquidaciones_cerradas(mes, anio)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="guardias_{anio}_{mes:02d}.csv"'
    respuesta.write('\ufeff')  # Excel reconoce correctamente acentos y caracteres especiales.
    escritor = csv.writer(respuesta, delimiter=';')
    escritor.writerow(['Año', 'Mes', 'Trabajador', 'Actividades confirmadas', 'Total USD', 'Estado', 'Fecha cierre'])
    for l in liquidaciones:
        escritor.writerow([anio, mes, nombre_trabajador(l.usuario), l.total_actividades, f'{l.total_generado:.2f}', l.estado, timezone.localtime(l.fecha_cierre).strftime('%Y-%m-%d %H:%M') if l.fecha_cierre else ''])
    return respuesta


@responsable
def reporte_contabilidad_pdf(request):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from html import escape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    mes, anio = periodo(request)
    liquidaciones = list(liquidaciones_cerradas(mes, anio))
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30)
    elementos = [Paragraph(f'ECUMINERALES - Informe de actividades {mes:02d}/{anio}', getSampleStyleSheet()['Heading2']), Spacer(1, 12)]
    estilo_nombre = getSampleStyleSheet()['Normal']
    tabla = [['Apellidos y nombres', 'Actividades', 'Total USD']]
    total = Decimal('0.00')
    for l in liquidaciones:
        tabla.append([Paragraph(escape(nombre_trabajador(l.usuario)), estilo_nombre), str(l.total_actividades), f'{l.total_generado:.2f}'])
        total += l.total_generado
    tabla.append(['TOTAL', '', f'{total:.2f}'])
    t = Table(tabla, colWidths=[320, 90, 110], repeatRows=1)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E5EAF0')),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.grey),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.HexColor('#EDF3FA'), colors.white]),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E5EAF0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))
    elementos.append(t)
    elementos.append(Spacer(1, 15))
    elementos.append(Paragraph('Valores correspondientes únicamente a actividades confirmadas y liquidaciones cerradas.', getSampleStyleSheet()['Normal']))
    doc.build(elementos)
    buffer.seek(0)
    respuesta = HttpResponse(buffer.read(), content_type='application/pdf')
    respuesta['Content-Disposition'] = f'attachment; filename="guardias_{anio}_{mes:02d}.pdf"'
    return respuesta

# =========================================================
# REPORTE DIARIO PDF - CONTROL FISICO DE ACTIVIDADES
# =========================================================

@responsable
def reporte_diario_actividades_pdf(request):
    """A4 horizontal; maximo 24 trabajadores por hoja; paginas adicionales
    cuando hagan falta. No muestra tarifas ni ingresos economicos.
    """
    from collections import OrderedDict
    from html import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Paragraph, Table, TableStyle

    try:
        fecha = date.fromisoformat(request.GET.get('fecha') or '')
    except (TypeError, ValueError):
        fecha = timezone.localdate()

    registros = (
        RegistroActividad.objects.filter(fecha=fecha).exclude(estado='ANULADA')
        .select_related('usuario', 'tipo_actividad', 'lugar')
        .order_by(*orden_trabajadores('usuario__'), 'usuario_id', 'id')
    )
    usuario_id = request.GET.get('usuario_id')
    trabajador = None
    if usuario_id:
        trabajador = get_object_or_404(Usuario, pk=usuario_id)
        registros = registros.filter(usuario_id=trabajador.pk)

    grupos = OrderedDict()
    for registro in registros:
        grupos.setdefault(registro.usuario_id, []).append(registro)

    def cantidad(valor):
        texto = format(Decimal(str(valor)), 'f')
        if '.' in texto:
            texto = texto.rstrip('0').rstrip('.')
        return texto.replace('.', ',')

    # Se genera una unica fila por trabajador, aun cuando tenga
    # multiples actividades, lugares u observaciones en el mismo dia.
    filas = []
    for numero, actividades in enumerate(grupos.values(), 1):
        usuario = actividades[0].usuario
        nombre = nombre_trabajador(usuario)
        descripciones = []
        observaciones = []
        for registro in actividades:
            marca = {
                'PENDIENTE': ' [P]',
                'RECHAZADA': ' [R]',
                'IMPUGNADA': ' [I]',
            }.get(registro.estado, '')
            descripciones.append(
                f'{cantidad(registro.cantidad)} x {registro.tipo_actividad.nombre}'
                f' ({registro.lugar}){marca}'
            )
            if registro.observacion and registro.observacion.strip():
                observacion = registro.observacion.strip()
                if observacion not in observaciones:
                    observaciones.append(observacion)
        filas.append((numero, nombre, '; '.join(descripciones),
                      '; '.join(observaciones)))

    ancho, alto = landscape(A4)
    margen = 9 * mm
    ancho_tabla = ancho - 2 * margen
    azul = colors.HexColor('#283A7C')
    gris = colors.HexColor('#EDF3FA')
    y_inicio = alto - 31 * mm
    y_final = 25 * mm
    espacio_tabla = y_inicio - y_final
    columnas = [10 * mm, 67 * mm, 102 * mm, 58 * mm,
                ancho_tabla - 237 * mm]

    def construir_tabla(datos, font_size=7.0, padding=2.0):
        texto = ParagraphStyle(
            'ContenidoDiario', fontName='Helvetica',
            fontSize=font_size, leading=font_size + 1.4,
            spaceBefore=0, spaceAfter=0,
        )
        nombre_estilo = ParagraphStyle(
            'NombreDiario', parent=texto, fontName='Helvetica-Bold',
        )
        celdas = [[
            'N.º', 'APELLIDOS Y NOMBRES', 'ACTIVIDADES Y CANTIDADES',
            'OBSERVACIONES', 'FIRMA',
        ]]
        for numero, nombre, actividades, observaciones in datos:
            celdas.append([
                str(numero),
                Paragraph(escape(nombre), nombre_estilo),
                Paragraph(escape(actividades), texto),
                Paragraph(escape(observaciones), texto) if observaciones else '',
                '________________',
            ])
        tabla = Table(celdas, colWidths=columnas, repeatRows=1,
                      hAlign='LEFT')
        tabla.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), azul),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), font_size),
            ('GRID', (0, 0), (-1, -1), 0.25,
             colors.HexColor('#B8BEC9')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, gris]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 1), (0, -1), 'CENTER'),
            ('ALIGN', (4, 1), (4, -1), 'CENTER'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), padding),
            ('BOTTOMPADDING', (0, 0), (-1, -1), padding),
        ]))
        _, altura = tabla.wrap(ancho_tabla, alto)
        return tabla, altura

    # Cada pagina admite hasta 24 personas. Cuando una fila contenga
    # mas texto, se genera una nueva pagina sin ocultar informacion.
    # Se prioriza conservar una fuente legible.
    paginas = []
    pendientes = filas[:]
    if not pendientes:
        pendientes = [('', 'Sin actividades registradas', '', '')]
    while pendientes:
        pagina = []
        for candidato in pendientes[:24]:
            prueba = pagina + [candidato]
            _, altura = construir_tabla(prueba)
            if altura > espacio_tabla:
                break
            pagina = prueba
        if not pagina:
            # Caso poco frecuente: una sola persona tiene un texto
            # excepcionalmente largo. Se prueba fuente minima sin recortar.
            tabla, altura = construir_tabla([pendientes[0]], 6.0, 1.5)
            if altura > espacio_tabla:
                return HttpResponse(
                    'Una observacion o lista de actividades es demasiado '
                    'extensa para imprimirla completa en una sola fila A4. '
                    'Revise ese registro; no se ha recortado informacion.',
                    status=422, content_type='text/plain; charset=utf-8',
                )
            paginas.append(([pendientes[0]], 6.0, 1.5))
            pendientes = pendientes[1:]
        else:
            paginas.append((pagina, 7.0, 2.0))
            pendientes = pendientes[len(pagina):]

    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(ancho, alto))
    pdf.setTitle(f'ECUMINERALES - Actividades {fecha:%d-%m-%Y}')
    pdf.setAuthor('ECUMINERALES')

    for numero_pagina, (datos, tamano, padding) in enumerate(paginas, 1):
        pdf.setFillColor(azul)
        pdf.setFont('Helvetica-Bold', 12)
        pdf.drawCentredString(ancho / 2, alto - 12 * mm,
                              'ECUMINERALES')
        pdf.setFont('Helvetica-Bold', 9)
        pdf.drawCentredString(
            ancho / 2, alto - 18 * mm,
            'REGISTRO DIARIO DE ACTIVIDADES - CONTROL DE CONFORMIDAD',
        )
        pdf.setFillColor(colors.black)
        pdf.setFont('Helvetica', 8)
        pdf.drawString(
            margen, alto - 25 * mm,
            f'Fecha: {fecha:%d/%m/%Y}     '
            f'Trabajadores del dia: {len(grupos)}     '
            f'Pagina: {numero_pagina} de {len(paginas)}',
        )

        tabla, altura = construir_tabla(datos, tamano, padding)
        tabla.drawOn(pdf, margen, y_inicio - altura)

        pdf.setFont('Helvetica', 7)
        pdf.drawString(
            margen, 18 * mm,
            '[P] Pendiente; [R] Rechazada; [I] Impugnada.'
        )
        pdf.line(margen, 9 * mm, margen + 62 * mm, 9 * mm)
        pdf.drawString(margen, 6 * mm, 'Responsable')
        pdf.drawRightString(
            ancho - margen, 7 * mm,
            f'{fecha:%d/%m/%Y}  |  Pagina {numero_pagina} de {len(paginas)}',
        )
        pdf.showPage()
    pdf.save()

    etiqueta = ('general' if trabajador is None
                else f'usuario_{trabajador.pk}')
    respuesta = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    respuesta['Content-Disposition'] = (
        f'attachment; filename="actividades_{fecha:%Y%m%d}_{etiqueta}.pdf"'
    )
    return respuesta
