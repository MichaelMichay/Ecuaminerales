
from decimal import Decimal

from django.test import TestCase, Client
from django.urls import reverse

from usuarios.models import Rol, Usuario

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
)

from despachos.servicios_lotes import (
    confirmar_despacho_por_lotes,
)

from polvorin.models import EntregaPolvorin
from reportes.models import Auditoria


class PruebasVistaAnulacion(TestCase):

    def setUp(self):

        # =====================================
        # CREAR ROLES
        # =====================================

        rol_admin = Rol.objects.create(
            nombre_rol='Administrador'
        )

        rol_bodeguero = Rol.objects.create(
            nombre_rol='Bodeguero'
        )

        rol_perforista = Rol.objects.create(
            nombre_rol='Perforista'
        )

        rol_polvorinero = Rol.objects.create(
            nombre_rol='Polvorinero'
        )

        # =====================================
        # CREAR USUARIOS
        # =====================================

        def crear_usuario(nombre, cedula, rol):

            return Usuario.objects.create_user(
                username=nombre,
                password='PruebaSegura123!',
                cedula=cedula,
                telefono='0999999999',
                rol=rol
            )

        self.administrador = crear_usuario(
            'admin_vista_prueba',
            '1200000001',
            rol_admin
        )

        self.bodeguero = crear_usuario(
            'bodeguero_vista_prueba',
            '1200000002',
            rol_bodeguero
        )

        self.perforista = crear_usuario(
            'perforista_vista_prueba',
            '1200000003',
            rol_perforista
        )

        self.polvorinero = crear_usuario(
            'polvorinero_vista_prueba',
            '1200000004',
            rol_polvorinero
        )

        # =====================================
        # CREAR PRODUCTO Y LOTE
        # =====================================

        categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría prueba vista'
        )

        self.insumo = Insumo.objects.create(
            nombre_insumo='Mecha prueba vista',
            tipo_insumo='MECHA',
            descripcion='Material exclusivo de pruebas',
            unidad_medida='Metros',
            nivel_peligrosidad='Controlado',
            categoria=categoria,
            stock=Decimal('15.00'),
            stock_minimo=Decimal('1.00'),
            estado=True
        )

        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo,
            numero_lote='TEST-VISTA-001',
            stock_inicial=Decimal('15.00'),
            stock_actual=Decimal('15.00'),
            provisional=False,
            activo=True
        )

        # =====================================
        # CREAR ORDEN
        # =====================================

        lugar = LugarConsumo.objects.create(
            nombre='Lugar prueba vista'
        )

        self.orden = OrdenTiro.objects.create(
            codigo_orden='OT-VISTA-001',
            cantidad_tiros=2,
            estado='PENDIENTE',
            perforista=self.perforista,
            bodeguero=self.bodeguero,
            lugar=lugar
        )

        material = MaterialOrden.objects.create(
            orden_tiro=self.orden,
            insumo=self.insumo,
            cantidad=Decimal('4.50')
        )

        # =====================================
        # CONFIRMAR DESPACHO DE PRUEBA
        # =====================================

        self.despacho = confirmar_despacho_por_lotes(
            orden_id=self.orden.id,
            usuario=self.bodeguero,
            asignaciones=[
                {
                    'material_id': material.id,
                    'lote_id': self.lote.id,
                    'cantidad': '4.50'
                }
            ]
        )

        self.url = reverse(
            'anular_despacho',
            kwargs={
                'despacho_id': self.despacho.id
            }
        )

        self.client.force_login(self.administrador)

    # =========================================
    # DATOS VÁLIDOS PARA LA ANULACIÓN
    # =========================================

    def datos_validos(self):

        return {
            'motivo': (
                'Devolución física completa '
                'verificada y documentada.'
            ),
            'referencia_acta': 'ACTA-VISTA-001',
            'devolucion_fisica_confirmada': 'on'
        }

    # =========================================
    # VERIFICAR QUE NO HUBO REINTEGRO
    # =========================================

    def comprobar_sin_reintegro(self):

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()
        self.orden.refresh_from_db()
        self.despacho.refresh_from_db()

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

        self.assertEqual(
            self.despacho.estado,
            'ENTREGADO'
        )

        self.assertFalse(
            self.despacho.stock_reintegrado
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho,
                tipo_movimiento='ENTRADA'
            ).count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='ANULACIÓN'
            ).count(),
            0
        )

    # =========================================
    # PRUEBA 1: ADMINISTRADOR PUEDE VER
    # =========================================

    def test_administrador_visualiza_formulario(self):

        respuesta = self.client.get(self.url)

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.assertContains(
            respuesta,
            'name="motivo"'
        )

        self.assertContains(
            respuesta,
            'name="referencia_acta"'
        )

        self.assertContains(
            respuesta,
            'TEST-VISTA-001'
        )

        self.assertTrue(
            respuesta.context['puede_anular']
        )

    # =========================================
    # PRUEBA 2: BODEGUERO NO PUEDE VER
    # =========================================

    def test_bodeguero_no_puede_abrir_anulacion(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.get(self.url)

        self.assertEqual(
            respuesta.status_code,
            403
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 3: BODEGUERO NO PUEDE ANULAR
    # =========================================

    def test_bodeguero_no_puede_enviar_anulacion(self):

        self.client.force_login(self.bodeguero)

        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            403
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 4: USUARIO SIN SESIÓN
    # =========================================

    def test_usuario_sin_sesion_es_redirigido(self):

        self.client.logout()

        respuesta = self.client.get(self.url)

        self.assertEqual(
            respuesta.status_code,
            302
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 5: ANULACIÓN CORRECTA
    # =========================================

    def test_administrador_anula_correctamente(self):

        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            302
        )

        self.assertEqual(
            respuesta.url,
            reverse('ordenes')
        )

        self.insumo.refresh_from_db()
        self.lote.refresh_from_db()
        self.orden.refresh_from_db()
        self.despacho.refresh_from_db()

        self.assertEqual(
            self.despacho.estado,
            'ANULADO'
        )

        self.assertTrue(
            self.despacho.stock_reintegrado
        )

        self.assertEqual(
            self.despacho.anulado_por_id,
            self.administrador.id
        )

        self.assertEqual(
            self.orden.estado,
            'ANULADA'
        )

        self.assertEqual(
            self.insumo.stock,
            Decimal('15.00')
        )

        self.assertEqual(
            self.lote.stock_actual,
            Decimal('15.00')
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho,
                tipo_movimiento='SALIDA'
            ).count(),
            1
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho,
                tipo_movimiento='ENTRADA'
            ).count(),
            1
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='ANULACIÓN'
            ).count(),
            1
        )

    # =========================================
    # PRUEBA 6: SIN CONFIRMACIÓN FÍSICA
    # =========================================

    def test_rechaza_sin_confirmacion_fisica(self):

        datos = self.datos_validos()

        datos.pop(
            'devolucion_fisica_confirmada'
        )

        respuesta = self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 7: SIN MOTIVO
    # =========================================

    def test_rechaza_anulacion_sin_motivo(self):

        datos = self.datos_validos()
        datos['motivo'] = ''

        respuesta = self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 8: SIN ACTA
    # =========================================

    def test_rechaza_anulacion_sin_acta(self):

        datos = self.datos_validos()
        datos['referencia_acta'] = ''

        respuesta = self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 9: ENTREGA EN POLVORÍN
    # =========================================

    def test_rechaza_si_existe_entrega_polvorin(self):

        EntregaPolvorin.objects.create(
            despacho=self.despacho,
            polvorinero=self.polvorinero,
            estado='ENTREGADO'
        )

        respuesta = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.comprobar_sin_reintegro()

    # =========================================
    # PRUEBA 10: NO ANULAR DOS VECES
    # =========================================

    def test_impide_anulacion_duplicada(self):

        respuesta1 = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta1.status_code,
            302
        )

        respuesta2 = self.client.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta2.status_code,
            200
        )

        self.despacho.refresh_from_db()
        self.insumo.refresh_from_db()

        self.assertEqual(
            self.despacho.estado,
            'ANULADO'
        )

        self.assertEqual(
            self.insumo.stock,
            Decimal('15.00')
        )

        self.assertEqual(
            MovimientoInventario.objects.filter(
                despacho=self.despacho,
                tipo_movimiento='ENTRADA'
            ).count(),
            1
        )

    # =========================================
    # PRUEBA 11: PROTECCIÓN CSRF
    # =========================================

    def test_rechaza_post_sin_token_csrf(self):

        cliente_seguro = Client(
            enforce_csrf_checks=True
        )

        cliente_seguro.force_login(
            self.administrador
        )

        respuesta = cliente_seguro.post(
            self.url,
            self.datos_validos()
        )

        self.assertEqual(
            respuesta.status_code,
            403
        )

        self.comprobar_sin_reintegro()
