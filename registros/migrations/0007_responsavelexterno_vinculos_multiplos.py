from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("registros", "0006_detalhernc_pareto"),
        ("rh", "0040_remove_colaborador_foto_state"),
    ]

    operations = [
        migrations.CreateModel(
            name="ResponsavelExterno",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nome", models.CharField(max_length=200, verbose_name="Nome")),
                ("chave", models.CharField(max_length=200, unique=True, verbose_name="Nome normalizado")),
                ("tipo", models.CharField(choices=[("PESSOA", "Pessoa externa"), ("EMPRESA", "Empresa")],
                                          default="PESSOA", max_length=10, verbose_name="Tipo")),
            ],
            options={"ordering": ["nome"]},
        ),
        migrations.AddField(
            model_name="nomeresponsavel",
            name="colaboradores",
            field=models.ManyToManyField(blank=True, related_name="vinculos_de_nome", to="rh.colaborador"),
        ),
        migrations.AddField(
            model_name="nomeresponsavel",
            name="externos",
            field=models.ManyToManyField(blank=True, related_name="vinculos_de_nome", to="registros.responsavelexterno"),
        ),
    ]
