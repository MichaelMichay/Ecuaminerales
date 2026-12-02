from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from usuarios.models import Usuario, Rol

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    CodigoBarras,
    MovimientoInventario,
)


class PruebasConsultaCodigos(TestCase):

    def setUp(self):

        # Roles de prueba.
        rol_bodeguero, _ = Rol.objects.get_or_create(
            nombre_rol='Bodeguero'
        )

        rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )

        rol_perforista, _ = Rol.objects.get_or_create(
            nombre_rol='Perforista'
        )

        # Usuarios de prueba.
        self.bodeguero = Usuario.objects.create_user(
            username='bodega_scan_test',
            password='PruebaSegura123',
            cedula='1234567821',
            telefono='0999980021',
            rol=rol_bodeguero,
            estado=True
        )

        self.administrador = Usuario.objects.create_user(
            username='admin_scan_test',
            password='PruebaSegura123',
            cedula='1234567822',
            telefono='0999980022',
            rol=rol_admin,
            estado=True
        )

        self.perforista = Usuario.objects.create_user(
            username='perforista_scan_test',
            password='PruebaSegura123',
            cedula='1234567823',
            telefono='0999980023',
            rol=rol_perforista,
            estado=True
        )

        # Categoría.
        self.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoria escaneo prueba'
        )

        # Producto.
        self.insumo = Insumo.objects.create(
            nombre_insumo='PRODUCTO ESCANEO PRUEBA',
            tipo_insumo='OTRO',
            stock=Decimal('25.50'),
            stock_minimo=Decimal('0.00'),
            unidad_medida='UNIDAD',
            nivel_peligrosidad='BAJO',
            categoria=self.categoria,
            costo_adquisicion=Decimal('1.00'),
            valor_referencial=Decimal('2.50'),
            estado=True
        )

        # Lote.
        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-SCAN-001',
            stock_inicial=Decimal('25.50'),
            stock_actual=Decimal('25.50'),
            provisional=False,
            activo=True
        )

        # Código de barras.
        self.codigo = CodigoBarras.objects.create(
            lote=self.lote,
            codigo='CB-SCAN-001',
            activo=True
        )

        self.url = reverse(
            'despacho_rapido:consultar_codigo_barras'
        )

    def consultar(self, codigo='CB-SCAN-001'):

        self.client.force_login(self.bodeguero)

        return self.client.post(
            self.url,
            {'codigo': codigo}
        )

    def test_codigo_valido_devuelve_datos_correctos(self):

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 200)

        datos = respuesta.json()

        self.assertTrue(datos['ok'])

        self.assertEqual(
            datos['producto']['nombre'],
            'PRODUCTO ESCANEO PRUEBA'
        )

        self.assertEqual(
            datos['lote']['numero_lote'],
            'LOTE-SCAN-001'
        )

        self.assertEqual(
            datos['lote']['stock_disponible'],
            '25.50'
        )

        self.assertEqual(
            datos['producto']['valor_referencial'],
            '2.50'
        )

    def test_consulta_no_modifica_stock(self):

        stock_anterior = self.insumo.stock
        stock_lote_anterior = self.lote.stock_actual

        movimientos_anteriores = (
            MovimientoInventario.objects.count()
        )

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 200)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            stock_anterior
        )

        self.assertEqual(
            self.lote.stock_actual,
            stock_lote_anterior
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            movimientos_anteriores
        )

    def test_codigo_inexistente(self):

        respuesta = self.consultar('CODIGO-NO-EXISTE')

        self.assertEqual(respuesta.status_code, 404)

        self.assertFalse(respuesta.json()['ok'])

    def test_codigo_vacio(self):

        respuesta = self.consultar('')

        self.assertEqual(respuesta.status_code, 400)

    def test_codigo_demasiado_largo(self):

        respuesta = self.consultar('A' * 151)

        self.assertEqual(respuesta.status_code, 400)

    def test_codigo_inactivo(self):

        self.codigo.activo = False
        self.codigo.save(update_fields=['activo'])

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 404)

    def test_producto_inactivo(self):

        self.insumo.estado = False
        self.insumo.save(update_fields=['estado'])

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 409)

    def test_lote_inactivo(self):

        self.lote.activo = False
        self.lote.save(update_fields=['activo'])

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 409)

    def test_lote_provisional(self):

        self.lote.provisional = True
        self.lote.save(update_fields=['provisional'])

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 409)

    def test_lote_sin_stock(self):

        self.lote.stock_actual = Decimal('0.00')
        self.lote.save(update_fields=['stock_actual'])

        self.insumo.stock = Decimal('0.00')
        self.insumo.save(update_fields=['stock'])

        respuesta = self.consultar()

        self.assertEqual(respuesta.status_code, 409)

    def test_no_permitir_consulta_get(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 405)

    def test_usuario_sin_sesion_no_puede_consultar(self):

        respuesta = self.client.post(
            self.url,
            {'codigo': 'CB-SCAN-001'}
        )

        self.assertIn(
            respuesta.status_code,
            [302, 403]
        )

    def test_administrador_no_puede_consultar(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.post(
            self.url,
            {'codigo': 'CB-SCAN-001'}
        )

        self.assertIn(
            respuesta.status_code,
            [302, 403]
        )

    def test_perforista_no_puede_consultar(self):

        self.client.force_login(self.perforista)

        respuesta = self.client.post(
            self.url,
            {'codigo': 'CB-SCAN-001'}
        )

        self.assertIn(
            respuesta.status_code,
            [302, 403]
        )