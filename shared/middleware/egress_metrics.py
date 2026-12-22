# -*- coding: utf-8 -*-
"""
Mede quantas linhas cada rota lê do banco, para achar o que gera egress no Supabase.

Como funciona
- Cada requisição passa por um ``connection.execute_wrapper`` que soma ``cursor.rowcount`` das consultas SELECT.
- Também estima os **bytes** devolvidos pelo banco: os métodos ``fetchone/fetchmany/fetchall`` do cursor das
  consultas SELECT são envolvidos e cada linha lida soma o tamanho aproximado dos seus valores (texto/bytes pelo
  comprimento, o resto 8 bytes, mais 4 bytes de cabeçalho por coluna). É uma estimativa do tráfego do pooler (o
  protocolo real tem texto e metadados), boa para comparar rotas; não bate byte a byte com o painel da Supabase.
- Só são gravadas as requisições que leram pelo menos ``EGRESS_METRICS_MIN_LINHAS`` linhas (padrão 100), **ou**
  ``EGRESS_METRICS_MIN_BYTES`` bytes (padrão 50000), **ou**
  fizeram pelo menos ``EGRESS_METRICS_MIN_CONSULTAS`` consultas (padrão 30): muitas consultas pequenas também
  geram egress (cada resposta leva metadados do protocolo), mesmo lendo poucas linhas. O corte existe para gastar
  poucos comandos do Redis (plano grátis da Upstash: 500 mil comandos/mês).
- Grava em um hash por dia no Redis (``egress:AAAA-MM-DD``) com os campos ``<rota>|r`` (linhas), ``<rota>|b`` (bytes),
  ``<rota>|q`` (consultas) e ``<rota>|h`` (requisições). Os hashes expiram em 14 dias.
- Só funciona com o cache Redis (django-redis). Sem Redis, ou com ``EGRESS_METRICS=off``, não faz nada.
- Nunca derruba a requisição: qualquer erro na medição é ignorado.

Contador de acessos (para decidir o que remover)
- Além do consumo, conta quantas vezes cada rota foi acessada, num hash por dia (``acessos:AAAA-MM-DD``, 60 dias).
- Para poupar comandos do Redis a contagem é amostrada: cada acesso sorteado vale ``EGRESS_ACESSOS_AMOSTRA`` acessos
  (padrão 3; ``1`` conta tudo; ``0`` desliga). A soma continua sendo uma estimativa sem viés.
- Rotas de estáticos, de métricas e de login/healthchecks não entram.

Leitura: ``/metricas/egress/`` e ``/metricas/acessos/`` (somente superusuário).
"""
import logging
import os
import random
from datetime import timedelta

from django.core.cache import cache
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

PREFIXO = "egress:"
RETENCAO_SEGUNDOS = 14 * 24 * 3600
PREFIXO_ACESSOS = "acessos:"
RETENCAO_ACESSOS = 60 * 24 * 3600
_IGNORAR_ROTAS = ("metricas/", "static/", "media/", "favicon", "health", "sem-rota")


def ativo():
    return os.environ.get("EGRESS_METRICS", "on").lower() not in ("off", "0", "false")


def _min_linhas():
    try:
        return int(os.environ.get("EGRESS_METRICS_MIN_LINHAS", "100"))
    except ValueError:
        return 100


def _min_bytes():
    try:
        return int(os.environ.get("EGRESS_METRICS_MIN_BYTES", "50000"))
    except ValueError:
        return 50000


def _min_consultas():
    try:
        return int(os.environ.get("EGRESS_METRICS_MIN_CONSULTAS", "30"))
    except ValueError:
        return 30


def _amostra_acessos():
    try:
        return max(int(os.environ.get("EGRESS_ACESSOS_AMOSTRA", "3")), 0)
    except ValueError:
        return 3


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


def chave_acessos_do_dia(dia=None):
    return f"{PREFIXO_ACESSOS}{dia or timezone.localdate()}"


def contar_acesso(rota, amostra=None, redis=None, sorteio=random.random):
    """Soma 1 acesso (ponderado pela amostra) à rota. Devolve True se gravou."""
    amostra = _amostra_acessos() if amostra is None else amostra
    if amostra <= 0 or rota.startswith(_IGNORAR_ROTAS):
        return False
    if amostra > 1 and sorteio() >= 1.0 / amostra:
        return False
    redis = redis or cliente_redis()
    if redis is None:
        return False
    chave = chave_acessos_do_dia()
    novo = redis.hincrby(chave, rota, max(amostra, 1))
    if novo <= amostra or sorteio() < 0.02:  # renova a validade na criação e de vez em quando
        redis.expire(chave, RETENCAO_ACESSOS)
    return True


def ler_acessos(dias=7, redis=None):
    """Soma os últimos ``dias`` dias: {rota: acessos estimados}; None sem Redis."""
    redis = redis or cliente_redis()
    if redis is None:
        return None
    total = {}
    hoje = timezone.localdate()
    for i in range(dias):
        for campo, valor in (redis.hgetall(chave_acessos_do_dia(hoje - timedelta(days=i))) or {}).items():
            campo = campo.decode() if isinstance(campo, bytes) else campo
            total[campo] = total.get(campo, 0) + int(valor)
    return total


def _tamanho_linha(linha):
    """Tamanho aproximado, em bytes, de uma linha devolvida pelo banco."""
    total = 4 * len(linha)
    for valor in linha:
        if valor is None:
            total += 1
        elif isinstance(valor, (str, bytes, bytearray, memoryview)):
            total += len(valor)
        else:
            total += 8
    return total


def _instrumentar_busca(cursor, contador):
    """Faz as buscas do cursor somarem os bytes lidos em ``contador`` (uma vez por cursor)."""
    dono = vars(cursor)
    if "_egress_contador" in dono:
        dono["_egress_contador"] = contador
        return
    dono["_egress_contador"] = contador

    def envolver(original, uma_linha):
        def busca(*args, **kwargs):
            resultado = original(*args, **kwargs)
            try:
                if resultado is not None:
                    linhas = [resultado] if uma_linha else resultado
                    dono["_egress_contador"].bytes += sum(_tamanho_linha(r) for r in linhas)
            except Exception:  # medição nunca atrapalha a consulta
                pass
            return resultado

        return busca

    for nome in ("fetchone", "fetchmany", "fetchall"):
        dono[nome] = envolver(getattr(cursor, nome), nome == "fetchone")


class _Contador:
    def __init__(self):
        self.linhas = 0
        self.consultas = 0
        self.bytes = 0

    def __call__(self, execute, sql, params, many, context):
        resultado = execute(sql, params, many, context)
        try:
            inicio = sql.lstrip()[:6].upper()
            if not many and (inicio == "SELECT" or inicio.startswith("WITH")):
                self.consultas += 1
                self.linhas += _linhas_da_consulta(context["cursor"])
                _instrumentar_busca(context["cursor"], self)
        except Exception:  # medição nunca atrapalha a consulta
            pass
        return resultado


def registrar(rota, linhas, consultas, bytes_lidos=0, redis=None):
    redis = redis or cliente_redis()
    if redis is None:
        return False
    chave = chave_do_dia()
    pipe = redis.pipeline()
    pipe.hincrby(chave, f"{rota}|r", linhas)
    pipe.hincrby(chave, f"{rota}|b", int(bytes_lidos))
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
            rota = nome_da_rota(request)
            if (contador.linhas >= _min_linhas() or contador.bytes >= _min_bytes()
                    or contador.consultas >= _min_consultas()):
                registrar(rota, contador.linhas, contador.consultas, contador.bytes)
            contar_acesso(rota)
        except Exception:
            logger.debug("egress_metrics: falha ao gravar", exc_info=True)
        return response


def ler_dias(dias=2, redis=None):
    """Soma os últimos ``dias`` dias por rota: {rota: {"linhas", "bytes", "consultas", "requisicoes"}}."""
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
            item = por_rota.setdefault(rota, {"linhas": 0, "bytes": 0, "consultas": 0, "requisicoes": 0})
            item[{"r": "linhas", "b": "bytes", "q": "consultas", "h": "requisicoes"}.get(tipo, "linhas")] += int(valor)
    return por_rota
