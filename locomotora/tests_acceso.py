"""Pruebas adicionales del aislamiento entre módulos."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from usuarios.models import Rol


class AislamientoLocomotoraTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (atributo, nombre_rol) in enumerate([
            ('operador', 'Locomotora'),
            ('encargado', 'Encargado'),
            ('admin', 'Administrador'),
        ], 1):
            rol, _ = Rol.objects.get_or_create(nombre_rol=nombre_rol)
            setattr(cls, atributo, get_user_model().objects.create_user(
                username=f'aislamiento_loc_{i}', cedula=f'98765432{i:02d}',
                telefono='0990000000', rol=rol, estado=True,
            ))

    def test_redireccion_operador(self):
        self.client.force_login(self.operador)
        self.assertRedirects(self.client.get(reverse('dashboard')),
                             reverse('locomotora:panel'), fetch_redirect_response=False)

        self.assertRedirects(self.client.get('/'), reverse('locomotora:panel'), fetch_redirect_response=False)

    def test_ingresos_propios_operador(self):
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('mis_ingresos')).status_code, 200)
        self.assertEqual(self.client.post(reverse('mis_ingresos')).status_code, 403)

    def test_encargado_conserva_guardias(self):
        self.client.force_login(self.encargado)
        self.assertEqual(self.client.get(reverse('guardias_registros')).status_code, 200)
        self.assertEqual(self.client.get(reverse('locomotora:administracion')).status_code, 200)
        self.assertEqual(self.client.get(reverse('locomotora:excel')).status_code, 200)
    
    def test_otros_modulos_bloqueados(self):
        self.client.force_login(self.operador)
        for nombre in ('usuarios', 'inventario', 'guardias_registros', 'mi_perfil'):
            with self.subTest(ruta=nombre):
                self.assertEqual(self.client.get(reverse(nombre)).status_code, 403)
                self.assertEqual(self.client.post(reverse(nombre)).status_code, 403)

    def test_operador_no_accede_administracion(self):
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('locomotora:administracion')).status_code, 403)

    def test_encargado_no_configura_lugares(self):
        self.client.force_login(self.encargado)
        self.assertEqual(self.client.get(reverse('locomotora:origenes')).status_code, 403)

    def test_administrador_conserva_acceso(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('locomotora:origenes')).status_code, 200)

    def test_cierre_sesion(self):
        for usuario in (self.operador, self.encargado):
            self.client.force_login(usuario)
            self.assertRedirects(self.client.post(reverse('locomotora:salir')),
                                 reverse('login'), fetch_redirect_response=False)
            self.assertNotIn('_auth_user_id', self.client.session)
