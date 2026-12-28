from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [("registros", "0008_copiar_vinculos_de_nome")]

    operations = [migrations.RemoveField(model_name="nomeresponsavel", name="colaborador")]
