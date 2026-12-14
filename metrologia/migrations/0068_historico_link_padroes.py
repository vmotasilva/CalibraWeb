from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('metrologia', '0067_links_ate_2000_caracteres'),
    ]

    operations = [
        migrations.AddField(
            model_name='historicocalibracao',
            name='link_padroes',
            field=models.URLField(blank=True, default='', help_text='Link (Drive, Dropbox etc.) com os certificados dos padrões e equipamentos auxiliares usados.', max_length=2000, verbose_name='Link dos padrões e equipamentos auxiliares'),
        ),
    ]
