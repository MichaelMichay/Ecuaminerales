
from decimal import Decimal

from django.db import migrations
from django.db.models import Sum


def corregir_lotes_iniciales(apps, schema_editor):

    Insumo = apps.get_model('inventario', 'Insumo')
    LoteInsumo = apps.get_model('inventario', 'LoteInsumo')

    db = schema_editor.connection.alias

    for insumo in Insumo.objects.using(db).all():

        stock = Decimal(str(insumo.stock))

        if stock < 0:
            raise ValueError(
                f'Insumo {insumo.pk}: stock negativo.'
            )

        lotes = LoteInsumo.objects.using(db).filter(
            insumo_id=insumo.pk
        )

        if lotes.exists():
            total = (
                lotes.aggregate(
                    total=Sum('stock_actual')
                )['total'] or Decimal('0.00')
            )

            if total != stock:
                raise ValueError(
                    f'Insumo {insumo.pk}: '
                    f'stock general {stock}, '
                    f'stock por lotes {total}.'
                )

            continue

        if stock == 0:
            continue

        numero_lote = (
            (insumo.numero_lote or '').strip()
            or f'LEGADO-{insumo.pk}'
        )

        LoteInsumo.objects.using(db).create(
            insumo_id=insumo.pk,
            numero_lote=numero_lote,
            stock_inicial=stock,
            stock_actual=stock,
            provisional=True,
            activo=True,
            observacion=(
                'Saldo migrado del inventario anterior. '
                'Verificar identificación física del lote.'
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('inventario', '0009_migrar_stock_a_lotes'),
    ]

    operations = [
        migrations.RunPython(corregir_lotes_iniciales),
    ]
