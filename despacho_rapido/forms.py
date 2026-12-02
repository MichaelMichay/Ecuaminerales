from django import forms

from .models import (
    ConfiguracionDespachoRapido,
    DespachoRapido,
)

from inventario.models import LugarConsumo

class ConfiguracionIVAForm(forms.ModelForm):

    class Meta:

        model = ConfiguracionDespachoRapido

        fields = [
            'iva_porcentaje'
        ]

        labels = {
            'iva_porcentaje': 'Porcentaje de IVA (%)'
        }

        widgets = {

            'iva_porcentaje': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'min': '0',
                    'max': '100',
                    'step': '0.01',
                    'placeholder': 'Ejemplo: 15.00'
                }
            )

        }

    def clean_iva_porcentaje(self):

        iva = self.cleaned_data.get(
            'iva_porcentaje'
        )

        if iva is None:

            raise forms.ValidationError(
                'Debe ingresar el porcentaje de IVA.'
            )

        if iva < 0 or iva > 100:

            raise forms.ValidationError(
                'El IVA debe estar entre 0 % y 100 %.'
            )

        return iva
    

class DatosDespachoRapidoForm(forms.ModelForm):

    class Meta:

        model = DespachoRapido

        fields = [
            'lugar',
        ]

        labels = {
            'lugar': 'Lugar de consumo',
        }

        widgets = {
            'lugar': forms.Select(
                attrs={
                    'class': 'form-select',
                    'required': True,
                }
            ),
        }

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        self.fields['lugar'].queryset = (
            LugarConsumo.objects.filter(
                estado=True
            ).order_by('nombre')
        )

        self.fields['lugar'].required = True
        self.fields['lugar'].empty_label = (
            '-- Seleccione el lugar de consumo --'
        )
