from decimal import Decimal
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [
        ('locomotora', '0001_initial'),
        ('guardias', '0006_registroactividad_produccion_locomotora'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='TarifaVagon',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('desde', models.DateField()),
                ('valor', models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))])),
                ('motivo', models.CharField(max_length=1000)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actividad', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='tarifas_locomotora', to='guardias.tipoactividad')),
                ('creado_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['actividad_id', '-desde'], 'constraints': [
                models.UniqueConstraint(fields=('actividad','desde'), name='loc_tarifa_fecha_unica'),
                models.CheckConstraint(condition=models.Q(('valor__gt', 0)), name='loc_tarifa_positiva'),
            ]},
        ),
    ]
