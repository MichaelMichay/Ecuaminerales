"""Paneles de producción, revisión y configuración de lugares compartidos."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .forms import FiltroProduccionForm, LugarHabilitadoForm, RegistroProduccionForm, RevisionForm
from .models import LugarHabilitado, RegistroProduccion, fecha_actual
from .permisos import acceso_administrador, acceso_operador, acceso_revision, puede_administrar
from .servicios import ConflictoRegistro, actualizar_registro, crear_registro, filtrar_produccion, registros_vigentes, resumen_produccion


def _url_panel(fecha):
    return f'{reverse("locomotora:panel")}?fecha={fecha.isoformat()}'


def _error(request, error):
    messages.error(request, str(error) if isinstance(error, ConflictoRegistro) else 'No se confirmó el cambio. Actualiza la página antes de reintentar.')


@acceso_operador
@require_http_methods(['GET', 'POST'])
def panel(request):
    try:
        fecha = parse_date(request.GET.get('fecha', '')) or fecha_actual()
    except ValueError:
        fecha = fecha_actual()
    form = RegistroProduccionForm(request.POST if request.method == 'POST' else None, initial={'fecha': fecha})
    if request.method == 'POST' and form.is_valid():
        try:
            registro = crear_registro(form, request.user)
        except DatabaseError as error:
            _error(request, error)
        else:
            messages.success(request, 'Registro guardado. Pendiente de validación.')
            return redirect(_url_panel(registro.fecha))
    registros = registros_vigentes().filter(operador=request.user, fecha=fecha)
    return render(request, 'locomotora/panel.html', {'form': form, 'fecha': fecha, 'registros': registros, **resumen_produccion(registros)})


@acceso_operador
@require_http_methods(['GET', 'POST'])
def editar(request, pk):
    registro = get_object_or_404(RegistroProduccion, pk=pk, operador=request.user, estado__in=['PENDIENTE', 'OBSERVADO'])
    # El formulario modifica su instancia al validar; mantener separada la copia histórica.
    instancia_form = RegistroProduccion.objects.get(pk=pk)
    form = RegistroProduccionForm(request.POST if request.method == 'POST' else None, instance=instancia_form)
    if request.method == 'POST' and form.is_valid():
        cambios = {k: form.cleaned_data[k] for k in ('fecha', 'turno', 'lugar', 'cantidad', 'observaciones')}
        cambios.update(estado='PENDIENTE', cantidad_validada=None, revisado_por=None, revisado_en=None, motivo_revision='')
        try:
            actualizado = actualizar_registro(registro, request.user, form.cleaned_data['version'], 'CORRECCION', cambios)
        except (ConflictoRegistro, DatabaseError) as error:
            _error(request, error)
            return redirect(_url_panel(registro.fecha))
        messages.success(request, 'Registro corregido y enviado a revisión.')
        return redirect(_url_panel(actualizado.fecha))
    return render(request, 'locomotora/editar.html', {'form': form, 'registro': registro})


@acceso_operador
@require_POST
def eliminar(request, pk):
    registro = get_object_or_404(RegistroProduccion, pk=pk, operador=request.user, estado__in=['PENDIENTE', 'OBSERVADO'])
    try:
        version = int(request.POST.get('version', ''))
    except ValueError:
        return HttpResponseBadRequest('Versión inválida.')
    try:
        actualizar_registro(registro, request.user, version, 'ANULACION', {'estado': 'ANULADO', 'cantidad_validada': None})
    except (ConflictoRegistro, DatabaseError) as error:
        _error(request, error)
    else:
        messages.success(request, 'Registro anulado; se conserva el historial.')
    return redirect(_url_panel(registro.fecha))


@acceso_revision
@require_http_methods(['GET', 'POST'])
def revisar(request, pk):
    registro = get_object_or_404(RegistroProduccion.objects.select_related('lugar', 'operador'), pk=pk, estado__in=['PENDIENTE', 'OBSERVADO'])
    if registro.operador_id == request.user.pk:
        return HttpResponseForbidden('No se permite validar la producción propia.')
    form = RevisionForm(request.POST if request.method == 'POST' else None, registro=registro)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        cambios = {'estado': datos['decision'], 'cantidad_validada': datos['cantidad_validada'] if datos['decision'] == 'VALIDADO' else None,
                   'revisado_por': request.user, 'revisado_en': timezone.now(), 'motivo_revision': datos['motivo']}
        try:
            actualizar_registro(registro, request.user, datos['version'], 'REVISION', cambios)
        except (ConflictoRegistro, DatabaseError) as error:
            _error(request, error)
        else:
            messages.success(request, 'Revisión registrada. No se generó ningún pago.')
        return redirect('locomotora:administracion')
    return render(request, 'locomotora/revisar.html', {'form': form, 'registro': registro})


@acceso_revision
@require_GET
def administracion(request):
    filtros = request.GET or {'fecha_inicio': fecha_actual(), 'fecha_fin': fecha_actual()}
    form = FiltroProduccionForm(filtros)
    registros = filtrar_produccion(form)
    pagina = Paginator(registros, 50).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    if not request.GET:
        query['fecha_inicio'] = fecha_actual().isoformat()
        query['fecha_fin'] = fecha_actual().isoformat()
    return render(request, 'locomotora/administracion.html', {'form': form, 'pagina': pagina, 'query': query.urlencode(), 'es_admin': puede_administrar(request.user), **resumen_produccion(registros)})


@acceso_revision
@require_GET
def excel(request):
    from .exportacion import exportar_produccion
    form = FiltroProduccionForm(request.GET or {'fecha_inicio': fecha_actual(), 'fecha_fin': fecha_actual()})
    if not form.is_valid():
        return HttpResponseBadRequest('Filtros inválidos.')
    return exportar_produccion(filtrar_produccion(form))


@acceso_administrador
@require_http_methods(['GET', 'POST'])
def origenes(request):
    form = LugarHabilitadoForm(request.POST if request.method == 'POST' else None, initial={'activo': True})
    if request.method == 'POST' and form.is_valid():
        try:
            form.save()
        except DatabaseError as error:
            _error(request, error)
        else:
            messages.success(request, 'Lugar existente habilitado para locomotora.')
            return redirect('locomotora:origenes')
    return render(request, 'locomotora/origenes.html', {'form': form, 'origenes': LugarHabilitado.objects.select_related('lugar').order_by('lugar__nombre')})


@acceso_administrador
@require_POST
def alternar_origen(request, pk):
    # No desactivar el lugar maestro: afectaría a las otras aplicaciones.
    origen = get_object_or_404(LugarHabilitado, pk=pk)
    LugarHabilitado.objects.filter(pk=pk, activo=origen.activo).update(activo=not origen.activo)
    return redirect('locomotora:origenes')


@login_required
@require_POST
def salir(request):
    logout(request)
    return redirect(settings.LOGIN_URL)
