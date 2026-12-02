
from decimal import Decimal

from django.test import TestCase
from unittest.mock import patch
from usuarios.models import Usuario, Rol

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LugarConsumo,
    LoteInsumo,
    MovimientoInventario,
)

from despachos.models import (
    OrdenTiro,
    MaterialOrden,
    Despacho,
    DetalleDespacho,
)

from despachos.servicios_lotes import (
    confirmar_despacho_por_lotes,
    ErrorDespachoLotes,
)


class PruebasDespachoPorLotes(TestCase):
    """
    Pruebas de integración del sistema de despachos
    por lotes de ECUAMINERALES.

    Django crea una base de datos de prueba independiente.
    No se modifican las existencias del inventario real.
    """

    def setUp(self):
        """
        Crear usuarios, insumo, lotes y orden de prueba.
        """

        # ==========================================
        # 1. CREAR ROLES
        # ==========================================

        rol_bodeguero = Rol.objects.create(
            nombre_rol='Bodeguero'
        )

        rol_perforista = Rol.objects.create(
            nombre_rol='Perforista'
        )

        # ==========================================
        # 2. CREAR USUARIOS
        # ==========================================

        self.bodeguero = Usuario.objects.create_user(
            username='bodeguero_prueba',
            password='PruebaSegura123!',
            cedula='0101010101',
            telefono='0999999999',
            rol=rol_bodeguero
        )

        self.perforista = Usuario.objects.create_user(
            username='perforista_prueba',
            password='PruebaSegura123!',
            cedula='0202020202',
            telefono='0988888888',
            rol=rol_perforista
        )

        # ==========================================
        # 3. CREAR CATEGORÍA
        # ==========================================

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Material de prueba'
        )

        # ==========================================
        # 4. CREAR INSUMO
        # ==========================================

        self.insumo = Insumo.objects.create(
            nombre_insumo='Mecha de prueba',
            tipo_insumo='MECHA',
            descripcion='Insumo utilizado en pruebas',
            unidad_medida='Metros',
            nivel_peligrosidad='Controlado',
            categoria=categoria,
            stock=Decimal('15.00'),
            stock_minimo=Decimal('1.00'),
            estado=True
        )

        # ==========================================
        # 5. CREAR LOTES
        # ==========================================

        self.lote1 = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-LOTE-001',
            stock_inicial=Decimal('9.00'),
            stock_actual=Decimal('9.00'),
            provisional=False,
            activo=True
        )

        self.lote2 = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-LOTE-002',
            stock_inicial=Decimal('6.00'),
            stock_actual=Decimal('6.00'),
            provisional=False,
            activo=True
        )

        # ==========================================
        # 6. CREAR LUGAR DE CONSUMO
        # ==========================================

        lugar = LugarConsumo.objects.create(
            nombre='Lugar de prueba'
        )

        # ==========================================
        # 7. CREAR ORDEN DE TIRO
        # ==========================================

        self.orden = OrdenTiro.objects.create(
            codigo_orden='OT-9001',
            cantidad_tiros=2,
            estado='PENDIENTE',
            perforista=self.perforista,
            bodeguero=self.bodeguero,
            lugar=lugar
        )

        # ==========================================
        # 8. CREAR MATERIAL SOLICITADO
        # ==========================================

        self.material = MaterialOrden.objects.create(
            orden_tiro=self.orden,
            insumo=self.insumo,
            cantidad=Decimal('4.50')
        )

    # ==============================================
    # FUNCIONES AUXILIARES
    # ==============================================

    def asignaciones_validas(self):
        """
        Distribuir 4.50 unidades entre dos lotes.
        """

        return [
            {
                'material_id': self.material.id,
                'lote_id': self.lote1.id,
                'cantidad': '2.50'
            },
            {
                'material_id': self.material.id,
                'lote_id': self.lote2.id,
                'cantidad': '2.00'
            }
        ]

    def confirmar(self, asignaciones=None):
        """
        Ejecutar el servicio de despacho por lotes.
        """

        if asignaciones is None:
            asignaciones = self.asignaciones_validas()

        return confirmar_despacho_por_lotes(
            orden_id=self.orden.id,
            usuario=self.bodeguero,
            asignaciones=asignaciones
        )

    def comprobar_sin_descuentos(self):
        """
        Comprobar que un despacho rechazado
        no modificó las existencias.
        """

        self.insumo.refresh_from_db()
        self.lote1.refresh_from_db()
        self.lote2.refresh_from_db()
        self.orden.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('15.00')
        )

        self.assertEqual(
            self.lote1.stock_actual,
            Decimal('9.00')
        )

        self.assertEqual(
            self.lote2.stock_actual,
            Decimal('6.00')
        )

        self.assertEqual(
            self.orden.estado,
            'PENDIENTE'
        )

        self.assertEqual(
            Despacho.objects.count(),
            0
        )

        self.assertEqual(
            DetalleDespacho.objects.count(),
            0
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            0
        )

    # ==============================================
    # PRUEBA 1: DESCUENTO CORRECTO
    # ==============================================

    def test_descuento_correcto_por_lotes(self):

        despacho = self.confirmar()

        self.insumo.refresh_from_db()
        self.lote1.refresh_from_db()
        self.lote2.refresh_from_db()
        self.orden.refresh_from_db()

        # Stock general:
        # 15.00 - 4.50 = 10.50

        self.assertEqual(
            self.insumo.stock,
            Decimal('10.50')
        )

        # Lote 1:
        # 9.00 - 2.50 = 6.50

        self.assertEqual(
            self.lote1.stock_actual,
            Decimal('6.50')
        )

        # Lote 2:
        # 6.00 - 2.00 = 4.00

        self.assertEqual(
            self.lote2.stock_actual,
            Decimal('4.00')
        )

        self.assertEqual(
            self.orden.estado,
            'DESPACHADA'
        )

        # Dos movimientos, uno por cada lote.

        movimientos = list(
            MovimientoInventario.objects.filter(
                despacho=despacho,
                tipo_movimiento='SALIDA'
            ).order_by('id')
        )

        self.assertEqual(
            len(movimientos),
            2
        )

        self.assertEqual(
            movimientos[0].cantidad,
            Decimal('2.50')
        )

        self.assertEqual(
            movimientos[1].cantidad,
            Decimal('2.00')
        )

        self.assertEqual(
            movimientos[0].stock_anterior,
            Decimal('15.00')
        )

        self.assertEqual(
            movimientos[0].stock_actual,
            Decimal('12.50')
        )

        self.assertEqual(
            movimientos[1].stock_actual,
            Decimal('10.50')
        )

        # Verificar relación de movimientos con lotes.

        self.assertEqual(
            {m.lote_id for m in movimientos},
            {self.lote1.id, self.lote2.id}
        )

        # Comprobar detalle del despacho.

        detalle = DetalleDespacho.objects.get(
            despacho=despacho
        )

        self.assertEqual(
            detalle.cantidad,
            Decimal('4.50')
        )

        # Verificar consistencia final del inventario.

        self.assertEqual(
            self.insumo.stock,
            self.lote1.stock_actual
            + self.lote2.stock_actual
        )

    # ==============================================
    # PRUEBA 2: IMPEDIR DESPACHO DUPLICADO
    # ==============================================

    def test_impedir_despacho_duplicado(self):

        self.confirmar()

        with self.assertRaises(ErrorDespachoLotes):
            self.confirmar()

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('10.50')
        )

        self.assertEqual(
            Despacho.objects.count(),
            1
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            2
        )

    # ==============================================
    # PRUEBA 3: CANTIDAD INCOMPLETA
    # ==============================================

    def test_rechazar_cantidad_incompleta(self):

        asignaciones = [
            {
                'material_id': self.material.id,
                'lote_id': self.lote1.id,
                'cantidad': '4.00'
            }
        ]

        with self.assertRaises(ErrorDespachoLotes):
            self.confirmar(asignaciones)

        self.comprobar_sin_descuentos()

    # ==============================================
    # PRUEBA 4: STOCK INSUFICIENTE
    # ==============================================

    def test_rechazar_stock_insuficiente(self):

        # El material solicita 10.00 unidades,
        # pero el lote 1 dispone de 9.00.

        self.material.cantidad = Decimal('10.00')
        self.material.save(
            update_fields=['cantidad']
        )

        asignaciones = [
            {
                'material_id': self.material.id,
                'lote_id': self.lote1.id,
                'cantidad': '10.00'
            }
        ]

        with self.assertRaises(ErrorDespachoLotes):
            self.confirmar(asignaciones)

        self.comprobar_sin_descuentos()

    # ==============================================
    # PRUEBA 5: BLOQUEAR LOTE PROVISIONAL
    # ==============================================

    def test_impedir_lote_provisional(self):

        self.lote1.provisional = True

        self.lote1.save(
            update_fields=['provisional']
        )

        with self.assertRaises(ErrorDespachoLotes):
            self.confirmar()

        self.comprobar_sin_descuentos()

    # ==============================================
    # PRUEBA 6: BLOQUEAR PRODUCTO INACTIVO
    # ==============================================

    def test_impedir_producto_inactivo(self):

        self.insumo.estado = False

        self.insumo.save(
            update_fields=['estado']
        )

        with self.assertRaises(ErrorDespachoLotes):
            self.confirmar()

        self.comprobar_sin_descuentos()

    # ==============================================
    # PRUEBA 7: USUARIO NO AUTORIZADO
    # ==============================================

    def test_impedir_usuario_no_autorizado(self):

        with self.assertRaises(ErrorDespachoLotes):

            confirmar_despacho_por_lotes(
                orden_id=self.orden.id,
                usuario=self.perforista,
                asignaciones=self.asignaciones_validas()
            )

        self.comprobar_sin_descuentos()

    # ==========================================
    # PRUEBA 8: REVERSIÓN AUTOMÁTICA
    # ==========================================

    def test_reversion_si_falla_el_segundo_movimiento(self):

        crear_original = MovimientoInventario.objects.create
        llamadas = 0

        def crear_movimiento_con_fallo(*args, **kwargs):

            nonlocal llamadas
            llamadas += 1

            # Simular fallo después de registrar
            # correctamente el primer movimiento.
            if llamadas == 2:
                raise RuntimeError(
                    'Fallo simulado en el segundo movimiento.'
                )

            return crear_original(*args, **kwargs)

        with patch(
            'despachos.servicios_lotes.MovimientoInventario.objects.create',
            side_effect=crear_movimiento_con_fallo
        ):

            with self.assertRaises(RuntimeError):
                self.confirmar()

        # Verificar que se intentaron dos movimientos.
        self.assertEqual(llamadas, 2)

        # No debe quedar ningún descuento,
        # despacho ni movimiento guardado.
        self.comprobar_sin_descuentos()
