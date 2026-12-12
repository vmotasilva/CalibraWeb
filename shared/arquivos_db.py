"""Apoio à limpeza de arquivos guardados no banco (ver shared.storage.DatabaseStorage).

O Django não apaga o arquivo quando o registro é excluído ou o arquivo é substituído.
Com storage no banco, cada arquivo órfão continua ocupando espaço (e cota) no Postgres.
"""
import logging
from functools import lru_cache

from django.apps import apps
from django.db import models, transaction

from shared.storage import DatabaseStorage
from shared.supabase_storage import SupabaseStorage

logger = logging.getLogger(__name__)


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


@lru_cache(maxsize=1)
def campos_base64():
    """(model, campo) dos ArquivoBase64Field (conteúdo base64 que pode ir para o Supabase Storage)."""
    from shared.campos import ArquivoBase64Field

    resultado = []
    for model in apps.get_models():
        if model._meta.proxy:
            continue
        for campo in model._meta.concrete_fields:
            if isinstance(campo, ArquivoBase64Field) and campo.model is model:
                resultado.append((model, campo))
    return tuple(resultado)


def referencia_em_uso(referencia):
    """True se alguma coluna ArquivoBase64Field ainda guarda exatamente esta referência ``sbref:...``."""
    return any(
        model._base_manager.filter(**{campo.name: referencia}).exists()
        for model, campo in campos_base64()
    )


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
    """Apaga arquivos que não tenham mais nenhum registro apontando para eles. Só depois do commit.

    ``itens``: (storage, nome) ou (storage, nome, em_uso), onde ``em_uso(nome) -> bool`` (padrão: nome_em_uso).
    """
    itens = [(i[0], i[1], i[2] if len(i) > 2 else nome_em_uso) for i in itens if i[1]]
    if not itens:
        return

    def executar():
        # Roda depois do commit: uma falha aqui (ex.: Supabase fora do ar ou sem cota) não pode
        # derrubar a requisição nem desfazer o que já foi gravado. O arquivo vira órfão e será
        # recolhido pela rotina de limpeza.
        for storage, nome, em_uso in itens:
            try:
                if not em_uso(nome):
                    storage.delete(nome)
            except Exception:  # noqa: BLE001
                logger.exception("Falha ao apagar arquivo órfão %r; mantido para limpeza posterior", nome)

    transaction.on_commit(executar)
