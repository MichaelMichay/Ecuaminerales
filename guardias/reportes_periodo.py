"""Exportación de revisión de guardias. Sin escrituras ni tarifas fijas.

El adaptador Django vive en views_reportes_periodo.py. Este módulo es puro
para poder probar agregación, conciliación y exportación sin la base real.
"""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from unicodedata import normalize

CERO = Decimal('0.00')
PALETA = {
    'CUNA AYUDANTE': ('CA', 'FDE2B8'),
    'CUNA BARRENADOR': ('CB', 'FFCF9D'),
    'DIARIO': ('D', 'DCEBFA'),
    'FALTA': ('F', 'F8D4D4'),
    'GUARDIA': ('G', 'E8DDF8'),
    'MENSUALIZADO': ('M', 'D9EEDB'),
    'VAGON': ('V', 'D4E9E9'),
}
AZUL = '223A60'
MIXTO = 'F8DDE5'
PENDIENTE = 'FFF0AD'
RECHAZADO = 'E5E7EB'
NOTA = ('Importes de actividades registrados en ECUMINERALES. No equivalen necesariamente '
        'a remuneración neta ni incluyen conceptos de nómina no registrados. '
        'MENSUALIZADO: la tarifa de actividad no sustituye al sueldo contractual.')
ESTADO_COD = {'PENDIENTE': 'P', 'IMPUGNADA': 'I', 'RECHAZADA': 'R', 'ANULADA': 'A'}


def normalizar(nombre):
    return ''.join(c for c in normalize('NFD', nombre.upper()) if not '\u0300' <= c <= '\u036f').strip()


def limites(anio, mes, periodo):
    ultimo = monthrange(anio, mes)[1]
    if periodo not in ('1', '2', 'mes'):
        raise ValueError('Período no válido.')
    return date(anio, mes, 16 if periodo == '2' else 1), date(anio, mes, 15 if periodo == '1' else ultimo)


def cantidad_texto(valor):
    s = format(valor, 'f')
    return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.', ',')


def dinero(valor):
    return f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def persona(registro):
    nombre = ' '.join(' '.join(filter(None, (registro.get('usuario__last_name'), registro.get('usuario__first_name')))).split())
    return (nombre or registro.get('usuario__username') or str(registro['usuario_id'])).upper()


def clave_persona(registro):
    def clave(texto):
        texto = (texto or '').strip().upper()
        return (not texto, normalizar(texto.replace('Ñ', 'N~')))
    return (clave(registro.get('usuario__last_name')),
            clave(registro.get('usuario__first_name')), registro['usuario_id'])


def construir_reporte(anio, mes, periodo, registros, catalogo=(), liquidaciones=None):
    """Recibe diccionarios de values() y, opcionalmente, liquidaciones cerradas.

    El importe oficial proviene de las liquidaciones, no de las tarifas actuales.
    Si no coincide con los registros históricos confirmados se impide el informe.
    """
    inicio, fin = limites(anio, mes, periodo)
    oficial = liquidaciones is not None
    if oficial and periodo != 'mes':
        raise ValueError('El cierre oficial corresponde al mes completo.')
    catalogo = {a['id']: {'nombre': a['nombre'], 'unidad': a['unidad']} for a in catalogo}
    filas = {}
    detalle = []

    def trabajador(r):
        uid = r['usuario_id']
        if uid not in filas:
            filas[uid] = {'id': uid, 'nombre': persona(r), 'orden': clave_persona(r), 'cantidades': defaultdict(lambda: CERO),
                          'importes': defaultdict(lambda: CERO), 'dias': defaultdict(list),
                          'q1': CERO, 'q2': CERO, 'confirmado': CERO, 'oficial': None,
                          'estados': defaultdict(int)}
        return filas[uid]

    for r in registros:
        if not inicio <= r['fecha'] <= fin:
            raise ValueError('Registro fuera del período.')
        if r['estado'] not in ('CONFIRMADA', *ESTADO_COD):
            raise ValueError('Estado de actividad desconocido.')
        aid = r['tipo_actividad_id']
        catalogo.setdefault(aid, {'nombre': r['tipo_actividad__nombre'], 'unidad': r['tipo_actividad__unidad']})
        detalle.append(r)
        # Una anulación no aparece como actividad vigente ni suma; se conserva
        # su fila histórica en Registros para auditoría.
        if r['estado'] == 'ANULADA':
            continue
        f = trabajador(r)
        f['dias'][r['fecha'].day].append(r)
        f['estados'][r['estado']] += 1
        if r['estado'] == 'CONFIRMADA':
            f['cantidades'][aid] += r['cantidad']
            f['importes'][aid] += r['valor_total']
            f['confirmado'] += r['valor_total']
            f['q1' if r['fecha'].day <= 15 else 'q2'] += r['valor_total']

    if oficial:
        cerradas = set()
        for l in liquidaciones:
            uid = l['usuario_id']
            if l['estado'] != 'CERRADA' or uid in cerradas:
                raise ValueError('Liquidaciones incompletas, duplicadas o no cerradas.')
            cerradas.add(uid)
            f = trabajador(l)
            if f['confirmado'] != l['total_generado'] or f['estados']['CONFIRMADA'] != l['total_actividades']:
                raise ValueError(f'Diferencia entre liquidación y actividades del trabajador ID {uid}. Revisar antes de exportar.')
            f['oficial'] = l['total_generado']
        if not cerradas:
            raise ValueError('No hay liquidaciones cerradas.')
        for f in filas.values():
            if f['estados']['PENDIENTE'] or f['estados']['IMPUGNADA']:
                raise ValueError('Existen actividades pendientes o impugnadas en el cierre.')
            if f['estados']['CONFIRMADA'] and f['id'] not in cerradas:
                raise ValueError(f'No existe liquidación cerrada para el trabajador ID {f["id"]}.')
        # Los rechazados sin liquidación quedan visibles en detalle, no en el total de nómina.
        filas = {uid: f for uid, f in filas.items() if uid in cerradas}

    # Los códigos se asignan por nombre, no por tarifa ni ID. Las actividades nuevas
    # se incorporan automáticamente y conservan su propia columna y unidad en Excel.
    orden = {nombre: i for i, nombre in enumerate(PALETA)}
    ids = sorted(catalogo, key=lambda a: (orden.get(normalizar(catalogo[a]['nombre']), 100), normalizar(catalogo[a]['nombre']), a))
    actividades = []
    usados = set()
    for i, aid in enumerate(ids, 1):
        a = catalogo[aid]
        codigo, color = PALETA.get(normalizar(a['nombre']), (f'A{i}', 'E2E8F0'))
        if codigo in usados:
            codigo = f'A{i}'
        usados.add(codigo)
        actividades.append(dict(a, id=aid, codigo=codigo, color=color))
    filas = sorted(filas.values(), key=lambda f: f['orden'])
    return {'inicio': inicio, 'fin': fin, 'periodo': periodo, 'oficial': oficial,
            'actividades': actividades, 'filas': filas, 'detalle': detalle,
            'total': sum((f['oficial'] if oficial else f['confirmado'] for f in filas), CERO),
            'titulo': 'CIERRE MENSUAL' if oficial else 'REVISIÓN MENSUAL' if periodo == 'mes' else f'REVISIÓN {periodo}.ª QUINCENA'}


def texto_dia(registros, mapa):
    if not registros:
        return '', 'FFFFFF'
    grupos = defaultdict(lambda: CERO)
    for r in registros:
        if r['estado'] == 'ANULADA':
            continue
        grupos[(r['tipo_actividad_id'], r['estado'])] += r['cantidad']
    if not grupos:
        return '', 'FFFFFF'
    partes = []
    for (aid, estado), cantidad in sorted(grupos.items(), key=lambda x: (mapa[x[0][0]]['codigo'], x[0][1])):
        prefijo = ESTADO_COD.get(estado, '')
        partes.append(f'{mapa[aid]["codigo"]} {cantidad_texto(cantidad)}' + (f' [{prefijo}]' if prefijo else ''))
    estados = {estado for _, estado in grupos}
    color = PENDIENTE if estados & {'PENDIENTE', 'IMPUGNADA'} else RECHAZADO if estados == {'RECHAZADA'} else MIXTO if len(grupos) > 1 else mapa[next(iter(grupos))[0]]['color']
    return ' / '.join(partes), color


def exportar_excel(reporte):
    """XLSX de lectura, con las vistas aprobadas y detalle auditable."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins

    wb = Workbook()
    wb.remove(wb.active)
    acts, filas = reporte['actividades'], reporte['filas']
    mapa = {a['id']: a for a in acts}
    mensual = reporte['periodo'] == 'mes'
    moneda = '"$"#,##0.00;[Red]("$"#,##0.00);"$"0.00'
    etiqueta = 'CIERRE MENSUAL' if reporte['oficial'] else 'REVISIÓN PRELIMINAR'
    rango = f'{reporte["inicio"]:%d/%m/%Y} al {reporte["fin"]:%d/%m/%Y}'
    verde = 'D9EEDB'

    def escribir(ws, r, valores, colores=None, cabecera=False, dinero_cols=(), total=False):
        for i, v in enumerate(valores, 1):
            c = ws.cell(r, i, v)
            if isinstance(v, str):
                c.data_type = 's'
            fondo = (colores or {}).get(i)
            oscuro = (cabecera or total) and not fondo
            c.fill = PatternFill('solid', fgColor=fondo or (AZUL if oscuro else 'EEF2F7' if r % 2 == 0 else 'FFFFFF'))
            c.font = Font(name='Calibri', size=10, bold=cabecera or total or fondo == verde and i in dinero_cols, color='FFFFFF' if oscuro else '17643C' if fondo == verde and i in dinero_cols else AZUL)
            c.alignment = Alignment(vertical='center', horizontal='left' if i == 2 else 'right' if i in dinero_cols else 'center', wrap_text=True)
            if i in dinero_cols: c.number_format = moneda
            elif isinstance(v, Decimal): c.number_format = '0.##'
        ws.row_dimensions[r].height = 24 if cabecera else 21

    def preparar(nombre, titulo, headers, widths, colores=None, subtitulo=None):
        ws = wb.create_sheet(nombre)
        n = len(headers)
        ws.sheet_view.showGridLines = False
        for row, text in [(1, 'ECUMINERALES | '+titulo), (2, subtitulo or rango+' | '+etiqueta)]:
            ws.merge_cells(start_row=row,start_column=1,end_row=row,end_column=n)
            c = ws.cell(row,1,text); c.data_type='s'
            c.fill = PatternFill('solid',fgColor=AZUL if row==1 else 'E6EDF3')
            c.font = Font(name='Calibri',size=15 if row==1 else 10,bold=row==1,color='FFFFFF' if row==1 else AZUL)
            c.alignment = Alignment(vertical='center',horizontal='left',wrap_text=True)
            ws.row_dimensions[row].height=30 if row==1 else 24
        escribir(ws,4,headers,colores,cabecera=True)
        for i,w in enumerate(widths,1): ws.column_dimensions[get_column_letter(i)].width=w
        ws.freeze_panes='C5'; ws.print_title_rows='1:4'
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.orientation='landscape'; ws.page_setup.paperSize=ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth=1; ws.page_setup.fitToHeight=0
        ws.page_margins=PageMargins(left=.25,right=.25,top=.4,bottom=.4)
        return ws

    def finalizar(ws, n, ultima):
        ws.auto_filter.ref=f'A4:{get_column_letter(n)}{max(4,ultima)}'
        ws.print_area=f'A1:{get_column_letter(n)}{ws.max_row}'

    def importe(f): return f['oficial'] if reporte['oficial'] else f['confirmado']
    def suma(seq): return sum(seq,CERO)
    def obs(f):
        notas=[f'{et}: {f["estados"][e]}' for e,et in [('PENDIENTE','Pend.'),('IMPUGNADA','Impug.'),('RECHAZADA','Rech.')] if f['estados'][e]]
        if any(a['codigo']=='M' and f['cantidades'][a['id']] for a in acts): notas.append('M: importe de registro')
        return ' | '.join(notas)

    if mensual:
        headers=['N°','Trabajador']+[a['codigo'] for a in acts]+['1.ª Q USD','2.ª Q USD','TOTAL USD','Observación']
        tc=5+len(acts)
        ws=preparar('Cierre mensual' if reporte['oficial'] else 'Resumen mensual','INFORME GENERAL DE '+('CIERRE MENSUAL' if reporte['oficial'] else 'REVISIÓN MENSUAL'),headers,[7,38]+[10]*len(acts)+[16,16,18,38],{i+3:a['color'] for i,a in enumerate(acts)})
        for i,f in enumerate(filas,1):
            vals=[i,f['nombre']]+[f['cantidades'][a['id']] for a in acts]+[f['q1'],f['q2'],importe(f),obs(f)]
            cs={j+3:a['color'] for j,a in enumerate(acts) if f['cantidades'][a['id']]}; cs[tc]=verde
            escribir(ws,i+4,vals,cs,dinero_cols=range(tc-2,tc+1))
        escribir(ws,len(filas)+5,[None,'TOTAL GENERAL']+[suma(f['cantidades'][a['id']] for f in filas) for a in acts]+[suma(f['q1'] for f in filas),suma(f['q2'] for f in filas),reporte['total'],''],dinero_cols=range(tc-2,tc+1),total=True)
        finalizar(ws,len(headers),len(filas)+4)

    # En el mensual, ambas quincenas usan la misma consulta y los mismos trabajadores.
    for q in (('1','2') if mensual else (reporte['periodo'],)):
        ini,fin=limites(reporte['inicio'].year,reporte['inicio'].month,q)
        dias=list(range(ini.day,fin.day+1))
        headers=['N°','Trabajador']+[f'{d:02d}' for d in dias]+[a['codigo'] for a in acts]+['TOTAL USD']
        start=3+len(dias); tc=len(headers)
        ws=preparar('Quincena '+q,f'REVISIÓN {q}.ª QUINCENA',headers,[7,38]+[13]*len(dias)+[10]*len(acts)+[18],{i+start:a['color'] for i,a in enumerate(acts)},f'{ini:%d/%m/%Y} al {fin:%d/%m/%Y} | {etiqueta}')
        cantidades_total=defaultdict(lambda:CERO)
        for i,f in enumerate(filas,1):
            cantidades=defaultdict(lambda:CERO)
            celdas=[]
            for d in dias:
                rs=f['dias'].get(d,[])
                texto,color=texto_dia(rs,mapa)
                celdas.append((texto or '—',color))
                for r in rs:
                    if r['estado']=='CONFIRMADA': cantidades[r['tipo_actividad_id']]+=r['cantidad']
            for a in acts: cantidades_total[a['id']]+=cantidades[a['id']]
            cs={j+3:c for j,(_,c) in enumerate(celdas)}
            cs.update({j+start:a['color'] for j,a in enumerate(acts) if cantidades[a['id']]}); cs[tc]=verde
            escribir(ws,i+4,[i,f['nombre']]+[v for v,_ in celdas]+[cantidades[a['id']] for a in acts]+[f['q'+q]],cs,dinero_cols=(tc,))
            ws.row_dimensions[i+4].height=max(23,13*max((len(v)//13+1 for v,_ in celdas),default=1))
        escribir(ws,len(filas)+5,[None,'TOTAL GENERAL']+['']*len(dias)+[cantidades_total[a['id']] for a in acts]+[suma(f['q'+q] for f in filas)],dinero_cols=(tc,),total=True)
        finalizar(ws,len(headers),len(filas)+4)

    headers=['N°','Trabajador']+[a['codigo']+' USD' for a in acts]+['TOTAL USD']; tc=len(headers)
    ws=preparar('Importes por actividad','INGRESOS POR ACTIVIDAD',headers,[7,38]+[16]*len(acts)+[18],{i+3:a['color'] for i,a in enumerate(acts)})
    for i,f in enumerate(filas,1):
        escribir(ws,i+4,[i,f['nombre']]+[f['importes'][a['id']] for a in acts]+[importe(f)],{tc:verde},dinero_cols=range(3,tc+1))
    escribir(ws,len(filas)+5,[None,'TOTAL GENERAL']+[suma(f['importes'][a['id']] for f in filas) for a in acts]+[reporte['total']],dinero_cols=range(3,tc+1),total=True)
    finalizar(ws,tc,len(filas)+4)

    ws=preparar('Leyenda','LEYENDA DE ACTIVIDADES',['Código','Actividad / significado','Unidad'],[15,65,22])
    for i,a in enumerate(acts,5): escribir(ws,i,[a['codigo'],a['nombre'],a['unidad']],{1:a['color']})
    r=5+len(acts)
    for cod,desc,col in [('P / I','Pendiente / impugnada: excluida del total.',PENDIENTE),('R','Rechazada: excluida del total.',RECHAZADO),('A','Anulada: solo figura en Registros, sin efecto en totales.',RECHAZADO),('VARIAS','Varias actividades o estados en la fecha.',MIXTO),('—','Sin registro, no significa falta.','FFFFFF')]:
        escribir(ws,r,[cod,desc,''],{1:col}); ws.row_dimensions[r].height=30; r+=1
    ws.merge_cells(start_row=r,start_column=1,end_row=r,end_column=3); escribir(ws,r,[NOTA]); ws.cell(r,1).alignment=Alignment(wrap_text=True,vertical='center'); ws.row_dimensions[r].height=64
    # Hoja adicional: conserva incluso rechazados sin liquidación, y tarifas históricas.
    headers=['ID registro','Trabajador','Fecha','Actividad','Unidad','Lugar','Cantidad','Tarifa histórica','Importe histórico','Estado','Observación']
    ws=preparar('Registros','DETALLE AUDITABLE',headers,[13,38,13,25,14,25,12,17,17,17,48])
    for i,r in enumerate(reporte['detalle'],5):
        a=mapa[r['tipo_actividad_id']]
        escribir(ws,i,[r['id'],persona(r),r['fecha'],a['nombre'],a['unidad'],r.get('lugar__nombre',''),r['cantidad'],r['valor_unitario'],r['valor_total'],r['estado'],r.get('observacion') or ''],{4:a['color']},dinero_cols=(8,9))
        ws.cell(i,3).number_format='dd/mm/yyyy'
    finalizar(ws,len(headers),len(reporte['detalle'])+4)
    b=BytesIO(); wb.save(b); return b.getvalue()


def exportar_pdf(reporte):
    """Diseño A4 vertical aprobado: cabecera, indicadores, tabla y firmas."""
    from html import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    from reportlab.lib.enums import TA_RIGHT
    b=BytesIO(); w,h=A4; margen=26; ancho=w-2*margen
    doc=SimpleDocTemplate(b,pagesize=A4,leftMargin=margen-6,rightMargin=margen-6,topMargin=143,bottomMargin=66,title='ECUMINERALES | '+reporte['titulo'])
    acts=reporte['actividades']; filas=reporte['filas']; mensual=reporte['periodo']=='mes'
    azul=colors.HexColor('#'+AZUL); verde=colors.HexColor('#D9EEDB'); blanco=colors.white
    # Si aparecen más categorías que las aprobadas, se conserva el total y se remite al Excel.
    columnas=acts if len(acts)<=7 else [a for a in acts if normalizar(a['nombre']) in PALETA][:7]
    nombre_style=ParagraphStyle('nombre',fontName='Helvetica',fontSize=7.3,leading=8.5,textColor=azul)
    numero_style=ParagraphStyle('numero',fontName='Helvetica',fontSize=7.1,leading=8.3,textColor=azul,alignment=TA_RIGHT)
    total_style=ParagraphStyle('total',parent=numero_style,fontName='Helvetica-Bold',textColor=colors.HexColor('#17643C'))
    pie_style=ParagraphStyle('pie',fontName='Helvetica',fontSize=7,leading=9,textColor=azul)
    def fmt(v): return f'{v:,.2f}'
    def qty(v): return cantidad_texto(v) if v else '—'
    def monto(v,final=False): return Paragraph(fmt(v),total_style if final else numero_style)
    titulo='INFORME GENERAL DE CIERRE MENSUAL' if reporte['oficial'] else 'REVISIÓN MENSUAL PRELIMINAR' if mensual else 'REVISIÓN DE LA '+('PRIMERA' if reporte['periodo']=='1' else 'SEGUNDA')+' QUINCENA'
    headers=['N°','Trabajador']+[a['codigo'] for a in columnas]+(['1.ª Q $','2.ª Q $'] if mensual else [])+['Total $']
    # Los importes disponen de más espacio que las cantidades.
    cw=25 if mensual else 31; mw=64 if mensual else 100; tcount=3 if mensual else 1
    widths=[22,ancho-22-cw*len(columnas)-mw*tcount]+[cw]*len(columnas)+[mw]*tcount
    tabla=[headers]; comandos=[]; tc=len(headers)-1
    for i,f in enumerate(filas,1):
        estados=f['estados']; marca=''
        if estados['PENDIENTE'] or estados['IMPUGNADA']: marca+=' [P/I]'
        if estados['RECHAZADA']: marca+=' [R]'
        row=[str(i),Paragraph(escape(f['nombre']+marca),nombre_style)]+[qty(f['cantidades'][a['id']]) for a in columnas]
        if mensual: row += [monto(f['q1']),monto(f['q2'])]
        row += [monto(f['oficial'] if reporte['oficial'] else f['confirmado'],True)]; tabla.append(row)
        for j,a in enumerate(columnas,2):
            if f['cantidades'][a['id']]: comandos.append(('BACKGROUND',(j,i),(j,i),colors.HexColor('#'+a['color'])))
    total=['','TOTAL GENERAL']+[qty(sum((f['cantidades'][a['id']] for f in filas),CERO)) for a in columnas]
    if mensual: total += [fmt(sum((f[k] for f in filas),CERO)) for k in ('q1','q2')]
    total += [fmt(reporte['total'])]; tabla.append(total)
    t=Table(tabla,colWidths=widths,repeatRows=1,hAlign='LEFT')
    base=[('FONTNAME',(0,0),(-1,-1),'Helvetica'),('FONTSIZE',(0,0),(-1,-1),7),('LEADING',(0,0),(-1,-1),9),('TEXTCOLOR',(0,0),(-1,-1),azul),('ALIGN',(2,0),(-1,-1),'CENTER'),('ALIGN',(-tcount,1),(-1,-1),'RIGHT'),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('BACKGROUND',(0,0),(-1,0),azul),('TEXTCOLOR',(0,0),(-1,0),blanco),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('ROWBACKGROUNDS',(0,1),(-1,-2),[blanco,colors.HexColor('#EEF2F7')]),('BACKGROUND',(tc,1),(tc,-2),verde),('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),('TOPPADDING',(0,0),(-1,-1),2.5),('BOTTOMPADDING',(0,0),(-1,-1),2.5),('BACKGROUND',(0,-1),(-1,-1),azul),('TEXTCOLOR',(0,-1),(-1,-1),blanco),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold')]
    for j,a in enumerate(columnas,2): base += [('BACKGROUND',(j,0),(j,0),colors.HexColor('#'+a['color'])),('TEXTCOLOR',(j,0),(j,0),azul)]
    t.setStyle(TableStyle(base+comandos))
    leyenda=' | '.join(f'{a["codigo"]}: {escape(a["nombre"])}' for a in columnas)
    notas=leyenda+'. '+('Otras actividades: ver Excel; sus importes están incluidos. ' if len(columnas)<len(acts) else '')+'[P/I]: pendiente o impugnada; [R]: rechazada. Anuladas excluidas. Solo confirmadas suman. '+escape(NOTA)
    def pagina(c,doc):
        c.setFillColor(azul); c.roundRect(margen,h-88,ancho,62,6,fill=1,stroke=0)
        c.setFillColor(blanco); c.setFont('Helvetica-Bold',18); c.drawString(margen+13,h-49,'ECUMINERALES')
        c.setFont('Helvetica-Bold',10); c.drawString(margen+13,h-64,titulo)
        c.setFont('Helvetica',8); c.drawString(margen+13,h-78,f'{reporte["inicio"]:%d/%m/%Y} al {reporte["fin"]:%d/%m/%Y} | '+('CIERRE REGISTRADO' if reporte['oficial'] else 'PRELIMINAR'))
        c.setFillColor(colors.HexColor('#E6EDF3')); c.roundRect(margen,h-132,ancho,34,5,fill=1,stroke=0)
        c.setFillColor(azul); c.setFont('Helvetica',7.5)
        c.drawString(margen+11,h-109,'TRABAJADORES'); c.drawString(margen+150,h-109,'PERIODO'); c.drawRightString(w-margen-11,h-109,'TOTAL REGISTRADO (USD)')
        c.setFont('Helvetica-Bold',11); c.drawString(margen+11,h-123,str(len(filas))); c.drawString(margen+150,h-123,'Mes completo' if mensual else f'{reporte["inicio"].day:02d} - {reporte["fin"].day:02d}'); c.drawRightString(w-margen-11,h-123,'$'+fmt(reporte['total']))
        c.setFont('Helvetica',8)
        for x,et in [(margen+10,'Elaborado por'),(w/2-69,'Revisado por'),(w-margen-148,'Autorizado por')]:
            c.line(x,45,x+138,45); c.drawCentredString(x+69,33,et)
        c.setFont('Helvetica',7); c.drawRightString(w-margen,15,f'ECUMINERALES | Página {doc.page}')
    doc.build([t,Spacer(1,7),Paragraph('<b>LEYENDA DE ACTIVIDADES</b><br/>'+notas,pie_style)],onFirstPage=pagina,onLaterPages=pagina)
    return b.getvalue()
