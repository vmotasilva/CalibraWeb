from django.apps import AppConfig


class RegistrosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "registros"
    verbose_name = "Controle de Registros da Qualidade"

    def ready(self):
        from registros.origem import OrigemRegistro
        from shared.ocorrencias import ORIGENS

        ORIGENS.setdefault(OrigemRegistro.key, OrigemRegistro())
