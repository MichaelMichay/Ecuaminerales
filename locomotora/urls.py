from django.urls import path
from . import economia
from . import integracion_economica
from . import views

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
    path('salir/', views.salir, name='salir'),
    path(
    'administracion/preliquidacion/',
    economia.preliquidacion,
    name='preliquidacion'
),
   # Incorporación económica de producción validada.
path(
    'administracion/transferencia/',
    integracion_economica.transferencia,
    name='transferencia'
), 
]
