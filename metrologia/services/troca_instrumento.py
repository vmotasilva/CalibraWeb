"""
Troca do instrumento de um item de solicitação de cotação.

Quando o instrumento apontado na solicitação está errado, o item (e tudo que foi
construído a partir dele) precisa passar a apontar para o instrumento correto,
preservando valores, atendimentos, datas e demais dados já lançados:

  ItemSolicitacaoCotacao            -> instrumento
  ItemSolicitacaoFaixa              -> faixas re-mapeadas para o novo instrumento
  ItemCotacao (todas as versões)    -> instrumento
  AtendimentoSolicitacao            -> segue o item (sem alteração própria)
  HistoricoCalibracao gerado        -> instrumento (e datas dos dois instrumentos recalculadas)
  OcorrenciaInstrumento vinculada   -> instrumento
  ProcessoAutomatizacao (aquisição) -> instrumento antigo reativado, se havia sido desativado
"""
from django.db import transaction
from django.utils import timezone


class TrocaInstrumentoErro(Exception):
    """Troca não permitida; a mensagem é exibida ao usuário."""


def _recalcular_datas(instrumento):
    """Mesma regra do signal de HistoricoCalibracao, para o instrumento que perdeu histórico."""
    from metrologia.models import HistoricoCalibracao
    ultima = HistoricoCalibracao.objects.filter(instrumento=instrumento).order_by('-data_calibracao').first()
    instrumento.data_ultima_calibracao = ultima.data_calibracao if ultima else None
    instrumento.data_proxima_calibracao = ultima.proxima_calibracao if ultima else None
    instrumento.save()


def _historicos_do_item(item):
    from django.db.models import Q
    from metrologia.models import HistoricoCalibracao
    return HistoricoCalibracao.objects.filter(
        Q(item_cotacao__item_solicitacao=item) | Q(atendimento__item_solicitacao=item)
    ).distinct()


def validar_troca(item, novo):
    """Levanta TrocaInstrumentoErro se a troca não puder ser feita automaticamente."""
    from metrologia.models import ItemSolicitacaoCotacao, ItemCotacao

    if novo.pk == item.instrumento_id:
        raise TrocaInstrumentoErro("O instrumento escolhido é o mesmo que já está na solicitação.")
    if not novo.ativo:
        raise TrocaInstrumentoErro(f"O instrumento {novo.tag} está inativo.")
    if ItemSolicitacaoCotacao.objects.filter(solicitacao=item.solicitacao, instrumento=novo).exists():
        raise TrocaInstrumentoErro(f"O instrumento {novo.tag} já faz parte desta solicitação.")

    conflito = ItemCotacao.objects.filter(
        cotacao_fornecedor__in=ItemCotacao.objects.filter(item_solicitacao=item).values('cotacao_fornecedor'),
        instrumento=novo,
    ).select_related('cotacao_fornecedor').first()
    if conflito:
        raise TrocaInstrumentoErro(
            f"O instrumento {novo.tag} já consta na cotação {conflito.cotacao_fornecedor.numero}."
        )

    com_certificado = _historicos_do_item(item).filter(aguardando_certificado=False)
    if com_certificado.exists():
        raise TrocaInstrumentoErro(
            "Já existe calibração com certificado lançado para este item. "
            "Corrija o histórico do instrumento manualmente antes de trocar."
        )


def _remapear_faixas(item, novo):
    """Move cada faixa selecionada para a faixa equivalente (mesma unidade) do novo instrumento.
    Faixas sem equivalente são removidas; o usuário revisa depois na edição do item."""
    disponiveis = list(novo.faixas.all())
    removidas = 0
    for sel in item.faixas_selecionadas.select_related('faixa_medicao'):
        equivalente = next((f for f in disponiveis if f.unidade_id == sel.faixa_medicao.unidade_id), None)
        if equivalente is None:
            sel.delete()
            removidas += 1
            continue
        disponiveis.remove(equivalente)
        sel.faixa_medicao = equivalente
        sel.save(update_fields=['faixa_medicao'])
    return removidas


@transaction.atomic
def trocar_instrumento_item(item, novo, usuario=None, motivo=''):
    """
    Troca o instrumento de `item` por `novo`, propagando por toda a sequência.
    Devolve um dict com o resumo do que foi ajustado.
    """
    from metrologia.models import ItemCotacao, ProcessoAutomatizacao

    validar_troca(item, novo)
    antigo = item.instrumento
    resumo = {'antigo': antigo, 'novo': novo}

    resumo['faixas_removidas'] = _remapear_faixas(item, novo)

    # Item da solicitação
    item.instrumento = novo
    quem = getattr(usuario, 'get_username', lambda: '')() or 'sistema'
    registro = f"[{timezone.localtime():%d/%m/%Y %H:%M}] Instrumento trocado de {antigo.tag} para {novo.tag} por {quem}."
    if motivo:
        registro += f" Motivo: {motivo}"
    item.notas = f"{item.notas}\n{registro}".strip() if item.notas else registro
    item.save()

    # Itens de cotação (todas as versões/cotações do item)
    itens_cotacao = list(ItemCotacao.objects.filter(item_solicitacao=item).select_related('cotacao_fornecedor'))
    for ic in itens_cotacao:
        ic.instrumento = novo
        ic.save()
    resumo['itens_cotacao'] = len(itens_cotacao)

    # Históricos de calibração gerados (aguardando certificado)
    historicos = list(_historicos_do_item(item))
    for h in historicos:
        h.instrumento = novo
        h.save()
    resumo['historicos'] = len(historicos)
    if historicos:
        _recalcular_datas(antigo)

    # Ocorrências ligadas ao item (desconsiderar / execução)
    from qms.models import OcorrenciaInstrumento
    ids = {ic.ocorrencia_id for ic in itens_cotacao if ic.ocorrencia_id}
    ids |= {
        a.ocorrencia_desconsiderar_id
        for a in item.atendimentos.all() if a.ocorrencia_desconsiderar_id
    }
    ocorrencias = OcorrenciaInstrumento.objects.filter(pk__in=ids)
    resumo['ocorrencias'] = ocorrencias.update(instrumento=novo)

    # Aquisição: o instrumento antigo havia sido desativado para substituição
    processos = ProcessoAutomatizacao.objects.filter(
        atendimento__item_solicitacao=item, tipo_processo='AQUISICAO', status='ATIVA',
    )
    if processos.exists():
        if not antigo.ativo:
            antigo.ativo = True
            antigo.save()
            resumo['antigo_reativado'] = True
        processos.update(status='CANCELADA')
        # O instrumento correto é que passa a ser substituído
        novo.ativo = False
        novo.save()
        resumo['novo_desativado'] = True

    item.solicitacao.atualizar_status_automatico()
    return resumo
