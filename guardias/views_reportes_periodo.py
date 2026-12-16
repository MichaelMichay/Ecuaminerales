"""Adaptador de solo lectura para las exportaciones de revisión y cierre."""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.http import require_GET
from django.utils import timezone
from .models import RegistroActividad, TipoActividad, ReclamoActividad
from .views import responsable, liquidaciones_cerradas
from .control_locomotora import produccion_sin_conciliar
from .reportes_periodo import limites, construir_reporte, exportar_excel, exportar_pdf


@responsable
@require_GET
def exportar_revision_periodo(request):
    hoy = timezone.localdate()
    try:
        mes = int(request.GET.get('mes', hoy.month))
        anio = int(request.GET.get('anio', hoy.year))
        if not (1 <= mes <= 12 and 2000 <= anio <= 2100):
            raise ValueError
    except (TypeError, ValueError):
        return HttpResponseBadRequest('Mes o año no válido.')
    seleccion = request.GET.get('periodo', 'mes')
    formato = request.GET.get('formato', 'xlsx')
    cierre = request.GET.get('cierre', '0')
    if formato not in ('xlsx', 'pdf') or cierre not in ('0', '1') or (cierre == '1' and seleccion != 'mes'):
        return HttpResponseBadRequest('Formato, período o cierre no válido.')
    try:
        inicio, fin = limites(anio, mes, seleccion)
        with transaction.atomic():
            catalogo = list(TipoActividad.objects.filter(activo=True).values('id','nombre','unidad'))
            registros = list(RegistroActividad.objects.filter(fecha__range=(inicio,fin)).values(
                'id','usuario_id','usuario__first_name','usuario__last_name','usuario__username',
                'fecha','tipo_actividad_id','tipo_actividad__nombre','tipo_actividad__unidad',
                'lugar__nombre','cantidad','valor_unitario','valor_total','estado','observacion',
            ).order_by('usuario__last_name','usuario__first_name','usuario_id','fecha','id'))
            liquidaciones = None
            if cierre == '1':
                if produccion_sin_conciliar(mes, anio):
                    raise PermissionDenied('Hay producción de locomotora sin conciliar.')
                if ReclamoActividad.objects.filter(mes=mes,anio=anio,estado='ABIERTO').exists():
                    raise PermissionDenied('Existen reclamos abiertos en el período.')
                liquidaciones = list(liquidaciones_cerradas(mes, anio).values(
                    'usuario_id','usuario__first_name','usuario__last_name','usuario__username',
                    'estado','total_actividades','total_generado',
                ))
            reporte = construir_reporte(anio,mes,seleccion,registros,catalogo,liquidaciones)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    contenido = exportar_excel(reporte) if formato == 'xlsx' else exportar_pdf(reporte)
    tipo = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if formato == 'xlsx' else 'application/pdf'
    etiqueta = 'cierre' if cierre == '1' else 'revision'
    respuesta = HttpResponse(contenido, content_type=tipo)
    respuesta['Content-Disposition'] = f'attachment; filename="ECUMINERALES_{etiqueta}_{anio}_{mes:02d}_{seleccion}.{formato}"'
    respuesta['Cache-Control'] = 'private, no-store'
    return respuesta
