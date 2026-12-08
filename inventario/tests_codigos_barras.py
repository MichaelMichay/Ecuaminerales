
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    CodigoBarras,
    MovimientoInventario,
)

from usuarios.models import Usuario, Rol
from reportes.models import Auditoria


class PruebasCodigosBarras(TestCase):

    def setUp(self):

        # Crear roles de prueba.
        rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )

        rol_bodeguero, _ = Rol.objects.get_or_create(
            nombre_rol='Bodeguero'
        )

        rol_perforista, _ = Rol.objects.get_or_create(
            nombre_rol='Perforista'
        )

        # Crear usuarios de prueba.
        self.administrador = Usuario.objects.create_user(
            username='admin_barras_test',
            password='PruebaSegura123',
            cedula='1234567811',
            telefono='0999980011',
            rol=rol_admin,
            estado=True
        )

        self.bodeguero = Usuario.objects.create_user(
            username='bodeguero_barras_test',
            password='PruebaSegura123',
            cedula='1234567812',
            telefono='0999980012',
            rol=rol_bodeguero,
            estado=True
        )

        self.perforista = Usuario.objects.create_user(
            username='perforista_barras_test',
            password='PruebaSegura123',
            cedula='1234567813',
            telefono='0999980013',
            rol=rol_perforista,
            estado=True
        )

        # Crear categoría de prueba.
        self.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría prueba códigos'
        )

        # Crear producto de prueba.
        self.insumo = Insumo.objects.create(
            nombre_insumo='PRODUCTO PRUEBA CODIGOS',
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

        # Primer lote de prueba.
        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-CB-001',
            stock_inicial=Decimal('6.50'),
            stock_actual=Decimal('6.50'),
            provisional=False,
            activo=True
        )

        # Segundo lote del producto de prueba.
        self.otro_lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='LOTE-CB-002',
            stock_inicial=Decimal('4.00'),
            stock_actual=Decimal('4.00'),
            provisional=False,
            activo=True
        )

        self.url = reverse('registrar_codigo_barras')

    # ==================================================
    # MÉTODOS AUXILIARES
    # ==================================================

    def registrar(self, usuario, lote=None):
        """Envía únicamente el lote seleccionado."""

        self.client.force_login(usuario)

        return self.client.post(
            self.url,
            {
                'lote': lote.pk if lote is not None else self.lote.pk
            }
        )

    def comprobar_redireccion_etiqueta(self, respuesta, registro):
        """Comprueba la redirección al documento correspondiente."""

        self.assertRedirects(
            respuesta,
            reverse(
                'imprimir_etiqueta_lote',
                kwargs={'registro_id': registro.pk}
            ),
            fetch_redirect_response=False
        )

    def comprobar_sin_registros(self, cantidad_anterior):
        """Comprueba que una solicitud rechazada no crea registros."""

        self.assertEqual(
            CodigoBarras.objects.count(),
            cantidad_anterior
        )

    # ==================================================
    # PRUEBAS DE ACCESO
    # ==================================================

    def test_administrador_puede_abrir_formulario(self):

        self.client.force_login(self.administrador)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

        self.assertTemplateUsed(
            respuesta,
            'inventario/registrar_codigo_barras.html'
        )

    def test_bodeguero_puede_abrir_formulario(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)

    # ==================================================
    # PRUEBAS DE GENERACIÓN AUTOMÁTICA
    # ==================================================

    def test_administrador_puede_registrar_codigo(self):

        respuesta = self.registrar(self.administrador)

        registros = CodigoBarras.objects.filter(
            lote=self.lote,
            activo=True
        )

        self.assertEqual(registros.count(), 1)

        registro = registros.get()

        self.assertTrue(registro.codigo)

        self.comprobar_redireccion_etiqueta(
            respuesta,
            registro
        )

    def test_bodeguero_puede_registrar_sin_modificar_stock(self):

        stock_general_anterior = self.insumo.stock
        stock_lote_anterior = self.lote.stock_actual
        movimientos_anteriores = MovimientoInventario.objects.count()

        respuesta = self.registrar(self.bodeguero)

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()

        registros = CodigoBarras.objects.filter(
            lote=self.lote,
            activo=True
        )

        self.assertEqual(registros.count(), 1)

        registro = registros.get()

        self.assertTrue(registro.codigo)

        self.comprobar_redireccion_etiqueta(
            respuesta,
            registro
        )

        self.assertEqual(
            self.insumo.stock,
            stock_general_anterior
        )

        self.assertEqual(
            self.lote.stock_actual,
            stock_lote_anterior
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            movimientos_anteriores
        )

    # ==================================================
    # PRUEBAS DE AUDITORÍA
    # ==================================================

    def test_registro_genera_auditoria(self):

        auditorias_anteriores = Auditoria.objects.filter(
            usuario=self.administrador,
            accion='REGISTRO CÓDIGO DE BARRAS'
        ).count()

        respuesta = self.registrar(self.administrador)

        self.assertEqual(respuesta.status_code, 302)

        self.assertEqual(
            Auditoria.objects.filter(
                usuario=self.administrador,
                accion='REGISTRO CÓDIGO DE BARRAS'
            ).count(),
            auditorias_anteriores + 1
        )

    # ==================================================
    # PRUEBAS DE SEGURIDAD Y PERMISOS
    # ==================================================

    def test_usuario_sin_sesion_no_puede_registrar(self):

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.client.post(
            self.url,
            {
                'lote': self.lote.pk
            }
        )

        self.assertIn(respuesta.status_code, [302, 403])

        self.comprobar_sin_registros(cantidad_anterior)

    def test_perforista_no_puede_registrar(self):

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.registrar(self.perforista)

        self.assertIn(respuesta.status_code, [302, 403])

        self.comprobar_sin_registros(cantidad_anterior)

    # ==================================================
    # PRUEBAS DE UNICIDAD E IDEMPOTENCIA
    # ==================================================

    def test_codigos_generados_son_unicos(self):

        primera_respuesta = self.registrar(
            self.administrador,
            lote=self.lote
        )

        segundo_respuesta = self.registrar(
            self.administrador,
            lote=self.otro_lote
        )

        self.assertEqual(primera_respuesta.status_code, 302)
        self.assertEqual(segundo_respuesta.status_code, 302)

        primer_registro = CodigoBarras.objects.get(
            lote=self.lote,
            activo=True
        )

        segundo_registro = CodigoBarras.objects.get(
            lote=self.otro_lote,
            activo=True
        )

        self.assertNotEqual(
            primer_registro.codigo,
            segundo_registro.codigo
        )

        self.assertEqual(
            CodigoBarras.objects.filter(
                lote__in=[self.lote, self.otro_lote],
                activo=True
            ).count(),
            2
        )

    def test_reutilizar_codigo_existente_del_mismo_lote(self):

        registro_original = CodigoBarras.objects.create(
            lote=self.lote,
            codigo='CB-PRIMERO',
            activo=True
        )

        cantidad_anterior = CodigoBarras.objects.count()

        auditorias_anteriores = Auditoria.objects.filter(
            accion='REGISTRO CÓDIGO DE BARRAS'
        ).count()

        respuesta = self.registrar(self.administrador)

        self.comprobar_redireccion_etiqueta(
            respuesta,
            registro_original
        )

        registro_original.refresh_from_db()

        self.assertEqual(
            registro_original.codigo,
            'CB-PRIMERO'
        )

        self.assertTrue(registro_original.activo)

        self.assertEqual(
            CodigoBarras.objects.filter(
                lote=self.lote,
                activo=True
            ).count(),
            1
        )

        self.assertEqual(
            CodigoBarras.objects.count(),
            cantidad_anterior
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='REGISTRO CÓDIGO DE BARRAS'
            ).count(),
            auditorias_anteriores
        )

    # ==================================================
    # PRUEBAS DE VALIDACIÓN
    # ==================================================

    def test_impedir_producto_inactivo(self):

        self.insumo.estado = False
        self.insumo.save(update_fields=['estado'])

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.registrar(self.bodeguero)

        self.assertEqual(respuesta.status_code, 200)

        self.comprobar_sin_registros(cantidad_anterior)

    def test_impedir_lote_inactivo(self):

        self.lote.activo = False
        self.lote.save(update_fields=['activo'])

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.registrar(self.bodeguero)

        self.assertEqual(respuesta.status_code, 200)

        self.comprobar_sin_registros(cantidad_anterior)

    def test_impedir_lote_provisional(self):

        self.lote.provisional = True
        self.lote.save(update_fields=['provisional'])

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.registrar(self.administrador)

        self.assertEqual(respuesta.status_code, 200)

        self.comprobar_sin_registros(cantidad_anterior)

    def test_impedir_lote_sin_stock(self):

        self.lote.stock_actual = Decimal('0.00')
        self.lote.save(update_fields=['stock_actual'])

        self.insumo.stock = Decimal('4.00')
        self.insumo.save(update_fields=['stock'])

        cantidad_anterior = CodigoBarras.objects.count()

        respuesta = self.registrar(self.bodeguero)

        self.assertEqual(respuesta.status_code, 200)

        self.comprobar_sin_registros(cantidad_anterior)
