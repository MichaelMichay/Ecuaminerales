"""Vista protegida de selección y exportación de registros históricos."""
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import never_cache
from usuarios.decorators import rol_requerido

from .consultas import FiltrosOrdenes, consultar_ordenes, preparar_registros
from .ordenes_pdf import generar_pdf_ordenes

LIMITE_ORDENES = 250


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
@require_http_methods(['GET', 'POST'])
@never_cache
def reporte_ordenes_personalizado(request):
    """Muestra resultados y exporta únicamente órdenes elegidas dentro del filtro."""
    parametros = request.GET.copy()
    if not parametros.get('tipo_fecha'):
        parametros['tipo_fecha'] = 'orden'
    formulario = FiltrosOrdenes(parametros)
    registros = []
    aviso = ''
    if formulario.is_valid():
        ordenes = consultar_ordenes(formulario.cleaned_data)
        # Consultar un registro extra para detectar resultados truncados.
        elegibles = list(ordenes[:LIMITE_ORDENES + 1])
        excedido = len(elegibles) > LIMITE_ORDENES
        if excedido:
            aviso = f'Hay más de {LIMITE_ORDENES} resultados. Reduce el intervalo o combina filtros antes de exportar.'
        else:
            registros = preparar_registros(elegibles)
        if request.method == 'POST':
            if excedido:
                return HttpResponseBadRequest(aviso)
            permitidos = {str(r['id']): r for r in registros}
            seleccion = set(request.POST.getlist('ordenes'))
            formato = request.POST.get('formato')
            if not seleccion or not seleccion.issubset(permitidos):
                return HttpResponseBadRequest('Selecciona órdenes válidas dentro de los resultados actuales.')
            if formato not in ('general', 'individual'):
                return HttpResponseBadRequest('Formato no válido.')
            elegidos = [r for r in registros if str(r['id']) in seleccion]
            respuesta = HttpResponse(generar_pdf_ordenes(elegidos, formato), content_type='application/pdf')
            respuesta['Content-Disposition'] = f'attachment; filename="ordenes_historicas_{formato}.pdf"'
            return respuesta
    elif request.method == 'POST':
        return HttpResponseBadRequest('Los filtros no son válidos.')
    return render(request, 'despachos/reporte_ordenes.html', {
        'formulario': formulario, 'registros': registros, 'aviso': aviso,
    })
