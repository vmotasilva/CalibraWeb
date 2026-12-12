"""Storage de arquivos no Supabase Storage (API REST), sem dependências externas.

Ativado por variáveis de ambiente (ver config/settings.py):
  SUPABASE_URL                 ex.: https://<projeto>.supabase.co
  SUPABASE_SERVICE_ROLE_KEY    chave service_role (SECRETA: só no servidor, nunca no código)
  SUPABASE_STORAGE_BUCKET      bucket PRIVADO

O arquivo é entregue ao usuário pela view /media/ (shared.media_views), que exige login.
O nome guardado no banco (FileField) não muda; só a chave no bucket é normalizada quando
tem caracteres que o Supabase não aceita (ver ``chave``).
"""
import hashlib
import mimetypes
import os
import re
import unicodedata
import urllib.error
import urllib.request
from io import BytesIO
from urllib.parse import quote

from django.core.files.base import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

_CHAVE_SEGURA = re.compile(r"^[A-Za-z0-9._/-]+$")
TIMEOUT = 30


class SupabaseStorageError(OSError):
    pass


def _http(method, url, data=None, headers=None, timeout=TIMEOUT):
    """(status, headers, corpo). Não levanta exceção por status HTTP de erro."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - URL vem de configuração
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()
    except urllib.error.URLError as exc:
        raise SupabaseStorageError(f"Falha de rede no Supabase Storage: {exc.reason}") from exc


def chave(nome):
    """Chave do objeto no bucket. Nomes com acento/espaço/símbolos são normalizados de forma
    determinística (ASCII + hash curto), pois o Supabase rejeita esses caracteres em chaves."""
    nome = nome.lstrip("/")
    if _CHAVE_SEGURA.match(nome):
        return nome
    base, ext = os.path.splitext(nome)
    ascii_ = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    ascii_ = re.sub(r"[^A-Za-z0-9._/-]+", "_", ascii_).strip("_") or "arquivo"
    ext = re.sub(r"[^A-Za-z0-9.]+", "", unicodedata.normalize("NFKD", ext).encode("ascii", "ignore").decode("ascii"))
    sufixo = hashlib.sha1(nome.encode("utf-8")).hexdigest()[:8]  # nosec B324 - não é uso criptográfico
    return f"{ascii_}-{sufixo}{ext}"


@deconstructible
class SupabaseStorage(Storage):
    def __init__(self, url=None, key=None, bucket=None):
        self._url = url
        self._key = key
        self._bucket = bucket

    # -- configuração (lida na hora do uso, para não falhar no import) ------------------
    def _cfg(self):
        url = (self._url or os.environ.get("SUPABASE_URL", "")).rstrip("/")
        key = self._key or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        bucket = self._bucket or os.environ.get("SUPABASE_STORAGE_BUCKET", "")
        if not (url and key and bucket):
            raise SupabaseStorageError(
                "Supabase Storage não configurado: defina SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY e SUPABASE_STORAGE_BUCKET."
            )
        return url, key, bucket

    def _req(self, method, caminho, nome=None, data=None, headers=None):
        url, key, bucket = self._cfg()
        alvo = f"{url}/storage/v1/{caminho}"
        if nome is not None:
            alvo = f"{url}/storage/v1/{caminho}/{bucket}/{quote(chave(nome), safe='/')}"
        h = {"Authorization": f"Bearer {key}", "apikey": key}
        h.update(headers or {})
        return _http(method, alvo, data=data, headers=h)

    # -- API pública do Storage do Django ------------------------------------------------
    def enviar(self, nome, dados, upsert=True):
        tipo = mimetypes.guess_type(nome)[0] or "application/octet-stream"
        status, _, corpo = self._req(
            "POST", "object", nome, data=dados,
            headers={"Content-Type": tipo, "x-upsert": "true" if upsert else "false"},
        )
        if status not in (200, 201):
            raise SupabaseStorageError(f"Upload recusado pelo Supabase ({status}): {corpo[:200]!r}")

    def metadados(self, nome):
        """{'size', 'etag', 'last_modified'} do objeto, ou None se não existir."""
        status, cab, _ = self._req("HEAD", "object/authenticated", nome)
        if status != 200:
            if status in (400, 404):
                return None
            raise SupabaseStorageError(f"Supabase respondeu {status} ao consultar {nome!r}")
        return {
            "size": int(cab.get("Content-Length") or 0),
            "etag": cab.get("ETag") or "",
            "last_modified": cab.get("Last-Modified") or "",
        }

    def baixar(self, nome):
        status, _, corpo = self._req("GET", "object/authenticated", nome)
        if status in (400, 404):
            raise FileNotFoundError(nome)
        if status != 200:
            raise SupabaseStorageError(f"Supabase respondeu {status} ao baixar {nome!r}")
        return corpo

    def _open(self, name, mode="rb"):
        return File(BytesIO(self.baixar(name)), name=os.path.basename(name))

    def _save(self, name, content):
        content.seek(0)
        self.enviar(name, content.read())
        return name

    def exists(self, name):
        return self.metadados(name) is not None

    def delete(self, name):
        status, _, corpo = self._req("DELETE", "object", name)
        if status not in (200, 204, 400, 404):
            raise SupabaseStorageError(f"Supabase recusou apagar {name!r} ({status}): {corpo[:200]!r}")

    def size(self, name):
        meta = self.metadados(name)
        if meta is None:
            raise FileNotFoundError(name)
        return meta["size"]

    def url(self, name):
        return "/media/" + name.lstrip("/")

    def listdir(self, path):
        import json
        prefixo = path.strip("/")
        corpo = json.dumps({"prefix": chave(prefixo) if prefixo else "", "limit": 1000}).encode()
        status, _, resp = self._listar(corpo)
        if status != 200:
            raise SupabaseStorageError(f"Supabase respondeu {status} ao listar {path!r}")
        itens = json.loads(resp or b"[]")
        pastas = sorted(i["name"] for i in itens if i.get("id") is None)
        arquivos = sorted(i["name"] for i in itens if i.get("id") is not None)
        return pastas, arquivos

    def _listar(self, corpo):
        url, key, bucket = self._cfg()
        return _http("POST", f"{url}/storage/v1/object/list/{bucket}", data=corpo,
                     headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": "application/json"})
