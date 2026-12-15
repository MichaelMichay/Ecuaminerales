"""Producción de locomotora vinculada al catálogo de lugares existente."""
from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


def fecha_actual():
    ahora = timezone.now()
    return (timezone.localtime(ahora) if timezone.is_aware(ahora) else ahora).date()


class LugarHabilitado(models.Model):
    """Configuración local, no un segundo catálogo de nombres de lugares."""
    class Tipo(models.TextChoices):
        BUZON = 'BUZON', 'Buzón'
        FRENTE = 'FRENTE', 'Frente'
        OTRO = 'OTRO', 'Otro'

    lugar = models.OneToOneField('inventario.LugarConsumo', on_delete=models.PROTECT,
                                related_name='configuracion_locomotora')
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return str(self.lugar)


class RegistroProduccion(models.Model):
    class Turno(models.TextChoices):
        DIA = 'DIA', 'Día'
        NOCHE = 'NOCHE', 'Noche'

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        OBSERVADO = 'OBSERVADO', 'Observado'
        VALIDADO = 'VALIDADO', 'Validado'
        ANULADO = 'ANULADO', 'Anulado'

    fecha = models.DateField(default=fecha_actual, db_index=True)
    turno = models.CharField(max_length=10, choices=Turno.choices, blank=True)
    lugar = models.ForeignKey('inventario.LugarConsumo', on_delete=models.PROTECT,
                              related_name='registros_produccion_locomotora')
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    cantidad_validada = models.PositiveIntegerField(null=True, blank=True, editable=False)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                 related_name='registros_locomotora')
    observaciones = models.TextField(blank=True, max_length=1000)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     null=True, blank=True, related_name='producciones_revisadas')
    revisado_en = models.DateTimeField(null=True, blank=True)
    motivo_revision = models.TextField(blank=True, max_length=1000)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    version = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        ordering = ['-fecha', '-creado_en', '-pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(cantidad__gt=0), name='loc_cantidad_positiva'),
            models.CheckConstraint(condition=(
                models.Q(estado='VALIDADO', cantidad_validada__isnull=False,
                         revisado_por__isnull=False, revisado_en__isnull=False) |
                (~models.Q(estado='VALIDADO') & models.Q(cantidad_validada__isnull=True))
            ), name='loc_validacion_coherente'),
        ]
        indexes = [models.Index(fields=['operador', 'fecha'], name='loc_operador_fecha_idx'),
                   models.Index(fields=['lugar', 'fecha'], name='loc_lugar_fecha_idx')]

    @property
    def editable(self):
        return self.estado in (self.Estado.PENDIENTE, self.Estado.OBSERVADO)

    def __str__(self):
        return f'{self.fecha} - {self.lugar} - {self.cantidad} vagones'


class HistorialProduccion(models.Model):
    """Bitácora de cambios, incluidas cantidades anteriores y responsable."""
    registro = models.ForeignKey(RegistroProduccion, on_delete=models.PROTECT, related_name='historial')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accion = models.CharField(max_length=30)
    anterior = models.JSONField(default=dict)
    posterior = models.JSONField(default=dict)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha', '-pk']


class TarifaVagon(models.Model):
    """Vigencia por fecha de producción; las filas son de solo adición en la aplicación."""
    actividad = models.ForeignKey('guardias.TipoActividad', on_delete=models.PROTECT,
                                  related_name='tarifas_locomotora')
    desde = models.DateField()
    valor = models.DecimalField(max_digits=10, decimal_places=2,
                               validators=[MinValueValidator(Decimal('0.01'))])
    motivo = models.CharField(max_length=1000)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['actividad_id', '-desde']
        constraints = [
            models.UniqueConstraint(fields=['actividad', 'desde'], name='loc_tarifa_fecha_unica'),
            models.CheckConstraint(condition=models.Q(valor__gt=0), name='loc_tarifa_positiva'),
        ]


class MedicionPeso(models.Model):
    """Mediciones documentadas, de solo adición; no alteran remuneraciones."""
    class Tipo(models.TextChoices):
        REAL = 'REAL', 'Peso real'
        ESTIMADO = 'ESTIMADO', 'Peso estimado'

    produccion = models.ForeignKey(RegistroProduccion, on_delete=models.PROTECT,
                                    related_name='mediciones_peso')
    revision = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    version_produccion = models.PositiveIntegerField()
    vagones = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    toneladas = models.DecimalField(max_digits=15, decimal_places=3,
                                    validators=[MinValueValidator(Decimal('0.001'))])
    factor = models.DecimalField(max_digits=9, decimal_places=4, null=True, blank=True,
                                 validators=[MinValueValidator(Decimal('0.0001'))])
    documento = models.CharField(max_length=250)
    motivo = models.CharField(max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                              related_name='mediciones_peso_registradas')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-revision']
        constraints = [
            models.UniqueConstraint(fields=['produccion', 'revision'], name='loc_peso_revision_unica'),
            models.CheckConstraint(condition=models.Q(revision__gt=0, vagones__gt=0, toneladas__gt=0), name='loc_peso_positivo'),
            models.CheckConstraint(condition=(models.Q(tipo='REAL', factor__isnull=True) |
                models.Q(tipo='ESTIMADO', factor__isnull=False, factor__gt=0)), name='loc_peso_tipo_coherente'),
        ]


class ChecklistLocomotora(models.Model):
    """Registro documental de inspección; la recepción no equivale a aptitud técnica."""
    token = models.UUIDField(unique=True, editable=False)
    unidad = models.CharField(max_length=80)
    modelo = models.CharField(max_length=100)
    kilometraje = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      validators=[MinValueValidator(Decimal('0'))])
    fecha = models.DateField(default=fecha_actual, db_index=True)
    turno = models.CharField(max_length=10, choices=RegistroProduccion.Turno.choices)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                 related_name='checklists_locomotora')
    # Copia de los nombres y respuestas de la versión de formulario utilizada.
    respuestas = models.JSONField(default=list)
    version_formato = models.PositiveSmallIntegerField(default=1, editable=False)
    observaciones = models.TextField(blank=True, max_length=2000)
    creado_en = models.DateTimeField(auto_now_add=True)
    recibido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     null=True, blank=True, related_name='checklists_recibidos')
    recibido_en = models.DateTimeField(null=True, blank=True)
    nota_recepcion = models.TextField(blank=True, max_length=2000)

    class Meta:
        ordering = ['-fecha', '-creado_en', '-pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(kilometraje__isnull=True) | models.Q(kilometraje__gte=0),
                                   name='loc_check_km_valido'),
            models.CheckConstraint(condition=(models.Q(recibido_por__isnull=True, recibido_en__isnull=True, nota_recepcion='') |
                (models.Q(recibido_por__isnull=False, recibido_en__isnull=False) & ~models.Q(nota_recepcion=''))),
                name='loc_check_recepcion_coherente'),
            models.CheckConstraint(condition=~models.Q(operador=models.F('recibido_por')), name='loc_check_recepcion_distinta'),
        ]

    def __str__(self):
        return f'{self.unidad} - {self.fecha} - {self.operador}'
