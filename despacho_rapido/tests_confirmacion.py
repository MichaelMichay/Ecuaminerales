
from decimal import Decimal
from unittest.mock import patch
import uuid
from django.test import TestCase

from usuarios.models import Usuario, Rol
import json


from django.test import Client
from django.urls import reverse
from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    CodigoBarras,
    LugarConsumo,
    MovimientoInventario,
)

from despacho_rapido.models import (
    ConfiguracionDespachoRapido,
    DespachoRapido,
    DetalleDespachoRapido,
)

from despacho_rapido.servicios import (
    confirmar_despacho_rapido,
    ErrorDespachoRapido,
)


class PruebasConfirmacionDespachoRapido(TestCase):

    def setUp(self):

        rol, _ = Rol.objects.get_or_create(
            nombre_rol="Bodeguero"
        )

        self.bodeguero = Usuario.objects.create_user(
            username="bodeguero_confirmacion_test",
            password="PruebaSegura123",
            cedula="1234567841",
            telefono="0999980041",
            rol=rol,
            estado=True,
        )

        self.lugar = LugarConsumo.objects.create(
            nombre="LUGAR PRUEBA DESPACHO",
            estado=True,
        )

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria="CATEGORIA PRUEBA DESPACHO"
        )

        self.insumo = Insumo.objects.create(
            nombre_insumo="PRODUCTO PRUEBA DESPACHO",
            tipo_insumo="OTRO",
            stock=Decimal("20.00"),
            stock_minimo=Decimal("0.00"),
            unidad_medida="UNIDAD",
            nivel_peligrosidad="BAJO",
            categoria=categoria,
            costo_adquisicion=Decimal("1.00"),
            valor_referencial=Decimal("2.50"),
            estado=True,
        )

        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote="LOTE-CONFIRMACION-001",
            stock_inicial=Decimal("20.00"),
            stock_actual=Decimal("20.00"),
            provisional=False,
            activo=True,
        )

        CodigoBarras.objects.create(
            lote=self.lote,
            codigo="COD-CONFIRMACION-001",
            activo=True,
        )

        ConfiguracionDespachoRapido.objects.create(
            clave=1,
            iva_porcentaje=Decimal("17.00"),
            actualizado_por=self.bodeguero,
        )

    def confirmar(self, cantidad="2.00"):

        return confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": cantidad,
                }
            ],
        )

    def test_despacho_valido_descuenta_existencias(self):

        despacho = self.confirmar("2.00")

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("18.00")
        )

        self.assertEqual(despacho.estado, "CONFIRMADO")
        self.assertEqual(despacho.lugar_id, self.lugar.pk)
        self.assertEqual(despacho.bodeguero_id, self.bodeguero.pk)

        self.assertEqual(
            DetalleDespachoRapido.objects.filter(
                despacho=despacho
            ).count(),
            1
        )

    def test_calculos_economicos_e_iva_historico(self):

        despacho = self.confirmar("2.00")

        # Cantidad: 2
        # Costo unitario: 1.00
        # Valor referencial: 2.50
        # IVA: 17%

        self.assertEqual(
            despacho.subtotal_costo,
            Decimal("2.00")
        )

        self.assertEqual(
            despacho.subtotal_referencial,
            Decimal("5.00")
        )

        self.assertEqual(
            despacho.iva_porcentaje,
            Decimal("17.00")
        )

        self.assertEqual(
            despacho.iva_valor,
            Decimal("0.85")
        )

        self.assertEqual(
            despacho.total_referencial,
            Decimal("5.85")
        )

        # Cambiar posteriormente la configuración
        # no debe modificar el despacho confirmado.

        configuracion = ConfiguracionDespachoRapido.objects.get(
            pk=1
        )

        configuracion.iva_porcentaje = Decimal("15.00")
        configuracion.save()

        despacho.refresh_from_db()

        self.assertEqual(
            despacho.iva_porcentaje,
            Decimal("17.00")
        )

        self.assertEqual(
            despacho.total_referencial,
            Decimal("5.85")
        )

    def test_kardex_registra_salida_correcta(self):

        despacho = self.confirmar("2.00")

        movimiento = MovimientoInventario.objects.get(
            despacho_rapido=despacho
        )

        self.assertEqual(
            movimiento.tipo_movimiento,
            "SALIDA"
        )

        self.assertEqual(
            movimiento.cantidad,
            Decimal("2.00")
        )

        self.assertEqual(
            movimiento.stock_anterior,
            Decimal("20.00")
        )

        self.assertEqual(
            movimiento.stock_actual,
            Decimal("18.00")
        )

        self.assertEqual(
            movimiento.lote_id,
            self.lote.pk
        )

    def test_stock_insuficiente_no_crea_despacho(self):

        with self.assertRaises(ErrorDespachoRapido):
            self.confirmar("21.00")

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("20.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("20.00")
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            0
        )

        self.assertEqual(
            DetalleDespachoRapido.objects.count(),
            0
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            0
        )

    def test_error_durante_kardex_revierte_todo(self):

        # Simular un error al escribir el Kardex.
        # La transacción debe revertir el despacho,
        # el detalle y ambos descuentos de stock.

        with patch.object(
            MovimientoInventario.objects,
            "create",
            side_effect=RuntimeError("Fallo simulado del Kardex")
        ):
            with self.assertRaises(RuntimeError):
                self.confirmar("2.00")

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("20.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("20.00")
        )

        self.assertEqual(DespachoRapido.objects.count(), 0)
        self.assertEqual(DetalleDespachoRapido.objects.count(), 0)
        self.assertEqual(MovimientoInventario.objects.count(), 0)

    def test_lugar_inactivo_no_permite_despacho(self):

        self.lugar.estado = False
        self.lugar.save(update_fields=["estado"])

        with self.assertRaises(ErrorDespachoRapido):
            self.confirmar("2.00")

        self.assertEqual(
            DespachoRapido.objects.count(),
            0
        )
        
    
    def test_producto_con_dos_lotes(self):

        # Agregar un segundo lote del mismo producto.
        segundo_lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote="LOTE-CONFIRMACION-002",
            stock_inicial=Decimal("10.00"),
            stock_actual=Decimal("10.00"),
            provisional=False,
            activo=True,
        )

        CodigoBarras.objects.create(
            lote=segundo_lote,
            codigo="COD-CONFIRMACION-002",
            activo=True,
        )

        # Stock general = suma de los dos lotes.
        self.insumo.stock = Decimal("30.00")
        self.insumo.save(update_fields=["stock"])

        despacho = confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                },
                {
                    "codigo": "COD-CONFIRMACION-002",
                    "cantidad": "3.00",
                },
            ],
        )

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()
        segundo_lote.refresh_from_db()

        # Stock general: 30 - 2 - 3 = 25.
        self.assertEqual(
            self.insumo.stock,
            Decimal("25.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("18.00")
        )

        self.assertEqual(
            segundo_lote.stock_actual,
            Decimal("7.00")
        )

        self.assertEqual(
            despacho.detalles.count(),
            2
        )

        movimientos = list(
            MovimientoInventario.objects
            .filter(despacho_rapido=despacho)
            .order_by("id")
        )

        self.assertEqual(len(movimientos), 2)

        # Primera salida.
        self.assertEqual(
            movimientos[0].stock_anterior,
            Decimal("30.00")
        )
        self.assertEqual(
            movimientos[0].stock_actual,
            Decimal("28.00")
        )

        # Segunda salida.
        self.assertEqual(
            movimientos[1].stock_anterior,
            Decimal("28.00")
        )
        self.assertEqual(
            movimientos[1].stock_actual,
            Decimal("25.00")
        )

        self.assertEqual(
            despacho.subtotal_referencial,
            Decimal("12.50")
        )

        self.assertEqual(
            despacho.iva_valor,
            Decimal("2.13")
        )

        self.assertEqual(
            despacho.total_referencial,
            Decimal("14.63")
        )

    
    def test_codigo_repetido_del_mismo_lote(self):

        # Un lote tiene un único código de barras activo.
        # El mismo código puede aparecer varias veces
        # dentro del carrito.

        despacho = confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                },
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "3.00",
                },
            ],
        )

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        # Las cantidades deben agruparse.
        self.assertEqual(
            despacho.detalles.count(),
            1
        )

        detalle = despacho.detalles.get()

        self.assertEqual(
            detalle.cantidad,
            Decimal("5.00")
        )

        # Stock inicial: 20
        # Cantidad total: 5
        # Stock final: 15

        self.assertEqual(
            self.insumo.stock,
            Decimal("15.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("15.00")
        )

        # Un solo movimiento de Kardex
        # para el lote agrupado.

        movimientos = MovimientoInventario.objects.filter(
            despacho_rapido=despacho
        )

        self.assertEqual(
            movimientos.count(),
            1
        )

        movimiento = movimientos.get()

        self.assertEqual(
            movimiento.cantidad,
            Decimal("5.00")
        )

        self.assertEqual(
            movimiento.stock_anterior,
            Decimal("20.00")
        )

        self.assertEqual(
            movimiento.stock_actual,
            Decimal("15.00")
        )
    
    def test_misma_clave_no_duplica_despacho(self):

        clave = uuid.uuid4()

        datos = {
            "bodeguero": self.bodeguero,
            "lugar_id": self.lugar.pk,
            "carrito": [
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                }
            ],
            "clave_idempotencia": clave,
        }

        primero = confirmar_despacho_rapido(**datos)

        segundo = confirmar_despacho_rapido(**datos)

        self.assertEqual(primero.pk, segundo.pk)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("18.00")
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            1
        )

        self.assertEqual(
            DetalleDespachoRapido.objects.count(),
            1
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            1
        )

    def test_misma_clave_datos_diferentes(self):

        clave = uuid.uuid4()

        confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                }
            ],
            clave_idempotencia=clave,
        )

        with self.assertRaises(ErrorDespachoRapido):

            confirmar_despacho_rapido(
                bodeguero=self.bodeguero,
                lugar_id=self.lugar.pk,
                carrito=[
                    {
                        "codigo": "COD-CONFIRMACION-001",
                        "cantidad": "3.00",
                    }
                ],
                clave_idempotencia=clave,
            )

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00")
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            1
        )

    def test_clave_invalida_rechazada(self):

        with self.assertRaises(ErrorDespachoRapido):

            confirmar_despacho_rapido(
                bodeguero=self.bodeguero,
                lugar_id=self.lugar.pk,
                carrito=[
                    {
                        "codigo": "COD-CONFIRMACION-001",
                        "cantidad": "2.00",
                    }
                ],
                clave_idempotencia="CLAVE-NO-VALIDA",
            )

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("20.00")
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            0
        )


    
    def datos_confirmacion_http(self, clave=None, cantidad="2.00"):
        return {
            "lugar_id": self.lugar.pk,
            "clave_idempotencia": str(clave or uuid.uuid4()),
            "carrito": [
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": cantidad,
                }
            ],
        }

    def test_http_confirmacion_valida(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:confirmar")
        datos = self.datos_confirmacion_http()

        respuesta = self.client.post(
            url,
            data=json.dumps(datos),
            content_type="application/json",
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.json()["ok"])

        self.assertEqual(
            DespachoRapido.objects.count(),
            1,
        )

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00"),
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("18.00"),
        )

    def test_http_reintento_no_duplica_despacho(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:confirmar")
        datos = self.datos_confirmacion_http()

        primera = self.client.post(
            url,
            data=json.dumps(datos),
            content_type="application/json",
        )

        segunda = self.client.post(
            url,
            data=json.dumps(datos),
            content_type="application/json",
        )

        self.assertEqual(primera.status_code, 200)
        self.assertEqual(segunda.status_code, 200)

        self.assertEqual(
            primera.json()["despacho"]["id"],
            segunda.json()["despacho"]["id"],
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            1,
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            1,
        )

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00"),
        )

    def test_http_misma_clave_datos_diferentes(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:confirmar")
        clave = uuid.uuid4()

        primera = self.datos_confirmacion_http(
            clave=clave,
            cantidad="2.00",
        )

        segunda = self.datos_confirmacion_http(
            clave=clave,
            cantidad="3.00",
        )

        respuesta_1 = self.client.post(
            url,
            data=json.dumps(primera),
            content_type="application/json",
        )

        respuesta_2 = self.client.post(
            url,
            data=json.dumps(segunda),
            content_type="application/json",
        )

        self.assertEqual(respuesta_1.status_code, 200)
        self.assertEqual(respuesta_2.status_code, 409)

        self.assertEqual(
            DespachoRapido.objects.count(),
            1,
        )

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("18.00"),
        )

    def test_http_sin_sesion(self):

        url = reverse("despacho_rapido:confirmar")
        datos = self.datos_confirmacion_http()

        respuesta = self.client.post(
            url,
            data=json.dumps(datos),
            content_type="application/json",
        )

        self.assertIn(
            respuesta.status_code,
            [302, 403],
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            0,
        )

    def test_http_no_permite_get(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:confirmar")

        respuesta = self.client.get(url)

        self.assertEqual(
            respuesta.status_code,
            405,
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            0,
        )

    def test_http_proteccion_csrf(self):

        cliente = Client(enforce_csrf_checks=True)

        cliente.force_login(self.bodeguero)

        url = reverse("despacho_rapido:confirmar")
        datos = self.datos_confirmacion_http()

        # No enviamos el token CSRF.
        respuesta = cliente.post(
            url,
            data=json.dumps(datos),
            content_type="application/json",
        )

        self.assertEqual(
            respuesta.status_code,
            403,
        )

        self.assertEqual(
            DespachoRapido.objects.count(),
            0,
        )
        # ============================================
    # PRUEBAS DE CONSULTA DE ESTADO
    # ============================================

    def test_estado_despacho_confirmado(self):

        clave = str(uuid.uuid4())

        despacho = confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                }
            ],
            clave_idempotencia=clave,
        )

        movimientos_antes = MovimientoInventario.objects.count()

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:consultar_estado")

        respuesta = self.client.get(
            url,
            {"clave_idempotencia": clave},
        )

        self.assertEqual(respuesta.status_code, 200)

        datos = respuesta.json()

        self.assertTrue(datos["ok"])
        self.assertTrue(datos["encontrado"])

        self.assertEqual(
            datos["despacho"]["codigo"],
            despacho.codigo,
        )

        self.assertEqual(
            datos["despacho"]["estado"],
            "CONFIRMADO",
        )

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(self.insumo.stock, Decimal("18.00"))
        self.assertEqual(self.lote.stock_actual, Decimal("18.00"))

        self.assertEqual(
            MovimientoInventario.objects.count(),
            movimientos_antes,
        )

        self.assertEqual(DespachoRapido.objects.count(), 1)


    def test_estado_clave_inexistente(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:consultar_estado")

        respuesta = self.client.get(
            url,
            {"clave_idempotencia": str(uuid.uuid4())},
        )

        self.assertEqual(respuesta.status_code, 200)

        datos = respuesta.json()

        self.assertTrue(datos["ok"])
        self.assertFalse(datos["encontrado"])

        self.assertEqual(DespachoRapido.objects.count(), 0)
        self.assertEqual(MovimientoInventario.objects.count(), 0)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(self.insumo.stock, Decimal("20.00"))
        self.assertEqual(self.lote.stock_actual, Decimal("20.00"))


    def test_estado_sin_sesion(self):

        url = reverse("despacho_rapido:consultar_estado")

        respuesta = self.client.get(
            url,
            {"clave_idempotencia": str(uuid.uuid4())},
        )

        self.assertIn(respuesta.status_code, [302, 403])

        self.assertEqual(DespachoRapido.objects.count(), 0)


    def test_estado_clave_invalida(self):

        self.client.force_login(self.bodeguero)

        url = reverse("despacho_rapido:consultar_estado")

        respuesta = self.client.get(
            url,
            {"clave_idempotencia": "CODIGO-INVALIDO"},
        )

        self.assertEqual(respuesta.status_code, 400)

        self.assertFalse(respuesta.json()["ok"])

        self.assertEqual(DespachoRapido.objects.count(), 0)
        self.assertEqual(MovimientoInventario.objects.count(), 0)


    def test_estado_otro_bodeguero_no_puede_consultar(self):

        rol = Rol.objects.get(nombre_rol="Bodeguero")

        otro_bodeguero = Usuario.objects.create_user(
            username="otro_bodeguero_estado_test",
            password="PruebaSegura123",
            cedula="1234567842",
            telefono="0999980042",
            rol=rol,
            estado=True,
        )

        clave = str(uuid.uuid4())

        confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONFIRMACION-001",
                    "cantidad": "2.00",
                }
            ],
            clave_idempotencia=clave,
        )

        self.client.force_login(otro_bodeguero)

        url = reverse("despacho_rapido:consultar_estado")

        respuesta = self.client.get(
            url,
            {"clave_idempotencia": clave},
        )

        self.assertEqual(respuesta.status_code, 200)

        datos = respuesta.json()

        self.assertTrue(datos["ok"])
        self.assertFalse(datos["encontrado"])

        self.assertEqual(
            DespachoRapido.objects.count(),
            1,
        )
