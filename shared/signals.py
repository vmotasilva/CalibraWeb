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


# --- Limpeza de arquivos do banco / Supabase ------------------------------------------------
# Ao excluir um registro ou substituir o arquivo, remove o antigo se ninguém mais o usa.
# Age em FileFields cujo storage é o do banco ou o Supabase, e nos ArquivoBase64Field que apontam
# para o Supabase (referência ``sbref:``). Com disco local não muda nada.

def _alvos(model, update_fields=None):
    """[(campo, eh_base64)] dos campos de ``model`` que passam por limpeza."""
    from shared.arquivos_db import campo_com_limpeza, campos_arquivo, campos_base64
    ok = lambda c: update_fields is None or c.name in update_fields  # noqa: E731
    arquivos = [(c, False) for m, c in campos_arquivo() if m is model and campo_com_limpeza(c) and ok(c)]
    base64s = [(c, True) for m, c in campos_base64() if m is model and ok(c)]
    return arquivos + base64s


def _valor_cru(instance, campo, eh_base64):
    """Nome do arquivo / referência guardada, sem disparar download do conteúdo."""
    if eh_base64:
        return instance.__dict__.get(campo.attname) or ""
    valor = getattr(instance, campo.attname)
    return getattr(valor, "name", valor) or ""


def _item_para_apagar(campo, eh_base64, cru):
    """(storage, nome, em_uso) ou None se não há o que apagar."""
    from shared.arquivos_db import referencia_em_uso
    if not cru:
        return None
    if not eh_base64:
        return (campo.storage, cru)
    from shared.campos import MARCADOR, chave_da_referencia, eh_referencia
    from shared.supabase_storage import SupabaseStorage
    if not eh_referencia(cru):
        return None  # conteúdo inline: nada fora do banco para apagar
    return (SupabaseStorage(), chave_da_referencia(cru), lambda chave: referencia_em_uso(MARCADOR + chave))


def _arquivos_pre_save(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._arquivos_antigos = {}
    if raw or instance._state.adding or instance.pk is None:
        return
    alvos = _alvos(sender, update_fields)
    if not alvos:
        return
    antigo = sender._base_manager.filter(pk=instance.pk).values(*[c.attname for c, _ in alvos]).first()
    if antigo:
        instance._arquivos_antigos = {c: (b64, antigo[c.attname]) for c, b64 in alvos}


def _arquivos_post_save(sender, instance, created=False, **kwargs):
    from shared.arquivos_db import apagar_se_sem_uso
    antigos = getattr(instance, "_arquivos_antigos", None) or {}
    instance._arquivos_antigos = {}
    itens = []
    for campo, (eh_base64, cru_antigo) in antigos.items():
        if cru_antigo and cru_antigo != _valor_cru(instance, campo, eh_base64):
            itens.append(_item_para_apagar(campo, eh_base64, cru_antigo))
    apagar_se_sem_uso([i for i in itens if i])


def _arquivos_post_delete(sender, instance, **kwargs):
    from shared.arquivos_db import apagar_se_sem_uso
    itens = [_item_para_apagar(c, b64, _valor_cru(instance, c, b64)) for c, b64 in _alvos(sender)]
    apagar_se_sem_uso([i for i in itens if i])


def conectar_limpeza_de_arquivos():
    """Chamado em ``AppConfig.ready`` (todos os models já carregados)."""
    from django.db.models.signals import post_delete, post_save, pre_save
    from shared.arquivos_db import campos_arquivo, campos_base64

    for model in {m for m, _ in campos_arquivo()} | {m for m, _ in campos_base64()}:
        pre_save.connect(_arquivos_pre_save, sender=model, dispatch_uid=f"arq_pre_save_{model._meta.label}")
        post_save.connect(_arquivos_post_save, sender=model, dispatch_uid=f"arq_post_save_{model._meta.label}")
        post_delete.connect(_arquivos_post_delete, sender=model, dispatch_uid=f"arq_post_delete_{model._meta.label}")
