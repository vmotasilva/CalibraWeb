import secrets

from django.db import migrations, models


def gerar_tokens(apps, schema_editor):
    H = apps.get_model("metrologia", "HistoricoCalibracao")
    for pk in H.objects.filter(token_publico__isnull=True).values_list("pk", flat=True):
        H.objects.filter(pk=pk).update(token_publico=secrets.token_urlsafe(24))


class Migration(migrations.Migration):

    dependencies = [
        ("metrologia", "0058_historico_rejeicao"),
    ]

    operations = [
        migrations.AddField(
            model_name="historicocalibracao",
            name="token_publico",
            field=models.CharField(blank=True, editable=False, max_length=40, null=True, unique=True),
        ),
        migrations.RunPython(gerar_tokens, migrations.RunPython.noop),
    ]
