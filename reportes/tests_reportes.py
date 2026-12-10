"""Pruebas del listado administrativo de auditoría con datos ficticios."""

from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.shortcuts import resolve_url
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from reportes.models import Auditoria
from usuarios.models import Rol, Usuario


class PruebasListadoAuditoria(TestCase):
    @classmethod
    def setUpTestData(cls):
        rol, _ = Rol.objects.get_or_create(nombre_rol='Administrador')
        cls.admin = Usuario.objects.create_user(
            username='qa_reportes_admin_71',
            cedula='0000000071',
            first_name='ADMINISTRADOR',
            last_name='PRUEBA',
            telefono='0900000071',
            rol=rol,
            estado=True,
            is_active=True,
        )
        cls.otro_usuario = Usuario.objects.create_user(
            username='qa_reportes_usuario_72',
            cedula='0000000072',
            first_name='USUARIO',
            last_name='PRUEBA',
            telefono='0900000072',
            rol=rol,
            estado=True,
            is_active=True,
        )
        cls.primero = cls.crear_evento(
            cls.admin, 'QA-AUD-71 CREACION', 'Alta ficticia de prueba', 10
        )
        cls.segundo = cls.crear_evento(
            cls.otro_usuario, 'QA-AUD-71 EDICION', 'Texto singular de prueba', 15
        )
        cls.tercero = cls.crear_evento(
            cls.admin, 'QA-AUD-71 CONSULTA', 'Consulta ficticia de prueba', 20
        )

    @classmethod
    def crear_evento(cls, usuario, accion, descripcion, dia):
        evento = Auditoria.objects.create(
            usuario=usuario, accion=accion, descripcion=descripcion
        )
        fecha = datetime(2026, 1, dia, 12, 0)
        if settings.USE_TZ:
            fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
        Auditoria.objects.filter(pk=evento.pk).update(fecha=fecha)
        evento.refresh_from_db()
        return evento

    def consultar(self, **filtros):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('auditoria'), filtros)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def ids(self, respuesta):
        return [evento.pk for evento in respuesta.context['auditorias']]

    def comprobar_redireccion_login(self, nombre_url):
        url = reverse(nombre_url)
        respuesta = self.client.get(url)
        self.assertEqual(respuesta.status_code, 302)
        destino = urlsplit(respuesta['Location'])
        self.assertEqual(destino.path, urlsplit(resolve_url(settings.LOGIN_URL)).path)
        self.assertEqual(parse_qs(destino.query).get('next'), [url])

    def test_listado_requiere_autenticacion(self):
        self.comprobar_redireccion_login('auditoria')

    def test_pdf_requiere_autenticacion(self):
        self.comprobar_redireccion_login('reporte_auditoria_pdf')

    def test_administrador_consulta_listado_y_orden_descendente(self):
        respuesta = self.consultar(buscar='QA-AUD-71')
        self.assertTemplateUsed(respuesta, 'reportes/lista_reportes.html')
        self.assertEqual(self.ids(respuesta), [
            self.tercero.pk, self.segundo.pk, self.primero.pk,
        ])

    def test_busqueda_por_nombre_de_usuario(self):
        respuesta = self.consultar(buscar=self.otro_usuario.username)
        self.assertEqual(self.ids(respuesta), [self.segundo.pk])

    def test_busqueda_por_accion(self):
        respuesta = self.consultar(buscar='qa-aud-71 edicion')
        self.assertEqual(self.ids(respuesta), [self.segundo.pk])

    def test_busqueda_por_descripcion(self):
        respuesta = self.consultar(buscar='texto singular de prueba')
        self.assertEqual(self.ids(respuesta), [self.segundo.pk])

    def test_filtro_fecha_inicio_inclusiva(self):
        respuesta = self.consultar(buscar='QA-AUD-71', fecha_inicio='2026-01-15')
        self.assertEqual(self.ids(respuesta), [self.tercero.pk, self.segundo.pk])

    def test_filtro_fecha_fin_inclusiva(self):
        respuesta = self.consultar(buscar='QA-AUD-71', fecha_fin='2026-01-15')
        self.assertEqual(self.ids(respuesta), [self.segundo.pk, self.primero.pk])

    def test_filtro_intervalo_combinado(self):
        respuesta = self.consultar(
            buscar='QA-AUD-71', fecha_inicio='2026-01-15', fecha_fin='2026-01-15'
        )
        self.assertEqual(self.ids(respuesta), [self.segundo.pk])

    def test_busqueda_sin_resultados(self):
        respuesta = self.consultar(buscar='QA-SIN-COINCIDENCIAS-71')
        self.assertEqual(self.ids(respuesta), [])

    def test_paginacion_de_diez_registros(self):
        for numero in range(12):
            self.crear_evento(
                self.admin, f'QA-PAGINA-71 {numero:02d}',
                'Evento ficticio de paginacion', numero + 1,
            )
        primera = self.consultar(buscar='QA-PAGINA-71', page=1)
        segunda = self.consultar(buscar='QA-PAGINA-71', page=2)
        self.assertEqual(len(self.ids(primera)), 10)
        self.assertEqual(len(self.ids(segunda)), 2)
        self.assertTrue(primera.context['page_obj'].has_next())
        self.assertFalse(segunda.context['page_obj'].has_next())
        self.assertTrue(set(self.ids(primera)).isdisjoint(self.ids(segunda)))
        self.assertEqual(primera.context['page_obj'].paginator.count, 12)
