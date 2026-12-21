# -*- coding: utf-8 -*-
"""
Cache das respostas usadas nos gráficos de ``registros_por_modelo``.

A tela lê todas as respostas do modelo no período (milhares de linhas) só para contar/agrupar nos gráficos, e
repete isso a cada abertura ou troca de filtro. Guardamos as tuplas ``(pergunta_id, valor, data_auditoria)`` no cache
compartilhado (Redis), com a chave derivada do SQL final da consulta (cobre período, tópico e demais filtros).

- TTL: ``AUDITORIA_RESPOSTAS_CACHE_SEGUNDOS`` (padrão 900; ``0`` desliga).
- Invalidação: ``post_save``/``post_delete`` de respostas, registros e perguntas trocam uma versão global.
  Gravações em lote sem signals só aparecem depois do TTL.
- Sem cache compartilhado (memória local nos testes/desenvolvimento) o cache fica desligado.
"""
import hashlib
import logging
import os
from types import SimpleNamespace

from django.core.cache import cache
from django.db.models.signals import post_delete, post_save

logger = logging.getLogger(__name__)

_VERSAO = "aud:resp:versao"
MAX_LINHAS = 40_000  # acima disso o valor passaria de ~1 MB (limite por registro do Upstash)


def _ttl():
    try:
        return int(os.environ.get("AUDITORIA_RESPOSTAS_CACHE_SEGUNDOS", "900"))
    except ValueError:
        return 900


def _compartilhado():
    return _ttl() > 0 and hasattr(getattr(cache, "client", None), "get_client")


def _como_objetos(linhas):
    return [
        SimpleNamespace(pergunta_id=p, valor=v, registro=SimpleNamespace(data_auditoria=d))
        for p, v, d in linhas
    ]


def obter(queryset):
    """Respostas do ``queryset`` como objetos leves (``pergunta_id``, ``valor``, ``registro.data_auditoria``)."""

    def _ler():
        return [(r.pergunta_id, r.valor, r.registro.data_auditoria) for r in queryset]

    if not _compartilhado():
        return _como_objetos(_ler())
    try:
        versao = cache.get(_VERSAO) or 0
        chave = f"aud:resp:{versao}:{hashlib.sha1(str(queryset.query).encode()).hexdigest()}"
        linhas = cache.get(chave)
    except Exception:
        return _como_objetos(_ler())
    if linhas is None:
        linhas = _ler()
        if len(linhas) <= MAX_LINHAS:
            try:
                cache.set(chave, linhas, _ttl())
            except Exception:
                logger.debug("auditoria.respostas_cache: falha ao gravar", exc_info=True)
    return _como_objetos(linhas)


def memoizar(nome, parte, calcular):
    """Resultado de ``calcular()`` guardado no cache compartilhado, atrelado à versão global (ver ``invalidar_tudo``)."""
    if not _compartilhado():
        return calcular()
    try:
        versao = cache.get(_VERSAO) or 0
        chave = f"aud:{nome}:{versao}:{hashlib.sha1(str(parte).encode()).hexdigest()}"
        valor = cache.get(chave)
    except Exception:
        return calcular()
    if valor is None:
        valor = calcular()
        try:
            cache.set(chave, valor, _ttl())
        except Exception:
            logger.debug("auditoria.respostas_cache: falha ao gravar", exc_info=True)
    return valor


def invalidar_tudo(*args, **kwargs):
    try:
        cache.set(_VERSAO, (cache.get(_VERSAO) or 0) + 1, None)
    except Exception:
        logger.debug("auditoria.respostas_cache: falha ao invalidar", exc_info=True)


def conectar_invalidacao():
    from .models import ComentarioRespostaAuditoria, PerguntaAuditoria, RegistroAuditoria, RespostaAuditoria

    for modelo in (RespostaAuditoria, RegistroAuditoria, PerguntaAuditoria, ComentarioRespostaAuditoria):
        post_save.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"audresp_save_{modelo.__name__}")
        post_delete.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"audresp_del_{modelo.__name__}")
