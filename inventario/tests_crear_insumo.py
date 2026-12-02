
from decimal import Decimal

from django import forms
from django.test import TestCase
from django.urls import reverse

from usuarios.models import Usuario, Rol

from inventario.models import (
    CategoriaInsumo,
    Insumo,
    LoteInsumo,
    MovimientoInventario,
)

from inventario.forms import InsumoForm
from reportes.models import Auditoria


class PruebasCreacionInsumos(TestCase):

    @classmethod
    def setUpTestData(cls):

        rol = Rol.objects.create(
            nombre_rol='Bodeguero'
        )

        cls.usuario = Usuario.objects.create_user(
            username='bodeguero_test_insumo',
            password='PruebaSegura123!',
            cedula='0808080808',
            telefono='0997777777',
            rol=rol
        )

        cls.categoria = CategoriaInsumo.objects.create(
            nombre_categoria='Categoría pruebas stock cero'
        )

    def setUp(self):

        self.client.force_login(self.usuario)
        self.url = reverse('crear_insumo')

    # ==========================================
    # DATOS DE PRUEBA
    # ==========================================

    def datos_validos(self, stock='0.00'):

        datos = {
            'nombre_insumo': 'PRODUCTO_PRUEBA_STOCK_CERO',
            'tipo_insumo': 'MECHA',
            'descripcion': 'Producto para pruebas automáticas',
            'stock': stock,
            'stock_minimo': '5.00',
            'unidad_medida': 'Metros',
            'nivel_peligrosidad': 'Controlado',
            'categoria': str(self.categoria.id),
            'numero_lote': 'PRUEBA-SIN-LOTE',
            'estado': 'on',
            'costo_adquisicion': '1.00',
            'valor_referencial': '2.00',
        }

        # Adaptar los valores a las opciones reales
        # definidas en InsumoForm.
        formulario = InsumoForm()

        for nombre in (
            'tipo_insumo',
            'unidad_medida',
            'nivel_peligrosidad'
        ):

            campo = formulario.fields.get(nombre)

            if isinstance(campo, forms.ChoiceField):

                opciones = []

                for valor, etiqueta in campo.choices:

                    if isinstance(etiqueta, (list, tuple)):
                        for subvalor, _ in etiqueta:
                            if str(subvalor):
                                opciones.append(str(subvalor))
                    elif str(valor):
                        opciones.append(str(valor))

                if (
                    opciones
                    and datos[nombre] not in opciones
                ):
                    datos[nombre] = opciones[0]

        return datos

    # ==========================================
    # PRUEBA 1: ABRIR FORMULARIO
    # ==========================================

    def test_formulario_creacion_abre_correctamente(self):

        respuesta = self.client.get(self.url)

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.assertIn(
            'form',
            respuesta.context
        )

    # ==========================================
    # PRUEBA 2: CREAR CON STOCK CERO
    # ==========================================

    def test_crear_producto_con_stock_cero(self):

        respuesta = self.client.post(
            self.url,
            self.datos_validos('0.00')
        )

        if respuesta.status_code != 302:
            formulario = respuesta.context.get('form')
            self.fail(
                'No se creó el producto. Errores: '
                + str(
                    formulario.errors
                    if formulario is not None
                    else respuesta.status_code
                )
            )

        self.assertEqual(
            Insumo.objects.count(),
            1
        )

        insumo = Insumo.objects.get()

        self.assertEqual(
            insumo.stock,
            Decimal('0.00')
        )

        self.assertEqual(
            LoteInsumo.objects.count(),
            0
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='CREACIÓN DE INSUMO'
            ).count(),
            1
        )

    # ==========================================
    # PRUEBA 3: NO ACEPTAR STOCK SIN LOTE
    # ==========================================

    def test_no_permite_crear_existencias_sin_lote(self):

        datos = self.datos_validos('500.00')

        self.client.post(
            self.url,
            datos
        )

        # Nunca deben quedar 500 unidades
        # sin un lote registrado.
        for insumo in Insumo.objects.all():

            self.assertEqual(
                insumo.stock,
                Decimal('0.00')
            )

        self.assertEqual(
            LoteInsumo.objects.count(),
            0
        )

        self.assertEqual(
            MovimientoInventario.objects.count(),
            0
        )

        # Si el formulario permite editar stock,
        # debe rechazar el valor positivo.
        formulario = InsumoForm()

        if (
            'stock' in formulario.fields
            and not formulario.fields['stock'].disabled
        ):

            self.assertEqual(
                Insumo.objects.count(),
                0
            )

    # ==========================================
    # PRUEBA 4: NO CREAR SIN NOMBRE
    # ==========================================

    def test_no_crea_producto_sin_nombre(self):

        datos = self.datos_validos()

        datos['nombre_insumo'] = ''

        respuesta = self.client.post(
            self.url,
            datos
        )

        self.assertEqual(
            respuesta.status_code,
            200
        )

        self.assertEqual(
            Insumo.objects.count(),
            0
        )

        self.assertEqual(
            Auditoria.objects.filter(
                accion='CREACIÓN DE INSUMO'
            ).count(),
            0
        )
