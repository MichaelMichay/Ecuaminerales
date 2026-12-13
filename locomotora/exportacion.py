"""Exportación del historial filtrado y su resumen, en formato XLSX."""
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .servicios import resumen_produccion


def nombre_operador(usuario):
    return usuario.get_full_name() or usuario.username


def texto_excel(valor):
    """Impide interpretar texto libre de usuarios como fórmulas de Excel."""
    if isinstance(valor, str) and valor.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + valor
    return valor


def preparar_hoja(hoja, encabezados, anchos):
    hoja.append(encabezados)
    for celda in hoja[1]:
        celda.fill = PatternFill('solid', fgColor='243B80')
        celda.font = Font(bold=True, color='FFFFFF')
        celda.alignment = Alignment(vertical='center', wrap_text=True)
    hoja.row_dimensions[1].height = 28
    hoja.freeze_panes = 'A2'
    for columna, ancho in anchos.items():
        hoja.column_dimensions[columna].width = ancho


def exportar_produccion(registros):
    """El detalle respeta los filtros; el resumen excluye anulados."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Producción'
    preparar_hoja(hoja, ['Fecha producción', 'Hora registro', 'Turno', 'ID lugar', 'Lugar', 'Vagones registrados', 'Vagones validados', 'Operador', 'Estado', 'Revisado por', 'Motivo revisión', 'Observaciones'],
                  {'A': 20, 'B': 18, 'C': 14, 'D': 12, 'E': 25, 'F': 21, 'G': 21, 'H': 32, 'I': 16, 'J': 32, 'K': 50, 'L': 50})
    for registro in registros.iterator(chunk_size=500):
        creado = registro.creado_en
        if timezone.is_aware(creado):
            creado = timezone.localtime(creado)
        hoja.append([texto_excel(x) for x in [registro.fecha, creado.strftime('%H:%M:%S'), registro.get_turno_display() or 'Sin turno', registro.lugar_id, registro.lugar.nombre, registro.cantidad, registro.cantidad_validada, nombre_operador(registro.operador), registro.estado, nombre_operador(registro.revisado_por) if registro.revisado_por else '', registro.motivo_revision, registro.observaciones]])
        hoja.cell(hoja.max_row, 1).number_format = 'dd/mm/yyyy'
    hoja.auto_filter.ref = hoja.dimensions
    resumen = libro.create_sheet('Resumen')
    preparar_hoja(resumen, ['ID lugar', 'Lugar', 'Vagones registrados vigentes', 'Vagones validados'], {'A': 16, 'B': 32, 'C': 28, 'D': 22})
    datos = resumen_produccion(registros)
    for fila in datos['por_origen']:
        resumen.append([fila['lugar_id'], texto_excel(fila['lugar__nombre']), fila['total'], fila['validado'] or 0])
    resumen.append(['', 'TOTAL', datos['total'], datos['total_validado']])
    for celda in resumen[resumen.max_row]:
        celda.font = Font(bold=True)
    with BytesIO() as buffer:
        libro.save(buffer)
        response = HttpResponse(buffer.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="produccion_locomotora.xlsx"'
    return response
