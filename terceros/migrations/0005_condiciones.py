# Condiciones heredables del cliente; el texto de «condiciones de pago» pasa a
# «notas de condiciones» sin perderse.

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('terceros', '0004_correo_electronico'),
    ]

    operations = [
        migrations.RenameField(
            model_name='historicaltercero',
            old_name='condiciones_pago',
            new_name='notas_condiciones',
        ),
        migrations.RenameField(
            model_name='tercero',
            old_name='condiciones_pago',
            new_name='notas_condiciones',
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='base_computo',
            field=models.CharField(blank=True, choices=[('proforma', 'Fecha de la proforma'), ('factura', 'Fecha de la factura'), ('conformidad', 'Fecha de conformidad')], max_length=20, verbose_name='el plazo cuenta desde'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='dia_corte_certificacion',
            field=models.PositiveSmallIntegerField(blank=True, null=True, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(31)], verbose_name='día de corte de la certificación'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='dias_pago_fijos',
            field=models.CharField(blank=True, help_text='Días del mes separados por comas (10, 25) o «ninguno».', max_length=40, verbose_name='días de pago fijos'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='forma_pago',
            field=models.CharField(blank=True, choices=[('transferencia', 'Transferencia'), ('confirming', 'Confirming'), ('pagare', 'Pagaré'), ('recibo', 'Recibo domiciliado'), ('otra', 'Otra (ver notas)')], max_length=20, verbose_name='forma de pago'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='meses_devolucion_retencion',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='devolución de la retención (meses)'),
        ),
        migrations.AlterField(
            model_name='historicaltercero',
            name='notas_condiciones',
            field=models.TextField(blank=True, verbose_name='notas de condiciones'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='orden_retencion_iva',
            field=models.CharField(blank=True, choices=[('base', 'Retención sobre la base imponible (sin IVA)'), ('total', 'Retención sobre el total (con IVA)')], max_length=10, verbose_name='retención e IVA'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='pct_retencion_garantia',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)], verbose_name='retención de garantía (%)'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='plazo_pago_dias',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='plazo de pago (días)'),
        ),
        migrations.AddField(
            model_name='historicaltercero',
            name='regimen_iva',
            field=models.CharField(blank=True, choices=[('general', 'General'), ('isp', 'Inversión del sujeto pasivo (ISP)')], max_length=10, verbose_name='régimen de IVA'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='base_computo',
            field=models.CharField(blank=True, choices=[('proforma', 'Fecha de la proforma'), ('factura', 'Fecha de la factura'), ('conformidad', 'Fecha de conformidad')], max_length=20, verbose_name='el plazo cuenta desde'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='dia_corte_certificacion',
            field=models.PositiveSmallIntegerField(blank=True, null=True, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(31)], verbose_name='día de corte de la certificación'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='dias_pago_fijos',
            field=models.CharField(blank=True, help_text='Días del mes separados por comas (10, 25) o «ninguno».', max_length=40, verbose_name='días de pago fijos'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='forma_pago',
            field=models.CharField(blank=True, choices=[('transferencia', 'Transferencia'), ('confirming', 'Confirming'), ('pagare', 'Pagaré'), ('recibo', 'Recibo domiciliado'), ('otra', 'Otra (ver notas)')], max_length=20, verbose_name='forma de pago'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='meses_devolucion_retencion',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='devolución de la retención (meses)'),
        ),
        migrations.AlterField(
            model_name='tercero',
            name='notas_condiciones',
            field=models.TextField(blank=True, verbose_name='notas de condiciones'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='orden_retencion_iva',
            field=models.CharField(blank=True, choices=[('base', 'Retención sobre la base imponible (sin IVA)'), ('total', 'Retención sobre el total (con IVA)')], max_length=10, verbose_name='retención e IVA'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='pct_retencion_garantia',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)], verbose_name='retención de garantía (%)'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='plazo_pago_dias',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='plazo de pago (días)'),
        ),
        migrations.AddField(
            model_name='tercero',
            name='regimen_iva',
            field=models.CharField(blank=True, choices=[('general', 'General'), ('isp', 'Inversión del sujeto pasivo (ISP)')], max_length=10, verbose_name='régimen de IVA'),
        ),
    ]
