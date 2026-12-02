from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    MovimientoInventario,
)

from usuarios.models import Usuario, Rol


class PruebasAgregarStock(TestCase):

    def setUp(self):

        # Crear usuario autorizado.
        rol, _ = Rol.objects.get_or_create(
            nombre_rol='Bodeguero'
        )

        self.usuario = Usuario.objects.create_user(
            username='bodeguero_prueba',
            password='PruebaSegura123',
            first_name='Bodeguero',
            last_name='Prueba',
            cedula='1234567890',
            telefono='0999999999',
            rol=rol,
            estado=True
        )

        self.client.force_login(self.usuario)

        # Crear categoría.
        self.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría de prueba'
        )

        # Crear producto sin existencias.
        self.insumo = Insumo.objects.create(
            nombre_insumo='PRODUCTO PRUEBA',
            tipo_insumo='OTRO',
            descripcion='Producto para pruebas',
            stock=Decimal('0.00'),
            stock_minimo=Decimal('0.00'),
            unidad_medida='UNIDAD',
            nivel_peligrosidad='BAJO',
            categoria=self.categoria,
            costo_adquisicion=Decimal('1.00'),
            valor_referencial=Decimal('1.50'),
            estado=True
        )

        self.url = reverse(
            'agregar_stock',
            kwargs={
                'insumo_id': self.insumo.id
            }
        )

    def registrar_entrada(
        self,
        cantidad,
        numero_lote='LOTE-PRUEBA-001',
        fecha=None
    ):

        return self.client.post(
            self.url,
            {
                'cantidad': cantidad,
                'numero_lote': numero_lote,
                'fecha': (
                    fecha or timezone.localdate().isoformat()
                ),
                'observacion': 'Entrada de prueba'
            }
        )

    # =========================================
    # PRUEBA 1: CREAR UN LOTE NUEVO
    # =========================================

    def test_crear_lote_con_stock_decimal(self):

        respuesta = self.registrar_entrada(
            cantidad='100.50'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.insumo.refresh_from_db()

        lote = LoteInsumo.objects.get(
            insumo=self.insumo,
            numero_lote='LOTE-PRUEBA-001'
        )

        self.assertEqual(
            self.insumo.stock,
            Decimal('100.50')
        )

        self.assertEqual(
            lote.stock_actual,
            Decimal('100.50')
        )

        self.assertEqual(
            lote.stock_inicial,
            Decimal('100.50')
        )

        self.assertFalse(lote.provisional)

    # =========================================
    # PRUEBA 2: AGREGAR STOCK AL MISMO LOTE
    # =========================================

    def test_agregar_stock_a_lote_existente(self):

        self.insumo.stock = Decimal('10.50')
        self.insumo.save(update_fields=['stock'])

        lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-PRUEBA-001',
            stock_inicial=Decimal('10.50'),
            stock_actual=Decimal('10.50'),
            provisional=False,
            activo=True
        )

        respuesta = self.registrar_entrada(
            cantidad='50.25'
        )

        self.assertEqual(respuesta.status_code, 302)

        self.insumo.refresh_from_db()
        lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('60.75')
        )

        self.assertEqual(
            lote.stock_actual,
            Decimal('60.75')
        )

        self.assertEqual(
            LoteInsumo.objects.filter(
                insumo=self.insumo
            ).count(),
            1
        )

    # =========================================
    # PRUEBA 3: RECHAZAR CANTIDADES INCORRECTAS
    # =========================================

    def test_rechazar_cantidades_invalidas(self):

        cantidades_invalidas = [
            '0',
            '-10',
            '1.234',
            'NaN',
            '10000000000'
        ]

        for cantidad in cantidades_invalidas:

            with self.subTest(cantidad=cantidad):

                respuesta = self.registrar_entrada(
                    cantidad=cantidad
                )

                self.assertEqual(
                    respuesta.status_code,
                    200
                )

                self.insumo.refresh_from_db()

                self.assertEqual(
                    self.insumo.stock,
                    Decimal('0.00')
                )

                self.assertEqual(
                    LoteInsumo.objects.count(),
                    0
                )

                self.assertEqual(
                    MovimientoInventario.objects.count(),
                    0
                )

    # =========================================
    # PRUEBA 4: IMPEDIR ENTRADAS EN LOTES INACTIVOS
    # =========================================

    def test_impedir_entrada_en_lote_inactivo(self):

        lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-INACTIVO',
            stock_inicial=Decimal('0.00'),
            stock_actual=Decimal('0.00'),
            provisional=False,
            activo=False
        )

        respuesta = self.registrar_entrada(
            cantidad='25.50',
            numero_lote='LOTE-INACTIVO'
        )

        self.assertEqual(respuesta.status_code, 200)

        self.insumo.refresh_from_db()
        lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('0.00')
        )

        self.assertEqual(
            lote.stock_actual,
            Decimal('0.00')
        )

        self.assertFalse(
            MovimientoInventario.objects.filter(
                insumo=self.insumo
            ).exists()
        )

    # =========================================
    # PRUEBA 5: VERIFICAR EL KARDEX
    # =========================================

    def test_registrar_movimiento_con_lote(self):

        respuesta = self.registrar_entrada(
            cantidad='125.75',
            numero_lote='LOTE-KARDEX'
        )

        self.assertEqual(respuesta.status_code, 302)

        movimiento = MovimientoInventario.objects.get(
            insumo=self.insumo,
            tipo_movimiento='ENTRADA'
        )

        self.assertEqual(
            movimiento.cantidad,
            Decimal('125.75')
        )

        self.assertEqual(
            movimiento.stock_anterior,
            Decimal('0.00')
        )

        self.assertEqual(
            movimiento.stock_actual,
            Decimal('125.75')
        )

        self.assertEqual(
            movimiento.lote.numero_lote,
            'LOTE-KARDEX'
        )

        self.assertEqual(
            movimiento.usuario,
            self.usuario
        )

    # =========================================
    # PRUEBA 6: IMPEDIR ENTRADAS EN PRODUCTOS INACTIVOS
    # =========================================

    def test_impedir_entrada_en_producto_inactivo(self):

        self.insumo.estado = False
        self.insumo.save(update_fields=['estado'])

        respuesta = self.registrar_entrada(
            cantidad='100.00'
        )

        self.assertEqual(respuesta.status_code, 404)

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('0.00')
        )

        self.assertFalse(
            LoteInsumo.objects.filter(
                insumo=self.insumo
            ).exists()
        )

        self.assertFalse(
            MovimientoInventario.objects.filter(
                insumo=self.insumo
            ).exists()
        )