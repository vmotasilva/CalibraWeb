# -*- coding: utf-8 -*-
"""
Cache das permissões diretas e dos grupos de um usuário.

Antes, cada checagem de permissão ``core.nav_*`` (menu, middleware de acesso, templatetags) e cada checagem do
grupo "Isentos 2FA" fazia uma consulta ao banco. Eram ~2 milhões de consultas de ``auth_permission`` e ~270 mil de
``auth_group``, em dezenas de checagens por tela.

Agora:
1. uma consulta por requisição (memo no próprio objeto ``user``) devolve TODAS as permissões diretas e os nomes dos
   grupos do usuário; e
2. o resultado fica no cache (Redis em produção) por poucos minutos, entre requisições.

Invalidação: ``m2m_changed`` de ``User.user_permissions`` e ``User.groups`` (inclusive pelo lado reverso) e
``post_save``/``post_delete`` de ``Group``/``Permission`` trocam a versão e descartam o cache. Sem Redis (memória
local por processo) o cache entre requisições é desligado, só vale o memo por requisição.
"""
import logging
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save

logger = logging.getLogger(__name__)

_VERSAO = "perm:versao"
_ATTR = "_calibra_perm_cache"


def _ttl():
    try:
        return int(os.environ.get("PERMISSOES_CACHE_SEGUNDOS", "600"))
    except ValueError:
        return 600


def _cache_compartilhado():
    """Só usa o cache entre requisições quando ele é compartilhado (Redis) e o TTL é maior que zero."""
    return _ttl() > 0 and hasattr(getattr(cache, "client", None), "get_client")


def _consultar(user):
    perms = frozenset(
        f"{app}.{cod}" for app, cod in user.user_permissions.values_list("content_type__app_label", "codename")
    )
    grupos = frozenset(user.groups.values_list("name", flat=True))
    return perms, grupos


def _dados(user):
    """(permissões diretas, nomes de grupos), com memo por requisição e cache compartilhado."""
    memo = getattr(user, _ATTR, None)
    if memo is not None:
        return memo
    pk = getattr(user, "pk", None)
    if pk is None:
        return frozenset(), frozenset()
    if _cache_compartilhado():
        chave = f"perm:u:{pk}"
        lidos = cache.get_many([_VERSAO, chave])  # um único comando (MGET)
        versao = lidos.get(_VERSAO) or 0
        guardado = lidos.get(chave)
        if guardado and guardado.get("v") == versao:
            memo = (frozenset(guardado["p"]), frozenset(guardado["g"]))
        else:
            memo = _consultar(user)
            cache.set(chave, {"v": versao, "p": sorted(memo[0]), "g": sorted(memo[1])}, _ttl())
    else:
        memo = _consultar(user)
    try:
        setattr(user, _ATTR, memo)
    except Exception:  # objeto sem setattr (raro): só perde o memo
        pass
    return memo


def permissoes_diretas(user):
    """{'app_label.codename'} das permissões atribuídas diretamente ao usuário (não inclui grupos)."""
    return _dados(user)[0]


def nomes_grupos(user):
    """Nomes dos grupos do usuário."""
    return _dados(user)[1]


def tem_permissao_direta(user, full_perm):
    return full_perm in permissoes_diretas(user)


def esta_no_grupo(user, nome):
    return nome in nomes_grupos(user)


def invalidar_tudo(*args, **kwargs):
    """Troca a versão das chaves: todo o cache de permissões/grupos deixa de valer."""
    try:
        cache.set(_VERSAO, (cache.get(_VERSAO) or 0) + 1, None)
    except Exception:
        logger.debug("permissoes_cache: falha ao invalidar", exc_info=True)


def _alterou_relacao(sender, instance, action, **kwargs):
    if action in ("post_add", "post_remove", "post_clear", "pre_clear"):
        # O memo por requisição também cai: telas que alteram permissões e relêem o mesmo objeto veem o novo estado.
        instance.__dict__.pop(_ATTR, None)
        invalidar_tudo()


def conectar_invalidacao():
    User = get_user_model()
    for through in (User.user_permissions.through, User.groups.through):
        m2m_changed.connect(_alterou_relacao, sender=through, weak=False, dispatch_uid=f"permcache_m2m_{through.__name__}")
    for modelo in (Group, Permission):
        post_save.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"permcache_save_{modelo.__name__}")
        post_delete.connect(invalidar_tudo, sender=modelo, weak=False, dispatch_uid=f"permcache_del_{modelo.__name__}")
    m2m_changed.connect(
        _alterou_relacao, sender=Group.permissions.through, weak=False, dispatch_uid="permcache_m2m_group_perms"
    )
