"""Inspección documental independiente de producción y remuneraciones."""
from datetime import timedelta
from uuid import uuid4
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from .models import ChecklistLocomotora, RegistroProduccion, fecha_actual
from .permisos import acceso_operador, acceso_revision

# Transcripción del formulario físico, sin procedimientos técnicos adicionales.
SECCIONES = (
    ('Estructura y cabina', ('Chasis de locomotora', 'Cabina del operador', 'Asiento operador', 'Palancas y controles', 'Pernos', 'Seguros y pasadores')),
    ('Tren de rodaje y frenos', ('Ruedas', 'Freno de emergencia', 'Freno principal', 'Palanca de freno', 'Zapatas de freno')),
    ('Niveles', ('Líquido de freno', 'Aceite transmisión')),
    ('Sistema eléctrico', ('Luces frontales', 'Luces traseras', 'Bocina (Pito)', 'Indicadores de voltaje', 'Indicadores de kilometraje', 'Cableado eléctrico', 'Interruptor de emergencia')),
)
ESTADOS = [('B','Bueno (B)'), ('R','Regular (R)'), ('M','Malo (M)'), ('N/A','No aplica (N/A)')]
ITEMS = tuple((f'item_{i:02d}', seccion, nombre) for i,(seccion,nombre) in enumerate(
    ((s,n) for s, nombres in SECCIONES for n in nombres), 1))

class ChecklistForm(forms.Form):
    token = forms.UUIDField(widget=forms.HiddenInput)
    unidad = forms.CharField(max_length=80, initial='Unidad N°1')
    modelo = forms.CharField(max_length=100)
    kilometraje = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2, required=False)
    fecha = forms.DateField(widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    turno = forms.ChoiceField(choices=[('', 'Seleccione...'), *RegistroProduccion.Turno.choices])
    otro = forms.CharField(label='Otro elemento (opcional)', max_length=150, required=False)
    otro_estado = forms.ChoiceField(label='Estado del otro elemento', choices=[('', 'Seleccione...'), *ESTADOS], required=False)
    observaciones = forms.CharField(max_length=2000, required=False, widget=forms.Textarea(attrs={'rows':4}))

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if not self.is_bound:
            self.initial.setdefault('token',uuid4())
            self.initial.setdefault('fecha',fecha_actual())
        for codigo, seccion, nombre in ITEMS:
            self.fields[codigo] = forms.ChoiceField(label=nombre, choices=[('', 'Seleccione...'), *ESTADOS])
        for campo in self.fields.values():
            if not campo.widget.is_hidden:
                campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget,forms.Select) else 'form-control'

    def clean_fecha(self):
        fecha=self.cleaned_data['fecha']
        if fecha > fecha_actual():
            raise forms.ValidationError('La inspección no puede tener fecha futura.')
        return fecha

    def clean(self):
        d=super().clean()
        if bool(d.get('otro')) != bool(d.get('otro_estado')):
            self.add_error('otro_estado','Indique tanto el elemento adicional como su estado.')
        estados=[d.get(c) for c,_,_ in ITEMS]+[d.get('otro_estado')]
        if (any(s in ('R','M','N/A') for s in estados) or d.get('kilometraje') is None) and not d.get('observaciones'):
            self.add_error('observaciones','Documente los hallazgos, los elementos no aplicables o el kilometraje no disponible.')
        return d

    def respuestas_documentadas(self):
        d=self.cleaned_data
        filas=[{'codigo':c,'seccion':s,'nombre':n,'estado':d[c]} for c,s,n in ITEMS]
        if d.get('otro'):
            filas.append({'codigo':'otro','seccion':'Otros','nombre':d['otro'],'estado':d['otro_estado']})
        return filas

    def grupos(self):
        return [(s,[self[c] for c,grupo,_ in ITEMS if grupo==s]) for s,_ in SECCIONES]


class FiltroChecklist(forms.Form):
    inicio=forms.DateField(widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date','class':'form-control'}))
    fin=forms.DateField(widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date','class':'form-control'}))
    estado=forms.ChoiceField(choices=[('','Todos'),('PENDIENTE','Sin recepción'),('RECIBIDO','Recibido')],required=False,widget=forms.Select(attrs={'class':'form-select'}))
    def clean(self):
        d=super().clean()
        if d.get('inicio') and d.get('fin') and d['inicio']>d['fin']:
            raise forms.ValidationError('El inicio debe ser anterior o igual al fin.')
        return d


class RecepcionForm(forms.Form):
    nota=forms.CharField(label='Nota de recepción',max_length=2000,widget=forms.Textarea(attrs={'rows':3,'class':'form-control'}))


def _listado(request, propio):
    hoy=fecha_actual()
    form=FiltroChecklist(request.GET or {'inicio':hoy-timedelta(days=30),'fin':hoy})
    qs=ChecklistLocomotora.objects.select_related('operador','recibido_por')
    if propio: qs=qs.filter(operador=request.user)
    if form.is_valid():
        d=form.cleaned_data
        qs=qs.filter(fecha__range=(d['inicio'],d['fin']))
        if d['estado']: qs=qs.filter(recibido_en__isnull=d['estado']=='PENDIENTE')
    else: qs=qs.none()
    pagina=Paginator(qs,30).get_page(request.GET.get('page'))
    query=request.GET.copy();query.pop('page',None)
    if not request.GET: query.update({'inicio':(hoy-timedelta(days=30)).isoformat(),'fin':hoy.isoformat()})
    return render(request,'locomotora/checklist_lista.html',{'form':form,'pagina':pagina,'propio':propio,'query':query.urlencode()})


@acceso_operador
@require_GET
def checklist(request):
    return _listado(request,True)


@acceso_operador
@require_http_methods(['GET','POST'])
def checklist_nuevo(request):
    form=ChecklistForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        d=form.cleaned_data
        try:
            with transaction.atomic():
                registro, creado=ChecklistLocomotora.objects.get_or_create(token=d['token'],defaults={
                    'operador':request.user,'unidad':d['unidad'],'modelo':d['modelo'],'kilometraje':d['kilometraje'],
                    'fecha':d['fecha'],'turno':d['turno'],'respuestas':form.respuestas_documentadas(),'observaciones':d['observaciones']})
                if registro.operador_id!=request.user.pk:
                    raise PermissionDenied('Identificador de envío inválido.')
        except DatabaseError:
            form.add_error(None,'No se pudo confirmar el guardado. Consulte su historial antes de reintentar.')
        else:
            messages.success(request,'Inspección registrada.' if creado else 'Este envío ya fue registrado; no se modificó el original.')
            return redirect('locomotora:checklist_detalle',pk=registro.pk)
    return render(request,'locomotora/checklist_form.html',{'form':form,'grupos':form.grupos()})


def _detalle(request, registro, propio, form=None):
    return render(request,'locomotora/checklist_detalle.html',{'registro':registro,'propio':propio,'form':form,
        'hallazgos':sum(r['estado'] in ('R','M') for r in registro.respuestas),
        'no_aplica':sum(r['estado']=='N/A' for r in registro.respuestas)})


@acceso_operador
@require_GET
def checklist_detalle(request,pk):
    registro=get_object_or_404(ChecklistLocomotora.objects.select_related('operador','recibido_por'),pk=pk,operador=request.user)
    return _detalle(request,registro,True)


@acceso_revision
@require_GET
def checklist_admin(request):
    return _listado(request,False)


@acceso_revision
@require_http_methods(['GET','POST'])
def checklist_recibir(request,pk):
    registro=get_object_or_404(ChecklistLocomotora.objects.select_related('operador','recibido_por'),pk=pk)
    if registro.operador_id==request.user.pk:
        raise PermissionDenied('No se permite recibir una inspección propia.')
    form=RecepcionForm(request.POST if request.method=='POST' else None)
    if request.method=='POST':
        if registro.recibido_en:
            messages.warning(request,'La inspección ya fue recibida; se conserva la recepción original.')
            return redirect('locomotora:checklist_recibir',pk=pk)
        if form.is_valid():
            try:
                with transaction.atomic():
                    actualizado=ChecklistLocomotora.objects.filter(pk=pk,recibido_en__isnull=True,recibido_por__isnull=True).update(
                        recibido_por=request.user,recibido_en=timezone.now(),nota_recepcion=form.cleaned_data['nota'])
            except DatabaseError:
                form.add_error(None,'No se pudo confirmar la recepción. Consulte el historial antes de reintentar.')
            else:
                messages.success(request,'Recepción documental registrada.' if actualizado else 'Ya existe una recepción.')
                return redirect('locomotora:checklist_recibir',pk=pk)
    return _detalle(request,registro,False,form if not registro.recibido_en else None)
