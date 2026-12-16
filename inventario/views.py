import os
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

import uuid
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from reportlab.lib.units import mm
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import models, transaction, DatabaseError
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors

from .models import (
    Insumo,
    CategoriaInsumo,
    LugarConsumo,
    MovimientoInventario,
    LoteInsumo,
    CodigoBarras,
)

from .forms import (
    InsumoForm,
    CategoriaInsumoForm,
    LugarConsumoForm,
    PrecioInsumoForm,
    CodigoBarrasLoteForm,
)



from usuarios.decorators import rol_requerido
from usuarios.models import Usuario

from reportes.models import Notificacion, Auditoria

@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def lista_insumos(request):
    buscar = request.GET.get('buscar')
    estado_stock = request.GET.get('estado_stock')

    # Resumen administrativo de registros relacionados, no de disponibilidad.
    # Incluye registros históricos; evita consultar la relación por cada fila.
    insumos = Insumo.objects.annotate(
        total_lotes_registrados=models.Count('lotes')
    ).order_by('nombre_insumo', 'pk')

    if buscar:
        insumos = insumos.filter(nombre_insumo__icontains=buscar)

    if estado_stock == 'bajo':
        insumos = insumos.filter(stock__lte=models.F('stock_minimo'))

    if estado_stock == 'normal':
        insumos = insumos.filter(stock__gt=models.F('stock_minimo'))

    paginator = Paginator(insumos, 10)
    page_number = request.GET.get('page')
    insumos = paginator.get_page(page_number)

    return render(request, 'inventario/lista_insumos.html', {
        'insumos': insumos,
        'buscar': buscar,
        'estado_stock': estado_stock,
        'page_obj': insumos
    })


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def crear_insumo(request):

    if request.method == 'POST':

        form = InsumoForm(request.POST)

        if form.is_valid():

            # El stock inicial debe ser cero.
            # Las existencias ingresan por lotes.
            stock_inicial = form.cleaned_data.get(
                'stock',
                Decimal('0.00')
            )

            if stock_inicial is None:
                stock_inicial = Decimal('0.00')

            if stock_inicial != Decimal('0.00'):

                mensaje = (
                    'El producto debe crearse con stock 0.00. '
                    'Después registre las existencias mediante '
                    'una entrada asociada a un lote.'
                )

                if 'stock' in form.fields:
                    form.add_error('stock', mensaje)
                else:
                    form.add_error(None, mensaje)

            else:

                with transaction.atomic():

                    insumo = form.save(commit=False)

                    # Nunca crear stock sin trazabilidad.
                    insumo.stock = Decimal('0.00')

                    insumo.save()

                    Auditoria.objects.create(
                        usuario=request.user,
                        accion='CREACIÓN DE INSUMO',
                        descripcion=(
                            f'Se creó el producto '
                            f'{insumo.nombre_insumo} '
                            'con stock inicial de 0.00. '
                            'Pendiente de registrar lotes.'
                        )
                    )

                    # Conservar las notificaciones
                    # de stock mínimo.
                    if insumo.stock <= insumo.stock_minimo:

                        usuarios_notificar = Usuario.objects.filter(
                            rol__nombre_rol__in=[
                                'Administrador',
                                'Bodeguero'
                            ],
                            estado=True
                        )

                        for usuario in usuarios_notificar:

                            Notificacion.objects.create(
                                usuario=usuario,
                                mensaje=(
                                    f'El insumo '
                                    f'{insumo.nombre_insumo} '
                                    'está en stock bajo.'
                                )
                            )

                messages.success(
                    request,
                    f'Producto {insumo.nombre_insumo} '
                    'creado correctamente con stock 0.00. '
                    'Registre las existencias mediante lotes.'
                )

                return redirect('inventario')

        messages.error(
            request,
            'No se pudo crear el producto. '
            'Revise los datos ingresados.'
        )

    else:

        form = InsumoForm()

    return render(
        request,
        'inventario/crear_insumo.html',
        {
            'form': form
        }
    )

@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def editar_insumo(request, id):

    insumo = get_object_or_404(Insumo, pk=id)

    if request.method == 'POST':

        form = InsumoForm(
            request.POST,
            instance=insumo
        )

        if form.is_valid():

            insumo_editado = form.save(commit=False)

            # El stock mínimo no puede ser negativo.
            if insumo_editado.stock_minimo < 0:

                form.add_error(
                    'stock_minimo',
                    'El stock mínimo no puede ser negativo.'
                )

            else:

                with transaction.atomic():

                    # Actualizar únicamente datos descriptivos.
                    # No modificar stock ni número de lote.
                    insumo_editado.save(
                        update_fields=[
                            'nombre_insumo',
                            'tipo_insumo',
                            'descripcion',
                            'stock_minimo',
                            'unidad_medida',
                            'nivel_peligrosidad',
                            'categoria',
                            'estado'
                        ]
                    )

                    Auditoria.objects.create(
                        usuario=request.user,
                        accion='EDICIÓN DE INSUMO',
                        descripcion=(
                            f'Se actualizaron los datos del '
                            f'insumo {insumo_editado.nombre_insumo}, '
                            'sin modificar existencias.'
                        )
                    )

                messages.success(
                    request,
                    'Insumo actualizado correctamente. '
                    'Las existencias y los lotes '
                    'se mantuvieron sin cambios.'
                )

                return redirect('inventario')

        messages.error(
            request,
            'No se pudo actualizar el insumo. '
            'Revisa los datos ingresados.'
        )

    else:

        form = InsumoForm(instance=insumo)

    return render(
        request,
        'inventario/editar_insumo.html',
        {
            'form': form,
            'insumo': insumo
        }
    )



@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def eliminar_insumo(request, id):

    insumo = get_object_or_404(
        Insumo,
        pk=id
    )

    # La desactivación requiere una petición POST.
    if request.method != 'POST':

        messages.warning(
            request,
            'Para desactivar un producto debes '
            'confirmar la operación desde el formulario.'
        )

        return redirect('inventario')

    with transaction.atomic():

        # Evitar procesar dos veces la desactivación.
        actualizados = Insumo.objects.filter(
            pk=id,
            estado=True
        ).update(
            estado=False
        )

        if actualizados:

            Auditoria.objects.create(
                usuario=request.user,
                accion='DESACTIVACIÓN DE INSUMO',
                descripcion=(
                    f'Se desactivó el insumo '
                    f'{insumo.nombre_insumo} '
                    f'(ID: {insumo.id}). '
                    'Se conservaron sus existencias, '
                    'lotes y registros históricos.'
                )
            )

    if actualizados:

        messages.success(
            request,
            f'El producto {insumo.nombre_insumo} '
            'fue desactivado correctamente. '
            'Sus registros históricos se conservaron.'
        )

    else:

        messages.warning(
            request,
            'El producto ya se encontraba desactivado.'
        )

    return redirect('inventario')


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def reporte_inventario_pdf(request):

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_inventario.pdf"'

    p = canvas.Canvas(response, pagesize=letter)
    width, height = letter

    insumos = Insumo.objects.all().order_by('nombre_insumo')

    def encabezado():

        logo_path = os.path.join(
            settings.BASE_DIR,
            'static',
            'img',
            'logo_ecuaminerales.jpeg'
        )

        if os.path.exists(logo_path):
            p.drawImage(
                logo_path,
                40,
                height - 90,
                width=75,
                height=55,
                preserveAspectRatio=True,
                mask='auto'
            )

        p.setFillColor(colors.HexColor('#243b80'))
        p.setFont('Helvetica-Bold', 22)

        p.drawCentredString(
            width / 2,
            height - 45,
            'ECUMINERALES S.A.'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica-Bold', 15)

        p.drawCentredString(
            width / 2,
            height - 70,
            'Reporte de Inventario de Explosivos'
        )

        p.setFillColor(colors.HexColor('#555555'))
        p.setFont('Helvetica-Oblique', 9)

        p.drawCentredString(
            width / 2,
            height - 88,
            'Sistema de Control de Explosivos e Inventario'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 9)

        p.drawString(
            40,
            height - 115,
            f'Generado por: {request.user.username}'
        )

        p.drawRightString(
            width - 40,
            height - 115,
            f'Fecha: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
        )

        p.setStrokeColor(colors.HexColor('#243b80'))
        p.setLineWidth(1)
        p.line(40, height - 130, width - 40, height - 130)

    def cabecera_tabla(y):

        p.setFillColor(colors.HexColor('#243b80'))
        p.rect(40, y - 6, width - 80, 22, fill=True, stroke=False)

        p.setFillColor(colors.white)
        p.setFont('Helvetica-Bold', 8)

        p.drawString(45, y, 'NOMBRE')
        p.drawString(165, y, 'TIPO')
        p.drawString(235, y, 'STOCK')
        #p.drawString(285, y, 'MIN.')
        p.drawString(335, y, 'UNIDAD')
        #p.drawString(405, y, 'PELIGRO')
        p.drawString(485, y, 'ESTADO')

        p.setFillColor(colors.black)

    def pie_pagina():

        p.setFont('Helvetica', 8)
        p.setFillColor(colors.grey)

        p.drawString(
            40,
            40,
            'ECUMINERALES S.A. - Sistema de control de explosivos e inventario'
        )

        p.drawRightString(
            width - 40,
            40,
            f'Página {p.getPageNumber()}'
        )

    encabezado()

    y = height - 165

    cabecera_tabla(y)

    y -= 28

    p.setFont('Helvetica', 8)

    contador = 0

    for insumo in insumos:

        estado = 'STOCK BAJO' if insumo.stock <= insumo.stock_minimo else 'NORMAL'

        if contador % 2 == 0:
            p.setFillColor(colors.HexColor('#f2f4f8'))
            p.rect(40, y - 5, width - 80, 20, fill=True, stroke=False)

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 8)

        p.drawString(45, y, str(insumo.nombre_insumo)[:23])
        p.drawString(165, y, str(insumo.get_tipo_insumo_display())[:12])
        p.drawRightString(265, y, str(insumo.stock))
        #p.drawRightString(315, y, str(insumo.stock_minimo))
        p.drawString(335, y, str(insumo.unidad_medida)[:12])
        #p.drawString(405, y, str(insumo.nivel_peligrosidad)[:12])

        if estado == 'STOCK BAJO':
            p.setFillColor(colors.HexColor('#dc3545'))
        else:
            p.setFillColor(colors.HexColor('#198754'))

        p.roundRect(485, y - 4, 65, 14, 4, fill=True, stroke=False)

        p.setFillColor(colors.white)
        p.setFont('Helvetica-Bold', 7)

        p.drawCentredString(
            517,
            y,
            estado
        )

        p.setFont('Helvetica', 8)
        p.setFillColor(colors.black)

        y -= 22
        contador += 1

        if y < 80:

            pie_pagina()

            p.showPage()

            encabezado()

            y = height - 165

            cabecera_tabla(y)

            y -= 28

            p.setFont('Helvetica', 8)

    pie_pagina()

    p.showPage()
    p.save()

    return response

@login_required
@rol_requerido(['Administrador'])
def lista_categorias(request):
    categorias = CategoriaInsumo.objects.all().order_by('nombre_categoria')

    paginator = Paginator(categorias, 10)
    page_number = request.GET.get('page')
    categorias = paginator.get_page(page_number)

    return render(request, 'inventario/lista_categorias.html', {
        'categorias': categorias,
        'page_obj': categorias
    })

@login_required
@rol_requerido(['Administrador'])
def crear_categoria(request):
    if request.method == 'POST':
        form = CategoriaInsumoForm(request.POST)

        if form.is_valid():
            categoria = form.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='CREACIÓN DE CATEGORÍA',
                descripcion=f'Se creó la categoría {categoria.nombre_categoria}'
            )

            messages.success(request, 'Categoría creada correctamente.')
            return redirect('categorias')

        else:
            messages.error(request, 'No se pudo crear la categoría. Revisa los datos.')

    else:
        form = CategoriaInsumoForm()

    return render(request, 'inventario/crear_categoria.html', {
        'form': form
    })
@login_required
@rol_requerido(['Administrador'])
def editar_categoria(request, id):
    categoria = CategoriaInsumo.objects.get(id=id)

    if request.method == 'POST':
        form = CategoriaInsumoForm(request.POST, instance=categoria)

        if form.is_valid():
            categoria = form.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='EDICIÓN DE CATEGORÍA',
                descripcion=f'Se editó la categoría {categoria.nombre_categoria}'
            )

            messages.success(request, 'Categoría actualizada correctamente.')
            return redirect('categorias')

        else:
            messages.error(request, 'No se pudo actualizar la categoría. Revisa los datos.')

    else:
        form = CategoriaInsumoForm(instance=categoria)

    return render(request, 'inventario/editar_categoria.html', {
        'form': form,
        'categoria': categoria
    })

@login_required
@rol_requerido(['Administrador'])
def eliminar_categoria(request, id):
    categoria = CategoriaInsumo.objects.get(id=id)

    Auditoria.objects.create(
        usuario=request.user,
        accion='ELIMINACIÓN DE CATEGORÍA',
        descripcion=f'Se eliminó la categoría {categoria.nombre_categoria}'
    )

    categoria.delete()

    messages.success(request, 'Categoría eliminada correctamente.')
    return redirect('categorias')
@rol_requerido(['Administrador'])
def lista_lugares(request):
    lugares = LugarConsumo.objects.all().order_by('nombre')

    paginator = Paginator(lugares, 10)
    page_number = request.GET.get('page')
    lugares = paginator.get_page(page_number)

    return render(request, 'inventario/lista_lugares.html', {
        'lugares': lugares,
        'page_obj': lugares
    })

@login_required
@rol_requerido(['Administrador'])
def crear_lugar(request):
    if request.method == 'POST':
        form = LugarConsumoForm(request.POST)

        if form.is_valid():
            lugar = form.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='CREACIÓN DE LUGAR',
                descripcion=f'Se creó el lugar de consumo {lugar.nombre}'
            )

            messages.success(request, 'Lugar de consumo creado correctamente.')
            return redirect('lugares')

        else:
            messages.error(request, 'No se pudo crear el lugar. Revisa los datos.')

    else:
        form = LugarConsumoForm()

    return render(request, 'inventario/crear_lugar.html', {
        'form': form
    })

@login_required
@rol_requerido(['Administrador'])
def editar_lugar(request, id):
    lugar = LugarConsumo.objects.get(id=id)

    if request.method == 'POST':
        form = LugarConsumoForm(request.POST, instance=lugar)

        if form.is_valid():
            lugar = form.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='EDICIÓN DE LUGAR',
                descripcion=f'Se editó el lugar de consumo {lugar.nombre}'
            )

            messages.success(request, 'Lugar de consumo actualizado correctamente.')
            return redirect('lugares')

        else:
            messages.error(request, 'No se pudo actualizar el lugar. Revisa los datos.')

    else:
        form = LugarConsumoForm(instance=lugar)

    return render(request, 'inventario/editar_lugar.html', {
        'form': form,
        'lugar': lugar
    })
@login_required
@rol_requerido(['Administrador'])
def eliminar_lugar(request, id):
    lugar = LugarConsumo.objects.get(id=id)

    Auditoria.objects.create(
        usuario=request.user,
        accion='ELIMINACIÓN DE LUGAR',
        descripcion=f'Se eliminó el lugar de consumo {lugar.nombre}'
    )

    lugar.delete()

    messages.success(request, 'Lugar de consumo eliminado correctamente.')
    return redirect('lugares')

@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def kardex_inventario(request):

    buscar = request.GET.get('buscar')
    fecha_inicio = request.GET.get('fecha_inicio')
    fecha_fin = request.GET.get('fecha_fin')

    movimientos = MovimientoInventario.objects.all().order_by('-fecha_movimiento')

    if buscar:
        movimientos = movimientos.filter(
            insumo__nombre_insumo__icontains=buscar
        )

    if fecha_inicio:
        movimientos = movimientos.filter(
            fecha_movimiento__date__gte=fecha_inicio
        )

    if fecha_fin:
        movimientos = movimientos.filter(
            fecha_movimiento__date__lte=fecha_fin
        )

    paginator = Paginator(movimientos, 10)
    page_number = request.GET.get('page')
    movimientos = paginator.get_page(page_number)

    return render(request, 'inventario/kardex.html', {
        'movimientos': movimientos,
        'buscar': buscar,
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'page_obj': movimientos
    })

@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def kardex_pdf(request):

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="kardex_inventario.pdf"'

    p = canvas.Canvas(response, pagesize=letter)
    width, height = letter

    movimientos = MovimientoInventario.objects.all().order_by('-fecha_movimiento')

    def encabezado():

        logo_path = os.path.join(
            settings.BASE_DIR,
            'static',
            'img',
            'logo_ecuaminerales.jpeg'
        )

        if os.path.exists(logo_path):
            p.drawImage(
                logo_path,
                40,
                height - 90,
                width=75,
                height=55,
                preserveAspectRatio=True,
                mask='auto'
            )

        p.setFillColor(colors.HexColor('#243b80'))
        p.setFont('Helvetica-Bold', 22)

        p.drawCentredString(
            width / 2,
            height - 45,
            'ECUAMINERALES S.A.'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica-Bold', 15)

        p.drawCentredString(
            width / 2,
            height - 70,
            'Kardex de Inventario'
        )

        p.setFillColor(colors.HexColor('#555555'))
        p.setFont('Helvetica-Oblique', 9)

        p.drawCentredString(
            width / 2,
            height - 88,
            'Historial de entradas y salidas de insumos'
        )

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 9)

        p.drawString(
            40,
            height - 115,
            f'Generado por: {request.user.username}'
        )

        p.drawRightString(
            width - 40,
            height - 115,
            f'Fecha: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
        )

        p.setStrokeColor(colors.HexColor('#243b80'))
        p.setLineWidth(1)
        p.line(40, height - 130, width - 40, height - 130)

    def cabecera_tabla(y):

        p.setFillColor(colors.HexColor('#243b80'))
        p.rect(30, y - 6, width - 60, 22, fill=True, stroke=False)

        p.setFillColor(colors.white)
        p.setFont('Helvetica-Bold', 7)

        p.drawString(35, y, 'FECHA')
        p.drawString(110, y, 'USUARIO')
        p.drawString(175, y, 'INSUMO')
        p.drawString(285, y, 'TIPO')
        p.drawString(350, y, 'CANT.')
        p.drawString(405, y, 'ANTERIOR')
        p.drawString(470, y, 'ACTUAL')
        p.drawString(525, y, 'OBS.')

        p.setFillColor(colors.black)

    def pie_pagina():

        p.setFont('Helvetica', 8)
        p.setFillColor(colors.grey)

        p.drawString(
            40,
            40,
            'ECUAMINERALES S.A. - Sistema de control de explosivos e inventario'
        )

        p.drawRightString(
            width - 40,
            40,
            f'Página {p.getPageNumber()}'
        )

    encabezado()

    y = height - 165
    cabecera_tabla(y)
    y -= 28

    contador = 0

    for mov in movimientos:

        if contador % 2 == 0:
            p.setFillColor(colors.HexColor('#f2f4f8'))
            p.rect(30, y - 5, width - 60, 22, fill=True, stroke=False)

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 7)

        p.drawString(
            35,
            y,
            mov.fecha_movimiento.strftime('%d/%m/%Y %H:%M')
        )

        usuario = mov.usuario.username if mov.usuario else 'Sin usuario'
        p.drawString(110, y, usuario[:12])

        insumo = mov.insumo.nombre_insumo if mov.insumo else 'Sin insumo'
        p.drawString(175, y, insumo[:18])

        tipo = str(mov.tipo_movimiento)

        if tipo == 'ENTRADA':
            color_tipo = '#198754'
        else:
            color_tipo = '#dc3545'

        p.setFillColor(colors.HexColor(color_tipo))
        p.roundRect(285, y - 4, 55, 14, 4, fill=True, stroke=False)

        p.setFillColor(colors.white)
        p.setFont('Helvetica-Bold', 6)
        p.drawCentredString(312, y, tipo)

        p.setFillColor(colors.black)
        p.setFont('Helvetica', 7)

        p.drawRightString(380, y, str(mov.cantidad))
        p.drawRightString(450, y, str(mov.stock_anterior))
        p.drawRightString(510, y, str(mov.stock_actual))

        observacion = mov.observacion if mov.observacion else ''
        p.drawString(525, y, str(observacion)[:12])

        y -= 24
        contador += 1

        if y < 80:

            pie_pagina()
            p.showPage()

            encabezado()

            y = height - 165
            cabecera_tabla(y)
            y -= 28

    pie_pagina()

    p.showPage()
    p.save()

    return response

@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def kardex_excel(request):

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
    from django.http import HttpResponse
    from datetime import datetime

    wb = Workbook()
    ws = wb.active
    ws.title = 'Kardex Inventario'

    azul = '243B80'
    verde = '198754'
    rojo = 'DC3545'
    gris = 'F2F4F8'
    blanco = 'FFFFFF'

    borde = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='thin', color='D9D9D9')
    )

    ws.merge_cells('A1:H1')
    ws['A1'] = 'ECUAMINERALES S.A.'
    ws['A1'].font = Font(bold=True, size=18, color=azul)
    ws['A1'].alignment = Alignment(horizontal='center')

    ws.merge_cells('A2:H2')
    ws['A2'] = 'Kardex de Inventario'
    ws['A2'].font = Font(bold=True, size=14)
    ws['A2'].alignment = Alignment(horizontal='center')

    ws.merge_cells('A3:H3')
    ws['A3'] = f'Generado por: {request.user.username} | Fecha: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
    ws['A3'].font = Font(size=10, italic=True)
    ws['A3'].alignment = Alignment(horizontal='center')

    encabezados = [
        'Fecha',
        'Usuario',
        'Insumo',
        'Tipo Movimiento',
        'Cantidad',
        'Stock Anterior',
        'Stock Actual',
        'Observación'
    ]

    fila_encabezado = 5

    for col, encabezado in enumerate(encabezados, start=1):
        celda = ws.cell(row=fila_encabezado, column=col)
        celda.value = encabezado
        celda.font = Font(bold=True, color=blanco)
        celda.fill = PatternFill('solid', fgColor=azul)
        celda.alignment = Alignment(horizontal='center')
        celda.border = borde

    movimientos = MovimientoInventario.objects.all().order_by('-fecha_movimiento')

    fila = 6

    for mov in movimientos:

        datos = [
            mov.fecha_movimiento.strftime('%d/%m/%Y %H:%M'),
            mov.usuario.username if mov.usuario else 'Sin usuario',
            mov.insumo.nombre_insumo if mov.insumo else 'Sin insumo',
            mov.tipo_movimiento,
            mov.cantidad,
            mov.stock_anterior,
            mov.stock_actual,
            mov.observacion
        ]

        for col, dato in enumerate(datos, start=1):
            celda = ws.cell(row=fila, column=col)
            celda.value = dato
            celda.border = borde
            celda.alignment = Alignment(vertical='center')

            if fila % 2 == 0:
                celda.fill = PatternFill('solid', fgColor=gris)

        tipo_celda = ws.cell(row=fila, column=4)

        if mov.tipo_movimiento == 'ENTRADA':
            tipo_celda.fill = PatternFill('solid', fgColor=verde)
            tipo_celda.font = Font(bold=True, color=blanco)
        else:
            tipo_celda.fill = PatternFill('solid', fgColor=rojo)
            tipo_celda.font = Font(bold=True, color=blanco)

        tipo_celda.alignment = Alignment(horizontal='center')

        fila += 1

    ws.auto_filter.ref = f'A5:H{fila - 1}'
    ws.freeze_panes = 'A6'

    anchos = {
        'A': 20,
        'B': 18,
        'C': 25,
        'D': 18,
        'E': 12,
        'F': 16,
        'G': 16,
        'H': 45,
    }

    for columna, ancho in anchos.items():
        ws.column_dimensions[columna].width = ancho

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    response['Content-Disposition'] = 'attachment; filename="kardex_inventario.xlsx"'

    wb.save(response)

    return response


@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def agregar_stock(request, insumo_id):

    insumo = get_object_or_404(
     Insumo,
     id=insumo_id,
     estado=True
    )
    if request.method == 'POST':
        try:
            cantidad = Decimal(
                request.POST.get('cantidad', '')
                .strip()
                .replace(',', '.')
            )

            numero_lote = request.POST.get(
                'numero_lote', ''
            ).strip()

            fecha = request.POST.get('fecha', '')
            observacion = request.POST.get(
                'observacion', ''
            ).strip()

            if not cantidad.is_finite() or cantidad <= 0:
                raise ValueError('La cantidad debe ser positiva.')

            if cantidad.as_tuple().exponent < -2:
                raise ValueError('Solo se permiten dos decimales.')

            if cantidad > Decimal('9999999999.99'):
                raise ValueError('La cantidad supera el límite permitido.')

            if not numero_lote or len(numero_lote) > 60:
                raise ValueError('Ingresa un número de lote válido.')

            fecha_ingreso = datetime.strptime(
                fecha, '%Y-%m-%d'
            ).date()

            fecha_movimiento = timezone.make_aware(
                datetime.combine(fecha_ingreso, time.min)
            )

            with transaction.atomic():

                # Actualización en la base de datos.
                Insumo.objects.filter(
                    pk=insumo_id
                ).update(
                    stock=models.F('stock') + cantidad
                )

                insumo.refresh_from_db()

                stock_nuevo = insumo.stock
                stock_anterior = stock_nuevo - cantidad

                # Buscar el lote exacto.
                lote = LoteInsumo.objects.filter(
                    insumo=insumo,
                    numero_lote=numero_lote
                ).first()

                if lote:

                    if not lote.activo:
                        raise ValueError(
                            'El lote seleccionado está inactivo.'
                        )

                    LoteInsumo.objects.filter(
                        pk=lote.pk
                    ).update(
                        stock_actual=models.F('stock_actual') + cantidad
                    )

                    lote.refresh_from_db()

                else:

                    lote = LoteInsumo.objects.create(
                        insumo=insumo,
                        numero_lote=numero_lote,
                        stock_inicial=cantidad,
                        stock_actual=cantidad,
                        provisional=False,
                        activo=True,
                        observacion='Entrada registrada por bodega.'
                    )

                limite = Decimal('9999999999.99')

                if stock_nuevo > limite or lote.stock_actual > limite:
                    raise ValueError(
                        'El stock supera el límite permitido.'
                    )

                # Verificar que los saldos coincidan.
                total_lotes = (
                    LoteInsumo.objects.filter(
                        insumo=insumo
                    ).aggregate(
                        total=models.Sum('stock_actual')
                    )['total'] or Decimal('0.00')
                )

                if stock_nuevo != total_lotes:
                    raise ValueError(
                        'Diferencia entre stock general y lotes. '
                        'No se registró la entrada.'
                    )

                # Registrar movimiento en el Kardex.
                MovimientoInventario.objects.create(
                    tipo_movimiento='ENTRADA',
                    cantidad=cantidad,
                    stock_anterior=stock_anterior,
                    stock_actual=stock_nuevo,
                    observacion=(
                        observacion or
                        f'Entrada del lote {numero_lote}'
                    ),
                    fecha_movimiento=fecha_movimiento,
                    insumo=insumo,
                    lote=lote,
                    usuario=request.user,
                    despacho=None
                )

            messages.success(
                request,
                f'Entrada registrada en el lote {numero_lote}. '
                f'Nuevo stock general: {stock_nuevo}.'
            )

            return redirect('inventario')

        except (ValueError, InvalidOperation, TypeError) as error:
            messages.error(
                request,
                f'No se pudo registrar la entrada: {error}'
            )

        except DatabaseError:
            messages.error(
                request,
                'Error de base de datos. '
                'No se registró la entrada. Intenta nuevamente.'
            )

    return render(
        request,
        'inventario/agregar_stock.html',
        {
            'insumo': insumo,
            'lotes': insumo.lotes.filter(
                activo=True
            ).order_by('numero_lote'),
            'fecha_actual': timezone.localdate().isoformat(),
            'url_volver': '/inventario/',
        }
    )
    
# ============================================
# ADMINISTRACIÓN ECONÓMICA DE INSUMOS
# ============================================

@login_required
@rol_requerido(['Administrador'])
def editar_precios_insumo(request, insumo_id):

    insumo = get_object_or_404(
        Insumo,
        pk=insumo_id
    )

    if request.method == 'POST':

        form = PrecioInsumoForm(
            request.POST,
            instance=insumo
        )

        if form.is_valid():

            try:

                with transaction.atomic():

                    # Obtener los valores actuales.
                    insumo_actual = (
                        Insumo.objects
                        .select_for_update()
                        .get(pk=insumo_id)
                    )

                    costo_anterior = (
                        insumo_actual.costo_adquisicion
                    )

                    valor_anterior = (
                        insumo_actual.valor_referencial
                    )

                    # Obtener los nuevos valores validados.
                    costo_nuevo = (
                        form.cleaned_data[
                            'costo_adquisicion'
                        ]
                    )

                    valor_nuevo = (
                        form.cleaned_data[
                            'valor_referencial'
                        ]
                    )

                    # Actualizar únicamente los precios.
                    insumo_actual.costo_adquisicion = (
                        costo_nuevo
                    )

                    insumo_actual.valor_referencial = (
                        valor_nuevo
                    )

                    insumo_actual.save(
                        update_fields=[
                            'costo_adquisicion',
                            'valor_referencial'
                        ]
                    )

                    # Registrar auditoría.
                    Auditoria.objects.create(
                        usuario=request.user,
                        accion='ACTUALIZACIÓN DE PRECIOS',
                        descripcion=(
                            f'Producto: '
                            f'{insumo_actual.nombre_insumo}. '
                            f'Costo anterior: ${costo_anterior}. '
                            f'Costo nuevo: ${costo_nuevo}. '
                            f'Valor referencial anterior: '
                            f'${valor_anterior}. '
                            f'Valor referencial nuevo: '
                            f'${valor_nuevo}.'
                        )
                    )

                messages.success(
                    request,
                    'Los valores económicos del producto '
                    'se actualizaron correctamente.'
                )

                return redirect('inventario')

            except DatabaseError:

                messages.error(
                    request,
                    'No se pudieron actualizar los precios. '
                    'No se guardaron los cambios.'
                )

        else:

            messages.error(
                request,
                'Revisa los valores ingresados.'
            )

    else:

        form = PrecioInsumoForm(
            instance=insumo
        )

    return render(
        request,
        'inventario/editar_precios_insumo.html',
        {
            'form': form,
            'insumo': insumo
        }
    )
    


 
@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def registrar_codigo_barras(request):

    if request.method == 'POST':
        form = CodigoBarrasLoteForm(request.POST)

        if form.is_valid():
            try:
                with transaction.atomic():

                    lote = (
                        LoteInsumo.objects
                        .select_related('insumo')
                        .select_for_update()
                        .get(pk=form.cleaned_data['lote'].pk)
                    )

                    if not lote.insumo.estado:
                        raise ValueError('El producto está inactivo.')

                    if (
                        not lote.activo
                        or lote.provisional
                        or lote.stock_actual <= 0
                    ):
                        raise ValueError(
                            'El lote no está habilitado para generar etiquetas.'
                        )

                    registro = CodigoBarras.objects.filter(
                        lote=lote,
                        activo=True
                    ).first()

                    if registro is None:

                        codigo = 'ECM-' + uuid.uuid4().hex[:16].upper()

                        registro = CodigoBarras.objects.create(
                            lote=lote,
                            codigo=codigo,
                            activo=True
                        )

                        Auditoria.objects.create(
                            usuario=request.user,
                            accion='REGISTRO CÓDIGO DE BARRAS',
                            descripcion=(
                                f'Código interno {codigo} generado para '
                                f'{lote.insumo.nombre_insumo}, '
                                f'lote {lote.numero_lote}.'
                            )
                        )

                        messages.success(
                            request,
                            'Etiqueta interna generada correctamente.'
                        )

                    else:
                        messages.info(
                            request,
                            'Este lote ya tiene una etiqueta. '
                            'Se utilizará su código existente.'
                        )

                return redirect(
                    'imprimir_etiqueta_lote',
                    registro_id=registro.pk
                )

            except LoteInsumo.DoesNotExist:
                messages.error(
                    request,
                    'El lote seleccionado no existe.'
                )

            except ValueError as error:
                messages.error(request, str(error))

            except DatabaseError:
                messages.error(
                    request,
                    'No fue posible generar la etiqueta. '
                    'Verifique el registro antes de reintentar.'
                )

    else:
        form = CodigoBarrasLoteForm()

    codigos_registrados = (
        CodigoBarras.objects
        .filter(activo=True)
        .select_related('lote__insumo')
        .order_by('lote__insumo__nombre_insumo')
    )

    return render(
        request,
        'inventario/registrar_codigo_barras.html',
        {
            'form': form,
            'codigos_registrados': codigos_registrados,
        }
    )
    
@login_required
@rol_requerido(['Administrador', 'Bodeguero'])
def imprimir_etiqueta_lote(request, registro_id):

    registro = get_object_or_404(
        CodigoBarras.objects.select_related('lote__insumo'),
        pk=registro_id,
        activo=True
    )

    lote = registro.lote
    insumo = lote.insumo

    # Etiqueta de 110 x 75 mm
    ancho = 110 * mm
    alto = 75 * mm

    respuesta = HttpResponse(content_type='application/pdf')

    respuesta['Content-Disposition'] = (
        f'inline; filename="etiqueta_{registro.pk}.pdf"'
    )

    pdf = canvas.Canvas(
        respuesta,
        pagesize=(ancho, alto)
    )

    pdf.setTitle('Etiqueta interna ECUMINERALES')

    # Encabezado
    pdf.setFont('Helvetica-Bold', 13)

    pdf.drawCentredString(
        ancho / 2,
        alto - 10 * mm,
        'ECUAMINERALES S.A.'
    )

    pdf.setFont('Helvetica', 9)

    pdf.drawCentredString(
        ancho / 2,
        alto - 16 * mm,
        'ETIQUETA INTERNA DE INVENTARIO'
    )

    pdf.line(
        5 * mm,
        alto - 19 * mm,
        ancho - 5 * mm,
        alto - 19 * mm
    )

    # Producto
    pdf.setFont('Helvetica-Bold', 11)

    pdf.drawCentredString(
        ancho / 2,
        alto - 26 * mm,
        str(insumo.nombre_insumo)[:40]
    )

    # Lote
    pdf.setFont('Helvetica', 9)

    pdf.drawCentredString(
        ancho / 2,
        alto - 32 * mm,
        f'Lote: {lote.numero_lote}'
    )

    # --------------------------------
    # Código de barras Code 128
    # --------------------------------

    barras = code128.Code128(
        registro.codigo,
        barHeight=17 * mm,
        barWidth=0.28 * mm,
        humanReadable=False
    )

    # Área izquierda de la etiqueta
    ancho_disponible = 66 * mm

    escala_barras = min(
        1,
        ancho_disponible / barras.width
    )

    pdf.saveState()

    pdf.translate(
        5 * mm,
        20 * mm
    )

    pdf.scale(
        escala_barras,
        1
    )

    barras.drawOn(
        pdf,
        0,
        0
    )

    pdf.restoreState()

    # --------------------------------
    # Código QR
    # --------------------------------

    codigo_qr = qr.QrCodeWidget(
        registro.codigo
    )

    limites = codigo_qr.getBounds()

    ancho_qr = limites[2] - limites[0]
    alto_qr = limites[3] - limites[1]

    tamano_qr = 28 * mm

    dibujo_qr = Drawing(
        tamano_qr,
        tamano_qr,
        transform=[
            tamano_qr / ancho_qr,
            0,
            0,
            tamano_qr / alto_qr,
            0,
            0
        ]
    )

    dibujo_qr.add(codigo_qr)

    renderPDF.draw(
        dibujo_qr,
        pdf,
        78 * mm,
        15 * mm
    )

    # Identificador legible
    pdf.setFont('Helvetica-Bold', 8)

    pdf.drawString(
        5 * mm,
        14 * mm,
        registro.codigo
    )

    pdf.setFont('Helvetica', 7)

    pdf.drawCentredString(
        ancho / 2,
        5 * mm,
        'Uso exclusivo para control interno'
    )

    pdf.showPage()
    pdf.save()

    return respuesta

    