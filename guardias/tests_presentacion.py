from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from guardias.forms import AsignacionRapidaForm, GrupoTrabajoForm, RegistroActividadForm
from guardias.models import ReclamoActividad, RegistroActividad, TipoActividad
from guardias.presentacion import nombre_trabajador, orden_trabajadores
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class PresentacionGuardiasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(username='admin_demo_guardias', cedula='0000000900', is_superuser=True, is_staff=True)
        cls.personas = [Usuario.objects.create_user(username=f'demo_guardias_{i}', cedula=f'{i:010d}', first_name='Ana', last_name=apellido) for i, apellido in enumerate(['Zamora', 'álvarez', 'Núñez', 'Ñarváez', 'Ortega'], 901)]
        cls.oficina = LugarConsumo.objects.create(nombre='Oficina de prueba')
        cls.actividad = TipoActividad.objects.create(nombre='Archivo administrativo', valor=Decimal('1.00'))
        cls.fecha = date(2025, 1, 2)
        for persona in [cls.personas[0], cls.personas[1], cls.personas[1]]:
            RegistroActividad.objects.create(usuario=persona, tipo_actividad=cls.actividad, lugar=cls.oficina, fecha=cls.fecha, cantidad=1, valor_unitario=Decimal('1.00'), valor_total=Decimal('1.00'))

    def test_nombre_normalizado_sin_modificar_datos(self):
        persona = self.personas[1]
        self.assertEqual(nombre_trabajador(persona), 'ÁLVAREZ ANA')
        persona.refresh_from_db()
        self.assertEqual(persona.last_name, 'álvarez')

    def test_orden_espanol_y_desempate(self):
        ids = [p.pk for p in self.personas]
        apellidos = list(Usuario.objects.filter(pk__in=ids).order_by(*orden_trabajadores(), 'pk').values_list('last_name', flat=True))
        self.assertEqual(apellidos, ['álvarez', 'Núñez', 'Ñarváez', 'Ortega', 'Zamora'])

    def test_selectores_normalizados(self):
        for form, campo in [(RegistroActividadForm(), 'usuario'), (AsignacionRapidaForm(), 'trabajadores'), (GrupoTrabajoForm(), 'integrantes')]:
            with self.subTest(campo=campo):
                self.assertEqual(form.fields[campo].label_from_instance(self.personas[1]), 'ÁLVAREZ ANA')

    def test_registros_agrupados_y_colores(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('guardias_registros'), {'fecha': self.fecha.isoformat()})
        self.assertEqual(respuesta.status_code, 200)
        grupos = respuesta.context['grupos']
        self.assertEqual([g['usuario'].pk for g in grupos], [self.personas[1].pk, self.personas[0].pk])
        self.assertEqual([len(g['registros']) for g in grupos], [2, 1])
        self.assertContains(respuesta, 'ÁLVAREZ ANA')
        self.assertContains(respuesta, 'guardias-bloque guardias-tono-a', count=1)
        self.assertContains(respuesta, 'guardias-bloque guardias-tono-b', count=1)

    def test_reclamos_agrupados_y_colores(self):
        for persona in [self.personas[0], self.personas[1], self.personas[1]]:
            ReclamoActividad.objects.create(usuario=persona, mes=1, anio=2025, motivo='Consulta administrativa de prueba')
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('guardias_reclamos_admin'), {'mes': 1, 'anio': 2025})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual([r.usuario_id for r in respuesta.context['reclamos']], [self.personas[1].pk, self.personas[1].pk, self.personas[0].pk])
        self.assertContains(respuesta, '<tr class="guardias-tono-a">', count=2)
        self.assertContains(respuesta, '<tr class="guardias-tono-b">', count=1)

    def test_revision_quincenal_nombre_y_orden(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('guardias_revision'), {'mes': 1, 'anio': 2025})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual([fila['nombre_trabajador'] for fila in respuesta.context['resumen']], ['ÁLVAREZ ANA', 'ZAMORA ANA'])
