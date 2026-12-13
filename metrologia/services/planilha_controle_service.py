# -*- coding: utf-8 -*-
"""
Planilha de Controle de Calibração e Verificação (FOR.139) — templates de metrologia.

Conceito
--------
A planilha-padrão do laboratório tem **uma aba por modelo de equipamento** (no Calibra,
uma aba por ``CategoriaInstrumento``). Todas as abas têm exatamente a mesma estrutura:
cabeçalho em duas linhas (blocos INFORMAÇÕES DO EQUIPAMENTO / REGRAS / CERTIFICADO /
AVALIAÇÃO DOS RESULTADOS), listas suspensas, formatação condicional e fórmulas de
EMA / EME / resultado.

Um *template de planilha de metrologia* é o arquivo .xlsx de uma revisão do formulário
(ex.: ``FOR.139.r01``) com **uma aba-modelo** e o **mapeamento de colunas** (qual coluna
recebe qual campo do Calibra). A partir dele o sistema:

* devolve a planilha-padrão em branco (uma aba por categoria, sem dados); ou
* devolve a planilha preenchida: cada linha = um instrumento × uma calibração × uma faixa
  (mesma granularidade da planilha real); instrumentos sem calibração aparecem com uma
  linha só com a identificação.

As colunas de fórmula (EMA, EME, análise, próxima data) são mantidas do template — o
sistema só grava os dados de entrada, então a planilha continua recalculando no Excel.
"""

import base64
import io
import re
import unicodedata
from collections import OrderedDict
from copy import copy
from datetime import date, datetime

import openpyxl
from dateutil.relativedelta import relativedelta
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.utils import get_column_letter, column_index_from_string
from openpyxl.worksheet.cell_range import MultiCellRange
from openpyxl.worksheet.datavalidation import DataValidation


class ErroPlanilhaMetrologia(Exception):
    """Template inválido ou não utilizável (mensagem já em português para o usuário)."""


# ---------------------------------------------------------------------------
# Catálogo de campos
# ---------------------------------------------------------------------------
# Cada campo: chave, rótulo, apelidos (texto esperado no cabeçalho, sem acento/caixa),
# coluna padrão da revisão FOR.139.r01 e a origem dos dados no Calibra.
#   origem 'sistema'  -> o Calibra grava o valor
#   origem 'manual'   -> o sistema não guarda esse dado; a coluna é mantida em branco
#   origem 'formula'  -> a coluna é fórmula do template e nunca é sobrescrita
CAMPOS = OrderedDict()


def _c(key, label, aliases, coluna, origem='sistema', ajuda=''):
    CAMPOS[key] = {
        'key': key, 'label': label, 'aliases': aliases, 'coluna': coluna,
        'origem': origem, 'ajuda': ajuda,
    }


_c('codigo', 'Código', ['codigo'], 'B', ajuda='TAG do instrumento')
_c('equipamento', 'Equipamento', ['equipamento'], 'C', ajuda='Descrição do instrumento')
_c('setor', 'Setor', ['setor'], 'D')
_c('localizacao', 'Localização / Área', ['localizacao / area', 'localizacao'], 'E')
_c('fabricante', 'Fabricante', ['fabricante'], 'F')
_c('modelo', 'Modelo', ['modelo'], 'G')
_c('serie', 'Nº série', ['n serie', 'no serie', 'numero de serie', 'serie'], 'H')
_c('faixa_indicacao', 'Faixa de Indicação do equipamento',
   ['faixa de indicacao do equipamento', 'faixa de indicacao'], 'I',
   ajuda='Faixa de medição (mínimo a máximo)')
_c('resolucao', 'Resolução', ['resolucao'], 'J')
_c('unidade', 'Unidade', ['unidade'], 'K')
_c('aplicacao', 'Aplicação (Texto)', ['aplicacao'], 'L', ajuda='Cadastro do instrumento')
_c('nominal', 'Tolerância do Processo — Nominal', ['nominal'], 'M')
_c('tolerancia', 'Tolerância do Processo — Tolerância (+/-)',
   ['tolerancia (+/-)', 'tolerancia'], 'N')
_c('requerimento', 'Requerimento', ['requerimento'], 'O', ajuda='Calibração ou Verificação')
_c('frequencia', 'Frequência', ['frequencia'], 'P')
_c('status_equipamento', 'Status do Equipamento', ['status do equipamento'], 'Q')
_c('data_ultima', 'Data Última: Calibração/Verificação',
   ['data ultima: calibracao/verificacao', 'data ultima'], 'R')
_c('numero_certificado', 'Nº do Certificado de Calibração',
   ['n do certificado de calibracao', 'numero do certificado', 'certificado de calibracao'], 'S')
_c('link_certificado', 'Link do Certificado (Drive)',
   ['link do certificado (drive)', 'link do certificado'], 'T')
_c('data_proxima', 'Data Próxima: Calibração/Verificação',
   ['data proxima: calibracao/verificacao', 'data proxima'], 'U',
   ajuda='Fórmula EDATE(última; frequência) quando a frequência é conhecida')
_c('fornecedor', 'Fornecedor ou Prestador de Serviço',
   ['fornecedor ou prestador de servico', 'fornecedor'], 'V')
_c('documento_referencia', 'Documento de Referência (PCP/POP)',
   ['documento de referencia'], 'W', ajuda='Cadastro do instrumento')
_c('ema', 'Critério de Aceitação — EMA', ['criterio de aceitacao'], 'X', origem='formula')
_c('erro', 'Erro (absoluto) do certificado', ['erro (absoluto) do certificado'], 'Y')
_c('incerteza', 'Incerteza (absoluta) do certificado',
   ['incerteza (absoluta) do certificado'], 'Z')
_c('eme', 'Erro Máximo do Equipamento (EME)', ['erro maximo do equipamento'], 'AA',
   origem='formula')
_c('resultado_escolhido', 'Resultado escolhido para análise',
   ['resultado escolhido para analise'], 'AB')
_c('analise', 'Análise resultado do certificado', ['analise resultado do certificado'], 'AC',
   origem='formula')
_c('restricao_status', 'Reprovado / Restrição — Status', ['status'], 'AD',
   ajuda='"Reprovado" se todas as faixas da calibração foram reprovadas; "Restrição" se só algumas; senão "-"')
_c('restricao_faixa', 'Reprovado / Restrição — Faixa de restrição',
   ['faixa de restricao'], 'AE', ajuda='Faixa reprovada, quando o status é "Restrição"')
_c('verificacao', 'Verificação (sem cálculo de EME/EMA)',
   ['verificacao sem calculo de eme e ema', 'verificacao'], 'AF', origem='manual')
_c('observacoes', 'OBSERVAÇÕES', ['observacoes'], 'AG')
_c('data_avaliacao', 'Data da Avaliação', ['data da avaliacao'], 'AH')
_c('responsavel', 'Responsável pela análise', ['responsavel pela analise'], 'AI')

DEFAULT_PRIMEIRA_LINHA = 6
DEFAULT_LINHA_CABECALHO = 4
PREFIXO_ABA_PADRAO = 'Equipamento '

_FREQ_MESES = OrderedDict([
    (1, 'Mensal'), (2, 'Bimestral'), (3, 'Trimestral'), (6, 'Semestral'),
    (12, 'Anual'), (24, 'Bienal'), (36, 'Trienal'),
])
_FREQ_SEMANAS = {'Semanal': 7, 'Quinzenal': 15}


def _norm(txt):
    txt = unicodedata.normalize('NFKD', str(txt or ''))
    txt = ''.join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r'\s+', ' ', txt.replace('º', '').replace('°', '')).strip().lower()
    return txt.rstrip('.')


# ---------------------------------------------------------------------------
# Leitura / detecção do template
# ---------------------------------------------------------------------------
def conteudo_do_template(template):
    """Bytes do .xlsx guardado (base64 no banco, ou arquivo)."""
    if template.arquivo_base64:
        return base64.b64decode(template.arquivo_base64)
    if template.arquivo:
        template.arquivo.seek(0)
        return template.arquivo.read()
    raise ErroPlanilhaMetrologia('O template não tem arquivo anexado.')


def abrir_workbook(conteudo: bytes):
    try:
        return openpyxl.load_workbook(io.BytesIO(conteudo))
    except Exception as exc:  # arquivo corrompido, não é xlsx...
        raise ErroPlanilhaMetrologia(f'Não foi possível abrir a planilha: {exc}')


def detectar_estrutura(ws):
    """
    Descobre a linha do cabeçalho e o mapeamento campo -> coluna olhando o texto dos
    cabeçalhos (duas linhas, por causa de células mescladas como "Tolerância do Processo").

    Retorna ``(linha_cabecalho, primeira_linha_dados, mapa, nao_encontrados)`` onde
    ``mapa`` é ``{campo: 'B'}``.
    """
    melhor = None
    limite_linhas = min(ws.max_row, 15)
    for linha in range(1, limite_linhas + 1):
        achados = _mapear_cabecalho(ws, linha)
        pontos = len(achados)
        if melhor is None or pontos > melhor[0]:
            melhor = (pontos, linha, achados)
    if not melhor or melhor[0] < 8:
        raise ErroPlanilhaMetrologia(
            'Não encontrei o cabeçalho do FOR.139 nesta aba (esperado: Código, Equipamento, '
            'Setor, Fabricante, Modelo...). Confira se enviou a planilha de controle de '
            'calibração e verificação.')
    _, linha, mapa = melhor
    # O cabeçalho ocupa 2 linhas (rótulos mesclados + subcolunas): dados começam depois.
    primeira = linha + 2
    nao_encontrados = [k for k in CAMPOS if k not in mapa]
    return linha, primeira, mapa, nao_encontrados


def _textos_coluna(ws, linha, col):
    """Texto do cabeçalho de uma coluna considerando a linha e a seguinte."""
    out = []
    for r in (linha, linha + 1):
        v = ws.cell(row=r, column=col).value
        if v not in (None, ''):
            out.append(_norm(v))
    return out


def _mapear_cabecalho(ws, linha):
    candidatos = []  # (pontos, campo, coluna)
    for col in range(1, min(ws.max_column, 60) + 1):
        textos = _textos_coluna(ws, linha, col)
        if not textos:
            continue
        for key, campo in CAMPOS.items():
            for tx in textos:
                for i, alias in enumerate(campo['aliases']):
                    if tx == alias:
                        candidatos.append((3 - min(i, 1), key, col))
                    elif alias in tx and len(alias) >= 6:
                        candidatos.append((1, key, col))
    # Atribuição gulosa: maior pontuação primeiro, cada campo e coluna usados uma vez.
    candidatos.sort(key=lambda t: (-t[0], t[2]))
    mapa, cols_usadas = {}, set()
    for _, key, col in candidatos:
        if key in mapa or col in cols_usadas:
            continue
        mapa[key] = get_column_letter(col)
        cols_usadas.add(col)
    return mapa


def analisar_template(conteudo: bytes, aba=None):
    """Valida o arquivo e devolve um resumo para guardar no template."""
    wb = abrir_workbook(conteudo)
    nome_aba = aba if aba in wb.sheetnames else wb.sheetnames[0]
    ws = wb[nome_aba]
    linha, primeira, mapa, faltando = detectar_estrutura(ws)
    return {
        'abas': wb.sheetnames,
        'aba_modelo': nome_aba,
        'linha_cabecalho': linha,
        'primeira_linha_dados': primeira,
        'mapeamento': mapa,
        'nao_encontrados': faltando,
        'ultima_linha_modelo': ws.max_row,
    }


# ---------------------------------------------------------------------------
# Dados do Calibra -> linhas
# ---------------------------------------------------------------------------
def texto_frequencia(meses):
    if not meses:
        return ''
    return _FREQ_MESES.get(int(meses), f'{int(meses)} meses')


def _num(v):
    """Decimal -> float (o Excel precisa de número, não de texto)."""
    return None if v is None else float(v)


def _fmt_faixa(fx):
    def n(d):
        s = format(d.normalize(), 'f') if d is not None else ''
        return s
    return f'{n(fx.valor_minimo)} a {n(fx.valor_maximo)}'


def linhas_do_instrumento(inst, base_url='', link_externo=False):
    """
    Linhas de dados (dict campo->valor) de um instrumento: uma por calibração × faixa,
    da mais antiga para a mais recente. Sem calibração: uma linha só com identificação.
    """
    base = {
        'codigo': inst.tag,
        'equipamento': inst.descricao,
        'setor': inst.setor.nome if inst.setor_id else None,
        'localizacao': inst.localizacao,
        'aplicacao': inst.aplicacao or None,
        'documento_referencia': inst.documento_referencia or None,
        'fabricante': inst.fabricante,
        'modelo': inst.modelo,
        'serie': inst.serie,
        'requerimento': inst.get_acao_display(),
        'frequencia': texto_frequencia(inst.frequencia_efetiva_meses),
        'status_equipamento': 'Ativo' if inst.ativo else 'Inativo',
        '_freq_meses': inst.frequencia_efetiva_meses,
    }
    faixas = list(inst.faixas.select_related('unidade').order_by('valor_minimo', 'valor_maximo'))
    inst_aplicacoes = list(inst.aplicacoes_unidade.all())

    def aplicacao_da(unidade_id):
        for a in inst_aplicacoes:
            if a.unidade_id == unidade_id and (a.aplicacao or '').strip():
                return a.aplicacao
        return base['aplicacao']
    historicos = list(
        inst.historicos.prefetch_related('resultados_faixa__faixa__unidade')
        .order_by('data_calibracao', 'id'))

    if not historicos:
        linhas = []
        for fx in (faixas or [None]):
            linha = dict(base)
            if fx is not None:
                linha.update(_dados_faixa(fx))
                linha['aplicacao'] = aplicacao_da(fx.unidade_id)
                linha['tolerancia'] = _num(fx.tolerancia_mais_menos)
                linha['nominal'] = _num(fx.nominal)
            elif inst.tolerancia_processo is not None:
                linha['tolerancia'] = _num(inst.tolerancia_processo)
            linhas.append(linha)
        return linhas

    linhas = []
    for h in historicos:
        comuns = dict(base)
        comuns.update({
            'fabricante': h.equip_fabricante or inst.fabricante,
            'modelo': h.equip_modelo or inst.modelo,
            'serie': h.equip_serie or inst.serie,
            'status_equipamento': h.equip_status or base['status_equipamento'],
            'data_ultima': h.data_calibracao,
            'numero_certificado': h.numero_certificado if h.certificado_preenchido else None,
            'link_certificado': _link_certificado(h, base_url, link_externo),
            'fornecedor': h.fornecedor or ('Interno' if h.tipo_calibracao == 'INTERNA' else None),
            'observacoes': h.observacoes or None,
            'resultado_escolhido': h.get_criterio_resultado_display() if h.criterio_resultado else None,
            'data_avaliacao': h.data_aprovacao,
            'responsavel': h.responsavel,
            '_proxima_fixa': _proxima_divergente(h, inst.frequencia_efetiva_meses),
        })
        resultados = sorted(
            h.resultados_faixa.all(),
            key=lambda r: (r.valor_minimo, r.valor_maximo, r.id))
        if not resultados:
            linha = dict(comuns)
            linha['erro'] = _num(h.erro_encontrado)
            linha['incerteza'] = _num(h.incerteza)
            linha['tolerancia'] = _num(h.tolerancia_usada)
            if len(faixas) == 1:
                linha.update(_dados_faixa(faixas[0]))
                linha['aplicacao'] = aplicacao_da(faixas[0].unidade_id)
            linha['restricao_status'] = 'Reprovado' if h.resultado == 'REPROVADO' else '-'
            linhas.append(linha)
            continue
        # A análise é por unidade de medida: reprovar todas as faixas de °C é "Reprovado" para °C
        # mesmo que as de % tenham passado.
        def unidade_de(r):
            return r.faixa.unidade_id if r.faixa_id else None
        total_un, reprov_un = {}, {}
        for r in resultados:
            u = unidade_de(r)
            total_un[u] = total_un.get(u, 0) + 1
            reprov_un[u] = reprov_un.get(u, 0) + (r.resultado == 'REPROVADO')
        for r in resultados:
            linha = dict(comuns)
            if r.faixa_id:
                linha.update(_dados_faixa(r.faixa))
                linha['aplicacao'] = aplicacao_da(r.faixa.unidade_id)
            else:
                linha['faixa_indicacao'] = f'{r.valor_minimo.normalize():f} a {r.valor_maximo.normalize():f}'
            linha['nominal'] = _num(r.nominal)
            linha['tolerancia'] = _num(r.tolerancia)
            linha['erro'] = _num(r.erro)
            linha['incerteza'] = _num(r.incerteza)
            if r.resultado != 'REPROVADO':
                linha['restricao_status'] = '-'
            elif reprov_un[unidade_de(r)] == total_un[unidade_de(r)]:
                linha['restricao_status'] = 'Reprovado'
            else:
                linha['restricao_status'] = 'Restrição'
                linha['restricao_faixa'] = linha.get('faixa_indicacao')
            linhas.append(linha)
    return linhas


def _proxima_divergente(h, meses):
    """Próxima data cadastrada no histórico quando difere de última + frequência (senão None)."""
    if not h.proxima_calibracao:
        return None
    if not meses:
        return h.proxima_calibracao
    esperada = h.data_calibracao + relativedelta(months=int(meses))
    return h.proxima_calibracao if h.proxima_calibracao != esperada else None


def _link_certificado(h, base_url='', link_externo=False):
    """Link da coluna do certificado: por padrão o de visualização do Calibra (quando há arquivo);
    com ``link_externo`` prioriza o link externo (Drive). Um serve de reserva do outro.
    Sem nenhum dos dois, cai no link da pasta da categoria do instrumento."""
    externo = h.link_certificado or None
    interno = None
    if h.certificado or h.certificado_carimbado:
        from django.urls import reverse
        from qms.views import token_certificado_publico
        interno = f"{(base_url or '').rstrip('/')}{reverse('certificado_publico', args=[token_certificado_publico(h.pk)])}"
    base = (externo or interno) if link_externo else (interno or externo)
    # sem link definitivo do certificado: usa o link geral da pasta da categoria do instrumento (se houver)
    return base or h.link_certificado_efetivo[0] or None


def _dados_faixa(fx):
    return {
        'faixa_indicacao': _fmt_faixa(fx),
        'resolucao': _num(fx.resolucao),
        'unidade': fx.unidade.nome if fx.unidade_id else None,
        'nominal': _num(fx.nominal),
        'tolerancia': _num(fx.tolerancia_mais_menos),
    }


def nome_da_aba(categoria, prefixo, usados):
    base = re.sub(r'[\\/*?:\[\]]', '_', f'{prefixo}{categoria.nome}').strip()[:31] or 'Equipamento'
    nome, n = base, 2
    while nome.lower() in usados:
        sufixo = f' ({n})'
        nome = base[:31 - len(sufixo)] + sufixo
        n += 1
    usados.add(nome.lower())
    return nome


# ---------------------------------------------------------------------------
# Geração
# ---------------------------------------------------------------------------
def _copiar_regras(origem, destino, ultima_linha, primeira_linha_dados, ultima_linha_modelo):
    """
    ``copy_worksheet`` não leva listas suspensas, formatação condicional nem painéis
    congelados. Copia tudo isso, esticando os intervalos até a última linha usada.
    """
    def esticar(ref):
        return re.sub(r'(\d+)$', lambda m: str(ultima_linha)
                      if int(m.group(1)) >= ultima_linha_modelo else m.group(1), ref)

    for dv in origem.data_validations.dataValidation:
        novo = DataValidation(
            type=dv.type, formula1=dv.formula1, formula2=dv.formula2, operator=dv.operator,
            allow_blank=dv.allow_blank, showErrorMessage=dv.showErrorMessage,
            showInputMessage=dv.showInputMessage, errorTitle=dv.errorTitle, error=dv.error,
            promptTitle=dv.promptTitle, prompt=dv.prompt)
        novo.sqref = MultiCellRange(' '.join(
            ':'.join(esticar(p) for p in str(rng).split(':')) for rng in dv.sqref.ranges))
        destino.add_data_validation(novo)

    cf = ConditionalFormattingList()
    for rng, regras in origem.conditional_formatting._cf_rules.items():
        ref = ' '.join(':'.join(esticar(p) for p in str(r).split(':'))
                       for r in str(rng.sqref).split())
        for regra in regras:
            cf.add(ref, copy(regra))
    destino.conditional_formatting = cf
    destino.freeze_panes = f'A{primeira_linha_dados}'


# ``ifs(`` puro ou ``_xludf.ifs(`` (como o Google Sheets/LibreOffice gravam) -> ``_xlfn.IFS(``
_IFS_SEM_PREFIXO = re.compile(r'(?:(?<![\w.])|_xludf\.)ifs\(', re.IGNORECASE)


def _normalizar_formulas(ws):
    """
    Funções do Excel 2019+ precisam do prefixo ``_xlfn.`` no arquivo. O modelo em branco do
    FOR.139 traz ``ifs(`` sem ele, o que dá ``#NAME?`` na coluna de análise do resultado.
    """
    for row in ws.iter_rows():
        for cell in row:
            v = cell.value
            if isinstance(v, ArrayFormula):
                v.text = _IFS_SEM_PREFIXO.sub('_xlfn.IFS(', v.text or '')
            elif isinstance(v, str) and v.startswith('='):
                cell.value = _IFS_SEM_PREFIXO.sub('_xlfn.IFS(', v)


def _limpar_dados_do_modelo(ws, mapa, primeira, ultima):
    """
    O arquivo enviado pode ser uma planilha já preenchida (ex.: a de um ano anterior).
    Esvazia as células de entrada da aba-modelo, preservando fórmulas e o '-' padrão da
    coluna de status de restrição, para que só os dados do Calibra apareçam nas cópias.
    """
    for key, letra in mapa.items():
        campo = CAMPOS.get(key)
        if not campo or campo['origem'] == 'formula':
            continue
        for r in range(primeira, ultima + 1):
            cell = ws[f'{letra}{r}']
            if isinstance(cell.value, ArrayFormula) or (
                    isinstance(cell.value, str) and cell.value.startswith('=')
                    and key != 'data_proxima'):
                continue
            cell.value = '-' if key == 'restricao_status' else None


def _corrigir_eme(ws, mapa, primeira, ultima):
    """
    EME = |erro| + |incerteza|. A fórmula do modelo (Y + Z) deixa erro e incerteza de sinais
    opostos se cancelarem (ex.: -0,001 + 0,001 = 0). Só reescreve células que já têm fórmula.
    """
    erro, inc, eme = mapa.get('erro'), mapa.get('incerteza'), mapa.get('eme')
    if not (erro and inc and eme):
        return
    for r in range(primeira, ultima + 1):
        cell = ws[f'{eme}{r}']
        nova = f'=IF({erro}{r}="","-",ABS({erro}{r})+ABS({inc}{r}))'
        if isinstance(cell.value, ArrayFormula):
            cell.value = ArrayFormula(cell.coordinate, nova)
        elif isinstance(cell.value, str) and cell.value.startswith('='):
            cell.value = nova


def _proteger_analise(ws, mapa, primeira, ultima):
    """
    A análise (AC) só confere se a Incerteza está vazia. Faltando o Erro ou a Tolerância, o EME
    ou o critério viram "-" e a comparação ``"-">número`` dá #VALUE!. Passa a mostrar "-"
    enquanto EME ou critério não forem números. Só mexe em células com fórmula.
    """
    inc, eme, ema, analise = (mapa.get(k) for k in ('incerteza', 'eme', 'ema', 'analise'))
    if not (inc and eme and ema and analise):
        return
    for r in range(primeira, ultima + 1):
        cell = ws[f'{analise}{r}']
        velho = f'IF({inc}{r}="","-",'
        novo = f'IF(OR({inc}{r}="",NOT(ISNUMBER({eme}{r})),NOT(ISNUMBER({ema}{r}))),"-",'
        if isinstance(cell.value, ArrayFormula):
            if velho in (cell.value.text or ''):
                cell.value = ArrayFormula(cell.coordinate, cell.value.text.replace(velho, novo, 1))
        elif isinstance(cell.value, str) and cell.value.startswith('=') and velho in cell.value:
            cell.value = cell.value.replace(velho, novo, 1)


def _estender_linhas(ws, de_linha, ate_linha, modelo_linha, max_col, letra_constante=None):
    """Replica estilo e fórmulas da última linha-modelo nas linhas novas."""
    for r in range(de_linha, ate_linha + 1):
        ws.row_dimensions[r].height = ws.row_dimensions[modelo_linha].height
        for c in range(1, max_col + 1):
            src = ws.cell(row=modelo_linha, column=c)
            dst = ws.cell(row=r, column=c)
            dst._style = copy(src._style)
            if isinstance(src.value, ArrayFormula):
                dst.value = ArrayFormula(
                    dst.coordinate,
                    Translator(src.value.text, origin=src.coordinate).translate_formula(dst.coordinate))
            elif isinstance(src.value, str) and src.value.startswith('='):
                dst.value = Translator(src.value, origin=src.coordinate).translate_formula(dst.coordinate)
            elif src.value is not None and letra_constante and c == column_index_from_string(letra_constante):
                dst.value = src.value


def _escrever_linha(ws, row, linha, mapa):
    for key, letra in mapa.items():
        campo = CAMPOS.get(key)
        if not campo or campo['origem'] != 'sistema':
            continue
        if key == 'data_proxima':
            continue  # tratado abaixo (fórmula)
        valor = linha.get(key)
        if valor is None:
            continue
        cell = ws[f'{letra}{row}']
        cell.value = valor
        if isinstance(valor, (date, datetime)):
            cell.number_format = 'dd/mm/yyyy'
        elif key == 'link_certificado' and str(valor).lower().startswith(('http://', 'https://')):
            cell.hyperlink = str(valor)

    letra_prox = mapa.get('data_proxima')
    letra_ult = mapa.get('data_ultima')
    if letra_prox and letra_ult and linha.get('data_ultima'):
        meses = linha.get('_freq_meses')
        if linha.get('_proxima_fixa'):
            ws[f'{letra_prox}{row}'] = linha['_proxima_fixa']
            ws[f'{letra_prox}{row}'].number_format = 'dd/mm/yyyy'
        elif meses:
            ws[f'{letra_prox}{row}'] = f'=EDATE({letra_ult}{row},{int(meses)})'
            ws[f'{letra_prox}{row}'].number_format = 'dd/mm/yyyy'


class SemCategoria:
    """Categoria fictícia para instrumentos sem categoria (vira a aba 'Sem categoria')."""
    pk = None
    nome = 'Sem categoria'


def gerar_planilha(template, categorias, preencher=True, incluir_sem_categoria=False,
                   base_url='', link_externo=False):
    """
    Gera o .xlsx a partir do template: uma aba por categoria (clone da aba-modelo).

    ``categorias``: iterável de ``CategoriaInstrumento``.
    ``base_url``: endereço do Calibra para montar o link de visualização do certificado;
    ``link_externo=True`` troca a prioridade para o link externo (Drive).
    ``preencher=False`` devolve a planilha-padrão em branco (só as abas e o cabeçalho).
    Retorna ``(bytes, resumo)`` com ``resumo = {'abas': [...], 'linhas': int}``.
    """
    categorias = list(categorias)
    if incluir_sem_categoria and preencher:
        from metrologia.models import Instrumento
        if Instrumento.objects.filter(categoria__isnull=True).exists():
            categorias.append(SemCategoria())
    if not categorias:
        raise ErroPlanilhaMetrologia('Nenhuma categoria de equipamento para gerar.')

    wb = abrir_workbook(conteudo_do_template(template))
    nome_modelo = template.aba_modelo if template.aba_modelo in wb.sheetnames else wb.sheetnames[0]
    modelo = wb[nome_modelo]
    for outra in [n for n in wb.sheetnames if n != nome_modelo]:
        del wb[outra]  # a saída só tem as abas geradas, nunca as demais abas do arquivo enviado
    modelo.title = '__modelo__'  # libera o nome original para a aba da categoria
    _normalizar_formulas(modelo)
    mapa = {k: v for k, v in (template.mapeamento_colunas or {}).items() if k in CAMPOS}
    if not mapa:
        mapa = detectar_estrutura(modelo)[2]
    primeira = template.primeira_linha_dados or DEFAULT_PRIMEIRA_LINHA
    ultima_modelo = modelo.max_row
    _limpar_dados_do_modelo(modelo, mapa, primeira, ultima_modelo)
    _corrigir_eme(modelo, mapa, primeira, ultima_modelo)
    _proteger_analise(modelo, mapa, primeira, ultima_modelo)
    max_col = modelo.max_column
    prefixo = template.prefixo_aba if template.prefixo_aba is not None else PREFIXO_ABA_PADRAO

    # Linha-modelo para estilos/fórmulas: a 2ª linha de dados (a 1ª costuma ter ajustes).
    linha_modelo = min(primeira + 1, ultima_modelo)

    usados = set()
    resumo = {'abas': [], 'linhas': 0}
    for cat in categorias:
        ws = wb.copy_worksheet(modelo)
        ws.title = nome_da_aba(cat, prefixo, usados)

        linhas = []
        if preencher:
            from metrologia.models import Instrumento
            filtro = {'categoria': cat} if cat.pk else {'categoria__isnull': True}
            instrumentos = (Instrumento.objects.filter(**filtro)
                            .select_related('setor', 'categoria').order_by('tag'))
            for inst in instrumentos:
                linhas.extend(linhas_do_instrumento(inst, base_url, link_externo))

        ultima = max(ultima_modelo, primeira + len(linhas) - 1)
        if ultima > ultima_modelo:
            _estender_linhas(ws, ultima_modelo + 1, ultima, linha_modelo, max_col, mapa.get('restricao_status'))
        _copiar_regras(modelo, ws, ultima, primeira, ultima_modelo)

        for i, linha in enumerate(linhas):
            _escrever_linha(ws, primeira + i, linha, mapa)

        resumo['abas'].append({'nome': ws.title, 'categoria': cat.nome, 'linhas': len(linhas)})
        resumo['linhas'] += len(linhas)

    wb.remove(modelo)
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue(), resumo
