from django.db import migrations


class Migration(migrations.Migration):
    """Remove a permissão do recurso de foto do colaborador (o recurso foi retirado do sistema)."""

    dependencies = [
        ("rh", "0038_alocacao_posto"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="colaborador",
            options={"verbose_name": "Colaborador", "verbose_name_plural": "Colaboradores (RH)"},
        ),
    ]
