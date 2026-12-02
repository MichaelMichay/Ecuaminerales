import uuid

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    MinValueValidator,
    MaxValueValidator,
)
from django.db import models
from django.utils import timezone


# ============================================
# GENERAR CÓDIGO ÚNICO
# ============================================

def generar_codigo_despacho_rapido():

    codigo = uuid.uuid4().hex[:12].upper()

    return f'DR-{codigo}'


# ============================================
# CONFIGURACIÓN ECONÓMICA
# ============================================

class ConfiguracionDespachoRapido(models.Model):

    clave = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False
    )

    iva_porcentaje = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[
            MinValueValidator(Decimal('0.00')),
            MaxValueValidator(Decimal('100.00'))
        ]
    )

    actualizado_en = models.DateTimeField(
        auto_now=True
    )

    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='configuraciones_despacho_rapido'
    )

    class Meta:

        verbose_name = 'Configuración de despacho rápido'
        verbose_name_plural = 'Configuración de despacho rápido'

        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(iva_porcentaje__gte=0) &
                    models.Q(iva_porcentaje__lte=100)
                ),
                name='ck_dr_config_iva_valido'
            )
        ]

    def save(self, *args, **kwargs):

        # Mantener una única configuración activa.
        self.clave = 1

        self.full_clean()

        return super().save(*args, **kwargs)

    def __str__(self):

        return f'IVA configurado: {self.iva_porcentaje}%'


# ============================================
# ENCABEZADO DEL DESPACHO RÁPIDO
# ============================================

class DespachoRapido(models.Model):

    ESTADOS = (
        ('CONFIRMADO', 'Confirmado'),
        ('ANULADO', 'Anulado'),
    )

    codigo = models.CharField(
        max_length=20,
        unique=True,
        editable=False,
        default=generar_codigo_despacho_rapido
    )
    
    # Identificador único de la solicitud.
    # Evita procesar dos veces una misma confirmación.
    clave_idempotencia = models.UUIDField(
        unique=True,
        null=True,
        blank=True,
        editable=False,
    )

    # Huella del contenido de la solicitud.
    # Permitirá comprobar que un reintento
    # corresponde al mismo despacho.
    huella_solicitud = models.CharField(
        max_length=64,
        blank=True,
        default="",
        editable=False,
    )


    fecha_despacho = models.DateTimeField(
        default=timezone.now
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default='CONFIRMADO'
    )

    # Usuario responsable de entregar.
    bodeguero = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='despachos_rapidos_realizados'
    )

    # Destinatario opcional.
# El control principal se realiza mediante el lugar de consumo.
    destinatario = models.CharField(
    max_length=150,
    blank=True,
    default=''
)

    # Relación opcional con un usuario registrado.
    destinatario_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='despachos_rapidos_recibidos'
    )

    identificacion_destinatario = models.CharField(
        max_length=20,
        blank=True
    )

    direccion = models.CharField(
        max_length=200,
        blank=True
    )

    provincia = models.CharField(
        max_length=100,
        blank=True
    )

    telefono = models.CharField(
        max_length=20,
        blank=True
    )

    correo = models.EmailField(
        blank=True
    )

    # Lugar donde se utilizarán los materiales.
    lugar = models.ForeignKey(
        'inventario.LugarConsumo',
        on_delete=models.PROTECT,
        related_name='despachos_rapidos'
    )

    observacion = models.TextField(
        blank=True
    )

    # IVA aplicado al momento del despacho.
    iva_porcentaje = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00')
    )

    # Totales históricos.
    subtotal_costo = models.DecimalField(
        max_digits=24,
        decimal_places=2,
        default=Decimal('0.00')
    )

    subtotal_referencial = models.DecimalField(
        max_digits=24,
        decimal_places=2,
        default=Decimal('0.00')
    )

    iva_valor = models.DecimalField(
        max_digits=24,
        decimal_places=2,
        default=Decimal('0.00')
    )

    total_referencial = models.DecimalField(
        max_digits=24,
        decimal_places=2,
        default=Decimal('0.00')
    )

    class Meta:

        ordering = ['-fecha_despacho', '-id']

        verbose_name = 'Despacho rápido'
        verbose_name_plural = 'Despachos rápidos'

    def __str__(self):

        return self.codigo


# ============================================
# DETALLE DEL DESPACHO RÁPIDO
# ============================================

class DetalleDespachoRapido(models.Model):

    despacho = models.ForeignKey(
        DespachoRapido,
        on_delete=models.PROTECT,
        related_name='detalles'
    )

    insumo = models.ForeignKey(
        'inventario.Insumo',
        on_delete=models.PROTECT,
        related_name='detalles_despacho_rapido'
    )

    lote = models.ForeignKey(
        'inventario.LoteInsumo',
        on_delete=models.PROTECT,
        related_name='detalles_despacho_rapido'
    )

    cantidad = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    # Copia del costo al momento de la entrega.
    costo_unitario = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    # Copia del valor referencial.
    valor_referencial_unitario = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    subtotal_costo = models.DecimalField(
        max_digits=24,
        decimal_places=2
    )

    subtotal_referencial = models.DecimalField(
        max_digits=24,
        decimal_places=2
    )

    class Meta:

        ordering = ['id']

        verbose_name = 'Detalle de despacho rápido'
        verbose_name_plural = 'Detalles de despacho rápido'

        constraints = [

            models.UniqueConstraint(
                fields=['despacho', 'lote'],
                name='uq_dr_detalle_lote'
            ),

            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0),
                name='ck_dr_cantidad_positiva'
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(costo_unitario__gte=0) &
                    models.Q(valor_referencial_unitario__gte=0)
                ),
                name='ck_dr_precios_no_negativos'
            ),
        ]

    def clean(self):

        super().clean()

        # Comprobar que el lote pertenece al producto.
        if self.lote_id and self.insumo_id:

            if self.lote.insumo_id != self.insumo_id:

                raise ValidationError({
                    'lote': (
                        'El lote seleccionado no pertenece '
                        'al producto indicado.'
                    )
                })

    def __str__(self):

        return (
            f'{self.despacho.codigo} - '
            f'{self.insumo.nombre_insumo} - '
            f'{self.cantidad}'
        )