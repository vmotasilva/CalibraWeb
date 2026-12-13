"""Compressor de PDF e imagens (ferramenta auxiliar).

Nada é gravado: os arquivos só existem em memória durante a requisição (PDF) ou nem chegam ao
servidor (imagens são reduzidas no próprio navegador).
"""
import re
import unicodedata

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.uploadhandler import MemoryFileUploadHandler
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST

from shared.utils.pdf_compress import comprimir_pdf

# nível -> (dpi máximo das imagens do PDF, qualidade JPEG)
NIVEIS_PDF = {
    "leve": (200, 75),
    "equilibrado": (150, 60),
    "forte": (110, 45),
}
NIVEL_PADRAO = "equilibrado"
# A Vercel recusa corpos de requisição acima de 4,5 MB; o limite é configurável (COMPRESSOR_MAX_PDF_MB).
MAX_PDF_MB_PADRAO = 4


def _max_pdf_bytes():
    return int(float(getattr(settings, "COMPRESSOR_MAX_PDF_MB", MAX_PDF_MB_PADRAO)) * 1024 * 1024)


def _nome_seguro(nome):
    base = re.sub(r"\.pdf$", "", (nome or "documento").rsplit("/", 1)[-1], flags=re.I)
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "documento"
    return f"{base[:80]}_comprimido.pdf"


@login_required
def pagina(request):
    return render(request, "compressor/pagina.html", {
        "max_pdf_mb": _max_pdf_bytes() / 1024 / 1024,
        "nivel_padrao": NIVEL_PADRAO,
    })


class _UploadSoEmMemoria(MemoryFileUploadHandler):
    """Mantém o arquivo sempre em memória.

    O manipulador padrão só age até FILE_UPLOAD_MAX_MEMORY_SIZE (2,5 MB); acima disso o Django gravaria um
    arquivo temporário em disco. Aqui o tamanho já é limitado antes (COMPRESSOR_MAX_PDF_MB).
    """

    def handle_raw_input(self, input_data, META, content_length, boundary, encoding=None):
        self.activated = True
        super().handle_raw_input(input_data, META, content_length, boundary, encoding)
        self.activated = True


@csrf_exempt
def api_pdf(request):
    """Recebe um PDF e devolve a versão comprimida, sem gravar em disco nem no banco.

    O manipulador de upload só em memória precisa ser definido antes de a requisição ser lida; por isso a
    verificação de CSRF (que lê o corpo) fica na função interna.
    """
    # Recusa antes de ler o corpo (que ficaria todo na memória): margem para o restante do multipart.
    if int(request.META.get("CONTENT_LENGTH") or 0) > _max_pdf_bytes() + 64 * 1024:
        return JsonResponse({"erro": f"O PDF excede o limite de {_max_pdf_bytes() / 1024 / 1024:.0f} MB."}, status=413)
    request.upload_handlers = [_UploadSoEmMemoria(request)]
    return _api_pdf(request)


@csrf_protect
@login_required
@require_POST
def _api_pdf(request):
    arquivo = request.FILES.get("arquivo")
    if not arquivo:
        return JsonResponse({"erro": "Envie um arquivo PDF."}, status=400)
    if arquivo.size > _max_pdf_bytes():
        return JsonResponse({"erro": f"O PDF excede o limite de {_max_pdf_bytes() / 1024 / 1024:.0f} MB."}, status=413)
    dados = arquivo.read()
    if not dados.lstrip()[:5] == b"%PDF-":
        return JsonResponse({"erro": "O arquivo não é um PDF válido."}, status=400)
    dpi, qualidade = NIVEIS_PDF.get(request.POST.get("nivel"), NIVEIS_PDF[NIVEL_PADRAO])
    comprimido = comprimir_pdf(dados, dpi_max=dpi, qualidade=qualidade)
    resposta = HttpResponse(comprimido, content_type="application/pdf")
    resposta["Content-Disposition"] = f'attachment; filename="{_nome_seguro(arquivo.name)}"'
    resposta["X-Tamanho-Original"] = str(len(dados))
    resposta["X-Tamanho-Final"] = str(len(comprimido))
    resposta["Cache-Control"] = "no-store"
    return resposta
