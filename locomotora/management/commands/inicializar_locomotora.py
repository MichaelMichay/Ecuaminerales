"""Crea los roles necesarios sin crear ni modificar lugares maestros."""
from django.core.management.base import BaseCommand
from django.db import transaction
from usuarios.models import Rol
from locomotora.permisos import ROL_OPERADOR


class Command(BaseCommand):
    help = 'Crea roles de locomotora. Los lugares se habilitan desde el panel.'

    @transaction.atomic
    def handle(self, *args, **options):
        for nombre in (ROL_OPERADOR,):
            if not Rol.objects.filter(nombre_rol=nombre).exists():
                Rol.objects.create(nombre_rol=nombre)
        self.stdout.write(self.style.SUCCESS('Rol Locomotora preparado. Se conserva el rol Encargado existente. No se crearon lugares ni pagos.'))
