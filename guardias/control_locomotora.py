"""Reglas compartidas para remuneración por producción; sin acceso a inventario."""
from django.db.models import Exists, OuterRef, Q

UNIDADES_VAGON = Q(unidad__iexact='VAGON') | Q(unidad__iexact='VAGÓN') | Q(unidad__iexact='VAGONES')


def es_vagon(actividad):
    return actividad.unidad.strip().casefold() in {'vagon', 'vagón', 'vagones'}


def actividad_manual_reservada(usuario, actividad, fecha):
    """Reservar la remuneración por vagón para la integración en estos operadores."""
    from locomotora.models import RegistroProduccion
    return es_vagon(actividad) and (
        getattr(getattr(usuario, 'rol', None), 'nombre_rol', None) == 'Locomotora'
        or RegistroProduccion.objects.filter(operador=usuario, fecha__year=fecha.year,
                                             fecha__month=fecha.month).exclude(estado='ANULADO').exists()
    )


def produccion_sin_conciliar(mes, anio):
    from locomotora.models import RegistroProduccion
    from .models import RegistroActividad
    vinculos = RegistroActividad.objects.filter(produccion_locomotora_id=OuterRef('pk'), estado='CONFIRMADA')
    registros = RegistroProduccion.objects.filter(fecha__year=anio, fecha__month=mes).annotate(conciliado=Exists(vinculos))
    return registros.filter(
        Q(estado__in=['PENDIENTE', 'OBSERVADO']) |
        Q(estado='VALIDADO', cantidad_validada__gt=0, conciliado=False)
    ).exists()
