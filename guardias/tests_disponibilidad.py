from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from guardias.models import RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class DisponibilidadAsistenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(username='admin_disponibilidad_demo', cedula='0000000811', is_superuser=True, is_staff=True)
        cls.persona = Usuario.objects.create_user(username='persona_disponibilidad_demo', cedula='0000000812')
        cls.otra = Usuario.objects.create_user(username='otra_disponibilidad_demo', cedula='0000000813')
        cls.lugar = LugarConsumo.objects.create(nombre='Oficina de prueba')
        cls.actividad = TipoActividad.objects.create(nombre='Archivo de oficina', valor=Decimal('10.00'))
        cls.falta = TipoActividad.objects.create(nombre='Falta', valor=Decimal('0.00'))
        cls.fecha = date(2025, 1, 2)

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('guardias_disponibilidad')

    def crear(self, tipo=None, estado='CONFIRMADA'):
        tipo = tipo or self.falta
        return RegistroActividad.objects.create(usuario=self.persona, tipo_actividad=tipo, lugar=self.lugar, fecha=self.fecha, cantidad=1, valor_unitario=tipo.valor, valor_total=tipo.valor, estado=estado)

    def consultar(self, tipo=None, fecha=None, **extra):
        return self.client.get(self.url, {'fecha': (fecha or self.fecha).isoformat(), 'actividad': (tipo or self.actividad).pk, **extra})

    def test_falta_vigente(self):
        self.crear()
        r = self.consultar()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'incompatibles': {str(self.persona.pk): 'FALTA REGISTRADA'}})
        self.assertIn('no-store', r['Cache-Control'])
        self.assertEqual(RegistroActividad.objects.count(), 1)

    def test_falta_otra_fecha(self):
        self.crear()
        self.assertEqual(self.consultar(fecha=date(2025, 1, 3)).json()['incompatibles'], {})

    def test_anulada_y_rechazada_no_bloquean(self):
        self.crear(estado='ANULADA')
        self.crear(estado='RECHAZADA')
        self.assertEqual(self.consultar().json()['incompatibles'], {})

    def test_pendiente_e_impugnada_bloquean(self):
        for estado in ('PENDIENTE', 'IMPUGNADA'):
            with self.subTest(estado=estado):
                r = self.crear(estado=estado)
                self.assertIn(str(self.persona.pk), self.consultar().json()['incompatibles'])
                r.delete()

    def test_actividad_bloquea_falta(self):
        self.crear(self.actividad)
        self.assertEqual(self.consultar(self.falta).json()['incompatibles'], {str(self.persona.pk): 'ACTIVIDAD REGISTRADA'})
        self.assertEqual(self.consultar().json()['incompatibles'], {})

    def test_edicion_excluye_solo_registro_actual(self):
        r = self.crear()
        self.assertEqual(self.consultar(excluir=r.pk).json()['incompatibles'], {})
        self.crear()
        self.assertIn(str(self.persona.pk), self.consultar(excluir=r.pk).json()['incompatibles'])

    def test_no_autorizado_y_anonimo(self):
        self.client.force_login(self.persona)
        self.assertEqual(self.consultar().status_code, 403)
        self.client.logout()
        self.assertEqual(self.consultar().status_code, 302)

    def test_parametros_invalidos_y_metodo(self):
        self.assertEqual(self.client.get(self.url, {'fecha': 'invalida', 'actividad': 'x'}).status_code, 400)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_inactivo_no_aparece(self):
        self.crear()
        self.persona.is_active = False
        self.persona.save(update_fields=['is_active'])
        self.assertEqual(self.consultar().json()['incompatibles'], {})
