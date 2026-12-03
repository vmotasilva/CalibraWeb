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

from django.db import transaction
from openpyxl.utils import column_index_from_string

from metrologia.models import Instrumento
from metrologia.services import planilha_controle_service as svc

VAZIOS = {'', '-', 'n/a', 'na', 'nao consta', 'não consta'}
LIMITE_DOCUMENTO = Instrumento._meta.get_field('documento_referencia').max_length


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
                for k in ('codigo', 'aplicacao', 'documento_referencia') if k in mapa}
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
                'variacoes': {}})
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
            if aplicar:
                inst.save(update_fields=mudou)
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
    if rel['abas_ignoradas']:
        partes.append('Abas fora do padrão ignoradas: ' + ', '.join(rel['abas_ignoradas']) + '.')
    return ' '.join(partes)
