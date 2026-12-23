from django.db import migrations


class Migration(migrations.Migration):
    """Tira `foto` do modelo SEM apagar a coluna ainda.

    Etapa 1 da remoção: depois que o código novo estiver em produção (nenhuma consulta lê mais a coluna),
    uma migração seguinte descarta a coluna. Assim o deploy não quebra o código antigo que ainda a seleciona.
    """

    dependencies = [
        ("rh", "0039_remove_permissao_alterar_foto"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.RemoveField(model_name="colaborador", name="foto")],
            database_operations=[],
        ),
    ]
