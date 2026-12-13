from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from inventario.models import LugarConsumo
from usuarios.models import Usuario


class TipoActividad(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, null=True)
    unidad = models.CharField(max_length=30, default='ACTIVIDAD')
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.nombre} - ${self.valor}'


class GrupoTrabajo(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    integrantes = models.ManyToManyField(Usuario, related_name='grupos_trabajo', blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class AsignacionGrupal(models.Model):
    fecha = models.DateField()
    tipo_actividad = models.ForeignKey(TipoActividad, on_delete=models.PROTECT)
    lugar = models.ForeignKey(LugarConsumo, on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    valor_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    observacion = models.TextField(blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.fecha}: {self.tipo_actividad} ({self.pk})'


class RegistroActividad(models.Model):
    ESTADOS = (
        ('PENDIENTE', 'Pendiente'),
        ('CONFIRMADA', 'Confirmada'),
        ('RECHAZADA', 'Rechazada'),
        ('IMPUGNADA', 'Impugnada'),
        ('ANULADA', 'Anulada'),
    )
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='registros_actividad')
    tipo_actividad = models.ForeignKey(TipoActividad, on_delete=models.PROTECT, related_name='registros')
    lugar = models.ForeignKey(LugarConsumo, on_delete=models.PROTECT, related_name='registros_actividad')
    fecha = models.DateField()
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    valor_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    valor_total = models.DecimalField(max_digits=10, decimal_places=2)
    estado = models.CharField(max_length=20, choices=ESTADOS, default='PENDIENTE')
    observacion = models.TextField(blank=True, null=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    asignacion = models.ForeignKey(AsignacionGrupal, on_delete=models.PROTECT, null=True, blank=True, related_name='registros')
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='actividades_registradas')
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='actividades_confirmadas')
    fecha_confirmacion = models.DateTimeField(null=True, blank=True)
# ==============================================
# INTEGRACIÓN CON PRODUCCIÓN DE LOCOMOTORA
# ==============================================
    produccion_locomotora = models.OneToOneField(
    'locomotora.RegistroProduccion',
    on_delete=models.PROTECT,
    null=True,
    blank=True,
    related_name='actividad_economica',
    editable=False,
    verbose_name='Producción de locomotora'
    )
    def __str__(self):
        return f'{self.usuario.get_full_name()} - {self.tipo_actividad.nombre} - {self.fecha}'


class LiquidacionMensual(models.Model):
    ESTADOS = (
        ('ABIERTA', 'Abierta'),
        ('ACEPTADA', 'Aceptada'),
        ('IMPUGNADA', 'Impugnada'),
        ('CERRADA', 'Cerrada'),
    )
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='liquidaciones')
    mes = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    anio = models.PositiveIntegerField()
    total_actividades = models.PositiveIntegerField(default=0)
    total_generado = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    estado = models.CharField(max_length=10, choices=ESTADOS, default='ABIERTA')
    observacion_impugnacion = models.TextField(blank=True, null=True)
    fecha_aceptacion = models.DateTimeField(null=True, blank=True)
    fecha_impugnacion = models.DateTimeField(null=True, blank=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    fecha_generacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('usuario', 'mes', 'anio')

    def __str__(self):
        return f'{self.usuario.get_full_name()} - {self.mes}/{self.anio}'


class RevisionQuincenal(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT)
    mes = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    anio = models.PositiveIntegerField()
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='revisiones_realizadas')
    observacion = models.TextField(blank=True)
    fecha_revision = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_revision']


class ReclamoActividad(models.Model):
    ESTADOS = [('ABIERTO', 'Abierto'), ('RESUELTO', 'Resuelto')]
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='reclamos_actividades')
    registro = models.ForeignKey(RegistroActividad, on_delete=models.PROTECT, null=True, blank=True, related_name='reclamos')
    mes = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    anio = models.PositiveIntegerField()
    motivo = models.TextField()
    estado = models.CharField(max_length=12, choices=ESTADOS, default='ABIERTO')
    respuesta = models.TextField(blank=True)
    creado_el = models.DateTimeField(auto_now_add=True)
    resuelto_el = models.DateTimeField(null=True, blank=True)
    resuelto_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='reclamos_resueltos')

    class Meta:
        ordering = ['-creado_el']


class HistorialActividad(models.Model):
    registro = models.ForeignKey(RegistroActividad, on_delete=models.PROTECT, related_name='historial')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accion = models.CharField(max_length=50)
    detalle = models.TextField()
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha']



class HistorialLiquidacion(models.Model):
    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.PROTECT,
        related_name='historial_liquidaciones_trabajador'
    )

    mes = models.PositiveIntegerField()
    anio = models.PositiveIntegerField()

    total_anterior = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    estado_anterior = models.CharField(
        max_length=15
    )

    observacion_trabajador = models.TextField(
        blank=True
    )

    motivo_reapertura = models.TextField()

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='historial_liquidaciones_actor'
    )

    fecha = models.DateTimeField(
        auto_now_add=True
    )
