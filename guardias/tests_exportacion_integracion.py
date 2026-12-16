"""Pruebas para ejecutar con la configuración y las aplicaciones reales de Django."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from guardias.models import LiquidacionMensual, RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class ExportacionGuardiasIntegracionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(username='reportes_guardias_admin', cedula='0000000961', is_superuser=True, is_staff=True)
        cls.persona = Usuario.objects.create_user(username='reportes_guardias_persona', cedula='0000000962', first_name='Ana', last_name='Álvarez')
        cls.lugar = LugarConsumo.objects.create(nombre='Oficina de prueba de reportes')
        cls.actividad = TipoActividad.objects.create(nombre='Actividad administrativa de prueba', valor=Decimal('99.00'))
        for dia, estado, importe in [(2, 'CONFIRMADA', '10.00'), (17, 'CONFIRMADA', '15.00'), (18, 'ANULADA', '99.00')]:
            RegistroActividad.objects.create(usuario=cls.persona, tipo_actividad=cls.actividad, lugar=cls.lugar, fecha=date(2025,1,dia), cantidad=1, valor_unitario=Decimal(importe), valor_total=Decimal(importe), estado=estado)

    def exportar(self, **kw):
        return self.client.get(reverse('guardias_exportar_periodo'), {'mes': 1, 'anio': 2025, **kw})

    def test_permisos(self):
        self.assertEqual(self.exportar().status_code,302)
        self.client.force_login(self.persona)
        self.assertEqual(self.exportar().status_code,403)

    def test_excel_segunda_quincena_y_anulada(self):
        self.client.force_login(self.admin)
        antes=RegistroActividad.objects.count()
        respuesta=self.exportar(periodo='2',formato='xlsx')
        self.assertEqual(respuesta.status_code,200)
        self.assertIn('no-store',respuesta['Cache-Control'])
        wb=load_workbook(BytesIO(respuesta.content))
        hoja=wb['Quincena 2']
        self.assertEqual(hoja.cell(5,hoja.max_column).value,15)
        self.assertEqual(wb['Registros']['J6'].value,'ANULADA')
        self.assertEqual(RegistroActividad.objects.count(),antes)
        self.assertEqual(LiquidacionMensual.objects.count(),0)

    def test_cierre_sin_liquidaciones(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.exportar(periodo='mes',cierre='1').status_code,403)

    def test_cierre_oficial_excel_pdf(self):
        self.client.force_login(self.admin)
        LiquidacionMensual.objects.create(usuario=self.persona, mes=1, anio=2025, estado='CERRADA', total_actividades=2, total_generado=Decimal('25.00'))
        respuesta=self.exportar(periodo='mes',cierre='1',formato='xlsx')
        self.assertEqual(respuesta.status_code,200)
        hoja=load_workbook(BytesIO(respuesta.content))['Cierre mensual']
        self.assertEqual(hoja.cell(5,hoja.max_column-1).value,25)
        pdf=self.exportar(periodo='mes',cierre='1',formato='pdf')
        self.assertEqual(pdf.status_code,200)
        self.assertTrue(pdf.content.startswith(b'%PDF'))

    @patch('guardias.views_reportes_periodo.produccion_sin_conciliar',return_value=True)
    def test_produccion_no_conciliada_bloquea_cierre(self, comprobacion):
        self.client.force_login(self.admin)
        LiquidacionMensual.objects.create(usuario=self.persona,mes=1,anio=2025,estado='CERRADA',total_actividades=2,total_generado=Decimal('25.00'))
        self.assertEqual(self.exportar(periodo='mes',cierre='1').status_code,403)
        comprobacion.assert_called_once_with(1,2025)

    def test_revision_y_botones(self):
        self.client.force_login(self.admin)
        r=self.client.get(reverse('guardias_revision'),{'mes':1,'anio':2025})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context['resumen'][0]['confirmado'],Decimal('10.00'))
        self.assertContains(r,'Exportar Excel')
        r=self.client.get(reverse('guardias_liquidaciones'),{'mes':1,'anio':2025})
        self.assertEqual(r.status_code,200)
        self.assertFalse(r.context['cierre_disponible'])
