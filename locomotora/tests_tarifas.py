from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardias.models import RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import RegistroProduccion, TarifaVagon
from .tarifas import registrar_tarifa, tarifa_en_fecha
from .integracion_economica import incorporar, ErrorIncorporacion


class TarifaHistoricaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (attr, rol) in enumerate([('op','Locomotora'),('enc','Encargado'),('adm','Administrador')],1):
            setattr(cls, attr, get_user_model().objects.create_user(username='tarifa_'+attr,
                cedula=f'6{i:09}',telefono='0990000000',rol=Rol.objects.get_or_create(nombre_rol=rol)[0],estado=True))
        cls.fecha = timezone.localdate().replace(day=1) - timedelta(days=1)
        cls.inicio = cls.fecha.replace(day=1)
        cls.tipo = TipoActividad.objects.create(nombre='Tarifa prueba', unidad='VAGON',valor=Decimal('0.99'))
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar prueba tarifa laboral',estado=True)
        cls.p1 = RegistroProduccion.objects.create(operador=cls.op,lugar=cls.lugar,fecha=cls.inicio,cantidad=10,cantidad_validada=10,estado='VALIDADO',revisado_por=cls.enc,revisado_en=timezone.now())
        cls.p2 = RegistroProduccion.objects.create(operador=cls.op,lugar=cls.lugar,fecha=cls.fecha,cantidad=10,cantidad_validada=10,estado='VALIDADO',revisado_por=cls.enc,revisado_en=timezone.now())

    def crear(self, desde, valor):
        return registrar_tarifa(self.adm,self.tipo.pk,desde,Decimal(valor),'Documento de tarifa de prueba')

    def dos_tarifas(self):
        self.crear(self.inicio,'0.50')
        self.crear(self.fecha,'0.60')

    def incorporar(self, registros, tarifa):
        return incorporar(self.enc, [r.pk for r in registros],self.fecha.month,self.fecha.year,self.tipo.pk,Decimal(tarifa))

    def test_vigencia_segun_fecha(self):
        self.dos_tarifas()
        self.assertEqual(tarifa_en_fecha(self.tipo,self.inicio)[0],Decimal('0.50'))
        self.assertEqual(tarifa_en_fecha(self.tipo,self.fecha)[0],Decimal('0.60'))

    def test_fecha_sin_cobertura(self):
        self.crear(self.fecha,'0.60')
        self.assertIsNone(tarifa_en_fecha(self.tipo,self.inicio)[0])
        with self.assertRaises(ErrorIncorporacion): self.incorporar([self.p1],'0.99')
        self.assertFalse(RegistroActividad.objects.exists())

    def test_lotes_por_tarifa(self):
        self.dos_tarifas()
        with self.assertRaises(ErrorIncorporacion): self.incorporar([self.p1,self.p2],'0.50')
        self.assertFalse(RegistroActividad.objects.exists())
        self.incorporar([self.p1],'0.50'); self.incorporar([self.p2],'0.60')
        self.assertEqual(RegistroActividad.objects.get(produccion_locomotora=self.p1).valor_total,Decimal('5.00'))
        self.assertEqual(RegistroActividad.objects.get(produccion_locomotora=self.p2).valor_total,Decimal('6.00'))

    def test_no_reescribe_reconocidos(self):
        self.incorporar([self.p1],'0.99')
        self.dos_tarifas()
        self.assertEqual(RegistroActividad.objects.get(produccion_locomotora=self.p1).valor_total,Decimal('9.90'))
        self.client.force_login(self.enc)
        r = self.client.get(reverse('locomotora:preliquidacion'),{'mes':self.fecha.month,'anio':self.fecha.year,'actividad':self.tipo.pk})
        self.assertEqual(r.context['total_estimado'],Decimal('15.90'))

    def test_rechaza_fechas_repetidas_o_anteriores(self):
        self.crear(self.fecha,'0.60')
        for f in [self.fecha,self.inicio]:
            with self.assertRaises(ValidationError): self.crear(f,'0.70')
        self.assertEqual(TarifaVagon.objects.count(),1)

    def test_permiso_y_formulario(self):
        url = reverse('locomotora:tarifas')
        self.client.force_login(self.enc)
        self.assertEqual(self.client.get(url).status_code,403)
        with self.assertRaises(PermissionDenied): registrar_tarifa(self.enc,self.tipo.pk,self.fecha,Decimal('0.60'),'Prueba')
        self.client.force_login(self.adm)
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post(url,{'actividad':self.tipo.pk,'desde':self.fecha.isoformat(),'valor':'0.60','motivo':'Prueba documentada'}).status_code,302)
        self.assertEqual(TarifaVagon.objects.count(),1)

    def test_preliquidacion_mixta(self):
        self.dos_tarifas()
        self.client.force_login(self.enc)
        filtros = {'mes':self.fecha.month,'anio':self.fecha.year,'actividad':self.tipo.pk}
        r = self.client.get(reverse('locomotora:preliquidacion'),filtros)
        self.assertEqual(r.context['total_estimado'],Decimal('11.00'))
        t = self.client.get(reverse('locomotora:transferencia'),filtros)
        self.assertEqual(t.context['tarifas_lote'],[Decimal('0.50'),Decimal('0.60')])
        self.assertEqual(t.context['total_pendiente'],Decimal('11.00'))

    def test_preliquidacion_incompleta(self):
        self.crear(self.fecha,'0.60')
        self.client.force_login(self.enc)
        r = self.client.get(reverse('locomotora:preliquidacion'),{'mes':self.fecha.month,'anio':self.fecha.year,'actividad':self.tipo.pk})
        self.assertIsNone(r.context['total_estimado'])
        self.assertEqual(r.context['sin_tarifa'],1)
