# -*- coding: utf-8 -*-
"""
Mede quantas linhas cada rota lê do banco, para achar o que gera egress no Supabase.

Como funciona
- Cada requisição passa por um ``connection.execute_wrapper`` que soma ``cursor.rowcount`` das consultas SELECT.
- Só são gravadas as requisições que leram pelo menos ``EGRESS_METRICS_MIN_LINHAS`` linhas (padrão 100) **ou**
  fizeram pelo menos ``EGRESS_METRICS_MIN_CONSULTAS`` consultas (padrão 30): muitas consultas pequenas também
  geram egress (cada resposta leva metadados do protocolo), mesmo lendo poucas linhas. O corte existe para gastar
  poucos comandos do Redis (plano grátis da Upstash: 500 mil comandos/mês).
- Grava em um hash por dia no Redis (``egress:AAAA-MM-DD``) com os campos ``<rota>|r`` (linhas), ``<rota>|q``
  (consultas) e ``<rota>|h`` (requisições). Os hashes expiram em 14 dias.
- Só funciona com o cache Redis (django-redis). Sem Redis, ou com ``EGRESS_METRICS=off``, não faz nada.
- Nunca derruba a requisição: qualquer erro na medição é ignorado.

Leitura: ``/metricas/egress/`` (somente superusuário).
"""
import logging
import os
from datetime import timedelta

from django.core.cache import cache
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

PREFIXO = "egress:"
RETENCAO_SEGUNDOS = 14 * 24 * 3600


def ativo():
    return os.environ.get("EGRESS_METRICS", "on").lower() not in ("off", "0", "false")


def _min_linhas():
    try:
        return int(os.environ.get("EGRESS_METRICS_MIN_LINHAS", "100"))
    except ValueError:
        return 100


def _min_consultas():
    try:
        return int(os.environ.get("EGRESS_METRICS_MIN_CONSULTAS", "30"))
    except ValueError:
        return 30


def cliente_redis():
    """Cliente redis-py do django-redis, ou None quando o cache não é Redis."""
    cliente = getattr(cache, "client", None)
    get_client = getattr(cliente, "get_client", None)
    if get_client is None:
        return None
    return get_client(write=True)


def chave_do_dia(dia=None):
    return f"{PREFIXO}{dia or timezone.localdate()}"


def nome_da_rota(request):
    match = getattr(request, "resolver_match", None)
    if match is not None and match.route:
        return match.route
    return "sem-rota"


def _linhas_da_consulta(cursor):
    """Linhas devolvidas pela última consulta. No PostgreSQL, ``rowcount`` do SELECT já é o total (o SQLite dos testes devolve -1)."""
    return max(getattr(cursor, "rowcount", 0) or 0, 0)


class _Contador:
    def __init__(self):
        self.linhas = 0
        self.consultas = 0

    def __call__(self, execute, sql, params, many, context):
        resultado = execute(sql, params, many, context)
        try:
            inicio = sql.lstrip()[:6].upper()
            if not many and (inicio == "SELECT" or inicio.startswith("WITH")):
                self.consultas += 1
                self.linhas += _linhas_da_consulta(context["cursor"])
        except Exception:  # medição nunca atrapalha a consulta
            pass
        return resultado


def registrar(rota, linhas, consultas, redis=None):
    redis = redis or cliente_redis()
    if redis is None:
        return False
    chave = chave_do_dia()
    pipe = redis.pipeline()
    pipe.hincrby(chave, f"{rota}|r", linhas)
    pipe.hincrby(chave, f"{rota}|q", consultas)
    pipe.hincrby(chave, f"{rota}|h", 1)
    pipe.expire(chave, RETENCAO_SEGUNDOS)
    pipe.execute()
    return True


class EgressMetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not ativo():
            return self.get_response(request)
        contador = _Contador()
        with connection.execute_wrapper(contador):
            response = self.get_response(request)
        try:
            if contador.linhas >= _min_linhas() or contador.consultas >= _min_consultas():
                registrar(nome_da_rota(request), contador.linhas, contador.consultas)
        except Exception:
            logger.debug("egress_metrics: falha ao gravar", exc_info=True)
        return response


def ler_dias(dias=2, redis=None):
    """Soma os últimos ``dias`` dias por rota: {rota: {"linhas", "consultas", "requisicoes"}}."""
    redis = redis or cliente_redis()
    if redis is None:
        return None
    por_rota = {}
    hoje = timezone.localdate()
    for i in range(dias):
        bruto = redis.hgetall(chave_do_dia(hoje - timedelta(days=i))) or {}
        for campo, valor in bruto.items():
            campo = campo.decode() if isinstance(campo, bytes) else campo
            rota, _, tipo = campo.rpartition("|")
            item = por_rota.setdefault(rota, {"linhas": 0, "consultas": 0, "requisicoes": 0})
            item[{"r": "linhas", "q": "consultas", "h": "requisicoes"}.get(tipo, "linhas")] += int(valor)
    return por_rota
