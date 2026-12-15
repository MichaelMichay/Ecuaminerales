"""Control de pesos de producción ya validada. Sin efectos económicos."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import DatabaseError, transaction
from django.db.models import OuterRef, Subquery
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .models import MedicionPeso, RegistroProduccion
from .permisos import acceso_revision, puede_administrar, rol_usuario, usuario_habilitado


class FiltroPesoForm(forms.Form):
    inicio = forms.DateField(label='Desde', widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date','class':'form-control'}))
    fin = forms.DateField(label='Hasta', widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date','class':'form-control'}))

    def clean(self):
        d = super().clean()
        a, b = d.get('inicio'), d.get('fin')
        if a and b and (a > b or b-a > timedelta(days=365)):
            raise forms.ValidationError('Seleccione un período de hasta 366 días, en orden cronológico.')
        return d


class PesoForm(forms.Form):
    tipo = forms.ChoiceField(choices=MedicionPeso.Tipo.choices, widget=forms.Select(attrs={'class':'form-select'}))
    toneladas = forms.DecimalField(label='Toneladas pesadas (solo REAL)', required=False, max_digits=15, decimal_places=3, min_value=Decimal('0.001'),widget=forms.NumberInput(attrs={'class':'form-control','step':'0.001'}))
    factor = forms.DecimalField(label='Toneladas/vagón (solo ESTIMADO)', required=False, max_digits=9, decimal_places=4,min_value=Decimal('0.0001'),widget=forms.NumberInput(attrs={'class':'form-control','step':'0.0001'}))
    documento = forms.CharField(label='Referencia de pesaje o factor autorizado',max_length=250,widget=forms.TextInput(attrs={'class':'form-control'}))
    motivo = forms.CharField(label='Motivo / observaciones de la medición',max_length=1000,widget=forms.Textarea(attrs={'class':'form-control','rows':3}))
    version = forms.IntegerField(min_value=0,widget=forms.HiddenInput)
    ultima_revision = forms.IntegerField(min_value=0,widget=forms.HiddenInput)

    def clean(self):
        d = super().clean()
        if d.get('tipo') == 'REAL' and (d.get('toneladas') is None or d.get('factor') is not None):
            raise forms.ValidationError('Para peso real ingrese únicamente las toneladas pesadas.')
        if d.get('tipo') == 'ESTIMADO' and (d.get('factor') is None or d.get('toneladas') is not None):
            raise forms.ValidationError('Para peso estimado ingrese únicamente el factor documentado.')
        return d


@transaction.atomic
def registrar_peso(actor, pk, **datos):
    if not actor.is_authenticated or not usuario_habilitado(actor) or not (puede_administrar(actor) or rol_usuario(actor)=='Encargado'):
        raise PermissionDenied('No dispone de permisos de revisión.')
    p = RegistroProduccion.objects.select_for_update().get(pk=pk)
    if p.estado != 'VALIDADO' or not p.cantidad_validada or p.fecha > timezone.localdate() or p.operador_id == actor.pk:
        raise ValidationError('Solo se admite producción validada, positiva, no futura y de otro operador.')
    anterior = p.mediciones_peso.first()
    revision = anterior.revision if anterior else 0
    if p.version != datos['version'] or revision != datos['ultima_revision']:
        raise ValidationError('La producción o el peso cambió. Vuelva a consultar.')
    # Validación también para uso directo del servicio, no solo de la vista.
    f = PesoForm(datos)
    if not f.is_valid():
        raise ValidationError(f.errors.as_text())
    d = f.cleaned_data
    toneladas = d['toneladas'] if d['tipo']=='REAL' else (Decimal(p.cantidad_validada)*d['factor']).quantize(Decimal('0.001'),rounding=ROUND_HALF_UP)
    m = MedicionPeso(produccion=p,revision=revision+1,version_produccion=p.version,vagones=p.cantidad_validada,tipo=d['tipo'],toneladas=toneladas,factor=d['factor'],documento=d['documento'],motivo=d['motivo'],actor=actor)
    m.full_clean()
    m.save(force_insert=True)
    return m


def vigente(p, m):
    return bool(m and p.estado=='VALIDADO' and m.version_produccion==p.version and m.vagones==p.cantidad_validada)


def obtener_filas(form):
    if not form.is_valid():
        return [], {'real':Decimal('0'),'estimado':Decimal('0'),'sin_peso':0,'desactualizados':0,'vagones':0}
    ultima = MedicionPeso.objects.filter(produccion_id=OuterRef('pk')).order_by('-revision').values('pk')[:1]
    registros = list(RegistroProduccion.objects.filter(estado='VALIDADO', fecha__range=(form.cleaned_data['inicio'],form.cleaned_data['fin'])).select_related('operador','lugar').annotate(ultima_medicion=Subquery(ultima)).order_by('-fecha','-pk'))
    pesos = MedicionPeso.objects.in_bulk([p.ultima_medicion for p in registros if p.ultima_medicion])
    total = {'real':Decimal('0'),'estimado':Decimal('0'),'sin_peso':0,'desactualizados':0,'vagones':0}
    filas=[]
    for p in registros:
        m=pesos.get(p.ultima_medicion)
        actual=vigente(p,m)
        estado=m.tipo if actual else ('DESACTUALIZADO' if m else 'SIN PESO')
        total['vagones'] += p.cantidad_validada or 0
        if actual:
            total['real' if m.tipo=='REAL' else 'estimado']+=m.toneladas
        else:
            total['sin_peso']+=1
            total['desactualizados']+=int(bool(m))
        filas.append({'p':p,'m':m,'vigente':actual,'estado':estado,'toneladas':m.toneladas if actual else None})
    return filas,total


def filtro(request):
    hoy=timezone.localdate()
    return FiltroPesoForm(request.GET or {'inicio':hoy.replace(day=1).isoformat(),'fin':hoy.isoformat()})


@acceso_revision
@require_GET
def pesos(request):
    form=filtro(request)
    filas,total=obtener_filas(form)
    query=request.GET.copy()
    query.pop('page',None)
    if form.is_valid():
        for k in ('inicio','fin'):
            query[k]=form.cleaned_data[k].isoformat()
    return render(request,'locomotora/pesos.html',{'form':form,'pagina':Paginator(filas,50).get_page(request.GET.get('page')),'total':total,'query':query.urlencode()})


@acceso_revision
@require_http_methods(['GET','POST'])
def peso_detalle(request,pk):
    p=get_object_or_404(RegistroProduccion.objects.select_related('operador','lugar'),pk=pk)
    anterior=p.mediciones_peso.first()
    form=PesoForm(request.POST if request.method=='POST' else None,initial={'version':p.version,'ultima_revision':anterior.revision if anterior else 0})
    if request.method=='POST' and form.is_valid():
        try:
            registrar_peso(request.user,p.pk,**form.cleaned_data)
        except ValidationError as error:
            form.add_error(None,error)
        except DatabaseError:
            form.add_error(None,'No se confirmó el cambio. Revise el historial antes de reintentar.')
        else:
            messages.success(request,'Peso registrado. No se modificó la remuneración.')
            return redirect('locomotora:peso_detalle',pk=p.pk)
    return render(request,'locomotora/peso_detalle.html',{'p':p,'form':form,'historial':p.mediciones_peso.select_related('actor'),'vigente':vigente(p,anterior),'bloqueado':p.estado!='VALIDADO' or not p.cantidad_validada or p.fecha>timezone.localdate() or p.operador_id==request.user.pk})


@acceso_revision
@require_GET
def pesos_excel(request):
    from openpyxl import Workbook
    from .exportacion import preparar_hoja, texto_excel, nombre_operador
    form=filtro(request)
    if not form.is_valid():
        return HttpResponseBadRequest('Filtros inválidos.')
    filas,total=obtener_filas(form)
    wb=Workbook(); ws=wb.active; ws.title='Pesos'
    preparar_hoja(ws,['ID producción','Fecha','Operador','Lugar','Vagones validados','Estado peso','Toneladas vigentes','Factor vigente','Documento vigente','Revisión última'],{'A':16,'B':18,'C':28,'D':25,'E':22,'F':22,'G':22,'H':20,'I':45,'J':18})
    for f in filas:
        p,m=f['p'],f['m']
        ws.append([p.pk,p.fecha,texto_excel(nombre_operador(p.operador)),texto_excel(p.lugar.nombre),p.cantidad_validada,f['estado'],f['toneladas'],m.factor if f['vigente'] else None,texto_excel(m.documento) if f['vigente'] else None,m.revision if m else None])
        ws.cell(ws.max_row,2).number_format='dd/mm/yyyy'
        ws.cell(ws.max_row,7).number_format='0.000'
        ws.cell(ws.max_row,8).number_format='0.0000'
    ws.auto_filter.ref=ws.dimensions
    s=wb.create_sheet('Resumen'); preparar_hoja(s,['Indicador','Valor'],{'A':45,'B':22})
    for k,v in [('Toneladas reales',total['real']),('Toneladas estimadas',total['estimado']),('Registros sin peso vigente',total['sin_peso']),('De ellos, desactualizados',total['desactualizados']),('Vagones validados',total['vagones'])]:
        s.append([k,v])
    s['B2'].number_format=s['B3'].number_format='0.000'
    buffer=BytesIO(); wb.save(buffer); wb.close()
    r=HttpResponse(buffer.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition']='attachment; filename="produccion_pesos.xlsx"'
    return r
