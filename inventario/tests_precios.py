from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
)

from usuarios.models import Usuario, Rol
from reportes.models import Auditoria


class PruebasPreciosInsumo(TestCase):

    def setUp(self):

        rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )

        rol_bodeguero, _ = Rol.objects.get_or_create(
            nombre_rol='Bodeguero'
        )

        self.administrador = Usuario.objects.create_user(
            username='admin_precios_test',
            password='PruebaSegura123',
            cedula='1234567891',
            telefono='0999999991',
            rol=rol_admin,
            estado=True
        )

        self.bodeguero = Usuario.objects.create_user(
            username='bodeguero_precios_test',
            password='PruebaSegura123',
            cedula='1234567892',
            telefono='0999999992',
            rol=rol_bodeguero,
            estado=True
        )

        self.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría económica de prueba'
        )

        self.insumo = Insumo.objects.create(
            nombre_insumo='PRODUCTO ECONOMICO PRUEBA',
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

        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-ECONOMICO-001',
            stock_inicial=Decimal('10.50'),
            stock_actual=Decimal('10.50'),
            provisional=False,
            activo=True
        )

        self.url = reverse(
            'editar_precios_insumo',
            kwargs={'insumo_id': self.insumo.id}
        )

    def test_administrador_puede_actualizar_precios(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.post(
            self.url,
            {
                'costo_adquisicion': '1.25',
                'valor_referencial': '2.50'
            }
        )

        self.assertEqual(respuesta.status_code, 302)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        self.assertEqual(
            self.insumo.costo_adquisicion,
            Decimal('1.25')
        )

        self.assertEqual(
            self.insumo.valor_referencial,
            Decimal('2.50')
        )

        # Las existencias deben mantenerse intactas.
        self.assertEqual(
            self.insumo.stock,
            Decimal('10.50')
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal('10.50')
        )

    def test_bodeguero_no_puede_modificar_precios(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.post(
            self.url,
            {
                'costo_adquisicion': '100.00',
                'valor_referencial': '200.00'
            }
        )

        self.assertIn(
            respuesta.status_code,
            [302, 403]
        )

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.costo_adquisicion,
            Decimal('1.00')
        )

        self.assertEqual(
            self.insumo.valor_referencial,
            Decimal('2.00')
        )

    def test_usuario_sin_sesion_no_puede_modificar(self):

        respuesta = self.client.post(
            self.url,
            {
                'costo_adquisicion': '100.00',
                'valor_referencial': '200.00'
            }
        )

        self.assertEqual(respuesta.status_code, 302)

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.costo_adquisicion,
            Decimal('1.00')
        )

    def test_rechazar_precios_negativos(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.post(
            self.url,
            {
                'costo_adquisicion': '-5.00',
                'valor_referencial': '2.00'
            }
        )

        self.assertEqual(respuesta.status_code, 200)

        self.insumo.refresh_from_db()

        self.assertEqual(
            self.insumo.costo_adquisicion,
            Decimal('1.00')
        )

    def test_registrar_auditoria_de_precios(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.post(
            self.url,
            {
                'costo_adquisicion': '1.75',
                'valor_referencial': '3.25'
            }
        )

        self.assertEqual(respuesta.status_code, 302)

        auditoria = Auditoria.objects.get(
            usuario=self.administrador,
            accion='ACTUALIZACIÓN DE PRECIOS'
        )

        self.assertIn(
            'PRODUCTO ECONOMICO PRUEBA',
            auditoria.descripcion
        )

        self.assertIn(
            '1.00',
            auditoria.descripcion
        )

        self.assertIn(
            '1.75',
            auditoria.descripcion
        )

    def test_administrador_puede_abrir_formulario(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

        self.assertContains(
            respuesta,
            'PRODUCTO ECONOMICO PRUEBA'
        )