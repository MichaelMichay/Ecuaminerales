
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from django.urls import reverse

from reportes.models import Auditoria
from usuarios.models import Rol, Usuario


class PruebasPerfilUsuario(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.rol = Rol.objects.create(
            nombre_rol='Trabajador de prueba'
        )

        cls.password_original = 'PruebaPerfil2026!'
        cls.password_nueva = 'NuevaPrueba2026!'

        cls.usuario = Usuario.objects.create_user(
            username='usuario_prueba',
            password=cls.password_original,
            first_name='USUARIO',
            last_name='PRUEBA',
            cedula='0000000001',
            telefono='0900000001',
            email='usuario@example.test',
            rol=cls.rol,
            estado=True,
            is_active=True
        )

    def setUp(self):

        self.url = reverse('mi_perfil')
        self.client.force_login(self.usuario)

    # ==================================================
    # MÉTODOS AUXILIARES
    # ==================================================

    def datos_validos(self, **cambios):

        datos = {
            'email': self.usuario.email,
            'telefono': self.usuario.telefono,
            'nueva_password': '',
        }

        datos.update(cambios)

        return datos

    def actualizar_perfil(self, **cambios):

        return self.client.post(
            self.url,
            self.datos_validos(**cambios)
        )

    # ==================================================
    # PRUEBAS DE ACCESO
    # ==================================================

    def test_usuario_autenticado_puede_acceder(self):

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

        self.assertTemplateUsed(
            respuesta,
            'usuarios/mi_perfil.html'
        )

    def test_usuario_sin_sesion_no_puede_acceder(self):

        self.client.logout()

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 302)

        parametros = parse_qs(
            urlsplit(respuesta.url).query
        )

        self.assertEqual(
            parametros.get('next'),
            [self.url]
        )

    def test_formulario_contiene_campos_permitidos(self):

        respuesta = self.client.get(self.url)

        formulario = respuesta.context['form']

        self.assertEqual(
            set(formulario.fields),
            {
                'email',
                'telefono',
                'nueva_password',
            }
        )

    # ==================================================
    # PRUEBAS DE ACTUALIZACIÓN
    # ==================================================

    def test_actualizar_correo(self):

        respuesta = self.actualizar_perfil(
            email='nuevo@example.test'
        )

        self.assertRedirects(
            respuesta,
            self.url,
            fetch_redirect_response=False
        )

        self.usuario.refresh_from_db()

        self.assertEqual(
            self.usuario.email,
            'nuevo@example.test'
        )

    def test_actualizar_telefono(self):

        respuesta = self.actualizar_perfil(
            telefono='0900000002'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.usuario.refresh_from_db()

        self.assertEqual(
            self.usuario.telefono,
            '0900000002'
        )

    def test_rechazar_telefono_invalido(self):

        telefono_anterior = self.usuario.telefono

        respuesta = self.actualizar_perfil(
            telefono='123'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertIn(
            'telefono',
            respuesta.context['form'].errors
        )

        self.usuario.refresh_from_db()

        self.assertEqual(
            self.usuario.telefono,
            telefono_anterior
        )

    def test_conservar_nombre_de_usuario(self):

        username_anterior = self.usuario.username

        respuesta = self.actualizar_perfil(
            username='otro_usuario'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.usuario.refresh_from_db()

        self.assertEqual(
            self.usuario.username,
            username_anterior
        )

    # ==================================================
    # PRUEBAS DE CONTRASEÑA
    # ==================================================

    def test_actualizar_password(self):

        respuesta = self.actualizar_perfil(
            nueva_password=self.password_nueva
        )

        self.assertEqual(respuesta.status_code, 302)

        self.usuario.refresh_from_db()

        self.assertTrue(
            self.usuario.check_password(
                self.password_nueva
            )
        )

        self.assertFalse(
            self.usuario.check_password(
                self.password_original
            )
        )

    def test_rechazar_password_corta(self):

        respuesta = self.actualizar_perfil(
            nueva_password='123'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertIn(
            'nueva_password',
            respuesta.context['form'].errors
        )

        self.usuario.refresh_from_db()

        self.assertTrue(
            self.usuario.check_password(
                self.password_original
            )
        )

    def test_conservar_sesion_al_cambiar_password(self):

        respuesta = self.actualizar_perfil(
            nueva_password=self.password_nueva
        )

        self.assertEqual(respuesta.status_code, 302)

        respuesta_perfil = self.client.get(self.url)

        self.assertEqual(
            respuesta_perfil.status_code,
            200
        )

        self.assertTrue(
            respuesta_perfil.wsgi_request.user
            .is_authenticated
        )

    # ==================================================
    # PRUEBAS DE AUDITORÍA E INTEGRIDAD
    # ==================================================

    def test_actualizacion_genera_auditoria(self):

        cantidad_anterior = Auditoria.objects.filter(
            usuario=self.usuario,
            accion='ACTUALIZACIÓN DE PERFIL'
        ).count()

        respuesta = self.actualizar_perfil(
            email='auditoria@example.test'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.assertEqual(
            Auditoria.objects.filter(
                usuario=self.usuario,
                accion='ACTUALIZACIÓN DE PERFIL'
            ).count(),
            cantidad_anterior + 1
        )

    def test_datos_invalidos_no_modifican_perfil(self):

        correo_anterior = self.usuario.email
        telefono_anterior = self.usuario.telefono

        auditorias_anteriores = Auditoria.objects.filter(
            usuario=self.usuario
        ).count()

        respuesta = self.actualizar_perfil(
            email='correo-invalido',
            telefono='0900000003'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertIn(
            'email',
            respuesta.context['form'].errors
        )

        self.usuario.refresh_from_db()

        self.assertEqual(
            self.usuario.email,
            correo_anterior
        )

        self.assertEqual(
            self.usuario.telefono,
            telefono_anterior
        )

        self.assertEqual(
            Auditoria.objects.filter(
                usuario=self.usuario
            ).count(),
            auditorias_anteriores
        )
