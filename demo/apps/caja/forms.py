"""
Formularios de la aplicación caja.
"""
from decimal import Decimal
from django import forms
from .models import AperturaCaja, Egreso, CategoriaEgreso


class AperturaCajaForm(forms.ModelForm):
    """Formulario para abrir caja."""

    caja_menor_inicial = forms.DecimalField(
        label='Agregar a caja menor',
        required=False,
        min_value=Decimal('0'),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            'class': 'form-control', 'step': '1', 'min': '0',
            'placeholder': '0',
        }),
        help_text='Dinero que se suma al fondo de caja menor. '
                  'No cuenta como venta del día.',
    )

    class Meta:
        model = AperturaCaja
        fields = []


class EgresoForm(forms.ModelForm):
    """Formulario para registrar egresos."""

    class Meta:
        model = Egreso
        fields = ['categoria', 'metodo_pago', 'valor', 'motivo',
                  'descripcion', 'soporte', 'desde_caja_menor']
        widgets = {
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'metodo_pago': forms.Select(attrs={'class': 'form-select'}),
            'valor': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '1', 'min': '1'
            }),
            'motivo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej: Compra de hielo'
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 3,
                'placeholder': 'Descripción del egreso...'
            }),
            'desde_caja_menor': forms.CheckboxInput(
                attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, con_caja_menor=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['categoria'].required = False
        self.fields['categoria'].empty_label = 'Seleccionar categoría'
        if con_caja_menor:
            self.fields['desde_caja_menor'].label = 'Pagar desde caja menor'
            self.fields['desde_caja_menor'].help_text = (
                'El dinero sale del fondo de caja menor y no afecta las '
                'ventas ni el dinero esperado de la caja del día.'
            )
        else:
            self.fields.pop('desde_caja_menor', None)

    def clean_valor(self):
        valor = self.cleaned_data['valor']
        if valor <= 0:
            raise forms.ValidationError('El valor debe ser mayor a cero.')
        return valor

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('desde_caja_menor'):
            from .models import MovimientoCajaMenor
            saldo = MovimientoCajaMenor.saldo_actual()
            # Al editar, el valor del movimiento actual se libera para
            # poder reemplazarlo por el nuevo.
            if self.instance.pk:
                movimiento = getattr(
                    self.instance, 'movimiento_caja_menor', None)
                if movimiento:
                    saldo += movimiento.valor
            if cleaned.get('valor', 0) > saldo:
                self.add_error(
                    'desde_caja_menor',
                    f'La caja menor solo tiene ${saldo:0f} disponibles.')
        return cleaned
