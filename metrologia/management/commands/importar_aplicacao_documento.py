from django.core.management.base import BaseCommand, CommandError

from metrologia.services import importacao_planilha_service as imp
from metrologia.services.planilha_controle_service import ErroPlanilhaMetrologia


class Command(BaseCommand):
    help = ('Importa Aplicação e Documento de referência da planilha FOR.139 preenchida '
            '(por Código = TAG). Sem --aplicar apenas simula.')

    def add_arguments(self, parser):
        parser.add_argument('arquivo', help='Caminho do .xlsx')
        parser.add_argument('--aplicar', action='store_true', help='Grava de verdade')
        parser.add_argument('--sobrescrever', action='store_true', help='Troca campos já preenchidos')

    def handle(self, *args, **o):
        try:
            with open(o['arquivo'], 'rb') as f:
                rel = imp.importar(f.read(), aplicar=o['aplicar'], sobrescrever=o['sobrescrever'])
        except (OSError, ErroPlanilhaMetrologia) as exc:
            raise CommandError(str(exc))
        if not o['aplicar']:
            self.stdout.write(self.style.WARNING('SIMULAÇÃO - nada foi gravado (use --aplicar).'))
        self.stdout.write(imp.resumo_texto(rel))
        for c in rel['conflitos']:
            self.stdout.write(f"  conflito {c['tag']}.{c['campo']}: atual={c['atual']!r} planilha={c['planilha']!r}")
