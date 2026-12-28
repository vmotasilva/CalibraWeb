from django.db import migrations


def copiar(apps, schema_editor):
    for v in apps.get_model("registros", "NomeResponsavel").objects.exclude(colaborador=None):
        v.colaboradores.add(v.colaborador_id)


def voltar(apps, schema_editor):
    for v in apps.get_model("registros", "NomeResponsavel").objects.all():
        v.colaborador = v.colaboradores.first()
        v.save(update_fields=["colaborador"])


class Migration(migrations.Migration):

    dependencies = [("registros", "0007_responsavelexterno_vinculos_multiplos")]

    operations = [migrations.RunPython(copiar, voltar)]
