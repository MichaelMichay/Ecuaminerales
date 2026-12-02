
from decimal import Decimal
from django.db import migrations


def cargar_lotes_iniciales(apps, schema_editor):

    Insumo = apps.get_model('inventario', 'Insumo')
    LoteInsumo = apps.get_model('inventario', 'LoteInsumo')

    db_alias = schema_editor.connection.alias

    for insumo in Insumo.objects.using(db_alias).all():

        stock = Decimal(str(insumo.stock))

        if stock < 0:
            raise ValueError(
                f'El producto {insumo.pk} tiene stock negativo.'
            )

        if stock == 0:
            continue

        if LoteInsumo.objects.using(db_alias).filter(
            insumo_id=insumo.pk
        ).exists():
            raise ValueError(
                f'El producto {insumo.pk} ya tiene lotes.'
            )

        numero = (
            (insumo.numero_lote or '').strip()
            or f'LEGADO-{insumo.pk}'
        )

        LoteInsumo.objects.using(db_alias).create(
            insumo_id=insumo.pk,
            numero_lote=numero,
            stock_inicial=stock,
            stock_actual=stock,
            provisional=True,
            observacion=(
                'Saldo inicial importado del inventario '
                'anterior. Verificar lote físico y '
                'trazabilidad antes de despachar.'
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('inventario', '0008_insumo_costo_adquisicion_insumo_valor_referencial_and_more'),
    ]

    operations = [
        migrations.RunPython(cargar_lotes_iniciales),
    ]
