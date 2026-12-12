"""Move o conteúdo dos campos *_base64 (ArquivoBase64Field) do banco para o Supabase Storage.

Para cada linha com conteúdo inline: envia o texto ao bucket, confere o tamanho e troca a
coluna por uma referência curta (``sbref:...``). Repetível e seguro: por padrão só simula,
pula o que já é referência e não mexe na linha se o upload ou a conferência falharem.
"""
import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from django.db.models.functions import Length

from shared.arquivos_db import campos_base64
from shared.campos import MARCADOR, eh_referencia
from shared.supabase_storage import SupabaseStorage, SupabaseStorageError


def _fmt(n):
    n = float(n or 0)
    for un in ("B", "KB", "MB", "GB"):
        if n < 1024 or un == "GB":
            return f"{n:.1f} {un}"
        n /= 1024


class Command(BaseCommand):
    help = "Move o conteúdo base64 dos campos *_base64 para o Supabase Storage. Padrão: simulação."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Envia de fato e troca a coluna pela referência.")
        parser.add_argument("--campo", help="Limita a um campo, ex.: auditoria.Norma.template_xlsx_base64.")
        parser.add_argument("--limite", type=int, default=0, help="Processa no máximo N linhas por campo (0 = todas).")

    def _alvos(self, filtro):
        alvos = []
        for model, campo in campos_base64():
            rotulo = f"{model._meta.label}.{campo.name}"
            if filtro and filtro.lower() != rotulo.lower():
                continue
            alvos.append((model, campo, rotulo))
        if filtro and not alvos:
            validos = ", ".join(f"{m._meta.label}.{c.name}" for m, c in campos_base64())
            raise CommandError(f"Campo desconhecido: {filtro}. Válidos: {validos}")
        return alvos

    def handle(self, *args, **opts):
        alvos = self._alvos(opts["campo"])
        storage = SupabaseStorage()
        if opts["apply"]:
            try:
                storage._cfg()
            except SupabaseStorageError as exc:
                raise CommandError(str(exc))

        total_enviados = total_falhas = 0
        for model, campo, rotulo in alvos:
            nome = campo.name
            inline = (model._base_manager.exclude(**{nome: ""}).exclude(**{f"{nome}__isnull": True})
                      .exclude(**{f"{nome}__startswith": MARCADOR}))
            qtd = inline.count()
            tam = inline.aggregate(t=Sum(Length(nome)))["t"] or 0
            self.stdout.write(f"{rotulo}: {qtd} linha(s) com conteúdo inline ({_fmt(tam)})")
            if not opts["apply"] or not qtd:
                continue

            pks = list(inline.order_by("pk").values_list("pk", flat=True))
            if opts["limite"]:
                pks = pks[: opts["limite"]]
            for pk in pks:
                try:
                    conteudo = model._base_manager.filter(pk=pk).values_list(nome, flat=True).first()
                    if not conteudo or eh_referencia(conteudo):
                        continue
                    dados = conteudo.encode("utf-8")
                    chave = f"base64/{model._meta.app_label}_{model._meta.model_name}/{nome}/{uuid.uuid4().hex}.b64"
                    storage.enviar(chave, dados)
                    meta = storage.metadados(chave)
                    if meta is None or meta["size"] != len(dados):
                        raise SupabaseStorageError("tamanho no bucket difere do enviado")
                    # update() não passa por pre_save/signals: troca só a coluna, sem tocar no resto da linha
                    model._base_manager.filter(pk=pk).update(**{nome: MARCADOR + chave})
                    total_enviados += 1
                except (SupabaseStorageError, OSError) as exc:
                    total_falhas += 1
                    self.stdout.write(self.style.ERROR(f"  FALHOU {rotulo} pk={pk}: {exc}"))

        if not opts["apply"]:
            self.stdout.write(self.style.WARNING(
                "Simulação: nada foi alterado. Configure as 3 variáveis SUPABASE_* e rode com --apply."))
            return
        self.stdout.write(self.style.SUCCESS(f"Movidos para o bucket: {total_enviados} | falhas: {total_falhas}"))
        if total_enviados:
            self.stdout.write("O espaço só volta ao tamanho do banco após compactar. No SQL Editor do Supabase, "
                              "para cada tabela afetada: VACUUM FULL <tabela>;  (bloqueia a tabela durante a execução)")
        if total_falhas:
            raise CommandError(f"{total_falhas} linha(s) falharam e permanecem inalteradas no banco.")
