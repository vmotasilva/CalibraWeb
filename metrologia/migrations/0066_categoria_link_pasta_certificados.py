from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('metrologia', '0065_merge_base64_e_pdf_compactado'),
    ]

    operations = [
        migrations.AddField(
            model_name='categoriainstrumento',
            name='link_pasta_certificados',
            field=models.URLField(
                blank=True, default='', max_length=500,
                help_text='Link geral (Drive/pasta) onde ficam os certificados carimbados dos instrumentos desta categoria. '
                          'Usado quando o registro de calibração não tem link específico do arquivo.',
                verbose_name='Link da pasta de certificados'),
        ),
    ]
