from django.db import migrations, models


class Migration(migrations.Migration):
    """Links longos (ex.: SharePoint/OneDrive passam de 500 caracteres)."""

    dependencies = [
        ('metrologia', '0066_categoria_link_pasta_certificados'),
    ]

    operations = [
        migrations.AlterField(
            model_name='historicocalibracao', name='link_certificado',
            field=models.URLField(blank=True, max_length=2000, null=True, verbose_name='Link Externo do Certificado'),
        ),
        migrations.AlterField(
            model_name='arquivopadrao', name='link',
            field=models.URLField(blank=True, default='', max_length=2000, verbose_name='Link de acesso ao arquivo do padrão'),
        ),
        migrations.AlterField(
            model_name='categoriainstrumento', name='link_pasta_certificados',
            field=models.URLField(
                blank=True, default='', max_length=2000,
                help_text='Link geral (Drive/pasta) onde ficam os certificados carimbados dos instrumentos desta categoria. '
                          'Usado quando o registro de calibração não tem link específico do arquivo.',
                verbose_name='Link da pasta de certificados'),
        ),
    ]
