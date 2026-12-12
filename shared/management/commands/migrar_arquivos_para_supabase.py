"""Copia os arquivos de shared_arquivobinario (storage no banco) para o Supabase Storage.

Seguro e repetível: por padrão só simula; pula o que já está no bucket com o mesmo tamanho;
confere o tamanho de cada objeto depois do upload; só remove do banco com --remover-do-banco.
"""
from django.core.management.base import BaseCommand, CommandError

from shared.models import ArquivoBinario
from shared.supabase_storage import SupabaseStorage, SupabaseStorageError, chave


def _fmt(n):
    n = float(n)
    for un in ("B", "KB", "MB", "GB"):
        if n < 1024 or un == "GB":
            return f"{n:.1f} {un}"
        n /= 1024


class Command(BaseCommand):
    help = "Migra arquivos do banco (ArquivoBinario) para o Supabase Storage. Padrão: simulação."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Envia de fato os arquivos para o bucket.")
        parser.add_argument("--remover-do-banco", action="store_true",
                            help="Com --apply: apaga do banco cada arquivo já verificado no bucket.")
        parser.add_argument("--limite", type=int, default=0, help="Processa no máximo N arquivos (0 = todos).")

    def handle(self, *args, **opts):
        if opts["remover_do_banco"] and not opts["apply"]:
            raise CommandError("--remover-do-banco só faz sentido junto com --apply.")

        linhas = list(ArquivoBinario.objects.order_by("id").values_list("id", "nome", "tamanho"))
        if opts["limite"]:
            linhas = linhas[: opts["limite"]]
        total = sum(t or 0 for _, _, t in linhas)
        renomeados = sum(1 for _, n, _ in linhas if chave(n) != n.lstrip("/"))
        self.stdout.write(f"Arquivos no banco a considerar: {len(linhas)} ({_fmt(total)}). "
                          f"Com chave normalizada no bucket (acentos/símbolos): {renomeados}.")

        if not opts["apply"]:
            self.stdout.write(self.style.WARNING(
                "Simulação: nada foi enviado. Configure SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY e "
                "SUPABASE_STORAGE_BUCKET e rode com --apply."))
            return

        storage = SupabaseStorage()
        try:
            storage._cfg()
        except SupabaseStorageError as exc:
            raise CommandError(str(exc))

        enviados = ja_la = removidos = 0
        falhas = []
        for pk, nome, tamanho in linhas:
            try:
                meta = storage.metadados(nome)
                if meta is not None and meta["size"] == (tamanho or 0):
                    ja_la += 1
                else:
                    dados = ArquivoBinario.objects.filter(pk=pk).values_list("conteudo", flat=True).first()
                    dados = bytes(dados or b"")
                    storage.enviar(nome, dados)
                    meta = storage.metadados(nome)
                    if meta is None or meta["size"] != len(dados):
                        raise SupabaseStorageError("tamanho no bucket difere do enviado")
                    enviados += 1
                if opts["remover_do_banco"]:
                    ArquivoBinario.objects.filter(pk=pk).delete()
                    removidos += 1
            except (SupabaseStorageError, OSError) as exc:
                falhas.append((nome, str(exc)))

        self.stdout.write(self.style.SUCCESS(
            f"Enviados: {enviados} | já estavam no bucket: {ja_la} | removidos do banco: {removidos} | falhas: {len(falhas)}"))
        for nome, erro in falhas[:20]:
            self.stdout.write(self.style.ERROR(f"  FALHOU {nome}: {erro}"))
        if removidos:
            self.stdout.write("O espaço só volta ao tamanho do banco após compactar. No SQL Editor do Supabase: "
                              "VACUUM FULL shared_arquivobinario;")
        if falhas:
            raise CommandError(f"{len(falhas)} arquivo(s) falharam; nada dessas falhas foi removido do banco.")
