# -*- coding: utf-8 -*-
"""
Controle de Treinamento (FOR.092) - template com CAMPOS DEFINIDOS.

Conceito (o mesmo da Auditoria ISO): antes de enviar o arquivo, marcam-se os
campos do Calibra que devem alimentar a planilha. O arquivo (que muda a cada
revisão do formulário) apenas "recebe" a posição de cada campo (aba + coluna,
ou célula). Ao substituir o arquivo, as posições são revalidadas pelo texto do
cabeçalho e realinhadas quando possível.

O preenchimento é feito direto no XML do .xlsx (sem openpyxl), para preservar
100% do original: estilos, validações, formatações condicionais, gráficos,
tabela dinâmica, cabeçalho/rodapé, proteção etc.
"""

import io
import re
import unicodedata
import zipfile
from collections import OrderedDict
from datetime import date, datetime
from xml.sax.saxutils import escape as _esc, unescape as _unesc

# ==============================================================================
# CATÁLOGO DE CAMPOS (o que o Calibra sabe entregar)
# ==============================================================================

BLOCO_PARAMETRO = 'PARAMETRO'
BLOCO_TREINAMENTO = 'TREINAMENTO'
BLOCO_COLABORADOR = 'COLABORADOR'


def _norm(txt):
    """Normaliza texto de cabeçalho: sem acento, minúsculo, sem pontuação."""
    if txt is None:
        return ''
    txt = unicodedata.normalize('NFKD', str(txt))
    txt = ''.join(c for c in txt if not unicodedata.combining(c)).lower()
    txt = re.sub(r'[^a-z0-9]+', ' ', txt)
    return txt.strip()


def _campo(key, label, aliases, obrigatorio=False, fixo=False, ajuda=''):
    return {
        'key': key, 'label': label, 'aliases': [_norm(a) for a in aliases],
        'obrigatorio': obrigatorio, 'fixo': fixo, 'ajuda': ajuda,
    }


CATALOGO = OrderedDict([
    (BLOCO_PARAMETRO, {
        'label': 'Parâmetros do período (células únicas)',
        'descricao': 'Células do formulário que recebem o período extraído (ex.: "Período de Consulta" do Dashboard).',
        'tipo': 'celula',
        'campos': [
            _campo('periodo_inicio', 'Período - data inicial', ['periodo de consulta']),
            _campo('periodo_fim', 'Período - data final', ['periodo de consulta']),
        ],
    }),
    (BLOCO_TREINAMENTO, {
        'label': 'Treinamentos (uma linha por colaborador/treinamento)',
        'descricao': 'Todo registro de treinamento do Calibra cuja data do treinamento cai no período.',
        'tipo': 'coluna',
        'aba_hint': 'Controle de Treinamento',
        'linha_cabecalho': 3, 'linha_inicial': 4,
        'campos': [
            _campo('cpf', 'CPF do colaborador / participante', ['CPF do Colaborador', 'CPF'], True,
                   ajuda='Chave usada pelas fórmulas de busca no "Banco de Dados".'),
            _campo('estado_unidade', 'Estado da unidade', ['Estado da Unidade'], fixo=True,
                   ajuda='Valor fixo (o Calibra não guarda a UF por registro).'),
            _campo('categoria', 'Categoria / forma de comunicação', ['Categoria Forma de Comunicação', 'Categoria']),
            _campo('metodologia', 'Metodologia de treinamento', ['Metodologia de Treinamento']),
            _campo('tipo_colaborador', 'Tipo (grupo macro do colaborador)', ['Tipo (colaborador)', 'Tipo colaborador']),
            _campo('area_conhecimento', 'Área de conhecimento', ['Área de Conhecimento']),
            _campo('titulo', 'Título do treinamento', ['Título do Treinamento'], True),
            _campo('procedimento_nome', 'Nome do procedimento', ['Nome do Procedimento']),
            _campo('codigo_documento', 'Código do documento', ['Código do Documento']),
            _campo('revisao', 'Nº da revisão treinada', ['Nº da Revisão', 'Numero da Revisao']),
            _campo('data_inicio', 'Data de início do treinamento', ['Data de Início do Treinamento'], True),
            _campo('data_fim', 'Data final do treinamento', ['Data Final do Treinamento']),
            _campo('facilitador', 'Facilitador / fornecedor', ['Nome do Facilitador ou Fornecedor']),
            _campo('carga_horaria', 'Carga horária (hh:mm)', ['Carga horária (hh:mm)']),
            _campo('custo', 'Custo do treinamento (R$ por pessoa)', ['Custo do Treinamento (R$ por pessoa)', 'Custo do Treinamento']),
            _campo('necessita_eficacia', 'Necessidade de avaliação de eficácia (Sim/Não)', ['Necessidade de Avaliação de Eficácia']),
            _campo('resultado', 'Resultado da eficácia', ['Resultado'],
                   ajuda='Eficaz / Ineficaz / No prazo / Atrasado / n/a.'),
            _campo('observacao', 'Observação', ['Observação']),
        ],
    }),
    (BLOCO_COLABORADOR, {
        'label': 'Banco de Dados (participantes dos treinamentos)',
        'descricao': 'Cadastro dos colaboradores/participantes presentes no período; alimenta as fórmulas de busca por CPF.',
        'tipo': 'coluna',
        'aba_hint': 'Banco de Dados',
        'linha_cabecalho': 1, 'linha_inicial': 2,
        'campos': [
            _campo('cpf', 'CPF', ['CPF do Colaborador', 'CPF'], True),
            _campo('nome', 'Nome do colaborador', ['Nome do Colaborador'], True),
            _campo('empresa', 'Empresa', ['Empresa'], fixo=True,
                   ajuda='Participante externo usa a própria empresa; demais usam o valor fixo.'),
            _campo('matricula', 'Matrícula', ['Matrícula']),
            _campo('vinculo', 'Vínculo empregatício', ['Vínculo Empregatício'], fixo=True,
                   ajuda='Valor fixo (o Calibra não guarda o vínculo).'),
            _campo('cargo', 'Cargo', ['Cargo']),
            _campo('centro_custo', 'Centro de custo', ['Centro de Custo']),
            _campo('status', 'Status da ocupação', ['Status da Ocupação']),
        ],
    }),
])

# Tags de documento: digitadas em qualquer célula/título/cabeçalho/rodapé do arquivo, são trocadas na extração.
TAGS_DOCUMENTO = [
    ('{{PERIODO}}', 'Período extraído (ex.: 01/06/2026 a 30/06/2026)'),
    ('{{PERIODO_INICIO}}', 'Data inicial do período (dd/mm/aaaa)'),
    ('{{PERIODO_FIM}}', 'Data final do período (dd/mm/aaaa)'),
    ('{{MES_REFERENCIA}}', 'Mês/ano da data inicial (ex.: junho/2026)'),
    ('{{ANO}}', 'Ano da data inicial'),
    ('{{DATA_EMISSAO}}', 'Data em que a planilha foi gerada'),
    ('{{EMITIDO_POR}}', 'Usuário que gerou a planilha'),
    ('{{TOTAL_TREINAMENTOS}}', 'Quantidade de linhas de treinamento no período'),
    ('{{TOTAL_PARTICIPANTES}}', 'Quantidade de participantes distintos'),
    ('{{TOTAL_HORAS}}', 'Soma da carga horária de todas as linhas (h:mm)'),
    ('{{TOTAL_CUSTO}}', 'Soma do custo dos treinamentos (R$)'),
]

_MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
          'outubro', 'novembro', 'dezembro']


def valores_tags(inicio, fim, dados, usuario=''):
    horas = sum(l.get('carga_horaria') or 0 for l in dados['linhas']) * 24
    h, m = int(horas), int(round((horas - int(horas)) * 60))
    if m == 60:
        h, m = h + 1, 0
    custo = sum(l.get('custo') or 0 for l in dados['linhas'])
    return {
        '{{PERIODO}}': f'{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}',
        '{{PERIODO_INICIO}}': f'{inicio:%d/%m/%Y}', '{{PERIODO_FIM}}': f'{fim:%d/%m/%Y}',
        '{{MES_REFERENCIA}}': f'{_MESES[inicio.month - 1]}/{inicio.year}', '{{ANO}}': str(inicio.year),
        '{{DATA_EMISSAO}}': f'{date.today():%d/%m/%Y}', '{{EMITIDO_POR}}': usuario or '',
        '{{TOTAL_TREINAMENTOS}}': str(len(dados['linhas'])),
        '{{TOTAL_PARTICIPANTES}}': str(len(dados['participantes'])),
        '{{TOTAL_HORAS}}': f'{h}:{m:02d}',
        '{{TOTAL_CUSTO}}': f'{custo:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.'),
    }


OPCOES_PADRAO = {'cpf_formato': 'numero'}  # 'numero' replica o template (sem zeros à esquerda) | 'texto'


def campo_catalogo(bloco, key):
    for c in CATALOGO[bloco]['campos']:
        if c['key'] == key:
            return c
    return None


def todos_os_campos():
    return {b: [c['key'] for c in d['campos']] for b, d in CATALOGO.items()}


def mapeamento_vazio():
    return {
        'versao': 1,
        'campos_marcados': todos_os_campos(),
        'personalizado': False,  # enquanto ninguém salvar a marcação, vale "todos os campos"
        'blocos': {},
        'fixos': {},
        'opcoes': dict(OPCOES_PADRAO),
    }


def catalogo_para_ui():
    return [{'bloco': b, **{k: v for k, v in d.items() if k != 'campos'},
             'campos': d['campos']} for b, d in CATALOGO.items()]


# ==============================================================================
# LEITURA / ESCRITA DO XLSX (XML direto)
# ==============================================================================

class ErroPlanilha(Exception):
    pass


def col_para_num(col):
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def num_para_col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


# tudo que XML 1.0 não admite (controles, surrogates soltos, U+FFFE/U+FFFF): removido antes de gravar
_CTRL = re.compile('[^\x09\x0a\x0d\x20-\x7e\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
_ATTR = lambda nome, attrs: (re.search(r'(?:^|\s)%s="([^"]*)"' % re.escape(nome), attrs) or [None, None])[1]


def serial_data(d):
    if isinstance(d, datetime):
        d = d.date()
    return (d - date(1899, 12, 30)).days


class Planilha:
    """Pacote .xlsx carregado em memória, com acesso de leitura por aba/linha."""

    def __init__(self, dados: bytes):
        try:
            zf = zipfile.ZipFile(io.BytesIO(dados))
        except zipfile.BadZipFile:
            raise ErroPlanilha('O arquivo enviado não é um .xlsx válido.')
        self.partes = OrderedDict((i.filename, zf.read(i.filename)) for i in zf.infolist())
        if 'xl/workbook.xml' not in self.partes:
            raise ErroPlanilha('O arquivo enviado não é uma pasta de trabalho do Excel (.xlsx).')
        self._txt = {}
        self._sst = None
        self.abas = self._ler_abas()

    # -- estrutura ------------------------------------------------------------
    def _ler_abas(self):
        wb = self.partes['xl/workbook.xml'].decode('utf-8')
        rels = self.partes.get('xl/_rels/workbook.xml.rels', b'').decode('utf-8')
        alvo = {}
        for m in re.finditer(r'<Relationship\b([^>]*?)/?>', rels):
            rid, tgt = _ATTR('Id', m.group(1)), _ATTR('Target', m.group(1))
            if rid and tgt:
                alvo[rid] = tgt.lstrip('/') if tgt.startswith('/') else 'xl/' + tgt
        abas = []
        for m in re.finditer(r'<(?:\w+:)?sheet\b([^>]*?)/?>', wb):
            a = m.group(1)
            rid = _ATTR('r:id', a)
            if rid in alvo:
                abas.append({'nome': _unesc(_ATTR('name', a) or '', {'&quot;': '"', '&apos;': "'"}),
                             'estado': _ATTR('state', a) or 'visible', 'parte': alvo[rid]})
        return abas

    def aba(self, nome):
        for a in self.abas:
            if a['nome'] == nome:
                return a
        return None

    def nomes_abas(self, visiveis=True):
        return [a['nome'] for a in self.abas if not visiveis or a['estado'] == 'visible']

    def xml_aba(self, nome):
        a = self.aba(nome)
        if not a:
            raise ErroPlanilha(f'A aba "{nome}" não existe no arquivo.')
        if a['parte'] not in self._txt:
            self._txt[a['parte']] = self.partes[a['parte']].decode('utf-8')
        return self._txt[a['parte']]

    @staticmethod
    def prefixo(xml):
        m = re.search(r'<(\w+:)?worksheet\b', xml)
        return m.group(1) or '' if m else ''

    @property
    def sst(self):
        if self._sst is None:
            self._sst = []
            raw = self.partes.get('xl/sharedStrings.xml', b'').decode('utf-8')
            for si in re.finditer(r'<(?:\w+:)?si\b[^>]*?(?:/>|>(.*?)</(?:\w+:)?si>)', raw, re.S):
                ts = re.findall(r'<(?:\w+:)?t\b[^>]*?>(.*?)</(?:\w+:)?t>', si.group(1) or '', re.S)
                self._sst.append(_unesc(''.join(ts)))
        return self._sst

    # -- leitura --------------------------------------------------------------
    def _bloco_linha(self, nome, n):
        xml = self.xml_aba(nome)
        p = re.escape(self.prefixo(xml))
        m = re.search(r'<%srow\b[^>]*?\sr="%d"[^>]*?(?:/>|>.*?</%srow>)' % (p, n, p), xml, re.S)
        return m.group(0) if m else ''

    def _texto(self, attrs, inner):
        t, inner = _ATTR('t', attrs), inner or ''
        v = re.search(r'<(?:\w+:)?v>(.*?)</(?:\w+:)?v>', inner, re.S)
        if t == 's' and v:
            i = int(v.group(1))
            return self.sst[i] if i < len(self.sst) else ''
        if t == 'inlineStr':
            return _unesc(''.join(re.findall(r'<(?:\w+:)?t\b[^>]*?>(.*?)</(?:\w+:)?t>', inner, re.S)))
        return _unesc(v.group(1)) if v else ''

    def linha(self, nome, n):
        """{coluna: texto} das células com conteúdo da linha n."""
        out = {}
        bloco = self._bloco_linha(nome, n)
        for c in re.finditer(r'<(?:\w+:)?c\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?c>)', bloco, re.S):
            ref = _ATTR('r', c.group(1)) or ''
            col = re.match(r'[A-Z]+', ref)
            txt = self._texto(c.group(1), c.group(2))
            if col and txt != '':
                out[col.group(0)] = txt.strip()
        return out

    def celula_info(self, nome, n, col):
        """(estilo, tem_formula) da célula, ou (None, False)."""
        bloco = self._bloco_linha(nome, n)
        for c in re.finditer(r'<(?:\w+:)?c\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?c>)', bloco, re.S):
            if re.match(r'[A-Z]+', _ATTR('r', c.group(1)) or '').group(0) == col:
                return _ATTR('s', c.group(1)), bool(re.search(r'<(?:\w+:)?f\b', c.group(2) or ''))
        return None, False

    def ultima_linha(self, nome):
        xml = self.xml_aba(nome)
        nums = re.findall(r'<(?:\w+:)?row\b[^>]*?\sr="(\d+)"', xml)
        return max(map(int, nums)) if nums else 0

    # -- escrita --------------------------------------------------------------
    def escrever_aba(self, nome, linha_inicial, colunas_limpar, valores, estilos):
        """
        valores: {linha: {coluna: int|float|str}}
        colunas_limpar: colunas cujas CONSTANTES (a partir de linha_inicial) são apagadas.
        estilos: {coluna: s} usado quando a célula não existe.
        Células com fórmula nunca são sobrescritas. Retorna lista de colunas ignoradas por fórmula.
        """
        xml = self.xml_aba(nome)
        p = self.prefixo(xml)
        pe = re.escape(p)
        ignoradas = set()

        sd = re.search(r'<%ssheetData\s*/>' % pe, xml)
        if sd:
            xml = xml[:sd.start()] + f'<{p}sheetData></{p}sheetData>' + xml[sd.end():]
        m = re.search(r'(<%ssheetData>)(.*?)(</%ssheetData>)' % (pe, pe), xml, re.S)
        if not m:
            raise ErroPlanilha(f'Estrutura inesperada na aba "{nome}".')

        linhas = OrderedDict()
        for r in re.finditer(r'<%srow\b([^>]*?)(?:/>|>(.*?)</%srow>)' % (pe, pe), m.group(2), re.S):
            n = int(_ATTR('r', r.group(1)))
            linhas[n] = [r.group(1), r.group(2) or '', r.group(0)]

        modelo_attrs = linhas.get(linha_inicial, [None])[0]
        limpar = set(colunas_limpar)

        def celulas(inner):
            d = OrderedDict()
            for c in re.finditer(r'<%sc\b([^>]*?)(?:/>|>(.*?)</%sc>)' % (pe, pe), inner, re.S):
                col = re.match(r'[A-Z]+', _ATTR('r', c.group(1)) or '').group(0)
                d[col] = [c.group(1), c.group(2) or '', c.group(0)]
            return d

        def nova_celula(ref, s, v):
            sa = f' s="{s}"' if s else ''
            if isinstance(v, bool):
                v = int(v)
            if isinstance(v, (int, float)):
                return f'<{p}c r="{ref}"{sa}><{p}v>{repr(v) if isinstance(v, float) else v}</{p}v></{p}c>'
            return (f'<{p}c r="{ref}"{sa} t="inlineStr"><{p}is><{p}t xml:space="preserve">'
                    f'{_esc(_CTRL.sub("", str(v)))}</{p}t></{p}is></{p}c>')

        def processa(n, attrs, inner, vals):
            cels = celulas(inner)
            mudou = False
            for col in limpar:
                c = cels.get(col)
                if c and not re.search(r'<%sf\b' % pe, c[1]) and re.search(r'<%s(v|is)\b' % pe, c[1]):
                    s = _ATTR('s', c[0])
                    cels[col] = [c[0], '', f'<{p}c r="{col}{n}"' + (f' s="{s}"' if s else '') + '/>']
                    mudou = True
            for col, v in vals.items():
                c = cels.get(col)
                if c and re.search(r'<%sf\b' % pe, c[1]):
                    ignoradas.add(col)
                    continue
                s = _ATTR('s', c[0] or '') if c else estilos.get(col)
                cels[col] = [None, '', nova_celula(f'{col}{n}', s, v)]
                mudou = True
            if not mudou:
                return None
            ordenadas = sorted(cels.items(), key=lambda kv: col_para_num(kv[0]))
            attrs = re.sub(r'\s+hidden="1"', '', attrs) if vals else attrs
            return f'<{p}row{attrs}>' + ''.join(c[2] for _, c in ordenadas) + f'</{p}row>'

        for n in list(linhas):
            if n < linha_inicial:
                continue
            novo = processa(n, linhas[n][0], linhas[n][1], valores.get(n, {}))
            if novo:
                linhas[n][2] = novo
        for n, vals in valores.items():
            if n not in linhas:
                base = re.sub(r'\sr="\d+"', f' r="{n}"', modelo_attrs or f' r="{n}"')
                base = re.sub(r'\s+spans="[^"]*"', '', base)
                novo = processa(n, base, '', vals)
                if novo:
                    linhas[n] = [base, '', novo]

        corpo = ''.join(l[2] for _, l in sorted(linhas.items()))
        xml = xml[:m.start()] + m.group(1) + corpo + m.group(3) + xml[m.end():]
        if linhas:
            ult = max(linhas)
            xml = re.sub(r'(<%sdimension\s+ref="[A-Z]+\d+:[A-Z]+)(\d+)(")' % pe,
                         lambda d: d.group(1) + str(max(int(d.group(2)), ult)) + d.group(3), xml, count=1)
        self._txt[self.aba(nome)['parte']] = xml
        return sorted(ignoradas)

    def substituir_tags(self, valores):
        """Troca {{TAG}} em textos compartilhados, textos diretos, cabeçalho/rodapé e comentários. Retorna nº de trocas."""
        total = 0

        def aplica(txt):
            nonlocal total
            for tag, val in valores.items():
                if tag in txt:
                    total += txt.count(tag)
                    txt = txt.replace(tag, _esc(_CTRL.sub('', str(val))))
            return txt

        if 'xl/sharedStrings.xml' in self.partes:
            self.partes['xl/sharedStrings.xml'] = aplica(self.partes['xl/sharedStrings.xml'].decode('utf-8')).encode('utf-8')
        for a in self.abas:
            xml = self.xml_aba(a['nome'])
            if '{{' in xml:
                self._txt[a['parte']] = aplica(xml)
        for nome in list(self.partes):
            if re.match(r'xl/(comments\d*\.xml|drawings/drawing\d+\.xml)$', nome):
                self.partes[nome] = aplica(self.partes[nome].decode('utf-8')).encode('utf-8')
        return total

    def salvar(self):
        """Gera o .xlsx final: força recálculo ao abrir, atualiza tabela dinâmica e descarta calcChain."""
        partes = OrderedDict(self.partes)
        for a in self.abas:
            if a['parte'] in self._txt:
                partes[a['parte']] = self._txt[a['parte']].encode('utf-8')

        wb = partes['xl/workbook.xml'].decode('utf-8')
        if re.search(r'<(?:\w+:)?calcPr\b', wb):
            wb = re.sub(r'(<(?:\w+:)?calcPr\b)([^>]*?)(/?>)',
                        lambda m: m.group(1) + re.sub(r'\sfullCalcOnLoad="[^"]*"', '', m.group(2)) +
                        ' fullCalcOnLoad="1"' + m.group(3), wb, count=1)
        partes['xl/workbook.xml'] = wb.encode('utf-8')

        if partes.pop('xl/calcChain.xml', None) is not None:
            ct = partes['[Content_Types].xml'].decode('utf-8')
            ct = re.sub(r'<Override\b[^>]*calcChain[^>]*/>', '', ct)
            partes['[Content_Types].xml'] = ct.encode('utf-8')
            rl = partes['xl/_rels/workbook.xml.rels'].decode('utf-8')
            rl = re.sub(r'<Relationship\b[^>]*calcChain[^>]*/>', '', rl)
            partes['xl/_rels/workbook.xml.rels'] = rl.encode('utf-8')

        for nome in list(partes):
            if re.match(r'xl/pivotCache/pivotCacheDefinition\d+\.xml$', nome):
                x = partes[nome].decode('utf-8')
                if 'refreshOnLoad' not in x:
                    x = re.sub(r'(<(?:\w+:)?pivotCacheDefinition\b)', r'\1 refreshOnLoad="1"', x, count=1)
                partes[nome] = x.encode('utf-8')

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for nome, conteudo in partes.items():
                zf.writestr(nome, conteudo)
        return buf.getvalue()


# ==============================================================================
# DETECÇÃO / VALIDAÇÃO DO MAPEAMENTO
# ==============================================================================

def _pontuar(header, aliases):
    h = _norm(header)
    if not h:
        return 0, 0
    melhor = (0, 0)
    for a in aliases:
        if not a:
            continue
        if h == a:
            melhor = max(melhor, (2, len(a)))
        elif a in h or h in a and len(h) >= 4:
            melhor = max(melhor, (1, len(a)))
    return melhor


def _atribuir(cabecalhos, campos):
    """Atribui cada campo a uma coluna distinta, priorizando melhor correspondência."""
    cand = []
    for c in campos:
        for col, txt in cabecalhos.items():
            sc, ln = _pontuar(txt, c['aliases'])
            if sc:
                cand.append((sc, ln, c['key'], col))
    cand.sort(key=lambda x: (-x[0], -x[1], col_para_num(x[3])))
    usados_c, usados_k, out = set(), set(), {}
    for sc, ln, key, col in cand:
        if key in usados_k or col in usados_c:
            continue
        usados_k.add(key)
        usados_c.add(col)
        out[key] = col
    return out


def sugerir_mapeamento(planilha, mapa):
    """Detecta aba, linhas e colunas pelos cabeçalhos; preenche só o que ainda não está definido."""
    mapa.setdefault('blocos', {})
    for bloco, d in CATALOGO.items():
        marcados = mapa['campos_marcados'].get(bloco, [])
        if not marcados:
            continue
        campos = [c for c in d['campos'] if c['key'] in marcados]
        if d['tipo'] == 'celula':
            _sugerir_celulas(planilha, mapa, bloco, campos)
            continue
        cfg = mapa['blocos'].setdefault(bloco, {})
        hint = _norm(d.get('aba_hint'))
        aba = cfg.get('aba') if planilha.aba(cfg.get('aba') or '') else None
        if not aba:
            aba = next((n for n in planilha.nomes_abas() if _norm(n) == hint), None)
        melhor = None
        for nome in ([aba] if aba else planilha.nomes_abas()):
            for ln in range(1, 11):
                cab = planilha.linha(nome, ln)
                atr = _atribuir(cab, campos)
                if melhor is None or len(atr) > len(melhor[2]):
                    melhor = (nome, ln, atr, cab)
        if not melhor or not melhor[2]:
            continue
        nome, ln, atr, cab = melhor
        cfg['aba'] = nome
        cfg['linha_cabecalho'] = cfg.get('linha_cabecalho') or ln
        cfg['linha_inicial'] = cfg.get('linha_inicial') or ln + 1
        cols = cfg.setdefault('colunas', {})
        for key, col in atr.items():
            if key not in cols:
                cols[key] = {'ref': col, 'cabecalho': cab.get(col, '')}
    return mapa


def _sugerir_celulas(planilha, mapa, bloco, campos):
    cfg = mapa['blocos'].setdefault(bloco, {})
    cels = cfg.setdefault('celulas', {})
    alvo = _norm('Período de Consulta')
    for nome in planilha.nomes_abas():
        for ln in range(1, 31):
            for col, txt in planilha.linha(nome, ln).items():
                if _norm(txt) == alvo:
                    prox = num_para_col(col_para_num(col) + 1)
                    for i, c in enumerate(campos):
                        if c['key'] not in cels:
                            cels[c['key']] = {'aba': nome, 'ref': f'{prox}{ln + 1 + (0 if c["key"] == "periodo_inicio" else 1)}',
                                              'rotulo': txt}
                    return


def validar_mapeamento(planilha, mapa):
    """Retorna lista de problemas: {bloco, campo, nivel: erro|aviso, msg, sugestao}."""
    probs = []
    for bloco, d in CATALOGO.items():
        marcados = mapa['campos_marcados'].get(bloco, [])
        cfg = mapa.get('blocos', {}).get(bloco, {})
        for c in d['campos']:
            if c['key'] not in marcados:
                continue
            P = lambda nivel, msg, sug=None: probs.append(
                {'bloco': bloco, 'campo': c['key'], 'label': c['label'], 'nivel': nivel, 'msg': msg, 'sugestao': sug})
            if d['tipo'] == 'celula':
                pos = cfg.get('celulas', {}).get(c['key'])
                if not pos or not pos.get('ref'):
                    P('erro', 'Campo marcado, mas sem célula definida.')
                elif not planilha.aba(pos.get('aba', '')):
                    P('erro', f'A aba "{pos.get("aba")}" não existe neste arquivo.')
                continue
            pos = cfg.get('colunas', {}).get(c['key'])
            if not pos or not pos.get('ref'):
                P('erro', 'Campo marcado, mas sem coluna definida no arquivo.')
                continue
            if not planilha.aba(cfg.get('aba', '')):
                P('erro', f'A aba "{cfg.get("aba")}" não existe neste arquivo.')
                continue
            cab = planilha.linha(cfg['aba'], int(cfg.get('linha_cabecalho') or 1))
            atual, esperado = cab.get(pos['ref'], ''), pos.get('cabecalho', '')
            if _norm(atual) != _norm(esperado):
                achadas = [col for col, t in cab.items() if _norm(t) == _norm(esperado)]
                if len(achadas) == 1:
                    P('aviso', f'O cabeçalho "{esperado}" mudou da coluna {pos["ref"]} para {achadas[0]}.', achadas[0])
                else:
                    P('erro', f'A coluna {pos["ref"]} agora é "{atual or "(vazia)"}"; esperado "{esperado}".')
            _, tem_f = planilha.celula_info(cfg['aba'], int(cfg.get('linha_inicial') or 2), pos['ref'])
            if tem_f:
                P('aviso', f'A coluna {pos["ref"]} contém fórmula no arquivo; o valor não será gravado nela.')
    return probs


def realinhar(planilha, mapa):
    """Aplica as sugestões inequívocas (cabeçalho encontrado em outra coluna). Retorna nº de ajustes."""
    n = 0
    for p in validar_mapeamento(planilha, mapa):
        if p['sugestao'] and p['bloco'] != BLOCO_PARAMETRO:
            pos = mapa['blocos'][p['bloco']]['colunas'][p['campo']]
            pos['ref'] = p['sugestao']
            n += 1
    return n


# ==============================================================================
# COLETA DOS DADOS NO CALIBRA
# ==============================================================================

def _digitos(v):
    return re.sub(r'\D', '', str(v or ''))


def _hhmm_para_fracao(v):
    m = re.match(r'^\s*(\d{1,3}):(\d{2})(?::\d{2})?\s*$', str(v or ''))
    if not m:
        return None
    return (int(m.group(1)) * 60 + int(m.group(2))) / 1440.0


def _revisao(v):
    v = str(v or '').strip()
    if not v:
        return '-'
    return int(v) if v.isdigit() else v


def coletar_dados(inicio, fim, fixos=None, opcoes=None):
    """
    Lê TODOS os registros de treinamento do Calibra cuja data do treinamento está
    no período [inicio, fim] e devolve linhas prontas + participantes + avisos.
    """
    from procedures.models import RegistroTreinamento
    fixos, opcoes = fixos or {}, {**OPCOES_PADRAO, **(opcoes or {})}
    hoje = date.today()

    qs = (RegistroTreinamento.objects
          .select_related('colaborador', 'colaborador__centro_custo', 'colaborador__setor',
                          'participante_externo', 'procedimento')
          .filter(data_treinamento__gte=inicio, data_treinamento__lte=fim)
          .order_by('data_treinamento', 'id'))

    def fmt_cpf(d):
        if not d:
            return None
        return int(d) if opcoes['cpf_formato'] == 'numero' else d.zfill(11)

    linhas, pessoas, avisos, sem_cpf = [], OrderedDict(), [], OrderedDict()
    for r in qs:
        col, ext, proc = r.colaborador, r.participante_externo, r.procedimento
        if col:
            chave, cpf, nome = ('c', col.id), _digitos(col.cpf), col.nome_completo
            mat = col.matricula
            pessoa = {
                'cpf': fmt_cpf(cpf), 'nome': nome,
                'empresa': fixos.get('empresa') or None,
                'matricula': int(mat) if str(mat).isdigit() else (mat or None),
                'vinculo': fixos.get('vinculo') or None, 'cargo': col.cargo or None,
                'centro_custo': (getattr(col.centro_custo, 'descricao', None) or getattr(col.centro_custo, 'codigo', None)) if col.centro_custo else None,
                'status': 'ATIVO' if col.is_active else 'INATIVO',
            }
            grupo = col.grupo
        elif ext:
            chave, cpf, nome = ('e', ext.id), _digitos(ext.cpf), ext.nome_completo
            pessoa = {'cpf': fmt_cpf(cpf), 'nome': nome, 'empresa': ext.empresa or fixos.get('empresa') or None,
                      'matricula': None, 'vinculo': None, 'cargo': None, 'centro_custo': None, 'status': 'EXTERNO'}
            grupo = None
        else:
            nome = (r.colaborador_nome or '').strip()
            chave, cpf = ('n', nome.lower()), ''
            pessoa = {'cpf': None, 'nome': nome or None, 'empresa': fixos.get('empresa') or None, 'matricula': None,
                      'vinculo': None, 'cargo': None, 'centro_custo': None, 'status': None}
            grupo = None
        pessoas.setdefault(chave, pessoa)
        if not cpf:
            sem_cpf[nome or '(sem nome)'] = sem_cpf.get(nome or '(sem nome)', 0) + 1

        revisao = r.revisao_treinada or (proc.numero_revisao if proc else None)
        titulo = r.titulo_treinamento
        if not titulo and proc:
            rv = str(revisao or '').strip()
            titulo = f'{proc.codigo} - {proc.nome}' + (f' - REV{int(rv):02d}' if rv.isdigit() else '')
        categoria = r.categoria_comunicacao or {
            'REUNIAO': 'Reunião', 'ALINHAMENTO': 'Reunião'}.get(r.tipo, 'Treinamento')

        if not r.necessita_avaliacao_eficacia:
            resultado = 'n/a'
        elif r.avaliacao_eficacia_status == 'EFICAZ':
            resultado = 'Eficaz'
        elif r.avaliacao_eficacia_status == 'INEFICAZ':
            resultado = 'Ineficaz'
        elif r.avaliacao_eficacia_status == 'NAO_APLICA':
            resultado = 'n/a'
        else:
            lim = r.data_limite_avaliacao_eficacia
            resultado = 'Atrasado' if (lim and hoje >= lim) else 'No prazo'

        linhas.append({
            'cpf': fmt_cpf(cpf), 'estado_unidade': fixos.get('estado_unidade') or None,
            'categoria': categoria, 'metodologia': r.metodologia_treinamento or None,
            'tipo_colaborador': grupo or None,
            'area_conhecimento': r.area_conhecimento or (proc.area_conhecimento if proc else None) or None,
            'titulo': titulo or None,
            'procedimento_nome': (proc.nome if proc else None) or '-',
            'codigo_documento': (proc.codigo if proc else None) or '-',
            'revisao': _revisao(revisao) if proc else '-',
            'data_inicio': serial_data(r.data_treinamento),
            'data_fim': serial_data(r.data_final_treinamento or r.data_treinamento),
            'facilitador': r.facilitador_fornecedor or None,
            'carga_horaria': _hhmm_para_fracao(r.carga_horaria),
            'custo': float(r.custo_treinamento) if r.custo_treinamento is not None else None,
            'necessita_eficacia': 'Sim' if r.necessita_avaliacao_eficacia else 'Não',
            'resultado': resultado, 'observacao': r.observacoes or None,
        })
    for nome, qtd in sem_cpf.items():
        avisos.append(f'Sem CPF no cadastro: {nome} ({qtd} treinamento{"s" if qtd > 1 else ""}). '
                      f'As linhas são gravadas, mas nome/cargo não serão buscados no Banco de Dados da planilha.')
    participantes = sorted(pessoas.values(), key=lambda p: (p['nome'] or '').lower())
    return {'linhas': linhas, 'participantes': participantes, 'avisos': avisos}


def cobertura(dados, mapa):
    """Por campo marcado: quantas linhas têm valor no Calibra (para apontar cadastros incompletos)."""
    out = []
    for bloco, itens in ((BLOCO_TREINAMENTO, dados['linhas']), (BLOCO_COLABORADOR, dados['participantes'])):
        marcados = mapa['campos_marcados'].get(bloco, [])
        total = len(itens)
        for c in CATALOGO[bloco]['campos']:
            if c['key'] not in marcados:
                continue
            if c['fixo']:
                preenchidos = total if (mapa.get('fixos') or {}).get(c['key']) else sum(
                    1 for i in itens if i.get(c['key']) not in (None, ''))
            else:
                preenchidos = sum(1 for i in itens if i.get(c['key']) not in (None, '', '-'))
            out.append({'bloco': bloco, 'campo': c['key'], 'label': c['label'], 'total': total,
                        'preenchidos': preenchidos, 'vazios': total - preenchidos})
    return out


def verificar_pacote(original: bytes, saida: bytes):
    """Garante que o arquivo gerado não perdeu nada do original (gráficos, tabela dinâmica, comentários...)."""
    from xml.dom import minidom  # noqa: F401  (valida XML bem formado sem dependências extras)
    import xml.etree.ElementTree as ET
    a = zipfile.ZipFile(io.BytesIO(original))
    b = zipfile.ZipFile(io.BytesIO(saida))
    faltando = set(a.namelist()) - set(b.namelist()) - {'xl/calcChain.xml'}
    if faltando:
        raise ErroPlanilha('A planilha gerada perdeu partes do original (ex.: ' + ', '.join(sorted(faltando)[:3]) + ').')
    for n in b.namelist():
        if n.endswith(('.xml', '.rels')):
            try:
                ET.fromstring(b.read(n))
            except ET.ParseError as e:
                raise ErroPlanilha(f'A planilha gerada ficou inválida em {n}: {e}')
    ct = b.read('[Content_Types].xml').decode('utf-8')
    for parte in re.findall(r'PartName="/([^"]+)"', ct):
        if parte not in b.namelist():
            raise ErroPlanilha(f'A planilha gerada referencia uma parte inexistente: {parte}.')


# ==============================================================================
# GERAÇÃO
# ==============================================================================

def gerar_controle(dados_xlsx: bytes, mapa: dict, inicio: date, fim: date, usuario=''):
    """Preenche o template com os treinamentos do período. Retorna (bytes, resumo)."""
    pl = Planilha(dados_xlsx)
    erros = [p for p in validar_mapeamento(pl, mapa) if p['nivel'] == 'erro']
    if erros:
        raise ErroPlanilha('O mapeamento de campos tem pendências: ' +
                           '; '.join(f'{p["label"]}: {p["msg"]}' for p in erros[:5]))

    dados = coletar_dados(inicio, fim, mapa.get('fixos'), mapa.get('opcoes'))
    resumo = {'registros': len(dados['linhas']), 'participantes': len(dados['participantes']),
              'avisos': list(dados['avisos']), 'ignoradas': [], 'cobertura': cobertura(dados, mapa)}

    # 1) Parâmetros (células únicas)
    cfg = mapa.get('blocos', {}).get(BLOCO_PARAMETRO, {})
    for key, pos in cfg.get('celulas', {}).items():
        if key not in mapa['campos_marcados'].get(BLOCO_PARAMETRO, []):
            continue
        valor = serial_data(inicio if key == 'periodo_inicio' else fim)
        m = re.match(r'^([A-Z]+)(\d+)$', pos['ref'].upper())
        if not m:
            raise ErroPlanilha(f'Célula inválida para "{key}": {pos["ref"]}.')
        pl.escrever_aba(pos['aba'], int(m.group(2)), [], {int(m.group(2)): {m.group(1): valor}}, {})

    # 2) Blocos de linhas
    for bloco, itens in ((BLOCO_TREINAMENTO, dados['linhas']), (BLOCO_COLABORADOR, dados['participantes'])):
        cfg = mapa.get('blocos', {}).get(bloco, {})
        marcados = mapa['campos_marcados'].get(bloco, [])
        cols = {k: v['ref'].upper() for k, v in cfg.get('colunas', {}).items() if k in marcados}
        if not cols:
            continue
        aba, ini = cfg['aba'], int(cfg.get('linha_inicial') or 2)
        ultima = pl.ultima_linha(aba)
        if ini + len(itens) - 1 > ultima:
            if any(pl.celula_info(aba, ini, num_para_col(i))[1] for i in range(1, 40)):
                raise ErroPlanilha(
                    f'A aba "{aba}" comporta {ultima - ini + 1} linhas e o período tem {len(itens)}. '
                    f'Reduza o período ou amplie as fórmulas do template.')
        estilos = {c: pl.celula_info(aba, ini, c)[0] for c in cols.values()}
        valores = {}
        for i, item in enumerate(itens):
            vals = {}
            for key, col in cols.items():
                v = item.get(key)
                if key in ('estado_unidade', 'empresa', 'vinculo') and v is None:
                    v = (mapa.get('fixos') or {}).get(key) or None
                if v is not None and v != '':
                    vals[col] = v
            valores[ini + i] = vals
        resumo['ignoradas'] += pl.escrever_aba(aba, ini, set(cols.values()), valores, estilos)
    resumo['tags'] = pl.substituir_tags(valores_tags(inicio, fim, dados, usuario))
    saida = pl.salvar()
    verificar_pacote(dados_xlsx, saida)
    return saida, resumo
