from django.apps import AppConfig


class AuditoriaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "auditoria"

    def ready(self):
        import auditoria.signals  # noqa: F401
        from auditoria import respostas_cache

        respostas_cache.conectar_invalidacao()
