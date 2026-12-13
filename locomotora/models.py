"""Producción de locomotora vinculada al catálogo de lugares existente."""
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
