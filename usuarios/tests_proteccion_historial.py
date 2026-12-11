from django.contrib.auth import get_user_model
from django.db import models
from django.db.models.deletion import ProtectedError
from django.test import TestCase, Client
from django.urls import reverse
from guardias.models import RegistroActividad, LiquidacionMensual
from reportes.models import Auditoria, Notificacion
from usuarios.models import Rol


class ProteccionHistorialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Usuario = get_user_model()
        administrador = Rol.objects.create(nombre_rol='Administrador')
        trabajador = Rol.objects.create(nombre_rol='Trabajador')
        cls.admin = Usuario.objects.create(username='admin_historial', cedula='9000000001', telefono='0000000000', rol=administrador)
        cls.persona = Usuario.objects.create(username='persona_historial', cedula='9000000002', telefono='0000000000', rol=trabajador)
        cls.otro_admin = Usuario.objects.create(username='otro_admin_historial', cedula='9000000003', telefono='0000000000', rol=administrador)
        cls.evento = Auditoria.objects.create(usuario=cls.persona, accion='PRUEBA', descripcion='Historial administrativo ficticio')

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('eliminar_usuario', args=[self.persona.pk])

    def test_relaciones_protegidas(self):
        for modelo in (Auditoria, RegistroActividad, LiquidacionMensual):
            with self.subTest(modelo=modelo.__name__):
                self.assertIs(modelo._meta.get_field('usuario').remote_field.on_delete, models.PROTECT)
        self.assertIs(Notificacion._meta.get_field('usuario').remote_field.on_delete, models.CASCADE)

    def test_auditoria_impide_borrado_orm(self):
        with self.assertRaises(ProtectedError):
            self.persona.delete()
        self.assertTrue(Auditoria.objects.filter(pk=self.evento.pk).exists())

    def test_get_no_modifica(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.estado)
        self.assertTrue(self.persona.is_active)

    def test_post_conserva_usuario_e_historial(self):
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.persona.refresh_from_db()
        self.assertFalse(self.persona.estado)
        self.assertFalse(self.persona.is_active)
        self.assertTrue(Auditoria.objects.filter(pk=self.evento.pk, usuario=self.persona).exists())
        self.assertEqual(Auditoria.objects.filter(usuario=self.admin, accion='DESACTIVACIÓN DE USUARIO').count(), 1)
        self.client.post(self.url)
        self.assertEqual(Auditoria.objects.filter(usuario=self.admin, accion='DESACTIVACIÓN DE USUARIO').count(), 1)

    def test_csrf_requerido(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        self.assertEqual(cliente.post(self.url).status_code, 403)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.is_active)

    def test_no_autorizado(self):
        self.client.force_login(self.persona)
        self.assertEqual(self.client.post(self.url).status_code, 403)

    def test_protege_administradores(self):
        for cuenta in (self.admin, self.otro_admin):
            self.assertEqual(self.client.post(reverse('eliminar_usuario', args=[cuenta.pk])).status_code, 302)
            cuenta.refresh_from_db()
            self.assertTrue(cuenta.is_active)
            self.assertTrue(cuenta.estado)

    def test_usuario_inexistente(self):
        self.assertEqual(self.client.post(reverse('eliminar_usuario', args=[99999999])).status_code, 404)
