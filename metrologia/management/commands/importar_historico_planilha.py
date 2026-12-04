from django.core.management.base import BaseCommand, CommandError

from metrologia.services import importacao_planilha_service as imp
from metrologia.services.planilha_controle_service import ErroPlanilhaMetrologia


class Command(BaseCommand):
    help = ('Grava em cada calibração o equipamento calibrado (fabricante, modelo, série, status) '
            'e o link do certificado, a partir da planilha FOR.139. Sem --aplicar apenas simula.')

    def add_arguments(self, parser):
        parser.add_argument('arquivo', help='Caminho do .xlsx')
        parser.add_argument('--aplicar', action='store_true', help='Grava de verdade')
        parser.add_argument('--sobrescrever', action='store_true', help='Troca campos já preenchidos')

    def handle(self, *args, **o):
        try:
            with open(o['arquivo'], 'rb') as f:
                rel = imp.importar_historico(f.read(), aplicar=o['aplicar'], sobrescrever=o['sobrescrever'])
        except (OSError, ErroPlanilhaMetrologia) as exc:
            raise CommandError(str(exc))
        if not o['aplicar']:
            self.stdout.write(self.style.WARNING('SIMULAÇÃO - nada foi gravado (use --aplicar).'))
        self.stdout.write(imp.resumo_historico_texto(rel))
        for d in rel['datas_trocadas']:
            self.stdout.write(f"  data trocada {d['tag']} cert {d['certificado']}: planilha={d['data_planilha']} sistema={d['data_sistema']}")
        for d in rel['sem_correspondencia']:
            self.stdout.write(f"  sem correspondência {d['tag']} cert {d['certificado']} {d['data']}")
