"""Lista (e, com --apply, apaga) arquivos do banco que nenhum registro referencia mais."""
from collections import defaultdict
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from shared.arquivos_db import nomes_referenciados
from shared.models import ArquivoBinario


def _fmt(n):
    n = float(n)
    for un in ("B", "KB", "MB", "GB"):
        if n < 1024 or un == "GB":
            return f"{n:.1f} {un}"
        n /= 1024


class Command(BaseCommand):
    help = (
        "Encontra arquivos em shared_arquivobinario que nenhum FileField referencia. "
        "Por padrão só simula (não apaga nada). Use --apply para apagar."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Apaga de fato os órfãos encontrados.")
        parser.add_argument("--min-idade-horas", type=int, default=24,
                            help="Ignora arquivos gravados há menos que isso (evita apagar upload em andamento). Padrão: 24.")
        parser.add_argument("--listar", type=int, default=15, help="Quantos maiores órfãos mostrar. Padrão: 15.")
        parser.add_argument("--forcar", action="store_true",
                            help="Permite --apply mesmo se nenhum registro referenciar arquivos (suspeito).")

    def handle(self, *args, **opts):
        limite = timezone.now() - timedelta(hours=opts["min_idade_horas"])
        referenciados = nomes_referenciados()
        total = ArquivoBinario.objects.count()
        if opts["apply"] and total and not referenciados and not opts["forcar"]:
            raise CommandError(
                "Nenhum registro referencia arquivos, mas há arquivos no banco. "
                "Parece banco/configuração errada; nada foi apagado. Use --forcar se for isso mesmo."
            )

        orfaos, recentes_ignorados = [], 0
        # values_list: não lê a coluna binária `conteudo`.
        for pk, nome, tamanho, gravado in ArquivoBinario.objects.values_list("id", "nome", "tamanho", "criado_em").iterator():
            if nome in referenciados:
                continue
            if gravado and gravado > limite:
                recentes_ignorados += 1
                continue
            orfaos.append((pk, nome, tamanho or 0))

        espaco = sum(t for _, _, t in orfaos)
        em_uso = total - len(orfaos) - recentes_ignorados
        self.stdout.write(f"Arquivos no banco: {total} | em uso: {em_uso} | "
                          f"órfãos: {len(orfaos)} ({_fmt(espaco)}) | recentes ignorados: {recentes_ignorados}")

        por_pasta = defaultdict(lambda: [0, 0])
        for _, nome, tam in orfaos:
            pasta = nome.rsplit("/", 1)[0] if "/" in nome else "(raiz)"
            por_pasta[pasta][0] += 1
            por_pasta[pasta][1] += tam
        for pasta, (qtd, tam) in sorted(por_pasta.items(), key=lambda kv: -kv[1][1])[:10]:
            self.stdout.write(f"  {pasta}/  {qtd} arquivo(s)  {_fmt(tam)}")
        for _, nome, tam in sorted(orfaos, key=lambda x: -x[2])[: opts["listar"]]:
            self.stdout.write(f"    {_fmt(tam):>10}  {nome}")

        if not opts["apply"]:
            self.stdout.write(self.style.WARNING("Simulação: nada foi apagado. Rode com --apply para apagar (faça backup antes)."))
            return

        apagados = 0
        ids = [pk for pk, _, _ in orfaos]
        for i in range(0, len(ids), 200):
            apagados += ArquivoBinario.objects.filter(id__in=ids[i:i + 200]).delete()[0]
        self.stdout.write(self.style.SUCCESS(f"Apagados {apagados} arquivo(s) órfão(s), {_fmt(espaco)}."))
        self.stdout.write(
            "Atenção: o Postgres só devolve o espaço ao tamanho do banco após compactar a tabela. No SQL Editor "
            "do Supabase rode: VACUUM FULL shared_arquivobinario;  (bloqueia a tabela durante a execução)"
        )
