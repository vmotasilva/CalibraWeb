"""Leitura e geração dos formulários FOR.071, FOR.134, FOR.135, FOR.137 (outros.py), A3 (a3.py), MOC (moc.py)
e 8D (d8.py).

A leitura usa openpyxl; a geração escreve direto no XML do template (mesma base do FOR.092), preservando
formatação, imagens, listas e fórmulas. Os campos são localizados pelos rótulos do próprio formulário.
"""
import base64
import io
import re
from datetime import date

from openpyxl import load_workbook
from openpyxl.styles.numbers import is_date_format
from openpyxl.utils import get_column_letter

from procedures.services.controle_treinamento_service import ErroPlanilha, Logico, Planilha, col_para_num, serial_data
from registros import a3, d8, moc, numeracao, outros, plano
from registros.campos import _MARCA, marcados as _marcados, marcar
from registros.importacao import ErroImportacao, _data, _texto, norm
from registros.models import DetalheRNC, RegistroQualidade as R

PRIMEIRA_ACAO = 9
# cabeçalho do plano de ação (linha 8) -> campo; cada formulário tem a sua ordem de colunas
CABECALHOS = [
    ("no acao", "numero"), ("check list", "entrada"), ("input", "entrada"), ("referencia", "referencia"),
    ("problema", "problema"), ("lab", "lab"), ("kpi", "kpi"), ("descricao", "descricao"),
    ("classificacao", "classificacao"), ("situacao da mudanca", "momento"), ("status", "status"),
    ("priorida", "prioridade"), ("quem", "quem"), ("comentarios", "comentarios"), ("acao eficaz", "eficaz"),
]
TIPO_DO_FORM = {"FOR071": "RNC", "FOR137": "GESTAO_MUDANCA", "FOR135": "REVISAO_GERENCIAL", "FOR114": "A3", "MOC": "MOC", "FOR106": "8D"}
# campo -> (início do rótulo, coluna do valor)
ROTULOS_RNC = {
    "unidade": ("unidade", "C"), "numero": ("no da rnc", "C"), "data_abertura": ("data da abertura", "G"),
    "origem": ("origem", "C"), "classificacao": ("classificacao", "C"), "requisito": ("requerimento", "C"),
    "descricao": ("descricao da nao conformidade", "C"), "evidencia": ("evidencia da nao conformidade", "C"),
    "frequencia": ("frequencia", "C"), "risco": ("risco", "C"), "causa_raiz": ("causa raiz", "C"),
    "contencao": ("acao de contencao", "C"), "disposicao": ("acao sobre a nao conformidade", "C"),
    "eficacia": ("analise critica da eficacia", "C"), "evidencia_implementacao": ("evidencia da implementacao", "C"),
    "responsaveis_texto": ("responsavel", "C"), "data_fechamento": ("data do fechamento", "G"),
}
MARCACOES = {
    "classificacao": DetalheRNC.CLASSIFICACOES, "frequencia": DetalheRNC.FREQUENCIAS, "risco": DetalheRNC.RISCOS,
    "disposicao": DetalheRNC.DISPOSICOES, "eficacia": DetalheRNC.EFICACIAS,
}
CAMPOS_REGISTRO = ["unidade", "data_abertura", "origem", "descricao", "causa_raiz", "responsaveis_texto", "data_fechamento"]
CAMPOS_DETALHE = [
    "classificacao", "requisito", "evidencia", "frequencia", "risco", "contencao", "disposicao", "eficacia",
    "evidencia_implementacao",
]
ISHIKAWA = [("materiais", "Materiais"), ("metodo", "Método"), ("mao_de_obra", "Mão de obra"),
            ("materia_prima", "Matéria-prima"), ("meio_ambiente", "Meio ambiente"), ("medida", "Medida"),
            ("problema", "Problema")]
CAIXAS = {
    "materiais": ["C7", "D10", "E13", "F16"], "metodo": ["N7", "P10", "R13", "S16"],
    "mao_de_obra": ["AB7", "AD10", "AF13", "AG16"], "materia_prima": ["F23", "E26", "D29", "G20"],
    "meio_ambiente": ["S23", "R26", "Q29", "T20"], "medida": ["AF23", "AE26", "AD29", "AG20"], "problema": ["AU14"],
}
BLOCOS_PORQUES = [(4, 7, 13), (None, 16, 22), (None, 25, 31)]  # (linha do problema, 1º porquê, causa)
PARTICIPANTES = [f"{c}{n}" for c in ("C", "K", "S") for n in range(4, 11)]
IDEIAS = [f"C{n}" for n in range(14, 44)]
LINHAS_PARETO = range(6, 13)  # B = causa, C = ocorrências; o % do modelo é fórmula
# rótulo do formulário -> origem do FOR.164
ORIGEM_DO_FORM = {"Testes de Qualidade": "Qualidade"}


def rotulo(campo):
    if campo in ROTULOS_REG:
        return ROTULOS_REG[campo]
    if campo in outros.ROTULOS:
        return outros.ROTULOS[campo]
    return DetalheRNC._meta.get_field(campo).verbose_name


ROTULOS_REG = {
    "unidade": "Unidade", "data_abertura": "Data de abertura", "origem": "Origem", "descricao": "Descrição",
    "causa_raiz": "Causa raiz", "responsaveis_texto": "Responsável", "data_fechamento": "Data de fechamento",
    "ishikawa": "Ishikawa", "porques": "5 Porquês", "brainstorming": "Brainstorming", "pareto": "Gráfico de Pareto",
}


def _abrir(dados, **kw):
    try:
        return load_workbook(io.BytesIO(dados), **kw)
    except Exception:
        raise ErroImportacao("O arquivo enviado não é uma planilha .xlsx válida.")


def _abas(wb):
    """(aba da RNC ou None, aba do plano ou None)."""
    rnc = plano_ws = None
    for ws in wb.worksheets:
        if rnc is None and any(norm(ws.cell(n, 2).value).startswith("no da rnc") for n in range(1, 15)):
            rnc = ws
        elif plano_ws is None and "mpress" not in ws.title and norm(ws["B8"].value).startswith("no acao"):
            plano_ws = ws
    return rnc, plano_ws


def colunas_do_plano(ws):
    """({campo: coluna}, coluna do identificador oculto, logo depois da última)."""
    colunas, ultima = {}, 1
    for cel in ws[PRIMEIRA_ACAO - 1]:
        titulo = norm(cel.value)
        if not titulo:
            continue
        if "deadline" in titulo:
            campo = "prazo_inicial" if "1 deadline" in titulo else "prazo"
        else:
            campo = next((c for inicio, c in CABECALHOS if titulo.startswith(inicio)), None)
        if campo:
            colunas.setdefault(campo, cel.column_letter)
            ultima = max(ultima, cel.column)
    return colunas, get_column_letter(ultima + 1)


def reconhecer(wb):
    if a3.reconhece(wb):
        return "FOR114"
    if moc.reconhece(wb):
        return "MOC"
    if d8.reconhece(wb):
        return "FOR106"
    formulario, _ = outros.aba_principal(wb)
    if formulario:
        return formulario
    rnc, plano_ws = _abas(wb)
    if rnc is not None:
        return "FOR071"
    if plano_ws is not None:
        return "FOR134"
    raise ErroImportacao("Formulário não reconhecido: envie um FOR.071, FOR.134, FOR.135, FOR.137, FOR.106 (8D), FOR.114 (A3) ou MOC.")


def _celulas_rnc(ws):
    achados = {}
    for n in range(1, 45):
        for col in (2, 6):
            titulo = norm(ws.cell(n, col).value)
            if not titulo:
                continue
            for campo, (inicio, destino) in ROTULOS_RNC.items():
                na_coluna = "F" if destino == "G" else "B"
                if campo not in achados and titulo.startswith(inicio) and na_coluna == "BF"[col == 6]:
                    achados[campo] = f"{destino}{n}"
    return achados


def _marcar(texto, rotulos):
    return marcar(texto, rotulos, norm)


def _juntar(ws, refs):
    return "\n".join(l for r in refs for l in _linhas(_texto(ws[r].value)))


def _linhas(texto):
    return [l.strip() for l in (texto or "").split("\n") if l.strip()]


def _distribuir(refs, texto):
    linhas = _linhas(texto)
    if len(linhas) > len(refs):
        linhas = linhas[: len(refs) - 1] + ["\n".join(linhas[len(refs) - 1:])]
    return {ref: (linhas[i] if i < len(linhas) else "") for i, ref in enumerate(refs)}


def _celulas_pareto(itens):
    """Da maior para a menor; o que não cabe nas linhas do modelo é somado em "Outros"."""
    ordenados = sorted(itens, key=lambda i: -i[1])
    if len(ordenados) > len(LINHAS_PARETO):
        corte = len(LINHAS_PARETO) - 1
        ordenados = ordenados[:corte] + [["Outros", sum(i[1] for i in ordenados[corte:])]]
    celulas = {}
    for posicao, n in enumerate(LINHAS_PARETO):
        celulas[f"B{n}"], celulas[f"C{n}"] = ordenados[posicao] if posicao < len(ordenados) else ("", "")
    return celulas


def _ler_ferramentas(wb, avisos):
    out = {"ishikawa": {}, "porques": [], "brainstorming": {}, "pareto": []}
    nomes = {norm(w.title): w for w in wb.worksheets}
    ws = nomes.get("diagrama de ishikawa")
    if ws is not None:
        out["ishikawa"] = {k: v for k, v in ((k, _juntar(ws, refs)) for k, refs in CAIXAS.items()) if v}
    ws = nomes.get("5 porques")
    if ws is not None:
        for linha_prob, inicio, linha_causa in BLOCOS_PORQUES:
            bloco = {
                "problema": _texto(ws[f"D{linha_prob}"].value) if linha_prob else "",
                "itens": [[_texto(ws[f"D{n}"].value), _texto(ws[f"E{n}"].value)] for n in range(inicio, inicio + 5)],
                "causa": _texto(ws[f"C{linha_causa}"].value),
            }
            if bloco["problema"] or bloco["causa"] or any(p or r for p, r in bloco["itens"]):
                out["porques"].append(bloco)
    ws = nomes.get("brainstorming")
    if ws is not None:
        dados = {"participantes": _juntar(ws, PARTICIPANTES), "problema": _texto(ws["B12"].value),
                 "ideias": _juntar(ws, IDEIAS)}
        out["brainstorming"] = {k: v for k, v in dados.items() if v}
    ws = nomes.get("grafico de pareto")
    if ws is not None:
        for n in LINHAS_PARETO:
            causa, total = _texto(ws[f"B{n}"].value), ws[f"C{n}"].value
            if causa and not re.fullmatch(r"exemplo \d+", norm(causa)):  # as linhas do modelo não são dados
                out["pareto"].append([causa, int(total) if isinstance(total, (int, float)) else 0])
    return out


def _ler_plano(ws, avisos):
    acoes = []
    colunas, coluna_id = colunas_do_plano(ws)
    for n in range(PRIMEIRA_ACAO, ws.max_row + 1):
        bruto = {c: ws[f"{colunas[c]}{n}"].value if c in colunas else None for c in plano.CAMPOS}
        if not (_texto(bruto["descricao"]) or _texto(bruto["problema"])):
            continue
        item = {c: _texto(bruto[c]) for c in plano.CAMPOS}
        item["descricao"] = item["descricao"] or item["problema"]
        item["numero"] = re.sub(r"\.0$", "", item["numero"])
        for campo in ("prazo_inicial", "prazo"):
            item[campo], aviso = _data(bruto[campo])
            if aviso and not item[campo]:
                avisos.append(f"Ação {item['numero']}, {plano.ROTULOS[campo]}: {aviso}")
        status = norm(item["status"])
        item["status"] = next(
            (r for r in [*plano.SITUACAO_ROTULO.values(), plano.COMPLETA, plano.CANCELADA] if norm(r) == status), "")
        if status and not item["status"]:
            avisos.append(f"Ação {item['numero']}: status não reconhecido.")
        item["prioridade"] = {"s": "S", "y": "S", "n": "N"}.get(norm(item["prioridade"]), "")
        item["classificacao"] = {"preventiva": "Preventiva", "corretiva": "Corretiva"}.get(norm(item["classificacao"]), "")
        item["momento"] = {norm(v): v for v in outros.MOMENTOS}.get(norm(item["momento"]), "")
        item["eficaz"] = {norm(v): v for v, _ in plano.ComplementoAcao.EFICACIAS}.get(norm(item["eficaz"]), "")
        ident = _texto(ws[f"{coluna_id}{n}"].value)
        item["id"] = int(float(ident)) if re.fullmatch(r"\d+(\.0)?", ident) else 0
        item["linha"] = n
        acoes.append(item)
    return acoes


def numero_do_texto(texto, prefixo="PA"):
    """Número de registro contido num texto (nome do arquivo ou célula), ou ""."""
    if m := re.search(r"\b([A-Z]{3})[\s\-_]+A3[\s\-_]+(\d{1,4})[\s\-_./]+((?:19|20)\d\d)", str(texto or ""), re.I):
        return numeracao.formatar("A3", m.group(1).upper(), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(RNC|PA|GM|MOC|RG|A3|8D)?[\s\-_]*([A-Z]{3})[\s\-_.]+(\d{1,4})[\s\-_./]+((?:19|20)\d\d)", str(texto or ""), re.I)
    if not m:
        return ""
    return numeracao.formatar((m.group(1) or prefixo).upper(), m.group(2).upper(), int(m.group(3)), int(m.group(4)))


def ler(dados: bytes, nome_arquivo: str):
    wb = _abrir(dados, data_only=True)
    formulario = reconhecer(wb)
    ws_rnc, ws_plano = _abas(wb)
    avisos, campos = [], {}
    prefixo = numeracao.PREFIXO_DO_TIPO.get(TIPO_DO_FORM.get(formulario), "PA")
    acoes = None
    rotulos_status = [*plano.SITUACAO_ROTULO.values(), plano.COMPLETA, plano.CANCELADA]
    if formulario == "FOR114":
        campos, numero = a3.ler(wb, avisos)
        numero_interno = numero_do_texto(numero, prefixo)
        acoes = a3.ler_plano(wb, avisos, rotulos_status)
    elif formulario == "FOR106":
        campos, numero = d8.ler(wb, avisos)
        numero_interno = numero_do_texto(numero, prefixo)
        acoes = d8.ler_plano(wb, avisos, rotulos_status)
    elif formulario == "MOC":
        campos, numero = moc.ler(wb, avisos, outros.chave_pergunta)
        numero_interno = numero_do_texto(numero, prefixo)
        acoes = moc.ler_plano(wb, avisos, rotulos_status)
    elif formulario in outros.CAMPOS:
        _, ws = outros.aba_principal(wb)
        campos = outros.ler_campos(ws, formulario, avisos, _marcados)
        numero_interno = numero_do_texto(campos.pop("numero", ""), prefixo)
        if formulario == "FOR137":
            campos["checklist"] = outros.ler_checklist(wb, avisos)
    elif ws_rnc is not None:
        for campo, ref in _celulas_rnc(ws_rnc).items():
            bruto = ws_rnc[ref].value
            if campo in ("data_abertura", "data_fechamento"):
                campos[campo], aviso = _data(bruto)
                if aviso:
                    avisos.append(f"{rotulo(campo)}: {aviso}")
            elif campo in MARCACOES:
                por_rotulo = {norm(r): v for v, r in MARCACOES[campo]}
                marcas = [por_rotulo[norm(m)] for m in _marcados(_texto(bruto)) if norm(m) in por_rotulo]
                if len(marcas) > 1:
                    avisos.append(f"{rotulo(campo)}: mais de uma opção marcada.")
                campos[campo] = marcas[0] if len(marcas) == 1 else ""
            elif campo == "origem":
                campos[campo] = " / ".join(ORIGEM_DO_FORM.get(m, m) for m in _marcados(_texto(bruto)))[:60]
            else:
                campos[campo] = _texto(bruto)
        numero_interno = numero_do_texto(campos.pop("numero", ""), prefixo)
        campos.update(_ler_ferramentas(wb, avisos))
    else:
        numero_interno = numero_do_texto(ws_plano["D5"].value)
    numero_arquivo = numero_do_texto(nome_arquivo, prefixo)
    if acoes is None:
        acoes = _ler_plano(ws_plano, avisos) if ws_plano is not None else []
    else:
        for item in acoes:
            for campo in plano.CAMPOS:
                item.setdefault(campo, "")
            item["id"] = int(float(item["id"])) if re.fullmatch(r"\d+(\.0)?", item["id"]) else 0
    return {
        "formulario": formulario,
        "numero_interno": numero_interno,
        "numero_arquivo": numero_arquivo,
        "campos": campos,
        "acoes": acoes,
        "area": _texto(ws_plano["D3"].value) if ws_plano is not None else "",
        "avisos": avisos,
    }


def perguntas_do_template(template):
    dados = base64.b64decode(template.arquivo_base64 or "")
    if not dados:
        return []
    wb = _abrir(dados)
    if template.formulario == "MOC":
        return moc.perguntas(wb, outros.chave_pergunta)
    return outros.perguntas(wb)


def validar_template(formulario, dados: bytes):
    Planilha(dados)
    if reconhecer(_abrir(dados)) != formulario:
        raise ErroImportacao("O arquivo não corresponde ao formulário escolhido.")


def _coluna_oculta(pl, aba, coluna):
    xml = pl.xml_aba(aba)
    p = pl.prefixo(xml)
    n = col_para_num(coluna)
    nova = f'<{p}col min="{n}" max="{n}" width="8" hidden="1" customWidth="1"/>'
    cols = re.search(r"<%scols>(.*?)</%scols>" % (p, p), xml, re.S)
    if cols:
        itens, inserido = [], False
        for col in re.findall(r"<%scol\b[^>]*?/>" % p, cols.group(1)):
            ini = int(re.search(r'\bmin="(\d+)"', col).group(1))
            fim = int(re.search(r'\bmax="(\d+)"', col).group(1))
            trocar = lambda a, b: re.sub(r'\bmax="\d+"', f'max="{b}"', re.sub(r'\bmin="\d+"', f'min="{a}"', col))
            if ini > n and not inserido:
                itens.append(nova)
                inserido = True
            if ini <= n <= fim:
                itens += ([trocar(ini, n - 1)] if ini < n else []) + [nova] + ([trocar(n + 1, fim)] if fim > n else [])
                inserido = True
            else:
                itens.append(col)
        if not inserido:
            itens.append(nova)
        xml = xml[: cols.start(1)] + "".join(itens) + xml[cols.end(1):]
    else:
        sd = re.search(r"<%ssheetData\b" % p, xml)
        xml = xml[: sd.start()] + f"<{p}cols>{nova}</{p}cols>" + xml[sd.start():]
    pl._txt[pl.aba(aba)["parte"]] = xml


def _escrever(pl, aba, celulas):
    """celulas: {"C5": valor}."""
    linhas = {}
    for ref, valor in celulas.items():
        col, n = re.match(r"([A-Z]+)(\d+)", ref).groups()
        linhas.setdefault(int(n), {})[col] = valor
    if linhas:
        pl.escrever_aba(aba, 1, [], linhas, {})


def _restilizar(pl, ws, refs, ajustar):
    """Troca o estilo das células por uma cópia ajustada (`ajustar` recebe e devolve o XML do estilo)."""
    if not refs:
        return
    estilos = pl.partes["xl/styles.xml"].decode("utf-8")
    bloco = re.search(r"<((?:\w+:)?)cellXfs\b[^>]*>(.*?)</\1cellXfs>", estilos, re.S)
    p = bloco.group(1)
    xfs = re.findall(r"<%sxf\b[^>]*?/>|<%sxf\b[^>]*?>.*?</%sxf>" % (p, p, p), bloco.group(2), re.S)
    novos, por_estilo = [], {}
    aba = ws.title
    xml = pl.xml_aba(aba)
    for ref in refs:
        cel = re.search(r'<(?:\w+:)?c r="%s"(?: s="(\d+)")?' % ref, xml)
        if not cel:
            continue
        atual = int(cel.group(1) or 0)
        if atual not in por_estilo:
            novos.append(ajustar(xfs[atual], p))
            por_estilo[atual] = len(xfs) + len(novos) - 1
        inicio = cel.group(0).split(" s=")[0]
        xml = xml[: cel.start()] + f'{inicio} s="{por_estilo[atual]}"' + xml[cel.end():]
    if not novos:
        return
    total = len(xfs) + len(novos)
    corpo = bloco.group(2) + "".join(novos)
    estilos = estilos[: bloco.start()] + f'<{p}cellXfs count="{total}">{corpo}</{p}cellXfs>' + estilos[bloco.end():]
    pl.partes["xl/styles.xml"] = estilos.encode("utf-8")
    pl._txt[pl.aba(aba)["parte"]] = xml


def _estilo_de_data(xf, p):
    abertura = re.match(r"<[^>]*?(?=/?>)", xf).group(0)
    limpa = re.sub(r'\s(?:numFmtId|applyNumberFormat)="[^"]*"', "", abertura)
    return limpa + ' numFmtId="14" applyNumberFormat="1"' + xf[len(abertura):]


def _estilo_com_quebra(xf, p):
    abertura = re.match(r"<[^>]*?(?=/?>)", xf).group(0)
    resto = xf[len(abertura):]
    alinhamento = re.search(r"<%salignment\b[^>]*?/>" % p, resto)
    atributos = re.sub(r'\swrapText="[^"]*"', "", alinhamento.group(0)[len(p) + 10:-2]) if alinhamento else ' vertical="top"'
    novo = f'<{p}alignment{atributos.rstrip()} wrapText="1"/>'
    abertura = re.sub(r'\sapplyAlignment="[^"]*"', "", abertura) + ' applyAlignment="1"'
    if alinhamento:
        return abertura + resto.replace(alinhamento.group(0), novo)
    if resto == "/>":
        return f"{abertura}>{novo}</{p}xf>"
    return abertura + ">" + novo + resto[1:]


def _formatar_datas(pl, ws, refs):
    """Aplica formato de data onde o formulário deixou a célula como "Geral" (ex.: Data da Abertura)."""
    _restilizar(pl, ws, [r for r in refs if not is_date_format(ws[r].number_format)], _estilo_de_data)


def _mesclar(pl, ws, faixas):
    """Mescla faixas que o formulário em branco deixou soltas (o texto centralizado ficaria cortado)."""
    usadas = {c for f in ws.merged_cells.ranges for linha in ws[f.coord] for c in (x.coordinate for x in linha)}
    novas = [f for f in faixas if not any(x.coordinate in usadas for linha in ws[f] for x in linha)]
    if not novas:
        return
    xml = pl.xml_aba(ws.title)
    p = pl.prefixo(xml)
    itens = "".join(f'<{p}mergeCell ref="{f}"/>' for f in novas)
    bloco = re.search(r"<%smergeCells\b[^>]*>(.*?)</%smergeCells>" % (p, p), xml, re.S)
    if bloco:
        corpo = bloco.group(1) + itens
        total = corpo.count("mergeCell ")
        xml = xml[: bloco.start()] + f'<{p}mergeCells count="{total}">{corpo}</{p}mergeCells>' + xml[bloco.end():]
    else:
        fim = xml.index(f"</{p}sheetData>") + len(f"</{p}sheetData>")
        xml = xml[:fim] + f'<{p}mergeCells count="{len(novas)}">{itens}</{p}mergeCells>' + xml[fim:]
    pl._txt[pl.aba(ws.title)["parte"]] = xml


def _altura_das_linhas(pl, ws, linhas, larguras):
    """Aumenta a linha quando o texto não cabe (o Excel não ajusta a altura sozinho ao abrir)."""
    xml = pl.xml_aba(ws.title)
    p = pl.prefixo(xml)
    for n, linha in linhas.items():
        total = max(
            sum(len(parte) // cabem + 1 for parte in str(linha.get(col, "")).split("\n"))
            for col, cabem in larguras.items())
        if total < 2:
            continue
        altura = min(total * 13, 400)

        def ajusta(m):
            atual = re.search(r'\sht="([\d.]+)"', m.group(1))
            if atual and float(atual.group(1)) >= altura:
                return m.group(0)  # a linha do formulário já é alta o bastante
            attrs = re.sub(r'\s(?:ht|customHeight)="[^"]*"', "", m.group(1))
            return f'<{p}row{attrs} ht="{altura}" customHeight="1">'

        xml = re.sub(r'<%srow\b([^>]*?\sr="%d"[^>]*?)(?<!/)>' % (p, n), ajusta, xml, count=1)
    pl._txt[pl.aba(ws.title)["parte"]] = xml


def _escrever_plano(pl, ws, registro, com_prioridade_sn):
    aba = ws.title
    colunas, coluna_id = colunas_do_plano(ws)
    linhas, datas = {}, []
    for n, (acao, comp) in enumerate(plano.acoes_do_registro(registro), PRIMEIRA_ACAO):
        v = plano.valores(acao, comp)
        linha = {coluna_id: acao.pk}
        for campo, col in colunas.items():
            valor = v[campo]
            if not valor:
                continue
            if campo == "numero":
                valor = int(valor)
            elif campo in ("prazo_inicial", "prazo"):
                valor = serial_data(date.fromisoformat(valor))
                datas.append(f"{col}{n}")
            elif campo == "prioridade" and valor == "S" and not com_prioridade_sn:
                valor = "Y"
            linha[col] = valor
        linhas[n] = linha
    limpar = [col for campo, col in colunas.items() if campo != "numero"]  # o Nº já vem preenchido
    estilos = {c: pl.celula_info(aba, PRIMEIRA_ACAO, c)[0] for c in colunas.values()}
    pl.escrever_aba(aba, PRIMEIRA_ACAO, [*limpar, coluna_id], linhas, estilos)
    _formatar_datas(pl, ws, datas)
    larguras = {colunas[c]: n for c, n in (("problema", 45), ("descricao", 60), ("comentarios", 30)) if c in colunas}
    _altura_das_linhas(pl, ws, linhas, larguras)
    _coluna_oculta(pl, aba, coluna_id)


def _gerar_ficha(pl, wb, formulario, registro):
    """FOR.137 / FOR.135: preenche o relatório e, no FOR.137, os checklists."""
    _, ws = outros.aba_principal(wb)
    dados = outros.ficha_do(registro).dados
    marca = {c.chave for c in outros.CAMPOS[formulario] if c.tipo == "marca"}
    datas_chave = {c.chave for c in outros.campos_da_ficha(formulario) if c.tipo == "data"} | {"data_abertura"}
    celulas, datas, alturas = {}, [], {}
    for chave, ref in outros.celulas(ws, formulario).items():
        if chave == "numero":
            valor = registro.numero
        elif chave == "unidade":
            valor = registro.unidade.nome
        elif chave in marca:
            modelo = _texto(ws[ref].value)
            escolhidos = []
            for v in dados.get(chave, "").split(" / "):
                if v.startswith("Outros:") and (lacuna := re.search(r"Outros:_+", modelo)):
                    detalhe = v.removeprefix("Outros:").strip()
                    v = f"Outros:__{detalhe}__" if detalhe else lacuna.group(0)
                    modelo = modelo.replace(lacuna.group(0), v)
                if v:
                    escolhidos.append(v)
            celulas[ref] = _marcar(modelo, escolhidos)
            continue
        else:
            valor = registro.data_abertura.isoformat() if chave == "data_abertura" else dados.get(chave, "")
        if chave in datas_chave and valor:
            valor = serial_data(date.fromisoformat(valor))
            datas.append(ref)
        celulas[ref] = valor
        col, n = re.match(r"([A-Z]+)(\d+)", ref).groups()
        if isinstance(valor, str) and (len(valor) > 90 or "\n" in valor):
            alturas.setdefault(int(n), {})[col] = valor
    _escrever(pl, ws.title, celulas)
    _formatar_datas(pl, ws, datas)
    cabem = 45 if formulario == "FOR135" else 110
    for n, linha in alturas.items():
        _altura_das_linhas(pl, ws, {n: linha}, {col: cabem for col in linha})
    respostas = dados.get("checklist", {})
    for aba, itens in outros.perguntas(wb) if respostas else []:
        celulas = {}
        for item in itens:
            resposta = respostas.get(item["chave"])
            if resposta:
                for r, col, _ in outros.RESPOSTAS:
                    celulas[f"{col}{item['linha']}"] = "x" if r == resposta["r"] else ""
                celulas[f"H{item['linha']}"] = resposta["obs"]
        _escrever(pl, aba, celulas)


def _escrever_abas(pl, wb, por_aba):
    """Como _escrever, para várias abas; datas viram número de série com formato de data."""
    for aba, celulas in por_aba.items():
        datas = [ref for ref, v in celulas.items() if isinstance(v, date)]
        _escrever(pl, aba, {ref: serial_data(v) if isinstance(v, date) else v for ref, v in celulas.items()})
        _formatar_datas(pl, wb[aba], datas)


def _escrever_plano_fixo(pl, wb, registro, modulo, aba):
    """Plano do A3 e do MOC: linhas fixas dentro do formulário."""
    acoes = plano.acoes_do_registro(registro)
    vagas = modulo.ULTIMA - modulo.PRIMEIRA + 1
    if len(acoes) > vagas:
        raise ErroPlanilha(f"O formulário tem {vagas} linhas de plano e o registro tem {len(acoes)} ações.")
    celulas, linhas = {}, {}
    for i, n in enumerate(range(modulo.PRIMEIRA, modulo.ULTIMA + 1)):
        acao, comp = acoes[i] if i < len(acoes) else (None, None)
        valores = plano.valores(acao, comp) if acao else {}
        linha = a3.linha_do_plano(valores, Logico) if modulo is a3 else moc.linha_do_plano(valores)
        linha[modulo.COLUNA_ID] = acao.pk if acao else ""
        celulas.update({f"{col}{n}": v for col, v in linha.items()})
        if acao:
            linhas[n] = linha
    _escrever_abas(pl, wb, {aba: celulas})
    colunas = modulo.COLUNAS
    if modulo is moc:
        _restilizar(pl, wb[aba], [f"{col}{n}" for n in linhas for col in colunas.values() if col != "F"],
                    _estilo_com_quebra)
    cabem = (("descricao", 45), ("comentarios", 25)) if modulo is a3 else (("descricao", 22), ("como", 22), ("problema", 22))
    _altura_das_linhas(pl, wb[aba], linhas, {colunas[c]: n for c, n in cabem})
    _coluna_oculta(pl, aba, modulo.COLUNA_ID)


def _ajustar_textos_do_a3(pl, ws):
    """Os quadros de texto do A3 herdam a fonte de título do formulário em branco: usa a dos dados, com quebra."""
    estilos = pl.partes["xl/styles.xml"].decode("utf-8")
    cel = re.search(r'<(?:\w+:)?c r="E5"(?: s="(\d+)")?', pl.xml_aba(ws.title))
    bloco = re.search(r"<((?:\w+:)?)cellXfs\b[^>]*>(.*?)</\1cellXfs>", estilos, re.S)
    p = bloco.group(1)
    xfs = re.findall(r"<%sxf\b[^>]*?/>|<%sxf\b[^>]*?>.*?</%sxf>" % (p, p, p), bloco.group(2), re.S)
    fonte = re.search(r'\sfontId="\d+"', xfs[int(cel.group(1) or 0)]) if cel else None

    def ajustar(xf, prefixo):
        if fonte:
            xf = re.sub(r'\sfontId="\d+"', fonte.group(0), xf, count=1)
        return _estilo_com_quebra(xf, prefixo)

    _restilizar(pl, ws, ["B8", "F11", "B19", "B32", "F44"], ajustar)


def _gerar_8d(pl, wb, registro):
    acoes = [(a, plano.valores(a, c)) for a, c in plano.acoes_do_registro(registro)]
    por_aba = d8.preencher(wb, registro, outros.ficha_do(registro).dados, acoes)
    _escrever_abas(pl, wb, por_aba)
    for aba, faixas in d8.quadros(wb).items():
        _mesclar(pl, wb[aba], faixas)
    for aba, celulas in por_aba.items():
        if aba.lower().startswith("d8"):
            continue  # caixas de marcação e rótulos: ficam como estão
        ws = wb[aba]
        textos = [ref for ref, v in celulas.items() if isinstance(v, str) and v.strip() not in ("", "Q:  \nA:")]
        _restilizar(pl, ws, textos, _estilo_com_quebra)
        # altura das linhas pelo texto mais longo (aproximação: um caractere por unidade de largura)
        linhas, larguras = {}, {}
        for ref in textos:
            col, n = re.match(r"([A-Z]+)(\d+)", ref).groups()
            if ref in ("A56", "Z18", "Z50"):
                continue
            largura = ws.column_dimensions[col].width if col in ws.column_dimensions else None
            linhas.setdefault(int(n), {})[col] = celulas[ref]
            larguras[col] = max(int(largura or 10), 8)
        _altura_das_linhas(pl, ws, linhas, larguras)
    for aba, colunas in d8.ocultas(wb).items():
        for coluna in colunas:
            _coluna_oculta(pl, aba, coluna)


def gerar(template, registro) -> bytes:
    dados = base64.b64decode(template.arquivo_base64 or "")
    if not dados:
        raise ErroPlanilha("O template não tem arquivo.")
    wb = _abrir(dados)
    ws_rnc, ws_plano = _abas(wb)
    pl = Planilha(dados)
    if template.formulario == "FOR106":
        _gerar_8d(pl, wb, registro)
        return pl.salvar()
    if template.formulario == "FOR114":
        ferramentas = getattr(registro, "rnc", None) or DetalheRNC(registro=registro)
        por_aba = a3.preencher(wb, registro, outros.ficha_do(registro).dados, ferramentas, Logico)
        nomes = {norm(w.title): w.title for w in wb.worksheets}
        if "grafico de pareto" in nomes and ferramentas.pareto:
            por_aba[nomes["grafico de pareto"]] = _celulas_pareto(ferramentas.pareto)
        _escrever_abas(pl, wb, por_aba)
        if (antes := nomes.get("antes x depois")) in por_aba:
            _restilizar(pl, wb[antes], [r for r, v in por_aba[antes].items() if v], _estilo_com_quebra)
        _escrever_plano_fixo(pl, wb, registro, a3, a3.ABA)
        _ajustar_textos_do_a3(pl, wb[a3.ABA])
        return pl.salvar()
    if template.formulario == "MOC":
        _escrever_abas(pl, wb, moc.preencher(wb, registro, outros.ficha_do(registro).dados, outros.chave_pergunta))
        _mesclar(pl, wb["Abertura"], [f"E{n}:K{n}" for n in range(22, 47, 2)])
        if "Aprovação" in wb.sheetnames:
            _restilizar(pl, wb["Aprovação"], ["B68"], _estilo_com_quebra)
        if moc.ABA_PLANO in wb.sheetnames:
            _escrever_plano_fixo(pl, wb, registro, moc, moc.ABA_PLANO)
        return pl.salvar()
    if template.formulario in outros.CAMPOS:
        _gerar_ficha(pl, wb, template.formulario, registro)
    elif template.formulario == "FOR071":
        detalhe = getattr(registro, "rnc", None) or DetalheRNC(registro=registro)
        celulas = {}
        for campo, ref in _celulas_rnc(ws_rnc).items():
            modelo = _texto(ws_rnc[ref].value)
            if campo == "numero":
                celulas[ref] = registro.numero
            elif campo == "unidade":
                celulas[ref] = registro.unidade.nome
            elif campo in ("data_abertura", "data_fechamento"):
                d = getattr(registro, campo)
                celulas[ref] = serial_data(d) if d else ""
            elif campo in MARCACOES:
                escolhido = dict(MARCACOES[campo]).get(getattr(detalhe, campo))
                celulas[ref] = _marcar(modelo, [escolhido] if escolhido else [])
            elif campo == "origem":
                origens = [o.strip() for o in registro.origem.split(" / ") if o.strip()]
                do_form = {ORIGEM_DO_FORM.get(m[2].strip(), m[2].strip()): m[2].strip() for m in _MARCA.findall(modelo)}
                marcas = [do_form.get(o, do_form.get("Outros", "Outros")) for o in origens]
                celulas[ref] = _marcar(modelo, marcas)
            elif campo in CAMPOS_REGISTRO:
                celulas[ref] = getattr(registro, campo)
            else:
                celulas[ref] = getattr(detalhe, campo)
        _escrever(pl, ws_rnc.title, celulas)
        refs = _celulas_rnc(ws_rnc)
        _formatar_datas(pl, ws_rnc, [
            refs[c] for c in ("data_abertura", "data_fechamento") if c in refs and getattr(registro, c)])
        nomes = {norm(w.title): w.title for w in wb.worksheets}
        if "diagrama de ishikawa" in nomes:
            celulas = {}
            for chave, refs in CAIXAS.items():
                if detalhe.ishikawa.get(chave):
                    celulas.update(_distribuir(refs, detalhe.ishikawa[chave]))
            _escrever(pl, nomes["diagrama de ishikawa"], celulas)
        if "5 porques" in nomes:
            celulas = {}
            for (linha_prob, inicio, linha_causa), bloco in zip(BLOCOS_PORQUES, detalhe.porques):
                if linha_prob:
                    celulas[f"D{linha_prob}"] = bloco.get("problema", "")
                for i, (pergunta, resposta) in enumerate(bloco.get("itens", [])[:5]):
                    celulas[f"D{inicio + i}"], celulas[f"E{inicio + i}"] = pergunta, resposta
                celulas[f"C{linha_causa}"] = bloco.get("causa", "")
            _escrever(pl, nomes["5 porques"], celulas)
        if "brainstorming" in nomes and detalhe.brainstorming:
            b = detalhe.brainstorming
            celulas = {**_distribuir(PARTICIPANTES, b.get("participantes")), **_distribuir(IDEIAS, b.get("ideias")),
                       "B12": b.get("problema", "")}
            _escrever(pl, nomes["brainstorming"], celulas)
        if "grafico de pareto" in nomes and detalhe.pareto:
            _escrever(pl, nomes["grafico de pareto"], _celulas_pareto(detalhe.pareto))
    if ws_plano is not None:
        if template.formulario not in outros.CAMPOS:  # nesses, o número do plano é fórmula do relatório
            _escrever(pl, ws_plano.title, {"D5": registro.numero})
        _escrever_plano(pl, ws_plano, registro, template.formulario != "FOR134")
    return pl.salvar()
