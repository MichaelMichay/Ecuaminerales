"""Pruebas de integración para ejecutar en ECUMINERALES tras migrar."""
from io import BytesIO
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import LugarHabilitado, RegistroProduccion, HistorialProduccion, fecha_actual


class ProduccionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        operador_rol = Rol.objects.create(nombre_rol='Locomotora')
        encargado_rol = Rol.objects.create(nombre_rol='Encargado')
        admin_rol = Rol.objects.create(nombre_rol='Administrador')
        for i, (nombre, rol) in enumerate([('operador', operador_rol), ('otro', operador_rol), ('encargado', encargado_rol), ('admin', admin_rol)], 1):
            setattr(cls, nombre, get_user_model().objects.create_user(username=nombre+'loc', cedula=f'{i:010}', telefono='0990000000', rol=rol, estado=True))
        cls.lugar = LugarConsumo.objects.create(nombre='Origen de prueba', estado=True)
        cls.otro_lugar = LugarConsumo.objects.create(nombre='No habilitado', estado=True)
        cls.config = LugarHabilitado.objects.create(lugar=cls.lugar, tipo='BUZON')
        cls.registro = RegistroProduccion.objects.create(operador=cls.operador, lugar=cls.lugar, cantidad=10)

    def datos(self, lugar=None):
        return {'fecha': fecha_actual().isoformat(), 'lugar': (lugar or self.lugar).pk, 'cantidad': 4, 'turno': '', 'observaciones': ''}

    def test_creacion_y_anulacion(self):
        self.client.force_login(self.operador)
        self.assertEqual(self.client.post(reverse('locomotora:panel'), self.datos()).status_code, 302)
        r = RegistroProduccion.objects.exclude(pk=self.registro.pk).get()
        self.assertEqual(r.lugar_id, self.lugar.pk)
        self.assertEqual(r.operador_id, self.operador.pk)
        self.assertEqual(self.client.post(reverse('locomotora:eliminar', args=[r.pk]), {'version': 0}).status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.estado, 'ANULADO')
        self.assertEqual(HistorialProduccion.objects.filter(registro=r).count(), 2)
        self.assertEqual(self.client.get(reverse('locomotora:panel')).context['total'], 10)

    def test_lugar_no_habilitado(self):
        self.client.force_login(self.operador)
        self.client.post(reverse('locomotora:panel'), self.datos(self.otro_lugar))
        self.assertEqual(RegistroProduccion.objects.count(), 1)

    def test_permisos(self):
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(reverse('locomotora:editar', args=[self.registro.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('locomotora:eliminar', args=[self.registro.pk]), {'version': 0}).status_code, 404)
        self.assertEqual(self.client.get(reverse('locomotora:administracion')).status_code, 403)
        self.assertEqual(self.client.get(reverse('locomotora:revisar', args=[self.registro.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('locomotora:excel')).status_code, 403)

    def test_validacion_diferencia_y_bloqueo(self):
        self.client.force_login(self.encargado)
        url = reverse('locomotora:revisar', args=[self.registro.pk])
        datos = {'version': 0, 'decision': 'VALIDADO', 'cantidad_validada': 8, 'motivo': ''}
        self.assertEqual(self.client.post(url, datos).status_code, 200)
        self.registro.refresh_from_db()
        self.assertEqual(self.registro.estado, 'PENDIENTE')
        datos['motivo'] = 'Diferencia comprobada'
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.registro.refresh_from_db()
        self.assertEqual(self.registro.cantidad, 10)
        self.assertEqual(self.registro.cantidad_validada, 8)
        self.assertEqual(self.registro.revisado_por_id, self.encargado.pk)
        self.assertEqual(self.client.get(reverse('locomotora:administracion')).context['total_validado'], 8)
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('locomotora:editar', args=[self.registro.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('locomotora:eliminar', args=[self.registro.pk]), {'version': 1}).status_code, 404)

    def test_version_antigua(self):
        self.client.force_login(self.operador)
        url = reverse('locomotora:editar', args=[self.registro.pk])
        datos = {**self.datos(), 'version': 0}
        self.client.post(url, datos)
        self.registro.refresh_from_db()
        self.assertEqual(self.registro.cantidad, 4)
        self.client.post(url, {**datos, 'cantidad': 7})
        self.registro.refresh_from_db()
        self.assertEqual(self.registro.cantidad, 4)

    def test_catalogo_maestro_no_se_desactiva(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('locomotora:alternar_origen', args=[self.config.pk]))
        self.lugar.refresh_from_db()
        self.config.refresh_from_db()
        self.assertTrue(self.lugar.estado)
        self.assertFalse(self.config.activo)

    def test_excel_admin(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('locomotora:excel'))
        self.assertEqual(respuesta.status_code, 200)
        libro = load_workbook(BytesIO(respuesta.content))
        self.assertEqual(libro['Producción']['D2'].value, self.lugar.pk)
        self.assertEqual(libro['Producción']['F2'].value, 10)
        self.assertEqual(libro['Resumen']['D3'].value, 0)
        libro.close()
