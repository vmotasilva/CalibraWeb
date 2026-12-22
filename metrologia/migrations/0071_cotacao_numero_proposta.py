from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('metrologia', '0070_item_solicitacao_tipo_reparo'),
    ]

    operations = [
        migrations.AddField(
            model_name='cotacaofornecedor',
            name='numero_proposta',
            field=models.CharField(blank=True, default='', help_text='Código que o fornecedor usa para acompanhar a proposta', max_length=60, verbose_name='Nº da Proposta'),
        ),
    ]
