"""Pré-validação da importação de treinamentos (Excel) com revisão/correção pelo usuário.

A importação em si continua em ``processar_importacao`` (views/lista_presenca_views.py). Aqui ficam:
- ``validar_dataframe``: aplica, linha a linha, as mesmas regras da importação e devolve os problemas
  (com sugestões de correção) sem gravar nada;
- ``df_para_registros`` / ``registros_para_df``: serialização segura para guardar a planilha na sessão
  entre o upload e a confirmação;
- ``aplicar_correcoes``: aplica ao DataFrame o que o usuário corrigiu na tela de revisão.
"""
import datetime
import difflib

from shared import planilha as pd

from procedures.models import Procedimento
from procedures.utils.name_matching import buscar_colaborador_por_nome, tentar_linkar_colaborador
from rh.models import Colaborador

TIPOS_VALIDOS = ['PROCEDIMENTO', 'ALINHAMENTO', 'REUNIAO', 'CAPACITACAO', 'OUTRO']
COL_LINHA = '__linha'  # número da linha no Excel, preservado mesmo depois de linhas serem descartadas

# Campos editáveis na tela de revisão (coluna da planilha -> rótulo)
CAMPOS_EDITAVEIS = {
    'matricula': 'Matrícula',
    'tipo': 'Tipo',
    'codigo_documento': 'Código do procedimento',
    'titulo_treinamento': 'Título do treinamento',
    'data_inicio_treinamento': 'Data de início',
}


def _norm_matricula(s):
    return '' if s is None else str(s).strip().upper()


def _norm_cpf(s):
    return '' if s is None else ''.join(ch for ch in str(s) if ch.isdigit())


def norm_codigo_proc(s):
    return '' if s is None else ''.join(ch for ch in str(s).upper() if ch.isalnum())


def _texto(valor):
    """Texto limpo de uma célula ('' quando vazia)."""
    if pd.isna(valor):
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).strip()


def linha_excel(posicao, row):
    """Número da linha na planilha original (cabeçalho = linha 1)."""
    try:
        v = row[COL_LINHA]
        if not pd.isna(v):
            return int(v)
    except (KeyError, TypeError, ValueError):
        pass
    return posicao + 2


class Indices:
    """Índices em memória de colaboradores e procedimentos (mesmo critério de match da importação)."""

    def __init__(self):
        self.colab_matricula = {}
        self.colab_cpf = {}
        for c in Colaborador.objects.all():
            mkey = _norm_matricula(c.matricula)
            self.colab_matricula[mkey] = c
            sem_zeros = mkey.lstrip('0')
            if sem_zeros and sem_zeros not in self.colab_matricula:
                self.colab_matricula[sem_zeros] = c
            cpf = _norm_cpf(getattr(c, 'cpf', None))
            if cpf:
                self.colab_cpf[cpf] = c
        self.procedimentos = {}
        self.procedimento_por_chave = {}
        for p in Procedimento.objects.all():
            k = norm_codigo_proc(p.codigo)
            if k:
                self.procedimentos[k] = p

    def achar_colaborador(self, matricula, cpf='', nome=''):
        mkey = _norm_matricula(matricula)
        if mkey in self.colab_matricula:
            return self.colab_matricula[mkey]
        sem_zeros = mkey.lstrip('0')
        if sem_zeros and sem_zeros in self.colab_matricula:
            return self.colab_matricula[sem_zeros]
        cpf_key = _norm_cpf(cpf)
        if cpf_key and cpf_key in self.colab_cpf:
            return self.colab_cpf[cpf_key]
        if nome:
            return tentar_linkar_colaborador(nome)
        return None

    def achar_procedimento(self, codigo):
        k = norm_codigo_proc(codigo)
        return self.procedimentos.get(k)

    def procedimentos_parecidos(self, codigo, n=3):
        k = norm_codigo_proc(codigo)
        if not k:
            return []
        achados = difflib.get_close_matches(k, list(self.procedimentos), n=n, cutoff=0.75)
        return [self.procedimentos[a].codigo for a in achados]


def parse_data(valor):
    """Converte a célula em ``date``; levanta ValueError se inválida (mesmas regras da importação)."""
    if isinstance(valor, str):
        for fmt in ('%d/%m/%Y', '%Y-%m-%d'):
            try:
                return pd.to_datetime(valor.strip(), format=fmt).date()
            except Exception:
                continue
        return pd.to_datetime(valor.strip()).date()
    d = pd.to_datetime(valor).date()
    if not d:
        raise ValueError('Data nula após conversão')
    return d


def tipo_efetivo(valor):
    """Tipo que a importação vai usar: valores desconhecidos (ex.: a *área*) viram PROCEDIMENTO."""
    t = _texto(valor).upper()
    return t if t in TIPOS_VALIDOS else 'PROCEDIMENTO'


def validar_dataframe(df, criar_participante_externo=False, indices=None):
    """Devolve a lista de problemas encontrados, um item por linha com erro.

    Cada item: ``{'pos', 'linha', 'valores', 'erros': {campo: mensagem}, 'sugestoes': {...}}``.
    """
    indices = indices or Indices()
    problemas = []
    for pos, row in df.iterrows():
        erros = {}
        sugestoes = {}

        matricula = _texto(row.get('matricula'))
        nome = _texto(row.get('nome_colaborador'))
        colaborador = None
        if not matricula:
            erros['matricula'] = 'Matrícula ausente'
        else:
            colaborador = indices.achar_colaborador(matricula, _texto(row.get('cpf_colaborador')), nome)
            if not colaborador and not criar_participante_externo:
                erros['matricula'] = f"Colaborador com matrícula '{matricula}' não encontrado no sistema"
        if 'matricula' in erros and nome:
            possivel, _score = buscar_colaborador_por_nome(nome, 0.6)
            if possivel:
                sugestoes['matricula'] = {'valor': str(possivel.matricula),
                                           'rotulo': f"{possivel.nome_completo} (matrícula {possivel.matricula})"}

        tipo = tipo_efetivo(row.get('tipo'))
        codigo = _texto(row.get('codigo_documento'))
        titulo = _texto(row.get('titulo_treinamento'))[:200]
        procedimento = None
        if tipo == 'PROCEDIMENTO':
            if not codigo:
                erros['codigo_documento'] = 'Tipo PROCEDIMENTO requer codigo_documento'
                if titulo:
                    sugestoes['tipo'] = {'valor': 'OUTRO', 'rotulo': 'Tratar como treinamento sem procedimento (OUTRO)'}
            else:
                procedimento = indices.achar_procedimento(codigo)
                if not procedimento:
                    erros['codigo_documento'] = f'Procedimento {codigo} não encontrado'
                    parecidos = indices.procedimentos_parecidos(codigo)
                    if parecidos:
                        sugestoes['codigo_documento'] = {'valor': parecidos[0], 'rotulo': 'Parecidos: ' + ', '.join(parecidos)}
                    if titulo:
                        sugestoes['tipo'] = {'valor': 'OUTRO', 'rotulo': 'Tratar como treinamento sem procedimento (OUTRO)'}
        if not procedimento and not titulo and 'codigo_documento' not in erros:
            erros['titulo_treinamento'] = 'Treinamento sem procedimento requer titulo_treinamento'

        data = row.get('data_inicio_treinamento')
        if data is None or pd.isna(data) or _texto(data) == '':
            erros['data_inicio_treinamento'] = 'data_inicio_treinamento ausente'
        else:
            try:
                parse_data(data)
            except Exception as e:
                erros['data_inicio_treinamento'] = f'Data inválida ({e}). Valor: {data}'

        if erros:
            valores = {c: _texto(row.get(c)) for c in CAMPOS_EDITAVEIS}
            valores['tipo'] = tipo
            problemas.append({
                'pos': pos,
                'linha': linha_excel(pos, row),
                'nome': nome,
                'valores': _valores_exibicao(row, valores),
                'erros': erros,
                'sugestoes': sugestoes,
            })
    return problemas


def _valores_exibicao(row, valores):
    data = row.get('data_inicio_treinamento')
    try:
        valores['data_inicio_treinamento'] = parse_data(data).isoformat()
    except Exception:
        valores['data_inicio_treinamento'] = _texto(data)
    return valores


def resumo_problemas(problemas):
    """Agrupa os problemas por mensagem (sem o valor variável) para o resumo no topo da tela."""
    contagem = {}
    for p in problemas:
        for campo, msg in p['erros'].items():
            chave = (campo, msg if campo != 'codigo_documento' or 'requer' in msg else 'Procedimento não encontrado')
            contagem[chave] = contagem.get(chave, 0) + 1
    return [{'campo': CAMPOS_EDITAVEIS.get(c, c), 'mensagem': m, 'qtd': q}
            for (c, m), q in sorted(contagem.items(), key=lambda kv: -kv[1])]


# ------------------------------------------------------------------ serialização (sessão)
def _serializa(valor):
    if pd.isna(valor):
        return None
    if isinstance(valor, datetime.datetime):
        return valor.date().isoformat() if valor.time() == datetime.time() else valor.isoformat(sep=' ')
    if isinstance(valor, datetime.date):
        return valor.isoformat()
    if isinstance(valor, datetime.time):
        return valor.strftime('%H:%M')
    if isinstance(valor, (int, float, str, bool)):
        return valor
    return str(valor)


def df_para_registros(df):
    """Lista de dicts JSON-safe, com o número da linha do Excel em ``__linha`` (quando ainda não houver)."""
    registros = []
    for pos, row in df.iterrows():
        reg = {c: _serializa(v) for c, v in row.items() if c != COL_LINHA}
        reg[COL_LINHA] = linha_excel(pos, row)
        registros.append(reg)
    return registros


def registros_para_df(registros):
    colunas = []
    for r in registros:
        for c in r:
            if c not in colunas:
                colunas.append(c)
    linhas = [[(pd.nan if r.get(c) is None else r.get(c)) for c in colunas] for r in registros]
    return pd.DataFrame(linhas, columns=colunas)


def aplicar_correcoes(registros, correcoes, ignorar):
    """Aplica as correções do usuário.

    ``correcoes``: ``{linha_excel: {campo: valor}}``; ``ignorar``: conjunto de linhas do Excel a descartar.
    Devolve a nova lista de registros (sem as linhas ignoradas).
    """
    novos = []
    for r in registros:
        linha = r.get(COL_LINHA)
        if linha in ignorar:
            continue
        r = dict(r)
        for campo, valor in correcoes.get(linha, {}).items():
            if campo not in CAMPOS_EDITAVEIS:
                continue
            valor = (valor or '').strip()
            r[campo] = valor if valor != '' else None
        novos.append(r)
    return novos
