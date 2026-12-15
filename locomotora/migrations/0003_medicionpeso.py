from decimal import Decimal
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('locomotora', '0002_tarifavagon'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='MedicionPeso',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('version_produccion', models.PositiveIntegerField()),
                ('vagones', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('tipo', models.CharField(choices=[('REAL','Peso real'),('ESTIMADO','Peso estimado')], max_length=10)),
                ('toneladas', models.DecimalField(decimal_places=3, max_digits=15, validators=[django.core.validators.MinValueValidator(Decimal('0.001'))])),
                ('factor', models.DecimalField(blank=True, decimal_places=4, max_digits=9, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.0001'))])),
                ('documento', models.CharField(max_length=250)),
                ('motivo', models.CharField(max_length=1000)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='mediciones_peso_registradas', to=settings.AUTH_USER_MODEL)),
                ('produccion', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='mediciones_peso', to='locomotora.registroproduccion')),
            ],
            options={'ordering':['-revision'], 'constraints':[
                models.UniqueConstraint(fields=('produccion','revision'),name='loc_peso_revision_unica'),
                models.CheckConstraint(condition=models.Q(revision__gt=0, vagones__gt=0, toneladas__gt=0),name='loc_peso_positivo'),
                models.CheckConstraint(condition=(models.Q(tipo='REAL',factor__isnull=True)|models.Q(tipo='ESTIMADO',factor__isnull=False,factor__gt=0)),name='loc_peso_tipo_coherente'),
            ]},
        ),
    ]
