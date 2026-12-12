"""Recomprime os PDFs de certificados já armazenados (HistoricoCalibracao e ArquivoPadrao).

Uso:
    python manage.py comprimir_certificados            # simulação (não altera nada)
    python manage.py comprimir_certificados --aplicar  # grava os PDFs menores
Só substitui um arquivo quando o resultado fica menor; o nome/caminho do arquivo é mantido.
"""
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from metrologia.models import ArquivoPadrao, HistoricoCalibracao
from shared.utils.pdf_compress import comprimir_pdf


class Command(BaseCommand):
    help = 'Recomprime PDFs de certificados existentes para reduzir o espaço ocupado.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Grava os arquivos comprimidos (padrão: simulação).')
        parser.add_argument('--dpi', type=int, default=150)
        parser.add_argument('--qualidade', type=int, default=60)

    def handle(self, *args, aplicar=False, dpi=150, qualidade=60, **opts):
        total_antes = total_depois = 0
        alvos = [
            (HistoricoCalibracao, 'certificado'),
            (HistoricoCalibracao, 'certificado_carimbado'),
            (ArquivoPadrao, 'arquivo'),
        ]
        for modelo, campo in alvos:
            for obj in modelo.objects.exclude(**{campo: ''}).exclude(**{f'{campo}__isnull': True}).iterator():
                f = getattr(obj, campo)
                if not f.name.lower().endswith('.pdf'):
                    continue
                try:
                    with f.storage.open(f.name, 'rb') as fh:
                        dados = fh.read()
                except Exception as e:
                    self.stderr.write(f'[{modelo.__name__} {obj.pk}] não foi possível ler {f.name}: {e}')
                    continue
                novo = comprimir_pdf(dados, dpi_max=dpi, qualidade=qualidade)
                total_antes += len(dados)
                total_depois += min(len(novo), len(dados))
                if len(novo) < len(dados):
                    self.stdout.write(f'{modelo.__name__} {obj.pk} {campo}: {len(dados)//1024} KB -> {len(novo)//1024} KB')
                    if aplicar:
                        f.storage.delete(f.name)
                        f.storage.save(f.name, ContentFile(novo))
        self.stdout.write(self.style.SUCCESS(
            f'Total: {total_antes/1048576:.1f} MB -> {total_depois/1048576:.1f} MB '
            f'({"APLICADO" if aplicar else "simulação; use --aplicar para gravar"})'))
