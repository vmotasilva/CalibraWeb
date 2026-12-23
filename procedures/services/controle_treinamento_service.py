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
from collections import Counter, OrderedDict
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


def _campo(key, label, aliases, obrigatorio=False, fixo=False, ajuda='', somente_arquivo=False):
    return {
        'key': key, 'label': label, 'aliases': [_norm(a) for a in aliases],
        'obrigatorio': obrigatorio, 'fixo': fixo, 'ajuda': ajuda, 'somente_arquivo': somente_arquivo,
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
            _campo('metodologia', 'Metodologia de treinamento', ['Metodologia de Treinamento'], fixo=True,
                   ajuda='Quando o registro não informa, vale o padrão configurado (ex.: Tradicional).'),
            _campo('tipo_colaborador', 'Tipo do colaborador (Administrativo / Produtivo)', ['Tipo (colaborador)', 'Tipo colaborador'],
                   ajuda='Só aceita Administrativo ou Produtivo (o Dashboard e a aba Auxiliar contam por esses dois valores). '
                         'Definido por centro de custo ou por pessoa, na tela de extração.'),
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
            _campo('genero', 'Gênero (mantido do arquivo)', ['Gênero', 'Genero'], somente_arquivo=True,
                   ajuda='O Calibra não guarda gênero: o valor existente no arquivo é preservado e as pendências são apontadas.'),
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


# cpf_formato: 'auto' (copia o formato do arquivo) | 'numero' (sem zeros à esquerda) | 'texto' (11 dígitos)
# banco_modo: 'mesclar' (preserva o cadastro do arquivo, completa vazios e inclui novos) | 'substituir'
OPCOES_PADRAO = {'cpf_formato': 'auto', 'banco_modo': 'mesclar', 'completar_lacunas': True}
FIXOS = ('estado_unidade', 'empresa', 'vinculo', 'metodologia')
# Padrões adotados para esta operação (editáveis e salvos na tela; "Restaurar padrões" volta a estes valores).
FIXOS_PADRAO = {'estado_unidade': 'BA - Bahia', 'empresa': 'Tecnolens - BA', 'vinculo': 'CLT', 'metodologia': 'Tradicional'}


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
        'padroes': {},        # padrão por procedimento/reunião: {grupo: {carga_horaria, metodologia, area_conhecimento, facilitador}}
        'complementos': {},   # dados do Banco de Dados que o Calibra não tem: {'c:ID': {genero, empresa, ...}}
        'tipos': {'pessoas': {}, 'centros': {}},   # Administrativo/Produtivo: por pessoa {'c:ID': tipo} e por centro de custo {texto normalizado: tipo}
        'de_para': {},        # grafia: {campo: {valor_do_calibra: valor_da_lista}}
        'aceitos': {},        # valores fora da lista aceitos como válidos: {campo: [valores]}
        'regras_area': [],    # área por tipo de código: [{'prefixo': 'PSQ', 'valor': 'Qualidade'}] (vence o prefixo mais longo)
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


class Logico(int):
    """Verdadeiro/falso gravado como booleano do Excel (célula ligada a caixa de seleção)."""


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
    def escrever_aba(self, nome, linha_inicial, colunas_limpar, valores, estilos, permitir_formula=()):
        """
        valores: {linha: {coluna: int|float|str}}
        colunas_limpar: colunas cujas CONSTANTES (a partir de linha_inicial) são apagadas.
        estilos: {coluna: s} usado quando a célula não existe.
        Células com fórmula não são sobrescritas, exceto nas colunas de `permitir_formula` e só quando a fórmula
        é simples (nunca o mestre de fórmula compartilhada/matricial). Retorna as colunas ignoradas por fórmula.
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
            if isinstance(v, Logico):
                return f'<{p}c r="{ref}"{sa} t="b"><{p}v>{int(bool(v))}</{p}v></{p}c>'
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
                    mestre = re.search(r'<%sf\b[^>]*(?:\sref="|t="array")' % pe, c[1])
                    if not (col in permitir_formula and not mestre):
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

    # -- leitura avançada -------------------------------------------------------
    def ler_bloco(self, nome, linha_inicial, colunas, limite=None):
        """{linha: {coluna: valor}} das CONSTANTES (texto ou número) das colunas dadas, a partir de linha_inicial."""
        xml = self.xml_aba(nome)
        p = re.escape(self.prefixo(xml))
        colunas, out = set(colunas), {}
        for r in re.finditer(r'<%srow\b([^>]*?)(?:/>|>(.*?)</%srow>)' % (p, p), xml, re.S):
            n = int(_ATTR('r', r.group(1)) or 0)
            if n < linha_inicial or not r.group(2):
                continue
            vals = {}
            for c in re.finditer(r'<%sc\b([^>]*?)(?:/>|>(.*?)</%sc>)' % (p, p), r.group(2), re.S):
                col = re.match(r'[A-Z]+', _ATTR('r', c.group(1)) or '').group(0)
                if col not in colunas or not c.group(2) or re.search(r'<%sf\b' % p, c.group(2)):
                    continue
                t = _ATTR('t', c.group(1))
                txt = self._texto(c.group(1), c.group(2))
                if txt == '':
                    continue
                if t in (None, 'n'):
                    try:
                        f = float(txt)
                        vals[col] = int(f) if f == int(f) else f
                    except ValueError:
                        vals[col] = txt
                else:
                    vals[col] = txt.strip()
            if vals:
                out[n] = vals
                if limite and len(out) >= limite:
                    break
        return out

    def opcoes_lista(self, nome, col, linha):
        """Valores permitidos pela validação de dados da coluna (lista literal ou intervalo em outra aba)."""
        xml = self.xml_aba(nome)
        cauda = xml[xml.rfind('</sheetData>'):] if '</sheetData>' in xml else xml
        achados = []
        for m in re.finditer(r'<(?:\w+:)?dataValidation\b([^>]*)>(.*?)</(?:\w+:)?dataValidation>', cauda, re.S):
            if _ATTR('type', m.group(1)) != 'list':
                continue
            sq = _ATTR('sqref', m.group(1)) or ''
            if not sq:
                x = re.search(r'<(?:\w+:)?sqref>(.*?)</(?:\w+:)?sqref>', m.group(2), re.S)
                sq = x.group(1) if x else ''
            f = (re.search(r'<(?:\w+:)?f>(.*?)</(?:\w+:)?f>', m.group(2), re.S)
                 or re.search(r'<(?:\w+:)?formula1>(.*?)</(?:\w+:)?formula1>', m.group(2), re.S))
            if sq and f:
                achados.append((sq, _unesc(f.group(1))))
        for sq, formula in achados:
            for faixa in sq.split():
                mm = re.match(r'^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$', faixa)
                if not mm:
                    continue
                c1, r1, c2, r2 = mm.group(1), int(mm.group(2)), mm.group(3) or mm.group(1), int(mm.group(4) or mm.group(2))
                if col_para_num(c1) <= col_para_num(col) <= col_para_num(c2) and r1 <= linha <= r2:
                    return self._valores_formula(formula)
        return []

    def _valores_formula(self, formula):
        f = formula.strip()
        if f.startswith('"'):
            return [v.strip() for v in f.strip('"').split(',') if v.strip()]
        m = re.match(r"^'?([^'!]+)'?!\$?([A-Z]+)\$?(\d+):\$?([A-Z]+)\$?(\d+)$", f)
        if not m or not self.aba(m.group(1)):
            return []
        aba, col, r1, r2 = m.group(1), m.group(2), int(m.group(3)), int(m.group(5))
        vals = self.ler_bloco(aba, r1, [col])
        return [str(v[col]) for n, v in sorted(vals.items()) if n <= r2 and col in v]

    def coluna_por_cabecalho(self, nome_aba, cabecalho, linha_cab=1):
        """(coluna, linha_do_cabecalho, última_linha_preenchida) da coluna cujo cabeçalho tem o texto dado."""
        if not self.aba(nome_aba):
            return None
        for ln in range(linha_cab, linha_cab + 3):
            for col, txt in self.linha(nome_aba, ln).items():
                if _norm(txt) == _norm(cabecalho):
                    vals = self.ler_bloco(nome_aba, ln + 1, [col])
                    return col, ln, max(list(vals) + [ln])
        return None

    def valores_coluna_por_cabecalho(self, nome_aba, cabecalho, linha_cab=1):
        """Valores de uma coluna (identificada pelo texto do cabeçalho) - ex.: as 'Listas' de referência."""
        if not self.aba(nome_aba):
            return []
        for ln in range(linha_cab, linha_cab + 3):
            for col, txt in self.linha(nome_aba, ln).items():
                if _norm(txt) == _norm(cabecalho):
                    vals = self.ler_bloco(nome_aba, ln + 1, [col])
                    return [str(v[col]) for n, v in sorted(vals.items()) if col in v]
        return []

    # -- ajustes de estrutura -------------------------------------------------
    def limpar_filtros(self, nome):
        """Remove critérios de filtro antigos (que deixavam as linhas ocultas) e o modo filtrado da aba."""
        xml = self.xml_aba(nome)
        novo = re.sub(r'<(?:\w+:)?filterColumn\b.*?</(?:\w+:)?filterColumn>', '', xml, flags=re.S)
        novo = re.sub(r'(<(?:\w+:)?sheetPr\b[^>]*?)\s+filterMode="1"', r'\1', novo)
        self._txt[self.aba(nome)['parte']] = novo
        return novo != xml

    def estender_listas(self, col, ultima):
        """Amplia os intervalos de validação de dados que apontam para a coluna da aba Listas (ex.: $C$2:$C$29)."""
        pad = re.compile(r"((?:'Listas'|Listas)!\$?%s\$?\d+:\$?%s\$?)(\d+)" % (col, col))
        for a in self.abas:
            xml = self.xml_aba(a['nome'])
            if 'Listas' not in xml:
                continue
            novo = pad.sub(lambda m: m.group(1) + str(max(int(m.group(2)), ultima)), xml)
            if novo != xml:
                self._txt[a['parte']] = novo

    def ajustar_tabela(self, nome, ultima_linha):
        """Se a aba tem tabela do Excel e os dados passaram do fim dela, amplia o intervalo da tabela."""
        parte = self.aba(nome)['parte']
        rels = self.partes.get(parte.replace('worksheets/', 'worksheets/_rels/') + '.rels', b'').decode('utf-8')
        for m in re.finditer(r'Target="\.\./tables/([^"]+)"', rels):
            tp = 'xl/tables/' + m.group(1)
            if tp not in self.partes:
                continue
            x = self.partes[tp].decode('utf-8')

            def amplia(mm):
                return mm.group(1) + str(max(int(mm.group(2)), ultima_linha)) + mm.group(3)
            novo = re.sub(r'(<(?:\w+:)?table\b[^>]*?\sref="[A-Z]+\d+:[A-Z]+)(\d+)(")', amplia, x, count=1)
            novo = re.sub(r'(<(?:\w+:)?autoFilter\b[^>]*?\sref="[A-Z]+\d+:[A-Z]+)(\d+)(")', amplia, novo, count=1)
            self.partes[tp] = novo.encode('utf-8')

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
            if tem_f and c['key'] == 'resultado':
                P('info', f'A coluna {pos["ref"]} usa a fórmula do arquivo (n/a, No prazo, Atrasado); '
                          f'só é gravado Eficaz/Ineficaz quando a avaliação já foi concluída.')
            elif tem_f:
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


def codigo_casa(codigo, prefixo):
    """O código começa pelo prefixo respeitando a fronteira (PSQ casa PSQ.001, mas DOC não casa DOCX)."""
    c, p = str(codigo or '').upper().strip(), str(prefixo or '').upper().strip()
    return bool(p) and (c == p or (c.startswith(p) and c[len(p)] in '.-_ '))


def _area_por_regra(codigo, regras):
    """Área pela regra de prefixo de código mais específica (a mais longa) que casa; senão None."""
    melhores = [r for r in (regras or []) if codigo_casa(codigo, r.get('prefixo'))]
    return max(melhores, key=lambda r: len(r['prefixo']))['valor'] if melhores else None


def prefixos_do_codigo(codigo):
    """Candidatos a "tipo de código": 'DOC.EHS.040' -> ['DOC.EHS', 'DOC']; 'PSQ.001' -> ['PSQ']."""
    t = [x for x in re.split(r'[.\-_ ]', str(codigo or '').upper().strip()) if x]
    if not t or not re.match(r'^[A-Z]', t[0]):
        return []
    out = []
    if len(t) > 1 and t[1].isalpha():
        out.append(f'{t[0]}.{t[1]}')
    return out + [t[0]]


TIPOS_COLABORADOR = ('Administrativo', 'Produtivo')
_TIPO_CANON = {_norm(t): t for t in TIPOS_COLABORADOR}


def _norm_matricula(m):
    """Matrícula comparável: sem zeros à esquerda quando numérica, maiúscula quando alfanumérica."""
    t = re.sub(r'[^0-9A-Za-z]', '', str(m or ''))
    return str(int(t)) if t.isdigit() else t.upper()


def _centro_custo(col):
    """Centro de custo do colaborador no formato da planilha (descrição, senão setor, senão código)."""
    cc = col.centro_custo
    nome = None
    if cc:
        nome = cc.descricao or (cc.setor.nome if cc.setor_id else None) or cc.codigo
    return nome or (col.setor.nome if col.setor_id else None)


def coletar_dados(inicio, fim, fixos=None, opcoes=None, padroes=None, regras_area=None):
    """
    Lê TODOS os registros de treinamento do Calibra cuja data do treinamento está
    no período [inicio, fim] e devolve linhas prontas + participantes + avisos.
    """
    from procedures.models import RegistroTreinamento
    fixos, opcoes, padroes = fixos or {}, {**OPCOES_PADRAO, **(opcoes or {})}, padroes or {}
    hoje = date.today()

    qs = (RegistroTreinamento.objects
          .select_related('colaborador', 'colaborador__centro_custo', 'colaborador__centro_custo__setor',
                          'colaborador__setor', 'participante_externo', 'procedimento',
                          'procedimento__instrutor_fixo', 'lista_presenca', 'lista_presenca__instrutor')
          .filter(data_treinamento__gte=inicio, data_treinamento__lte=fim)
          .prefetch_related('colaborador__documentos', 'colaborador__mapeamentos_matricula')
          .order_by('data_treinamento', 'id'))

    def fmt_cpf(d):
        if not d:
            return None
        return d.zfill(11) if opcoes['cpf_formato'] == 'texto' else int(d)

    linhas, pessoas, avisos, sem_cpf = [], OrderedDict(), [], OrderedDict()
    for r in qs:
        col, ext, proc = r.colaborador, r.participante_externo, r.procedimento
        matriculas, cpf_origem = set(), None
        if col:
            chave, cpf, nome = ('c', col.id), _digitos(col.cpf), col.nome_completo
            if not cpf:  # módulo de Pessoas: documento pessoal do tipo CPF
                cpf = next((d for d in (_digitos(x.numero_documento) for x in col.documentos.all()
                                        if 'cpf' in (x.tipo_documento or '').lower()) if len(d) == 11), '')
                cpf_origem = 'documento pessoal (módulo de Pessoas)' if cpf else None
            mat = col.matricula
            matriculas = {_norm_matricula(m) for m in [col.matricula, col.matricula_global,
                                                       *[x.matricula_planilha for x in col.mapeamentos_matricula.all()]] if m}
            pessoa = {
                'cpf': fmt_cpf(cpf), 'nome': nome,
                'empresa': fixos.get('empresa') or None,
                'matricula': int(mat) if str(mat).isdigit() else (mat or None),
                'vinculo': fixos.get('vinculo') or None, 'cargo': col.cargo or None,
                'centro_custo': _centro_custo(col),
                'status': 'ATIVO' if col.is_active else 'INATIVO',
                'macro': (col.grupo or '').strip() or None,     # "Grupo (Macro)" do cadastro de Pessoas
            }
            grupo = pessoa['centro_custo'] or col.grupo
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
        pessoa['chave'], pessoa['matriculas'] = chave, matriculas
        pessoa['colaborador_id'] = col.id if col else None
        pessoa['cpf_origem'] = cpf_origem
        pessoas.setdefault(chave, pessoa)
        if not cpf:
            sem_cpf.setdefault(chave, {'nome': nome or '(sem nome)', 'qtd': 0, 'colaborador_id': col.id if col else None,
                                       'matricula': col.matricula if col else None})['qtd'] += 1

        revisao = r.revisao_treinada or (proc.numero_revisao if proc else None)
        titulo = r.titulo_treinamento
        if not titulo and proc:
            rv = str(revisao or '').strip()
            titulo = f'{proc.codigo} - {proc.nome}' + (f' - REV{int(rv):02d}' if rv.isdigit() else '')
        grupo_chave = (proc.codigo if proc else (r.titulo_treinamento or '')) or ''
        pd = padroes.get(grupo_chave, {})
        lp = r.lista_presenca
        facilitador = (r.facilitador_fornecedor
                       or (lp.instrutor_nome if lp else None)
                       or (lp.instrutor.nome_completo if lp and lp.instrutor else None)
                       or (proc.instrutor_fixo.nome_completo if proc and proc.instrutor_fixo else None)
                       or pd.get('facilitador'))
        carga = _hhmm_para_fracao(r.carga_horaria)
        if carga is None and lp and lp.carga_horaria:
            carga = float(lp.carga_horaria) / 24.0
        if carga is None and pd.get('carga_horaria'):
            carga = _hhmm_para_fracao(pd['carga_horaria'])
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
            '_chave': chave, 'cpf': fmt_cpf(cpf), 'estado_unidade': fixos.get('estado_unidade') or None,
            'categoria': categoria, 'metodologia': r.metodologia_treinamento or pd.get('metodologia') or fixos.get('metodologia') or None,
            'tipo_colaborador': grupo or None,
            'area_conhecimento': (r.area_conhecimento or (proc.area_conhecimento if proc else None) or pd.get('area_conhecimento')
                                  or (_area_por_regra(proc.codigo, regras_area) if proc else None) or None),
            '_grupo': grupo_chave, '_rotulo': (f'{proc.codigo} - {proc.nome}' if proc else (r.titulo_treinamento or '(sem título)')),
            'titulo': titulo or None,
            'procedimento_nome': (proc.nome if proc else None) or titulo or '-',  # reunião: repete o título
            'codigo_documento': (proc.codigo if proc else None) or '-',
            'revisao': _revisao(revisao) if proc else '-',
            'data_inicio': serial_data(r.data_treinamento),
            'data_fim': serial_data(r.data_final_treinamento or r.data_treinamento),
            'facilitador': facilitador or None,
            'carga_horaria': carga,
            'custo': float(r.custo_treinamento) if r.custo_treinamento is not None else None,
            'necessita_eficacia': 'Sim' if r.necessita_avaliacao_eficacia else 'Não',
            'resultado': resultado, 'resultado_definitivo': resultado in ('Eficaz', 'Ineficaz'),
            'observacao': r.observacoes or None,
        })
    participantes = sorted(pessoas.values(), key=lambda p: (p['nome'] or '').lower())
    return {'linhas': linhas, 'participantes': participantes, 'avisos': avisos, 'sem_cpf': sem_cpf}


def cobertura(dados, mapa):
    """Por campo marcado: quantas linhas têm valor no Calibra (para apontar cadastros incompletos)."""
    out = []
    for bloco, itens in ((BLOCO_TREINAMENTO, dados['linhas']), (BLOCO_COLABORADOR, dados['participantes'])):
        marcados = mapa['campos_marcados'].get(bloco, [])
        total = len(itens)
        for c in CATALOGO[bloco]['campos']:
            if c['key'] not in marcados or c.get('somente_arquivo'):
                continue
            if c['fixo']:
                preenchidos = total if (mapa.get('fixos') or {}).get(c['key']) else sum(
                    1 for i in itens if i.get(c['key']) not in (None, ''))
            else:
                preenchidos = sum(1 for i in itens if i.get(c['key']) not in (None, ''))  # '-' é a convenção do formulário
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
# CONCILIAÇÃO COM O ARQUIVO + GERAÇÃO
# ==============================================================================

def cpf_valido(digitos):
    """CPF com 11 dígitos, dígitos verificadores corretos e não repetidos."""
    d = _digitos(digitos)
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        soma = sum(int(d[i]) * (n + 1 - i) for i in range(n))
        if int(d[n]) != (soma * 10 % 11) % 10:
            return False
    return True


def cpf_formatado(digitos):
    d = _digitos(digitos).zfill(11)
    return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'


def propostas_cpf(participantes):
    """CPFs que o Calibra (cadastro de Pessoas) não tinha e que foram completados nesta extração."""
    out = []
    for p in participantes:
        if p.get('colaborador_id') and p.get('cpf') and p.get('cpf_origem'):
            d = _digitos(p['cpf']).zfill(11)
            out.append({'colaborador_id': p['colaborador_id'], 'nome': p['nome'], 'cpf': d, 'cpf_formatado': cpf_formatado(d),
                        'origem': p['cpf_origem'], 'valido': cpf_valido(d),
                        'matricula': next(iter(p.get('matriculas') or ()), '')})
    return out


def _chave_cpf(v):
    d = _digitos(v)
    return int(d) if d else None


def detectar_formato_cpf(pl, mapa):
    """'numero' se o CPF do arquivo está como número; 'texto' se está como texto (padrão: numero)."""
    for bloco in (BLOCO_COLABORADOR, BLOCO_TREINAMENTO):
        cfg = mapa.get('blocos', {}).get(bloco, {})
        pos = cfg.get('colunas', {}).get('cpf')
        if not pos or not pl.aba(cfg.get('aba', '')):
            continue
        for vals in pl.ler_bloco(cfg['aba'], int(cfg.get('linha_inicial') or 2), [pos['ref'].upper()], limite=3).values():
            v = vals.get(pos['ref'].upper())
            if isinstance(v, (int, float)):
                return 'numero'
            if isinstance(v, str) and v:
                return 'texto'
    return 'numero'


def _colunas_marcadas(mapa, bloco):
    cfg = mapa.get('blocos', {}).get(bloco, {})
    marcados = mapa['campos_marcados'].get(bloco, [])
    return cfg, {k: v['ref'].upper() for k, v in cfg.get('colunas', {}).items() if k in marcados}


# palavras que terminam em "a" mas são masculinas (e vice-versa): sugestão por regra só quando seguro
_EXC_MASC_A = {'LUCA', 'JOSHUA', 'NIKITA', 'COSTA', 'SILVA', 'ELIA', 'JOSUA', 'ANDREA'}
_FEM_SEM_A = {'BEATRIZ', 'RAQUEL', 'ISABEL', 'ELIZABETH', 'IRIS', 'ELIS', 'CARMEN', 'RUTH', 'ESTER', 'NAIR',
              'LUZ', 'SOL', 'MARGARIDA', 'AGNES', 'INES', 'ALICE', 'JOICE', 'MARCELE', 'ANNE', 'JANETE', 'LUCIENE'}


def _primeiro_nome(nome):
    t = _norm(nome).split()
    return t[0].upper() if t else ''


def _regra_genero(nome):
    n = _primeiro_nome(nome)
    if not n:
        return None
    if n in _FEM_SEM_A or (n.endswith('A') and n not in _EXC_MASC_A) or n.endswith(('ANE', 'ELE')):
        return 'Feminino'
    if n.endswith(('O', 'S', 'OR', 'RO', 'UR', 'EL', 'ER', 'SON', 'TON')) and n not in _EXC_MASC_A and n not in _FEM_SEM_A:
        return 'Masculino'
    return None


def _aprender_generos(existentes, cols):
    """Primeiro nome -> gênero, aprendido do próprio Banco de Dados do arquivo (só quando não há conflito)."""
    cg, cn = cols.get('genero'), cols.get('nome')
    vistos = {}
    if not cg or not cn:
        return {}
    for row in existentes.values():
        g, n = row.get(cg), _primeiro_nome(row.get(cn))
        if g and n:
            vistos.setdefault(n, set()).add(str(g))
    return {n: next(iter(g)) for n, g in vistos.items() if len(g) == 1}


def _valor_dominante(existentes, col, minimo=5, share=0.8):
    vals = [v for r in existentes.values() for v in [r.get(col)] if v not in (None, '')]
    if len(vals) < minimo:
        return None
    v, q = Counter(vals).most_common(1)[0]
    return v if q / len(vals) >= share else None


def _completar_cpf(dados, existentes, cols, formato):
    """CPF ausente no Calibra: tenta pelo cadastro do arquivo (matrícula, depois nome) só se o candidato for único."""
    if 'cpf' not in cols:
        return []
    cc, cm, cn = cols['cpf'], cols.get('matricula'), cols.get('nome')
    por_mat, por_nome = {}, {}
    for row in existentes.values():
        k = _chave_cpf(row.get(cc))
        if not k:
            continue
        if cm and row.get(cm) not in (None, ''):
            por_mat.setdefault(_norm_matricula(row[cm]), set()).add(k)
        if cn and row.get(cn):
            por_nome.setdefault(_norm(row[cn]), set()).add(k)
    feitos = []
    for p in dados['participantes']:
        if p.get('cpf') or not p.get('chave'):
            continue
        achado, origem = None, None
        for m in p.get('matriculas') or ():
            if len(por_mat.get(m, ())) == 1:
                achado, origem = next(iter(por_mat[m])), 'matrícula'
                break
        if achado is None and len(por_nome.get(_norm(p.get('nome')), ())) == 1:
            achado, origem = next(iter(por_nome[_norm(p['nome'])])), 'nome'
        if achado is None:
            continue
        novo = str(achado).zfill(11) if formato == 'texto' else int(achado)
        p['cpf'] = novo
        p['cpf_origem'] = f'cadastro do arquivo (por {origem})'
        for l in dados['linhas']:
            if l.get('_chave') == p['chave']:
                l['cpf'] = novo
        dados['sem_cpf'].pop(p['chave'], None)
        feitos.append({'campo': 'CPF', 'nome': p['nome'], 'origem': f'cadastro do arquivo (por {origem})'})
    return feitos


def _preparar_banco(pl, mapa, dados, opcoes, existentes_todos):
    """
    Banco de Dados do arquivo = cadastro mestre. No modo 'mesclar' nada que já existe é apagado:
    quem já está no arquivo (por CPF) só tem os campos VAZIOS completados com dados do Calibra;
    quem não está é acrescentado ao final. O que o Calibra não tem (gênero, empresa, vínculo) é
    completado por inferência rastreável (se habilitado) ou apenas sugerido.
    """
    modo, completar = opcoes['banco_modo'], opcoes.get('completar_lacunas', True)
    cfg, cols = _colunas_marcadas(mapa, BLOCO_COLABORADOR)
    if not cols or 'cpf' not in cols:
        return None
    aba, ini = cfg['aba'], int(cfg.get('linha_inicial') or 2)
    fcat = {c['key']: c for c in CATALOGO[BLOCO_COLABORADOR]['campos']}
    gravaveis = {k: c for k, c in cols.items() if not fcat[k].get('somente_arquivo')}
    existentes = existentes_todos if modo == 'mesclar' else {}
    generos = _aprender_generos(existentes_todos, cols) if completar else {}
    dominantes = {f: _valor_dominante(existentes_todos, cols[f]) for f in ('empresa', 'vinculo') if f in cols} if completar else {}
    indice = {}
    for n, vals in sorted(existentes.items()):
        k = _chave_cpf(vals.get(cols['cpf']))
        if k and k not in indice:
            indice[k] = n
    ja_existiam = len(indice)
    proxima = (max(existentes) if existentes else ini - 1) + 1
    valores, finais, atualizados, novos, centro = {}, {}, 0, 0, {}
    completados, sugestoes, por_linha = [], [], {}
    compl = mapa.get('complementos') or {}
    cg, cn = cols.get('genero'), cols.get('nome')
    for p in dados['participantes']:
        k = _chave_cpf(p.get('cpf'))
        if k is None:
            continue  # sem CPF não há chave de busca: o aviso de "sem CPF" já cobre
        pv = dict(p)
        ck = f'{p["chave"][0]}:{p["chave"][1]}' if p.get('chave') and p['chave'][0] in ('c', 'e') else None
        pc = compl.get(ck, {}) if ck else {}
        for f in gravaveis:                          # informado pelo usuário (definitivo) completa o que o Calibra não tem
            if pv.get(f) in (None, '') and pc.get(f):
                pv[f] = pc[f]
        for f, dom in dominantes.items():           # padrão do arquivo quando nada foi informado
            if pv.get(f) in (None, '') and dom:
                pv[f] = dom
                completados.append({'campo': fcat[f]['label'], 'nome': p['nome'], 'origem': 'padrão predominante do arquivo'})
        if k in indice:
            n = indice[k]
            atual = existentes.get(n, {})
            vals = {col: pv[f] for f, col in gravaveis.items()
                    if pv.get(f) not in (None, '') and atual.get(col) in (None, '')}
            novo_linha = False
        else:
            n = proxima
            proxima += 1
            atual = {}
            vals = {col: pv[f] for f, col in gravaveis.items() if pv.get(f) not in (None, '')}
            novo_linha = True
        if cg and atual.get(cg) in (None, '') and pc.get('genero'):   # gênero informado pelo usuário
            vals[cg] = pc['genero']
        elif cg and atual.get(cg) in (None, ''):     # gênero: aprendido do arquivo (aplica) ou regra (só sugere)
            g = generos.get(_primeiro_nome(p['nome']))
            if g and completar:
                vals[cg] = g
                completados.append({'campo': fcat['genero']['label'], 'nome': p['nome'],
                                    'origem': 'mesmo primeiro nome no cadastro do arquivo'})
            else:
                r = _regra_genero(p['nome'])
                if r:
                    sugestoes.append({'campo': fcat['genero']['label'], 'nome': p['nome'], 'valor': r,
                                      'motivo': 'pelo primeiro nome; confirme e preencha no arquivo'})
        if novo_linha:
            valores[n] = vals
            novos += 1
            indice[k] = n
        elif vals:
            valores[n] = vals
            atualizados += 1
        finais[n] = {**atual, **vals}
        por_linha[n] = (p, ck)
        if 'centro_custo' in cols:
            centro[k] = finais[n].get(cols['centro_custo'])
    pendencias = []
    for f, col in cols.items():
        sem = [(r.get(cn) or '(sem nome)') for r in finais.values() if r.get(col) in (None, '')]
        if sem:
            pendencias.append({'campo': f, 'label': fcat[f]['label'], 'vazios': len(sem), 'total': len(finais),
                               'nomes': sorted(str(x) for x in sem)[:12]})
    pendentes = []                                   # pessoas com campos em branco no cadastro do arquivo (corrigíveis na tela)
    for n, (p, ck) in por_linha.items():
        if not ck:
            continue
        exigidos = {'cpf', 'nome', 'empresa', 'genero'} if p.get('status') == 'EXTERNO' else set(cols)
        falta = [f for f in cols if f in exigidos and finais[n].get(cols[f]) in (None, '')]
        if falta:
            sug = {}
            if 'genero' in falta and _regra_genero(p['nome']):
                sug['genero'] = _regra_genero(p['nome'])
            pendentes.append({'chave': ck, 'nome': p['nome'], 'externo': p.get('status') == 'EXTERNO',
                              'faltando': [{'campo': f, 'label': fcat[f]['label']} for f in falta], 'sugestoes': sug})
    pendentes.sort(key=lambda x: x['nome'].lower())
    return {'aba': aba, 'ini': ini, 'cols': cols, 'modo': modo, 'valores': valores, 'pendentes': pendentes,
            'limpar': set(cols.values()) if modo == 'substituir' else set(),
            'ultima': max(list(valores) + [ini]), 'ja_existiam': ja_existiam, 'atualizados': atualizados,
            'novos': novos, 'pendencias': pendencias, 'centro_por_cpf': centro,
            'completados': completados, 'sugestoes': sugestoes}


def _tipo_da_pessoa(ck, centro, macro, tipos):
    """(tipo, origem) de uma pessoa. Origem: 'pessoa' (definido para ela), 'centro' (regra do centro de custo) ou
    'cadastro' (o próprio centro de custo / grupo do cadastro já é Administrativo ou Produtivo)."""
    ov = (tipos.get('pessoas') or {}).get(ck)
    if ov in TIPOS_COLABORADOR:
        return ov, 'pessoa'
    regra = (tipos.get('centros') or {}).get(_norm(centro)) if centro else None
    if regra in TIPOS_COLABORADOR:
        return regra, 'centro'
    for texto in (centro, macro):
        canon = _TIPO_CANON.get(_norm(texto)) if texto else None
        if canon:
            return canon, 'cadastro'
    return None, None


def _resolver_tipos(dados, banco, mapa, ativo):
    """
    Define `tipo_colaborador` de cada linha (somente Administrativo/Produtivo; sem resolução fica em branco e vira
    pendência) e monta o que a tela precisa para reassociar: por centro de custo e por pessoa.
    O centro de custo vem do cadastro do arquivo (Banco de Dados) quando existe; senão, do Calibra.
    """
    tipos = mapa.get('tipos') or {}
    centro_arquivo = banco['centro_por_cpf'] if banco else {}
    qtd = Counter(l['_chave'] for l in dados['linhas'])
    pessoas, resolvido = [], {}
    for p in dados['participantes']:
        chave = p['chave']
        ck = f'{chave[0]}:{chave[1]}'
        centro = str(centro_arquivo.get(_chave_cpf(p.get('cpf'))) or p.get('centro_custo') or '').strip() or None
        tipo, origem = _tipo_da_pessoa(ck, centro, p.get('macro'), tipos)
        resolvido[chave] = tipo
        pessoas.append({'chave': ck, 'nome': p['nome'] or '(sem nome)', 'centro': centro, 'qtd': qtd.get(chave, 0),
                        'tipo': tipo, 'origem': origem})
    for l in dados['linhas']:
        l['tipo_colaborador'] = resolvido.get(l['_chave'])

    centros = OrderedDict()
    for pe in sorted(pessoas, key=lambda x: (x['centro'] or '').lower()):
        k = _norm(pe['centro']) if pe['centro'] else ''
        g = centros.setdefault(k, {'centro': pe['centro'] or '', 'pessoas': 0, 'qtd': 0, 'sem_tipo': 0, 'qtd_sem_tipo': 0})
        g['pessoas'] += 1
        g['qtd'] += pe['qtd']
        if not pe['tipo']:
            g['sem_tipo'] += 1
            g['qtd_sem_tipo'] += pe['qtd']
    lista_centros = []
    for k, g in centros.items():
        if k:
            regra = (tipos.get('centros') or {}).get(k)
            lista_centros.append({**g, 'definido': regra if regra in TIPOS_COLABORADOR else _TIPO_CANON.get(k)})
    pendentes = [{'tipo': 'centro', 'centro': g['centro'], 'pessoas': g['sem_tipo'], 'qtd': g['qtd_sem_tipo']}
                 for g in centros.values() if g['centro'] and g['sem_tipo']]
    pendentes += [{'tipo': 'pessoa', 'chave': pe['chave'], 'nome': pe['nome'], 'qtd': pe['qtd']}
                  for pe in pessoas if not pe['tipo'] and not pe['centro']]
    return {'ativo': bool(ativo), 'opcoes': list(TIPOS_COLABORADOR), 'pendentes': pendentes if ativo else [],
            'centros': lista_centros, 'pessoas': sorted(pessoas, key=lambda x: x['nome'].lower())[:800]}


REFERENCIAS_LISTAS = {'estado_unidade': 'Estado do Laboratório', 'area_conhecimento': 'Área de Conhecimento',
                      'facilitador': 'Nome do Facilitador ou Fornecedor'}


def _opcoes_do_campo(pl, cfg, cols, campo):
    aba, ini = cfg['aba'], int(cfg.get('linha_inicial') or 4)
    opcoes = pl.opcoes_lista(aba, cols[campo], ini) if campo in cols else []
    if not opcoes and campo in REFERENCIAS_LISTAS:
        opcoes = pl.valores_coluna_por_cabecalho('Listas', REFERENCIAS_LISTAS[campo])
    return opcoes


def _alinhar_com_listas(pl, cfg, cols, linhas, mapa):
    """
    Ajusta a grafia ao que o arquivo aceita (validações de dados e aba Listas): aplica o "de-para" e os valores
    aceitos pelo usuário e devolve o que ainda destoa, para o usuário resolver na tela.
    """
    fora_lista = []
    de_para, aceitos = mapa.get('de_para') or {}, mapa.get('aceitos') or {}
    for campo in ('categoria', 'metodologia', 'area_conhecimento', 'estado_unidade', 'necessita_eficacia'):
        if campo not in cols:
            continue
        opcoes = _opcoes_do_campo(pl, cfg, cols, campo)
        if not opcoes:
            continue
        canon = {_norm(o): o for o in opcoes}
        mapeados = {_norm(k): v for k, v in (de_para.get(campo) or {}).items()}
        ok = {_norm(v) for v in (aceitos.get(campo) or [])}
        fora = OrderedDict()
        for l in linhas:
            v = l.get(campo)
            if v in (None, ''):
                continue
            n = _norm(v)
            if n in mapeados:                      # de-para definido pelo usuário
                v, n = mapeados[n], _norm(mapeados[n])
                l[campo] = v
            if n in canon:
                l[campo] = canon[n]
            elif n not in ok:
                fora[v] = fora.get(v, 0) + 1
        for v, q in fora.items():
            fora_lista.append({'campo': campo, 'label': campo_catalogo(BLOCO_TREINAMENTO, campo)['label'], 'valor': v,
                               'qtd': q, 'opcoes': opcoes[:300], 'pode_adicionar': campo in REFERENCIAS_LISTAS})
    return fora_lista


def anexar_na_lista(pl, campo, valores):
    """Inclui valores na lista do modelo (aba Listas) e amplia a validação de dados. Retorna o que foi incluído."""
    cabecalho = REFERENCIAS_LISTAS.get(campo)
    achado = pl.coluna_por_cabecalho('Listas', cabecalho) if cabecalho else None
    if not achado:
        return []
    col, ln, ultima = achado
    existentes = {_norm(v) for v in pl.valores_coluna_por_cabecalho('Listas', cabecalho)}
    faltam = [v for v in OrderedDict.fromkeys(str(x).strip() for x in valores) if v and _norm(v) not in existentes]
    if faltam:
        pl.escrever_aba('Listas', ultima + 1, [], {ultima + 1 + i: {col: v} for i, v in enumerate(faltam)}, {})
        pl.estender_listas(col, ultima + len(faltam))
    return faltam


def _acrescentar_em_listas(pl, mapa):
    """Valores aceitos antes (guardados na configuração) também passam a constar na aba Listas do arquivo gerado."""
    for campo in REFERENCIAS_LISTAS:
        novos = (mapa.get('aceitos') or {}).get(campo, [])
        if novos:
            anexar_na_lista(pl, campo, novos)


def _agrupar(itens, chaves=('campo', 'origem')):
    """[{'campo','origem','nome'}] -> [{'campo','origem','qtd','nomes'}]"""
    g = OrderedDict()
    for i in itens:
        e = g.setdefault(tuple(i[c] for c in chaves), {**{c: i[c] for c in chaves}, 'qtd': 0, 'nomes': []})
        e['qtd'] += 1
        if len(e['nomes']) < 8:
            e['nomes'].append(i['nome'])
    return list(g.values())


def _opcoes_facilitador(da_lista):
    """Facilitadores: aba Listas do modelo + colaboradores ativos (módulo de Pessoas) + já usados em registros."""
    from procedures.models import RegistroTreinamento
    from rh.models import Colaborador
    vistos, out = set(), []
    fontes = [da_lista or [],
              Colaborador.objects.filter(is_active=True).order_by('nome_completo').values_list('nome_completo', flat=True),
              RegistroTreinamento.objects.exclude(facilitador_fornecedor__isnull=True).exclude(facilitador_fornecedor='')
              .order_by('facilitador_fornecedor').values_list('facilitador_fornecedor', flat=True).distinct()]
    for fonte in fontes:
        for v in fonte:
            v = str(v or '').strip()
            if not v or re.match(r'^nome [a-z]$', v, re.I) or _norm(v) in vistos:   # ignora "Nome A/B/C" de exemplo
                continue
            vistos.add(_norm(v))
            out.append(v)
    return out


CAMPOS_REGISTRO = {'carga_horaria': 'Carga horária (hh:mm)', 'metodologia': 'Metodologia',
                   'area_conhecimento': 'Área de conhecimento', 'facilitador': 'Facilitador / fornecedor'}


def _montar_pendencias(pl, mapa, dados, cfg, cols, banco, fora_lista, tipos=None):
    """Tudo que ainda ficaria em branco/fora do padrão, agrupado para o usuário resolver na tela."""
    fixos = mapa.get('fixos') or {}
    lista_fixos = []
    if 'estado_unidade' in cols and not fixos.get('estado_unidade'):
        lista_fixos.append({'campo': 'estado_unidade', 'label': 'Estado da unidade', 'exemplo': 'BA - Bahia',
                            'qtd': len(dados['linhas']),
                            'opcoes': _opcoes_do_campo(pl, cfg, cols, 'estado_unidade') if cols else []})
    grupos, totais = OrderedDict(), {c: 0 for c in CAMPOS_REGISTRO}
    for l in dados['linhas']:
        faltou = False
        for campo in CAMPOS_REGISTRO:
            if campo in cols and l.get(campo) in (None, ''):
                g = grupos.setdefault(l['_grupo'], {'grupo': l['_grupo'], 'rotulo': l['_rotulo'], 'qtd': 0, 'faltando': {}})
                g['faltando'][campo] = g['faltando'].get(campo, 0) + 1
                totais[campo] += 1
                faltou = True
        if faltou:
            grupos[l['_grupo']]['qtd'] += 1
    if totais['metodologia'] and 'metodologia' in cols and not fixos.get('metodologia'):
        lista_fixos.append({'campo': 'metodologia', 'label': 'Metodologia padrão (para os registros sem metodologia)',
                            'exemplo': 'Tradicional', 'qtd': totais['metodologia'],
                            'opcoes': _opcoes_do_campo(pl, cfg, cols, 'metodologia')})
    opcoes_campos = {c: _opcoes_do_campo(pl, cfg, cols, c) for c in ('metodologia', 'area_conhecimento', 'facilitador') if c in cols}
    if 'facilitador' in cols:
        opcoes_campos['facilitador'] = _opcoes_facilitador(opcoes_campos['facilitador'])
    contagem = {}
    for l in dados['linhas']:      # tipos de código (prefixos) com registros ainda sem área
        if 'area_conhecimento' in cols and l.get('area_conhecimento') in (None, '') and l.get('codigo_documento') not in (None, '', '-'):
            for pre in prefixos_do_codigo(l['codigo_documento']):
                e = contagem.setdefault(pre, {'prefixo': pre, 'qtd': 0, 'codigos': set()})
                e['qtd'] += 1
                e['codigos'].add(l['codigo_documento'])
    prefixos = sorted(({'prefixo': e['prefixo'], 'qtd': e['qtd'], 'codigos': len(e['codigos'])} for e in contagem.values()),
                      key=lambda e: (-e['qtd'], e['prefixo']))[:40]
    cpf = [{'colaborador_id': i['colaborador_id'], 'nome': i['nome'], 'matricula': i['matricula'], 'qtd': i['qtd']}
           for i in dados['sem_cpf'].values() if i.get('colaborador_id')]
    registros = sorted(grupos.values(), key=lambda g: -g['qtd'])[:400]
    pb = banco['pendentes'] if banco else []
    tipos = tipos or {'ativo': False, 'opcoes': list(TIPOS_COLABORADOR), 'pendentes': [], 'centros': [], 'pessoas': []}
    return {'fixos': lista_fixos, 'registros': registros, 'totais_registros': totais, 'opcoes_campos': opcoes_campos,
            'cpf': cpf, 'banco': pb[:400], 'listas': fora_lista, 'prefixos': prefixos, 'tipos': tipos,
            'regras_area': list(mapa.get('regras_area') or []),
            'total': len(lista_fixos) + len(registros) + len(cpf) + len(pb) + len(fora_lista) + len(tipos['pendentes'])}


def preparar(pl, mapa, inicio, fim):
    """Coleta os dados do Calibra e os concilia com o arquivo, sem gravar nada (usado na prévia e na geração)."""
    fixos = mapa.get('fixos') or {}
    opcoes = {**OPCOES_PADRAO, **(mapa.get('opcoes') or {})}
    if opcoes['cpf_formato'] == 'auto':
        opcoes['cpf_formato'] = detectar_formato_cpf(pl, mapa)
    dados = coletar_dados(inicio, fim, fixos, opcoes, mapa.get('padroes'), mapa.get('regras_area'))
    avisos = list(dados['avisos'])
    cfgB, colsB = _colunas_marcadas(mapa, BLOCO_COLABORADOR)
    existentes = pl.ler_bloco(cfgB['aba'], int(cfgB.get('linha_inicial') or 2), list(colsB.values())) \
        if colsB.get('cpf') and cfgB.get('aba') and pl.aba(cfgB['aba']) else {}
    completados = _completar_cpf(dados, existentes, colsB, opcoes['cpf_formato']) if opcoes['completar_lacunas'] else []
    for info in dados['sem_cpf'].values():
        if not info.get('colaborador_id'):         # os demais são resolvidos na tela (Pendências)
            avisos.append(f'Sem CPF: {info["nome"]} ({info["qtd"]} treinamento{"s" if info["qtd"] > 1 else ""}) não está no '
                          f'cadastro de colaboradores; as linhas são gravadas, mas nome/cargo não serão buscados.')
    banco = _preparar_banco(pl, mapa, dados, opcoes, existentes)
    if banco:
        completados += banco['completados']
    cfg, cols = _colunas_marcadas(mapa, BLOCO_TREINAMENTO)
    fora_lista = []
    # "Tipo" só pode ser Administrativo ou Produtivo: pessoa > regra do centro de custo > cadastro que já traga o tipo
    tipos = _resolver_tipos(dados, banco, mapa, 'tipo_colaborador' in cols)
    if cols and cfg.get('aba') and pl.aba(cfg['aba']):
        fora_lista = _alinhar_com_listas(pl, cfg, cols, dados['linhas'], mapa)
    pendencias = _montar_pendencias(pl, mapa, dados, cfg, cols if cfg.get('aba') else {}, banco, fora_lista, tipos)
    return {'dados': dados, 'opcoes': opcoes, 'avisos': avisos, 'banco': banco, 'pendencias': pendencias,
            'completados': _agrupar(completados), 'sugestoes': banco['sugestoes'] if banco else [],
            'propostas_cpf': propostas_cpf(dados['participantes'])}


def resumo_previa(pl, mapa, inicio, fim):
    prep = preparar(pl, mapa, inicio, fim)
    d, b = prep['dados'], prep['banco']
    return {'registros': len(d['linhas']), 'participantes': len(d['participantes']),
            'avisos': prep['avisos'], 'cobertura': cobertura(d, mapa),
            'completados': prep['completados'], 'sugestoes': prep['sugestoes'][:40],
            'propostas_cpf': prep['propostas_cpf'], 'pendencias': prep['pendencias'],
            'banco': ({'modo': b['modo'], 'ja_existiam': b['ja_existiam'], 'atualizados': b['atualizados'],
                       'novos': b['novos'], 'pendencias': b['pendencias']} if b else None)}


def gerar_controle(dados_xlsx: bytes, mapa: dict, inicio: date, fim: date, usuario=''):
    """Preenche o template com os treinamentos do período. Retorna (bytes, resumo)."""
    pl = Planilha(dados_xlsx)
    erros = [p for p in validar_mapeamento(pl, mapa) if p['nivel'] == 'erro']
    if erros:
        raise ErroPlanilha('O mapeamento de campos tem pendências: ' +
                           '; '.join(f'{p["label"]}: {p["msg"]}' for p in erros[:5]))

    prep = preparar(pl, mapa, inicio, fim)
    dados, banco = prep['dados'], prep['banco']
    resumo = {'registros': len(dados['linhas']), 'participantes': len(dados['participantes']),
              'avisos': list(prep['avisos']), 'ignoradas': [], 'cobertura': cobertura(dados, mapa),
              'completados': prep['completados'], 'sugestoes': prep['sugestoes'], 'pendencias': prep['pendencias'],
              'banco': ({k: banco[k] for k in ('modo', 'ja_existiam', 'atualizados', 'novos', 'pendencias')}
                        if banco else None)}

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

    # 2) Banco de Dados (cadastro mestre: mescla com o que já existe no arquivo)
    if banco:
        estilos = {c: pl.celula_info(banco['aba'], banco['ini'], c)[0] for c in banco['cols'].values()}
        pl.escrever_aba(banco['aba'], banco['ini'], banco['limpar'], banco['valores'], estilos)
        pl.ajustar_tabela(banco['aba'], banco['ultima'])

    _acrescentar_em_listas(pl, mapa)   # valores aceitos pelo usuário passam a constar na aba Listas

    # 3) Treinamentos
    cfg, cols = _colunas_marcadas(mapa, BLOCO_TREINAMENTO)
    if cols:
        aba, ini = cfg['aba'], int(cfg.get('linha_inicial') or 4)
        itens = dados['linhas']
        ultima = pl.ultima_linha(aba)
        if ini + len(itens) - 1 > ultima:
            if any(pl.celula_info(aba, ini, num_para_col(i))[1] for i in range(1, 40)):
                raise ErroPlanilha(
                    f'A aba "{aba}" comporta {ultima - ini + 1} linhas e o período tem {len(itens)}. '
                    f'Reduza o período ou amplie as fórmulas do template.')
        permitir = set()
        if 'resultado' in cols and pl.celula_info(aba, ini, cols['resultado'])[1]:
            permitir = {cols['resultado']}      # coluna com fórmula: só sobrescreve com avaliação concluída
            for l in itens:
                if not l.get('resultado_definitivo'):
                    l['resultado'] = None
        estilos = {c: pl.celula_info(aba, ini, c)[0] for c in cols.values()}
        valores = {}
        for i, item in enumerate(itens):
            vals = {}
            for key, col in cols.items():
                v = item.get(key)
                if v is not None and v != '':
                    vals[col] = v
            valores[ini + i] = vals
        resumo['ignoradas'] += pl.escrever_aba(aba, ini, set(cols.values()), valores, estilos, permitir)
        pl.limpar_filtros(aba)   # filtros antigos deixavam as linhas novas ocultas

    resumo['tags'] = pl.substituir_tags(valores_tags(inicio, fim, dados, usuario))
    saida = pl.salvar()
    verificar_pacote(dados_xlsx, saida)
    return saida, resumo
