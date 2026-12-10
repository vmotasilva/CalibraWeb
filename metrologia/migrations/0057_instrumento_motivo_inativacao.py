import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("metrologia", "0056_arquivopadrao_tipo_validade"),
    ]

    operations = [
        migrations.AddField(
            model_name="instrumento",
            name="motivo_inativacao",
            field=models.TextField(blank=True, default="", verbose_name="Motivo da inativação"),
        ),
        migrations.AddField(
            model_name="instrumento",
            name="inativado_em",
            field=models.DateTimeField(blank=True, null=True, verbose_name="Inativado em"),
        ),
        migrations.AddField(
            model_name="instrumento",
            name="inativado_por",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="instrumentos_inativados",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Inativado por",
            ),
        ),
    ]
