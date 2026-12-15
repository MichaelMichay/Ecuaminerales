"""Preliquidación informativa. No crea ni modifica actividades o liquidaciones."""
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from guardias.models import LiquidacionMensual, RegistroActividad, TipoActividad
from .models import RegistroProduccion, TarifaVagon
from .tarifas import tarifa_en_fecha
from .permisos import acceso_revision, puede_administrar


class FiltroEconomiaForm(forms.Form):
    mes = forms.IntegerField(min_value=1, max_value=12, widget=forms.NumberInput(attrs={'class': 'form-control'}))
    anio = forms.IntegerField(label='Año', min_value=2000, max_value=9998, widget=forms.NumberInput(attrs={'class': 'form-control'}))
    actividad = forms.ModelChoiceField(
        queryset=TipoActividad.objects.none(), required=False,
        label='Actividad con tarifa por vagón',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['actividad'].queryset = TipoActividad.objects.filter(activo=True).filter(
            Q(unidad__iexact='VAGON') | Q(unidad__iexact='VAGÓN') |
            Q(unidad__iexact='VAGONES')
        ).order_by('nombre')


def estimar(cantidad, tarifa):
    return (Decimal(cantidad) * tarifa).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


@acceso_revision
@require_GET
def preliquidacion(request):
    hoy = timezone.localdate()
    form = FiltroEconomiaForm(request.GET or {'mes': hoy.month, 'anio': hoy.year})
    contexto = {'form': form, 'filas': [], 'total_validado': 0, 'total_estimado': None,
                'mes_cerrado': False, 'tarifa': None, 'actividad': None, 'es_admin': puede_administrar(request.user)}
    if not form.is_valid():
        return render(request, 'locomotora/preliquidacion.html', contexto)
    mes, anio, actividad = (form.cleaned_data[k] for k in ('mes', 'anio', 'actividad'))
    produccion = RegistroProduccion.objects.filter(fecha__year=anio, fecha__month=mes).exclude(estado='ANULADO')
    resumen = produccion.order_by().values('operador_id', 'operador__first_name', 'operador__last_name', 'operador__username').annotate(
        registrados=Sum('cantidad'),
        validados=Sum('cantidad_validada', filter=Q(estado='VALIDADO')),
        pendientes=Count('pk', filter=Q(estado__in=['PENDIENTE', 'OBSERVADO'])),
    ).order_by('operador__last_name', 'operador__first_name', 'operador_id')
    liquidaciones = LiquidacionMensual.objects.filter(mes=mes, anio=anio)
    estados = dict(liquidaciones.values_list('usuario_id', 'estado'))
    cerrada = liquidaciones.filter(estado='CERRADA').exists()
    tarifa = actividad.valor if actividad is not None and actividad.valor > 0 else None
    vigencias = list(TarifaVagon.objects.filter(actividad=actividad).order_by('-desde')) if actividad else []
    importes = {}
    sin_tarifa = {}
    for p in produccion.filter(estado='VALIDADO').select_related('actividad_economica'):
        vinculo = getattr(p, 'actividad_economica', None)
        if vinculo and vinculo.estado == 'CONFIRMADA':
            importe = vinculo.valor_total
        elif not p.cantidad_validada:
            importe = Decimal('0.00')
        else:
            valor, _ = tarifa_en_fecha(actividad, p.fecha, vigencias)
            importe = estimar(p.cantidad_validada, valor) if valor is not None else None
        if importe is None:
            sin_tarifa[p.operador_id] = sin_tarifa.get(p.operador_id, 0) + 1
        else:
            importes[p.operador_id] = importes.get(p.operador_id, Decimal('0.00')) + importe
    existentes = {}
    if actividad is not None:
        existentes = {r['usuario_id']: r for r in RegistroActividad.objects.filter(
            fecha__year=anio, fecha__month=mes, tipo_actividad=actividad,
        ).exclude(estado='ANULADA').order_by().values('usuario_id').annotate(
            registros=Count('pk'), confirmado=Sum('valor_total', filter=Q(estado='CONFIRMADA')),
        )}
    filas = []
    for r in resumen:
        uid = r['operador_id']
        validados = r['validados'] or 0
        previo = existentes.get(uid, {})
        nombre = ' '.join(filter(None, (r['operador__last_name'], r['operador__first_name']))) or r['operador__username']
        filas.append({'nombre': nombre, 'registrados': r['registrados'], 'validados': validados,
                      'pendientes': r['pendientes'], 'estimado': importes.get(uid, Decimal('0.00')) if actividad is not None and not sin_tarifa.get(uid) else None,
                      'sin_tarifa': sin_tarifa.get(uid, 0),
                      'existentes': previo.get('registros', 0), 'confirmado': previo.get('confirmado') or Decimal('0.00'),
                      'liquidacion': estados.get(uid, 'SIN GENERAR')})
    contexto.update(filas=filas, total_validado=sum(r['validados'] for r in filas),
                    total_estimado=sum((r['estimado'] for r in filas), Decimal('0.00')) if actividad is not None and not sin_tarifa else None,
                    sin_tarifa=sum(sin_tarifa.values()), usa_vigencias=bool(vigencias),
                    mes_cerrado=cerrada, tarifa=tarifa, actividad=actividad)
    return render(request, 'locomotora/preliquidacion.html', contexto)
