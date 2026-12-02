"""Pruebas de anulación con reintegro por lote en ECUAMINERALES.

Se ejecutan en la base de datos temporal creada por Django.
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from usuarios.models import Rol, Usuario
from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    LugarConsumo,
    MovimientoInventario,
)
from despachos.models import OrdenTiro, MaterialOrden, Despacho
from despachos.servicios_lotes import confirmar_despacho_por_lotes
from despachos.servicios_anulacion import (
    ErrorAnulacionDespacho,
    anular_despacho_con_reintegro,
)
from polvorin.models import EntregaPolvorin
from reportes.models import Auditoria


class PruebasAnulacionDespacho(TestCase):

    def setUp(self):
        rol_admin = Rol.objects.create(nombre_rol='Administrador')
        rol_bodeguero = Rol.objects.create(nombre_rol='Bodeguero')
        rol_perforista = Rol.objects.create(nombre_rol='Perforista')
        rol_polvorinero = Rol.objects.create(nombre_rol='Polvorinero')

        def crear_usuario(nombre, cedula, rol):
            return Usuario.objects.create_user(
                username=nombre,
                password='PruebaSegura123!',
                cedula=cedula,
                telefono='0999999999',
                rol=rol,
            )

        self.administrador = crear_usuario(
            'administrador_anulacion', '1100000001', rol_admin
        )
        self.bodeguero = crear_usuario(
            'bodeguero_anulacion', '1100000002', rol_bodeguero
        )
        self.perforista = crear_usuario(
            'perforista_anulacion', '1100000003', rol_perforista
        )
        self.polvorinero = crear_usuario(
            'polvorinero_anulacion', '1100000004', rol_polvorinero
        )

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría prueba de anulación'
        )
        self.insumo = Insumo.objects.create(
            nombre_insumo='Material de prueba de anulación',
            tipo_insumo='MECHA',
            descripcion='Exclusivo de pruebas automatizadas',
            unidad_medida='Metros',
            nivel_peligrosidad='Controlado',
            categoria=categoria,
            stock=Decimal('15.00'),
            stock_minimo=Decimal('1.00'),
            estado=True,
        )
        self.lote1 = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-ANUL-001',
            stock_inicial=Decimal('9.00'),
            stock_actual=Decimal('9.00'),
            provisional=False,
            activo=True,
        )
        self.lote2 = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-ANUL-002',
            stock_inicial=Decimal('6.00'),
            stock_actual=Decimal('6.00'),
            provisional=False,
            activo=True,
        )
        lugar = LugarConsumo.objects.create(
            nombre='Lugar prueba de anulación'
        )
        self.orden = OrdenTiro.objects.create(
            codigo_orden='OT-ANUL-001',
            cantidad_tiros=2,
            estado='PENDIENTE',
            perforista=self.perforista,
            bodeguero=self.bodeguero,
            lugar=lugar,
        )
        material = MaterialOrden.objects.create(
            orden_tiro=self.orden,
            insumo=self.insumo,
            cantidad=Decimal('4.50'),
        )

        # Primero se confirma un despacho real, pero SOLO en la BD de prueba.
        self.despacho = confirmar_despacho_por_lotes(
            orden_id=self.orden.pk,
            usuario=self.bodeguero,
            asignaciones=[
                {
                    'material_id': material.pk,
                    'lote_id': self.lote1.pk,
                    'cantidad': '2.50',
                },
                {
                    'material_id': material.pk,
                    'lote_id': self.lote2.pk,
                    'cantidad': '2.00',
                },
            ],
        )

    def anular(self, **cambios):
        parametros = {
            'despacho_id': self.despacho.pk,
            'usuario': self.administrador,
            'motivo': 'Devolución física verificada y documentada.',
            'referencia_acta': 'ACTA-PRUEBA-001',
            'devolucion_fisica_confirmada': True,
        }
        parametros.update(cambios)
        return anular_despacho_con_reintegro(**parametros)

    def comprobar_sin_reintegro(self):
        self.insumo.refresh_from_db()
        self.lote1.refresh_from_db()
        self.lote2.refresh_from_db()
        self.orden.refresh_from_db()
        self.despacho.refresh_from_db()

        self.assertEqual(self.insumo.stock, Decimal('10.50'))
        self.assertEqual(self.lote1.stock_actual, Decimal('6.50'))
        self.assertEqual(self.lote2.stock_actual, Decimal('4.00'))
        self.assertEqual(self.orden.estado, 'DESPACHADA')
        self.assertEqual(self.despacho.estado, 'ENTREGADO')
        self.assertFalse(self.despacho.stock_reintegrado)
        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho, tipo_movimiento='ENTRADA'
            ).count(),
            0,
        )
        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho, tipo_movimiento='SALIDA'
            ).count(),
            2,
        )

    def test_anulacion_correcta_reintegra_dos_lotes(self):
        resultado = self.anular()

        self.insumo.refresh_from_db()
        self.lote1.refresh_from_db()
        self.lote2.refresh_from_db()
        self.orden.refresh_from_db()
        resultado.refresh_from_db()

        self.assertEqual(resultado.estado, 'ANULADO')
        self.assertTrue(resultado.stock_reintegrado)
        self.assertEqual(resultado.anulado_por_id, self.administrador.pk)
        self.assertIsNotNone(resultado.fecha_anulacion)
        self.assertIn('ACTA-PRUEBA-001', resultado.motivo_anulacion)
        self.assertEqual(self.orden.estado, 'ANULADA')
        self.assertEqual(self.insumo.stock, Decimal('15.00'))
        self.assertEqual(self.lote1.stock_actual, Decimal('9.00'))
        self.assertEqual(self.lote2.stock_actual, Decimal('6.00'))

        salidas = MovimientoInventario.objects.filter(
            despacho=self.despacho, tipo_movimiento='SALIDA'
        )
        entradas = list(
            MovimientoInventario.objects.filter(
                despacho=self.despacho, tipo_movimiento='ENTRADA'
            ).order_by('pk')
        )
        self.assertEqual(salidas.count(), 2)  # No borrar historial
        self.assertEqual(len(entradas), 2)
        self.assertEqual(
            [(m.lote_id, m.cantidad) for m in entradas],
            [
                (self.lote1.pk, Decimal('2.50')),
                (self.lote2.pk, Decimal('2.00')),
            ],
        )
        self.assertEqual(entradas[0].stock_anterior, Decimal('10.50'))
        self.assertEqual(entradas[0].stock_actual, Decimal('13.00'))
        self.assertEqual(entradas[1].stock_anterior, Decimal('13.00'))
        self.assertEqual(entradas[1].stock_actual, Decimal('15.00'))
        self.assertEqual(
            Auditoria.objects.filter(accion='ANULACIÓN').count(), 1
        )

    def test_no_se_puede_anular_dos_veces(self):
        self.anular()
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular()

        self.insumo.refresh_from_db()
        self.assertEqual(self.insumo.stock, Decimal('15.00'))
        self.assertEqual(Despacho.objects.count(), 1)
        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho, tipo_movimiento='ENTRADA'
            ).count(),
            2,
        )

    def test_no_reintegra_sin_confirmacion_fisica(self):
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular(devolucion_fisica_confirmada=False)
        self.comprobar_sin_reintegro()

    def test_no_reintegra_si_hay_entrega_en_polvorin(self):
        EntregaPolvorin.objects.create(
            despacho=self.despacho,
            polvorinero=self.polvorinero,
            estado='ENTREGADO',
        )
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular()
        self.comprobar_sin_reintegro()

    def test_bodeguero_no_puede_anular(self):
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular(usuario=self.bodeguero)
        self.comprobar_sin_reintegro()

    def test_referencia_acta_es_obligatoria(self):
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular(referencia_acta='')
        self.comprobar_sin_reintegro()

    def test_no_reintegra_movimiento_sin_lote(self):
        salida = MovimientoInventario.objects.filter(
            despacho=self.despacho, tipo_movimiento='SALIDA'
        ).order_by('pk').first()
        MovimientoInventario.objects.filter(pk=salida.pk).update(lote=None)

        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular()
        self.comprobar_sin_reintegro()

    def test_no_reintegra_lote_provisional(self):
        self.lote1.provisional = True
        self.lote1.save(update_fields=['provisional'])
        with self.assertRaises(ErrorAnulacionDespacho):
            self.anular()
        self.comprobar_sin_reintegro()

    def test_error_segunda_entrada_revierte_todo(self):
        crear_original = MovimientoInventario.objects.create
        llamadas = 0

        def crear_con_fallo(*args, **kwargs):
            nonlocal llamadas
            llamadas += 1
            if llamadas == 2:
                raise RuntimeError('Fallo simulado en segundo reintegro')
            return crear_original(*args, **kwargs)

        with patch(
            'despachos.servicios_anulacion.MovimientoInventario.objects.create',
            side_effect=crear_con_fallo,
        ):
            with self.assertRaises(RuntimeError):
                self.anular()

        self.assertEqual(llamadas, 2)
        self.comprobar_sin_reintegro()
