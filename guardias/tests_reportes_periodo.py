"""Pruebas del generador sin necesidad de crear trabajadores en la base real."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO
from unittest import TestCase
from .reportes_periodo import construir_reporte, limites, texto_dia, exportar_excel, exportar_pdf

CAT = [dict(id=i,nombre=n,unidad=u) for i,n,u in [(1,'CUÑA AYUDANTE','ACTIVIDAD'),(2,'CUÑA BARRENADOR','ACTIVIDAD'),(3,'DIARIO','DÍA'),(4,'FALTA','DÍA'),(5,'GUARDIA','ACTIVIDAD'),(6,'MENSUALIZADO','DÍA'),(7,'VAGON','VAGON')]]


def registro(i=1,uid=1,aid=1,dia=1,cantidad='1',tarifa='20',estado='CONFIRMADA'):
    a=CAT[aid-1]
    return dict(id=i,usuario_id=uid,usuario__first_name='Nombre Ejemplo',usuario__last_name=f'Trabajador {uid:02d}',usuario__username=f't{uid}',tipo_actividad_id=aid,tipo_actividad__nombre=a['nombre'],tipo_actividad__unidad=a['unidad'],fecha=date(2026,11,dia),cantidad=D(cantidad),valor_unitario=D(tarifa),valor_total=D(cantidad)*D(tarifa),estado=estado,lugar__nombre='Lugar ficticio',observacion='=1+1')


def liquidacion(uid,total,cantidad,estado='CERRADA'):
    return dict(usuario_id=uid,usuario__first_name='Nombre Ejemplo',usuario__last_name=f'Trabajador {uid:02d}',estado=estado,total_generado=D(total),total_actividades=cantidad)


class ReportePeriodoTests(TestCase):
    def test_limites(self):
        self.assertEqual(limites(2028,2,'2'),(date(2028,2,16),date(2028,2,29)))
        self.assertEqual(limites(2026,2,'mes')[1],date(2026,2,28))
        self.assertEqual(limites(2026,12,'2')[1],date(2026,12,31))
        with self.assertRaises(ValueError): limites(2026,11,'X')

    def test_historico_y_estados(self):
        rs=[registro(tarifa='17.50',cantidad='2'),registro(2,aid=5,dia=16,cantidad='0.5'),registro(3,aid=3,estado='PENDIENTE',tarifa='40'),registro(4,aid=3,estado='RECHAZADA',tarifa='40')]
        r=construir_reporte(2026,11,'mes',rs,CAT)
        f=r['filas'][0]
        self.assertEqual((f['q1'],f['q2'],r['total']),(D('35'),D('10'),D('45')))
        self.assertEqual(f['cantidades'][3],D('0'))
        t,c=texto_dia(f['dias'][1],{a['id']:a for a in r['actividades']})
        self.assertIn('[P]',t); self.assertIn('[R]',t); self.assertIn('CA 2',t)
        self.assertEqual(c,'FFF0AD')

    def test_cierre_oficial(self):
        rs=[registro(),registro(2,dia=16,aid=5,tarifa='20')]
        r=construir_reporte(2026,11,'mes',rs,CAT,[liquidacion(1,'40',2)])
        self.assertTrue(r['oficial']); self.assertEqual(r['total'],D('40'))
        for ls in ([liquidacion(1,'41',2)],[liquidacion(1,'40',2,'ABIERTA')],[],[liquidacion(2,'0',0)]):
            with self.assertRaises(ValueError): construir_reporte(2026,11,'mes',rs,CAT,ls)

    def test_cierre_pendiente(self):
        with self.assertRaises(ValueError): construir_reporte(2026,11,'mes',[registro(estado='IMPUGNADA')],CAT,[liquidacion(1,'0',0)])

    def test_rechazado_no_liquidado_en_detalle(self):
        r=construir_reporte(2026,11,'mes',[registro(),registro(2,uid=2,estado='RECHAZADA')],CAT,[liquidacion(1,'20',1)])
        self.assertEqual(len(r['filas']),1); self.assertEqual(len(r['detalle']),2)

    def test_no_recalcula_mensualizado(self):
        r=construir_reporte(2026,11,'mes',[registro(aid=6,cantidad='25',tarifa='0.99')],CAT)
        self.assertEqual(r['total'],D('24.75'))

    def test_exportacion_xlsx_y_pdf(self):
        from openpyxl import load_workbook
        r=construir_reporte(2026,11,'mes',[registro()],CAT,[liquidacion(1,'20',1)])
        wb=load_workbook(BytesIO(exportar_excel(r)))
        self.assertEqual(wb.sheetnames,['Cierre mensual','Quincena 1','Quincena 2','Importes por actividad','Leyenda','Registros'])
        self.assertEqual(wb['Cierre mensual']['L5'].value,20)
        self.assertEqual(wb['Registros']['K5'].data_type,'s')
        self.assertEqual(wb['Registros']['K5'].value,'=1+1')
        self.assertEqual(wb['Importes por actividad']['C5'].value,20)
        self.assertTrue(exportar_pdf(r).startswith(b'%PDF'))

    def test_periodo_sin_datos(self):
        r=construir_reporte(2026,11,'1',[],CAT)
        self.assertEqual(r['total'],D('0'))
        self.assertTrue(exportar_pdf(r).startswith(b'%PDF'))
        self.assertTrue(exportar_excel(r).startswith(b'PK'))

    def test_nueva_actividad_historica(self):
        x=registro(); x.update(tipo_actividad_id=99,tipo_actividad__nombre='HORAS EXTRAS',tipo_actividad__unidad='HORA')
        r=construir_reporte(2026,11,'mes',[x],CAT)
        self.assertEqual(len(r['actividades']),8)
        self.assertEqual(r['filas'][0]['importes'][99],D('20'))
        self.assertTrue(exportar_pdf(r).startswith(b'%PDF'))

    def test_segunda_quincena(self):
        r=construir_reporte(2026,11,'2',[registro(dia=16)],CAT)
        self.assertEqual(r['filas'][0]['q1'],D('0'))
        self.assertEqual(r['filas'][0]['q2'],D('20'))
        with self.assertRaises(ValueError): construir_reporte(2026,11,'2',[registro(dia=15)],CAT)

    def test_ambas_quincenas_y_totales_excel(self):
        from openpyxl import load_workbook
        rs=[registro(tarifa='17.50',cantidad='2'),registro(2,aid=5,dia=16,cantidad='0.5')]
        r=construir_reporte(2026,11,'mes',rs,CAT,[liquidacion(1,'45',2)])
        wb=load_workbook(BytesIO(exportar_excel(r)))
        self.assertEqual(wb['Cierre mensual']['J5'].value,35)
        self.assertEqual(wb['Cierre mensual']['K5'].value,10)
        self.assertEqual(wb['Cierre mensual']['L5'].value,45)
        self.assertEqual(wb['Quincena 1']['Y5'].value,35)
        self.assertEqual(wb['Quincena 2']['Y5'].value,10)
        self.assertEqual(wb['Quincena 2']['C5'].value,'G 0,5')
        self.assertEqual(wb['Quincena 1']['C5'].fill.fgColor.rgb[-6:],'FDE2B8')
        self.assertEqual(wb['Cierre mensual']['L5'].fill.fgColor.rgb[-6:],'D9EEDB')

    def test_exportacion_quincena_independiente(self):
        from openpyxl import load_workbook
        r=construir_reporte(2026,11,'2',[registro(dia=16)],CAT)
        wb=load_workbook(BytesIO(exportar_excel(r)))
        self.assertEqual(wb.sheetnames,['Quincena 2','Importes por actividad','Leyenda','Registros'])
        self.assertEqual(wb['Quincena 2']['Y5'].value,20)
        self.assertEqual(wb['Quincena 2']['C4'].value,'16')

    def test_pdf_31_trabajadores_una_pagina(self):
        import re
        rs=[]; ls=[]
        for uid in range(1,32):
            a=registro(uid*2-1,uid=uid,dia=1)
            b=registro(uid*2,uid=uid,dia=16)
            rs.extend([a,b]); ls.append(liquidacion(uid,'40',2))
        for periodo in ('1','2','mes'):
            inicio,fin=limites(2026,11,periodo)
            r=construir_reporte(2026,11,periodo,[x for x in rs if inicio<=x['fecha']<=fin],CAT,ls if periodo=='mes' else None)
            self.assertEqual(len(re.findall(rb'/Type\s*/Page\b',exportar_pdf(r))),1)

    def test_anuladas_solo_en_detalle(self):
        from openpyxl import load_workbook
        rs=[registro(),registro(2,estado='ANULADA'),registro(3,uid=2,estado='ANULADA')]
        r=construir_reporte(2026,11,'mes',rs,CAT,[liquidacion(1,'20',1)])
        self.assertEqual(r['total'],D('20'))
        self.assertEqual(len(r['filas']),1)
        self.assertEqual(len(r['detalle']),3)
        self.assertEqual(len(r['filas'][0]['dias'][1]),1)
        wb=load_workbook(BytesIO(exportar_excel(r)))
        self.assertEqual(wb['Registros']['J6'].value,'ANULADA')
        self.assertEqual(wb['Registros']['J7'].value,'ANULADA')
        self.assertEqual(wb['Quincena 1']['C5'].value,'CA 1')
        self.assertEqual(wb['Cierre mensual']['L5'].value,20)
        self.assertTrue(exportar_pdf(r).startswith(b'%PDF'))

    def test_periodo_solo_anulaciones(self):
        r=construir_reporte(2026,11,'1',[registro(estado='ANULADA')],CAT)
        self.assertEqual(r['filas'],[])
        self.assertEqual(r['total'],D('0'))
        self.assertEqual(len(r['detalle']),1)
        self.assertTrue(exportar_pdf(r).startswith(b'%PDF'))
        self.assertTrue(exportar_excel(r).startswith(b'PK'))

    def test_orden_y_nombres_normalizados(self):
        rs=[]
        for i,n in enumerate(['Zamora','álvarez','Núñez','Ñarváez','Ortega'],1):
            r=registro(i,uid=i); r.update(usuario__last_name=n,usuario__first_name=' Ana  María '); rs.append(r)
        r=construir_reporte(2026,11,'1',rs,CAT)
        self.assertEqual([f['nombre'] for f in r['filas']],['ÁLVAREZ ANA MARÍA','NÚÑEZ ANA MARÍA','ÑARVÁEZ ANA MARÍA','ORTEGA ANA MARÍA','ZAMORA ANA MARÍA'])
