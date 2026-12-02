
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from despachos.models import Despacho, DetalleDespacho

from despachos.servicios_lotes import (
    confirmar_despacho_por_lotes,
    ErrorDespachoLotes,
)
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
)

from reportes.models import Auditoria


class PruebasCrearOrden(TestCase):
    """
    Pruebas de creación de órdenes de tiro.

    Se ejecutan con una base de datos temporal.
    No modifican el inventario operativo.
    """

    @classmethod
    def setUpTestData(cls):

        # =====================================
        # ROLES
        # =====================================

        rol_bodeguero = Rol.objects.create(
            nombre_rol='Bodeguero'
        )

        rol_perforista = Rol.objects.create(
            nombre_rol='Perforista'
        )

        # =====================================
        # USUARIOS
        # =====================================

        cls.bodeguero = Usuario.objects.create_user(
            username='bodeguero_test_orden',
            password='PruebaSegura123!',
            cedula='0303030303',
            telefono='0991111111',
            rol=rol_bodeguero
        )

        cls.perforista = Usuario.objects.create_user(
            username='perforista_test_orden',
            password='PruebaSegura123!',
            cedula='0404040404',
            telefono='0992222222',
            rol=rol_perforista
        )

        # =====================================
        # CATEGORÍA Y LUGAR
        # =====================================

        cls.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría prueba de órdenes'
        )

        cls.lugar = LugarConsumo.objects.create(
            nombre='Lugar prueba de órdenes'
        )

        # =====================================
        # PRODUCTOS Y LOTES DE PRUEBA
        # =====================================

        productos = [
            (
                'emulnor',
                'Emulnor',
                'DINAMITA',
                True
            ),
            (
                'fulminante',
                'Fulminante',
                'FULMINANTE',
                True
            ),
            (
                'mecha',
                'Mecha_negra',
                'MECHA',
                True
            ),
            (
                'nitrato',
                'Nitrato',
                'NITRATO',
                True
            ),
            (
                'riodin',
                'Riodin',
                'DINAMITA',
                False
            ),
        ]

        for indice, (
            atributo,
            nombre,
            tipo,
            activo
        ) in enumerate(productos, start=1):

            insumo = Insumo.objects.create(
                nombre_insumo=nombre,
                tipo_insumo=tipo,
                descripcion='Producto de prueba',
                unidad_medida='Unidad',
                nivel_peligrosidad='Controlado',
                categoria=cls.categoria,
                stock=Decimal('100.00'),
                stock_minimo=Decimal('5.00'),
                estado=activo
            )

            LoteInsumo.objects.create(
                insumo=insumo,
                numero_lote=f'TEST-ORDEN-{indice}',
                stock_inicial=Decimal('100.00'),
                stock_actual=Decimal('100.00'),
                provisional=False,
                activo=True
            )

            setattr(cls, atributo, insumo)

    def setUp(self):

        # Iniciar sesión como Bodeguero.
        self.client.force_login(self.bodeguero)

        self.url = reverse('crear_orden')

    # =========================================
    # DATOS VÁLIDOS DE PRUEBA
    # =========================================

    def datos_validos(self):

        return {
            'cantidad_tiros': '2',
            'metros_mecha': '1.80',
            'perforista': str(self.perforista.id),
            'bodeguero': str(self.bodeguero.id),
            'lugar': str(self.lugar.id),
            'observacion': 'Orden de prueba',
            'explosivo_id': str(self.emulnor.id),
            'mecha_id': str(self.mecha.id),
        }

    # =========================================
    # PRUEBA 1: FORMULARIO
    # =========================================

    def test_formulario_muestra_selectores(self):

        respuesta = self.client.get(self.url)

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.assertContains(
            respuesta,
            'name="explosivo_id"'
        )

        self.assertContains(
            respuesta,
            'name="mecha_id"'
        )

        # El producto desactivado no debe
        # formar parte del selector.
        opciones = respuesta.context[
            'explosivos_disponibles'
        ]

        self.assertFalse(
            opciones.filter(
                pk=self.riodin.pk
            ).exists()
        )

    # =========================================
    # PRUEBA 2: MATERIALES SELECCIONADOS
    # =========================================

    def test_guarda_materiales_seleccionados(self):

        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            302
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            1
        )

        orden = OrdenTiro.objects.get()

        self.assertEqual(
            orden.estado,
            'PENDIENTE'
        )

        materiales = {
            material.insumo_id: material.cantidad
            for material in MaterialOrden.objects.filter(
                orden_tiro=orden
            )
        }

        self.assertEqual(
            len(materiales),
            4
        )

        self.assertEqual(
            materiales[self.emulnor.id],
            Decimal('2.00')
        )

        self.assertEqual(
            materiales[self.fulminante.id],
            Decimal('2.00')
        )

        self.assertEqual(
            materiales[self.mecha.id],
            Decimal('3.60')
        )

        self.assertEqual(
            materiales[self.nitrato.id],
            Decimal('10.00')
        )

        self.assertNotIn(
            self.riodin.id,
            materiales
        )

    # =========================================
    # PRUEBA 3: UNA SOLA AUDITORÍA
    # =========================================

    def test_registra_una_sola_auditoria(self):

        self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            1
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='SOLICITUD DE ORDEN'
            ).count(),
            1
        )

    # =========================================
    # PRUEBA 4: NO DESCONTAR STOCK
    # =========================================

    def test_creacion_no_modifica_inventario(self):

        stock_antes = dict(
            Insumo.objects.values_list(
                'id',
                'stock'
            )
        )

        lotes_antes = dict(
            LoteInsumo.objects.values_list(
                'id',
                'stock_actual'
            )
        )

        movimientos_antes = (
            MovimientoInventario.objects.count()
        )

        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            302
        )

        stock_despues = dict(
            Insumo.objects.values_list(
                'id',
                'stock'
            )
        )

        lotes_despues = dict(
            LoteInsumo.objects.values_list(
                'id',
                'stock_actual'
            )
        )

        self.assertEqual(
            stock_antes,
            stock_despues
        )

        self.assertEqual(
            lotes_antes,
            lotes_despues
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            movimientos_antes
        )

    # =========================================
    # PRUEBA 5: MECHA NO SELECCIONADA
    # =========================================

    def test_no_crea_orden_sin_mecha(self):

        datos = self.datos_validos()

        datos['mecha_id'] = ''

        self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            0
        )

        self.assertEqual(
            MaterialOrden.objects.count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.count(),
            0
        )

    # =========================================
    # PRUEBA 6: PRODUCTO INACTIVO
    # =========================================

    def test_rechaza_explosivo_inactivo(self):

        datos = self.datos_validos()

        datos['explosivo_id'] = str(
            self.riodin.id
        )

        self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            0
        )

        self.assertEqual(
            MaterialOrden.objects.count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.count(),
            0
        )

    # =========================================
    # PRUEBA 7: PRODUCTO INEXISTENTE
    # =========================================

    def test_rechaza_explosivo_inexistente(self):

        datos = self.datos_validos()

        datos['explosivo_id'] = '999999'

        self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            0
        )

        self.assertEqual(
            MaterialOrden.objects.count(),
            0
        )

    # =========================================
    # PRUEBA 8: FECHA FUTURA
    # =========================================

    def test_rechaza_fecha_futura(self):

        datos = self.datos_validos()

        fecha_futura = (
            timezone.localtime()
            + timedelta(days=1)
        )

        datos['fecha_orden'] = (
            fecha_futura.strftime(
                '%Y-%m-%dT%H:%M'
            )
        )

        self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            OrdenTiro.objects.count(),
            0
        )

        self.assertEqual(
            MaterialOrden.objects.count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.count(),
            0
        )


    # =========================================
    # PRUEBA 9: FLUJO COMPLETO DE DESPACHO
    # =========================================

    def test_flujo_completo_orden_y_despacho(self):

        # 1. Crear una orden desde el formulario.
        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(respuesta.status_code, 302)

        orden = OrdenTiro.objects.get()

        materiales = list(
            MaterialOrden.objects.filter(
                orden_tiro=orden
            ).order_by('id')
        )

        self.assertEqual(len(materiales), 4)
        self.assertEqual(orden.estado, 'PENDIENTE')

        # Crear la orden no debe descontar stock.
        self.assertEqual(
            MovimientoInventario.objects.count(),
            0
        )

        self.assertEqual(Despacho.objects.count(), 0)

        # 2. Preparar asignaciones de lotes.
        asignaciones = []
        stock_inicial = {}

        for material in materiales:

            insumo = material.insumo

            lote = LoteInsumo.objects.get(
                insumo=insumo
            )

            stock_inicial[insumo.id] = insumo.stock

            asignaciones.append({
                'material_id': material.id,
                'lote_id': lote.id,
                'cantidad': str(material.cantidad)
            })

        # 3. Confirmar el despacho.
        despacho = confirmar_despacho_por_lotes(
            orden_id=orden.id,
            usuario=self.bodeguero,
            asignaciones=asignaciones
        )

        orden.refresh_from_db()

        self.assertEqual(
            orden.estado,
            'DESPACHADA'
        )

        self.assertEqual(
            Despacho.objects.count(),
            1
        )

        # 4. Comprobar detalles y Kardex.
        self.assertEqual(
            DetalleDespacho.objects.filter(
                despacho=despacho
            ).count(),
            4
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=despacho,
                tipo_movimiento='SALIDA'
            ).count(),
            4
        )

        # 5. Comprobar existencias finales.
        for material in materiales:

            insumo = material.insumo
            insumo.refresh_from_db()

            lote = LoteInsumo.objects.get(
                insumo=insumo
            )

            stock_esperado = (
                stock_inicial[insumo.id]
                - material.cantidad
            )

            self.assertEqual(
                insumo.stock,
                stock_esperado
            )

            self.assertEqual(
                lote.stock_actual,
                stock_esperado
            )

        # 6. Impedir una segunda confirmación.
        with self.assertRaises(ErrorDespachoLotes):

            confirmar_despacho_por_lotes(
                orden_id=orden.id,
                usuario=self.bodeguero,
                asignaciones=asignaciones
            )

        self.assertEqual(Despacho.objects.count(), 1)

        self.assertEqual(
            MovimientoInventario.objects.count(),
            4
        )
