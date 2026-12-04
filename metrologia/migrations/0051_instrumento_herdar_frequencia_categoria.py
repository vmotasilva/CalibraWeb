from django.db import migrations


def herdar(apps, schema_editor):
    """Instrumento com a mesma frequência da categoria passa a herdá-la (valor vazio)."""
    Categoria = apps.get_model('metrologia', 'CategoriaInstrumento')
    Instrumento = apps.get_model('metrologia', 'Instrumento')
    for cat in Categoria.objects.exclude(frequencia_calibracao_meses__isnull=True):
        Instrumento.objects.filter(
            categoria=cat, frequencia_meses=cat.frequencia_calibracao_meses
        ).update(frequencia_meses=None)


def desfazer(apps, schema_editor):
    """Reverte: grava o valor efetivo (categoria, senão 12) onde estava vazio."""
    Instrumento = apps.get_model('metrologia', 'Instrumento')
    for inst in Instrumento.objects.filter(frequencia_meses__isnull=True).select_related('categoria'):
        cat = inst.categoria
        inst.frequencia_meses = (cat.frequencia_calibracao_meses if cat and cat.frequencia_calibracao_meses else 12)
        inst.save(update_fields=['frequencia_meses'])


class Migration(migrations.Migration):
    dependencies = [('metrologia', '0050_instrumento_frequencia_herda_categoria')]
    operations = [migrations.RunPython(herdar, desfazer)]
