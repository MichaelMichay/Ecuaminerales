from decimal import Decimal
from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from guardias.models import RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import MedicionPeso, RegistroProduccion
from .pesos import registrar_peso, FiltroPesoForm, obtener_filas


class PesoProduccionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i,(attr,rol) in enumerate([('op','Locomotora'),('enc','Encargado'),('adm','Administrador')],1):
            setattr(cls,attr,get_user_model().objects.create_user(username='peso_'+attr,cedula=f'7{i:09}',telefono='0990000000',rol=Rol.objects.get_or_create(nombre_rol=rol)[0],estado=True))
        cls.fecha=timezone.localdate()-timedelta(days=1)
        cls.lugar=LugarConsumo.objects.create(nombre='Lugar de prueba de peso',estado=True)
        cls.p=RegistroProduccion.objects.create(operador=cls.op,lugar=cls.lugar,fecha=cls.fecha,cantidad=12,cantidad_validada=10,estado='VALIDADO',revisado_por=cls.enc,revisado_en=timezone.now())
        cls.p2=RegistroProduccion.objects.create(operador=cls.op,lugar=cls.lugar,fecha=cls.fecha,cantidad=5,cantidad_validada=5,estado='VALIDADO',revisado_por=cls.enc,revisado_en=timezone.now())
        cls.tipo=TipoActividad.objects.create(nombre='Actividad peso prueba',unidad='VAGON',valor=Decimal('0.50'))
        cls.a=RegistroActividad.objects.create(produccion_locomotora=cls.p,usuario=cls.op,tipo_actividad=cls.tipo,lugar=cls.lugar,fecha=cls.fecha,cantidad=Decimal('10'),valor_unitario=Decimal('0.50'),valor_total=Decimal('5.00'),estado='CONFIRMADA',registrado_por=cls.enc,confirmado_por=cls.enc,fecha_confirmacion=timezone.now())

    def datos(self, **kw):
        return {'tipo':'REAL','toneladas':'2.500','factor':'','documento':'Documento ficticio de pesaje','motivo':'Control documentado','version':0,'ultima_revision':0,**kw}

    def guardar(self, **kw):
        return registrar_peso(self.enc,self.p.pk,**self.datos(**kw))

    def filtros(self):
        return {'inicio':self.fecha.isoformat(),'fin':self.fecha.isoformat()}

    def totales(self):
        return obtener_filas(FiltroPesoForm(self.filtros()))[1]

    def test_real_no_modifica_economia(self):
        m=self.guardar()
        self.assertEqual(m.toneladas,Decimal('2.500'))
        self.a.refresh_from_db(); self.p.refresh_from_db()
        self.assertEqual(self.a.valor_total,Decimal('5.00'))
        self.assertEqual(self.p.cantidad_validada,10)
        self.assertEqual(self.p.version,0)
        self.assertEqual(self.totales()['real'],Decimal('2.500'))

    def test_estimado_con_factor_documentado(self):
        m=self.guardar(tipo='ESTIMADO',toneladas='',factor='0.1250')
        self.assertEqual(m.toneladas,Decimal('1.250'))
        self.assertEqual(self.totales()['estimado'],Decimal('1.250'))
        self.assertEqual(self.totales()['real'],0)

    def test_historial_sin_doble_conteo(self):
        self.guardar(tipo='ESTIMADO',toneladas='',factor='0.1250')
        self.guardar(toneladas='2.700',ultima_revision=1)
        self.assertEqual(self.p.mediciones_peso.count(),2)
        self.assertEqual(self.totales()['estimado'],0)
        self.assertEqual(self.totales()['real'],Decimal('2.700'))
        self.assertEqual(self.totales()['sin_peso'],1)

    def test_version_produccion_desactualizada(self):
        self.guardar()
        RegistroProduccion.objects.filter(pk=self.p.pk).update(version=1,cantidad_validada=9)
        self.assertEqual(self.totales()['real'],0)
        self.assertEqual(self.totales()['desactualizados'],1)
        with self.assertRaises(ValidationError): self.guardar(ultima_revision=1)
        self.guardar(version=1,ultima_revision=1,toneladas='2.200')
        self.assertEqual(self.totales()['real'],Decimal('2.200'))

    def test_formulario_repetido(self):
        self.guardar()
        with self.assertRaises(ValidationError): self.guardar()
        self.assertEqual(MedicionPeso.objects.count(),1)

    def test_datos_invalidos_y_no_validado(self):
        for kw in [{'toneladas':'0'},{'factor':'1.0'},{'documento':''},{'tipo':'ESTIMADO','toneladas':'','factor':''}]:
            with self.assertRaises(ValidationError): self.guardar(**kw)
        RegistroProduccion.objects.filter(pk=self.p.pk).update(estado='PENDIENTE',cantidad_validada=None,revisado_por=None,revisado_en=None)
        with self.assertRaises(ValidationError): self.guardar()
        self.assertFalse(MedicionPeso.objects.exists())

    def test_permisos_y_vista(self):
        url=reverse('locomotora:peso_detalle',args=[self.p.pk])
        self.client.force_login(self.op)
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertEqual(self.client.post(url,self.datos()).status_code,403)
        with self.assertRaises(PermissionDenied): registrar_peso(self.op,self.p.pk,**self.datos())
        self.client.force_login(self.enc)
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post(url,self.datos()).status_code,302)
        self.assertEqual(self.client.get(reverse('locomotora:pesos'),self.filtros()).status_code,200)

    def test_exportacion_excel(self):
        self.guardar()
        self.client.force_login(self.adm)
        r=self.client.get(reverse('locomotora:pesos_excel'),self.filtros())
        self.assertEqual(r.status_code,200)
        wb=load_workbook(BytesIO(r.content))
        self.assertEqual(wb['Resumen']['B2'].value,2.5)
        self.assertEqual(wb['Resumen']['B3'].value,0)
        self.assertEqual(wb['Resumen']['B4'].value,1)
        wb.close()
