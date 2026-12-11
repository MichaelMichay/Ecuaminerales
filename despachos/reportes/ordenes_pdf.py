"""Presentación de registros históricos; no emite autorizaciones de entrega."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer

AZUL = colors.HexColor('#243b80')
GRIS = colors.HexColor('#eef1f6')
NORMAL = ParagraphStyle('normal', fontName='Helvetica', fontSize=9, leading=12, spaceAfter=0)
TITULO = ParagraphStyle('titulo', parent=NORMAL, fontName='Helvetica-Bold', fontSize=13, leading=16)
BLANCO = ParagraphStyle('blanco', parent=NORMAL, fontName='Helvetica-Bold', textColor=colors.white)


def _p(valor, estilo=NORMAL):
    """Escapa texto de base de datos para que ReportLab no lo interprete como HTML."""
    return Paragraph(escape(str(valor if valor is not None else '—')), estilo)


def _pie(canvas, doc):
    """Dibuja un pie de página uniforme con numeración."""
    canvas.saveState()
    canvas.setFillColor(colors.HexColor('#555555'))
    canvas.setFont('Helvetica', 8)
    canvas.drawString(doc.leftMargin, 20, 'ECUMINERALES S.A. | Registro histórico — no autoriza entregas')
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 20, f'Página {doc.page}')
    canvas.restoreState()


def _tabla(filas, anchos, encabezado=False):
    """Crea una tabla legible con ajuste de texto y encabezado repetido."""
    tabla = Table(filas, colWidths=anchos, repeatRows=1 if encabezado else 0, hAlign='LEFT')
    comandos = [('GRID', (0,0), (-1,-1), .35, colors.HexColor('#aab2c0')),
                ('VALIGN', (0,0), (-1,-1), 'TOP'),
                ('TOPPADDING', (0,0), (-1,-1), 5),
                ('BOTTOMPADDING', (0,0), (-1,-1), 5)]
    if encabezado:
        comandos.extend([('BACKGROUND', (0,0), (-1,0), AZUL),
                         ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, GRIS])])
    tabla.setStyle(TableStyle(comandos))
    return tabla



# ============================================================
# FICHAS COMPACTAS: exclusivamente presentación histórica
# ============================================================
COMPACTO = ParagraphStyle('compacto', parent=NORMAL, fontSize=7.5, leading=9)
COMPACTO_BOLD = ParagraphStyle('compacto_bold', parent=COMPACTO, fontName='Helvetica-Bold')
COMPACTO_BLANCO = ParagraphStyle('compacto_blanco', parent=COMPACTO_BOLD, textColor=colors.white)


def _ficha_compacta(registro, ancho):
    """Presenta una orden en una sola ficha; conserva los datos existentes."""
    filas = []
    estilos = [('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#aab2c0')),
               ('VALIGN', (0, 0), (-1, -1), 'TOP'),
               ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
               ('FONTSIZE', (0, 0), (-1, -1), 7.5),
               ('LEADING', (0, 0), (-1, -1), 9),
               ('TOPPADDING', (0, 0), (-1, -1), .8),
               ('BOTTOMPADDING', (0, 0), (-1, -1), .8),
               ('LEFTPADDING', (0, 0), (-1, -1), 3),
               ('RIGHTPADDING', (0, 0), (-1, -1), 3)]

    def linea(texto, fondo=None, estilo=COMPACTO):
        """Agrega una línea de ancho completo con ajuste automático de texto."""
        i = len(filas)
        filas.append([_p(texto, estilo), '', '', ''])
        estilos.append(('SPAN', (0, i), (-1, i)))
        if fondo:
            estilos.append(('BACKGROUND', (0, i), (-1, i), fondo))

    linea(f"{registro['codigo']}  |  {registro['estado']}", AZUL, COMPACTO_BLANCO)
    linea(f"Fecha orden: {registro['fecha']}")
    linea(f"Barrenador: {registro['barrenador']}")
    linea(f"Lugar registrado: {registro['lugar']}")
    if not registro['despachos']:
        linea('Sin despacho registrado', GRIS)
    for d in registro['despachos']:
        linea(f"Historial #{d['id']} · {d['estado']} · {d['fecha']}", GRIS, COMPACTO_BOLD)
        linea(f"Responsable del registro: {d['responsable']}")
        linea('Entrega registrada: ' + ('; '.join(d['entregas']) or 'Sin confirmación'))
        if registro['estado'] == 'ANULADA' or d['estado'] == 'ANULADO':
            linea('Anulado: sin validez como comprobante de entrega.', GRIS, COMPACTO_BOLD)
        if d['detalles']:
            i = len(filas)
            filas.append([_p(t, COMPACTO_BOLD) for t in ('Tipo', 'Producto', 'Cant.', 'Unidad')])
            estilos.append(('BACKGROUND', (0, i), (-1, i), GRIS))
            for detalle in d['detalles']:
                filas.append([_p(detalle[k], COMPACTO) for k in ('tipo', 'producto', 'cantidad', 'unidad')])
        else:
            linea('Sin detalle histórico registrado.')
    if registro['estado'] == 'DESPACHADA' and any(d['entregas'] and d['estado'] != 'ANULADO' for d in registro['despachos']):
        linea('Firmas de revisión histórica (no autorizan entregas).', GRIS)
        i = len(filas)
        filas.append([_p('_________________', COMPACTO), '', _p('_________________', COMPACTO), ''])
        filas.append([_p('Quien entregó / revisión', COMPACTO), '', _p('Quien recibió / revisión', COMPACTO), ''])
        for j in (i, i + 1):
            estilos.extend([('SPAN', (0, j), (1, j)), ('SPAN', (2, j), (3, j))])
        estilos.append(('TOPPADDING', (0, i), (-1, i), 8))
    tabla = Table(filas, colWidths=[ancho*f for f in (.10, .43, .20, .27)], hAlign='LEFT')
    tabla.setStyle(TableStyle(estilos))
    return tabla


def _pares_compactos(registros, ancho, alto_util):
    """Agrupa dos fichas por fila. ReportLab pagina por filas completas."""
    separacion = 8
    ancho_ficha = (ancho - separacion) / 2
    pendientes = []

    def pareja(fichas):
        celdas = [fichas[0], '', fichas[1] if len(fichas) == 2 else '']
        fila = Table([celdas], colWidths=[ancho_ficha, separacion, ancho_ficha], hAlign='LEFT')
        fila.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
        return fila

    for registro in registros:
        ficha = _ficha_compacta(registro, ancho_ficha)
        _, alto = ficha.wrap(ancho_ficha, alto_util)
        # Para historiales largos, usar todo el ancho; no recortar registros.
        if alto > alto_util / 2:
            if pendientes:
                yield pareja(pendientes)
                pendientes = []
            yield _ficha_compacta(registro, ancho)
            yield Spacer(1, 5)
            continue
        pendientes.append(ficha)
        if len(pendientes) == 2:
            yield pareja(pendientes)
            pendientes = []
    if pendientes:
        yield pareja(pendientes)


def generar_pdf_ordenes(registros, formato='individual'):
    """Exporta el listado general o las fichas históricas compactas en A4."""
    buffer = BytesIO()
    individual = formato != 'general'
    pagina = A4 if individual else landscape(A4)
    margen = 20 if individual else 30
    doc = SimpleDocTemplate(buffer, pagesize=pagina, leftMargin=margen, rightMargin=margen,
                            topMargin=24 if individual else 30, bottomMargin=32 if individual else 36)
    ancho = doc.width - 12  # padding interior del Frame
    elementos = [_p('ECUMINERALES S.A.', TITULO),
                 _p(f'Reporte histórico de órdenes seleccionadas | Total: {len(registros)}'),
                 Spacer(1, 7)]
    if formato == 'general':
        filas = [[_p(t, BLANCO) for t in ('Código', 'Fecha orden', 'Barrenador', 'Lugar', 'Estado')]]
        for r in registros:
            filas.append([_p(r[k]) for k in ('codigo','fecha','barrenador','lugar','estado')])
        elementos.append(_tabla(filas, [ancho*f for f in (.15,.22,.25,.23,.15)], True))
    else:
        elementos.extend(_pares_compactos(registros, ancho, doc.height - 12))
    doc.build(elementos, onFirstPage=_pie, onLaterPages=_pie)
    return buffer.getvalue()
