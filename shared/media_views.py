"""Entrega de arquivos guardados no banco ou no Supabase Storage (/media/...), só para usuários logados."""
import mimetypes
from email.utils import parsedate_to_datetime

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.utils.cache import get_conditional_response
from django.utils.http import http_date

from shared.storage import DatabaseStorage
from shared.supabase_storage import SupabaseStorage

CACHE_CONTROL = "private, max-age=300, must-revalidate"


def _meta_banco(path):
    """(storage, etag, ts) lendo só os metadados (sem o blob)."""
    from shared.models import ArquivoBinario

    meta = ArquivoBinario.objects.filter(nome=path).values("criado_em", "tamanho").first()
    if meta is None:
        return None
    ts = int(meta["criado_em"].timestamp())
    return DatabaseStorage(), f'"{meta["tamanho"]}-{ts}"', ts


def _meta_supabase(path):
    storage = SupabaseStorage()
    meta = storage.metadados(path)
    if meta is None:
        return None
    etag = meta["etag"] or f'"{meta["size"]}"'
    if not etag.startswith(('"', "W/")):
        etag = f'"{etag}"'
    ts = None
    if meta["last_modified"]:
        try:
            ts = int(parsedate_to_datetime(meta["last_modified"]).timestamp())
        except (TypeError, ValueError):
            ts = None
    return storage, etag, ts


@login_required
def servir_media(request, path):
    """Serve /media/<path> com ETag/Last-Modified.

    Só os metadados são lidos primeiro (sem o conteúdo): numa requisição condicional que
    ainda vale, responde 304 sem baixar o arquivo, economizando egress.
    """
    usa_supabase = getattr(settings, "DEFAULT_FILE_STORAGE", "").endswith("SupabaseStorage")
    achado = (_meta_supabase if usa_supabase else _meta_banco)(path)
    if achado is None:
        raise Http404("Arquivo não encontrado")
    storage, etag, ts = achado
    resposta = get_conditional_response(request, etag=etag, last_modified=ts)
    if resposta is None:
        tipo = mimetypes.guess_type(path)[0] or "application/octet-stream"
        try:
            resposta = FileResponse(storage.open(path), content_type=tipo)
        except FileNotFoundError:
            raise Http404("Arquivo não encontrado")
    resposta["ETag"] = etag
    if ts is not None:
        resposta["Last-Modified"] = http_date(ts)
    resposta["Cache-Control"] = CACHE_CONTROL
    return resposta
