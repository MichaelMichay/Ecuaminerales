"""Formularios con validación de origen, fechas y revisión de cantidades."""
from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from inventario.models import LugarConsumo
from .models import LugarHabilitado, RegistroProduccion, fecha_actual
from django.contrib.auth import get_user_model

def estilos(form):
    for campo in form.fields.values():
        if not isinstance(campo.widget, (forms.CheckboxInput, forms.HiddenInput)):
            campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'


class RegistroProduccionForm(forms.ModelForm):
    version = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)

    class Meta:
        model = RegistroProduccion
        fields = ['fecha', 'turno', 'lugar', 'cantidad', 'observaciones']
        widgets = {
            'fecha': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'cantidad': forms.NumberInput(attrs={'min': 1, 'step': 1, 'inputmode': 'numeric'}),
            'observaciones': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Opcional'}),
        }
        labels = {'cantidad': 'Cantidad de vagones', 'lugar': 'Origen del material'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        opciones = Q(estado=True, configuracion_locomotora__activo=True)
        if self.instance.pk:
            opciones |= Q(pk=self.instance.lugar_id)
            self.fields['version'].required = True
            self.initial['version'] = self.instance.version
        self.fields['lugar'].queryset = LugarConsumo.objects.filter(opciones).order_by('nombre', 'pk')
        self.fields['fecha'].widget.attrs['max'] = fecha_actual().isoformat()
        estilos(self)

    def clean_fecha(self):
        fecha = self.cleaned_data['fecha']
        if fecha > fecha_actual():
            raise forms.ValidationError('La fecha de producción no puede ser futura.')
        return fecha


class RevisionForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    decision = forms.ChoiceField(choices=[('VALIDADO', 'Validar'), ('OBSERVADO', 'Devolver al operador')])
    cantidad_validada = forms.IntegerField(min_value=0, max_value=2147483647, required=False)
    motivo = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, registro, **kwargs):
        self.registro = registro
        super().__init__(*args, **kwargs)
        self.initial.update(version=registro.version, cantidad_validada=registro.cantidad)
        estilos(self)

    def clean(self):
        datos = super().clean()
        cantidad = datos.get('cantidad_validada')
        decision = datos.get('decision')
        if decision == 'VALIDADO' and cantidad is None:
            self.add_error('cantidad_validada', 'Indica la cantidad validada.')
        if (decision == 'OBSERVADO' or (decision == 'VALIDADO' and cantidad != self.registro.cantidad)) and not datos.get('motivo'):
            self.add_error('motivo', 'Justifica la diferencia o la observación.')
        return datos



class FiltroProduccionForm(forms.Form):

    fecha_inicio = forms.DateField(
        required=False,
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date'}
        )
    )

    fecha_fin = forms.DateField(
        required=False,
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date'}
        )
    )

    lugar = forms.ModelChoiceField(
        queryset=LugarConsumo.objects.none(),
        required=False,
        empty_label='Todos los lugares'
    )

    operador = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),
        required=False,
        empty_label='Todos los operadores'
    )

    turno = forms.ChoiceField(
        choices=[
            ('', 'Todos los turnos'),
            *RegistroProduccion.Turno.choices
        ],
        required=False
    )

    estado = forms.ChoiceField(
        choices=[
            ('', 'Todos los vigentes'),
            *RegistroProduccion.Estado.choices
        ],
        required=False
    )

    incluir_anulados = forms.BooleanField(
        required=False,
        label='Incluir anulados'
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # ==========================================
        # LUGARES HABILITADOS Y CON HISTORIAL
        # ==========================================

        self.fields['lugar'].queryset = (
            LugarConsumo.objects.filter(
                Q(configuracion_locomotora__isnull=False) |
                Q(registros_produccion_locomotora__isnull=False)
            )
            .distinct()
            .order_by('nombre', 'pk')
        )

        # ==========================================
        # OPERADORES ACTIVOS Y CON HISTORIAL
        # ==========================================

        self.fields['operador'].queryset = (
            get_user_model().objects.filter(
                Q(
                    rol__nombre_rol__iexact='Locomotora',
                    is_active=True,
                    estado=True
                )
                |
                Q(registros_locomotora__isnull=False)
            )
            .distinct()
            .order_by(
                'last_name',
                'first_name',
                'username',
                'pk'
            )
        )

        # Mostrar apellidos y nombres completos.
        self.fields['operador'].label_from_instance = (
            lambda usuario: (
                f'{usuario.last_name} {usuario.first_name}'.strip()
                or usuario.username
            ).upper()
        )

        # Conservar los estilos generales.
        estilos(self)

    def clean(self):
        datos = super().clean()

        inicio = datos.get('fecha_inicio')
        fin = datos.get('fecha_fin')

        if inicio and fin and inicio > fin:
            self.add_error(
                'fecha_fin',
                'La fecha final debe ser igual o posterior a la inicial.'
            )

        return datos



class LugarHabilitadoForm(forms.ModelForm):
    class Meta:
        model = LugarHabilitado
        fields = ['lugar', 'tipo', 'activo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['lugar'].queryset = LugarConsumo.objects.filter(estado=True, configuracion_locomotora__isnull=True).order_by('nombre', 'pk')
        estilos(self)
