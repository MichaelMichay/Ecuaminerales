from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from guardias.models import HistorialActividad, LiquidacionMensual, RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class AnulacionAsistenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(username='admin_asistencia_demo', cedula='0000000801', is_superuser=True, is_staff=True)
        cls.persona = Usuario.objects.create_user(username='persona_asistencia_demo', cedula='0000000802', first_name='Ana', last_name='Alvarez')
        cls.otra = Usuario.objects.create_user(username='otra_asistencia_demo', cedula='0000000803')
        cls.lugar = LugarConsumo.objects.create(nombre='Oficina de prueba')
        cls.actividad = TipoActividad.objects.create(nombre='Archivo de oficina', valor=Decimal('10.00'))
        cls.falta = TipoActividad.objects.create(nombre='Falta', valor=Decimal('0.00'))
        cls.fecha = date(2025, 1, 2)

    def setUp(self):
        self.client.force_login(self.admin)

    def crear(self, actividad=None, estado='CONFIRMADA'):
        tipo = actividad or self.actividad
        return RegistroActividad.objects.create(usuario=self.persona, tipo_actividad=tipo, lugar=self.lugar, fecha=self.fecha, cantidad=1, valor_unitario=tipo.valor, valor_total=tipo.valor, estado=estado)

    def datos(self, tipo=None, fecha=None):
        return {'usuario': self.persona.pk, 'tipo_actividad': (tipo or self.actividad).pk, 'lugar': self.lugar.pk, 'fecha': (fecha or self.fecha).isoformat(), 'cantidad': '1', 'observacion': ''}

    def anular(self, registro, motivo='Error de asignacion'):
        return self.client.post(reverse('guardias_anular_registro', args=[registro.pk]), {'motivo': motivo})

    def test_anula_confirmada_y_conserva_historial(self):
        r = self.crear()
        self.assertEqual(self.anular(r).status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.estado, 'ANULADA')
        self.assertEqual(r.valor_total, Decimal('10.00'))
        h = HistorialActividad.objects.get(registro=r, accion='ANULACION')
        self.assertEqual(h.actor, self.admin)
        self.assertIn('Error de asignacion', h.detalle)
        self.anular(r)
        self.assertEqual(HistorialActividad.objects.filter(registro=r, accion='ANULACION').count(), 1)
        respuesta = self.client.get(reverse('guardias_registros'), {'fecha': self.fecha.isoformat()})
        self.assertEqual(respuesta.context['total_registros'], 0)
        self.assertEqual(respuesta.context['total_registrado'], Decimal('0.00'))
        self.assertContains(respuesta, 'Historial de actividades anuladas')

    def test_sin_motivo_no_anula(self):
        r = self.crear()
        self.anular(r, '   ')
        r.refresh_from_db()
        self.assertEqual(r.estado, 'CONFIRMADA')

    def test_solo_post_y_responsable(self):
        r = self.crear()
        self.assertEqual(self.client.get(reverse('guardias_anular_registro', args=[r.pk])).status_code, 405)
        self.client.force_login(self.persona)
        self.assertEqual(self.anular(r).status_code, 403)
        r.refresh_from_db()
        self.assertEqual(r.estado, 'CONFIRMADA')

    def test_no_anula_periodo_liquidado(self):
        r = self.crear()
        LiquidacionMensual.objects.create(usuario=self.persona, mes=1, anio=2025, estado='ABIERTA')
        self.anular(r)
        r.refresh_from_db()
        self.assertEqual(r.estado, 'CONFIRMADA')

    def test_falta_bloquea_registro_individual(self):
        self.crear(self.falta)
        respuesta = self.client.post(reverse('registrar_actividad'), self.datos())
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('tipo_actividad', respuesta.context['form'].errors)
        self.assertEqual(RegistroActividad.objects.count(), 1)

    def test_actividad_bloquea_falta(self):
        self.crear()
        respuesta = self.client.post(reverse('registrar_actividad'), self.datos(self.falta))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(RegistroActividad.objects.count(), 1)

    def test_grupo_no_crea_registros_parciales(self):
        self.crear(self.falta)
        datos = self.datos()
        datos.pop('usuario')
        datos.update(trabajadores=[self.persona.pk, self.otra.pk], permitir_duplicados='si')
        respuesta = self.client.post(reverse('guardias_registro_rapido'), datos)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('trabajadores', respuesta.context['form'].errors)
        self.assertEqual(RegistroActividad.objects.count(), 1)

    def test_falta_anulada_permite_actividad(self):
        r = self.crear(self.falta)
        self.anular(r)
        respuesta = self.client.post(reverse('registrar_actividad'), self.datos())
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(RegistroActividad.objects.filter(estado='CONFIRMADA').count(), 1)

    def test_falta_otra_fecha_no_bloquea(self):
        self.crear(self.falta)
        respuesta = self.client.post(reverse('registrar_actividad'), self.datos(fecha=date(2025, 1, 3)))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(RegistroActividad.objects.count(), 2)

    def test_no_edita_anulada(self):
        r = self.crear()
        self.anular(r)
        respuesta = self.client.post(reverse('guardias_editar_registro', args=[r.pk]), self.datos())
        self.assertEqual(respuesta.status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.estado, 'ANULADA')

    def test_edicion_no_permite_conflicto(self):
        r = self.crear()
        self.crear(self.falta)
        respuesta = self.client.post(reverse('guardias_editar_registro', args=[r.pk]), self.datos())
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('tipo_actividad', respuesta.context['form'].errors)

    def test_ingresos_excluye_anuladas(self):
        r = self.crear()
        self.anular(r)
        self.client.force_login(self.persona)
        respuesta = self.client.get(reverse('mis_ingresos'), {'mes': 1, 'anio': 2025})
        self.assertEqual(respuesta.context['total_generado'], Decimal('0.00'))
        self.assertEqual(respuesta.context['total_actividades'], 0)
        self.assertContains(respuesta, 'Actividades anuladas')
