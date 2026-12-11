from secrets import token_urlsafe
from unittest.mock import patch

from django.contrib.auth import authenticate, get_user
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.urls import reverse

from usuarios.models import Rol, Usuario
from reportes.models import Auditoria


class SeguridadUsuariosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.clave = token_urlsafe(24)
        cls.rol = Rol.objects.create(nombre_rol='Trabajador')
        cls.rol_admin = Rol.objects.create(nombre_rol='Administrador')
        cls.persona = Usuario.objects.create_user(
            username='seguridad_demo', cedula='0000000911',
            telefono='0900000001', rol=cls.rol, password=cls.clave,
        )
        cls.admin = Usuario.objects.create_user(
            username='seguridad_admin_demo', cedula='0000000912',
            telefono='0900000002', rol=cls.rol_admin, password=cls.clave,
        )

    def autenticar(self):
        return authenticate(username=self.persona.username, password=self.clave)

    def cambiar(self, **kwargs):
        Usuario.objects.filter(pk=self.persona.pk).update(**kwargs)
        self.persona.refresh_from_db()

    def editar(self, activo):
        self.client.force_login(self.admin)
        datos = {'username': self.persona.username, 'email': 'demo@example.com',
                 'telefono': self.persona.telefono, 'rol': self.rol.pk}
        if activo:
            datos['estado'] = 'on'
        return self.client.post(reverse('editar_usuario', args=[self.persona.pk]), datos)

    def test_ambos_activos(self):
        self.assertEqual(self.autenticar(), self.persona)

    def test_estado_administrativo_inactivo(self):
        self.cambiar(estado=False)
        self.assertIsNone(self.autenticar())

    def test_estado_django_inactivo(self):
        self.cambiar(is_active=False)
        self.assertIsNone(self.autenticar())

    def test_ambos_inactivos(self):
        self.cambiar(estado=False, is_active=False)
        self.assertIsNone(self.autenticar())

    def test_sesion_deja_de_autenticar_al_desactivar(self):
        self.assertTrue(self.client.login(username=self.persona.username, password=self.clave))
        self.cambiar(estado=False)
        respuesta = self.client.get(reverse('login'))
        self.assertIsInstance(get_user(respuesta.wsgi_request), AnonymousUser)

    def test_login_sin_rol_no_crea_sesion(self):
        self.cambiar(rol=None)
        respuesta = self.client.post(reverse('login'), {
            'username': self.persona.username, 'password': self.clave,
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_edicion_desactiva_ambos_y_audita(self):
        self.assertEqual(self.editar(False).status_code, 302)
        self.persona.refresh_from_db()
        self.assertFalse(self.persona.estado)
        self.assertFalse(self.persona.is_active)
        self.assertTrue(Auditoria.objects.filter(usuario=self.admin, accion='EDICIÓN DE USUARIO').exists())

    def test_reactivacion_administrativa_explicita(self):
        self.cambiar(estado=False, is_active=False)
        self.assertEqual(self.editar(True).status_code, 302)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.estado and self.persona.is_active)

    def test_edicion_no_reactiva_django_por_accidente(self):
        self.cambiar(is_active=False)
        self.assertEqual(self.editar(True).status_code, 302)
        self.persona.refresh_from_db()
        self.assertFalse(self.persona.is_active)

    def test_usuario_inexistente_devuelve_404(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('editar_usuario', args=[99999999])).status_code, 404)

    def test_error_auditoria_revierte_edicion(self):
        with patch('usuarios.views.Auditoria.objects.create', side_effect=RuntimeError('Prueba de rollback')):
            with self.assertRaises(RuntimeError):
                self.editar(False)
        self.persona.refresh_from_db()
        self.assertTrue(self.persona.estado and self.persona.is_active)
