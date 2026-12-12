from django.db import migrations

import shared.fields


class Migration(migrations.Migration):
    """Troca FileField por PDFCompactadoField (sem alteração de banco; só muda o comportamento ao salvar)."""

    dependencies = [
        ("metrologia", "0063_resultadofaixa_tipo_rejeicao"),
    ]

    operations = [
        migrations.AlterField(
            model_name="historicocalibracao",
            name="certificado",
            field=shared.fields.PDFCompactadoField(blank=True, null=True, upload_to="certificados/"),
        ),
        migrations.AlterField(
            model_name="historicocalibracao",
            name="certificado_carimbado",
            field=shared.fields.PDFCompactadoField(blank=True, null=True, upload_to="certificados/carimbados/"),
        ),
        migrations.AlterField(
            model_name="arquivopadrao",
            name="arquivo",
            field=shared.fields.PDFCompactadoField(blank=True, upload_to="padroes/"),
        ),
    ]
