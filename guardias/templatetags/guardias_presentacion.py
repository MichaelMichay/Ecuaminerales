from django import template
from guardias.presentacion import nombre_trabajador

register = template.Library()
register.filter('nombre_trabajador', nombre_trabajador)
