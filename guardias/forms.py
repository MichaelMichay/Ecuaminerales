from django import forms
from django.utils import timezone
from .models import TipoActividad, RegistroActividad, GrupoTrabajo, ReclamoActividad
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class TipoActividadForm(forms.ModelForm):
    class Meta:
        model = TipoActividad
        fields = ['nombre', 'descripcion', 'unidad', 'valor', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Limpieza'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'unidad': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. ACTIVIDAD, HORA, DÍA'}),
            'valor': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class RegistroActividadForm(forms.ModelForm):
    class Meta:
        model = RegistroActividad
        fields = ['usuario', 'tipo_actividad', 'lugar', 'fecha', 'cantidad', 'observacion']
        widgets = {
            'usuario': forms.Select(attrs={'class': 'form-select'}),
            'tipo_actividad': forms.Select(attrs={'class': 'form-select'}),
            'lugar': forms.Select(attrs={'class': 'form-select'}),
            'fecha': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'cantidad': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
            'observacion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo_actividad'].queryset = TipoActividad.objects.filter(activo=True).order_by('nombre')
        self.fields['usuario'].queryset = Usuario.objects.filter(is_active=True).order_by('first_name', 'last_name')

    def clean_cantidad(self):
        cantidad = self.cleaned_data['cantidad']
        if cantidad <= 0:
            raise forms.ValidationError('La cantidad debe ser mayor que cero.')
        return cantidad


class AsignacionRapidaForm(forms.Form):
    fecha = forms.DateField(widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}), initial=timezone.localdate)
    tipo_actividad = forms.ModelChoiceField(queryset=TipoActividad.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    lugar = forms.ModelChoiceField(queryset=LugarConsumo.objects.all(), widget=forms.Select(attrs={'class': 'form-select'}))
    cantidad = forms.DecimalField(min_value=0.01, max_digits=10, decimal_places=2, initial=1, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}))
    trabajadores = forms.ModelMultipleChoiceField(queryset=Usuario.objects.none(), widget=forms.SelectMultiple(attrs={'class': 'form-select', 'size': '12'}))
    observacion = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo_actividad'].queryset = TipoActividad.objects.filter(activo=True).order_by('nombre')
        self.fields['trabajadores'].queryset = Usuario.objects.filter(is_active=True).order_by('first_name', 'last_name')


class GrupoTrabajoForm(forms.ModelForm):
    class Meta:
        model = GrupoTrabajo
        fields = ['nombre', 'integrantes', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'integrantes': forms.SelectMultiple(attrs={'class': 'form-select', 'size': 12}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['integrantes'].queryset = Usuario.objects.filter(is_active=True).order_by('first_name', 'last_name')



class ReclamoForm(forms.ModelForm):

    class Meta:
        model = ReclamoActividad

        fields = [
            'registro',
            'motivo',
        ]

        widgets = {
            'registro': forms.Select(attrs={
                'class': 'form-select'
            }),

            'motivo': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Explique la diferencia observada'
            }),
        }

    def __init__(
        self,
        *args,
        usuario=None,
        mes=None,
        anio=None,
        **kwargs
    ):
        super().__init__(*args, **kwargs)

        self.fields['registro'].required = False

        # Por seguridad, inicialmente no mostrar registros.
        queryset = RegistroActividad.objects.none()

        if usuario is not None:
            queryset = RegistroActividad.objects.filter(
                usuario=usuario
            )

            if mes is not None and anio is not None:
                queryset = queryset.filter(
                    fecha__month=mes,
                    fecha__year=anio
                )

        self.fields['registro'].queryset = (
            queryset
            .select_related('tipo_actividad', 'lugar')
            .order_by('-fecha', '-id')
        )

   
        model = RegistroActividad

        fields = [
            'usuario',
            'tipo_actividad',
            'lugar',
            'fecha',
            'cantidad',
            'observacion',
        ]

        widgets = {
            'usuario': forms.Select(attrs={
                'class': 'form-select'
            }),

            'tipo_actividad': forms.Select(attrs={
                'class': 'form-select'
            }),

            'lugar': forms.Select(attrs={
                'class': 'form-select'
            }),

            'fecha': forms.DateInput(
                attrs={
                    'class': 'form-control',
                    'type': 'date'
                }
            ),

            'cantidad': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01'
            }),

            'observacion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Observación'
            }),
        }