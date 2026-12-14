# -*- coding: utf-8 -*-
"""
Importação em lote de **Aplicação** e **Documento de referência** a partir da planilha de
controle FOR.139 (ex.: a da Tecnolens, com uma aba por modelo de equipamento).

Regras
------
* O instrumento é localizado pelo **Código** (coluna B) = ``Instrumento.tag`` (sem caixa/espaços).
* Em cada aba o cabeçalho é detectado pelo texto (mesma lógica do template); abas que não
  são do formulário são ignoradas e listadas.
* Uma mesma TAG tem várias linhas (calibrações/faixas) e o texto pode variar entre elas;
  vale o **último valor preenchido** (a linha mais recente) e a TAG é sinalizada como
  *com variações* para revisão.
* ``''``, ``-`` e ``N/A`` contam como vazio.
* Por padrão **só preenche campos vazios**; ``sobrescrever=True`` troca o que já existe.
* ``aplicar=False`` apenas simula e devolve o relatório.
"""

import re
from collections import OrderedDict
from datetime import date, datetime

from django.db import transaction
from openpyxl.utils import column_index_from_string

from metrologia.models import AplicacaoUnidade, Instrumento
from metrologia.services import planilha_controle_service as svc

VAZIOS = {'', '-', 'n/a', 'na', 'nao consta', 'não consta'}
LIMITE_DOCUMENTO = Instrumento._meta.get_field('documento_referencia').max_length


def _norm_unidade(v):
    """°C/ºC, µ/μ e caixa viram a mesma coisa para comparar nomes de unidade."""
    return re.sub(r'\s+', '', str(v or '').replace('º', '°').replace('μ', 'µ')).lower()


def _limpar(v):
    if v is None:
        return ''
    txt = re.sub(r'[ \t]+', ' ', str(v).replace('\r', '')).strip()
    txt = re.sub(r'\s*\n\s*', '\n', txt)
    return '' if txt.lower() in VAZIOS else txt


def ler_planilha(conteudo: bytes):
    """
    Lê todas as abas e devolve ``(por_tag, abas_ignoradas)``;
    ``por_tag[tag] = {'aba', 'aplicacao', 'documento_referencia', 'variacoes': {campo: n}}``.
    """
    wb = svc.abrir_workbook(conteudo)
    por_tag, ignoradas = OrderedDict(), []
    for ws in wb.worksheets:
        try:
            linha, primeira, mapa, _ = svc.detectar_estrutura(ws)
        except svc.ErroPlanilhaMetrologia:
            ignoradas.append(ws.title)
            continue
        cols = {k: column_index_from_string(mapa[k])
                for k in ('codigo', 'aplicacao', 'documento_referencia', 'unidade') if k in mapa}
        if 'codigo' not in cols or not ({'aplicacao', 'documento_referencia'} & set(cols)):
            ignoradas.append(ws.title)
            continue
        vistos = {}
        for row in ws.iter_rows(min_row=primeira):
            codigo = _limpar(row[cols['codigo'] - 1].value if len(row) >= cols['codigo'] else None)
            if not codigo:
                continue
            item = por_tag.setdefault(codigo.upper(), {
                'tag': codigo, 'aba': ws.title, 'aplicacao': '', 'documento_referencia': '',
                'variacoes': {}, 'por_unidade': {}})
            unidade = ''
            if 'unidade' in cols and len(row) >= cols['unidade']:
                unidade = _norm_unidade(_limpar(row[cols['unidade'] - 1].value))
            if unidade and 'aplicacao' in cols and len(row) >= cols['aplicacao']:
                txt = _limpar(row[cols['aplicacao'] - 1].value)
                if txt:
                    item['por_unidade'][unidade] = txt  # o último de cada unidade vence
            for campo in ('aplicacao', 'documento_referencia'):
                if campo not in cols or len(row) < cols[campo]:
                    continue
                valor = _limpar(row[cols[campo] - 1].value)
                if not valor:
                    continue
                dist = vistos.setdefault((codigo.upper(), campo), set())
                dist.add(valor)
                item[campo] = valor  # o último preenchido vence
                if len(dist) > 1:
                    item['variacoes'][campo] = len(dist)
    return por_tag, ignoradas


@transaction.atomic
def importar(conteudo: bytes, aplicar=False, sobrescrever=False):
    """Importa e devolve o relatório (dict). Só grava com ``aplicar=True`` (tudo ou nada)."""
    por_tag, ignoradas = ler_planilha(conteudo)
    instrumentos = {i.tag.strip().upper(): i for i in Instrumento.objects.all()}

    rel = {
        'aplicar': aplicar, 'sobrescrever': sobrescrever,
        'tags_na_planilha': len(por_tag), 'abas_ignoradas': ignoradas,
        'atualizados': [], 'sem_alteracao': [], 'nao_encontrados': [],
        'conflitos': [], 'valores_longos': [], 'com_variacoes': [],
        'campos_gravados': {'aplicacao': 0, 'documento_referencia': 0},
    }
    for chave, dados in por_tag.items():
        inst = instrumentos.get(chave)
        if inst is None:
            rel['nao_encontrados'].append(dados['tag'])
            continue
        if dados['variacoes']:
            rel['com_variacoes'].append({
                'tag': inst.tag, 'campos': sorted(dados['variacoes'])})
        mudou = []
        # equipamento com mais de uma unidade: uma aplicação para cada unidade
        unidades = {_norm_unidade(a.unidade.nome): a.unidade for a in
                    (inst.faixas.select_related('unidade'))}
        if len(unidades) > 1 and dados['por_unidade']:
            ja = {_norm_unidade(a.unidade.nome): a for a in inst.aplicacoes_unidade.select_related('unidade')}
            textos = set()
            for chave, texto in dados['por_unidade'].items():
                un = unidades.get(chave)
                if un is None:
                    continue
                textos.add(texto)
                atual_u = (ja[chave].aplicacao if chave in ja else '').strip()
                if texto == atual_u or (atual_u and not sobrescrever):
                    continue
                rel['campos_gravados']['aplicacao'] += 1
                mudou.append(f'aplicacao[{un.nome}]')
                if aplicar:
                    AplicacaoUnidade.objects.update_or_create(
                        instrumento=inst, unidade=un, defaults={'aplicacao': texto})
            if len(textos) == 1 and len(dados['por_unidade']) > 1:
                rel.setdefault('mesma_em_todas_unidades', []).append(inst.tag)
            dados = dict(dados, aplicacao='')  # a geral não vale: cada unidade tem a sua
        for campo in ('aplicacao', 'documento_referencia'):
            novo = dados[campo]
            atual = (getattr(inst, campo) or '').strip()
            if not novo or novo == atual:
                continue
            if campo == 'documento_referencia' and len(novo) > LIMITE_DOCUMENTO:
                rel['valores_longos'].append({'tag': inst.tag, 'campo': campo, 'tamanho': len(novo)})
                continue
            if atual and not sobrescrever:
                rel['conflitos'].append({'tag': inst.tag, 'campo': campo, 'atual': atual, 'planilha': novo})
                continue
            setattr(inst, campo, novo)
            mudou.append(campo)
            rel['campos_gravados'][campo] += 1
        if mudou:
            rel['atualizados'].append({'tag': inst.tag, 'campos': mudou})
            campos_inst = [c for c in mudou if not c.startswith('aplicacao[')]
            if aplicar and campos_inst:
                inst.save(update_fields=campos_inst)
        else:
            rel['sem_alteracao'].append(inst.tag)
    return rel


def resumo_texto(rel):
    """Mensagem curta para mostrar ao usuário."""
    g = rel['campos_gravados']
    verbo = 'Gravados' if rel['aplicar'] else 'Seriam gravados'
    partes = [
        f"{verbo}: {g['aplicacao']} aplicação(ões) e {g['documento_referencia']} documento(s) de referência "
        f"em {len(rel['atualizados'])} instrumento(s) ({rel['tags_na_planilha']} TAGs na planilha)."]
    if rel['nao_encontrados']:
        partes.append(f"{len(rel['nao_encontrados'])} TAG(s) não existem no Calibra: "
                      + ', '.join(rel['nao_encontrados'][:15]) + ('…' if len(rel['nao_encontrados']) > 15 else '') + '.')
    if rel['conflitos']:
        partes.append(f"{len(rel['conflitos'])} campo(s) já preenchidos e diferentes foram mantidos "
                      "(marque *sobrescrever* para trocar).")
    if rel['com_variacoes']:
        partes.append(f"{len(rel['com_variacoes'])} TAG(s) tinham textos diferentes entre linhas; usei o mais recente: "
                      + ', '.join(v['tag'] for v in rel['com_variacoes'][:15])
                      + ('…' if len(rel['com_variacoes']) > 15 else '') + '.')
    if rel['valores_longos']:
        partes.append(f"{len(rel['valores_longos'])} documento(s) passam de {LIMITE_DOCUMENTO} caracteres e não foram importados.")
    if rel.get('mesma_em_todas_unidades'):
        partes.append(f"{len(rel['mesma_em_todas_unidades'])} instrumento(s) têm o mesmo texto em todas as unidades "
                      "(revise para diferenciar): " + ', '.join(rel['mesma_em_todas_unidades'][:15]) + '.')
    if rel['abas_ignoradas']:
        partes.append('Abas fora do padrão ignoradas: ' + ', '.join(rel['abas_ignoradas']) + '.')
    return ' '.join(partes)


# ---------------------------------------------------------------------------------------------
# Histórico por calibração: identidade do equipamento, status e link do certificado
# ---------------------------------------------------------------------------------------------

def _como_data(v):
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


def _inverter_dia_mes(d):
    try:
        return date(d.year, d.day, d.month)
    except ValueError:
        return None


def _norm_cert(v):
    return re.sub(r'\s+', '', str(v or '')).upper()


def ler_calibracoes(conteudo: bytes):
    """
    Lê as calibrações da planilha: ``{(TAG, certificado, data): {...}}`` com fabricante, modelo,
    série, status e o link (hyperlink da coluna do certificado). Linhas sem certificado e sem
    data (só cadastro) não entram. Em várias faixas da mesma calibração vale o 1º preenchido.
    """
    wb = svc.abrir_workbook(conteudo)
    saida = OrderedDict()
    for ws in wb.worksheets:
        try:
            _, primeira, mapa, _ = svc.detectar_estrutura(ws)
        except svc.ErroPlanilhaMetrologia:
            continue
        col = {k: column_index_from_string(v) for k, v in mapa.items()}
        if not {'codigo', 'data_ultima'} <= set(col):
            continue

        def cel(row, chave):
            i = col.get(chave)
            return row[i - 1] if i and len(row) >= i else None

        for row in ws.iter_rows(min_row=primeira):
            c = cel(row, 'codigo')
            tag = _limpar(c.value if c else None)
            data = _como_data(cel(row, 'data_ultima').value) if cel(row, 'data_ultima') else None
            cert_cel = cel(row, 'numero_certificado')
            cert = _limpar(cert_cel.value if cert_cel else None)
            if not tag or not data:
                continue
            item = saida.setdefault((tag.upper(), _norm_cert(cert), data), {
                'tag': tag, 'certificado': cert, 'data': data, 'aba': ws.title,
                'equip_fabricante': '', 'equip_modelo': '', 'equip_serie': '',
                'equip_status': '', 'link_certificado': '', 'criterio_resultado': '',
                'data_avaliacao': None})
            if item['data_avaliacao'] is None and cel(row, 'data_avaliacao') is not None:
                item['data_avaliacao'] = _como_data(cel(row, 'data_avaliacao').value)
            for campo, chave in (('equip_fabricante', 'fabricante'), ('equip_modelo', 'modelo'),
                                 ('equip_serie', 'serie'), ('equip_status', 'status_equipamento')):
                cc = cel(row, chave)
                if not item[campo] and cc is not None:
                    item[campo] = _limpar(cc.value)
            ce = cel(row, 'resultado_escolhido')
            if ce is not None and not item['criterio_resultado']:
                txt = _limpar(ce.value).lower()
                item['criterio_resultado'] = ('MAIOR_ERRO_INCERTEZA' if 'maior' in txt
                                              else 'FAIXA_TRABALHO' if 'faixa' in txt else '')
            lk = cel(row, 'link_certificado')
            if lk is not None and not item['link_certificado']:
                alvo = (lk.hyperlink.target if lk.hyperlink else None) or _limpar(lk.value)
                if (alvo and str(alvo).lower().startswith(('http://', 'https://'))
                        and '/certificado-bytes/' not in str(alvo)
                        and '/certificado/ver/' not in str(alvo)):  # link interno do Calibra não é link externo
                    item['link_certificado'] = str(alvo)[:2000]
    return saida


def _localizar_historico(candidatos, cert, data):
    """(historico, motivo) — motivo: 'exata', 'data trocada', 'certificado diferente' ou None."""
    trocada = _inverter_dia_mes(data)
    for motivo, datas in (('exata', {data}), ('data trocada', {trocada} - {None})):
        achados = [h for h in candidatos
                   if h.data_calibracao in datas and cert and _norm_cert(h.numero_certificado) == cert]
        if achados:
            return achados[0], motivo
    por_data = [h for h in candidatos if h.data_calibracao == data]
    if len(por_data) == 1:
        return por_data[0], 'certificado diferente'
    return None, None


@transaction.atomic
def importar_historico(conteudo: bytes, aplicar=False, sobrescrever=False):
    """
    Grava, em cada calibração já existente no Calibra, o equipamento que foi calibrado
    (fabricante, modelo, série, status) e o link do certificado, a partir da planilha.
    Só preenche o que está vazio, salvo ``sobrescrever``. Não cria nem altera datas.
    """
    from metrologia.models import HistoricoCalibracao

    calibracoes = ler_calibracoes(conteudo)
    instrumentos = {i.tag.strip().upper(): i for i in Instrumento.objects.all()}
    historicos = {}
    for h in HistoricoCalibracao.objects.select_related('instrumento'):
        historicos.setdefault(h.instrumento_id, []).append(h)

    rel = {'aplicar': aplicar, 'calibracoes_na_planilha': len(calibracoes),
           'atualizadas': 0, 'sem_alteracao': 0, 'campos': {}, 'tags_nao_encontradas': [],
           'sem_correspondencia': [], 'datas_trocadas': [], 'certificado_diferente': []}
    usados = set()
    for (tag_up, cert, data), d in calibracoes.items():
        inst = instrumentos.get(tag_up)
        if inst is None:
            if d['tag'] not in rel['tags_nao_encontradas']:
                rel['tags_nao_encontradas'].append(d['tag'])
            continue
        cands = [h for h in historicos.get(inst.id, []) if h.pk not in usados]
        h, motivo = _localizar_historico(cands, cert, data)
        if h is None:
            rel['sem_correspondencia'].append({'tag': inst.tag, 'certificado': d['certificado'], 'data': data})
            continue
        usados.add(h.pk)
        if motivo == 'data trocada':
            rel['datas_trocadas'].append({'tag': inst.tag, 'certificado': d['certificado'],
                                          'data_planilha': data, 'data_sistema': h.data_calibracao})
        elif motivo == 'certificado diferente':
            rel['certificado_diferente'].append({'tag': inst.tag, 'planilha': d['certificado'],
                                                 'sistema': h.numero_certificado, 'data': data})
        mudou = []
        for campo in ('equip_fabricante', 'equip_modelo', 'equip_serie', 'equip_status',
                       'link_certificado', 'criterio_resultado'):
            novo = d[campo]
            atual = getattr(h, campo) or ''
            if not novo or novo == atual or (atual and not sobrescrever):
                continue
            setattr(h, campo, novo)
            mudou.append(campo)
            rel['campos'][campo] = rel['campos'].get(campo, 0) + 1
        if mudou:
            rel['atualizadas'] += 1
            if aplicar:
                h.save(update_fields=mudou)
        else:
            rel['sem_alteracao'] += 1
    return rel


def resumo_historico_texto(rel):
    verbo = 'Gravadas' if rel['aplicar'] else 'Seriam gravadas'
    c = rel['campos']
    partes = [
        f"{verbo} {rel['atualizadas']} calibração(ões) de {rel['calibracoes_na_planilha']} na planilha "
        f"(equipamento: {max(c.get('equip_fabricante', 0), c.get('equip_serie', 0))}, "
        f"status: {c.get('equip_status', 0)}, links: {c.get('link_certificado', 0)})."]
    if rel['datas_trocadas']:
        partes.append(f"{len(rel['datas_trocadas'])} calibração(ões) casaram com dia e mês invertidos "
                      "(o sistema tem a data trocada; nada foi alterado).")
    if rel['sem_correspondencia']:
        partes.append(f"{len(rel['sem_correspondencia'])} calibração(ões) da planilha não existem no Calibra.")
    if rel['tags_nao_encontradas']:
        partes.append('TAGs inexistentes: ' + ', '.join(rel['tags_nao_encontradas'][:10]) + '.')
    return ' '.join(partes)


@transaction.atomic
def corrigir_datas_invertidas(conteudo: bytes, aplicar=False):
    """
    Corrige calibrações cujo sistema tem **dia e mês invertidos** em relação à planilha
    (só quando o código e o número do certificado conferem e a data é exatamente a inversa).

    Ajusta ``data_calibracao``; ``data_aprovacao`` se também estiver invertida; e
    ``proxima_calibracao`` apenas quando era a derivada (data antiga + frequência).
    Sem ``aplicar`` só simula. Tudo ou nada.
    """
    from dateutil.relativedelta import relativedelta
    from metrologia.models import HistoricoCalibracao

    calibracoes = ler_calibracoes(conteudo)
    instrumentos = {i.tag.strip().upper(): i for i in Instrumento.objects.all()}
    historicos = {}
    for h in HistoricoCalibracao.objects.select_related('instrumento'):
        historicos.setdefault(h.instrumento_id, []).append(h)

    rel = {'aplicar': aplicar, 'corrigidas': [], 'ja_corretas': 0, 'puladas': []}
    usados = set()
    for (tag_up, cert, data), d in calibracoes.items():
        inst = instrumentos.get(tag_up)
        if inst is None or not cert:
            continue
        cands = [h for h in historicos.get(inst.id, []) if h.pk not in usados]
        h, motivo = _localizar_historico(cands, cert, data)
        if h is None or motivo == 'certificado diferente':
            continue
        usados.add(h.pk)
        if motivo == 'exata':
            rel['ja_corretas'] += 1
            continue
        # data trocada: confere que não cria duplicidade com outra calibração do mesmo certificado
        if any(o.pk != h.pk and o.data_calibracao == data and _norm_cert(o.numero_certificado) == cert
               for o in historicos.get(inst.id, [])):
            rel['puladas'].append({'tag': inst.tag, 'certificado': d['certificado'],
                                   'motivo': 'já existe outra calibração com a data da planilha'})
            continue
        antes = {'data_calibracao': h.data_calibracao, 'data_aprovacao': h.data_aprovacao,
                 'proxima_calibracao': h.proxima_calibracao}
        meses = inst.frequencia_efetiva_meses
        derivada = h.proxima_calibracao == h.data_calibracao + relativedelta(months=meses)
        h.data_calibracao = data
        av = d.get('data_avaliacao')
        if av and h.data_aprovacao == _inverter_dia_mes(av) and av != h.data_aprovacao:
            h.data_aprovacao = av
        if derivada or not antes['proxima_calibracao']:
            h.proxima_calibracao = data + relativedelta(months=meses)
        depois = {'data_calibracao': h.data_calibracao, 'data_aprovacao': h.data_aprovacao,
                  'proxima_calibracao': h.proxima_calibracao}
        rel['corrigidas'].append({'tag': inst.tag, 'certificado': d['certificado'],
                                  'antes': antes, 'depois': depois})
        if aplicar:
            h.save(update_fields=[k for k in antes if antes[k] != depois[k]])
    return rel


def resumo_datas_texto(rel):
    verbo = 'Corrigidas' if rel['aplicar'] else 'Seriam corrigidas'
    txt = f"{verbo} {len(rel['corrigidas'])} calibração(ões) com dia e mês invertidos; {rel['ja_corretas']} já estavam corretas."
    if rel['puladas']:
        txt += f" {len(rel['puladas'])} puladas (duplicidade)."
    return txt
