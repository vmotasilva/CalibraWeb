# -*- coding: utf-8 -*-
"""
Conteúdo (base64) dos templates de documentos de treinamento, com cache.

Cada template (.xlsx) pesa ~760 KB e era relido do banco inteiro a cada geração de lista de presença, exportação de
treinamentos ou tela de controle (~390 leituras = ~290 MB de egress em 5 semanas, para só 5 linhas).

Agora as consultas usam ``defer('arquivo_base64')`` e o conteúdo vem daqui, guardado por ``(id, atualizado_em)``:
- na própria instância do app (memória, no máximo ``_MAX_LOCAL`` templates) e
- no cache compartilhado (Redis), quando o conteúdo cabe no limite de ~1 MB por registro da Upstash.

Como ``atualizado_em`` muda a cada ``save()``, trocar o arquivo ou o mapeamento troca a chave: não precisa de signal.
``TREINAMENTO_TEMPLATE_CACHE_SEGUNDOS`` (padrão 86400; ``0`` desliga).
"""
import logging
import os

from django.core.cache import cache

logger = logging.getLogger(__name__)

_MAX_LOCAL = 8
_LIMITE_REDIS = 900_000  # bytes; a Upstash (plano grátis) recusa registros acima de ~1 MB
_local = {}


def _ttl():
    try:
        return int(os.environ.get("TREINAMENTO_TEMPLATE_CACHE_SEGUNDOS", "86400"))
    except ValueError:
        return 86400


def _chave(template):
    momento = getattr(template, "atualizado_em", None)
    carimbo = int(momento.timestamp() * 1_000_000) if momento else 0
    return f"trein:tpl:{template.pk}:{carimbo}"


def conteudo_base64(template):
    """Base64 do template ('' se não houver), lendo do banco só quando o cache não tem."""
    if template is None:
        return ""
    if "arquivo_base64" in template.__dict__:  # já carregado (ou acabou de ser atribuído): não há o que economizar
        return template.arquivo_base64 or ""
    ttl = _ttl()
    chave = _chave(template)
    if ttl > 0:
        if chave in _local:
            return _local[chave]
        try:
            valor = cache.get(chave)
        except Exception:
            valor = None
        if valor:
            _guardar_local(chave, valor)
            return valor
    valor = template.arquivo_base64 or ""  # carrega a coluna adiada (consulta ao banco)
    if ttl > 0 and valor:
        _guardar_local(chave, valor)
        if len(valor) <= _LIMITE_REDIS:
            try:
                cache.set(chave, valor, ttl)
            except Exception:
                logger.debug("template_cache: falha ao gravar", exc_info=True)
    return valor


def _guardar_local(chave, valor):
    if len(_local) >= _MAX_LOCAL:
        _local.pop(next(iter(_local)))
    _local[chave] = valor


def limpar_local():
    _local.clear()
