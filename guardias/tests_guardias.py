
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from reportlab.pdfgen.canvas import Canvas

from guardias.forms import RegistroActividadForm, ReclamoForm
from guardias.models import RegistroActividad, TipoActividad
from inventario.models import LugarConsumo
from usuarios.models import Rol, Usuario


class PruebasGuardias(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.fecha = date(2026, 1, 15)

        cls.rol_admin, _ = Rol.objects.get_or_create(
            nombre_rol='Administrador'
        )

        cls.rol_trabajador, _ = Rol.objects.get_or_create(
            nombre_rol='Trabajador de prueba'
        )

        cls.admin = Usuario.objects.create_user(
            username='admin_guardias_prueba',
            cedula='0000000010',
            first_name='ADMINISTRADOR',
            last_name='PRUEBA',
            telefono='0900000010',
            rol=cls.rol_admin,
            estado=True,
            is_active=True
        )

        cls.trabajador = Usuario.objects.create_user(
            username='trabajador_guardias_prueba',
            cedula='0000000011',
            first_name='JUAN',
            last_name='PRUEBA',
            telefono='0900000011',
            rol=cls.rol_trabajador,
            estado=True,
            is_active=True
        )

        cls.otro_trabajador = Usuario.objects.create_user(
            username='otro_trabajador_prueba',
            cedula='0000000012',
            first_name='PEDRO',
            last_name='EJEMPLO',
            telefono='0900000012',
            rol=cls.rol_trabajador,
            estado=True,
            is_active=True
        )

        cls.actividad = TipoActividad.objects.create(
            nombre='Limpieza de oficina de prueba',
            unidad='ACTIVIDAD',
            valor=Decimal('10.00'),
            activo=True
        )

        cls.lugar = LugarConsumo.objects.create(
            nombre='Oficina de prueba'
        )

        cls.registro = RegistroActividad.objects.create(
            usuario=cls.trabajador,
            tipo_actividad=cls.actividad,
            lugar=cls.lugar,
            fecha=cls.fecha,
            cantidad=Decimal('1.00'),
            valor_unitario=Decimal('10.00'),
            valor_total=Decimal('10.00'),
            estado='PENDIENTE',
            registrado_por=cls.admin
        )

        cls.registro_ajeno = RegistroActividad.objects.create(
            usuario=cls.otro_trabajador,
            tipo_actividad=cls.actividad,
            lugar=cls.lugar,
            fecha=cls.fecha,
            cantidad=Decimal('1.00'),
            valor_unitario=Decimal('10.00'),
            valor_total=Decimal('10.00'),
            estado='CONFIRMADA',
            registrado_por=cls.admin
        )

        cls.registro_otro_mes = RegistroActividad.objects.create(
            usuario=cls.trabajador,
            tipo_actividad=cls.actividad,
            lugar=cls.lugar,
            fecha=date(2026, 2, 15),
            cantidad=Decimal('1.00'),
            valor_unitario=Decimal('10.00'),
            valor_total=Decimal('10.00'),
            estado='CONFIRMADA',
            registrado_por=cls.admin
        )

    # ==================================================
    # MÉTODOS AUXILIARES
    # ==================================================

    def datos_actividad(self, **cambios):

        datos = {
            'usuario': self.trabajador.pk,
            'tipo_actividad': self.actividad.pk,
            'lugar': self.lugar.pk,
            'fecha': self.fecha.isoformat(),
            'cantidad': '1.00',
            'observacion': 'Registro de prueba',
        }

        datos.update(cambios)

        return datos

    def formulario_reclamo(self, **datos):

        return ReclamoForm(
            data=datos,
            usuario=self.trabajador,
            mes=1,
            anio=2026
        )

    # ==================================================
    # PRUEBAS DE ACCESO Y REPORTES
    # ==================================================

    def test_reporte_requiere_autenticacion(self):

        respuesta = self.client.get(
            reverse('guardias_reporte_diario_pdf')
        )

        self.assertEqual(respuesta.status_code, 302)

    def test_trabajador_sin_permiso_no_accede_reporte(self):

        self.client.force_login(self.trabajador)

        respuesta = self.client.get(
            reverse('guardias_reporte_diario_pdf')
        )

        self.assertEqual(respuesta.status_code, 403)

    def test_administrador_puede_generar_reporte_vacio(self):

        self.client.force_login(self.admin)

        respuesta = self.client.get(
            reverse('guardias_reporte_diario_pdf'),
            {'fecha': '2026-03-15'}
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertEqual(
            respuesta['Content-Type'],
            'application/pdf'
        )

        self.assertTrue(
            respuesta.content.startswith(b'%PDF-')
        )

        self.assertIn(
            'actividades_20260315_general.pdf',
            respuesta['Content-Disposition']
        )

    def test_reporte_contiene_nombre_empresarial_correcto(self):

        self.client.force_login(self.admin)

        respuesta = self.client.get(
            reverse('guardias_reporte_diario_pdf'),
            {'fecha': self.fecha.isoformat()}
        )

        self.assertEqual(respuesta.status_code, 200)

        self.assertIn(
            b'/Author (ECUMINERALES)',
            respuesta.content
        )

        self.assertNotIn(
            b'ECUAMINERALES',
            respuesta.content
        )

    def test_reporte_conserva_leyenda_de_estados(self):

        self.client.force_login(self.admin)

        with patch.object(
            Canvas,
            'drawString',
            autospec=True,
            side_effect=Canvas.drawString
        ) as dibujar_texto:

            respuesta = self.client.get(
                reverse('guardias_reporte_diario_pdf'),
                {'fecha': self.fecha.isoformat()}
            )

        self.assertEqual(respuesta.status_code, 200)

        textos = [
            llamada.args[3]
            for llamada in dibujar_texto.call_args_list
            if len(llamada.args) >= 4
        ]

        self.assertTrue(
            any(
                '[P]' in texto
                and '[R]' in texto
                and '[I]' in texto
                for texto in textos
            )
        )

    # ==================================================
    # PRUEBAS DE FORMULARIOS
    # ==================================================

    def test_formulario_actividad_valido(self):

        formulario = RegistroActividadForm(
            data=self.datos_actividad()
        )

        self.assertTrue(
            formulario.is_valid(),
            formulario.errors
        )

    def test_formulario_rechaza_cantidades_no_positivas(self):

        for cantidad in ('0', '-1', '-0.01'):

            with self.subTest(cantidad=cantidad):

                formulario = RegistroActividadForm(
                    data=self.datos_actividad(
                        cantidad=cantidad
                    )
                )

                self.assertFalse(formulario.is_valid())

                self.assertIn(
                    'cantidad',
                    formulario.errors
                )

    def test_formulario_excluye_usuarios_y_actividades_inactivas(self):

        self.trabajador.is_active = False
        self.trabajador.save(update_fields=['is_active'])

        self.actividad.activo = False
        self.actividad.save(update_fields=['activo'])

        formulario = RegistroActividadForm(
            data=self.datos_actividad()
        )

        self.assertFalse(formulario.is_valid())

        self.assertIn('usuario', formulario.errors)

        self.assertIn(
            'tipo_actividad',
            formulario.errors
        )

    # ==================================================
    # PRUEBAS DE RECLAMOS
    # ==================================================

    def test_reclamo_sin_usuario_no_muestra_registros(self):

        formulario = ReclamoForm()

        self.assertFalse(
            formulario.fields['registro']
            .queryset.exists()
        )

    def test_reclamo_filtra_registros_por_usuario_y_periodo(self):

        formulario = ReclamoForm(
            usuario=self.trabajador,
            mes=1,
            anio=2026
        )

        registros = formulario.fields['registro'].queryset

        self.assertEqual(
            set(registros.values_list('pk', flat=True)),
            {self.registro.pk}
        )

    def test_reclamo_rechaza_registros_no_permitidos(self):

        for registro in (
            self.registro_ajeno,
            self.registro_otro_mes
        ):

            with self.subTest(registro=registro.pk):

                formulario = self.formulario_reclamo(
                    registro=registro.pk,
                    motivo='Reclamo de prueba'
                )

                self.assertFalse(formulario.is_valid())

                self.assertIn(
                    'registro',
                    formulario.errors
                )

    def test_reclamo_acepta_registro_propio(self):

        formulario = self.formulario_reclamo(
            registro=self.registro.pk,
            motivo='Solicitud de revisión de prueba'
        )

        self.assertTrue(
            formulario.is_valid(),
            formulario.errors
        )

        reclamo = formulario.save(commit=False)

        self.assertEqual(
            reclamo.registro_id,
            self.registro.pk
        )
