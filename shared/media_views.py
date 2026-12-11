"""Entrega de arquivos guardados no banco (ver shared.storage.DatabaseStorage)."""
import mimetypes

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.utils.cache import get_conditional_response
from django.utils.http import http_date

from shared.storage import DatabaseStorage


@login_required
def servir_media(request, path):
    """Serve /media/<path> com ETag/Last-Modified.

    Só os metadados são lidos primeiro (sem o blob): numa requisição condicional que
    ainda vale, responde 304 sem tocar no conteúdo, economizando egress do banco.
    O ETag muda quando o arquivo é regravado (``criado_em`` é ``auto_now``).
    """
    from shared.models import ArquivoBinario

    meta = ArquivoBinario.objects.filter(nome=path).values("criado_em", "tamanho").first()
    if meta is None:
        raise Http404("Arquivo não encontrado")
    ts = int(meta["criado_em"].timestamp())
    etag = f'"{meta["tamanho"]}-{ts}"'
    resposta = get_conditional_response(request, etag=etag, last_modified=ts)
    if resposta is None:
        tipo = mimetypes.guess_type(path)[0] or "application/octet-stream"
        resposta = FileResponse(DatabaseStorage().open(path), content_type=tipo)
    resposta["ETag"] = etag
    resposta["Last-Modified"] = http_date(ts)
    resposta["Cache-Control"] = "private, max-age=300, must-revalidate"
    return resposta
