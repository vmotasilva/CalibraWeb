from django.db import migrations


def criar_setor_estoque(apps, schema_editor):
    Setor = apps.get_model("organization", "Setor")
    Setor.objects.get_or_create(nome="ESTOQUE")


class Migration(migrations.Migration):

    dependencies = [
        ("organization", "0009_copiar_turnos_equipe"),
    ]

    operations = [
        migrations.RunPython(criar_setor_estoque, migrations.RunPython.noop),
    ]
