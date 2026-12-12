"""Campo de texto base64 que pode guardar o conteúdo no Supabase Storage em vez do banco.

Para o resto do código ele é um ``TextField`` comum: ``obj.arquivo_base64 = "<base64>"`` e
``base64.b64decode(obj.arquivo_base64)`` continuam valendo. A diferença está só na coluna:

* Com Supabase Storage ativo (ver ``config/settings.py``), ao salvar, o conteúdo vai para o
  bucket e a coluna guarda só uma referência curta (``sbref:<chave>``). A leitura baixa o
  conteúdo sob demanda (uma vez por instância) — ``defer()`` continua evitando o custo.
* Sem Supabase, nada muda: o conteúdo fica na coluna como sempre.
* Valores antigos (base64 inline) e referências convivem; a migração pode ser gradual e repetida
  (``manage.py externalizar_base64``).

Atenção: ``values()``/``values_list()``/``filter()`` enxergam a coluna crua (a referência).
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models.query_utils import DeferredAttribute

MARCADOR = "sbref:"
_CACHE = "_cache_base64"


def externalizar_ativo():
    return getattr(settings, "DEFAULT_FILE_STORAGE", "").endswith("SupabaseStorage")


def eh_referencia(valor):
    return isinstance(valor, str) and valor.startswith(MARCADOR)


def chave_da_referencia(valor):
    return valor[len(MARCADOR):]


def _storage():
    from shared.supabase_storage import SupabaseStorage
    return SupabaseStorage()


class _Descritor(DeferredAttribute):
    """Descritor de dados: devolve o conteúdo (baixando sob demanda) quando a coluna é uma referência."""

    def __get__(self, instance, cls=None):
        if instance is None:
            return self
        nome = self.field.attname
        if nome not in instance.__dict__:
            super().__get__(instance, cls)  # campo adiado (defer): carrega a coluna do banco
        cru = instance.__dict__.get(nome)
        if not eh_referencia(cru):
            return cru
        cache = instance.__dict__.setdefault(_CACHE, {})
        if cru not in cache:
            cache[cru] = _storage().baixar(chave_da_referencia(cru)).decode("utf-8")
        return cache[cru]

    def __set__(self, instance, valor):
        instance.__dict__[self.field.attname] = valor


class ArquivoBase64Field(models.TextField):
    descriptor_class = _Descritor

    def pre_save(self, model_instance, add):
        d = model_instance.__dict__
        cru = d.get(self.attname, "")
        if cru and not eh_referencia(cru) and externalizar_ativo():
            meta = model_instance._meta
            chave = f"base64/{meta.app_label}_{meta.model_name}/{self.name}/{uuid.uuid4().hex}.b64"
            _storage().enviar(chave, cru.encode("utf-8"))
            ref = MARCADOR + chave
            d.setdefault(_CACHE, {})[ref] = cru  # evita baixar de volta o que acabamos de enviar
            d[self.attname] = ref
            return ref
        return cru
