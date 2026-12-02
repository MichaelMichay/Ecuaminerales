from django.db import models
from decimal import Decimal
from django.core.validators import MinValueValidator
from usuarios.models import Usuario
from django.utils import timezone

class CategoriaInsumo(models.Model):
    nombre_categoria = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.nombre_categoria


class Insumo(models.Model):

    TIPO_INSUMO = (
        ('DINAMITA', 'Dinamita'),
        ('FULMINANTE', 'Fulminante'),
        ('MECHA', 'Mecha'),
        ('NITRATO', 'Nitrato'),
        ('OTRO', 'Otro'),
    )

    nombre_insumo = models.CharField(max_length=150)

    tipo_insumo = models.CharField(
        max_length=20,
        choices=TIPO_INSUMO,
        default='OTRO'
    )

    descripcion = models.TextField(blank=True, null=True)
    stock = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal('0.00')
    )
    stock_minimo = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal('0.00')
    )
    costo_adquisicion = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal('0.00'),
    validators=[MinValueValidator(Decimal('0.00'))]
    )
    valor_referencial = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal('0.00'),
    validators=[MinValueValidator(Decimal('0.00'))]
    )
    unidad_medida = models.CharField(max_length=50)
    nivel_peligrosidad = models.CharField(max_length=100)
    categoria = models.ForeignKey(CategoriaInsumo, on_delete=models.CASCADE)
    numero_lote = models.CharField(max_length=20, blank=True, null=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    estado = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre_insumo



class LoteInsumo(models.Model):

    insumo = models.ForeignKey(
        Insumo,
        on_delete=models.PROTECT,
        related_name='lotes'
    )

    numero_lote = models.CharField(
        max_length=60
    )

    stock_inicial = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00')
    )

    stock_actual = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00')
    )

    fecha_registro = models.DateTimeField(
        auto_now_add=True
    )

    provisional = models.BooleanField(
        default=False
    )

    observacion = models.TextField(
        blank=True,
        default=''
    )

    activo = models.BooleanField(
        default=True
    )

    class Meta:
        ordering = ['-fecha_registro']

        constraints = [
            models.UniqueConstraint(
                fields=['insumo', 'numero_lote'],
                name='uq_lote_por_insumo'
            ),
            models.CheckConstraint(
                condition=models.Q(stock_actual__gte=0),
                name='ck_lote_stock_no_negativo'
            ),
            models.CheckConstraint(
                condition=models.Q(stock_inicial__gte=0),
                name='ck_lote_inicial_no_negativo'
            ),
        ]

    def __str__(self):
        return (
            f'{self.insumo.nombre_insumo} - '
            f'Lote {self.numero_lote}'
        )


class CodigoBarras(models.Model):

    lote = models.ForeignKey(
        LoteInsumo,
        on_delete=models.PROTECT,
        related_name='codigos_barras'
    )

    codigo = models.CharField(
        max_length=150,
        unique=True
    )

    activo = models.BooleanField(
        default=True
    )

    fecha_registro = models.DateTimeField(
        auto_now_add=True
    )

    # Restricción de seguridad.
    # Un lote solo puede tener un código activo.
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['lote'],
                condition=models.Q(activo=True),
                name='inv_codigo_activo_unico_lote'
            ),
        ]

    def __str__(self):
        return self.codigo

class LugarConsumo(models.Model):
    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True, null=True)
    estado = models.BooleanField(default=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nombre
   

class MovimientoInventario(models.Model):

    TIPO_MOVIMIENTO = (
        ('ENTRADA', 'ENTRADA'),
        ('SALIDA', 'SALIDA'),
    )

    tipo_movimiento = models.CharField(
        max_length=20,
        choices=TIPO_MOVIMIENTO
    )

    cantidad = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    stock_anterior = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )

    stock_actual = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )

    observacion = models.TextField(
        blank=True,
        null=True
    )

    fecha_movimiento = models.DateTimeField(
        default=timezone.now
    )

    # ====================================
    # PRODUCTO Y RESPONSABLE
    # ====================================

    insumo = models.ForeignKey(
        Insumo,
        on_delete=models.CASCADE
    )

    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.CASCADE
    )

    # ====================================
    # DESPACHO TRADICIONAL
    # ====================================

    despacho = models.ForeignKey(
        'despachos.Despacho',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='movimientos_inventario'
    )

    # ====================================
    # DESPACHO RÁPIDO
    # ====================================

    despacho_rapido = models.ForeignKey(
        'despacho_rapido.DespachoRapido',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='movimientos_inventario'
    )

    # ====================================
    # LOTE DEL PRODUCTO
    # ====================================

    lote = models.ForeignKey(
        'LoteInsumo',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='movimientos_inventario'
    )

    def __str__(self):

        return (
            f'{self.tipo_movimiento} - '
            f'{self.insumo.nombre_insumo}'
        )
    TIPO_MOVIMIENTO = (
        ('ENTRADA', 'ENTRADA'),
        ('SALIDA', 'SALIDA'),
    )

    tipo_movimiento = models.CharField(max_length=20, choices=TIPO_MOVIMIENTO)
    cantidad = models.DecimalField(max_digits=12, decimal_places=2)
    stock_anterior = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    stock_actual = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    observacion = models.TextField(blank=True, null=True)
    fecha_movimiento = models.DateTimeField(default=timezone.now)

    insumo = models.ForeignKey(Insumo, on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)

    # NUEVO CAMPO
    despacho = models.ForeignKey(
        'despachos.Despacho',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='movimientos_inventario'
    )
    lote = models.ForeignKey(
    'LoteInsumo',
    on_delete=models.PROTECT,
    null=True,
    blank=True,
    related_name='movimientos_inventario'
   )

    def __str__(self):
        return f"{self.tipo_movimiento} - {self.insumo.nombre_insumo}"