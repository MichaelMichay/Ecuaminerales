"""Regresión de la presentación de registros relacionados (datos ficticios)."""
from django.test import TestCase
from django.urls import reverse
from usuarios.models import Usuario, Rol
from .models import CategoriaInsumo, Insumo, LoteInsumo, MovimientoInventario


class PresentacionLotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        rol = Rol.objects.create(nombre_rol='Bodeguero')
        cls.usuario = Usuario.objects.create_user(
            username='prueba_presentacion_lotes', password='PruebaSegura123!',
            cedula='0808080808', telefono='0997777777', rol=rol,
        )
        categoria = CategoriaInsumo.objects.create(nombre_categoria='Material de oficina')
        cls.insumo = Insumo.objects.create(
            nombre_insumo='Carpetas de archivo', tipo_insumo='OTRO',
            unidad_medida='Unidades', nivel_peligrosidad='Ninguno',
            categoria=categoria, numero_lote='LEGADO-PRUEBA',
        )

    def setUp(self):
        self.client.force_login(self.usuario)
        self.url = reverse('inventario')

    def respuesta(self):
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def registrar_ejemplo(self, codigo, **campos):
        # Registros de prueba no peligrosos, sin existencias ni movimientos.
        return LoteInsumo.objects.create(
            insumo=self.insumo, numero_lote=codigo, **campos,
        )

    def test_sin_registros_no_muestra_campo_antiguo(self):
        respuesta = self.respuesta()
        self.assertContains(respuesta, 'Sin lotes registrados')
        self.assertNotContains(respuesta, 'LEGADO-PRUEBA')

    def test_un_registro(self):
        self.registrar_ejemplo('OFICINA-01')
        respuesta = self.respuesta()
        self.assertContains(respuesta, '1 lote registrado')
        self.assertNotContains(respuesta, 'LEGADO-PRUEBA')

    def test_recuento_actualizado_e_incluye_historial(self):
        self.registrar_ejemplo('OFICINA-01')
        self.assertContains(self.respuesta(), '1 lote registrado')
        self.registrar_ejemplo('OFICINA-02', activo=False)
        self.assertContains(self.respuesta(), '2 lotes registrados')

    def test_consulta_no_modifica_registros(self):
        self.registrar_ejemplo('OFICINA-01')
        antes = list(LoteInsumo.objects.values())
        producto_antes = list(Insumo.objects.values())
        movimientos_antes = MovimientoInventario.objects.count()
        self.respuesta()
        self.assertEqual(list(LoteInsumo.objects.values()), antes)
        self.assertEqual(list(Insumo.objects.values()), producto_antes)
        self.assertEqual(MovimientoInventario.objects.count(), movimientos_antes)
