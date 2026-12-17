from django.apps import AppConfig


class SharedConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'shared'
    verbose_name = 'Shared - Utilitários Compartilhados'

    def ready(self):
        import shared.signals
        shared.signals.conectar_limpeza_de_arquivos()
        from shared import permissoes_cache
        permissoes_cache.conectar_invalidacao()

