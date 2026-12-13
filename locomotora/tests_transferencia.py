from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardias.models import HistorialActividad, LiquidacionMensual, RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol
from .models import RegistroProduccion
from .integracion_economica import incorporar, ErrorIncorporacion
from guardias.control_locomotora import produccion_sin_conciliar


class TransferenciaEconomicaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i, (atributo, rol) in enumerate([('op','Locomotora'), ('otro','Locomotora'), ('enc','Encargado')], 1):
            setattr(cls, atributo, get_user_model().objects.create_user(username='trans_'+atributo,
                cedula=f'8{i:09}', telefono='0990000000', rol=Rol.objects.get_or_create(nombre_rol=rol)[0], estado=True))
        cls.fecha = timezone.localdate().replace(day=1) - timedelta(days=1)
        cls.lugar = LugarConsumo.objects.create(nombre='Lugar de prueba laboral', estado=True)
        cls.tipo = TipoActividad.objects.create(nombre='Producción prueba', unidad='VAGON', valor=Decimal('0.50'))
        cls.registro = RegistroProduccion.objects.create(operador=cls.op, lugar=cls.lugar, fecha=cls.fecha,
            cantidad=10, cantidad_validada=8, estado='VALIDADO', revisado_por=cls.enc, revisado_en=timezone.now())

    def payload(self, **cambios):
        return dict(mes=self.fecha.month, anio=self.fecha.year, actividad=self.tipo.pk,
                    tarifa='0.50', registros=[self.registro.pk]) | cambios

    def transferir(self, **cambios):
        self.client.force_login(self.enc)
        return self.client.post(reverse('locomotora:transferencia'), self.payload(**cambios))

    def test_incorporacion_y_auditoria(self):
        self.assertEqual(self.transferir().status_code, 302)
        a = RegistroActividad.objects.get(produccion_locomotora=self.registro)
        self.assertEqual(a.cantidad, Decimal('8'))
        self.assertEqual(a.valor_total, Decimal('4.00'))
        self.assertEqual(a.estado, 'CONFIRMADA')
        self.assertEqual(a.usuario, self.op)
        self.assertTrue(HistorialActividad.objects.filter(registro=a, actor=self.enc).exists())
        self.assertFalse(LiquidacionMensual.objects.exists())
        self.assertFalse(produccion_sin_conciliar(self.fecha.month, self.fecha.year))

    def test_duplicado_y_tarifa_historica(self):
        self.transferir()
        self.transferir()
        self.tipo.valor = Decimal('0.75'); self.tipo.save()
        self.assertEqual(RegistroActividad.objects.count(), 1)
        self.assertEqual(RegistroActividad.objects.get().valor_unitario, Decimal('0.50'))
        self.client.force_login(self.enc)
        r = self.client.get(reverse('locomotora:transferencia'), self.payload())
        self.assertEqual(r.context['total_historico'], Decimal('4.00'))
        self.assertEqual(r.context['total_pendiente'], Decimal('0.00'))

    def test_tarifa_desactualizada(self):
        self.transferir(tarifa='0.40')
        self.assertFalse(RegistroActividad.objects.exists())

    def test_periodo_liquidado(self):
        LiquidacionMensual.objects.create(usuario=self.otro, mes=self.fecha.month, anio=self.fecha.year, estado='ABIERTA')
        self.transferir()
        self.assertFalse(RegistroActividad.objects.exists())

    def test_manual_preexistente(self):
        RegistroActividad.objects.create(usuario=self.op, tipo_actividad=self.tipo, lugar=self.lugar,
            fecha=self.fecha, cantidad=8, valor_unitario=self.tipo.valor, valor_total=Decimal('4.00'), estado='CONFIRMADA')
        self.transferir()
        self.assertEqual(RegistroActividad.objects.count(), 1)
        self.assertFalse(RegistroActividad.objects.filter(produccion_locomotora=self.registro).exists())

    def test_lote_atomico(self):
        invalido = RegistroProduccion.objects.create(operador=self.op, lugar=self.lugar,
            fecha=self.fecha, cantidad=3, estado='PENDIENTE')
        with self.assertRaises(ErrorIncorporacion):
            incorporar(self.enc, [self.registro.pk, invalido.pk], self.fecha.month, self.fecha.year, self.tipo.pk, Decimal('0.50'))
        self.assertFalse(RegistroActividad.objects.exists())
        self.assertFalse(HistorialActividad.objects.exists())

    def test_operador_no_transfiere(self):
        self.client.force_login(self.op)
        self.assertEqual(self.client.post(reverse('locomotora:transferencia'), self.payload()).status_code, 403)
        self.assertFalse(RegistroActividad.objects.exists())

    def test_proteccion_edicion_anulacion(self):
        self.transferir()
        a = RegistroActividad.objects.get()
        self.assertEqual(self.client.get(reverse('guardias_editar_registro', args=[a.pk])).status_code, 302)
        self.client.post(reverse('guardias_anular_registro', args=[a.pk]), {'motivo':'prueba'})
        a.refresh_from_db()
        self.assertEqual(a.estado, 'CONFIRMADA')

    def test_generacion_y_aceptacion_propia(self):
        periodo = {'mes':self.fecha.month, 'anio':self.fecha.year}
        self.client.force_login(self.enc)
        self.client.post(reverse('guardias_generar_liquidaciones'), periodo)
        self.assertFalse(LiquidacionMensual.objects.exists())
        self.transferir()
        self.client.post(reverse('guardias_generar_liquidaciones'), periodo)
        l = LiquidacionMensual.objects.get(usuario=self.op)
        self.assertEqual(l.total_generado, Decimal('4.00'))
        self.client.force_login(self.otro)
        self.assertEqual(self.client.post(reverse('aceptar_liquidacion', args=[l.pk])).status_code, 404)
        self.client.force_login(self.op)
        self.assertEqual(self.client.get(reverse('mis_ingresos'), periodo).status_code, 200)
        self.assertEqual(self.client.post(reverse('aceptar_liquidacion', args=[l.pk])).status_code, 302)
        l.refresh_from_db(); self.assertEqual(l.estado, 'ACEPTADA')
        self.client.force_login(self.enc)
        self.client.post(reverse('guardias_cerrar_liquidaciones'), periodo)
        l.refresh_from_db(); self.assertEqual(l.estado, 'CERRADA')

    def test_registro_manual_nuevo_bloqueado(self):
        self.client.force_login(self.enc)
        self.client.post(reverse('registrar_actividad'), {'usuario':self.op.pk, 'tipo_actividad':self.tipo.pk,
            'lugar':self.lugar.pk, 'fecha':self.fecha.isoformat(), 'cantidad':'8'})
        self.assertFalse(RegistroActividad.objects.exists())

    def test_falta_incompatible(self):
        falta = TipoActividad.objects.create(nombre='Falta', unidad='DIA', valor=Decimal('0.00'))
        RegistroActividad.objects.create(usuario=self.op, tipo_actividad=falta, lugar=self.lugar,
            fecha=self.fecha, cantidad=1, valor_unitario=Decimal('0'), valor_total=Decimal('0'), estado='CONFIRMADA')
        self.transferir()
        self.assertFalse(RegistroActividad.objects.filter(produccion_locomotora=self.registro).exists())

    def test_cierre_con_produccion_pendiente(self):
        self.transferir()
        periodo = {'mes':self.fecha.month, 'anio':self.fecha.year}
        self.client.post(reverse('guardias_generar_liquidaciones'), periodo)
        l = LiquidacionMensual.objects.get(usuario=self.op)
        self.client.force_login(self.op)
        self.client.post(reverse('aceptar_liquidacion', args=[l.pk]))
        RegistroProduccion.objects.create(operador=self.op, lugar=self.lugar, fecha=self.fecha,
            cantidad=3, estado='PENDIENTE')
        self.client.force_login(self.enc)
        self.client.post(reverse('guardias_cerrar_liquidaciones'), periodo)
        l.refresh_from_db(); self.assertEqual(l.estado, 'ACEPTADA')
