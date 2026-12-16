"""Tarifas históricas de remuneración; no modifica pagos reconocidos."""
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from guardias.control_locomotora import UNIDADES_VAGON, es_vagon
from guardias.models import TipoActividad
from .models import TarifaVagon
from .permisos import acceso_administrador, puede_administrar


class TarifaForm(forms.ModelForm):
    class Meta:
        model = TarifaVagon
        fields = ['actividad', 'desde', 'valor', 'motivo']
        widgets = {'actividad': forms.Select(attrs={'class':'form-select'}),
                   'desde': forms.DateInput(attrs={'type':'date','class':'form-control'}),
                   'valor': forms.NumberInput(attrs={'class':'form-control','step':'0.01'}),
                   'motivo': forms.Textarea(attrs={'class':'form-control','rows':3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['actividad'].queryset = TipoActividad.objects.filter(activo=True).filter(UNIDADES_VAGON).order_by('nombre')
        self.fields['actividad'].empty_label = 'Seleccione una actividad'
        if not self.is_bound and not self.initial.get('actividad'):
            candidatas = list(self.fields['actividad'].queryset.values_list('pk', flat=True)[:2])
            if len(candidatas) == 1:
                self.initial['actividad'] = candidatas[0]


def tarifa_en_fecha(actividad, fecha, vigencias=None):
    """Devuelve (importe, origen). Sin historial, compatibilidad con catálogo actual.
    Una vez configurada una vigencia, las fechas anteriores sin cobertura se bloquean.
    """
    if actividad is None:
        return None, 'Sin actividad'
    if vigencias is None:
        vigencias = list(TarifaVagon.objects.filter(actividad=actividad).order_by('-desde'))
    for v in vigencias:
        if v.desde <= fecha:
            return v.valor, f'Vigente desde {v.desde:%d/%m/%Y}'
    if vigencias:
        return None, 'Sin tarifa configurada para la fecha'
    return (actividad.valor, 'Catálogo actual (sin vigencias)') if actividad.valor > 0 else (None, 'Tarifa no válida')


@transaction.atomic
def registrar_tarifa(actor, actividad_id, desde, valor, motivo):
    if not puede_administrar(actor):
        raise PermissionDenied('Solo el administrador puede configurar tarifas.')
    actividad = TipoActividad.objects.select_for_update().filter(pk=actividad_id, activo=True).first()
    if not actividad or not es_vagon(actividad):
        raise ValidationError('Seleccione una actividad activa por vagón.')
    motivo = motivo.strip()
    if not motivo or len(motivo)>1000 or not (2000 <= desde.year <= 2100):
        raise ValidationError('Fecha o justificación inválida.')
    ultima = TarifaVagon.objects.filter(actividad=actividad).order_by('-desde').first()
    if ultima and desde <= ultima.desde:
        raise ValidationError('La nueva vigencia debe ser posterior a la última registrada. No se reescribe el historial.')
    tarifa = TarifaVagon(actividad=actividad, desde=desde, valor=valor, motivo=motivo, creado_por=actor)
    tarifa.full_clean()
    tarifa.save(force_insert=True)
    return tarifa


@acceso_administrador
@require_http_methods(['GET','POST'])
def tarifas(request):
    form = TarifaForm(request.POST if request.method == 'POST' else None,
                      initial={'desde':timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            registrar_tarifa(request.user,d['actividad'].pk,d['desde'],d['valor'],d['motivo'])
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
        except DatabaseError:
            form.add_error(None,'No se confirmó el registro. Consulte el historial antes de reintentar.')
        else:
            messages.success(request,'Vigencia registrada. Los importes previamente reconocidos no se modificaron.')
            return redirect('locomotora:tarifas')
    return render(request,'locomotora/tarifas.html',{'form':form,'tarifas':TarifaVagon.objects.select_related('actividad','creado_por').order_by('actividad__nombre','-desde')})
