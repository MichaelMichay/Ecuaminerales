from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardias.models import TipoActividad, RegistroActividad, LiquidacionMensual
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import RegistroProduccion


class PreliquidacionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (nombre, rol) in enumerate([('op', 'Locomotora'), ('enc', 'Encargado'), ('adm', 'Administrador')], 1):
            setattr(cls, nombre, get_user_model().objects.create_user(username='eco_'+nombre, cedula=f'7{i:09}', telefono='0990000000', rol=Rol.objects.get_or_create(nombre_rol=rol)[0], estado=True))
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar de prueba económica', estado=True)
        cls.hoy = timezone.localdate()
        cls.actividad = TipoActividad.objects.create(nombre='Prueba vagón', unidad='VAGON', valor=Decimal('0.50'))
        for estado, cantidad in [('VALIDADO', 10), ('PENDIENTE', 5), ('ANULADO', 20)]:
            extra = {'cantidad_validada': 8, 'revisado_por': cls.enc, 'revisado_en': timezone.now()} if estado == 'VALIDADO' else {}
            RegistroProduccion.objects.create(operador=cls.op, lugar=cls.lugar, fecha=cls.hoy, cantidad=cantidad, estado=estado, **extra)

    def consulta(self):
        return self.client.get(reverse('locomotora:preliquidacion'), {'mes': self.hoy.month, 'anio': self.hoy.year, 'actividad': self.actividad.pk})

    def test_estimacion_sin_escritura(self):
        self.client.force_login(self.enc)
        r = self.consulta()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['total_validado'], 8)
        self.assertEqual(r.context['total_estimado'], Decimal('4.00'))
        self.assertEqual(r.context['filas'][0]['registrados'], 15)
        self.assertEqual(r.context['filas'][0]['pendientes'], 1)
        self.assertFalse(RegistroActividad.objects.exists())
        self.assertFalse(LiquidacionMensual.objects.exists())

    def test_operador_denegado(self):
        self.client.force_login(self.op)
        self.assertEqual(self.consulta().status_code, 403)

    def test_administrador_y_post_denegado(self):
        self.client.force_login(self.adm)
        self.assertEqual(self.consulta().status_code, 200)
        self.assertEqual(self.client.post(reverse('locomotora:preliquidacion')).status_code, 405)

    def test_advierte_actividad_y_mes_cerrado(self):
        RegistroActividad.objects.create(usuario=self.op, tipo_actividad=self.actividad, lugar=self.lugar, fecha=self.hoy, cantidad=8, valor_unitario=Decimal('0.40'), valor_total=Decimal('3.20'), estado='CONFIRMADA')
        LiquidacionMensual.objects.create(usuario=self.op, mes=self.hoy.month, anio=self.hoy.year, estado='CERRADA')
        self.client.force_login(self.enc)
        r = self.consulta()
        self.assertTrue(r.context['mes_cerrado'])
        self.assertEqual(r.context['filas'][0]['existentes'], 1)
        self.assertEqual(r.context['filas'][0]['confirmado'], Decimal('3.20'))
        self.assertEqual(r.context['total_estimado'], Decimal('4.00'))
