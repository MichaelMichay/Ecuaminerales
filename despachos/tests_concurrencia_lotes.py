
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.db import connections, OperationalError
from django.test import TransactionTestCase

from usuarios.models import Usuario, Rol

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    LugarConsumo,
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


class PruebasConcurrenciaLotes(TransactionTestCase):

    def setUp(self):

        # ======================================
        # CREAR USUARIOS DE PRUEBA
        # ======================================

        rol_bodeguero = Rol.objects.create(
            nombre_rol='Bodeguero'
        )

        self.bodeguero1 = Usuario.objects.create_user(
            username='bodeguero_concurrencia_1',
            password='PruebaSegura123!',
            cedula='0505050505',
            telefono='0993333333',
            rol=rol_bodeguero
        )

        self.bodeguero2 = Usuario.objects.create_user(
            username='bodeguero_concurrencia_2',
            password='PruebaSegura123!',
            cedula='0606060606',
            telefono='0994444444',
            rol=rol_bodeguero
        )

        rol_perforista = Rol.objects.create(
            nombre_rol='Perforista'
        )

        self.perforista = Usuario.objects.create_user(
            username='perforista_concurrencia',
            password='PruebaSegura123!',
            cedula='0707070707',
            telefono='0995555555',
            rol=rol_perforista
        )

        # ======================================
        # CREAR PRODUCTO Y LOTE
        # ======================================

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Prueba de concurrencia'
        )

        self.insumo = Insumo.objects.create(
            nombre_insumo='Mecha concurrencia',
            tipo_insumo='MECHA',
            descripcion='Producto de prueba',
            unidad_medida='Metros',
            nivel_peligrosidad='Controlado',
            categoria=categoria,
            stock=Decimal('15.00'),
            stock_minimo=Decimal('1.00'),
            estado=True
        )

        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-CONCURRENCIA-001',
            stock_inicial=Decimal('15.00'),
            stock_actual=Decimal('15.00'),
            provisional=False,
            activo=True
        )

        # ======================================
        # CREAR ORDEN
        # ======================================

        lugar = LugarConsumo.objects.create(
            nombre='Lugar concurrencia'
        )

        self.orden = OrdenTiro.objects.create(
            codigo_orden='OT-CONC-001',
            cantidad_tiros=2,
            estado='PENDIENTE',
            perforista=self.perforista,
            bodeguero=self.bodeguero1,
            lugar=lugar
        )

        self.material = MaterialOrden.objects.create(
            orden_tiro=self.orden,
            insumo=self.insumo,
            cantidad=Decimal('4.50')
        )

    # ==========================================
    # PRUEBA DE DOS CONFIRMACIONES SIMULTÁNEAS
    # ==========================================

    def test_dos_bodegueros_misma_orden(self):

        barrera = Barrier(2)

        asignaciones = [
            {
                'material_id': self.material.id,
                'lote_id': self.lote.id,
                'cantidad': '4.50'
            }
        ]

        def intentar_confirmar(usuario_id):

            try:

                # Ambos trabajadores intentan
                # comenzar al mismo tiempo.
                barrera.wait(timeout=15)

                usuario = Usuario.objects.get(
                    pk=usuario_id
                )

                despacho = confirmar_despacho_por_lotes(
                    orden_id=self.orden.id,
                    usuario=usuario,
                    asignaciones=asignaciones
                )

                return ('CONFIRMADO', despacho.id)

            except ErrorDespachoLotes as error:

                return ('RECHAZADO', str(error))

            except OperationalError as error:

                # SQLite puede rechazar escrituras
                # simultáneas por bloqueo.
                if 'locked' in str(error).lower():
                    return ('BLOQUEADO', str(error))

                raise

            finally:

                # Cada hilo cierra sus propias
                # conexiones de base de datos.
                connections.close_all()

        # ======================================
        # EJECUTAR DOS SOLICITUDES
        # ======================================

        with ThreadPoolExecutor(
            max_workers=2
        ) as executor:

            futuro1 = executor.submit(
                intentar_confirmar,
                self.bodeguero1.id
            )

            futuro2 = executor.submit(
                intentar_confirmar,
                self.bodeguero2.id
            )

            resultados = [
                futuro1.result(timeout=30),
                futuro2.result(timeout=30)
            ]

        print(
            '\nResultados de concurrencia:',
            resultados
        )

        # ======================================
        # VERIFICAR UNA SOLA CONFIRMACIÓN
        # ======================================

        confirmados = [
            resultado
            for resultado in resultados
            if resultado[0] == 'CONFIRMADO'
        ]

        self.assertEqual(
            len(confirmados),
            1,
            f'Resultados inesperados: {resultados}'
        )

        self.assertEqual(
            Despacho.objects.count(),
            1
        )

        self.assertEqual(
            DetalleDespacho.objects.count(),
            1
        )

        # ======================================
        # VERIFICAR STOCK
        # ======================================

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()
        self.orden.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('10.50')
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal('10.50')
        )

        self.assertEqual(
            self.orden.estado,
            'DESPACHADA'
        )

        # ======================================
        # VERIFICAR KARDEX
        # ======================================

        movimientos = MovimientoInventario.objects.filter(
            tipo_movimiento='SALIDA',
            despacho__orden_tiro=self.orden
        )

        self.assertEqual(
            movimientos.count(),
            1
        )

        movimiento = movimientos.get()

        self.assertEqual(
            movimiento.cantidad,
            Decimal('4.50')
        )

        self.assertEqual(
            movimiento.stock_anterior,
            Decimal('15.00')
        )

        self.assertEqual(
            movimiento.stock_actual,
            Decimal('10.50')
        )

        self.assertEqual(
            movimiento.lote_id,
            self.lote.id
        )


    def test_dos_ordenes_compiten_por_mismo_lote(self):

        # Primera orden: solicita 10 unidades.
        self.material.cantidad = Decimal('10.00')
        self.material.save(update_fields=['cantidad'])

        # Segunda orden: solicita otras 10 unidades.
        segunda_orden = OrdenTiro.objects.create(
            codigo_orden='OT-CONC-002',
            cantidad_tiros=2,
            estado='PENDIENTE',
            perforista=self.perforista,
            bodeguero=self.bodeguero2,
            lugar=self.orden.lugar
        )

        segundo_material = MaterialOrden.objects.create(
            orden_tiro=segunda_orden,
            insumo=self.insumo,
            cantidad=Decimal('10.00')
        )

        # Disponibles: 15 unidades.
        # Solicitadas entre ambas órdenes: 20 unidades.
        barrera = Barrier(2)

        def intentar_despachar(orden_id, material_id, usuario_id):

            try:
                usuario = Usuario.objects.get(pk=usuario_id)

                barrera.wait(timeout=15)

                confirmar_despacho_por_lotes(
                    orden_id=orden_id,
                    usuario=usuario,
                    asignaciones=[{
                        'material_id': material_id,
                        'lote_id': self.lote.id,
                        'cantidad': '10.00'
                    }]
                )

                return 'CONFIRMADO'

            except ErrorDespachoLotes:
                return 'RECHAZADO'

            except OperationalError as error:
                if 'locked' in str(error).lower():
                    return 'BLOQUEADO'
                raise

            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:

            futuro1 = executor.submit(
                intentar_despachar,
                self.orden.id,
                self.material.id,
                self.bodeguero1.id
            )

            futuro2 = executor.submit(
                intentar_despachar,
                segunda_orden.id,
                segundo_material.id,
                self.bodeguero2.id
            )

            resultados = [
                futuro1.result(timeout=30),
                futuro2.result(timeout=30)
            ]

        print(
            '\nResultados de órdenes diferentes:',
            resultados
        )

        # Solo una orden puede completarse.
        self.assertEqual(
            resultados.count('CONFIRMADO'),
            1
        )

        # Verificar existencias generales y por lote.
        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal('5.00')
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal('5.00')
        )

        # No deben existir dos despachos.
        self.assertEqual(
            Despacho.objects.count(),
            1
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                tipo_movimiento='SALIDA'
            ).count(),
            1
        )

        # Verificar estados de ambas órdenes.
        self.orden.refresh_from_db()
        segunda_orden.refresh_from_db()

        estados = [
            self.orden.estado,
            segunda_orden.estado
        ]

        self.assertEqual(
            estados.count('DESPACHADA'),
            1
        )

        self.assertEqual(
            estados.count('PENDIENTE'),
            1
        )
