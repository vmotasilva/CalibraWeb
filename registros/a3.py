"""FOR.114 (A3 - Método para Solução de Problemas).

A aba "A3" tem células fixas; o plano de ação fica na própria aba (15 linhas, sem número de ação) e as
ferramentas de causa raiz em abas próprias. Gráficos, Pareto, check list e fotos não são importados.
"""
from datetime import date

from registros.campos import Campo
from registros.importacao import _data, _texto, norm

ABA = "A3"
GRUPO = "A3"
FERRAMENTAS = {
    "Fluxograma": "G5", "Brainstorming": "G6", "Diagrama de Ishikawa": "G7", "5 Porquês": "K5",
    "Gráfico de Pareto": "K6", "Check List": "K7", "Gráfico Geral": "M5", "Carta de Tendência": "M6",
    "Antes x Depois": "M7",
}
_C = lambda chave, ref, titulo, tipo="area", **kw: (Campo(chave, (), f"{titulo}", tipo, grupo=GRUPO, **kw), ref)
_CELULAS = [
    _C("a3_lider", "E5", "Líder do projeto", "texto"),
    _C("a3_participantes", "C6", "Participantes", "texto"),
    _C("a3_historico", "B8", "Histórico / importância"),
    _C("a3_observacoes", "F11", "Observações importantes"),
    _C("a3_ferramentas", None, "Ferramentas da qualidade utilizadas", "marca", opcoes=tuple(FERRAMENTAS)),
    _C("a3_definir", "B19", "D. Definir"),
    _C("a3_medir", "B32", "M. Medir (estado atual)"),
    _C("a3_controle", "F44", "C. Controle (resultados)"),
]
CAMPOS = [c for c, _ in _CELULAS]
JSONS = ("ishikawa", "porques", "brainstorming")

# plano de ação: linhas e colunas fixas; "eficaz" ocupa três caixas de seleção
PRIMEIRA, ULTIMA = 28, 42
COLUNAS = {"descricao": "F", "status": "G", "prioridade": "H", "quem": "I", "prazo_inicial": "J", "prazo": "K",
           "comentarios": "L"}
EFICAZ = {"M": "Eficaz", "N": "Não Eficaz", "O": "Parcialmente Eficaz"}
COLUNA_ID = "P"


def reconhece(wb):
    return ABA in wb.sheetnames and norm(wb[ABA]["B4"].value).startswith("a3 n")


def numero_do_a3(texto):
    """O formulário escreve o número como SIGLA-A3-NNN-AAAA."""
    partes = [p for p in _texto(texto).replace("/", "-").replace(".", "-").split("-") if p.strip()]
    if len(partes) == 4 and partes[1].strip().upper() == "A3" and partes[2].strip().isdigit() and partes[3].strip().isdigit():
        return f"A3-{partes[0].strip().upper()}-{int(partes[2]):03d}/{int(partes[3])}"
    return ""


def numero_para_o_formulario(numero):
    prefixo, _, resto = numero.partition("-")
    sigla, _, seq = resto.partition("-")
    return f"{sigla}-{prefixo}-{seq.replace('/', '-')}" if prefixo == "A3" and seq else numero


def _aba(wb, inicio):
    return next((ws for ws in wb.worksheets if norm(ws.title).startswith(inicio)), None)


def _caixas_ishikawa(ws):
    """{chave: [células]} pelas caixas mescladas (2 linhas x 7 colunas), em 3 colunas acima e 3 abaixo."""
    caixas = sorted(
        (f.min_row, f.min_col, f.start_cell.coordinate) for f in ws.merged_cells.ranges
        if f.max_row - f.min_row == 1 and f.max_col - f.min_col == 6 and 7 <= f.min_row <= 30
    )
    saida = {}
    for acima, chaves in ((True, ("materiais", "metodo", "mao_de_obra")),
                          (False, ("materia_prima", "meio_ambiente", "medida"))):
        metade = sorted(((c, l, ref) for l, c, ref in caixas if (l < 19) == acima))
        por_grupo = len(metade) // 3
        for i, chave in enumerate(chaves):
            grupo = sorted(metade[i * por_grupo:(i + 1) * por_grupo], key=lambda x: x[1])
            saida[chave] = [ref for _, _, ref in grupo]
    saida["problema"] = ["AT14"]
    return saida


def _linha_do_rotulo(ws, rotulo, coluna="B"):
    return next((n for n in range(1, 40) if norm(ws[f"{coluna}{n}"].value).startswith(rotulo)), None)


def _celulas_brainstorming(ws):
    p, prob, ideias = (_linha_do_rotulo(ws, r) for r in ("participantes", "problema", "ideias"))
    if not (p and prob and ideias):
        return None
    return {
        "participantes": [f"{c}{n}" for c in ("C", "K", "S") for n in range(p + 1, prob)],
        "problema": [f"B{prob + 1}"],
        "ideias": [f"C{n}" for n in range(ideias + 1, ideias + 31)],
    }


def _blocos_porques(ws):
    return [n for n in range(1, ws.max_row + 1) if norm(ws[f"C{n}"].value).startswith("1 por que")]


def _juntar(ws, refs):
    return "\n".join(l.strip() for r in refs for l in _texto(ws[r].value).split("\n") if l.strip())


def _ler_ferramentas(wb):
    out = {"ishikawa": {}, "porques": [], "brainstorming": {}}
    if (ws := _aba(wb, "diagrama de ishikawa")) is not None:
        out["ishikawa"] = {k: v for k, v in ((k, _juntar(ws, r)) for k, r in _caixas_ishikawa(ws).items()) if v}
    if (ws := _aba(wb, "5 porques")) is not None:
        for i, inicio in enumerate(_blocos_porques(ws)):
            bloco = {
                "problema": _texto(ws["D4"].value) if i == 0 else "",
                "itens": [[_texto(ws[f"D{n}"].value), _texto(ws[f"E{n}"].value)] for n in range(inicio, inicio + 5)],
                "causa": _texto(ws[f"C{inicio + 6}"].value),
            }
            if bloco["problema"] or bloco["causa"] or any(p or r for p, r in bloco["itens"]):
                out["porques"].append(bloco)
    if (ws := _aba(wb, "brainstorming")) is not None and (celulas := _celulas_brainstorming(ws)):
        dados = {k: _juntar(ws, refs) for k, refs in celulas.items()}
        out["brainstorming"] = {k: v for k, v in dados.items() if v}
    return out


def ler(wb, avisos):
    ws = wb[ABA]
    campos = {"unidade": _texto(ws["E4"].value), "descricao": _texto(ws["D2"].value)}
    campos["data_abertura"], aviso = _data(ws["C5"].value)
    if aviso and not campos["data_abertura"]:
        avisos.append(f"Data de abertura: {aviso}")
    for campo, ref in _CELULAS:
        if ref:
            campos[campo.chave] = _texto(ws[ref].value)
    campos["a3_ferramentas"] = " / ".join(n for n, ref in FERRAMENTAS.items() if norm(ws[ref].value) == "x")
    campos.update(_ler_ferramentas(wb))
    numero = numero_do_a3(ws["C4"].value)
    if not numero and _texto(ws["C4"].value):
        avisos.append("Nº do A3 fora do padrão SIGLA-A3-NNN-AAAA.")
    return campos, numero


def ler_plano(wb, avisos, rotulos_status):
    ws = wb[ABA]
    status_de = {norm(r).replace(" ", ""): r for r in rotulos_status}
    acoes = []
    for n in range(PRIMEIRA, ULTIMA + 1):
        bruto = {c: ws[f"{col}{n}"].value for c, col in COLUNAS.items()}
        if not _texto(bruto["descricao"]):
            continue
        item = {c: _texto(v) for c, v in bruto.items()}
        for campo in ("prazo_inicial", "prazo"):
            item[campo], aviso = _data(bruto[campo])
            if aviso and not item[campo]:
                avisos.append(f"Ação da linha {n}: {aviso}")
        status = norm(item["status"]).replace(" ", "")
        item["status"] = status_de.get(status, "")
        if status and not item["status"]:
            avisos.append(f"Ação da linha {n}: status não reconhecido.")
        item["prioridade"] = {"s": "S", "y": "S", "n": "N"}.get(norm(item["prioridade"]), "")
        marcadas = [v for col, v in EFICAZ.items() if ws[f"{col}{n}"].value is True or norm(ws[f"{col}{n}"].value) == "x"]
        if len(marcadas) > 1:
            avisos.append(f"Ação da linha {n}: mais de uma eficácia marcada.")
        item["eficaz"] = marcadas[0] if len(marcadas) == 1 else ""
        item["posicao"], item["linha"], item["coluna_id"] = str(len(acoes) + 1), n, COLUNA_ID
        item["id"] = _texto(ws[f"{COLUNA_ID}{n}"].value)
        acoes.append(item)
    return acoes


def preencher(wb, registro, dados, ferramentas):
    """{aba: {célula: valor}} e as células de data. `ferramentas` é o DetalheRNC do registro."""
    celulas = {"C4": numero_para_o_formulario(registro.numero), "E4": registro.unidade.nome,
               "D2": registro.descricao, "C5": registro.data_abertura}
    for campo, ref in _CELULAS:
        if ref:
            celulas[ref] = dados.get(campo.chave, "")
    usadas = dados.get("a3_ferramentas", "").split(" / ")
    celulas.update({ref: "X" if nome in usadas else "" for nome, ref in FERRAMENTAS.items()})
    saida = {ABA: celulas}
    if (ws := _aba(wb, "diagrama de ishikawa")) is not None:
        saida[ws.title] = {}
        for chave, refs in _caixas_ishikawa(ws).items():
            if refs:
                saida[ws.title].update(_distribuir(refs, ferramentas.ishikawa.get(chave)))
    if (ws := _aba(wb, "5 porques")) is not None:
        saida[ws.title] = {}
        for i, (inicio, bloco) in enumerate(zip(_blocos_porques(ws), ferramentas.porques)):
            if i == 0:
                saida[ws.title]["D4"] = bloco.get("problema", "")
            for j, (pergunta, resposta) in enumerate(bloco.get("itens", [])[:5]):
                saida[ws.title][f"D{inicio + j}"], saida[ws.title][f"E{inicio + j}"] = pergunta, resposta
            saida[ws.title][f"C{inicio + 6}"] = bloco.get("causa", "")
    if (ws := _aba(wb, "brainstorming")) is not None and (refs := _celulas_brainstorming(ws)):
        saida[ws.title] = {}
        for chave, lista in refs.items():
            saida[ws.title].update(_distribuir(lista, ferramentas.brainstorming.get(chave)))
    return saida


def _distribuir(refs, texto):
    linhas = [l.strip() for l in (texto or "").split("\n") if l.strip()]
    if len(linhas) > len(refs):
        linhas = linhas[: len(refs) - 1] + ["\n".join(linhas[len(refs) - 1:])]
    return {ref: (linhas[i] if i < len(linhas) else "") for i, ref in enumerate(refs)}


def linha_do_plano(valores, logico):
    """{coluna: valor} de uma linha do plano (todas as colunas, para limpar o que houver no template)."""
    linha = {col: valores.get(campo, "") for campo, col in COLUNAS.items()}
    linha["G"] = linha["G"].replace("/", " / ")
    linha["H"] = {"S": "Y", "N": "N"}.get(linha["H"], "")
    for campo in ("prazo_inicial", "prazo"):
        if valores.get(campo):
            linha[COLUNAS[campo]] = date.fromisoformat(valores[campo])
    linha.update({col: logico(valores.get("eficaz") == rotulo) for col, rotulo in EFICAZ.items()})
    return linha
