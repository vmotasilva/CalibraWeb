from django.core.management.base import BaseCommand, CommandError

from metrologia.services import importacao_planilha_service as imp
from metrologia.services.planilha_controle_service import ErroPlanilhaMetrologia


class Command(BaseCommand):
    help = ('Corrige datas de calibração com dia e mês invertidos, tomando a planilha FOR.139 como '
            'referência (casa por código + certificado). Sem --aplicar apenas simula.')

    def add_arguments(self, parser):
        parser.add_argument('arquivo', help='Caminho do .xlsx')
        parser.add_argument('--aplicar', action='store_true', help='Grava de verdade')

    def handle(self, *args, **o):
        try:
            with open(o['arquivo'], 'rb') as f:
                rel = imp.corrigir_datas_invertidas(f.read(), aplicar=o['aplicar'])
        except (OSError, ErroPlanilhaMetrologia) as exc:
            raise CommandError(str(exc))
        if not o['aplicar']:
            self.stdout.write(self.style.WARNING('SIMULAÇÃO - nada foi gravado (use --aplicar).'))
        self.stdout.write(imp.resumo_datas_texto(rel))
        for c in rel['corrigidas']:
            a, d = c['antes'], c['depois']
            self.stdout.write(f"  {c['tag']} cert {c['certificado']}: calibração {a['data_calibracao']} -> {d['data_calibracao']}; "
                              f"avaliação {a['data_aprovacao']} -> {d['data_aprovacao']}; próxima {a['proxima_calibracao']} -> {d['proxima_calibracao']}")
        for c in rel['puladas']:
            self.stdout.write(f"  pulada {c['tag']} cert {c['certificado']}: {c['motivo']}")
