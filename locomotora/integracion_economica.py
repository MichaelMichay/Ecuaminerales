"""Incorporación expresa de remuneraciones; no ejecuta pagos ni cierra meses."""
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from guardias.control_locomotora import UNIDADES_VAGON, es_vagon
from guardias.models import HistorialActividad, LiquidacionMensual, RegistroActividad, TipoActividad
from guardias.views import conflictos_asistencia
from .economia import FiltroEconomiaForm, estimar, filtro_consulta, actividad_unica
from .models import RegistroProduccion, TarifaVagon
from .tarifas import tarifa_en_fecha
from .permisos import acceso_revision, puede_administrar, rol_usuario, usuario_habilitado


class ErrorIncorporacion(Exception):
    pass


class IncorporacionForm(FiltroEconomiaForm):
    tarifa = forms.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))
    registros = forms.ModelMultipleChoiceField(queryset=RegistroProduccion.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['actividad'].required = True
        self.fields['registros'].queryset = RegistroProduccion.objects.filter(estado='VALIDADO', cantidad_validada__gt=0)

    def clean_registros(self):
        registros = self.cleaned_data['registros']
        if registros.count() > 100:
            raise forms.ValidationError('Seleccione hasta 100 registros por operación.')
        return list(registros.values_list('pk', flat=True))


def manuales_vagon(usuario_id, mes, anio):
    tipos = TipoActividad.objects.filter(UNIDADES_VAGON)
    return RegistroActividad.objects.filter(usuario_id=usuario_id, fecha__month=mes,
        fecha__year=anio, tipo_actividad__in=tipos, produccion_locomotora__isnull=True).exclude(estado='ANULADA')


def manuales_vagon_en_fecha(usuario_id, fecha):
    """Conserva el historial mensual; bloquea coincidencias del mismo día.

    No se filtra por lugar ni tarifa: una discrepancia en estos datos
    también requiere revisión. No crea ni modifica actividades.
    """
    return manuales_vagon(usuario_id, fecha.month, fecha.year).filter(fecha=fecha)


@transaction.atomic
def incorporar(actor, ids, mes, anio, actividad_id, tarifa_esperada):
    if not usuario_habilitado(actor) or not (puede_administrar(actor) or rol_usuario(actor) == 'Encargado'):
        raise PermissionDenied('No dispone de permiso económico.')
    if not ids or len(ids) > 100 or len(set(ids)) != len(ids) or not (1 <= mes <= 12 and 2000 <= anio <= 2100):
        raise ErrorIncorporacion('Selección o período inválido.')
    hoy = timezone.localdate()
    if (anio, mes) > (hoy.year, hoy.month):
        raise ErrorIncorporacion('No se permite reconocer producción futura.')
    actividad = TipoActividad.objects.select_for_update().filter(pk=actividad_id, activo=True).first()
    if not actividad or not es_vagon(actividad):
        raise ErrorIncorporacion('La tarifa cambió o no es válida. Consulte y confirme nuevamente.')
    # Política conservadora: ninguna incorporación si el período ya fue liquidado.
    if LiquidacionMensual.objects.filter(mes=mes, anio=anio).exists():
        raise ErrorIncorporacion('El período tiene liquidaciones generadas. Requiere revisión formal.')
    registros = list(RegistroProduccion.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    if len(registros) != len(ids):
        raise ErrorIncorporacion('Uno de los registros ya no está disponible.')
    vigencias = list(TarifaVagon.objects.filter(actividad=actividad).order_by('-desde'))
    total = Decimal('0.00')
    for r in registros:
        if (r.fecha.year, r.fecha.month) != (anio, mes) or r.fecha > hoy or r.estado != 'VALIDADO' or not r.cantidad_validada:
            raise ErrorIncorporacion(f'Registro #{r.pk}: no reúne las condiciones de incorporación.')
        if r.operador_id == actor.pk:
            raise ErrorIncorporacion('No se permite reconocer la remuneración propia.')
        if RegistroActividad.objects.filter(produccion_locomotora=r).exists():
            raise ErrorIncorporacion(f'Registro #{r.pk}: ya tiene una actividad vinculada. Actualice la consulta.')
        if manuales_vagon_en_fecha(r.operador_id, r.fecha).exists():
            raise ErrorIncorporacion(f'Registro #{r.pk}: existen actividades manuales por vagón para el trabajador en la misma fecha ({r.fecha:%d/%m/%Y}). Requiere conciliación.')
        if conflictos_asistencia([r.operador_id], r.fecha, actividad):
            raise ErrorIncorporacion(f'Registro #{r.pk}: existe una falta o actividad incompatible.')
        tarifa, origen_tarifa = tarifa_en_fecha(actividad, r.fecha, vigencias)
        if tarifa is None or tarifa != tarifa_esperada:
            raise ErrorIncorporacion(f'Registro #{r.pk}: la tarifa no coincide o no tiene vigencia. Consulte y confirme un lote de la misma tarifa.')
        cantidad = Decimal(r.cantidad_validada)
        valor = estimar(cantidad, tarifa)
        registro = RegistroActividad(usuario_id=r.operador_id, tipo_actividad=actividad,
            lugar_id=r.lugar_id, fecha=r.fecha, cantidad=cantidad, valor_unitario=tarifa,
            valor_total=valor, estado='CONFIRMADA', registrado_por=actor, confirmado_por=actor,
            fecha_confirmacion=timezone.now(), produccion_locomotora=r,
            observacion=f'Producción validada #{r.pk}. Reconocimiento económico autorizado.')
        registro.full_clean()
        registro.save(force_insert=True)
        HistorialActividad.objects.create(registro=registro, actor=actor, accion='INCORPORACION LOCOMOTORA',
            detalle=f'Producción #{r.pk}; cantidad: {cantidad}; tarifa aplicada: {tarifa}; origen: {origen_tarifa}; total: {valor}.')
        total += valor
    return len(registros), total


@acceso_revision
@require_http_methods(['GET', 'POST'])
def transferencia(request):
    hoy = timezone.localdate()
    if request.method == 'POST':
        form_post = IncorporacionForm(request.POST)
        if form_post.is_valid():
            d = form_post.cleaned_data
            try:
                cantidad, total = incorporar(request.user, d['registros'], d['mes'], d['anio'], d['actividad'].pk, d['tarifa'])
            except (ErrorIncorporacion, ValidationError) as error:
                messages.error(request, str(error))
            except DatabaseError:
                messages.error(request, 'No se confirmó la operación. Se revirtió la transacción. Consulte el historial antes de reintentar.')
            else:
                messages.success(request, f'{cantidad} actividades incorporadas por USD {total:.2f}. No se ejecutó ningún pago.')
            return redirect(f"{reverse('locomotora:transferencia')}?mes={d['mes']}&anio={d['anio']}&actividad={d['actividad'].pk}")
        messages.error(request, 'Selección inválida. Revise el período, la tarifa y los registros seleccionados.')
        form = FiltroEconomiaForm(request.POST)
    else:
        form = filtro_consulta(request.GET, hoy)
    contexto = {'form': form, 'filas': [], 'total_historico': Decimal('0.00'), 'total_pendiente': Decimal('0.00'), 'actividad_unica': actividad_unica(form)}
    if form.is_valid():
        mes, anio, actividad = (form.cleaned_data[k] for k in ('mes', 'anio', 'actividad'))
        bloqueado = (anio > 2100 or (anio, mes) > (hoy.year, hoy.month) or
                     LiquidacionMensual.objects.filter(mes=mes, anio=anio).exists())
        vigencias = list(TarifaVagon.objects.filter(actividad=actividad).order_by('-desde')) if actividad else []
        tarifas_lote = set()
        registros = RegistroProduccion.objects.filter(fecha__year=anio, fecha__month=mes, estado='VALIDADO').select_related('operador', 'lugar', 'actividad_economica').order_by('fecha', 'pk')
        for r in registros:
            vinculo = getattr(r, 'actividad_economica', None)
            tarifa, origen_tarifa = tarifa_en_fecha(actividad, r.fecha, vigencias)
            motivo = ''
            if vinculo:
                motivo = 'Incorporado' if vinculo.estado == 'CONFIRMADA' else 'Vínculo requiere revisión'
                if vinculo.estado == 'CONFIRMADA':
                    contexto['total_historico'] += vinculo.valor_total
            elif not r.cantidad_validada:
                motivo = 'Sin remuneración por cantidad cero'
            elif bloqueado:
                motivo = 'Período bloqueado'
            elif r.fecha > hoy or r.operador_id == request.user.pk:
                motivo = 'No elegible'
            elif manuales_vagon_en_fecha(r.operador_id, r.fecha).exists():
                motivo = 'Conciliar actividad manual de la misma fecha'
            elif tarifa is None:
                motivo = origen_tarifa
            elif conflictos_asistencia([r.operador_id], r.fecha, actividad):
                motivo = 'Actividad incompatible'
            importe = estimar(r.cantidad_validada, tarifa) if not motivo else None
            if importe is not None:
                contexto['total_pendiente'] += importe
                tarifas_lote.add(tarifa)
            contexto['filas'].append({'r': r, 'vinculo': vinculo, 'motivo': motivo, 'importe': importe, 'elegible': not motivo, 'tarifa': tarifa, 'origen_tarifa': origen_tarifa})
        # Cada formulario representa una sola tarifa y hasta 100 registros.
        # El servicio existente vuelve a comprobar la tarifa y la elegibilidad.
        lotes = []
        for valor in sorted(tarifas_lote):
            filas_tarifa = [f for f in contexto['filas'] if f['elegible'] and f['tarifa'] == valor]
            for inicio in range(0, len(filas_tarifa), 100):
                grupo = filas_tarifa[inicio:inicio + 100]
                lotes.append({'tarifa': valor, 'filas': grupo,
                              'total': sum((f['importe'] for f in grupo), Decimal('0.00'))})
        contexto.update(mes=mes, anio=anio, actividad=actividad,
                        tarifas_lote=sorted(tarifas_lote), bloqueado=bloqueado,
                        es_admin=puede_administrar(request.user), lotes=lotes,
                        otras_filas=[f for f in contexto['filas'] if not f['elegible']])
    return render(request, 'locomotora/transferencia.html', contexto)
