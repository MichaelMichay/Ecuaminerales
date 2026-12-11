from secrets import token_urlsafe

from django.contrib.auth import authenticate, get_user
from django.test import Client, TestCase
from django.urls import reverse

from usuarios.models import Rol, Usuario


class RevocacionSesionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.clave = token_urlsafe(24)
        rol = Rol.objects.create(nombre_rol='Trabajador')
        admin_rol = Rol.objects.create(nombre_rol='Administrador')
        cls.persona = Usuario.objects.create_user(username='sesion_demo', cedula='9000000201', telefono='0900000201', rol=rol, password=cls.clave)
        cls.otra = Usuario.objects.create_user(username='sesion_otra', cedula='9000000202', telefono='0900000202', rol=rol, password=cls.clave)
        cls.admin = Usuario.objects.create_user(username='sesion_admin', cedula='9000000203', telefono='0900000203', rol=admin_rol, password=cls.clave)

    def conectado(self, cliente):
        return get_user(cliente.get(reverse('login')).wsgi_request).is_authenticated

    def estado(self, activo):
        self.persona.refresh_from_db()
        self.persona.estado = activo
        self.persona.is_active = activo
        self.persona.save(update_fields=['estado', 'is_active'])

    def editar(self, cliente, activo):
        datos = {'username': self.persona.username, 'email': 'demo@example.com',
                 'telefono': self.persona.telefono, 'rol': self.persona.rol_id}
        if activo:
            datos['estado'] = 'on'
        return cliente.post(reverse('editar_usuario', args=[self.persona.pk]), datos)

    def test_sesion_antigua_no_revive_sin_solicitudes_intermedias(self):
        self.client.force_login(self.persona)
        self.assertTrue(self.conectado(self.client))
        self.estado(False)
        self.estado(True)
        self.assertFalse(self.conectado(self.client))

    def test_dos_sesiones_revocadas_y_nuevo_login_permitido(self):
        otro = Client()
        self.client.force_login(self.persona)
        otro.force_login(self.persona)
        self.estado(False)
        self.estado(True)
        self.assertFalse(self.conectado(self.client))
        self.assertFalse(self.conectado(otro))
        self.assertTrue(self.client.login(username=self.persona.username, password=self.clave))
        self.assertTrue(self.conectado(self.client))

    def test_sesion_de_otro_usuario_intacta(self):
        self.client.force_login(self.otra)
        self.estado(False)
        self.estado(True)
        self.assertTrue(self.conectado(self.client))

    def test_cambio_perfil_no_revoca(self):
        self.estado(False)
        self.estado(True)
        self.client.force_login(self.persona)
        anterior = self.persona.version_sesion
        self.persona.email = 'perfil@example.com'
        self.persona.save()
        self.persona.refresh_from_db()
        self.assertEqual(self.persona.version_sesion, anterior)
        self.assertTrue(self.conectado(self.client))

    def test_cambio_estado_django_revoca(self):
        self.client.force_login(self.persona)
        for valor in (False, True):
            self.persona.refresh_from_db()
            self.persona.is_active = valor
            self.persona.save(update_fields=['is_active'])
        self.assertFalse(self.conectado(self.client))

    def test_boton_y_edicion_revocan_sesion(self):
        self.client.force_login(self.persona)
        administrador = Client()
        administrador.force_login(self.admin)
        self.assertEqual(administrador.post(reverse('eliminar_usuario', args=[self.persona.pk])).status_code, 302)
        self.assertEqual(self.editar(administrador, True).status_code, 302)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.estado and self.persona.is_active)
        self.assertFalse(self.conectado(self.client))
        self.assertIsNotNone(authenticate(username=self.persona.username, password=self.clave))

    def test_edicion_desactiva_y_reactiva(self):
        self.client.force_login(self.persona)
        administrador = Client()
        administrador.force_login(self.admin)
        self.assertEqual(self.editar(administrador, False).status_code, 302)
        self.assertEqual(self.editar(administrador, True).status_code, 302)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.estado and self.persona.is_active)
        self.assertFalse(self.conectado(self.client))

    def test_cambio_contrasena_sigue_revocando(self):
        self.estado(False)
        self.estado(True)
        self.client.force_login(self.persona)
        self.persona.set_password(token_urlsafe(24))
        self.persona.save(update_fields=['password'])
        self.assertFalse(self.conectado(self.client))
