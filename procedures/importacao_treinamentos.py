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
import re
import unicodedata

from shared import planilha as pd

from procedures.models import Procedimento
from procedures.utils.name_matching import calcular_similaridade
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


LIMITE_PROPOSTA_FORTE = 0.85   # acima disto o sistema já preenche a matrícula proposta
LIMITE_PROPOSTA = 0.6          # acima disto o sistema sugere (botão "Usar")
COL_EXTERNO = '__externo'  # linha marcada pelo usuário como participante externo (não é colaborador)
COL_MATRICULA_OK = '__matricula_ok'  # usuário confirmou que a matrícula está certa apesar do nome divergente


def _norm_nome(s):
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode().upper()
    return ' '.join(re.sub(r'[^A-Z ]', ' ', s).split())


def nomes_compativeis(a, b):
    """Mesma pessoa? Aceita abreviações (nomes de um contido no outro, com 2+ palavras) ou alta similaridade."""
    na, nb = _norm_nome(a), _norm_nome(b)
    if not na or not nb:
        return True  # sem nome para comparar não há o que questionar
    ta, tb = set(na.split()), set(nb.split())
    menor = ta if len(ta) <= len(tb) else tb
    maior = tb if menor is ta else ta
    if len(menor) >= 2 and menor <= maior:
        return True
    return calcular_similaridade(na, nb) >= 0.8


def _norm_matricula(s):
    return '' if s is None else str(s).strip().upper()


def norm_cpf(s):
    """Só dígitos; CPF vindo como número no Excel perde zeros à esquerda, então completa até 11."""
    if s is None or (isinstance(s, float) and s != s):
        return ''
    if isinstance(s, float) and s.is_integer():
        s = int(s)
    d = ''.join(ch for ch in str(s) if ch.isdigit())
    return d.zfill(11) if 0 < len(d) < 11 and set(d) != {'0'} else ('' if set(d) <= {'0'} else d)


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
        self.colaboradores = []  # (colaborador, nome normalizado)
        for c in Colaborador.objects.all():
            mkey = _norm_matricula(c.matricula)
            self.colab_matricula[mkey] = c
            sem_zeros = mkey.lstrip('0')
            if sem_zeros and sem_zeros not in self.colab_matricula:
                self.colab_matricula[sem_zeros] = c
            cpf = norm_cpf(getattr(c, 'cpf', None))
            if cpf:
                self.colab_cpf[cpf] = c
            self.colaboradores.append((c, _norm_nome(c.nome_completo)))
        self.procedimentos = {}
        for p in Procedimento.objects.all():
            k = norm_codigo_proc(p.codigo)
            if k:
                self.procedimentos[k] = p
        self._cache_nome = {}

    def por_matricula(self, matricula):
        mkey = _norm_matricula(matricula)
        if mkey in self.colab_matricula:
            return self.colab_matricula[mkey]
        sem_zeros = mkey.lstrip('0')
        return self.colab_matricula.get(sem_zeros) if sem_zeros else None

    def por_cpf(self, cpf):
        k = norm_cpf(cpf)
        return self.colab_cpf.get(k) if k else None

    def melhor_por_nome(self, nome):
        """(colaborador, score) mais parecido com o nome informado, ou (None, 0)."""
        nn = _norm_nome(nome)
        if not nn:
            return None, 0.0
        if nn in self._cache_nome:
            return self._cache_nome[nn]
        melhor, score = None, 0.0
        for c, nc in self.colaboradores:
            sc = 1.0 if nc == nn else calcular_similaridade(nn, nc)
            if sc > score:
                melhor, score = c, sc
        if score < LIMITE_PROPOSTA_FORTE:  # abreviações ("CAMILA CARNEIRO"): vale se só um colaborador contém o nome
            contidos = [c for c, nc in self.colaboradores
                        if len(nn.split()) >= 2 and set(nn.split()) <= set(nc.split())]
            if len(contidos) == 1:
                melhor, score = contidos[0], LIMITE_PROPOSTA_FORTE
        self._cache_nome[nn] = (melhor, score)
        return melhor, score

    def achar_procedimento(self, codigo):
        return self.procedimentos.get(norm_codigo_proc(codigo))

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


def tipo_efetivo(valor, tem_codigo):
    """Tipo que a importação vai usar. Nem todo treinamento/reunião envolve procedimento:
    sem código é treinamento avulso (OUTRO); valores desconhecidos (ex.: a *área*) decidem pelo código."""
    t = _texto(valor).upper()
    if t not in TIPOS_VALIDOS:
        return 'PROCEDIMENTO' if tem_codigo else 'OUTRO'
    if t == 'PROCEDIMENTO' and not tem_codigo:
        return 'OUTRO'
    return t


def _sugerir_dados_procedimento(row, codigo):
    """Nome e revisão propostos para cadastrar um procedimento a partir do que a planilha traz."""
    nome = _texto(row.get('nome_procedimento'))
    titulo = _texto(row.get('titulo_treinamento'))
    base = nome or titulo
    revisao = _texto(row.get('numero_revisao'))
    m = re.search(r'[-–\s]*REV\.?\s*(\d+)\s*$', base, flags=re.I)
    if m:
        revisao = revisao or m.group(1).zfill(2)
        base = base[:m.start()]
    base = re.sub(r'^\s*' + re.escape(codigo) + r'\s*[-–:]\s*', '', base, flags=re.I).strip(' -–')
    revisao = revisao or '01'
    if revisao.isdigit():
        revisao = revisao.zfill(2)
    return base[:200], revisao[:10]


def validar_dataframe(df, criar_participante_externo=False, indices=None, procedimentos_novos=()):
    """Devolve a lista de problemas encontrados, um item por linha com erro.

    ``procedimentos_novos``: chaves normalizadas de códigos que o usuário decidiu cadastrar (contam como existentes).
    Cada item: ``{'pos', 'linha', 'nome', 'valores', 'erros': {campo: msg}, 'sugestoes': {campo: {...}},
    'confirmavel_matricula', 'proposta_matricula'}``.
    """
    indices = indices or Indices()
    novos = set(procedimentos_novos)
    problemas = []
    for pos, row in df.iterrows():
        erros, sugestoes = {}, {}
        proposta_matricula = False
        confirmavel = False
        valor_matricula = None

        # ---- colaborador: confronta matrícula x CPF x nome com o que existe no sistema
        matricula = _texto(row.get('matricula'))
        nome = _texto(row.get('nome_colaborador'))
        if nome.isdigit():  # "0" etc. não é nome de pessoa
            nome = ''
        cpf = row.get('cpf_colaborador')
        por_cpf = indices.por_cpf(cpf)
        por_nome, score_nome = indices.melhor_por_nome(nome)
        externo = row.get(COL_EXTERNO) is True  # participante externo: não se confronta com colaboradores
        proposto = None  # (colaborador, score, origem)
        if por_cpf is not None:
            proposto = (por_cpf, 1.0, 'CPF')
        elif por_nome is not None and score_nome >= LIMITE_PROPOSTA:
            proposto = (por_nome, score_nome, 'nome')
        if not externo:
            if not matricula:
                erros['matricula'] = 'Matrícula ausente'
                colaborador = None
            else:
                colaborador = indices.por_matricula(matricula)
            if colaborador is not None:
                if por_cpf is not None and por_cpf.pk != colaborador.pk and not row.get(COL_MATRICULA_OK):
                    erros['matricula'] = (f"A matrícula {matricula} pertence a {colaborador.nome_completo}, "
                                          f"mas o CPF informado pertence a {por_cpf.nome_completo}")
                    confirmavel = True
                elif por_cpf is None and nome and not row.get(COL_MATRICULA_OK) \
                        and not nomes_compativeis(nome, colaborador.nome_completo):
                    erros['matricula'] = (f"A matrícula {matricula} pertence a {colaborador.nome_completo}, "
                                          f"mas a planilha informa \"{nome}\"")
                    confirmavel = True
            elif por_cpf is not None:
                erros['matricula'] = f"Matrícula '{matricula or '—'}' não encontrada; o CPF informado pertence a {por_cpf.nome_completo}"
            elif matricula and not criar_participante_externo:
                erros['matricula'] = f"Matrícula '{matricula}' não encontrada no sistema"
            if 'matricula' in erros and proposto and str(proposto[0].matricula) != matricula:
                forte = proposto[1] >= LIMITE_PROPOSTA_FORTE
                sugestoes['matricula'] = {
                    'valor': str(proposto[0].matricula),
                    'rotulo': f"{proposto[0].nome_completo} (matrícula {proposto[0].matricula})",
                    'origem': 'CPF' if proposto[2] == 'CPF' else 'nome',
                    'forte': forte,
                }
                if forte and not confirmavel:
                    valor_matricula = str(proposto[0].matricula)  # o sistema já propõe o ajuste preenchido
                    proposta_matricula = True
            elif 'matricula' in erros and not confirmavel and not proposto:
                erros['matricula'] += (f' — nenhum colaborador parecido com "{nome}" encontrado' if nome
                                       else ' — sem CPF ou nome válido para localizar o colaborador')

        # ---- procedimento: opcional. Só se há código ele precisa existir (ou ser cadastrado)
        codigo = _texto(row.get('codigo_documento'))
        tipo = tipo_efetivo(row.get('tipo'), bool(codigo))
        titulo = _texto(row.get('titulo_treinamento'))[:200]
        procedimento = None
        if tipo == 'PROCEDIMENTO':
            chave = norm_codigo_proc(codigo)
            procedimento = indices.achar_procedimento(codigo)
            if not procedimento and chave not in novos:
                erros['codigo_documento'] = f'Procedimento {codigo} não cadastrado'
                parecidos = indices.procedimentos_parecidos(codigo)
                if parecidos:
                    sugestoes['codigo_documento'] = {'valor': parecidos[0], 'rotulo': 'Parecidos: ' + ', '.join(parecidos)}
            procedimento = procedimento or (chave in novos)
        if not procedimento and not titulo:
            erros['titulo_treinamento'] = 'Treinamento sem procedimento requer título (titulo_treinamento)'

        # ---- data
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
            if valor_matricula:
                valores['matricula'] = valor_matricula
            try:
                valores['data_inicio_treinamento'] = parse_data(data).isoformat()
            except Exception:
                valores['data_inicio_treinamento'] = _texto(data)
            problemas.append({
                'pos': pos, 'linha': linha_excel(pos, row), 'nome': nome, 'valores': valores,
                'erros': erros, 'sugestoes': sugestoes,
                'confirmavel_matricula': confirmavel, 'proposta_matricula': proposta_matricula,
                'externo': externo,
                # pode ser externo quando não há colaborador correspondente (matrícula ausente/inexistente)
                'pode_externo': externo or ('matricula' in erros and not confirmavel),
            })
    return problemas


def procedimentos_pendentes(df, indices, decisoes=None):
    """Códigos de procedimento citados na planilha e ainda não cadastrados, agrupados, com proposta de cadastro.

    ``decisoes``: ``{chave: {'acao','nome','revisao'}}`` já escolhidas pelo usuário (substituem a proposta)."""
    decisoes = decisoes or {}
    grupos = {}
    for pos, row in df.iterrows():
        codigo = _texto(row.get('codigo_documento'))
        if tipo_efetivo(row.get('tipo'), bool(codigo)) != 'PROCEDIMENTO' or indices.achar_procedimento(codigo):
            continue
        chave = norm_codigo_proc(codigo)
        g = grupos.get(chave)
        if g is None:
            nome, rev = _sugerir_dados_procedimento(row, codigo)
            d = decisoes.get(chave, {})
            g = grupos[chave] = {'chave': chave, 'codigo': codigo.upper(), 'nome': d.get('nome') or nome,
                                 'revisao': d.get('revisao') or rev, 'acao': d.get('acao') or 'cadastrar',
                                 'linhas': [], 'titulo': _texto(row.get('titulo_treinamento'))}
        g['linhas'].append(linha_excel(pos, row))
    return sorted(grupos.values(), key=lambda g: -len(g['linhas']))


def criar_procedimentos_novos(novos):
    """Cadastra os procedimentos aprovados pelo usuário (``{chave: {'codigo','nome','revisao'}}``)."""
    criados = 0
    for d in novos.values():
        _obj, novo = Procedimento.objects.get_or_create(
            codigo=d['codigo'], defaults={'nome': d.get('nome') or d['codigo'], 'numero_revisao': d.get('revisao') or '01'})
        criados += int(novo)
    return criados


def resumo_problemas(problemas):
    """Agrupa os problemas por tipo para o resumo no topo da tela."""
    contagem = {}
    for p in problemas:
        for campo, msg in p['erros'].items():
            if campo == 'matricula':
                msg = 'Matrícula divergente do nome' if p['confirmavel_matricula'] else 'Matrícula não encontrada / ausente'
            elif campo == 'codigo_documento':
                msg = 'Procedimento não cadastrado'
            contagem[(campo, msg)] = contagem.get((campo, msg), 0) + 1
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
            if campo == 'externo':
                r[COL_EXTERNO] = bool(valor)
                continue
            if campo == 'matricula_ok':
                r[COL_MATRICULA_OK] = bool(valor)
                continue
            if campo not in CAMPOS_EDITAVEIS:
                continue
            valor = (valor or '').strip()
            r[campo] = valor if valor != '' else None
        novos.append(r)
    return novos
