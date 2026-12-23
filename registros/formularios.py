"""Leitura e geração do FOR.071 (RNC) e do FOR.134 (Plano de Ação).

A leitura usa openpyxl; a geração escreve direto no XML do template (mesma base do FOR.092), preservando
formatação, imagens, listas e fórmulas. Os campos são localizados pelos rótulos do próprio formulário.
"""
import base64
import io
import re
from datetime import date

from openpyxl import load_workbook
from openpyxl.styles.numbers import is_date_format

from procedures.services.controle_treinamento_service import ErroPlanilha, Planilha, col_para_num, serial_data
from registros import numeracao, plano
from registros.importacao import ErroImportacao, _data, _texto, norm
from registros.models import DetalheRNC, RegistroQualidade as R

PRIMEIRA_ACAO = 9
COLUNA_ID = "P"
COLUNAS_PLANO = {
    "numero": "B", "entrada": "C", "problema": "D", "lab": "E", "kpi": "F", "descricao": "G", "classificacao": "H",
    "status": "I", "prioridade": "J", "quem": "K", "prazo_inicial": "L", "prazo": "M", "comentarios": "N", "eficaz": "O",
}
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
# rótulo do formulário -> origem do FOR.164
ORIGEM_DO_FORM = {"Testes de Qualidade": "Qualidade"}
_MARCA = re.compile(r"\(([^()]*)\)(\s*)([^()]*)")


def rotulo(campo):
    if campo in ROTULOS_REG:
        return ROTULOS_REG[campo]
    return DetalheRNC._meta.get_field(campo).verbose_name


ROTULOS_REG = {
    "unidade": "Unidade", "data_abertura": "Data de abertura", "origem": "Origem", "descricao": "Descrição",
    "causa_raiz": "Causa raiz", "responsaveis_texto": "Responsável", "data_fechamento": "Data de fechamento",
    "ishikawa": "Ishikawa", "porques": "5 Porquês", "brainstorming": "Brainstorming",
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


def reconhecer(wb):
    rnc, plano_ws = _abas(wb)
    if rnc is not None:
        return "FOR071"
    if plano_ws is not None:
        return "FOR134"
    raise ErroImportacao("Formulário não reconhecido: envie um FOR.071 (RNC) ou FOR.134 (Plano de Ação).")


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


def _marcados(texto):
    return [m[2].strip() for m in _MARCA.findall(texto or "") if "x" in m[0].lower()]


def _marcar(texto, rotulos):
    alvo = {norm(r) for r in rotulos}

    def troca(m):
        dentro = m.group(1)
        meio = len(dentro) // 2
        vazio = " " * max(len(dentro), 1)
        novo = vazio[:meio] + "X" + vazio[meio + 1:] if norm(m.group(3)) in alvo else vazio
        return f"({novo}){m.group(2)}{m.group(3)}"

    return _MARCA.sub(troca, texto or "")


def _juntar(ws, refs):
    return "\n".join(l for r in refs for l in _linhas(_texto(ws[r].value)))


def _linhas(texto):
    return [l.strip() for l in (texto or "").split("\n") if l.strip()]


def _distribuir(refs, texto):
    linhas = _linhas(texto)
    if len(linhas) > len(refs):
        linhas = linhas[: len(refs) - 1] + ["\n".join(linhas[len(refs) - 1:])]
    return {ref: (linhas[i] if i < len(linhas) else "") for i, ref in enumerate(refs)}


def _ler_ferramentas(wb, avisos):
    out = {"ishikawa": {}, "porques": [], "brainstorming": {}}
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
    return out


def _ler_plano(ws, avisos):
    acoes = []
    for n in range(PRIMEIRA_ACAO, ws.max_row + 1):
        bruto = {c: ws[f"{col}{n}"].value for c, col in COLUNAS_PLANO.items()}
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
        item["eficaz"] = {norm(v): v for v, _ in plano.ComplementoAcao.EFICACIAS}.get(norm(item["eficaz"]), "")
        ident = _texto(ws[f"{COLUNA_ID}{n}"].value)
        item["id"] = int(float(ident)) if re.fullmatch(r"\d+(\.0)?", ident) else 0
        item["linha"] = n
        acoes.append(item)
    return acoes


def numero_do_texto(texto):
    """Número de registro contido num texto (nome do arquivo ou célula), ou ""."""
    m = re.search(r"(RNC|PA|GM|MOC|RG|A3|8D)?[\s\-_]*([A-Z]{3})[\s\-_.]+(\d{1,4})[\s\-_./]+((?:19|20)\d\d)", str(texto or ""), re.I)
    if not m:
        return ""
    return numeracao.formatar((m.group(1) or "PA").upper(), m.group(2).upper(), int(m.group(3)), int(m.group(4)))


def ler(dados: bytes, nome_arquivo: str):
    wb = _abrir(dados, data_only=True)
    formulario = reconhecer(wb)
    ws_rnc, ws_plano = _abas(wb)
    avisos, campos = [], {}
    if ws_rnc is not None:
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
        numero_interno = numero_do_texto(campos.pop("numero", ""))
        campos.update(_ler_ferramentas(wb, avisos))
    else:
        numero_interno = numero_do_texto(ws_plano["D5"].value)
    numero_arquivo = numero_do_texto(nome_arquivo)
    return {
        "formulario": formulario,
        "numero_interno": numero_interno,
        "numero_arquivo": numero_arquivo,
        "campos": campos,
        "acoes": _ler_plano(ws_plano, avisos) if ws_plano is not None else [],
        "area": _texto(ws_plano["D3"].value) if ws_plano is not None else "",
        "avisos": avisos,
    }


def validar_template(formulario, dados: bytes):
    Planilha(dados)
    if reconhecer(_abrir(dados)) != formulario:
        raise ErroImportacao("O arquivo não corresponde ao formulário escolhido.")


def _coluna_oculta(pl, aba):
    xml = pl.xml_aba(aba)
    p = pl.prefixo(xml)
    n = col_para_num(COLUNA_ID)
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


def _formatar_datas(pl, ws, refs):
    """Aplica formato de data onde o formulário deixou a célula como "Geral" (ex.: Data da Abertura)."""
    refs = [r for r in refs if not is_date_format(ws[r].number_format)]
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
            xf = xfs[atual]
            abertura = re.match(r"<[^>]*?(?=/?>)", xf).group(0)
            limpa = re.sub(r'\s(?:numFmtId|applyNumberFormat)="[^"]*"', "", abertura)
            novos.append(limpa + ' numFmtId="14" applyNumberFormat="1"' + xf[len(abertura):])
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


def _altura_das_linhas(pl, ws, linhas):
    """Aumenta a linha quando o texto não cabe (o Excel não ajusta a altura sozinho ao abrir)."""
    xml = pl.xml_aba(ws.title)
    p = pl.prefixo(xml)
    larguras = {"D": 45, "G": 60, "N": 30}  # caracteres que cabem por linha em cada coluna larga
    for n, linha in linhas.items():
        total = max(
            sum(len(parte) // cabem + 1 for parte in str(linha.get(col, "")).split("\n"))
            for col, cabem in larguras.items())
        if total < 2:
            continue
        altura = min(total * 13, 400)

        def ajusta(m):
            attrs = re.sub(r'\s(?:ht|customHeight)="[^"]*"', "", m.group(1))
            return f'<{p}row{attrs} ht="{altura}" customHeight="1">'

        xml = re.sub(r'<%srow\b([^>]*?\sr="%d"[^>]*?)(?<!/)>' % (p, n), ajusta, xml, count=1)
    pl._txt[pl.aba(ws.title)["parte"]] = xml


def _escrever_plano(pl, ws, registro, com_prioridade_sn):
    aba = ws.title
    cols = [*COLUNAS_PLANO.values()]
    linhas, datas = {}, []
    for n, (acao, comp) in enumerate(plano.acoes_do_registro(registro), PRIMEIRA_ACAO):
        v = plano.valores(acao, comp)
        linha = {COLUNA_ID: acao.pk}
        for campo, col in COLUNAS_PLANO.items():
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
    estilos = {c: pl.celula_info(aba, PRIMEIRA_ACAO, c)[0] for c in cols}
    # A coluna B já vem numerada no formulário: só é sobrescrita onde há ação.
    pl.escrever_aba(aba, PRIMEIRA_ACAO, [*cols[1:], COLUNA_ID], linhas, estilos)
    _formatar_datas(pl, ws, datas)
    _altura_das_linhas(pl, ws, linhas)
    _coluna_oculta(pl, aba)


def gerar(template, registro) -> bytes:
    dados = base64.b64decode(template.arquivo_base64 or "")
    if not dados:
        raise ErroPlanilha("O template não tem arquivo.")
    wb = _abrir(dados)
    ws_rnc, ws_plano = _abas(wb)
    pl = Planilha(dados)
    if template.formulario == "FOR071":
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
    if ws_plano is not None:
        _escrever(pl, ws_plano.title, {"D5": registro.numero})
        _escrever_plano(pl, ws_plano, registro, template.formulario == "FOR071")
    return pl.salvar()
