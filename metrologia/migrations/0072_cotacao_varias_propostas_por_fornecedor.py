from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('metrologia', '0071_cotacao_numero_proposta'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='cotacaofornecedor',
            name='uniq_cotacao_ativa_por_fornecedor',
        ),
        migrations.AddField(
            model_name='cotacaofornecedor',
            name='tipo_atendimento',
            field=models.CharField(blank=True, choices=[('CALIBRACAO', 'Calibração'), ('REPARO', 'Reparo')], default='', max_length=20, verbose_name='Atendimento'),
        ),
    ]
