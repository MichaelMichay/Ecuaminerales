from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from reportlab.pdfgen.canvas import Canvas

from publico.models import Comunicado, Documento
from reportes.models import Auditoria
from usuarios.models import Rol, Usuario


class PruebasPortalPublico(TestCase):
    """Pruebas con datos ficticios y archivos aislados de los reales."""

    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()

        rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )
        rol_visitante, _ = Rol.objects.get_or_create(
            nombre_rol='Usuario de prueba portal'
        )

        cls.admin = Usuario.objects.create_user(
            username='admin_portal_prueba',
            cedula='0000000041',
            first_name='ADMIN',
            last_name='PRUEBA',
            rol=rol_admin,
            estado=True,
            is_active=True,
            telefono='0900000041',
        )
        cls.usuario = Usuario.objects.create_user(
            username='usuario_portal_prueba',
            cedula='0000000042',
            first_name='USUARIO',
            last_name='PRUEBA',
            rol=rol_visitante,
            estado=True,
            is_active=True,
            telefono='0900000042',
        )

        cls.publicado = Comunicado.objects.create(
            titulo='Comunicado publico de prueba',
            resumen='Resumen publico ficticio',
            contenido='Contenido publico ficticio',
            fecha_publicacion=hoy,
            publicado=True,
        )
        cls.oculto = Comunicado.objects.create(
            titulo='Comunicado oculto de prueba',
            resumen='Resumen no publicado',
            fecha_publicacion=hoy,
            publicado=False,
        )
        cls.futuro = Comunicado.objects.create(
            titulo='Comunicado futuro de prueba',
            resumen='Resumen programado',
            fecha_publicacion=hoy + timedelta(days=30),
            publicado=True,
        )

    def setUp(self):
        # El FileField usa almacenamiento personalizado: aislarlo
        # directamente, sin depender de MEDIA_ROOT.
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)

        almacen = FileSystemStorage(location=temporal.name)
        campo = Documento._meta.get_field('archivo')
        parche = patch.object(campo, 'storage', almacen)
        parche.start()
        self.addCleanup(parche.stop)

    def crear_documento(self, publicado=True):
        buffer = BytesIO()
        pdf = Canvas(buffer)
        pdf.drawString(40, 750, 'Documento ficticio para pruebas')
        pdf.showPage()
        pdf.save()
        contenido = buffer.getvalue()

        documento = Documento(
            titulo='Documento de prueba',
            publicado=publicado,
            tamano=len(contenido),
        )
        documento.archivo.save(
            'documento_prueba.pdf',
            ContentFile(contenido),
            save=False,
        )
        documento.save()
        return documento, contenido

    def datos_comunicado(self, **cambios):
        datos = {
            'titulo': 'Nuevo comunicado ficticio',
            'resumen': 'Resumen de prueba',
            'contenido': 'Contenido de prueba',
            'fecha_publicacion': timezone.localdate().isoformat(),
            'documento': '',
            'publicado': 'on',
        }
        datos.update(cambios)
        return datos

    # Acceso publico y reglas de publicacion

    def test_inicio_sin_autenticacion(self):
        respuesta = self.client.get(reverse('publico:inicio'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'publico/inicio.html')

    def test_inicio_muestra_solo_comunicados_y_documentos_publicados(self):
        documento_publico, _ = self.crear_documento(True)
        documento_oculto, _ = self.crear_documento(False)

        respuesta = self.client.get(reverse('publico:inicio'))
        self.assertEqual(respuesta.status_code, 200)
        comunicados = set(respuesta.context['comunicados'])
        documentos = set(respuesta.context['documentos'])

        self.assertIn(self.publicado, comunicados)
        self.assertNotIn(self.oculto, comunicados)
        self.assertNotIn(self.futuro, comunicados)
        self.assertIn(documento_publico, documentos)
        self.assertNotIn(documento_oculto, documentos)

    def test_comunicado_publicado_disponible(self):
        respuesta = self.client.get(
            reverse('publico:comunicado', args=[self.publicado.pk])
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'publico/comunicado.html')
        self.assertEqual(respuesta.context['c'], self.publicado)
        self.assertContains(respuesta, self.publicado.titulo)

    def test_comunicados_ocultos_y_futuros_no_disponibles(self):
        for comunicado in (self.oculto, self.futuro):
            with self.subTest(comunicado=comunicado.pk):
                respuesta = self.client.get(
                    reverse('publico:comunicado', args=[comunicado.pk])
                )
                self.assertEqual(respuesta.status_code, 404)

    def test_comunicado_inexistente(self):
        respuesta = self.client.get(
            reverse('publico:comunicado', args=[999999999])
        )
        self.assertEqual(respuesta.status_code, 404)

    # Documentos de prueba: no se usa el almacen real.

    def test_documento_publicado_se_visualiza(self):
        documento, contenido = self.crear_documento()
        respuesta = self.client.get(
            reverse('publico:documento_ver', args=[documento.pk])
        )
        try:
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta['Content-Type'], 'application/pdf')
            self.assertTrue(respuesta['Content-Disposition'].startswith('inline'))
            self.assertEqual(respuesta['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(b''.join(respuesta.streaming_content), contenido)
        finally:
            respuesta.close()

    def test_documento_publicado_se_descarga(self):
        documento, contenido = self.crear_documento()
        respuesta = self.client.get(
            reverse('publico:documento_descargar', args=[documento.pk])
        )
        try:
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta['Content-Type'], 'application/pdf')
            self.assertTrue(respuesta['Content-Disposition'].startswith('attachment'))
            self.assertIn(documento.nombre_descarga(), respuesta['Content-Disposition'])
            self.assertEqual(b''.join(respuesta.streaming_content), contenido)
        finally:
            respuesta.close()

    def test_documento_no_publicado_no_disponible(self):
        documento, _ = self.crear_documento(False)
        for nombre in ('documento_ver', 'documento_descargar'):
            with self.subTest(ruta=nombre):
                respuesta = self.client.get(
                    reverse(f'publico:{nombre}', args=[documento.pk])
                )
                try:
                    self.assertEqual(respuesta.status_code, 404)
                finally:
                    respuesta.close()

    def test_documento_o_archivo_inexistente(self):
        documento, _ = self.crear_documento()
        # Borra exclusivamente el PDF creado en la carpeta temporal.
        documento.archivo.storage.delete(documento.archivo.name)
        for nombre in ('documento_ver', 'documento_descargar'):
            for pk in (999999999, documento.pk):
                with self.subTest(ruta=nombre, pk=pk):
                    respuesta = self.client.get(
                        reverse(f'publico:{nombre}', args=[pk])
                    )
                    try:
                        self.assertEqual(respuesta.status_code, 404)
                    finally:
                        respuesta.close()

    # Permisos y operaciones administrativas sobre comunicados

    def test_panel_requiere_autenticacion(self):
        respuesta = self.client.get(reverse('publico_panel:comunicados'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn('next=', respuesta['Location'])

    def test_panel_rechaza_usuario_sin_rol_autorizado(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('publico_panel:comunicados'))
        self.assertEqual(respuesta.status_code, 403)

    def test_administrador_puede_acceder_al_panel(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('publico_panel:comunicados'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'publico/panel/comunicados.html')
        comunicados = set(respuesta.context['page_obj'].object_list)
        self.assertTrue({self.publicado, self.oculto, self.futuro} <= comunicados)

    def test_administrador_crea_comunicado_y_auditoria(self):
        self.client.force_login(self.admin)
        datos = self.datos_comunicado()
        respuesta = self.client.post(
            reverse('publico_panel:comunicado_crear'), datos
        )
        self.assertRedirects(
            respuesta, reverse('publico_panel:comunicados'),
            fetch_redirect_response=False,
        )
        comunicado = Comunicado.objects.get(titulo=datos['titulo'])
        self.assertEqual(comunicado.resumen, datos['resumen'])
        self.assertTrue(comunicado.publicado)
        self.assertTrue(Auditoria.objects.filter(
            usuario=self.admin,
            accion='CREACIÓN DE COMUNICADO',
            descripcion__contains=comunicado.titulo,
        ).exists())

    def test_administrador_edita_comunicado_y_auditoria(self):
        self.client.force_login(self.admin)
        datos = self.datos_comunicado(titulo='Comunicado editado de prueba')
        respuesta = self.client.post(
            reverse('publico_panel:comunicado_editar', args=[self.publicado.pk]),
            datos,
        )
        self.assertRedirects(
            respuesta, reverse('publico_panel:comunicados'),
            fetch_redirect_response=False,
        )
        self.publicado.refresh_from_db()
        self.assertEqual(self.publicado.titulo, datos['titulo'])
        self.assertTrue(Auditoria.objects.filter(
            usuario=self.admin,
            accion='EDICIÓN DE COMUNICADO',
            descripcion__contains=datos['titulo'],
        ).exists())

    def test_formulario_invalido_no_crea_comunicado_ni_auditoria(self):
        self.client.force_login(self.admin)
        total = Comunicado.objects.count()
        auditorias = Auditoria.objects.count()
        respuesta = self.client.post(
            reverse('publico_panel:comunicado_crear'),
            self.datos_comunicado(titulo=''),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('titulo', respuesta.context['form'].errors)
        self.assertEqual(Comunicado.objects.count(), total)
        self.assertEqual(Auditoria.objects.count(), auditorias)
