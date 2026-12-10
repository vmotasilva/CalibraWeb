"""Lista os registros de calibração cujo certificado não teve upload realizado
(sem arquivo, ou com nome de arquivo gravado que não existe no storage) e não têm link externo."""
from django.core.management.base import BaseCommand

from metrologia.models import HistoricoCalibracao


class Command(BaseCommand):
    help = "Lista certificados pendentes de upload. Com --limpar, zera os nomes de arquivo que não existem no storage."

    def add_arguments(self, parser):
        parser.add_argument('--limpar', action='store_true',
                            help='Remove a referência a arquivos inexistentes (não apaga nada do storage).')

    def handle(self, *args, **opts):
        qs = HistoricoCalibracao.objects.select_related('instrumento').order_by('instrumento__tag', '-data_calibracao')
        total = quebrados = 0
        for h in qs:
            if not h.certificado_pendente_upload:
                continue
            total += 1
            if h.certificado_upload_quebrado:
                quebrados += 1
                if opts['limpar']:
                    HistoricoCalibracao.objects.filter(pk=h.pk).update(certificado=None, certificado_carimbado=None)
            tag = h.instrumento.tag if h.instrumento_id else '-'
            self.stdout.write(f"{tag}\t{h.data_calibracao}\t{h.numero_certificado}\t"
                              f"{'arquivo ausente' if h.certificado_upload_quebrado else 'sem arquivo/link'}")
        self.stdout.write(self.style.SUCCESS(f"{total} pendente(s) de upload ({quebrados} com arquivo registrado mas ausente)."))
