# -*- coding: utf-8 -*-
"""
Pendências de preenchimento da planilha FOR.139: campos que a planilha controla e que o
Calibra ainda não tem, listados por tipo para serem preenchidos (um por um, na tela).

Tipos (chave -> o que falta):
  aplicacao, documento_referencia   instrumento
  nominal, tolerancia               faixa de medição
  link_certificado, criterio_resultado   calibração
  erro, incerteza                   resultado de faixa (ou a calibração, quando não há faixas);
                                    não se aplicam a faixa rejeitada nem à calibração de critério 'Faixa de Trabalho'
"""

import io
from decimal import Decimal, InvalidOperation

import openpyxl
from django.db import transaction
from openpyxl.styles import Alignment, Font, PatternFill

from django.db.models import Count, Exists, Min, OuterRef, Q, Subquery

from metrologia.models import AplicacaoUnidade, ArquivoPadrao, FaixaMedicao, HistoricoCalibracao, Instrumento, ResultadoFaixaCalibracao

# chave -> (rótulo, nível, tipo de campo)
TIPOS = {
    'aplicacao': ('Aplicação (texto)', 'instrumento', 'texto'),
    'aplicacao_unidade': ('Aplicação por unidade de medida', 'faixa', 'texto'),
    'documento_referencia': ("Documento de referência (PCP's controlados no Qualiex)", 'instrumento', 'texto'),
    'nominal': ('Nominal', 'faixa', 'numero'),
    'tolerancia': ('Tolerância (+/-)', 'faixa', 'numero'),
    'link_certificado': ('Link do certificado (Drive)', 'calibracao', 'url'),
    'erro': ('Erro (absoluto) do certificado', 'resultado', 'numero'),
    'incerteza': ('Incerteza (absoluta) do certificado', 'resultado', 'numero'),
    'criterio_resultado': ('Resultado escolhido para análise do certificado', 'calibracao', 'escolha'),
    # calibrações sem selo RBC: o certificado não traz a rastreabilidade, então os padrões
    # usados e seus certificados precisam estar no Calibra
    'padroes_utilizados': ('Padrões utilizados (calibração sem selo RBC)', 'calibracao', 'texto'),
    'anexo_padrao': ('Anexo do certificado dos padrões (sem selo RBC)', 'padrao', 'url'),
    'anexo_certificado': ('Anexo do certificado (sem arquivo nem link)', 'calibracao', 'url'),
}

# Visão "por campo": erro e incerteza aparecem juntos numa só lista (uma linha por faixa, com os
# dois campos). Os tipos 'erro' e 'incerteza' continuam existindo para a planilha e a visão por categoria.
COMBINADO = 'erro_incerteza'
TIPOS_TELA = dict(TIPOS, **{COMBINADO: ('Erro e incerteza (absolutos) do certificado', 'resultado', 'combinado')})


def cartoes_tela(incluir_inativos=False, so_ultima=True):
    """[(chave, rótulo, qtd)] dos cartões da visão por campo (erro e incerteza juntos)."""
    return [(k, v[0], queryset(k, incluir_inativos, so_ultima).count())
            for k, v in TIPOS_TELA.items() if k not in ('erro', 'incerteza')]


class ErroPreenchimento(ValueError):
    pass


def _instrumentos(incluir_inativos):
    qs = Instrumento.objects.all()
    return qs if incluir_inativos else qs.filter(ativo=True)


def _calibracoes(incluir_inativos, so_ultima):
    qs = HistoricoCalibracao.objects.filter(instrumento__in=_instrumentos(incluir_inativos))
    if so_ultima:
        ultima = (HistoricoCalibracao.objects.filter(instrumento=OuterRef('instrumento'))
                  .order_by('-data_calibracao').values('data_calibracao')[:1])
        qs = qs.filter(data_calibracao=Subquery(ultima))
    return qs.select_related('instrumento__categoria')


def queryset(tipo, incluir_inativos=False, so_ultima=True):
    """Registros com o campo vazio, mais recentes primeiro nas calibrações."""
    if tipo not in TIPOS_TELA:
        raise ErroPreenchimento('Campo desconhecido.')
    if tipo == 'aplicacao_unidade':
        # equipamento com mais de uma unidade: uma aplicação para cada unidade (1 faixa por par)
        multi = (_instrumentos(incluir_inativos).annotate(n=Count('faixas__unidade', distinct=True))
                 .filter(n__gt=1).values('pk'))
        com_texto = AplicacaoUnidade.objects.filter(
            instrumento=OuterRef('instrumento'), unidade=OuterRef('unidade')).exclude(aplicacao='')
        representantes = (FaixaMedicao.objects.values('instrumento', 'unidade')
                          .annotate(m=Min('pk')).values('m'))
        return (FaixaMedicao.objects.filter(instrumento__in=multi, pk__in=representantes)
                .annotate(tem=Exists(com_texto)).filter(tem=False)
                .select_related('instrumento', 'unidade').order_by('instrumento__tag', 'unidade__nome'))
    if tipo in ('aplicacao', 'documento_referencia'):
        campo = 'aplicacao' if tipo == 'aplicacao' else 'documento_referencia'
        qs = _instrumentos(incluir_inativos).filter(
            Q(**{f'{campo}__isnull': True}) | Q(**{campo: ''}))
        if tipo == 'aplicacao':  # com várias unidades, vale a aplicação de cada unidade
            qs = qs.annotate(n_un=Count('faixas__unidade', distinct=True)).filter(n_un__lte=1)
        return qs.order_by('tag')
    if tipo in ('nominal', 'tolerancia'):
        campo = 'nominal' if tipo == 'nominal' else 'tolerancia_mais_menos'
        return (FaixaMedicao.objects.filter(instrumento__in=_instrumentos(incluir_inativos),
                                            **{f'{campo}__isnull': True})
                .select_related('instrumento', 'unidade').order_by('instrumento__tag', 'valor_minimo'))
    cal = _calibracoes(incluir_inativos, so_ultima)
    if tipo == 'padroes_utilizados':
        com_padrao = ArquivoPadrao.objects.filter(historico=OuterRef('pk'), tipo='PADRAO')
        return (cal.filter(tem_selo_rbc=False).filter(Q(link_padroes='') | Q(link_padroes__isnull=True))
                .annotate(tem=Exists(com_padrao)).filter(tem=False)
                .order_by('instrumento__tag', '-data_calibracao'))
    if tipo == 'anexo_padrao':
        return (ArquivoPadrao.objects.filter(historico__in=cal.filter(tem_selo_rbc=False), tipo='PADRAO')
                .filter(Q(arquivo='') | Q(arquivo__isnull=True), Q(link='') | Q(link__isnull=True))
                .select_related('historico__instrumento')
                .order_by('historico__instrumento__tag', '-historico__data_calibracao', 'nome'))
    if tipo == 'anexo_certificado':
        return (cal.filter(Q(certificado='') | Q(certificado__isnull=True),
                           Q(link_certificado='') | Q(link_certificado__isnull=True))
                .order_by('instrumento__tag', '-data_calibracao'))
    if tipo == 'link_certificado':
        return cal.filter(Q(link_certificado__isnull=True) | Q(link_certificado='')).order_by(
            'instrumento__tag', '-data_calibracao')
    if tipo == 'criterio_resultado':
        # sem critério a escolher quando todas as faixas foram rejeitadas
        ok = ResultadoFaixaCalibracao.objects.filter(historico=OuterRef('pk'), rejeitada=False)
        rej = ResultadoFaixaCalibracao.objects.filter(historico=OuterRef('pk'), rejeitada=True)
        return (cal.filter(criterio_resultado='').annotate(tem_ok=Exists(ok), tem_rej=Exists(rej))
                .exclude(tem_ok=False, tem_rej=True).order_by('instrumento__tag', '-data_calibracao'))
    if tipo == COMBINADO:
        falta = Q(erro__isnull=True) | Q(incerteza__isnull=True)
    else:
        falta = Q(**{f"{'erro' if tipo == 'erro' else 'incerteza'}__isnull": True})
    return (ResultadoFaixaCalibracao.objects
            .filter(falta, historico__in=cal.exclude(criterio_resultado='FAIXA_TRABALHO'), rejeitada=False)
            .select_related('historico__instrumento', 'faixa__unidade')
            .order_by('historico__instrumento__tag', '-historico__data_calibracao', 'valor_minimo'))


def contagens(incluir_inativos=False, so_ultima=True):
    return {t: queryset(t, incluir_inativos, so_ultima).count() for t in TIPOS}


def descrever(tipo, obj):
    """(código, descrição, valor atual) para exibir a linha."""
    nivel = TIPOS_TELA[tipo][1]
    if nivel == 'instrumento':
        return obj.tag, obj.descricao, ''
    if tipo == 'aplicacao_unidade':
        return obj.instrumento.tag, f'Unidade {obj.unidade.nome} — {obj.instrumento.descricao}', ''
    if nivel == 'faixa':
        return (obj.instrumento.tag, f'Faixa {obj.valor_minimo.normalize():f} a {obj.valor_maximo.normalize():f} '
                f'{obj.unidade.nome}', '')
    if nivel == 'calibracao':
        return (obj.instrumento.tag,
                f'Certificado {obj.numero_certificado} — {obj.data_calibracao:%d/%m/%Y}', '')
    if nivel == 'padrao':
        h = obj.historico
        return (h.instrumento.tag, f'Padrão {obj.nome} — cert. {h.numero_certificado} '
                f'({h.data_calibracao:%d/%m/%Y})', '')
    h = obj.historico
    return (h.instrumento.tag, f'Cert. {h.numero_certificado} ({h.data_calibracao:%d/%m/%Y}) — faixa '
            f'{obj.valor_minimo.normalize():f} a {obj.valor_maximo.normalize():f}', '')


def certificado_url(tipo, obj):
    """Endereço para visualizar o certificado da calibração da linha (arquivo no sistema ou link
    externo); '' quando a pendência não é de calibração ou não há certificado."""
    from django.urls import reverse
    nivel = TIPOS_TELA[tipo][1]
    if nivel == 'calibracao':
        h = obj
    elif nivel in ('resultado', 'padrao'):
        h = obj.historico
    else:
        return ''
    if h.certificado or h.certificado_carimbado:
        return reverse('visualizar_certificado', args=[h.pk])
    return h.link_certificado or ''


def historico_id(tipo, obj):
    """ID do registro de calibração (certificado) da linha; None quando a pendência não é de calibração."""
    nivel = TIPOS_TELA[tipo][1]
    if nivel == 'calibracao':
        return obj.pk
    if nivel in ('resultado', 'padrao'):
        return obj.historico_id
    return None


def pasta_categoria_url(tipo, obj):
    """Link da pasta padrão (Drive) da categoria do instrumento da linha, quando cadastrado em
    Categorias; '' caso contrário. É só um atalho: não substitui o link direto do certificado."""
    nivel = TIPOS_TELA[tipo][1]
    if nivel == 'calibracao':
        inst = obj.instrumento
    elif nivel in ('resultado', 'padrao'):
        inst = obj.historico.instrumento
    else:
        inst = getattr(obj, 'instrumento', obj)
    cat = getattr(inst, 'categoria', None)
    return (cat.link_pasta_certificados or '') if cat is not None else ''


def _com_anexo(nome, tipo):
    """Padrões/auxiliares já cadastrados com esse código e algum anexo (arquivo ou link), mais recentes primeiro."""
    return (ArquivoPadrao.objects.filter(nome__iexact=nome, tipo=tipo)
            .filter(~Q(arquivo='') | ~Q(link=''))
            .select_related('historico').order_by('-historico__data_calibracao', '-pk'))


def _reaproveitar_anexo(novo):
    """Se o código já foi usado em outro certificado, herda arquivo, link, certificado e validade."""
    ref = _com_anexo(novo.nome, novo.tipo).first()
    if ref:
        novo.nome = ref.nome
        novo.arquivo, novo.link = ref.arquivo, ref.link
        novo.certificado_ref, novo.validade, novo.descricao = ref.certificado_ref, ref.validade, ref.descricao


def sugestoes_anexo(padrao):
    """Links já usados por outros registros do mesmo código: [(link, 'cert. X — dd/mm/aaaa')]."""
    vistos, saida = set(), []
    for r in _com_anexo(padrao.nome, padrao.tipo).exclude(pk=padrao.pk).exclude(link=''):
        if r.link not in vistos:
            vistos.add(r.link)
            saida.append((r.link, f'cert. {r.historico.numero_certificado} — {r.historico.data_calibracao:%d/%m/%Y}'))
    return saida[:8]


def codigos_conhecidos():
    """Códigos de padrões e auxiliares já cadastrados, para busca/autocompletar ('aux:' nos auxiliares)."""
    padroes = ArquivoPadrao.objects.filter(tipo='PADRAO').values_list('nome', flat=True).distinct()
    aux = ArquivoPadrao.objects.filter(tipo='AUXILIAR').values_list('nome', flat=True).distinct()
    return sorted(set(padroes)) + ['aux:' + n for n in sorted(set(aux))]


def _decimal(txt):
    try:
        return Decimal(txt.strip().replace(',', '.'))
    except (InvalidOperation, AttributeError):
        raise ErroPreenchimento(f"'{txt}' não é um número válido.")


LIMITE_LINK = 2000


def _validar_link(valor):
    if not valor.lower().startswith(('http://', 'https://')):
        raise ErroPreenchimento('O link deve começar com http:// ou https://.')
    if len(valor) > LIMITE_LINK:
        raise ErroPreenchimento(f'O link tem {len(valor)} caracteres; o limite é {LIMITE_LINK}.')


def salvar(tipo, pk, valor):
    """Grava um valor. Vazio = ignora (devolve False). Lança ErroPreenchimento se inválido."""
    valor = (valor or '').strip()
    if not valor:
        return False
    nivel = TIPOS[tipo][1]
    if tipo in ('anexo_padrao', 'anexo_certificado'):
        _validar_link(valor)
    if tipo == 'padroes_utilizados':
        hist = HistoricoCalibracao.objects.get(pk=pk)
        # vários códigos separados por ';'. Prefixo "aux:" = equipamento auxiliar (opcional).
        for parte in [p.strip() for p in valor.split(';') if p.strip()]:
            tipo_arq = 'PADRAO'
            if parte.lower().startswith('aux:'):
                tipo_arq, parte = 'AUXILIAR', parte[4:].strip()
            if not parte:
                continue
            if len(parte) > ArquivoPadrao._meta.get_field('nome').max_length:
                raise ErroPreenchimento('Código do padrão muito longo.')
            novo = ArquivoPadrao(historico=hist, nome=parte, tipo=tipo_arq)
            _reaproveitar_anexo(novo)
            novo.save()
    elif tipo == 'anexo_padrao':
        ArquivoPadrao.objects.filter(pk=pk).update(link=valor)
    elif tipo == 'anexo_certificado':
        HistoricoCalibracao.objects.filter(pk=pk).update(link_certificado=valor)
    elif nivel == 'instrumento':
        obj = Instrumento.objects.get(pk=pk)
        if tipo == 'documento_referencia':
            limite = Instrumento._meta.get_field('documento_referencia').max_length
            if len(valor) > limite:
                raise ErroPreenchimento(f'{obj.tag}: documento passa de {limite} caracteres.')
        setattr(obj, tipo, valor)
        obj.save(update_fields=[tipo])
    elif tipo == 'aplicacao_unidade':
        fx = FaixaMedicao.objects.get(pk=pk)
        AplicacaoUnidade.objects.update_or_create(
            instrumento_id=fx.instrumento_id, unidade_id=fx.unidade_id, defaults={'aplicacao': valor})
    elif nivel == 'faixa':
        obj = FaixaMedicao.objects.get(pk=pk)
        campo = 'nominal' if tipo == 'nominal' else 'tolerancia_mais_menos'
        setattr(obj, campo, _decimal(valor))
        obj.save(update_fields=[campo])
    elif nivel == 'calibracao':
        obj = HistoricoCalibracao.objects.get(pk=pk)
        if tipo == 'link_certificado':
            _validar_link(valor)
            obj.link_certificado = valor
        else:
            opcoes = dict(HistoricoCalibracao.CRITERIO_RESULTADO_CHOICES)
            por_rotulo = {r.lower(): c for c, r in opcoes.items()}
            valor = por_rotulo.get(valor.lower(), valor)
            if valor not in opcoes:
                raise ErroPreenchimento('Escolha uma das opções.')
            obj.criterio_resultado = valor
        obj.save(update_fields=[tipo])
    else:
        obj = ResultadoFaixaCalibracao.objects.get(pk=pk)
        setattr(obj, tipo, _decimal(valor))
        obj.save()  # recalcula EME e resultado da faixa
    return True


TIPOS_NAO_ATENDE = ('erro', 'incerteza', COMBINADO)


def marcar_nao_atende(tipo, pks, justificativa, resultado_encontrado='', tipo_rejeicao='RESTRICAO'):
    """Marca em lote as faixas pendentes (erro/incerteza) como 'não atende' o certificado, com a
    justificativa informada. Só mexe em registros que ainda estão na lista de pendências."""
    justificativa = (justificativa or '').strip()
    if tipo not in TIPOS_NAO_ATENDE:
        raise ErroPreenchimento('Esta ação vale só para Erro e Incerteza.')
    if not justificativa:
        raise ErroPreenchimento('Informe a justificativa para marcar como "não atende".')
    if tipo_rejeicao not in ('RESTRICAO', 'REPROVACAO', 'CONCESSAO'):
        tipo_rejeicao = 'RESTRICAO'
    pks = [int(p) for p in pks]
    alvo = queryset(tipo, incluir_inativos=True, so_ultima=False).filter(pk__in=pks)
    hist_ids = list(alvo.values_list('historico_id', flat=True).distinct())
    n = alvo.update(rejeitada=True, tipo_rejeicao=tipo_rejeicao,
                       justificativa_rejeicao=justificativa,
                       resultado_encontrado=(resultado_encontrado or '').strip()[:300])
    if tipo_rejeicao == 'REPROVACAO' and hist_ids:  # reprovação: o certificado inteiro fica reprovado
        from metrologia.models import HistoricoCalibracao
        HistoricoCalibracao.objects.filter(pk__in=hist_ids).update(resultado='REPROVADO')
    return n


TIPOS_COM_UPLOAD = ('anexo_certificado', 'anexo_padrao')
EXT_UPLOAD = ('.pdf', '.png', '.jpg', '.jpeg')
MAX_UPLOAD_MB = 20


def salvar_arquivo(tipo, pk, arquivo):
    """Anexa um arquivo enviado (upload) à pendência de anexo. Devolve True se gravou."""
    if tipo not in TIPOS_COM_UPLOAD:
        raise ErroPreenchimento('Este campo não aceita arquivo.')
    if not arquivo.name.lower().endswith(EXT_UPLOAD):
        raise ErroPreenchimento(f'{arquivo.name}: envie PDF ou imagem (PNG/JPG).')
    if arquivo.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise ErroPreenchimento(f'{arquivo.name}: passa de {MAX_UPLOAD_MB} MB.')
    if tipo == 'anexo_certificado':
        obj = HistoricoCalibracao.objects.get(pk=pk)
        obj.certificado.save(arquivo.name, arquivo, save=False)
        obj.save(update_fields=['certificado'])
    else:
        obj = ArquivoPadrao.objects.get(pk=pk)
        obj.arquivo.save(arquivo.name, arquivo, save=False)
        obj.save(update_fields=['arquivo'])
    return True


# ---------------------------------------------------------------------------------------------
# Visão por categoria do instrumento
# ---------------------------------------------------------------------------------------------

_CAMINHO_CATEGORIA = {'instrumento': 'categoria_id', 'faixa': 'instrumento__categoria_id',
                      'calibracao': 'instrumento__categoria_id',
                      'resultado': 'historico__instrumento__categoria_id',
                      'padrao': 'historico__instrumento__categoria_id'}


def valor_atual(obj, campo):
    """Valor já gravado (erro/incerteza) como texto para preencher o campo; '' se vazio."""
    v = getattr(obj, campo, None)
    return '' if v is None else format(v.normalize(), 'f')


def _tipos_visao():
    """Tipos exibidos nas telas: erro e incerteza viram um só (combinado)."""
    return {k: v for k, v in TIPOS_TELA.items() if k not in ('erro', 'incerteza')}


def contagens_por_categoria(incluir_inativos=False, so_ultima=True):
    """{categoria_id ou None: total de pendências}."""
    total = {}
    for tipo, (_, nivel, _) in _tipos_visao().items():
        for cat in queryset(tipo, incluir_inativos, so_ultima).values_list(_CAMINHO_CATEGORIA[nivel], flat=True):
            total[cat] = total.get(cat, 0) + 1
    return total


def itens_da_categoria(categoria, incluir_inativos=False, so_ultima=True):
    """
    Lista simples das pendências de uma categoria (id, ``None`` = sem categoria). Cada item:
    ``tag``, ``instrumento`` (descrição), ``certificado``/``data`` (vazios nas pendências de
    cadastro), ``tipo``/``rotulo``/``ordem_tipo``, ``pk``, ``campo`` e ``registro``.
    """
    itens = []
    for n, (tipo, (rotulo, nivel, campo)) in enumerate(_tipos_visao().items()):
        qs = _filtrar(queryset(tipo, incluir_inativos, so_ultima), nivel, categoria)
        for o in qs:
            tag, desc, _ = descrever(tipo, o)
            hist = o if nivel == 'calibracao' else (o.historico if nivel in ('resultado', 'padrao') else None)
            inst = o if nivel == 'instrumento' else (hist.instrumento if hist else o.instrumento)
            itens.append({
                'tag': tag, 'instrumento': inst.descricao,
                'certificado': hist.numero_certificado if hist else '',
                'data': hist.data_calibracao if hist else None,
                'tipo': tipo, 'rotulo': rotulo, 'ordem_tipo': n, 'pk': o.pk, 'campo': campo,
                'registro': '' if nivel == 'instrumento' else desc,
                'erro_atual': valor_atual(o, 'erro'), 'incerteza_atual': valor_atual(o, 'incerteza'),
                'cert_url': certificado_url(tipo, o),
                'hist_id': hist.pk if hist else None,
                'sugestoes': sugestoes_anexo(o) if tipo == 'anexo_padrao' else []})
    return itens


def pendencias_da_categoria(categoria, incluir_inativos=False, so_ultima=True):
    """Pendências de uma categoria agrupadas por instrumento (``[{'tag','descricao','itens'}]``)."""
    grupos = {}
    for i in itens_da_categoria(categoria, incluir_inativos, so_ultima):
        g = grupos.setdefault(i['tag'], {'tag': i['tag'], 'descricao': i['instrumento'], 'itens': []})
        g['itens'].append(i)
    return [grupos[t] for t in sorted(grupos)]


# Camadas de agrupamento que o usuário pode empilhar, na ordem em que escolher
CAMADAS = {'tag': 'Tag', 'certificado': 'Nº de certificado', 'tipo': 'Tipo de pendência'}


def ordem_valida(texto):
    """'tag,tipo' -> ['tag', 'tipo'] (só camadas conhecidas, sem repetir, na ordem dada)."""
    saida = []
    for parte in (texto or '').split(','):
        parte = parte.strip()
        if parte in CAMADAS and parte not in saida:
            saida.append(parte)
    return saida


def _chave_camada(camada, i):
    if camada == 'tag':
        return (i['tag'],)
    if camada == 'tipo':
        return (i['ordem_tipo'],)
    # certificado: mais recente primeiro; pendências de cadastro (sem certificado) por último
    if not i['certificado'] and not i['data']:
        return (1, 0, '')
    return (0, -(i['data'].toordinal() if i['data'] else 0), i['certificado'])


def _titulo_camada(camada, i):
    if camada == 'tag':
        return f"{i['tag']} — {i['instrumento']}"
    if camada == 'tipo':
        return i['rotulo']
    if not i['certificado'] and not i['data']:
        return 'Sem certificado (cadastro do instrumento / faixa)'
    quando = f" — {i['data']:%d/%m/%Y}" if i['data'] else ''
    return f"Certificado {i['certificado']}{quando}"


def agrupar(itens, ordem):
    """
    Monta a lista de linhas para exibir, com cabeçalhos aninhados nas camadas de ``ordem``
    (a 1ª camada é o degrau mais externo). Devolve
    ``[{'tipo_linha': 'cabecalho', 'nivel', 'titulo', 'qtd'} | {'tipo_linha': 'item', 'nivel', 'item'}]``.
    Dentro do último degrau os itens saem por tag, certificado e tipo.
    """
    restantes = [c for c in ('tag', 'certificado', 'tipo') if c not in ordem]
    sequencia = list(ordem) + restantes

    def chave(i):
        return tuple(_chave_camada(c, i) for c in sequencia)

    ordenados = sorted(itens, key=chave)
    contagem = {}
    for i in ordenados:
        for n in range(1, len(ordem) + 1):
            k = tuple(chave(i)[:n])
            contagem[k] = contagem.get(k, 0) + 1

    linhas, anterior = [], None
    for i in ordenados:
        c = chave(i)
        for n, camada in enumerate(ordem):
            if anterior is None or c[:n + 1] != anterior[:n + 1]:
                linhas.append({'tipo_linha': 'cabecalho', 'nivel': n, 'camada': camada,
                               'titulo': _titulo_camada(camada, i), 'qtd': contagem[tuple(c[:n + 1])]})
        linhas.append({'tipo_linha': 'item', 'nivel': len(ordem), 'item': i})
        anterior = c
    return linhas


# ---------------------------------------------------------------------------------------------
# Planilha para preenchimento em massa (exporta e reimporta)
# ---------------------------------------------------------------------------------------------

CABECALHO = ['Tipo', 'ID', 'Código', 'Registro', 'Campo', 'Valor a preencher']
TODAS = 'todas'


def _filtrar(qs, nivel, categoria):
    if categoria == TODAS:
        return qs
    caminho = _CAMINHO_CATEGORIA[nivel]
    return qs.filter(**{caminho: categoria}) if categoria is not None else qs.filter(**{caminho + '__isnull': True})


def exportar_xlsx(tipo=None, categoria=TODAS, incluir_inativos=False, so_ultima=True):
    """
    Planilha com as pendências (um tipo ou todos; uma categoria ou todas). A coluna
    "Valor a preencher" é a única a editar: devolvida ao Calibra, grava o que estiver preenchido.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Pendências'
    ws.append(CABECALHO)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F4E78')
    destaque = PatternFill('solid', fgColor='FFF2CC')
    for t, (rotulo, nivel, campo) in TIPOS.items():
        if tipo and t != tipo:
            continue
        qs = _filtrar(queryset(t, incluir_inativos, so_ultima), nivel, categoria)
        for o in qs.iterator():
            cod, desc, _ = descrever(t, o)
            ws.append([t, o.pk, cod, desc, rotulo, None])
            ws.cell(ws.max_row, 6).fill = destaque
    nota = wb.create_sheet('Como preencher')
    for linha in (
        'Preencha somente a coluna "Valor a preencher" (amarela) da aba Pendências.',
        'Não altere as colunas Tipo e ID: é por elas que o Calibra localiza o registro.',
        'Linhas deixadas em branco são ignoradas.',
        'Números: use vírgula ou ponto (ex.: 0,25). Link: começa com http:// ou https://.',
        'Padrões utilizados: informe o código; vários separados por ";" e "aux:" antes do código para equipamento auxiliar. Código já usado em outro certificado herda o anexo.',
        'Resultado escolhido: "Maior Erro e Incerteza" ou "Faixa de Trabalho".'):
        nota.append([linha])
    nota.column_dimensions['A'].width = 100
    for col, w in zip('ABCDEF', (22, 8, 12, 60, 44, 34)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


@transaction.atomic
def importar_xlsx(conteudo, aplicar=False):
    """
    Lê a planilha exportada e grava os valores preenchidos. Sem ``aplicar`` só simula
    (valida cada linha). Devolve o relatório; linhas com erro não impedem as demais.
    """
    try:
        wb = openpyxl.load_workbook(io.BytesIO(conteudo), data_only=True)
    except Exception as exc:
        raise ErroPreenchimento(f'Não foi possível abrir a planilha: {exc}')
    ws = wb['Pendências'] if 'Pendências' in wb.sheetnames else wb.worksheets[0]
    cab = [str(c.value or '').strip() for c in ws[1]]
    if cab[:2] != CABECALHO[:2] or 'Valor a preencher' not in cab:
        raise ErroPreenchimento('Planilha fora do padrão: use o arquivo exportado pela tela de pendências.')
    i_valor = cab.index('Valor a preencher')

    rel = {'aplicar': aplicar, 'lidas': 0, 'gravaveis': 0, 'em_branco': 0, 'erros': [], 'por_tipo': {}}
    for n, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        tipo, pk = (row[0] or ''), row[1]
        if not tipo and pk is None:
            continue
        rel['lidas'] += 1
        valor = row[i_valor] if len(row) > i_valor else None
        if valor is None or str(valor).strip() == '':
            rel['em_branco'] += 1
            continue
        if tipo not in TIPOS:
            rel['erros'].append({'linha': n, 'codigo': row[2], 'motivo': f"Tipo '{tipo}' desconhecido."})
            continue
        try:
            with transaction.atomic():
                # grava sempre dentro de um savepoint; na simulação desfaz em seguida
                salvar(tipo, int(pk), str(valor))
                if not aplicar:
                    transaction.set_rollback(True)
            rel['gravaveis'] += 1
            rel['por_tipo'][tipo] = rel['por_tipo'].get(tipo, 0) + 1
        except ErroPreenchimento as exc:
            rel['erros'].append({'linha': n, 'codigo': row[2], 'motivo': str(exc)})
        except (TypeError, ValueError, LookupError):
            rel['erros'].append({'linha': n, 'codigo': row[2], 'motivo': 'Registro não encontrado (ID inválido).'})
    return rel


def resumo_importacao(rel):
    verbo = 'Gravados' if rel['aplicar'] else 'Seriam gravados'
    txt = (f"{verbo} {rel['gravaveis']} valor(es) de {rel['lidas']} linha(s) "
           f"({rel['em_branco']} em branco).")
    if rel['erros']:
        txt += f" {len(rel['erros'])} linha(s) com erro: " + '; '.join(
            f"linha {e['linha']} ({e['codigo']}): {e['motivo']}" for e in rel['erros'][:8]) + \
            ('…' if len(rel['erros']) > 8 else '')
    return txt
