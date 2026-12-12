"""Recomprime os PDFs de certificados já armazenados (HistoricoCalibracao e ArquivoPadrao).

Uso:
    python manage.py comprimir_certificados            # simulação (não altera nada)
    python manage.py comprimir_certificados --aplicar  # grava os PDFs menores

Ordem segura (certificados são registros de calibração): o PDF menor é gravado com outro nome,
conferido (tamanho e número de páginas), o registro passa a apontar para ele e só então o arquivo
antigo é apagado — e apenas se nenhum outro registro o usar. Qualquer falha antes disso deixa o
original intacto. Só substitui quando o resultado fica menor.
"""
import io

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from metrologia.models import ArquivoPadrao, HistoricoCalibracao
from shared.arquivos_db import nome_em_uso
from shared.utils.pdf_compress import comprimir_pdf

try:  # mesmo critério de shared.utils.pdf_compress
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    from PyPDF2 import PdfReader


def _paginas(dados):
    return len(PdfReader(io.BytesIO(dados)).pages)


class Command(BaseCommand):
    help = 'Recomprime PDFs de certificados existentes para reduzir o espaço ocupado.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Grava os arquivos comprimidos (padrão: simulação).')
        parser.add_argument('--dpi', type=int, default=150)
        parser.add_argument('--qualidade', type=int, default=60)
        parser.add_argument('--limite', type=int, default=0, help='Processa no máximo N arquivos (0 = todos).')

    def _substituir(self, modelo, obj, campo, f, novo):
        """Troca o arquivo de ``obj.campo`` pelo conteúdo ``novo`` sem nunca ficar sem arquivo."""
        storage, nome_antigo = f.storage, f.name
        nome_novo = storage.save(nome_antigo, ContentFile(novo))  # nome distinto: não toca no antigo
        try:
            if storage.size(nome_novo) != len(novo):
                raise OSError('tamanho gravado difere do enviado')
            # update(): só troca o ponteiro, sem save()/signals e sem recomprimir de novo
            modelo.objects.filter(pk=obj.pk).update(**{campo: nome_novo})
        except Exception:
            storage.delete(nome_novo)  # desfaz: o original continua valendo
            raise
        if nome_novo != nome_antigo and not nome_em_uso(nome_antigo):
            storage.delete(nome_antigo)

    def handle(self, *args, aplicar=False, dpi=150, qualidade=60, limite=0, **opts):
        total_antes = total_depois = processados = falhas = 0
        alvos = [
            (HistoricoCalibracao, 'certificado'),
            (HistoricoCalibracao, 'certificado_carimbado'),
            (ArquivoPadrao, 'arquivo'),
        ]
        for modelo, campo in alvos:
            qs = modelo.objects.exclude(**{campo: ''}).exclude(**{f'{campo}__isnull': True})
            for obj in qs.iterator():
                if limite and processados >= limite:
                    break
                f = getattr(obj, campo)
                if not f.name.lower().endswith('.pdf'):
                    continue
                processados += 1
                try:
                    with f.storage.open(f.name, 'rb') as fh:
                        dados = fh.read()
                except Exception as e:
                    falhas += 1
                    self.stderr.write(f'[{modelo.__name__} {obj.pk}] não foi possível ler {f.name}: {e}')
                    continue
                total_antes += len(dados)
                novo = comprimir_pdf(dados, dpi_max=dpi, qualidade=qualidade)
                if len(novo) >= len(dados):
                    total_depois += len(dados)
                    continue
                try:
                    if _paginas(novo) != _paginas(dados):
                        raise ValueError('número de páginas mudou')
                except Exception as e:
                    falhas += 1
                    total_depois += len(dados)
                    self.stderr.write(f'[{modelo.__name__} {obj.pk}] PDF comprimido rejeitado ({e}); original mantido.')
                    continue
                total_depois += len(novo)
                self.stdout.write(f'{modelo.__name__} {obj.pk} {campo}: {len(dados)//1024} KB -> {len(novo)//1024} KB')
                if aplicar:
                    try:
                        self._substituir(modelo, obj, campo, f, novo)
                    except Exception as e:
                        falhas += 1
                        total_depois += len(dados) - len(novo)  # não reduziu
                        self.stderr.write(f'[{modelo.__name__} {obj.pk}] falha ao substituir ({e}); original mantido.')
        self.stdout.write(self.style.SUCCESS(
            f'Total: {total_antes/1048576:.1f} MB -> {total_depois/1048576:.1f} MB '
            f'({"APLICADO" if aplicar else "simulação; use --aplicar para gravar"}) | falhas: {falhas}'))
