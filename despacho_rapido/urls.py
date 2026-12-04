from django.urls import path
from . import views
from . import consultas

app_name = 'despacho_rapido'


urlpatterns = [
    path(
    'historial/',
    consultas.historial_despachos_rapidos,
    name='historial'
),
path(
    'historial/<int:pk>/',
    consultas.detalle_despacho_rapido,
    name='detalle'
),
path(
    'reportes/',
    consultas.reportes_despachos_rapidos,
    name='reportes'
),
path(
    'reportes/pdf/',
    consultas.reporte_despachos_rapidos_pdf,
    name='reporte_pdf'
),
    # Panel principal del Bodeguero.
    path(
        '',
        views.panel_despacho_rapido,
        name='panel'
    ),

    # Configuración del IVA.
    # Acceso exclusivo del Administrador.
    path(
        'configuracion/iva/',
        views.configurar_iva_despacho_rapido,
        name='configurar_iva'
    ),
    path(
    'codigos/consultar/',
    views.consultar_codigo_barras,
    name='consultar_codigo_barras'
),
    path(
    'confirmar/',
    views.confirmar_despacho_rapido_http,
    name='confirmar',
),
    path(
    'confirmar/estado/',
   views.consultar_estado_despacho_rapido,
    name='consultar_estado'
    ), 

]