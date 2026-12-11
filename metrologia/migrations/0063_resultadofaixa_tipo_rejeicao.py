from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("metrologia", "0062_historico_carimbo_fisico"),
    ]

    operations = [
        migrations.AddField(
            model_name="resultadofaixacalibracao",
            name="tipo_rejeicao",
            field=models.CharField(
                blank=True,
                choices=[
                    ("RESTRICAO", "Restrição (impede o uso só nesta faixa)"),
                    ("REPROVACAO", "Reprovação (impede o uso do instrumento; certificado reprovado)"),
                ],
                default="RESTRICAO",
                help_text="Restrição: veda o uso apenas nesta faixa. Reprovação: reprova o certificado e veda o uso do instrumento.",
                max_length=12,
                verbose_name="Tipo de não atendimento",
            ),
        ),
    ]
