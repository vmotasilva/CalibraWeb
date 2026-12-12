# -*- coding: utf-8 -*-
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
import logging

logger = logging.getLogger(__name__)

@receiver(user_logged_in)
def set_session_expiry(sender, request, user, **kwargs):
    """
    Define a expiração da sessão baseada no cookie 'trusted_machine'.
    Se 'trusted_machine' estiver presente e com valor '1', a sessão dura 30 dias.
    Caso contrário, a sessão expira ao fechar o navegador (set_expiry(0)).
    """
    if request and hasattr(request, 'COOKIES'):
        is_trusted = request.COOKIES.get('trusted_machine') == '1'
        if is_trusted:
            # 30 dias em segundos: 30 * 24 * 3600 = 2592000
            request.session.set_expiry(2592000)
            logger.info(f"Session expiry set to 30 days for user {user.username} (Trusted Machine checked)")
        else:
            request.session.set_expiry(0)
            logger.info(f"Session expiry set to 0 (browser close) for user {user.username} (Trusted Machine not checked)")


# --- Limpeza de arquivos do banco (DatabaseStorage) ----------------------------------------
# Ao excluir um registro ou substituir o arquivo, remove o antigo se ninguém mais o usa.
# Só age em campos cujo storage é o do banco ou o Supabase; com disco local não muda nada.

def _campos_no_banco(model, update_fields=None):
    from shared.arquivos_db import campo_com_limpeza, campos_arquivo
    return [
        c for m, c in campos_arquivo()
        if m is model and campo_com_limpeza(c) and (update_fields is None or c.name in update_fields)
    ]


def _arquivos_pre_save(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._arquivos_antigos = {}
    if raw or instance._state.adding or instance.pk is None:
        return
    campos = _campos_no_banco(sender, update_fields)
    if not campos:
        return
    antigo = sender._base_manager.filter(pk=instance.pk).values(*[c.attname for c in campos]).first()
    if antigo:
        instance._arquivos_antigos = {c: antigo[c.attname] for c in campos}


def _arquivos_post_save(sender, instance, created=False, **kwargs):
    from shared.arquivos_db import apagar_se_sem_uso
    antigos = getattr(instance, "_arquivos_antigos", None) or {}
    instance._arquivos_antigos = {}
    itens = []
    for campo, nome_antigo in antigos.items():
        atual = getattr(instance, campo.attname)
        nome_atual = getattr(atual, "name", atual) or ""
        if nome_antigo and nome_antigo != nome_atual:
            itens.append((campo.storage, nome_antigo))
    apagar_se_sem_uso(itens)


def _arquivos_post_delete(sender, instance, **kwargs):
    from shared.arquivos_db import apagar_se_sem_uso
    itens = []
    for campo in _campos_no_banco(sender):
        valor = getattr(instance, campo.attname)
        itens.append((campo.storage, getattr(valor, "name", valor)))
    apagar_se_sem_uso(itens)


def conectar_limpeza_de_arquivos():
    """Chamado em ``AppConfig.ready`` (todos os models já carregados)."""
    from django.db.models.signals import post_delete, post_save, pre_save
    from shared.arquivos_db import campos_arquivo

    for model in {m for m, _ in campos_arquivo()}:
        pre_save.connect(_arquivos_pre_save, sender=model, dispatch_uid=f"arq_pre_save_{model._meta.label}")
        post_save.connect(_arquivos_post_save, sender=model, dispatch_uid=f"arq_post_save_{model._meta.label}")
        post_delete.connect(_arquivos_post_delete, sender=model, dispatch_uid=f"arq_post_delete_{model._meta.label}")
