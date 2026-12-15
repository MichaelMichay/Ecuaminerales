from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardias.models import HistorialActividad, LiquidacionMensual, RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .ajustes import corregir, ErrorAjuste
from .models import HistorialProduccion, RegistroProduccion
from .integracion_economica import incorporar


class AjusteEconomicoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (atributo, rol) in enumerate([('op','Locomotora'), ('enc','Encargado'), ('admin','Administrador')], 1):
            setattr(cls, atributo, get_user_model().objects.create_user(username='ajuste_'+atributo,
                cedula=f'7{i:09}', telefono='0990000000', rol=Rol.objects.get_or_create(nombre_rol=rol)[0], estado=True))
        cls.fecha = timezone.localdate().replace(day=1) - timedelta(days=1)
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar prueba ajuste', estado=True)
        cls.tipo = TipoActividad.objects.create(nombre='Producción prueba ajuste', unidad='VAGON', valor=Decimal('0.50'))
        cls.p = RegistroProduccion.objects.create(operador=cls.op, lugar=cls.lugar, fecha=cls.fecha,
            cantidad=10, cantidad_validada=8, estado='VALIDADO', revisado_por=cls.enc, revisado_en=timezone.now())
        incorporar(cls.enc, [cls.p.pk], cls.fecha.month, cls.fecha.year, cls.tipo.pk, Decimal('0.50'))

    def ajustar(self, cantidad=6, motivo='Revisión documentada', version=0):
        return corregir(self.admin, self.p.pk, cantidad, motivo, version)

    def test_disminucion_con_tarifa_historica(self):
        self.tipo.valor = Decimal('0.75'); self.tipo.save()
        self.assertEqual(self.ajustar(), Decimal('-1.00'))
        self.p.refresh_from_db()
        a = RegistroActividad.objects.get(produccion_locomotora=self.p)
        self.assertEqual((self.p.cantidad, self.p.cantidad_validada, self.p.version), (10,6,1))
        self.assertEqual((a.cantidad,a.valor_unitario,a.valor_total),(Decimal('6'),Decimal('0.50'),Decimal('3.00')))
        h = HistorialProduccion.objects.get(registro=self.p, accion='AJUSTE ECONOMICO')
        self.assertEqual(h.anterior['cantidad_validada'],8)
        self.assertEqual(h.posterior['cantidad_validada'],6)
        self.assertTrue(HistorialActividad.objects.filter(registro=a, actor=self.admin, accion='AJUSTE ECONOMICO').exists())
        self.assertEqual(RegistroActividad.objects.count(),1)

    def test_aumento_y_version(self):
        self.assertEqual(self.ajustar(9),Decimal('0.50'))
        with self.assertRaises(ErrorAjuste): self.ajustar(7)
        self.assertEqual(self.ajustar(7,version=1),Decimal('-1.00'))

    def test_datos_invalidos(self):
        for n,m in [(0,'motivo'),(-1,'motivo'),(8,'motivo'),(7,' '),(7,'x'*1001),(99999999+1,'motivo')]:
            with self.subTest(n=n):
                with self.assertRaises(ErrorAjuste): self.ajustar(n,m)
        self.assertEqual(RegistroActividad.objects.get().valor_total,Decimal('4.00'))

    def test_periodos_liquidados(self):
        for estado in ['ABIERTA','ACEPTADA','IMPUGNADA','CERRADA']:
            with self.subTest(estado=estado):
                l = LiquidacionMensual.objects.create(usuario=self.op,mes=self.fecha.month,anio=self.fecha.year,estado=estado)
                with self.assertRaises(ErrorAjuste): self.ajustar()
                l.delete()
        self.assertEqual(RegistroActividad.objects.get().valor_total,Decimal('4.00'))

    def test_permiso_admin(self):
        for actor in [self.enc,self.op]:
            with self.assertRaises(PermissionDenied): corregir(actor,self.p.pk,6,'motivo',0)
            self.client.force_login(actor)
            self.assertEqual(self.client.get(reverse('locomotora:ajuste',args=[self.p.pk])).status_code,403)

    def test_rollback_auditoria(self):
        with patch('locomotora.ajustes.HistorialActividad.objects.create', side_effect=DatabaseError('prueba')):
            with self.assertRaises(DatabaseError): self.ajustar()
        self.p.refresh_from_db()
        self.assertEqual((self.p.cantidad_validada,self.p.version),(8,0))
        self.assertEqual(RegistroActividad.objects.get().valor_total,Decimal('4.00'))
        self.assertFalse(HistorialProduccion.objects.filter(accion='AJUSTE ECONOMICO').exists())

    def test_vinculo_inconsistente(self):
        RegistroActividad.objects.filter(produccion_locomotora=self.p).update(valor_total=Decimal('2.00'))
        with self.assertRaises(ErrorAjuste): self.ajustar()

    def test_interfaz_y_liquidacion(self):
        self.client.force_login(self.admin)
        url=reverse('locomotora:ajuste',args=[self.p.pk])
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertRedirects(self.client.post(url,{'cantidad':6,'motivo':'Revisión','version':0}),url)
        self.client.post(reverse('guardias_generar_liquidaciones'),{'mes':self.fecha.month,'anio':self.fecha.year})
        self.assertEqual(LiquidacionMensual.objects.get(usuario=self.op).total_generado,Decimal('3.00'))
