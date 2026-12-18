"""Cache curto do histórico de manutenção por máquina (tela de coating).

A tela refaz, a cada abertura, o histórico completo de lotes e manutenções de cada máquina para calcular os
contadores e alertas dos ciclos (centenas de linhas por máquina). Guardamos o resultado por poucos minutos.

- TTL: ``COATING_HISTORICO_CACHE_SEGUNDOS`` (padrão 21600 (6 h); 0 desliga o cache; a gravação de qualquer dado do histórico invalida).
- Invalidação: qualquer gravação/exclusão de lote, manutenção, resposta de checklist, ciclo, item de ciclo, tratamentos específicos do ciclo (M2M)
  ou data do turno
  troca a "versão" da MÁQUINA afetada, então gravar numa máquina não descarta o cache das outras. Se não for
  possível descobrir a máquina (ex.: exclusão em cascata), troca a versão global (todas as máquinas).
  Com cache em memória local (sem REDIS_URL) isso vale só para a instância que gravou; nas demais o dado
  pode ficar até o TTL desatualizado.
- A chave inclui a configuração dos ciclos ativos, então editar um ciclo já muda a chave.
"""
import hashlib
import time

from django.conf import settings
from django.core.cache import cache

_VERSAO = "coating:hist:versao"


def _chave_versao_maquina(maquina_id):
    return f"coating:hist:versao:maq:{maquina_id}"


def _ttl():
    return int(getattr(settings, "COATING_HISTORICO_CACHE_SEGUNDOS", 21600))


def invalidar(*args, **kwargs):
    """Troca a versão global, invalidando todas as máquinas (aceita a assinatura dos sinais do Django)."""
    try:
        cache.set(_VERSAO, time.time_ns(), None)
    except Exception:
        pass


def invalidar_maquina(maquina_id):
    """Troca só a versão de uma máquina. Sem ``maquina_id``, cai na invalidação global."""
    if maquina_id is None:
        return invalidar()
    try:
        cache.set(_chave_versao_maquina(maquina_id), time.time_ns(), None)
    except Exception:
        pass


def _invalidador(resolver_maquina_id):
    """Cria o receptor de sinal que invalida a máquina devolvida por ``resolver_maquina_id(instance)``."""

    def receptor(sender, instance, **kwargs):
        try:
            maquina_id = resolver_maquina_id(instance)
        except Exception:  # objeto relacionado já removido (cascata) ou inacessível
            maquina_id = None
        invalidar_maquina(maquina_id)

    return receptor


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
        chave_maq = _chave_versao_maquina(maquina.id)
        versoes = cache.get_many([_VERSAO, chave_maq])
        chave = (
            f"coating:hist:{versoes.get(_VERSAO, 0)}:{versoes.get(chave_maq, 0)}"
            f":{maquina.id}:{_assinatura_ciclos(ciclos)}"
        )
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


def obter_por_maquina(maquina_id, sufixo, calcular):
    """Guarda ``calcular()`` por máquina sob ``sufixo``, com a mesma versão/TTL/invalidação do histórico."""
    ttl = _ttl()
    if ttl <= 0:
        return calcular()
    try:
        chave_maq = _chave_versao_maquina(maquina_id)
        versoes = cache.get_many([_VERSAO, chave_maq])
        chave = f"coating:{sufixo}:{versoes.get(_VERSAO, 0)}:{versoes.get(chave_maq, 0)}:{maquina_id}"
        resultado = cache.get(chave)
    except Exception:
        return calcular()
    if resultado is None:
        resultado = calcular()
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

    resolvedores = {
        RegistroCoating: lambda o: o.maquina_id,
        ManutencaoRealizadaCoating: lambda o: o.registro.maquina_id,
        RespostaChecklistManutencao: lambda o: o.manutencao.registro.maquina_id,
        CicloManutencaoCoating: lambda o: o.maquina_id,
        ItemChecklistCiclo: lambda o: o.ciclo.maquina_id,
    }
    from django.db.models.signals import m2m_changed

    from .models import TurnoCoating

    # Tratamentos específicos do ciclo mudam o histórico sem tocar na tabela do ciclo.
    def _m2m(sender, instance, **kwargs):
        if kwargs.get("action") in ("post_add", "post_remove", "post_clear"):
            invalidar_maquina(getattr(instance, "maquina_id", None))

    m2m_changed.connect(
        _m2m, sender=CicloManutencaoCoating.tratamentos_especificos.through,
        weak=False, dispatch_uid="coating_hist_m2m_tratamentos",
    )
    # A data do turno ordena e agrupa o histórico de todas as máquinas.
    for evento in (post_save, post_delete):
        evento.connect(invalidar, sender=TurnoCoating, weak=False, dispatch_uid=f"coating_hist_turno_{evento is post_save}")
    for modelo, resolver in resolvedores.items():
        receptor = _invalidador(resolver)
        post_save.connect(receptor, sender=modelo, weak=False, dispatch_uid=f"coating_hist_save_{modelo.__name__}")
        post_delete.connect(receptor, sender=modelo, weak=False, dispatch_uid=f"coating_hist_del_{modelo.__name__}")
