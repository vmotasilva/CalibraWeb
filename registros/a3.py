"""FOR.114 (A3 - Método para Solução de Problemas).

A aba "A3" tem células fixas; o plano de ação fica na própria aba (15 linhas, sem número de ação) e as
ferramentas da qualidade em abas próprias. Fotos e o desenho do fluxograma não são importados.
"""
import re
from datetime import date

from procedures.services.controle_treinamento_service import ErroPlanilha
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
_F = lambda chave, titulo, tipo="area": Campo(chave, (), titulo, tipo, grupo="A3 · Ferramentas da qualidade")
_CAMPOS_FERRAMENTAS = [
    _F("a3_check_descricao", "Check list: descrição", "texto"),
    _F("a3_check_data", "Check list: data", "data"),
    _F("a3_check_itens", "Check list (um item por linha: inspeção | Sim ou Não | observações)"),
    _F("a3_geral_titulo", "Gráfico geral: título", "texto"),
    _F("a3_geral_itens", "Gráfico geral (um por linha: item | quantidade)"),
    _F("a3_carta_status", "Carta de tendência: indicador", "texto"),
    _F("a3_carta_valores", "Carta de tendência (hora=valor, de 6 a 23; ex.: 6=50; 7=88)"),
    _F("a3_antes_depois", "Antes x depois (um por linha: item | antes | depois)"),
]
CAMPOS = [c for c, _ in _CELULAS] + _CAMPOS_FERRAMENTAS
JSONS = ("ishikawa", "porques", "brainstorming", "pareto")

# linhas das tabelas das abas de ferramentas
PARETO = range(6, 13)
CHECK = range(7, 28)
GERAL = range(7, 16)
ANTES = range(6, 67, 10)  # um quadro a cada 10 linhas
HORAS = dict(zip(range(6, 24), "CDEFGHIJKLMNOPQRST"))  # linha 7 da carta de tendência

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


def _exemplo(texto):
    """As linhas "Exemplo N" do formulário em branco não são dados."""
    return bool(re.fullmatch(r"exemplo \d+", norm(texto)))


def _valor(ws, ref):
    """Texto de uma célula numa linha só (os campos usam uma linha por item)."""
    bruto = ws[ref].value
    if isinstance(bruto, float) and bruto.is_integer():
        bruto = int(bruto)
    return " / ".join(l.strip() for l in _texto(bruto).split("\n") if l.strip())


def _linha(*partes):
    partes = list(partes)
    while partes and not partes[-1]:
        partes.pop()
    return " | ".join(partes)


def _numero(texto):
    """Número de verdade na célula, para o gráfico do formulário funcionar."""
    limpo = texto.strip().replace(",", ".")
    if re.fullmatch(r"-?\d+", limpo):
        return int(limpo)
    return float(limpo) if re.fullmatch(r"-?\d+\.\d+", limpo) else texto.strip()


def _ler_tabelas(wb, avisos):
    """(campos da ficha, pareto) das abas de ferramentas."""
    campos, pareto = {}, []
    if (ws := _aba(wb, "grafico de pareto")) is not None:
        for n in PARETO:
            causa, total = _valor(ws, f"B{n}"), ws[f"C{n}"].value
            if causa and not _exemplo(causa):
                pareto.append([causa, int(total) if isinstance(total, (int, float)) else 0])
    if (ws := _aba(wb, "check list")) is not None:
        campos["a3_check_descricao"] = _valor(ws, "D4")
        campos["a3_check_data"], aviso = _data(ws["I4"].value)
        if aviso and not campos["a3_check_data"]:
            avisos.append(f"Data do check list: {aviso}")
        marcado = lambda ref: ws[ref].value is True or norm(ws[ref].value) == "x"
        linhas = []
        for n in CHECK:
            sim, nao, item, obs = marcado(f"E{n}"), marcado(f"F{n}"), _valor(ws, f"C{n}"), _valor(ws, f"G{n}")
            if item or obs:
                if sim and nao:
                    avisos.append(f"Check list, linha {n}: Sim e Não marcados.")
                linhas.append(_linha(item, "" if sim == nao else "Sim" if sim else "Não", obs))
        campos["a3_check_itens"] = "\n".join(linhas)
    if (ws := _aba(wb, "grafico geral")) is not None:
        titulo = _valor(ws, "B5").partition(":")[2].strip()
        campos["a3_geral_titulo"] = "" if norm(titulo) == "xxxx" else titulo
        linhas = [_linha(_valor(ws, f"B{n}"), _valor(ws, f"C{n}")) for n in GERAL if not _exemplo(ws[f"B{n}"].value)]
        campos["a3_geral_itens"] = "\n".join(l for l in linhas if l)
    if (ws := _aba(wb, "carta de tendencia")) is not None and not _exemplo(ws["B7"].value):
        campos["a3_carta_status"] = _valor(ws, "B7")
        campos["a3_carta_valores"] = "; ".join(f"{h}={v}" for h, c in HORAS.items() if (v := _valor(ws, f"{c}7")))
    if (ws := _aba(wb, "antes x depois")) is not None:
        linhas = [_linha(*(_valor(ws, f"{c}{n}") for c in "BJR")) for n in ANTES]
        campos["a3_antes_depois"] = "\n".join(l for l in linhas if l)
    return campos, pareto


def _partes(dados, chave, vagas, colunas, nome):
    """As linhas "a | b | c" de um campo, completadas até `vagas` linhas."""
    linhas = [l for l in dados.get(chave, "").split("\n") if l.strip()]
    if len(linhas) > vagas:
        raise ErroPlanilha(f"O A3 tem {vagas} linhas em {nome} e a ficha tem {len(linhas)}.")
    linhas += [""] * (vagas - len(linhas))
    return [([p.strip() for p in l.split("|", colunas - 1)] + [""] * colunas)[:colunas] for l in linhas]


def _preencher_tabelas(wb, dados, logico):
    """{aba: {célula: valor}} das tabelas preenchidas na ficha; sem dados, a aba fica como no modelo."""
    saida = {}
    if (ws := _aba(wb, "check list")) is not None and any(dados.get(f"a3_check_{c}") for c in ("descricao", "data", "itens")):
        data = dados.get("a3_check_data")
        celulas = {"D4": dados.get("a3_check_descricao", ""), "I4": date.fromisoformat(data) if data else ""}
        if dados.get("a3_check_itens"):
            for n, (item, resposta, obs) in zip(CHECK, _partes(dados, "a3_check_itens", len(CHECK), 3, "Check List")):
                celulas.update({f"C{n}": item, f"E{n}": logico(norm(resposta) == "sim"),
                                f"F{n}": logico(norm(resposta) == "nao"), f"G{n}": obs})
        saida[ws.title] = celulas
    if (ws := _aba(wb, "grafico geral")) is not None and (dados.get("a3_geral_itens") or dados.get("a3_geral_titulo")):
        celulas = {"B5": f"Título: {dados.get('a3_geral_titulo', '')}".rstrip()}
        if dados.get("a3_geral_itens"):
            for n, (item, total) in zip(GERAL, _partes(dados, "a3_geral_itens", len(GERAL), 2, "Gráfico Geral")):
                celulas[f"B{n}"], celulas[f"C{n}"] = item, _numero(total)
        saida[ws.title] = celulas
    if (ws := _aba(wb, "carta de tendencia")) is not None and (
            dados.get("a3_carta_status") or dados.get("a3_carta_valores")):
        valores = dict(re.findall(r"(\d+)\s*h?\s*=\s*([^;\n]+)", dados.get("a3_carta_valores", "")))
        if fora := [h for h in valores if int(h) not in HORAS]:
            raise ErroPlanilha(f"A carta de tendência vai das 6 às 23 horas; a ficha tem a hora {fora[0]}.")
        saida[ws.title] = {"B7": dados.get("a3_carta_status", ""),
                           **{f"{c}7": _numero(valores.get(str(h), "")) for h, c in HORAS.items()}}
    if (ws := _aba(wb, "antes x depois")) is not None and dados.get("a3_antes_depois"):
        saida[ws.title] = {
            f"{c}{n}": v
            for n, partes in zip(ANTES, _partes(dados, "a3_antes_depois", len(ANTES), 3, "Antes x Depois"))
            for c, v in zip("BJR", partes)}
    return saida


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
    tabelas, campos["pareto"] = _ler_tabelas(wb, avisos)
    campos.update(tabelas)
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


def preencher(wb, registro, dados, ferramentas, logico):
    """{aba: {célula: valor}} e as células de data. `ferramentas` é o DetalheRNC do registro."""
    celulas = {"C4": numero_para_o_formulario(registro.numero), "E4": registro.unidade.nome,
               "D2": registro.descricao, "C5": registro.data_abertura}
    for campo, ref in _CELULAS:
        if ref:
            celulas[ref] = dados.get(campo.chave, "")
    usadas = dados.get("a3_ferramentas", "").split(" / ")
    celulas.update({ref: "X" if nome in usadas else "" for nome, ref in FERRAMENTAS.items()})
    saida = {ABA: celulas, **_preencher_tabelas(wb, dados, logico)}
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
