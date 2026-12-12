"""Apoio à limpeza de arquivos guardados no banco (ver shared.storage.DatabaseStorage).

O Django não apaga o arquivo quando o registro é excluído ou o arquivo é substituído.
Com storage no banco, cada arquivo órfão continua ocupando espaço (e cota) no Postgres.
"""
from functools import lru_cache

from django.apps import apps
from django.db import models, transaction

from shared.storage import DatabaseStorage
from shared.supabase_storage import SupabaseStorage


@lru_cache(maxsize=1)
def campos_arquivo():
    """(model, campo) de todo FileField/ImageField de tabelas reais (sem proxies). Só chamar após o carregamento dos apps."""
    resultado = []
    for model in apps.get_models():
        if model._meta.proxy:
            continue
        for campo in model._meta.concrete_fields:
            if isinstance(campo, models.FileField) and campo.model is model:
                resultado.append((model, campo))
    return tuple(resultado)


def campo_com_limpeza(campo):
    """Só limpamos arquivos em storages que gerenciamos (banco ou Supabase); disco local fica como está."""
    return isinstance(campo.storage, (DatabaseStorage, SupabaseStorage))


def nome_em_uso(nome):
    """True se algum registro (de qualquer FileField) ainda aponta para ``nome``."""
    return any(
        model._base_manager.filter(**{campo.name: nome}).exists()
        for model, campo in campos_arquivo()
    )


def nomes_referenciados():
    """Conjunto dos nomes de arquivo referenciados por qualquer FileField (considera todos, por cautela)."""
    nomes = set()
    for model, campo in campos_arquivo():
        qs = model._base_manager.exclude(**{campo.name: ""}).exclude(**{f"{campo.name}__isnull": True})
        nomes.update(qs.values_list(campo.name, flat=True).iterator())
    return nomes


def apagar_se_sem_uso(itens):
    """Apaga (storage, nome) que não tenham mais nenhum registro apontando para eles. Só depois do commit."""
    itens = [(st, n) for st, n in itens if n]
    if not itens:
        return

    def executar():
        for storage, nome in itens:
            if not nome_em_uso(nome):
                storage.delete(nome)

    transaction.on_commit(executar)
