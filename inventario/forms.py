from django import forms
from .models import (
    Insumo,
    CategoriaInsumo,
    LugarConsumo,
    LoteInsumo,
    CodigoBarras,
)

class InsumoForm(forms.ModelForm):

    class Meta:

        model = Insumo

        fields = [
            'nombre_insumo',
            'tipo_insumo',
            'descripcion',
            'stock',
            'stock_minimo',
            'unidad_medida',
            'nivel_peligrosidad',
            'categoria',
            'numero_lote',
            'estado'
        ]

        widgets = {

            'nombre_insumo': forms.TextInput(attrs={
                'class': 'form-control'
            }),

            'tipo_insumo': forms.Select(attrs={
                'class': 'form-select'
            }),

            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3
            }),

            'stock': forms.NumberInput(attrs={
                'class': 'form-control'
            }),

            'stock_minimo': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.01'
            }),

            'unidad_medida': forms.TextInput(attrs={
                'class': 'form-control'
            }),

            'nivel_peligrosidad': forms.TextInput(attrs={
                'class': 'form-control'
            }),

            'categoria': forms.Select(attrs={
                'class': 'form-select'
            }),

            'estado': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),

        }
    def __init__(self, *args, **kwargs):
     super().__init__(*args, **kwargs)

     self.fields['stock'].disabled = True
     self.fields['numero_lote'].disabled = True

class CategoriaInsumoForm(forms.ModelForm):

    class Meta:
        model = CategoriaInsumo

        fields = [
            'nombre_categoria',
            'descripcion'
        ]

        widgets = {

            'nombre_categoria': forms.TextInput(attrs={
                'class': 'form-control'
            }),

            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3
            }),

        }

class LugarConsumoForm(forms.ModelForm):

    class Meta:
        model = LugarConsumo

        fields = [
            'nombre',
            'descripcion',
            'estado'
        ]

        widgets = {

            'nombre': forms.TextInput(attrs={
                'class': 'form-control'
            }),

            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3
            }),

            'estado': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),

        }
        
class PrecioInsumoForm(forms.ModelForm):

    class Meta:
        model = Insumo

        fields = [
            'costo_adquisicion',
            'valor_referencial'
        ]

        labels = {
            'costo_adquisicion': 'Costo de adquisición ($)',
            'valor_referencial': 'Valor referencial ($)',
        }

        widgets = {
            'costo_adquisicion': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'min': '0',
                    'step': '0.01',
                    'placeholder': '0.00'
                }
            ),

            'valor_referencial': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'min': '0',
                    'step': '0.01',
                    'placeholder': '0.00'
                }
            ),
        }

    def clean_costo_adquisicion(self):

        costo = self.cleaned_data.get(
            'costo_adquisicion'
        )

        if costo is not None and costo < 0:

            raise forms.ValidationError(
                'El costo de adquisición no puede ser negativo.'
            )

        return costo

    def clean_valor_referencial(self):

        valor = self.cleaned_data.get(
            'valor_referencial'
        )

        if valor is not None and valor < 0:

            raise forms.ValidationError(
                'El valor referencial no puede ser negativo.'
            )

        return valor  
    
class CodigoBarrasLoteForm(forms.ModelForm):

    class Meta:

        model = CodigoBarras

        fields = [
            'lote',
        ]

        labels = {
            'lote': 'Producto y lote',
            'codigo': 'Código de barras',
        }

        widgets = {

            'lote': forms.Select(attrs={
                'class': 'form-select',
            }),

            'codigo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Escanee o ingrese el código',
                'autocomplete': 'off',
            }),

        }

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        # Mostrar únicamente lotes disponibles.
        # El producto también debe estar activo.
        self.fields['lote'].queryset = (
            LoteInsumo.objects.filter(
                activo=True,
                provisional=False,
                stock_actual__gt=0,
                insumo__estado=True,
            )
            .select_related('insumo')
            .order_by(
                'insumo__nombre_insumo',
                'numero_lote',
            )
        )

        # Mostrar información clara en el selector.
        self.fields['lote'].label_from_instance = (
            lambda lote: (
                f'{lote.insumo.nombre_insumo} '
                f'| Lote: {lote.numero_lote} '
                f'| Stock: {lote.stock_actual}'
            )
        )

    def clean_codigo(self):

        codigo = (
            self.cleaned_data.get('codigo') or ''
        ).strip()

        if not codigo:

            raise forms.ValidationError(
                'Debe ingresar o escanear un código de barras.'
            )

        # Evitar códigos repetidos entre productos y lotes.
        existe = CodigoBarras.objects.filter(
            codigo__iexact=codigo
        ).exclude(
            pk=self.instance.pk
        ).exists()

        if existe:

            raise forms.ValidationError(
                'Este código de barras ya está registrado.'
            )

        return codigo


        lote = self.cleaned_data.get('lote')

        if lote is None:

            raise forms.ValidationError(
                'Debe seleccionar un lote.'
            )

        if not lote.insumo.estado:

            raise forms.ValidationError(
                'El producto está inactivo.'
            )

        if not lote.activo:

            raise forms.ValidationError(
                'El lote está inactivo.'
            )

        if lote.provisional:

            raise forms.ValidationError(
                'No se permiten lotes provisionales.'
            )

        if lote.stock_actual <= 0:

            raise forms.ValidationError(
                'El lote no tiene existencias disponibles.'
            )

        # Evitar asignar dos códigos activos al mismo lote.
        existe = CodigoBarras.objects.filter(
            lote=lote,
            activo=True
        ).exclude(
            pk=self.instance.pk
        ).exists()

        if existe:

            raise forms.ValidationError(
                'Este lote ya tiene un código de barras activo.'
            )

        return lote