
from decimal import Decimal

from django.test import SimpleTestCase

from despacho_rapido.servicios import (
    ErrorDespachoRapido,
    normalizar_carrito,
)


class PruebasCarritoDespachoRapido(SimpleTestCase):

    def test_carrito_valido(self):
        carrito = [
            {"codigo": "COD-001", "cantidad": "2.00"},
            {"codigo": "COD-002", "cantidad": "3.50"},
        ]

        resultado = normalizar_carrito(carrito)

        self.assertEqual(
            resultado["COD-001"],
            Decimal("2.00")
        )

        self.assertEqual(
            resultado["COD-002"],
            Decimal("3.50")
        )

    def test_agrupar_codigos_repetidos(self):
        carrito = [
            {"codigo": "COD-001", "cantidad": "2.00"},
            {"codigo": "COD-001", "cantidad": "3.00"},
        ]

        resultado = normalizar_carrito(carrito)

        self.assertEqual(
            resultado["COD-001"],
            Decimal("5.00")
        )

        self.assertEqual(len(resultado), 1)

    def test_carrito_vacio(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([])

    def test_cantidad_cero(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "COD-001", "cantidad": "0"}
            ])

    def test_cantidad_negativa(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "COD-001", "cantidad": "-5"}
            ])

    def test_cantidad_no_numerica(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "COD-001", "cantidad": "ABC"}
            ])

    def test_cantidad_con_mas_de_dos_decimales(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "COD-001", "cantidad": "1.999"}
            ])

    def test_codigo_vacio(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "", "cantidad": "2.00"}
            ])

    def test_cantidad_infinita(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito([
                {"codigo": "COD-001", "cantidad": "Infinity"}
            ])

    def test_carrito_supera_limite(self):
        carrito = [
            {"codigo": "COD-001", "cantidad": "1.00"}
            for _ in range(101)
        ]

        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito(carrito)

    def test_registro_invalido(self):
        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito("COD-001")

    def test_cantidad_acumulada_excesiva(self):
        carrito = [
            {
                "codigo": "COD-001",
                "cantidad": "9999999999.99"
            },
            {
                "codigo": "COD-001",
                "cantidad": "1.00"
            },
        ]

        with self.assertRaises(ErrorDespachoRapido):
            normalizar_carrito(carrito)
