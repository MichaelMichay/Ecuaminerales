"""Historial y reportes SOLO LECTURA para Despacho Rapido de ECUAMINERALES."""
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET

from usuarios.decorators import rol_requerido
from .models import DespachoRapido


def _fecha(valor, predeterminada):
    try:
        return date.fromisoformat(valor) if valor else predeterminada
    except (TypeError, ValueError):
        return predeterminada


def _rango(request, modo='historial'):
    hoy = timezone.localdate()
    periodo = request.GET.get('periodo', 'mes')
    if periodo not in ('dia', 'semana', 'mes', 'personalizado'):
        periodo = 'mes'
    if periodo == 'dia':
        inicio = fin = _fecha(request.GET.get('fecha'), hoy)
    elif periodo == 'semana':
        referencia = _fecha(request.GET.get('fecha'), hoy)
        inicio = referencia - timedelta(days=referencia.weekday())
        fin = inicio + timedelta(days=6)
    elif periodo == 'personalizado':
        inicio = _fecha(request.GET.get('desde'), hoy.replace(day=1))
        fin = _fecha(request.GET.get('hasta'), hoy)
    else:
        referencia = _fecha(request.GET.get('fecha'), hoy)
        inicio = referencia.replace(day=1)
        siguiente = (inicio.replace(year=inicio.year + 1, month=1) if inicio.month == 12
                     else inicio.replace(month=inicio.month + 1))
        fin = siguiente - timedelta(days=1)
    if inicio > fin:
        inicio, fin = fin, inicio
    # Rango por fecha local, inclusivo, para DateTimeField con USE_TZ.
    return periodo, inicio, fin


def _despachos(request):
    periodo, inicio, fin = _rango(request)
    qs = (DespachoRapido.objects.select_related('bodeguero', 'lugar')
          .filter(fecha_despacho__date__gte=inicio, fecha_despacho__date__lte=fin))
    codigo = request.GET.get('codigo', '').strip()[:40]
    estado = request.GET.get('estado', '').strip()
    if codigo:
        qs = qs.filter(codigo__icontains=codigo)
    if estado in ('CONFIRMADO', 'ANULADO'):
        qs = qs.filter(estado=estado)
    return qs, dict(periodo=periodo, inicio=inicio, fin=fin, codigo=codigo, estado=estado)


@login_required
@rol_requerido(['Bodeguero', 'Administrador'])
@require_GET
def historial_despachos_rapidos(request):
    qs, filtros = _despachos(request)
    resumen = qs.aggregate(total=Sum('total_referencial'), cantidad=Count('pk'))
    pagina = Paginator(qs.order_by('-fecha_despacho', '-pk'), 25).get_page(request.GET.get('page'))
    return render(request, 'despacho_rapido/historial.html', {
        'pagina': pagina, 'resumen': resumen, **filtros,
    })


@login_required
@rol_requerido(['Bodeguero', 'Administrador'])
@require_GET
def detalle_despacho_rapido(request, pk):
    despacho = get_object_or_404(
        DespachoRapido.objects.select_related('bodeguero', 'lugar')
        .prefetch_related('detalles__insumo', 'detalles__lote'),
        pk=pk,
    )
    return render(request, 'despacho_rapido/detalle.html', {'despacho': despacho})


@login_required
@rol_requerido(['Bodeguero', 'Administrador'])
@require_GET
def reportes_despachos_rapidos(request):
    qs, filtros = _despachos(request)
    resumen = qs.aggregate(
        cantidad=Count('pk'), subtotal=Sum('subtotal_referencial'),
        iva=Sum('iva_valor'), total=Sum('total_referencial'),
    )
    por_lugar = (qs.values('lugar__nombre')
                 .annotate(cantidad=Count('pk'), total=Sum('total_referencial'))
                 .order_by('lugar__nombre'))
    return render(request, 'despacho_rapido/reportes.html', {
        'resumen': resumen, 'por_lugar': por_lugar,
        'despachos': qs.order_by('-fecha_despacho', '-pk')[:200],
        'limite_vista': qs.count() > 200,
        **filtros,
    })


@login_required
@rol_requerido(['Bodeguero', 'Administrador'])
@require_GET
def reporte_despachos_rapidos_pdf(request):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    qs, filtros = _despachos(request)
    resumen = qs.aggregate(
        cantidad=Count('pk'), subtotal=Sum('subtotal_referencial'),
        iva=Sum('iva_valor'), total=Sum('total_referencial'),
    )
    buffer = BytesIO()
    pdf = SimpleDocTemplate(buffer, pagesize=landscape(A4),
                            leftMargin=12*mm, rightMargin=12*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    celda = ParagraphStyle('DRCelda', parent=styles['Normal'], fontSize=8, leading=10)
    titulo = f"ECUAMINERALES - DESPACHOS RÁPIDOS ({filtros['inicio']:%d/%m/%Y} al {filtros['fin']:%d/%m/%Y})"
    elementos = [Paragraph(escape(titulo), styles['Heading2']), Spacer(1, 5*mm)]
    filas = [['Fecha', 'Código', 'Bodeguero', 'Lugar', 'Estado', 'Subtotal', 'IVA', 'Total']]
    for d in qs.order_by('fecha_despacho', 'pk').iterator():
        filas.append([
            timezone.localtime(d.fecha_despacho).strftime('%d/%m/%Y %H:%M'),
            d.codigo,
            Paragraph(escape(d.bodeguero.get_full_name() or d.bodeguero.username), celda),
            Paragraph(escape(str(d.lugar)), celda),
            d.get_estado_display(),
            f'${d.subtotal_referencial:,.2f}',
            f'${d.iva_valor:,.2f}',
            f'${d.total_referencial:,.2f}',
        ])
    tabla = Table(filas, colWidths=[32*mm, 36*mm, 48*mm, 44*mm, 23*mm, 29*mm, 27*mm, 30*mm], repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#203B67')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 8),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('GRID', (0,0), (-1,-1), 0.35, colors.lightgrey),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ('ALIGN', (5,1), (-1,-1), 'RIGHT'),
    ]))
    elementos += [tabla, Spacer(1, 6*mm), Paragraph(
        f"Despachos: {resumen['cantidad'] or 0} | "
        f"Subtotal: ${(resumen['subtotal'] or Decimal('0')):,.2f} | "
        f"IVA: ${(resumen['iva'] or Decimal('0')):,.2f} | "
        f"Total histórico: ${(resumen['total'] or Decimal('0')):,.2f}",
        styles['Normal'])]
    elementos.append(Spacer(1, 3*mm))
    elementos.append(Paragraph('Incluye los estados seleccionados en el filtro. Los importes corresponden a valores históricos.', styles['Normal']))
    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 8)
        canvas.drawRightString(285*mm, 8*mm, f'Página {doc.page}')
        canvas.restoreState()
    pdf.build(elementos, onFirstPage=pie, onLaterPages=pie)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="despachos_rapidos_{filtros["inicio"]}_{filtros["fin"]}.pdf"'
    return response
