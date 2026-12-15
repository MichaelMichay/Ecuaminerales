from django.urls import path
from . import views, economia, integracion_economica, ajustes, tarifas, pesos, checklist as chequeo

app_name = 'locomotora'
urlpatterns = [
    path('', views.panel, name='panel'),
    path('editar/<int:pk>/', views.editar, name='editar'),
    path('eliminar/<int:pk>/', views.eliminar, name='eliminar'),
    path('administracion/', views.administracion, name='administracion'),
    path('administracion/revisar/<int:pk>/', views.revisar, name='revisar'),
    path('administracion/excel/', views.excel, name='excel'),
    path('administracion/origenes/', views.origenes, name='origenes'),
    path('administracion/origenes/<int:pk>/estado/', views.alternar_origen, name='alternar_origen'),
    path('administracion/preliquidacion/', economia.preliquidacion, name='preliquidacion'),
    path('administracion/transferencia/', integracion_economica.transferencia, name='transferencia'),
    path('administracion/ajuste/<int:pk>/', ajustes.ajuste, name='ajuste'),
    path('administracion/tarifas/', tarifas.tarifas, name='tarifas'),
    path('administracion/pesos/', pesos.pesos, name='pesos'),
    path('administracion/pesos/excel/', pesos.pesos_excel, name='pesos_excel'),
    path('administracion/pesos/<int:pk>/', pesos.peso_detalle, name='peso_detalle'),
    path('checklist/', chequeo.checklist, name='checklist'),
    path('checklist/nuevo/', chequeo.checklist_nuevo, name='checklist_nuevo'),
    path('checklist/<int:pk>/', chequeo.checklist_detalle, name='checklist_detalle'),
    path('administracion/checklist/', chequeo.checklist_admin, name='checklist_admin'),
    path('administracion/checklist/<int:pk>/', chequeo.checklist_recibir, name='checklist_recibir'),
    path('salir/', views.salir, name='salir'),
]
