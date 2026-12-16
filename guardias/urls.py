from django.urls import path
from . import views
from .views_reportes_periodo import exportar_revision_periodo

urlpatterns = [
    path('actividades/', views.lista_actividades, name='guardias_actividades'),
    path('actividades/nueva/', views.crear_actividad, name='crear_actividad'),
    path('actividades/editar/<int:id>/', views.editar_actividad, name='editar_actividad'),
    path('registros/', views.lista_registros, name='guardias_registros'),
    path('registros/disponibilidad/', views.disponibilidad_asistencia, name='guardias_disponibilidad'),
    path('registros/nuevo/', views.registrar_actividad, name='registrar_actividad'),
    path('registros/rapido/', views.registro_rapido, name='guardias_registro_rapido'),
    path('registros/<int:id>/procesar/', views.procesar_registro, name='guardias_procesar_registro'),
    path('registros/<int:id>/editar/', views.editar_registro, name='guardias_editar_registro'),
    path('registros/<int:id>/anular/', views.anular_registro, name='guardias_anular_registro'),
    path('grupos/', views.grupos_trabajo, name='guardias_grupos'),
    path('grupos/<int:id>/editar/', views.editar_grupo, name='guardias_editar_grupo'),
    path('mis-ingresos/', views.mis_ingresos, name='mis_ingresos'),
    path('mis-ingresos/reclamo/', views.presentar_reclamo, name='guardias_presentar_reclamo'),
    path('revisiones/quincenal/', views.revision_quincenal, name='guardias_revision'),
    path('revisiones/quincenal/guardar/', views.registrar_revision, name='guardias_registrar_revision'),
    path('reclamos/', views.reclamos_administracion, name='guardias_reclamos_admin'),
    path('reclamos/<int:id>/resolver/', views.resolver_reclamo, name='guardias_resolver_reclamo'),
    path('liquidaciones/', views.liquidaciones_administracion, name='guardias_liquidaciones'),
    path('liquidaciones/generar/', views.generar_liquidaciones, name='guardias_generar_liquidaciones'),
    path('liquidaciones/cerrar/', views.cerrar_liquidaciones, name='guardias_cerrar_liquidaciones'),
    path('liquidaciones/<int:liquidacion_id>/reabrir/', views.reabrir_liquidacion, name='guardias_reabrir_liquidacion'),
    path('liquidaciones/aceptar/<int:liquidacion_id>/', views.aceptar_liquidacion, name='aceptar_liquidacion'),
    path('liquidaciones/impugnar/<int:liquidacion_id>/', views.impugnar_liquidacion, name='impugnar_liquidacion'),
    path('liquidaciones/reporte/csv/', views.reporte_contabilidad_csv, name='guardias_reporte_csv'),
    path('liquidaciones/reporte/pdf/', views.reporte_contabilidad_pdf, name='guardias_reporte_pdf'),
    path(
    'registros/reporte/pdf/',
    views.reporte_diario_actividades_pdf,
    name='guardias_reporte_diario_pdf'
),
    path(
    'exportar-periodo/',
    exportar_revision_periodo,
    name='guardias_exportar_periodo',
),
]
