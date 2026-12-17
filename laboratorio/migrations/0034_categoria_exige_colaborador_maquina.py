import unicodedata

from django.db import migrations, models


def _norm(valor):
    texto = unicodedata.normalize("NFKD", valor or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).lower().strip()


def preencher_flags(apps, schema_editor):
    Categoria = apps.get_model("laboratorio", "CategoriaLaboratorio")
    for cat in Categoria.objects.all():
        nome = _norm(cat.nome)
        cat.exige_colaborador = nome.startswith("falta de colaborador")
        cat.exige_maquina = nome.startswith("parada de maquina") or nome.startswith("parada de manutencao")
        cat.save(update_fields=["exige_colaborador", "exige_maquina"])


class Migration(migrations.Migration):
    dependencies = [
        ("laboratorio", "0033_link_publico"),
    ]

    operations = [
        migrations.AddField(
            model_name="categorialaboratorio",
            name="exige_colaborador",
            field=models.BooleanField(default=False, help_text="Permite/exige associar um colaborador nas ocorrencias desta categoria.", verbose_name="Associar colaborador"),
        ),
        migrations.AddField(
            model_name="categorialaboratorio",
            name="exige_maquina",
            field=models.BooleanField(default=False, help_text="Permite/exige associar uma maquina nas ocorrencias desta categoria.", verbose_name="Associar maquina"),
        ),
        migrations.RunPython(preencher_flags, migrations.RunPython.noop),
    ]
