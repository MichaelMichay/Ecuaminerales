"""Consultas y transiciones de producción; no generan nómina ni alteran inventario."""
from django.db import transaction
from django.db.models import Sum, Q, F
from django.utils import timezone
from .models import RegistroProduccion, HistorialProduccion


class ConflictoRegistro(Exception):
    """Otra sesión modificó el registro o ya no admite la acción."""


def fotografia(r):
    return {'fecha': r.fecha.isoformat(), 'turno': r.turno, 'lugar_id': r.lugar_id,
            'cantidad': r.cantidad, 'cantidad_validada': r.cantidad_validada,
            'estado': r.estado, 'operador_id': r.operador_id,
            'observaciones': r.observaciones, 'motivo_revision': r.motivo_revision,
            'revisado_por_id': r.revisado_por_id, 'version': r.version}


@transaction.atomic
def crear_registro(form, actor):
    registro = form.save(commit=False)
    registro.operador = actor
    registro.save()
    HistorialProduccion.objects.create(registro=registro, actor=actor, accion='CREACION', posterior=fotografia(registro))
    return registro


@transaction.atomic
def actualizar_registro(registro, actor, version, accion, cambios):
    """Actualización condicionada a la versión y estado; funciona también con SQLite."""
    if registro.version != version:
        raise ConflictoRegistro('Versión desactualizada. Recarga el registro.')
    anterior = fotografia(registro)
    actualizados = RegistroProduccion.objects.filter(
        pk=registro.pk, version=version, estado__in=['PENDIENTE', 'OBSERVADO']
    ).update(**cambios, version=F('version') + 1, actualizado_en=timezone.now())
    if actualizados != 1:
        raise ConflictoRegistro('El registro cambió o ya fue validado. Actualiza la página.')
    registro.refresh_from_db()
    HistorialProduccion.objects.create(registro=registro, actor=actor, accion=accion,
                                       anterior=anterior, posterior=fotografia(registro))
    return registro


def registros_vigentes():
    return RegistroProduccion.objects.exclude(estado='ANULADO').select_related('lugar', 'operador', 'revisado_por')


def resumen_produccion(registros):
    vigentes = registros.exclude(estado='ANULADO')
    totales = vigentes.aggregate(total=Sum('cantidad'), total_validado=Sum('cantidad_validada', filter=Q(estado='VALIDADO')))
    return {
        'total': totales['total'] or 0,
        'total_validado': totales['total_validado'] or 0,
        'por_origen': list(vigentes.order_by().values('lugar_id', 'lugar__nombre').annotate(
            total=Sum('cantidad'), validado=Sum('cantidad_validada', filter=Q(estado='VALIDADO'))
        ).order_by('lugar__nombre', 'lugar_id')),
    }


def filtrar_produccion(form):
    registros = RegistroProduccion.objects.select_related('lugar', 'operador', 'revisado_por')
    if not form.is_valid():
        return registros.none()
    datos = form.cleaned_data
    if not datos['incluir_anulados'] and datos['estado'] != 'ANULADO':
        registros = registros.exclude(estado='ANULADO')
    for campo, consulta in [('fecha_inicio', 'fecha__gte'), ('fecha_fin', 'fecha__lte'), ('lugar', 'lugar'), ('operador', 'operador'), ('turno', 'turno'), ('estado', 'estado')]:
        if datos[campo]:
            registros = registros.filter(**{consulta: datos[campo]})
    return registros
