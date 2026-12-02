from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    CodigoBarras,
    MovimientoInventario,
)

from usuarios.models import Usuario, Rol
from reportes.models import Auditoria


class PruebasCodigosBarras(TestCase):

    def setUp(self):

        # Crear roles.
        rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )

        rol_bodeguero, _ = Rol.objects.get_or_create(
            nombre_rol='Bodeguero'
        )

        rol_perforista, _ = Rol.objects.get_or_create(
            nombre_rol='Perforista'
        )

        # Crear usuarios de prueba.
        self.administrador = Usuario.objects.create_user(
            username='admin_barras_test',
            password='PruebaSegura123',
            cedula='1234567811',
            telefono='0999980011',
            rol=rol_admin,
            estado=True
        )

        self.bodeguero = Usuario.objects.create_user(
            username='bodeguero_barras_test',
            password='PruebaSegura123',
            cedula='1234567812',
            telefono='0999980012',
            rol=rol_bodeguero,
            estado=True
        )

        self.perforista = Usuario.objects.create_user(
            username='perforista_barras_test',
            password='PruebaSegura123',
            cedula='1234567813',
            telefono='0999980013',
            rol=rol_perforista,
            estado=True
        )

        # Crear categoría.
        self.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría prueba códigos'
        )

        # Crear producto de prueba.
        self.insumo = Insumo.objects.create(
            nombre_insumo='PRODUCTO PRUEBA CODIGOS',
            tipo_insumo='OTRO',
            stock=Decimal('10.50'),
            stock_minimo=Decimal('0.00'),
            unidad_medida='UNIDAD',
            nivel_peligrosidad='BAJO',
            categoria=self.categoria,
            costo_adquisicion=Decimal('1.00'),
            valor_referencial=Decimal('2.00'),
            estado=True
        )

        # Primer lote.
        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-CB-001',
            stock_inicial=Decimal('6.50'),
            stock_actual=Decimal('6.50'),
            provisional=False,
            activo=True
        )

        # Segundo lote del mismo producto.
        self.otro_lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-CB-002',
            stock_inicial=Decimal('4.00'),
            stock_actual=Decimal('4.00'),
            provisional=False,
            activo=True
        )

        self.url = reverse('registrar_codigo_barras')

    def registrar(self, usuario, lote=None, codigo='CB-PRUEBA-001'):

        self.client.force_login(usuario)

        return self.client.post(
            self.url,
            {
                'lote': lote.pk if lote else self.lote.pk,
                'codigo': codigo,
            }
        )

    def test_administrador_puede_abrir_formulario(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

        self.assertTemplateUsed(
            respuesta,
            'inventario/registrar_codigo_barras.html'
        )

    def test_bodeguero_puede_abrir_formulario(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

    def test_administrador_puede_registrar_codigo(self):

        respuesta = self.registrar(
            self.administrador,
            codigo='CB-ADMIN-001'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.assertTrue(
            CodigoBarras.objects.filter(
                codigo='CB-ADMIN-001',
                lote=self.lote,
                activo=True
            ).exists()
        )

    def test_bodeguero_puede_registrar_sin_modificar_stock(self):

        stock_general_anterior = self.insumo.stock
        stock_lote_anterior = self.lote.stock_actual

        movimientos_anteriores = (
            MovimientoInventario.objects.count()
        )

        respuesta = self.registrar(
            self.bodeguero,
            codigo='CB-BODEGA-001'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertTrue(
            CodigoBarras.objects.filter(
                codigo='CB-BODEGA-001',
                lote=self.lote,
                activo=True
            ).exists()
        )

        # El registro no debe modificar existencias.
        self.assertEqual(
            self.insumo.stock,
            stock_general_anterior
        )

        self.assertEqual(
            self.lote.stock_actual,
            stock_lote_anterior
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            movimientos_anteriores
        )

    def test_registro_genera_auditoria(self):

        self.registrar(
            self.administrador,
            codigo='CB-AUDITORIA-001'
        )

        self.assertTrue(
            Auditoria.objects.filter(
                usuario=self.administrador,
                accion='REGISTRO CÓDIGO DE BARRAS'
            ).exists()
        )

    def test_usuario_sin_sesion_no_puede_registrar(self):

        respuesta = self.client.post(
            self.url,
            {
                'lote': self.lote.pk,
                'codigo': 'CB-SIN-SESION'
            }
        )

        self.assertIn(respuesta.status_code, [302, 403])

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-SIN-SESION'
            ).exists()
        )

    def test_perforista_no_puede_registrar(self):

        respuesta = self.registrar(
            self.perforista,
            codigo='CB-PERFORISTA'
        )

        self.assertIn(respuesta.status_code, [302, 403])

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-PERFORISTA'
            ).exists()
        )

    def test_rechazar_codigo_duplicado(self):

        CodigoBarras.objects.create(
            lote=self.lote,
            codigo='CB-DUPLICADO',
            activo=True
        )

        # Intentar usarlo en otro lote.
        respuesta = self.registrar(
            self.bodeguero,
            lote=self.otro_lote,
            codigo='CB-DUPLICADO'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertEqual(
            CodigoBarras.objects.filter(
                codigo='CB-DUPLICADO'
            ).count(),
            1
        )

    def test_impedir_dos_codigos_activos_en_mismo_lote(self):

        CodigoBarras.objects.create(
            lote=self.lote,
            codigo='CB-PRIMERO',
            activo=True
        )

        respuesta = self.registrar(
            self.administrador,
            codigo='CB-SEGUNDO'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-SEGUNDO'
            ).exists()
        )

    def test_impedir_producto_inactivo(self):

        self.insumo.estado = False
        self.insumo.save(update_fields=['estado'])

        respuesta = self.registrar(
            self.bodeguero,
            codigo='CB-PRODUCTO-INACTIVO'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-PRODUCTO-INACTIVO'
            ).exists()
        )

    def test_impedir_lote_inactivo(self):

        self.lote.activo = False
        self.lote.save(update_fields=['activo'])

        respuesta = self.registrar(
            self.bodeguero,
            codigo='CB-LOTE-INACTIVO'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-LOTE-INACTIVO'
            ).exists()
        )

    def test_impedir_lote_provisional(self):

        self.lote.provisional = True
        self.lote.save(update_fields=['provisional'])

        respuesta = self.registrar(
            self.administrador,
            codigo='CB-PROVISIONAL'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-PROVISIONAL'
            ).exists()
        )

    def test_impedir_lote_sin_stock(self):

        self.lote.stock_actual = Decimal('0.00')
        self.lote.save(update_fields=['stock_actual'])

        # Mantener los saldos de prueba consistentes.
        self.insumo.stock = Decimal('4.00')
        self.insumo.save(update_fields=['stock'])

        respuesta = self.registrar(
            self.bodeguero,
            codigo='CB-SIN-STOCK'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertFalse(
            CodigoBarras.objects.filter(
                codigo='CB-SIN-STOCK'
            ).exists()
        )