"""Corrección administrativa de remuneraciones antes de liquidar el período."""
from decimal import Decimal
import json

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from guardias.models import HistorialActividad, LiquidacionMensual, RegistroActividad
from guardias.views import conflictos_asistencia
from .economia import estimar
from .models import HistorialProduccion, RegistroProduccion
from .permisos import acceso_administrador, puede_administrar
from .servicios import fotografia


class ErrorAjuste(Exception):
    pass


class AjusteForm(forms.Form):
    cantidad = forms.IntegerField(label='Nueva cantidad validada', min_value=1,
        max_value=99999999, widget=forms.NumberInput(attrs={'class': 'form-control'}))
    motivo = forms.CharField(label='Motivo documentado', max_length=1000,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


def foto_economica(produccion, actividad):
    return {**fotografia(produccion), 'actividad_id': actividad.pk,
            'cantidad_economica': str(actividad.cantidad),
            'tarifa': str(actividad.valor_unitario), 'importe': str(actividad.valor_total)}


def periodo_bloqueado(fecha):
    return LiquidacionMensual.objects.filter(mes=fecha.month, anio=fecha.year).exists()


@transaction.atomic
def corregir(actor, pk, cantidad, motivo, version):
    if not puede_administrar(actor):
        raise PermissionDenied('Solo el administrador puede autorizar correcciones.')
    motivo = motivo.strip()
    if not motivo or len(motivo) > 1000 or type(cantidad) is not int or not 1 <= cantidad <= 99999999:
        raise ErrorAjuste('Cantidad positiva y motivo documentado son obligatorios.')
    p = RegistroProduccion.objects.select_for_update().filter(pk=pk).first()
    if not p or p.estado != 'VALIDADO' or p.version != version:
        raise ErrorAjuste('Registro no disponible o desactualizado. Vuelva a consultar.')
    if p.operador_id == actor.pk or p.fecha > timezone.localdate():
        raise ErrorAjuste('No se permite corregir remuneración propia o futura.')
    if periodo_bloqueado(p.fecha):
        raise ErrorAjuste('El período tiene liquidaciones. Requiere un ajuste formal separado.')
    a = RegistroActividad.objects.select_for_update().filter(produccion_locomotora=p).first()
    if not a or a.estado != 'CONFIRMADA' or a.usuario_id != p.operador_id or a.lugar_id != p.lugar_id or a.fecha != p.fecha:
        raise ErrorAjuste('El vínculo económico no es consistente. Requiere conciliación.')
    if a.cantidad != p.cantidad_validada or a.valor_unitario <= 0 or a.valor_total != estimar(a.cantidad, a.valor_unitario):
        raise ErrorAjuste('El importe existente requiere conciliación previa.')
    if cantidad == p.cantidad_validada:
        raise ErrorAjuste('No hay diferencias para corregir.')
    if conflictos_asistencia([p.operador_id], p.fecha, a.tipo_actividad, a.pk):
        raise ErrorAjuste('Existe una actividad de asistencia incompatible.')
    anterior = foto_economica(p, a)
    importe_anterior = a.valor_total
    a.cantidad = Decimal(cantidad)
    a.valor_total = estimar(cantidad, a.valor_unitario)
    a.full_clean()
    # CAS de la versión: evita repetir una corrección desde una pestaña antigua.
    if RegistroProduccion.objects.filter(pk=p.pk, version=version, estado='VALIDADO').update(
        cantidad_validada=cantidad, version=F('version')+1, actualizado_en=timezone.now()) != 1:
        raise ErrorAjuste('El registro cambió durante la operación.')
    a.save(update_fields=['cantidad', 'valor_total'])
    p.refresh_from_db()
    posterior = foto_economica(p, a)
    diferencia = a.valor_total - importe_anterior
    posterior.update(motivo_ajuste=motivo, diferencia=str(diferencia))
    HistorialProduccion.objects.create(registro=p, actor=actor, accion='AJUSTE ECONOMICO', anterior=anterior, posterior=posterior)
    HistorialActividad.objects.create(registro=a, actor=actor, accion='AJUSTE ECONOMICO',
        detalle=json.dumps({'motivo': motivo, 'anterior': anterior, 'posterior': posterior}, ensure_ascii=False))
    return diferencia


@acceso_administrador
@require_http_methods(['GET', 'POST'])
def ajuste(request, pk):
    p = get_object_or_404(RegistroProduccion.objects.select_related('operador', 'lugar'), pk=pk)
    a = get_object_or_404(RegistroActividad, produccion_locomotora=p)
    bloqueado = periodo_bloqueado(p.fecha) or p.estado != 'VALIDADO' or a.estado != 'CONFIRMADA' or p.operador_id == request.user.pk
    form = AjusteForm(request.POST if request.method == 'POST' else None,
        initial={'cantidad': p.cantidad_validada, 'version': p.version})
    if request.method == 'POST' and form.is_valid():
        try:
            diferencia = corregir(request.user, p.pk, **form.cleaned_data)
        except (ErrorAjuste, ValidationError) as error:
            form.add_error(None, str(error))
        except DatabaseError:
            form.add_error(None, 'No se confirmó el cambio. Consulte el historial antes de reintentar.')
        else:
            messages.success(request, f'Ajuste autorizado: USD {diferencia:.2f}. No se ejecutó ningún pago.')
            return redirect(reverse('locomotora:ajuste', args=[p.pk]))
    return render(request, 'locomotora/ajuste.html', {'p':p, 'a':a, 'form':form, 'bloqueado':bloqueado,
        'historial':p.historial.filter(accion='AJUSTE ECONOMICO').select_related('actor')})
