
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

    def test_perforista_solicitud_sin_seleccion(self):
        self.client.force_login(self.perforista)
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, 'name="explosivo_id"')
        self.assertNotContains(respuesta, 'name="mecha_id"')
        datos = self.datos_validos()
        for campo in ('explosivo_id', 'mecha_id', 'perforista', 'bodeguero'):
            datos.pop(campo)
        respuesta = self.client.post(self.url, datos)
        self.assertRedirects(respuesta, reverse('mis_ordenes_perforista'), fetch_redirect_response=False)
        orden = OrdenTiro.objects.get()
        self.assertEqual(orden.perforista, self.perforista)
        self.assertEqual(orden.estado, 'PENDIENTE')
        self.assertFalse(orden.materiales.exists())
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.assertEqual(Auditoria.objects.filter(accion='SOLICITUD DE ORDEN').count(), 1)

    def test_administrador_solicitud_sin_seleccion(self):
        rol = Rol.objects.create(nombre_rol='Administrador')
        admin = Usuario.objects.create_user(username='admin_test_usab', password='PruebaSegura123!',
            cedula='0505050505', telefono='0993333333', rol=rol)
        self.client.force_login(admin)
        respuesta = self.client.get(self.url)
        self.assertNotContains(respuesta, 'name="explosivo_id"')
        self.assertNotContains(respuesta, 'name="mecha_id"')
        datos = self.datos_validos()
        datos.pop('explosivo_id')
        datos.pop('mecha_id')
        respuesta = self.client.post(self.url, datos)
        self.assertEqual(respuesta.status_code, 302)
        orden = OrdenTiro.objects.get()
        self.assertEqual(orden.estado, 'PENDIENTE')
        self.assertFalse(orden.materiales.exists())
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())

    def test_solicitud_sin_revision_no_avanza_a_confirmacion(self):
        self.client.force_login(self.perforista)
        self.client.post(self.url, self.datos_validos())
        orden = OrdenTiro.objects.get()
        self.client.force_login(self.bodeguero)
        respuesta = self.client.get(reverse('aprobar_orden_bodeguero', args=[orden.id]))
        self.assertRedirects(respuesta, reverse('panel_bodeguero'), fetch_redirect_response=False)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'PENDIENTE')
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())

    def test_perforista_no_puede_configurar_materiales(self):
        self.client.force_login(self.perforista)
        self.client.post(self.url, self.datos_validos())
        orden = OrdenTiro.objects.get()
        datos = self.datos_validos()
        datos['registro_nuevo'] = '1'
        self.client.post(reverse('editar_materiales', args=[orden.id]), datos)
        self.assertFalse(orden.materiales.exists())
        self.assertFalse(Despacho.objects.exists())

    def test_revision_inicial_conserva_estado_y_no_modifica_inventario(self):
        self.client.force_login(self.perforista)
        self.client.post(self.url, self.datos_validos())
        orden = OrdenTiro.objects.get()
        self.client.force_login(self.bodeguero)
        url = reverse('editar_materiales', args=[orden.id])
        self.assertNotContains(self.client.get(url), 'name="registro_nuevo"')
        datos, _ = self._datos_revision_unificada(url)
        respuesta = self.client.post(url, datos)
        self.assertRedirects(respuesta, reverse('panel_bodeguero'), fetch_redirect_response=False)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'PENDIENTE')
        self.assertTrue(orden.materiales.exists())
        cantidad_registros = orden.materiales.count()
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.client.post(url, datos)
        self.assertEqual(orden.materiales.count(), cantidad_registros)
        self.assertEqual(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').count(), 1)


    def _orden_pendiente_para_revision_unificada(self):
        self.client.force_login(self.perforista)
        self.client.post(self.url, self.datos_validos())
        orden = OrdenTiro.objects.get()
        self.client.force_login(self.bodeguero)
        return orden, reverse('editar_materiales', args=[orden.id])

    def _datos_revision_unificada(self, url):
        datos = self.datos_validos()
        pagina = self.client.get(url)
        self.assertEqual(pagina.status_code, 200)
        filas = pagina.context['filas_revision']
        self.assertEqual(len(filas), 4)
        datos = {'token_formulario': pagina.context['token_formulario']}
        self.assertTrue(datos['token_formulario'])
        for fila in filas:
            self.assertTrue(fila['opciones'])
            datos[fila['nombre_cantidad']] = str(fila['cantidad'])
            datos[fila['nombre_insumo']] = fila['seleccionado'] or str(fila['opciones'][0].pk)
        return datos, pagina

    def test_revision_unificada_abre_completa_y_guarda_una_vez(self):
        orden, url = self._orden_pendiente_para_revision_unificada()
        pagina = self.client.get(url)
        self.assertContains(pagina, 'id="form-materiales"', count=1)
        self.assertNotContains(pagina, 'Etapa 1 de 2')
        self.assertNotContains(pagina, 'Pendiente de validación')
        self.assertNotContains(pagina, 'vista_previa_materiales')
        for i in range(4):
            self.assertContains(pagina, f'name="material_{i}"')
            self.assertIsNotNone(pagina.context['filas_revision'][i]['cantidad'])
        datos, pagina = self._datos_revision_unificada(url)
        # Abrir el formulario completo no escribe ningún registro.
        self.assertFalse(orden.materiales.exists())
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.assertFalse(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').exists())
        # Comprobar sobre datos ficticios que la edición y el registro son atómicos.
        datos['material_0'] = str(
            Decimal(pagina.context['filas_revision'][0]['cantidad']) + Decimal('0.01')
        )
        respuesta = self.client.post(url, datos)
        self.assertRedirects(respuesta, reverse('panel_bodeguero'), fetch_redirect_response=False)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'PENDIENTE')
        materiales = list(orden.materiales.order_by('id'))
        self.assertEqual(len(materiales), 4)
        for i, material in enumerate(materiales):
            self.assertEqual(material.cantidad, Decimal(datos[f'material_{i}']))
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.assertEqual(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').count(), 1)
        registrada = self.client.get(url)
        self.assertContains(registrada, 'id="form-materiales"', count=1)
        self.assertNotContains(registrada, 'name="registro_nuevo"')
        self.assertEqual(len(registrada.context['filas_revision']), 4)
        self.assertEqual([f['nombre_insumo'] for f in registrada.context['filas_revision']],
                         [f['nombre_insumo'] for f in pagina.context['filas_revision']])
        editados, _ = self._datos_revision_unificada(url)
        editados['material_0'] = str(materiales[0].cantidad + Decimal('0.01'))
        self.assertEqual(self.client.post(url, editados).status_code, 302)
        materiales[0].refresh_from_db()
        self.assertEqual(materiales[0].cantidad, Decimal(editados['material_0']))
        self.assertEqual(orden.materiales.count(), 4)
        # Reenviar el formulario anterior no puede duplicar registros.
        self.client.post(url, datos)
        self.assertEqual(orden.materiales.count(), 4)
        self.assertEqual(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').count(), 2)

    def test_revision_unificada_rechaza_formulario_manipulado_y_cantidad_invalida(self):
        orden, url = self._orden_pendiente_para_revision_unificada()
        datos, _ = self._datos_revision_unificada(url)
        respuesta = self.client.post(url, dict(datos, token_formulario='no-valido'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(orden.materiales.exists())
        respuesta = self.client.post(url, dict(datos, material_0=''))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(orden.materiales.exists())
        respuesta = self.client.post(url, dict(datos, insumo_1='no-valido'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(orden.materiales.exists())
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'PENDIENTE')
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.assertFalse(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').exists())

    def test_revision_unificada_no_admite_el_registro_preliminar_antiguo(self):
        orden, url = self._orden_pendiente_para_revision_unificada()
        datos = self.datos_validos()
        self.client.post(url, dict(datos, revision_inicial='1'))
        self.assertFalse(orden.materiales.exists())
        self.client.post(url, dict(datos, vista_previa_materiales='1'))
        self.assertFalse(orden.materiales.exists())
        self.assertFalse(Despacho.objects.exists())
        self.assertFalse(MovimientoInventario.objects.exists())
        self.assertFalse(Auditoria.objects.filter(accion='EDICIÓN DE MATERIALES').exists())
