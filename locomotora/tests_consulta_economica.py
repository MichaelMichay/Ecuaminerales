"""Regresión de selección automática y lotes de remuneración."""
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
from .tarifas import registrar_tarifa


class ConsultaEconomicaSimpleTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (attr, rol) in enumerate([('op','Locomotora'),('enc','Encargado'),('adm','Administrador')],1):
            setattr(cls, attr, get_user_model().objects.create_user(
                username='consulta_'+attr, cedula=f'8{i:09}', telefono='0990000000',
                rol=Rol.objects.get_or_create(nombre_rol=rol)[0], estado=True))
        cls.fecha = timezone.localdate().replace(day=1) - timedelta(days=1)
        cls.inicio = cls.fecha.replace(day=1)
        cls.tipo = TipoActividad.objects.create(nombre='VAGON', unidad='VAGON', valor=Decimal('0.80'))
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar de prueba consulta', estado=True)
        for attr, fecha, cantidad in [('p1', cls.inicio, 10), ('p2', cls.fecha, 5)]:
            setattr(cls, attr, RegistroProduccion.objects.create(
                operador=cls.op, lugar=cls.lugar, fecha=fecha, cantidad=cantidad,
                cantidad_validada=cantidad, estado='VALIDADO', revisado_por=cls.enc,
                revisado_en=timezone.now()))
        registrar_tarifa(cls.adm, cls.tipo.pk, cls.inicio, Decimal('0.75'), 'Vigencia de prueba')
        registrar_tarifa(cls.adm, cls.tipo.pk, cls.fecha, Decimal('0.80'), 'Vigencia de prueba')

    def setUp(self):
        self.client.force_login(self.enc)
        self.filtros = {'mes': self.fecha.month, 'anio': self.fecha.year}

    def consultar(self, vista='preliquidacion', **datos):
        return self.client.get(reverse('locomotora:'+vista), self.filtros | datos)

    def test_actividad_unica_automatica_sin_escritura(self):
        r = self.consultar()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['actividad'], self.tipo)
        self.assertEqual(r.context['total_estimado'], Decimal('11.50'))
        self.assertEqual(r.context['total_reconocido'], Decimal('0.00'))
        self.assertFalse(RegistroActividad.objects.exists())

    def test_mes_actual_por_defecto(self):
        r = self.client.get(reverse('locomotora:preliquidacion'))
        self.assertEqual(r.context['form'].cleaned_data['mes'], timezone.localdate().month)
        self.assertEqual(r.context['actividad'], self.tipo)

    def test_transferencia_agrupa_tarifas(self):
        r = self.consultar('transferencia')
        self.assertEqual(r.context['actividad'], self.tipo)
        self.assertEqual(r.context['total_pendiente'], Decimal('11.50'))
        self.assertEqual([(l['tarifa'],l['total']) for l in r.context['lotes']],
                         [(Decimal('0.75'),Decimal('7.50')), (Decimal('0.80'),Decimal('4.00'))])
        self.assertContains(r, 'name="tarifa"', count=2)
        self.assertFalse(RegistroActividad.objects.exists())

    def test_varias_actividades_sin_seleccion_arbitraria(self):
        otra = TipoActividad.objects.create(nombre='Otro vagón', unidad='VAGON', valor=Decimal('1.00'))
        r = self.consultar()
        self.assertIsNone(r.context['actividad'])
        self.assertIsNone(r.context['total_estimado'])
        self.assertEqual(self.consultar(actividad=otra.pk).context['actividad'], otra)

    def test_actividad_inactiva_no_se_selecciona(self):
        self.tipo.activo = False
        self.tipo.save(update_fields=['activo'])
        r = self.consultar()
        self.assertIsNone(r.context['actividad'])
        self.assertIsNone(r.context['total_estimado'])

    def test_post_requiere_actividad_explicita(self):
        url = reverse('locomotora:transferencia')
        self.client.post(url, self.filtros | {'tarifa':'0.75','registros':[self.p1.pk]})
        self.assertFalse(RegistroActividad.objects.exists())
        r = self.client.post(url, self.filtros | {'actividad':self.tipo.pk,'tarifa':'0.75','registros':[self.p1.pk]})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RegistroActividad.objects.get().valor_total, Decimal('7.50'))
        r = self.consultar()
        self.assertEqual(r.context['total_reconocido'], Decimal('7.50'))
        self.assertEqual(r.context['total_estimado'], Decimal('11.50'))
        self.assertEqual(len(self.consultar('transferencia').context['lotes']), 1)

    def test_tarifas_preselecciona_actividad_solo_get(self):
        self.client.force_login(self.adm)
        url = reverse('locomotora:tarifas')
        r = self.client.get(url)
        self.assertEqual(r.context['form'].initial['actividad'], self.tipo.pk)
        r = self.client.post(url, {'desde':timezone.localdate().isoformat(), 'valor':'0.90', 'motivo':'Prueba'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('actividad',r.context['form'].errors)
