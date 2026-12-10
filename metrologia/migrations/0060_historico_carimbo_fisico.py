from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("metrologia", "0059_historico_token_publico"),
    ]

    operations = [
        migrations.AddField(
            model_name="historicocalibracao",
            name="carimbo_fisico",
            field=models.BooleanField(
                default=False,
                help_text="O PDF enviado já contém o carimbo de validação aplicado no papel.",
                verbose_name="Carimbado fisicamente antes do upload",
            ),
        ),
    ]
