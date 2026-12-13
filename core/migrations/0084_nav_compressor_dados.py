"""Libera o Compressor de PDF e imagens para quem já usa Quadros.

Concede as permissões do Compressor (módulo, bloco e funções) aos usuários ativos que têm
"Módulo Quadros" (core.nav_mod_boards) atribuído direto. Permissões core.nav_* só valem quando atribuídas
direto ao usuário (grupos são ignorados), por isso grupos não são tocados.

Os nomes abaixo são um retrato congelado da data da migration (não importar shared.permissions aqui).
"""
from django.db import migrations

PERM_NAMES = {
    "nav_mod_compressor": "NAV: Módulo Compressor",
    "nav_compressor_bloco": "NAV: Compressor / Bloco Compressor de Arquivos",
    "nav_compressor_acessar": "NAV: Compressor / Acessar Compressor",
    "nav_compressor_pdf": "NAV: Compressor / Comprimir PDF",
}
REQUISITO = "nav_mod_boards"


def forwards(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    User = apps.get_model("auth", "User")

    content_type, _ = ContentType.objects.get_or_create(app_label="core", model="navigationpermission")
    novas = [
        Permission.objects.update_or_create(content_type=content_type, codename=codename, defaults={"name": name})[0]
        for codename, name in PERM_NAMES.items()
    ]
    com_quadros = User.objects.filter(
        is_active=True, user_permissions__content_type=content_type, user_permissions__codename=REQUISITO
    ).distinct()
    for user in com_quadros:
        user.user_permissions.add(*novas)


def backwards(apps, schema_editor):
    """Não desfaz: as permissões podem ter sido concedidas manualmente depois."""


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0083_nav_compressor"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
