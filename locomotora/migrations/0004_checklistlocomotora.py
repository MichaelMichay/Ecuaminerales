from decimal import Decimal
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
import locomotora.models


class Migration(migrations.Migration):
    dependencies = [
        ('locomotora', '0003_medicionpeso'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='ChecklistLocomotora',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token', models.UUIDField(editable=False, unique=True)),
                ('unidad', models.CharField(max_length=80)),
                ('modelo', models.CharField(max_length=100)),
                ('kilometraje', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0'))])),
                ('fecha', models.DateField(db_index=True, default=locomotora.models.fecha_actual)),
                ('turno', models.CharField(choices=[('DIA','Día'),('NOCHE','Noche')], max_length=10)),
                ('respuestas', models.JSONField(default=list)),
                ('version_formato', models.PositiveSmallIntegerField(default=1, editable=False)),
                ('observaciones', models.TextField(blank=True, max_length=2000)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('recibido_en', models.DateTimeField(blank=True, null=True)),
                ('nota_recepcion', models.TextField(blank=True, max_length=2000)),
                ('operador', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='checklists_locomotora', to=settings.AUTH_USER_MODEL)),
                ('recibido_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='checklists_recibidos', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering':['-fecha','-creado_en','-pk'], 'constraints':[
                models.CheckConstraint(condition=models.Q(kilometraje__isnull=True)|models.Q(kilometraje__gte=0),name='loc_check_km_valido'),
                models.CheckConstraint(condition=(models.Q(recibido_por__isnull=True,recibido_en__isnull=True,nota_recepcion='')|(models.Q(recibido_por__isnull=False,recibido_en__isnull=False)&~models.Q(nota_recepcion=''))),name='loc_check_recepcion_coherente'),
                models.CheckConstraint(condition=~models.Q(operador=models.F('recibido_por')),name='loc_check_recepcion_distinta'),
            ]},
        ),
    ]
