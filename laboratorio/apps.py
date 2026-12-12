from django.apps import AppConfig


class LaboratorioConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "laboratorio"
    verbose_name = "Laboratorio"

    def ready(self):
        from . import coating_cache

        coating_cache.conectar_invalidacao()
