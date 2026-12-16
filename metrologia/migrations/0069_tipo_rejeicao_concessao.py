from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('metrologia', '0068_historico_link_padroes'),
    ]

    operations = [
        migrations.AlterField(
            model_name='resultadofaixacalibracao',
            name='tipo_rejeicao',
            field=models.CharField(
                blank=True, default='RESTRICAO', max_length=12,
                choices=[
                    ('RESTRICAO', 'Restrição (impede o uso só nesta faixa)'),
                    ('REPROVACAO', 'Reprovação (impede o uso do instrumento; certificado reprovado)'),
                    ('CONCESSAO', 'Aprovação sob Concessão (liberada pelo avaliador; vale o resultado calculado)'),
                ],
                help_text='Restrição: veda o uso apenas nesta faixa. Reprovação: reprova o certificado e veda o uso do instrumento. Concessão: o avaliador libera a faixa e vale o resultado calculado.',
                verbose_name='Tipo de não atendimento'),
        ),
    ]
