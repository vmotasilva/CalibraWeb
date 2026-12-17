# -*- coding: utf-8 -*-
"""
Cache das estatísticas de treinamento por colaborador (vigentes / pendentes / última data).

O cálculo (``rh.views.views._calcular_treinamento_stats``) lê perfis, grupos, subgrupos, procedimentos e o resumo dos
registros de treinamento; ~2.000 linhas a cada chamada. A lista de RH o repete a cada clique de filtro
(``/rh/api/colaboradores-filtrados/``) e a cada abertura de ``/rh/``.

Agora cada colaborador tem sua própria chave no cache compartilhado (Redis), e só os que faltam são calculados.

- TTL: ``TREINAMENTO_STATS_CACHE_SEGUNDOS`` (padrão 600; ``0`` desliga).
- Invalidação: ``post_save``/``post_delete`` de registros de treinamento, perfis, grupos, subgrupos, procedimentos e
  vínculos colaborador-perfil, e ``m2m_changed`` das relações entre eles, trocam uma versão global. Gravações em lote
  que não disparam signals (``bulk_*``, ``QuerySet.update``) só aparecem depois do TTL.
- Sem cache compartilhado (memória local por processo nos testes/desenvolvimento) o cache fica desligado.
"""
import logging
import os

from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save

logger = logging.getLogger(__name__)

_VERSAO = "trein:stats:versao"
_PREFIXO = "trein:stats:c:"


def _ttl():
    try:
        return int(os.environ.get("TREINAMENTO_STATS_CACHE_SEGUNDOS", "600"))
    except ValueError:
        return 600


def _compartilhado():
    return _ttl() > 0 and hasattr(getattr(cache, "client", None), "get_client")


def obter(colaborador_ids, calcular):
    """``{colaborador_id: stats}`` usando o cache; ``calcular(ids_que_faltam)`` devolve o mesmo formato."""
    ids = [int(c) for c in (colaborador_ids or []) if c is not None]
    if not ids or not _compartilhado():
        return calcular(ids)

    chaves = {cid: f"{_PREFIXO}{cid}" for cid in ids}
    lidos = cache.get_many([_VERSAO, *chaves.values()])  # um único comando (MGET)
    versao = lidos.get(_VERSAO) or 0

    resultado, faltam = {}, []
    for cid, chave in chaves.items():
        guardado = lidos.get(chave)
        if guardado and guardado.get("v") == versao:
            resultado[cid] = guardado["s"]
        else:
            faltam.append(cid)

    if faltam:
        novos = calcular(faltam)
        resultado.update(novos)
        try:
            cache.set_many({chaves[cid]: {"v": versao, "s": novos[cid]} for cid in faltam if cid in novos}, _ttl())
        except Exception:
            logger.debug("treinamento_stats_cache: falha ao gravar", exc_info=True)
    return resultado


def invalidar_tudo(*args, **kwargs):
    try:
        cache.set(_VERSAO, (cache.get(_VERSAO) or 0) + 1, None)
    except Exception:
        logger.debug("treinamento_stats_cache: falha ao invalidar", exc_info=True)


def conectar_invalidacao():
    from procedures.models import (
        ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, RegistroTreinamento, SubGrupoTreinamento,
    )

    modelos = (ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, RegistroTreinamento, SubGrupoTreinamento)
    for modelo in modelos:
        post_save.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"treinstats_save_{modelo.__name__}")
        post_delete.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"treinstats_del_{modelo.__name__}")
        for campo in modelo._meta.many_to_many:
            through = campo.remote_field.through
            m2m_changed.connect(
                invalidar_tudo, sender=through, weak=False, dispatch_uid=f"treinstats_m2m_{modelo.__name__}_{campo.name}"
            )
