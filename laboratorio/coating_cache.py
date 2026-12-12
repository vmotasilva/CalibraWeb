"""Cache curto do histórico de manutenção por máquina (tela de coating).

A tela refaz, a cada abertura, o histórico completo de lotes e manutenções de cada máquina para calcular os
contadores e alertas dos ciclos (centenas de linhas por máquina). Guardamos o resultado por poucos minutos.

- TTL: ``COATING_HISTORICO_CACHE_SEGUNDOS`` (padrão 120; 0 desliga o cache).
- Invalidação: qualquer gravação/exclusão de lote, manutenção, resposta de checklist, ciclo ou item de ciclo
  troca a "versão" global. Com cache em memória local (sem REDIS_URL) isso vale só para a instância que gravou;
  nas demais o dado pode ficar até o TTL desatualizado.
- A chave inclui a configuração dos ciclos ativos, então editar um ciclo já muda a chave.
"""
import hashlib
import time

from django.conf import settings
from django.core.cache import cache

_VERSAO = "coating:hist:versao"


def _ttl():
    return int(getattr(settings, "COATING_HISTORICO_CACHE_SEGUNDOS", 120))


def invalidar(*args, **kwargs):
    """Troca a versão global (aceita a assinatura dos sinais do Django)."""
    try:
        cache.set(_VERSAO, time.time_ns(), None)
    except Exception:
        pass


def _assinatura_ciclos(ciclos):
    partes = [
        (c.id, c.criterio, c.limite_lotes, c.tipo, str(c.valor_minimo), str(c.valor_maximo), c.ordem)
        for c in ciclos
    ]
    return hashlib.sha1(repr(partes).encode()).hexdigest()[:12]


def obter(maquina, ciclos, calcular):
    """Devolve ``calcular(maquina, ciclos)``, reaproveitando o resultado dentro do TTL."""
    ttl = _ttl()
    if ttl <= 0:
        return calcular(maquina, ciclos)
    try:
        chave = f"coating:hist:{cache.get(_VERSAO, 0)}:{maquina.id}:{_assinatura_ciclos(ciclos)}"
        resultado = cache.get(chave)
    except Exception:
        return calcular(maquina, ciclos)
    if resultado is None:
        resultado = calcular(maquina, ciclos)
        try:
            cache.set(chave, resultado, ttl)
        except Exception:
            pass
    return resultado


def conectar_invalidacao():
    from django.db.models.signals import post_delete, post_save

    from .models import (
        CicloManutencaoCoating,
        ItemChecklistCiclo,
        ManutencaoRealizadaCoating,
        RegistroCoating,
        RespostaChecklistManutencao,
    )

    for modelo in (RegistroCoating, ManutencaoRealizadaCoating, RespostaChecklistManutencao,
                   CicloManutencaoCoating, ItemChecklistCiclo):
        post_save.connect(invalidar, sender=modelo, dispatch_uid=f"coating_hist_save_{modelo.__name__}")
        post_delete.connect(invalidar, sender=modelo, dispatch_uid=f"coating_hist_del_{modelo.__name__}")
