
import uuid

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.db import (
    OperationalError,
    close_old_connections,
)
from django.test import TransactionTestCase

from usuarios.models import Usuario, Rol

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    LugarConsumo,
    CodigoBarras,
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


class PruebasConcurrenciaDespachoRapido(TransactionTestCase):

    def setUp(self):

        rol, _ = Rol.objects.get_or_create(
            nombre_rol="Bodeguero"
        )

        self.bodeguero = Usuario.objects.create_user(
            username="bodeguero_concurrencia_test",
            password="PruebaSegura123",
            cedula="1234567851",
            telefono="0999980051",
            rol=rol,
            estado=True,
        )

        self.lugar = LugarConsumo.objects.create(
            nombre="LUGAR CONCURRENCIA PRUEBA",
            estado=True,
        )

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria="CATEGORIA CONCURRENCIA"
        )

        self.insumo = Insumo.objects.create(
            nombre_insumo="PRODUCTO CONCURRENCIA",
            tipo_insumo="OTRO",
            stock=Decimal("10.00"),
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
            numero_lote="LOTE-CONCURRENCIA-001",
            stock_inicial=Decimal("10.00"),
            stock_actual=Decimal("10.00"),
            provisional=False,
            activo=True,
        )

        CodigoBarras.objects.create(
            lote=self.lote,
            codigo="COD-CONCURRENCIA-001",
            activo=True,
        )

        ConfiguracionDespachoRapido.objects.create(
            clave=1,
            iva_porcentaje=Decimal("17.00"),
            actualizado_por=self.bodeguero,
        )

    def ejecutar_solicitud(
        self,
        barrera,
        clave,
        cantidad,
    ):

        close_old_connections()

        try:

            # Coordinar el inicio de ambos intentos.
            barrera.wait(timeout=15)

            usuario = Usuario.objects.get(
                pk=self.bodeguero.pk
            )

            despacho = confirmar_despacho_rapido(
                bodeguero=usuario,
                lugar_id=self.lugar.pk,
                carrito=[
                    {
                        "codigo": "COD-CONCURRENCIA-001",
                        "cantidad": str(cantidad),
                    }
                ],
                clave_idempotencia=clave,
            )

            return ("CONFIRMADO", despacho.pk)

        except ErrorDespachoRapido as error:

            return ("RECHAZADO", str(error))

        except OperationalError as error:

            # SQLite puede bloquear temporalmente
            # una escritura concurrente.
            return ("BLOQUEADO", str(error))

        except Exception as error:

            return (
                "ERROR_INESPERADO",
                f"{type(error).__name__}: {error}"
            )

        finally:

            close_old_connections()

    def ejecutar_dos_solicitudes(
        self,
        clave_1,
        clave_2,
        cantidad_1,
        cantidad_2,
    ):

        barrera = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:

            futuro_1 = executor.submit(
                self.ejecutar_solicitud,
                barrera,
                clave_1,
                cantidad_1,
            )

            futuro_2 = executor.submit(
                self.ejecutar_solicitud,
                barrera,
                clave_2,
                cantidad_2,
            )

            resultados = [
                futuro_1.result(timeout=30),
                futuro_2.result(timeout=30),
            ]

        self.assertNotIn(
            "ERROR_INESPERADO",
            [resultado[0] for resultado in resultados],
            resultados,
        )

        return resultados

    def verificar_consistencia(self):

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        total_despachado = sum(
            (
                detalle.cantidad
                for detalle in DetalleDespachoRapido.objects.all()
            ),
            Decimal("0.00")
        )

        stock_esperado = Decimal("10.00") - total_despachado

        self.assertEqual(
            self.insumo.stock,
            stock_esperado
        )

        self.assertEqual(
            self.lote.stock_actual,
            stock_esperado
        )

        self.assertGreaterEqual(
            self.insumo.stock,
            Decimal("0.00")
        )

        self.assertGreaterEqual(
            self.lote.stock_actual,
            Decimal("0.00")
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho_rapido__isnull=False
            ).count(),
            DetalleDespachoRapido.objects.count()
        )

    def test_misma_clave_no_duplica_stock(self):

        clave = uuid.uuid4()

        resultados = self.ejecutar_dos_solicitudes(
            clave,
            clave,
            "3.00",
            "3.00",
        )

        self.verificar_consistencia()

        self.assertLessEqual(
            DespachoRapido.objects.count(),
            1
        )

        self.assertLessEqual(
            DetalleDespachoRapido.objects.count(),
            1
        )

        print("MISMA CLAVE:", resultados)

    def test_claves_diferentes_stock_insuficiente(self):

        resultados = self.ejecutar_dos_solicitudes(
            uuid.uuid4(),
            uuid.uuid4(),
            "7.00",
            "7.00",
        )

        self.verificar_consistencia()

        self.assertLessEqual(
            DespachoRapido.objects.count(),
            1
        )

        print("STOCK INSUFICIENTE:", resultados)

    def test_claves_diferentes_stock_suficiente(self):

        resultados = self.ejecutar_dos_solicitudes(
            uuid.uuid4(),
            uuid.uuid4(),
            "3.00",
            "3.00",
        )

        self.verificar_consistencia()

        self.assertLessEqual(
            DespachoRapido.objects.count(),
            2
        )

        print("STOCK SUFICIENTE:", resultados)

    
    def test_reintento_despues_de_confirmacion_concurrente(self):

        clave = uuid.uuid4()

        # Dos solicitudes simultáneas con la misma clave.
        resultados = self.ejecutar_dos_solicitudes(
            clave,
            clave,
            "3.00",
            "3.00",
        )

        # Volver a consultar mediante la misma clave
        # cuando ya finalizaron los intentos simultáneos.
        despacho = confirmar_despacho_rapido(
            bodeguero=self.bodeguero,
            lugar_id=self.lugar.pk,
            carrito=[
                {
                    "codigo": "COD-CONCURRENCIA-001",
                    "cantidad": "3.00",
                }
            ],
            clave_idempotencia=clave,
        )

        # El reintento debe devolver un despacho,
        # sin volver a descontar existencias.
        self.assertIsNotNone(despacho.pk)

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

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.stock,
            Decimal("7.00")
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal("7.00")
        )

        self.verificar_consistencia()

        print("RESULTADOS CONCURRENTES:", resultados)
        print("REINTENTO RECUPERADO:", despacho.codigo)
