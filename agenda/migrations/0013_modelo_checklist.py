import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("agenda", "0012_solicitacao_visao")]

    operations = [
        migrations.CreateModel(
            name="ModeloChecklist",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("titulo", models.CharField(max_length=200)),
                ("descricao", models.TextField(blank=True)),
                ("ativo", models.BooleanField(default=True)),
                ("ordem", models.PositiveIntegerField(default=0)),
            ],
            options={"verbose_name": "modelo de checklist", "verbose_name_plural": "modelos de checklist", "ordering": ["ordem", "titulo"]},
        ),
        migrations.CreateModel(
            name="ModeloChecklistItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("grupo", models.CharField(blank=True, default="", help_text="Agrupamento do item (vazio = sem agrupamento).", max_length=120)),
                ("texto", models.CharField(max_length=300)),
                ("ordem", models.PositiveIntegerField(default=0)),
                (
                    "modelo",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="itens", to="agenda.modelochecklist"),
                ),
            ],
            options={"ordering": ["ordem", "id"]},
        ),
    ]
