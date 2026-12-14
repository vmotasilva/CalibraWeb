"""Filtro de status de treinamento feito no banco.

``RegistroTreinamento.status_treinamento`` é uma property (OK / PENDENTE / NAO_INICIADO). Filtrar por ela
em Python obriga a carregar a tabela inteira (com colaborador e procedimento) a cada visita da lista, o que
pesa no egress do banco. Aqui a mesma regra vira uma condição SQL, e só a página pedida é lida.

Regra (igual à property):
* sem data de treinamento                                   -> NAO_INICIADO
* com data, antes da data de aprovação do procedimento      -> PENDENTE
* com data, sem aprovação cadastrada ou depois dela         -> OK
"""
from django.db.models import F, Q

_SEM_DATA = Q(data_treinamento__isnull=True)
_ANTES_DA_APROVACAO = Q(procedimento__data_aprovacao__isnull=False) & Q(
    data_treinamento__lt=F("procedimento__data_aprovacao")
)


def filtro_status_treinamento(status, pendente_inclui_nao_iniciado=True):
    """Q equivalente a ``status_treinamento == status``.

    Por padrão 'PENDENTE' inclui 'NAO_INICIADO' (como na lista de treinamentos de Procedimentos);
    com ``pendente_inclui_nao_iniciado=False`` vale a igualdade estrita da property.
    """
    if status == "PENDENTE":
        return (_SEM_DATA | _ANTES_DA_APROVACAO) if pendente_inclui_nao_iniciado else (~_SEM_DATA & _ANTES_DA_APROVACAO)
    if status == "NAO_INICIADO":
        return _SEM_DATA
    if status == "OK":
        return ~_SEM_DATA & ~_ANTES_DA_APROVACAO
    return None


def filtrar_por_status_treinamento(qs, status, pendente_inclui_nao_iniciado=True):
    """Aplica o filtro de status num queryset. Status desconhecido não retorna nada (como antes)."""
    condicao = filtro_status_treinamento(status, pendente_inclui_nao_iniciado)
    return qs.none() if condicao is None else qs.filter(condicao)
