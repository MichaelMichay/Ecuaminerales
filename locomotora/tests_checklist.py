from datetime import timedelta
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from usuarios.models import Rol
from guardias.models import RegistroActividad
from .models import ChecklistLocomotora, RegistroProduccion, fecha_actual
from .checklist import ITEMS, ChecklistForm


class ChecklistTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i,(attr,rol) in enumerate([('op','Locomotora'),('otro','Locomotora'),('enc','Encargado'),('adm','Administrador'),('trab','Trabajador')],1):
            setattr(cls,attr,get_user_model().objects.create_user(username='check_'+attr,cedula=f'8{i:09}',telefono='0990000000',rol=Rol.objects.get_or_create(nombre_rol=rol)[0],estado=True))

    def datos(self,**kw):
        return {'token':str(uuid4()),'unidad':'Unidad N°1','modelo':'Modelo de prueba','kilometraje':'100.50','fecha':fecha_actual().isoformat(),'turno':'DIA','observaciones':'',**{c:'B' for c,_,_ in ITEMS},**kw}

    def crear(self,**kw):
        self.client.force_login(self.op)
        respuesta=self.client.post(reverse('locomotora:checklist_nuevo'),self.datos(**kw))
        self.assertEqual(respuesta.status_code,302)
        return ChecklistLocomotora.objects.latest('pk')

    def test_formato_original_y_registro(self):
        self.assertEqual(len(ITEMS),20)
        r=self.crear()
        self.assertEqual(len(r.respuestas),20)
        self.assertEqual(r.operador_id,self.op.pk)
        self.assertIsNone(r.recibido_en)
        self.assertEqual(r.respuestas[-1]['nombre'],'Interruptor de emergencia')
        self.assertFalse(RegistroProduccion.objects.exists())
        self.assertFalse(RegistroActividad.objects.exists())
        self.assertEqual(self.client.get(reverse('locomotora:checklist_detalle',args=[r.pk])).status_code,200)

    def test_campos_obligatorios_y_fecha(self):
        for kw in [{'item_01':''},{'item_01':'X'},{'fecha':fecha_actual()+timedelta(days=1)},{'kilometraje':'-1'},{'turno':''}]:
            self.assertFalse(ChecklistForm(self.datos(**kw)).is_valid())

    def test_hallazgos_documentados(self):
        for estado in ('R','M','N/A'):
            self.assertFalse(ChecklistForm(self.datos(item_01=estado)).is_valid())
        r=self.crear(item_01='M',observaciones='Hallazgo documentado')
        self.assertEqual(r.respuestas[0]['estado'],'M')
        self.assertIsNone(r.recibido_en)

    def test_otros_y_km_desconocido(self):
        self.assertFalse(ChecklistForm(self.datos(otro='Otro elemento')).is_valid())
        self.assertFalse(ChecklistForm(self.datos(kilometraje='')).is_valid())
        r=self.crear(otro='Otro elemento',otro_estado='N/A',kilometraje='',observaciones='No disponible; no aplica.')
        self.assertEqual(len(r.respuestas),21)
        self.assertIsNone(r.kilometraje)

    def test_envio_repetido_no_reescribe(self):
        token=str(uuid4())
        r=self.crear(token=token)
        self.crear(token=token,modelo='No debe cambiar')
        r.refresh_from_db()
        self.assertEqual(ChecklistLocomotora.objects.count(),1)
        self.assertEqual(r.modelo,'Modelo de prueba')

    def test_privacidad_operador(self):
        r=self.crear()
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(reverse('locomotora:checklist_detalle',args=[r.pk])).status_code,404)
        resp=self.client.get(reverse('locomotora:checklist'))
        self.assertEqual(resp.status_code,200)
        self.assertEqual(resp.context['pagina'].paginator.count,0)
        self.assertEqual(self.client.get(reverse('locomotora:checklist_admin')).status_code,403)
        self.assertEqual(self.client.post(reverse('locomotora:checklist_recibir',args=[r.pk]),{'nota':'No autorizado'}).status_code,403)

    def test_recepcion_con_historial(self):
        r=self.crear(item_02='R',observaciones='Hallazgo')
        url=reverse('locomotora:checklist_recibir',args=[r.pk])
        self.client.force_login(self.enc)
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post(url,{'nota':''}).status_code,200)
        r.refresh_from_db(); self.assertIsNone(r.recibido_en)
        self.assertEqual(self.client.post(url,{'nota':'Recepción documental'}).status_code,302)
        r.refresh_from_db(); fecha=r.recibido_en
        self.assertEqual(r.recibido_por_id,self.enc.pk)
        self.client.force_login(self.adm)
        self.assertEqual(self.client.post(url,{'nota':'No sobrescribir'}).status_code,302)
        r.refresh_from_db(); self.assertEqual(r.recibido_en,fecha)
        self.assertEqual(r.nota_recepcion,'Recepción documental')
        self.assertEqual(r.respuestas[1]['estado'],'R')

    def test_roles_y_metodos(self):
        r=self.crear()
        self.assertEqual(self.client.post(reverse('locomotora:checklist_detalle',args=[r.pk])).status_code,405)
        self.client.force_login(self.trab)
        self.assertEqual(self.client.get(reverse('locomotora:checklist_admin')).status_code,403)
        self.assertEqual(self.client.get(reverse('locomotora:checklist_nuevo')).status_code,403)
        self.client.force_login(self.adm)
        self.assertEqual(self.client.get(reverse('locomotora:checklist_admin')).status_code,200)

    def test_filtros_y_recepcion_pendiente(self):
        r=self.crear()
        self.client.force_login(self.enc)
        url=reverse('locomotora:checklist_admin')
        hoy=fecha_actual().isoformat()
        resp=self.client.get(url,{'inicio':hoy,'fin':hoy,'estado':'PENDIENTE'})
        self.assertEqual(resp.context['pagina'].paginator.count,1)
        resp=self.client.get(url,{'inicio':hoy,'fin':hoy,'estado':'RECIBIDO'})
        self.assertEqual(resp.context['pagina'].paginator.count,0)
        manana=(fecha_actual()+timedelta(days=1)).isoformat()
        resp=self.client.get(url,{'inicio':manana,'fin':hoy})
        self.assertFalse(resp.context['form'].is_valid())

    def test_token_de_otro_operador(self):
        token=str(uuid4()); r=self.crear(token=token)
        self.client.force_login(self.otro)
        self.assertEqual(self.client.post(reverse('locomotora:checklist_nuevo'),self.datos(token=token)).status_code,403)
        self.assertEqual(ChecklistLocomotora.objects.count(),1)
