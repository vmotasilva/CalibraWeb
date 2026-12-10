"""
Fluxograma de etapas da Solicitação de Cotação.

Etapas: Instrumentos -> Compras -> Propostas -> Planejamento -> Execução -> Concluída.

Cada etapa tem critérios verificáveis a partir dos dados. A etapa atual é a primeira
cujos critérios ainda não foram atendidos. Avançar exige os critérios da etapa atual;
voltar exige que nada produzido nas etapas seguintes seja perdido.
"""
from django.utils import timezone

ETAPAS = [
    ('itens', 'Instrumentos', 'bi-list-check', 'etapa-itens'),
    ('compras', 'Setor de compras', 'bi-cart', 'etapa-compras'),
    ('propostas', 'Propostas dos fornecedores', 'bi-currency-dollar', 'etapa-cotacoes'),
    ('planejamento', 'Planejamento', 'bi-calendar-check', 'etapa-planejamento'),
    ('execucao', 'Execução', 'bi-wrench-adjustable', 'etapa-planejamento'),
    ('concluida', 'Concluída', 'bi-check-circle', 'etapa-conclusao'),
]
CHAVES = [e[0] for e in ETAPAS]


def _atendimento_executado(a):
    local = a.item_cotacao.local_atendimento
    if local == 'NO_LOCAL':
        return bool(a.data_realizada)
    if local == 'NO_LABORATORIO':
        return bool(a.data_retorno)
    if local == 'COMPRAR_NOVO':
        return bool(a.data_chegada)
    return False


def _criterios(sol):
    """Critérios (texto, ok) por etapa."""
    itens = sol.itens.count()
    cotacoes = sol.cotacoes_fornecedores.filter(ativa=True)
    com_proposta = cotacoes.filter(status__in=['RESPONDIDA', 'ACEITA']).exists()
    aprovada = cotacoes.filter(aprovada=True).exists()
    atend = list(sol.atendimentos.filter(desconsiderado=False).select_related('item_cotacao'))
    planejados = [a for a in atend if a.data_prevista_atendimento]
    executados = [a for a in atend if _atendimento_executado(a)]
    pend_conclusao = sol.pendencias_conclusao() if atend else ['Nenhum atendimento planejado']

    if sol.compras_ativa:
        compras = [('Demanda enviada ao setor de compras', True),
                   ('Etapa de compras encerrada (ao chegar a 1ª proposta ou manualmente)', False)]
    elif sol.compras_concluida_em:
        compras = [('Demanda enviada ao setor de compras', True), ('Etapa de compras encerrada', True)]
    else:
        compras = [('Etapa opcional: sem solicitação em andamento ao setor de compras', True)]

    return {
        'itens': [('Ao menos 1 instrumento na solicitação', itens > 0)],
        'compras': compras,
        'propostas': [
            ('Ao menos 1 proposta de fornecedor respondida', com_proposta),
            ('Ao menos 1 proposta aprovada', aprovada),
        ],
        'planejamento': [
            ('Atendimentos criados a partir da proposta aprovada', bool(atend)),
            ('Todos os atendimentos com data prevista', bool(atend) and len(planejados) == len(atend)),
        ],
        'execucao': [
            ('Todos os atendimentos executados (realização/retorno/chegada)',
             bool(atend) and len(executados) == len(atend)),
        ],
        'concluida': [(p, False) for p in pend_conclusao] or [('Sem pendências de conclusão', True)],
    }


def avaliar(sol):
    """Devolve a lista de etapas com estado e critérios, e o índice da etapa atual."""
    crit = _criterios(sol)
    concluida = sol.status == 'CONCLUIDA'
    etapas, atual = [], None
    for i, (chave, nome, icone, ancora) in enumerate(ETAPAS):
        if chave == 'concluida':
            atendida = concluida
            lista = crit[chave] if not concluida else [('Solicitação concluída', True)]
        else:
            lista = crit[chave]
            atendida = all(ok for _, ok in lista)
        if atual is None and not atendida:
            atual = i
        etapas.append({
            'chave': chave, 'nome': nome, 'icone': icone, 'ancora': ancora, 'indice': i,
            'atendida': atendida,
            'criterios': [{'texto': t, 'ok': ok} for t, ok in lista],
        })
    if atual is None:
        atual = len(ETAPAS) - 1
    for e in etapas:
        e['estado'] = ('atual' if e['indice'] == atual else
                       'feita' if e['indice'] < atual else 'futura')
        e['direcao'] = ('atual' if e['indice'] == atual else
                        'voltar' if e['indice'] < atual else 'avancar')
    return etapas, atual


def _bloqueios_para_voltar(sol, destino_chave):
    """O que seria perdido ao voltar para a etapa `destino_chave` (lista vazia = pode voltar)."""
    atend = list(sol.atendimentos.filter(desconsiderado=False).select_related('item_cotacao'))
    executados = [a for a in atend if _atendimento_executado(a)]
    b = []
    if destino_chave == 'planejamento' and executados:
        b.append(f'{len(executados)} atendimento(s) já executado(s): não é possível desfazer a execução automaticamente.')
    if destino_chave in ('itens', 'compras', 'propostas') and atend:
        b.append(f'{len(atend)} atendimento(s) planejado(s): desconsidere ou remova-os no Planejamento antes de voltar.')
    if destino_chave == 'itens' and sol.cotacoes_fornecedores.filter(ativa=True).exists():
        b.append('Existem propostas ativas: inative-as antes de voltar para os instrumentos.')
    return b


def mover(sol, destino_chave, usuario=None):
    """
    Tenta levar a solicitação à etapa `destino_chave`.
    Devolve dict: ok, mensagem, pendencias[], ancora, executou(bool).
    """
    if destino_chave not in CHAVES:
        return {'ok': False, 'mensagem': 'Etapa inválida.', 'pendencias': []}
    if sol.status == 'CANCELADA':
        return {'ok': False, 'mensagem': 'Solicitação cancelada: reative-a antes de mudar de etapa.', 'pendencias': []}

    etapas, atual = avaliar(sol)
    d = CHAVES.index(destino_chave)
    alvo = etapas[d]
    base = {'ancora': alvo['ancora'], 'executou': False}

    if destino_chave == 'concluida' and sol.status != 'CONCLUIDA':
        # Estar em "Concluída" sem o status final = pronto para concluir: valida e conclui
        pend = sol.pendencias_conclusao()
        if pend:
            return {**base, 'ok': False, 'pendencias': pend,
                    'mensagem': 'A solicitação só pode ser concluída com todas as etapas realizadas e certificados recebidos.'}
        if atual != d:
            faltam = [c['texto'] for c in etapas[atual]['criterios'] if not c['ok']]
            return {**base, 'ok': False, 'ancora': etapas[atual]['ancora'], 'pendencias': faltam,
                    'mensagem': f'Para concluir, atenda antes "{etapas[atual]["nome"]}".'}
        sol.marcar_concluida()
        return {**base, 'ok': True, 'executou': True, 'pendencias': [], 'mensagem': 'Solicitação concluída.'}

    if d == atual:
        return {**base, 'ok': True, 'mensagem': f'Você já está em "{alvo["nome"]}".', 'pendencias': []}

    # ---- Voltar ----
    if d < atual:
        bloqueios = _bloqueios_para_voltar(sol, destino_chave)
        if bloqueios:
            return {**base, 'ok': False, 'mensagem': f'Não é possível voltar para "{alvo["nome"]}".',
                    'pendencias': bloqueios}
        msgs = []
        if sol.status == 'CONCLUIDA':
            sol.reabrir()
            msgs.append('Solicitação reaberta.')
            base['executou'] = True
        if destino_chave == 'compras' and sol.compras_concluida_em:
            sol.compras_concluida_em = None
            sol.save()
            msgs.append('Etapa de compras reaberta.')
            base['executou'] = True
        msgs.append(f'Ajuste o que for necessário em "{alvo["nome"]}".')
        return {**base, 'ok': True, 'mensagem': ' '.join(msgs), 'pendencias': []}

    # ---- Avançar ----
    atual_et = etapas[atual]
    if d > atual + 1:
        faltam = [c['texto'] for c in atual_et['criterios'] if not c['ok']]
        return {**base, 'ok': False, 'ancora': atual_et['ancora'],
                'mensagem': f'Para chegar a "{alvo["nome"]}" conclua antes "{atual_et["nome"]}".',
                'pendencias': faltam}

    # d == atual + 1: avança executando a ação de transição quando existir
    if atual_et['chave'] == 'compras' and sol.compras_ativa:
        sol.compras_concluida_em = timezone.localdate()
        sol.save()
        return {**base, 'ok': True, 'executou': True, 'pendencias': [],
                'mensagem': 'Etapa de compras encerrada.'}
    faltam = [c['texto'] for c in atual_et['criterios'] if not c['ok']]
    if faltam:
        return {**base, 'ok': False, 'ancora': atual_et['ancora'],
                'mensagem': f'Critérios de "{atual_et["nome"]}" ainda não atendidos.', 'pendencias': faltam}
    return {**base, 'ok': True, 'mensagem': f'Siga para "{alvo["nome"]}".', 'pendencias': []}
