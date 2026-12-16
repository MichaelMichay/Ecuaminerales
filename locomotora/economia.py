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
        label='Actividad por vagón', empty_label='Seleccione una actividad',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['actividad'].queryset = TipoActividad.objects.filter(activo=True).filter(
            Q(unidad__iexact='VAGON') | Q(unidad__iexact='VAGÓN') |
            Q(unidad__iexact='VAGONES')
        ).order_by('nombre')


def filtro_consulta(parametros, hoy):
    """Autoselección solo para consultas; nunca completa un POST económico."""
    datos = parametros.copy()
    datos.setdefault('mes', hoy.month)
    datos.setdefault('anio', hoy.year)
    if not datos.get('actividad'):
        candidatas = list(FiltroEconomiaForm().fields['actividad'].queryset.values_list('pk', flat=True)[:2])
        if len(candidatas) == 1:
            datos['actividad'] = str(candidatas[0])
    return FiltroEconomiaForm(datos)


def actividad_unica(form):
    return form.fields['actividad'].queryset.count() == 1


def estimar(cantidad, tarifa):
    return (Decimal(cantidad) * tarifa).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


@acceso_revision
@require_GET
def preliquidacion(request):
    hoy = timezone.localdate()
    form = filtro_consulta(request.GET, hoy)
    contexto = {'form': form, 'filas': [], 'total_validado': 0, 'total_estimado': None,
                'mes_cerrado': False, 'tarifa': None, 'actividad': None, 'actividad_unica': actividad_unica(form), 'es_admin': puede_administrar(request.user)}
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
    reconocidos = {}
    for p in produccion.filter(estado='VALIDADO').select_related('actividad_economica'):
        vinculo = getattr(p, 'actividad_economica', None)
        if vinculo and vinculo.estado == 'CONFIRMADA':
            importe = vinculo.valor_total
            reconocidos[p.operador_id] = reconocidos.get(p.operador_id, Decimal('0.00')) + importe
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
    # Las actividades manuales son alertas de conciliación; no son ingresos
    # vinculados y no se descuentan automáticamente de la estimación.
    # Incluir también actividades por vagón inactivas para detectar antecedentes.
    tipos_vagon = TipoActividad.objects.filter(Q(unidad__iexact='VAGON') | Q(unidad__iexact='VAGÓN') | Q(unidad__iexact='VAGONES'))
    actividades_manuales = RegistroActividad.objects.filter(
        fecha__year=anio, fecha__month=mes, tipo_actividad__in=tipos_vagon,
        produccion_locomotora__isnull=True,
    ).exclude(estado='ANULADA')
    manuales = dict(actividades_manuales.order_by().values('usuario_id').annotate(
        n=Count('pk')).values_list('usuario_id', 'n'))
    # Un antecedente de otro día no impide incorporar trabajo nuevo.
    # Una coincidencia el mismo día sí requiere revisar antes de reconocer.
    fechas_por_revisar = set(produccion.filter(
        estado='VALIDADO', cantidad_validada__gt=0,
        actividad_economica__isnull=True,
    ).values_list('operador_id', 'fecha'))
    conflictos_manuales = {}
    for uid, fecha, n in actividades_manuales.order_by().values(
        'usuario_id', 'fecha'
    ).annotate(n=Count('pk')).values_list('usuario_id', 'fecha', 'n'):
        if (uid, fecha) in fechas_por_revisar:
            conflictos_manuales[uid] = conflictos_manuales.get(uid, 0) + n
    filas = []
    for r in resumen:
        uid = r['operador_id']
        validados = r['validados'] or 0
        previo = existentes.get(uid, {})
        nombre = ' '.join(filter(None, (r['operador__last_name'], r['operador__first_name']))) or r['operador__username']
        filas.append({'nombre': nombre, 'registrados': r['registrados'], 'validados': validados,
                      'pendientes': r['pendientes'], 'estimado': importes.get(uid, Decimal('0.00')) if actividad is not None and not sin_tarifa.get(uid) else None,
                      'sin_tarifa': sin_tarifa.get(uid, 0),
                      'reconocido': reconocidos.get(uid, Decimal('0.00')),
                      'manuales': manuales.get(uid, 0),
                      'manuales_conflicto': conflictos_manuales.get(uid, 0),
                      'manuales_otros': manuales.get(uid, 0) - conflictos_manuales.get(uid, 0),
                      'existentes': previo.get('registros', 0), 'confirmado': previo.get('confirmado') or Decimal('0.00'),
                      'liquidacion': estados.get(uid, 'SIN GENERAR')})
    contexto.update(filas=filas, total_validado=sum(r['validados'] for r in filas),
                    total_estimado=sum((r['estimado'] for r in filas), Decimal('0.00')) if actividad is not None and not sin_tarifa else None,
                    sin_tarifa=sum(sin_tarifa.values()), usa_vigencias=bool(vigencias),
                    total_reconocido=sum(reconocidos.values(), Decimal('0.00')),
                    periodo_liquidado=liquidaciones.exists(),
                    mes_cerrado=cerrada, tarifa=tarifa, actividad=actividad)
    return render(request, 'locomotora/preliquidacion.html', contexto)
