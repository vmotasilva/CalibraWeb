from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("metrologia", "0061_rejeicao_por_faixa"),
    ]

    operations = [
        migrations.AddField(
            model_name="historicocalibracao",
            name="carimbo_fisico",
            field=models.BooleanField(
                default=False,
                help_text="O certificado já foi analisado e carimbado fisicamente antes do upload; dispensa o carimbo digital.",
                verbose_name="Carimbo físico aplicado",
            ),
        ),
    ]
