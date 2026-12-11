"""Consultas de solo lectura para reportes administrativos de órdenes."""
from collections import defaultdict

from django import forms
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from despachos.models import OrdenTiro, Despacho, DetalleDespacho
from polvorin.models import EntregaPolvorin


class FiltrosOrdenes(forms.Form):
    """Valida las fechas, el estado y los criterios combinables de búsqueda."""

    tipo_fecha = forms.ChoiceField(label='Filtrar por fecha de', choices=[
        ('orden', 'Orden'), ('despacho', 'Despacho'), ('entrega', 'Entrega'),
    ], initial='orden')
    fecha_inicio = forms.DateField(label='Desde', required=False,
        input_formats=['%Y-%m-%d'], widget=forms.DateInput(attrs={'type': 'date'}))
    fecha_fin = forms.DateField(label='Hasta', required=False,
        input_formats=['%Y-%m-%d'], widget=forms.DateInput(attrs={'type': 'date'}))
    barrenador = forms.CharField(label='Barrenador', required=False, max_length=100)
    lugar = forms.CharField(label='Lugar registrado', required=False, max_length=100)
    codigo = forms.CharField(label='Código', required=False, max_length=40)
    estado = forms.ChoiceField(label='Estado', required=False)

    def __init__(self, *args, **kwargs):
        """Usa los estados del modelo, incluidos los que existan históricamente."""
        super().__init__(*args, **kwargs)
        opciones = dict(OrdenTiro._meta.get_field('estado').flatchoices)
        for estado in OrdenTiro.objects.order_by().values_list('estado', flat=True).distinct():
            if estado:
                opciones.setdefault(estado, estado)
        self.fields['estado'].choices = [('', 'Todos'), *opciones.items()]

    def clean(self):
        """Impide que el intervalo de fechas esté invertido."""
        datos = super().clean()
        inicio, fin = datos.get('fecha_inicio'), datos.get('fecha_fin')
        if inicio and fin and inicio > fin:
            self.add_error('fecha_fin', 'La fecha final debe ser igual o posterior a la inicial.')
        return datos


def _rango(qs, campo, inicio, fin):
    """Aplica límites inclusivos a un campo DateTime en la zona horaria de Django."""
    if inicio:
        qs = qs.filter(**{f'{campo}__date__gte': inicio})
    if fin:
        qs = qs.filter(**{f'{campo}__date__lte': fin})
    return qs


def consultar_ordenes(datos):
    """Combina filtros sin duplicar órdenes por relaciones con otros registros."""
    qs = OrdenTiro.objects.select_related('perforista', 'lugar').order_by('-fecha_orden', '-pk')
    inicio, fin = datos.get('fecha_inicio'), datos.get('fecha_fin')
    if datos['tipo_fecha'] == 'orden':
        qs = _rango(qs, 'fecha_orden', inicio, fin)
    elif inicio or fin:
        if datos['tipo_fecha'] == 'despacho':
            relacionados = _rango(Despacho.objects.filter(orden_tiro_id=OuterRef('pk')),
                                  'fecha_despacho', inicio, fin)
        else:
            relacionados = _rango(EntregaPolvorin.objects.filter(despacho__orden_tiro_id=OuterRef('pk')),
                                  'fecha_entrega', inicio, fin)
        qs = qs.filter(Exists(relacionados))
    for palabra in datos.get('barrenador', '').split():
        qs = qs.filter(Q(perforista__first_name__icontains=palabra) |
                       Q(perforista__last_name__icontains=palabra) |
                       Q(perforista__username__icontains=palabra))
    if datos.get('codigo'):
        qs = qs.filter(codigo_orden__icontains=datos['codigo'])
    if datos.get('lugar'):
        qs = qs.filter(lugar__nombre__icontains=datos['lugar'])
    if datos.get('estado'):
        qs = qs.filter(estado=datos['estado'])
    return qs


def nombre_completo(usuario):
    """Devuelve nombres y apellidos, o el usuario registrado como alternativa."""
    return (usuario.get_full_name() or usuario.get_username()) if usuario else 'No registrado'


def fecha_texto(fecha):
    """Presenta las fechas en hora local y no inventa fechas faltantes."""
    if fecha is None:
        return 'No registrada'
    if timezone.is_aware(fecha):
        fecha = timezone.localtime(fecha)
    return fecha.strftime('%d/%m/%Y %H:%M')


def clasificacion_historica(insumo):
    """Presenta la clasificación almacenada; no deduce cantidades ni sustituye productos."""
    claves = {'DINAMITA': 'D', 'FULMINANTE': 'F', 'MECHA': 'M', 'NITRATO': 'N'}
    return claves.get(str(insumo.tipo_insumo).upper(), '—')


def preparar_registros(ordenes):
    """Recupera metadatos históricos en bloque; no altera ni autoriza entregas."""
    ordenes = list(ordenes)
    ids = [o.pk for o in ordenes]
    despachos = list(Despacho.objects.filter(orden_tiro_id__in=ids)
                     .select_related('bodeguero').order_by('fecha_despacho', 'pk'))
    por_orden = defaultdict(list)
    for despacho in despachos:
        por_orden[despacho.orden_tiro_id].append(despacho)
    entregas = defaultdict(list)
    for entrega in EntregaPolvorin.objects.filter(despacho_id__in=[d.pk for d in despachos]).order_by('fecha_entrega', 'pk'):
        entregas[entrega.despacho_id].append(entrega)
    # Los detalles de despachos existentes se presentan como datos históricos.
    # No se usan MaterialOrden ni cantidades solicitadas para simular una entrega.
    detalles = defaultdict(list)
    for detalle in DetalleDespacho.objects.filter(despacho_id__in=[d.pk for d in despachos]).select_related('insumo').order_by('pk'):
        detalles[detalle.despacho_id].append({
            'tipo': clasificacion_historica(detalle.insumo),
            'producto': detalle.insumo.nombre_insumo,
            'cantidad': str(detalle.cantidad),
            'unidad': detalle.insumo.unidad_medida,
        })
    resultados = []
    for orden in ordenes:
        relacionados = por_orden[orden.pk]
        registros = []
        for despacho in relacionados:
            registros.append({
                'id': despacho.pk,
                'fecha': fecha_texto(despacho.fecha_despacho),
                'estado': despacho.estado,
                'responsable': nombre_completo(despacho.bodeguero),
                'entregas': [fecha_texto(e.fecha_entrega) for e in entregas[despacho.pk]],
                'detalles': detalles[despacho.pk],
            })
        resultados.append({
            'id': orden.pk, 'codigo': orden.codigo_orden,
            'fecha': fecha_texto(orden.fecha_orden), 'estado': orden.estado,
            'barrenador': nombre_completo(orden.perforista),
            'lugar': orden.lugar.nombre if orden.lugar else 'No registrado',
            'despachos': registros,
        })
    return resultados
