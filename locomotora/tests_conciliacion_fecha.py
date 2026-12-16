"""Regresión del bloqueo de remuneraciones manuales por fecha."""
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardias.models import RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import RegistroProduccion
from .integracion_economica import incorporar, ErrorIncorporacion


class ConciliacionFechaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (attr, rol) in enumerate([('op', 'Locomotora'), ('enc', 'Encargado')], 1):
            setattr(cls, attr, get_user_model().objects.create_user(
                username='conciliacion_' + attr, cedula=f'9{i:09}',
                telefono='0990000000', estado=True,
                rol=Rol.objects.get_or_create(nombre_rol=rol)[0]))
        cls.fecha = timezone.localdate().replace(day=1) - timedelta(days=1)
        cls.anterior = cls.fecha - timedelta(days=1)
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar prueba conciliación', estado=True)
        cls.tipo = TipoActividad.objects.create(nombre='VAGON', unidad='VAGON', valor=Decimal('0.80'))
        cls.p = RegistroProduccion.objects.create(
            operador=cls.op, lugar=cls.lugar, fecha=cls.fecha, cantidad=10,
            cantidad_validada=10, estado='VALIDADO', revisado_por=cls.enc,
            revisado_en=timezone.now())

    def setUp(self):
        self.client.force_login(self.enc)
        self.filtros = {'mes': self.fecha.month, 'anio': self.fecha.year, 'actividad': self.tipo.pk}

    def manual(self, fecha, tipo=None, lugar=None, estado='CONFIRMADA'):
        return RegistroActividad.objects.create(
            usuario=self.op, tipo_actividad=tipo or self.tipo, lugar=lugar or self.lugar,
            fecha=fecha, cantidad=80, valor_unitario=Decimal('0.80'),
            valor_total=Decimal('64.00'), estado=estado)

    def consultar(self, vista):
        return self.client.get(reverse('locomotora:' + vista), self.filtros)

    def incorporar(self, ids=None):
        return incorporar(self.enc, ids or [self.p.pk], self.fecha.month,
                          self.fecha.year, self.tipo.pk, Decimal('0.80'))

    def test_otra_fecha_permite_y_conserva_historial(self):
        anterior = self.manual(self.anterior)
        r = self.consultar('transferencia')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['total_pendiente'], Decimal('8.00'))
        fila = self.consultar('preliquidacion').context['filas'][0]
        self.assertEqual(fila['manuales_otros'], 1)
        self.assertEqual(fila['manuales_conflicto'], 0)
        self.assertEqual(self.incorporar(), (1, Decimal('8.00')))
        anterior.refresh_from_db()
        self.assertEqual(anterior.valor_total, Decimal('64.00'))
        self.assertEqual(anterior.estado, 'CONFIRMADA')
        self.assertIsNone(anterior.produccion_locomotora_id)
        self.client.force_login(self.op)
        ingresos = self.client.get(reverse('mis_ingresos'), self.filtros)
        self.assertEqual(ingresos.context['total_generado'], Decimal('72.00'))

    def test_misma_fecha_bloquea_incluso_otro_lugar_y_tarifa(self):
        otro_tipo = TipoActividad.objects.create(nombre='Vagón anterior', unidad='VAGÓN', valor=Decimal('0.75'), activo=False)
        otro_lugar = LugarConsumo.objects.create(nombre='Otro lugar prueba conciliación', estado=True)
        self.manual(self.fecha, tipo=otro_tipo, lugar=otro_lugar)
        r = self.consultar('transferencia')
        self.assertEqual(r.context['total_pendiente'], Decimal('0.00'))
        self.assertIn('misma fecha', r.context['otras_filas'][0]['motivo'])
        fila = self.consultar('preliquidacion').context['filas'][0]
        self.assertEqual(fila['manuales_conflicto'], 1)
        with self.assertRaises(ErrorIncorporacion):
            self.incorporar()
        self.assertEqual(RegistroActividad.objects.count(), 1)

    def test_lote_con_conflicto_revierte_todo(self):
        otro = RegistroProduccion.objects.create(
            operador=self.op, lugar=self.lugar, fecha=self.anterior,
            cantidad=5, cantidad_validada=5, estado='VALIDADO',
            revisado_por=self.enc, revisado_en=timezone.now())
        self.manual(self.anterior)
        with self.assertRaises(ErrorIncorporacion):
            self.incorporar([self.p.pk, otro.pk])
        self.assertEqual(RegistroActividad.objects.count(), 1)
        self.assertFalse(RegistroActividad.objects.filter(produccion_locomotora__isnull=False).exists())

    def test_anulada_misma_fecha_no_bloquea(self):
        self.manual(self.fecha, estado='ANULADA')
        self.assertEqual(self.consultar('transferencia').context['total_pendiente'], Decimal('8.00'))
        self.assertEqual(self.incorporar(), (1, Decimal('8.00')))
