"""LATAM-FR-QMS-19 (MOC - Management of Change).

Abas: Abertura, Protocolo, uma por área envolvida (perguntas Sim/Não/NA), Plano de execução (5W2H) e Aprovação.
"""
import re
from datetime import date

from registros.campos import Campo, marcados, marcar
from registros.importacao import _data, _texto, norm

# (chave, rótulo, início do nome da aba); a ordem é a mesma na Abertura, no Protocolo e na Aprovação
AREAS = [
    ("ma", "Meio Ambiente", "meio ambiente"), ("sst", "Saúde e Segurança do Trabalho", "saude e seguranca"),
    ("sp", "Segurança Patrimonial", "seguranca patrimonial"), ("cq", "Controle da Qualidade", "controle qualidade"),
    ("gq", "Gestão da Qualidade", "gestao qualidade"), ("stl", "Processos-STL", "processos"),
    ("prod", "Produção", "producao"), ("man", "Manutenção", "manutencao"), ("rh", "Recursos Humanos", "recursos humanos"),
    ("sup", "Supply Chain", "supply"), ("log", "Logística", "logistica"), ("com", "Compras", "compras"), ("ti", "TI", "ti"),
]
# sem espaços em volta da barra: " / " separa as opções marcadas
TIPOS = [
    "Mudanças em Processos Produtivos", "Novos projetos/Instalações/Equipamentos", "Mudança de Teste de qualidade",
    "Introdução de um Novo Produto/Insumo", "Alteração de Matérias Primas/Embalagens", "Modificação de Layout",
    "Modificações de Equipamentos", "Desativação Permanente/Desmontagem", "Paralisação Temporária de Operações",
    "Mudança de Software", "Outros",
]
SIM_NAO = ("Sim", "Não")
DECISOES = {"F": "Aprovado", "J": "Reprovado", "O": "Não Aplicável"}
EFICACIA = {"F65": "Sim", "J65": "Parcialmente", "O65": "Não"}
RESPOSTAS = (("S", "B"), ("N", "C"), ("NA", "D"))

# tipos de célula: valor direto; "Rótulo: valor" na mesma célula; marcas "x" em células separadas
_DIRETAS, _ROTULADAS, _MARCAS, CAMPOS = [], [], [], []


def _campo(chave, titulo, grupo, tipo="area", opcoes=()):
    CAMPOS.append(Campo(chave, (), titulo, tipo, grupo=grupo, opcoes=opcoes))
    return chave


def _direta(aba, ref, *a, **kw):
    _DIRETAS.append((_campo(*a, **kw), aba, ref))


def _rotulada(aba, ref, rotulo, *a, **kw):
    _ROTULADAS.append((_campo(*a, **kw), aba, ref, rotulo))


def _marca(aba, celulas, *a, **kw):
    _MARCAS.append((_campo(*a, "marca", tuple(celulas.values()), **kw), aba, celulas))


_G = "Abertura"
_direta("Abertura", "A10", "moc_descricao_mudanca", "Descrição da mudança / projeto", _G)
_direta("Abertura", "A12", "moc_objetivo", "Objetivo da mudança / projeto", _G)
_direta("Abertura", "A14", "moc_responsavel", "Responsável pela mudança", _G, "texto")
_direta("Abertura", "N14", "moc_data_inicio", "Data de início da mudança", _G, "data")
_direta("Abertura", "N16", "moc_data_termino", "Data de término da mudança", _G, "data")
_marca("Abertura", {"C16": "Permanente", "J16": "Temporária"}, "moc_duracao", "Mudança / projeto", _G)
_marca("Abertura", {f"O{22 + 2 * i}": t for i, t in enumerate(TIPOS)}, "moc_tipo", "Tipo de mudança", _G)
_marca("Abertura", {"C50": "Sim", "C52": "Não"}, "moc_f255", "Precisa de F255?", _G)
_rotulada("Abertura", "I49", "Se sim, qual número do F255 aberto para a sequência desse projeto / desta mudança?",
          "moc_numero_f255", "Número do F255", _G, "texto")
_direta("Abertura", "A55", "moc_terceiros", "Terceiros / vizinhos envolvidos", _G)
_direta("Abertura", "A57", "moc_cancelamento", "Justificativa em caso de cancelamento", _G)
_direta("Protocolo", "A54", "moc_obs_protocolo", "Observações do protocolo", _G)

for i, (a, nome, _) in enumerate(AREAS):
    g = nome
    _marca("Abertura", {f"C{22 + 2 * i}": "Sim"}, f"moc_{a}_envolvida", f"{nome}: área envolvida", g)
    _direta("Abertura", f"E{22 + 2 * i}", f"moc_{a}_responsavel", f"{nome}: responsável da área", g, "texto")
    _direta("Protocolo", f"L{13 + 3 * i}", f"moc_{a}_recebimento", f"{nome}: recebimento", g, "data")
    _direta("Protocolo", f"M{13 + 3 * i}", f"moc_{a}_devolucao", f"{nome}: devolução", g, "data")
for i, (a, nome, _) in enumerate(AREAS):
    for momento, base, rotulo in (("inicio", 7, "aprovação para início"), ("fim", 39, "encerramento")):
        n = base + 2 * i
        _direta("Aprovação", f"C{n}", f"moc_{a}_{momento}_nome", f"{nome}: {rotulo} (nome)", nome, "texto")
        _marca("Aprovação", {f"{c}{n}": v for c, v in DECISOES.items()}, f"moc_{a}_{momento}", f"{nome}: {rotulo}", nome)

_G = "Plano de execução e encerramento"
_rotulada("Plano de execução", "A21", "Responsável:", "moc_plano_responsavel", "Plano de execução: responsável", _G, "texto")
_rotulada("Plano de execução", "G21", "Data:", "moc_plano_data", "Plano de execução: data", _G, "texto")
_rotulada("Plano de execução", "A22", "Observações:", "moc_plano_obs", "Plano de execução: observações", _G)
_marca("Aprovação", EFICACIA, "moc_eficacia", "O objetivo foi alcançado?", _G)
_direta("Aprovação", "B68", "moc_eficacia_justificativa", "Justificativa da eficácia", _G)
_rotulada("Aprovação", "B72", "Responsável pela Mudança (nome):", "moc_final_nome", "Aprovação final: responsável", _G, "texto")
_rotulada("Aprovação", "D72", "Visto:", "moc_final_visto", "Aprovação final: visto", _G, "texto")
_rotulada("Aprovação", "M72", "Data:", "moc_final_data", "Aprovação final: data", _G, "texto")
# rodapé de cada questionário de área
for a, nome, _ in AREAS:
    for chave, titulo in (("rodape_nome", "questionário respondido por"), ("rodape_data", "data do questionário"),
                          ("rodape_obs", "observações"), ("rep_nome", "representante dos trabalhadores"),
                          ("rep_data", "data do representante"), ("rep_obs", "observações do representante")):
        if chave.startswith("rep_") and a not in ("sst", "sp"):
            continue
        _campo(f"moc_{a}_{chave}", f"{nome}: {titulo}", nome, "area" if chave.endswith("obs") else "texto")
_ORDEM = ["Abertura", *[n for _, n, _ in AREAS], "Plano de execução e encerramento"]
CAMPOS.sort(key=lambda c: _ORDEM.index(c.grupo))

# plano de execução (5W2H)
ABA_PLANO, PRIMEIRA, ULTIMA, COLUNA_ID = "Plano de execução", 3, 20, "I"
COLUNAS = {"descricao": "A", "problema": "B", "como": "C", "quem": "D", "lab": "E", "prazo_inicial": "F",
           "recursos": "G", "status": "H"}


def reconhece(wb):
    return {"Abertura", "Protocolo"} <= set(wb.sheetnames) and "moc" in norm(wb["Abertura"]["F1"].value)


def _abas_de_area(wb):
    """{chave da área: aba}."""
    nomes = {norm(ws.title): ws for ws in wb.worksheets}
    saida = {}
    for a, _, inicio in AREAS:
        ws = next((w for n, w in nomes.items() if n == inicio or (len(inicio) > 3 and n.startswith(inicio))), None)
        if ws is not None:
            saida[a] = ws
    return saida


def _depois(texto, rotulo):
    """O que foi digitado depois do rótulo, na mesma célula."""
    texto = _texto(texto)
    marca = rotulo.rstrip()[-1]
    if marca not in (":", "?"):
        return texto
    partes = texto.split(marca, 1)
    return partes[1].strip() if len(partes) == 2 else ""


def _rodapes(ws):
    """{"rodape": (linha do nome, linha das observações), "rep": (...)}."""
    saida = {}
    for n in range(3, ws.max_row + 1):
        t = norm(ws[f"A{n}"].value)
        for tipo, inicio in (("rodape", "responsavel"), ("rep", "representante")):
            if t.startswith(inicio) and tipo not in saida:
                obs = next((m for m in range(n + 1, n + 3) if norm(ws[f"A{m}"].value).startswith("observac")), None)
                saida[tipo] = (n, obs)
    return saida


def perguntas(wb, chave_pergunta):
    saida = []
    for ws in _abas_de_area(wb).values():
        fim = _rodapes(ws).get("rodape", (ws.max_row + 1, None))[0]
        mescladas = {f.min_row for f in ws.merged_cells.ranges if f.min_col == 1 and f.max_col > 1}
        itens = []
        for n in range(3, fim):
            texto = _texto(ws[f"A{n}"].value)
            if not texto or n in mescladas or norm(ws[f"B{n}"].value) == "sim":
                continue
            itens.append({"linha": n, "chave": chave_pergunta(ws.title, texto), "numero": str(len(itens) + 1),
                          "pergunta": texto})
        saida.append((ws.title, itens))
    return saida


def ler(wb, avisos, chave_pergunta):
    ab, pr = wb["Abertura"], wb["Protocolo"]
    campos = {"descricao": _texto(ab["A8"].value)}
    tipos = {c.chave: c.tipo for c in CAMPOS}

    def data(bruto, titulo):
        valor, aviso = _data(bruto)
        if aviso and not valor:
            avisos.append(f"{titulo}: {aviso}")
        return valor

    campos["data_abertura"] = data(ab["M14"].value, "Data de abertura")
    campos["data_fechamento"] = data(_depois(pr["A8"].value, "MOC:"), "Data de fechamento")
    for chave, aba, ref in _DIRETAS:
        bruto = wb[aba][ref].value if aba in wb.sheetnames else None
        campos[chave] = data(bruto, chave) if tipos[chave] == "data" else _texto(bruto)
    for chave, aba, ref, rotulo in _ROTULADAS:
        campos[chave] = _depois(wb[aba][ref].value, rotulo) if aba in wb.sheetnames else ""
    for chave, aba, celulas in _MARCAS:
        if aba not in wb.sheetnames:
            continue
        marcadas = [v for ref, v in celulas.items() if norm(wb[aba][ref].value) == "x"]
        if len(marcadas) > 1 and chave != "moc_tipo":
            avisos.append(f"{next(c.titulo for c in CAMPOS if c.chave == chave)}: mais de uma opção marcada.")
        campos[chave] = " / ".join(marcadas)
    for i, (a, nome, _) in enumerate(AREAS):
        n = 13 + 3 * i
        if norm(pr[f"B{n + 1}"].value) == "x":
            campos[f"moc_{a}_envolvida"] = "Sim"
        campos[f"moc_{a}_responsavel"] = campos.get(f"moc_{a}_responsavel") or _texto(pr[f"D{n}"].value)
        coerente = [m for m in marcados(_texto(pr[f"N{n}"].value)) if norm(m).startswith(("sim", "nao"))]
        campos[f"moc_{a}_coerente"] = ("Sim" if norm(coerente[0]).startswith("sim") else "Não") if len(coerente) == 1 else ""
    checklist = {}
    abas = _abas_de_area(wb)
    for titulo, itens in perguntas(wb, chave_pergunta):
        ws = wb[titulo]
        for item in itens:
            n = item["linha"]
            marcadas = [r for r, col in RESPOSTAS if norm(ws[f"{col}{n}"].value) == "x"]
            obs = _texto(ws[f"E{n}"].value)
            if len(marcadas) > 1:
                avisos.append(f"{titulo}, pergunta {item['numero']}: mais de uma resposta marcada.")
            if len(marcadas) == 1 or obs:
                checklist[item["chave"]] = {"r": marcadas[0] if len(marcadas) == 1 else "", "obs": obs}
    campos["moc_checklist_lido"] = checklist
    for a, ws in abas.items():
        for tipo, (n, obs) in _rodapes(ws).items():
            prefixo = f"moc_{a}_{tipo}"
            nome = _depois(ws[f"A{n}"].value, "x:")
            campos[f"{prefixo}_nome"] = nome
            campos[f"{prefixo}_data"] = _depois(ws[f"G{n}"].value, "Data:")
            campos[f"{prefixo}_obs"] = _depois(ws[f"A{obs}"].value, "Observações:") if obs else ""
    conhecidos = {c.chave for c in CAMPOS} | {"descricao", "data_abertura", "data_fechamento", "moc_checklist_lido"}
    campos = {k: v for k, v in campos.items() if k in conhecidos}
    campos["checklist"] = campos.pop("moc_checklist_lido")
    numero = _depois(pr["N6"].value, "MOC:") or re.sub(r"^\s*N[º°o]\s*", "", _texto(ab["N4"].value))
    return campos, numero


# a coerência da avaliação (Protocolo) usa as marcas "( )" do próprio formulário
for i, (a, nome, _) in enumerate(AREAS):
    posicao = next(j for j, c in enumerate(CAMPOS) if c.chave == f"moc_{a}_devolucao")
    CAMPOS.insert(posicao + 1, Campo(f"moc_{a}_coerente", (), f"{nome}: avaliação preenchida e coerente?", "marca",
                                     grupo=nome, opcoes=SIM_NAO))


def ler_plano(wb, avisos, rotulos_status):
    if ABA_PLANO not in wb.sheetnames:
        return []
    ws = wb[ABA_PLANO]
    status_de = {norm(r).replace(" ", ""): r for r in rotulos_status}
    for r in rotulos_status:  # aceita só uma das grafias ("Concluído", "Atrasada")
        for parte in r.split("/"):
            status_de.setdefault(norm(parte).replace(" ", ""), r)
    acoes = []
    for n in range(PRIMEIRA, ULTIMA + 1):
        bruto = {c: ws[f"{col}{n}"].value for c, col in COLUNAS.items()}
        if not (_texto(bruto["descricao"]) or _texto(bruto["problema"])):
            continue
        item = {c: _texto(v) for c, v in bruto.items()}
        item["descricao"] = item["descricao"] or item["problema"]
        item["prazo_inicial"], aviso = _data(bruto["prazo_inicial"])
        if aviso and not item["prazo_inicial"]:
            avisos.append(f"Plano, linha {n}: {aviso}")
        status = norm(item["status"]).replace(" ", "")
        item["status"] = status_de.get(status, "")
        if status and not item["status"]:
            avisos.append(f"Plano, linha {n}: status não reconhecido.")
        item["posicao"], item["linha"] = str(len(acoes) + 1), n
        item["id"] = _texto(ws[f"{COLUNA_ID}{n}"].value)
        acoes.append(item)
    return acoes


def linha_do_plano(valores):
    linha = {col: valores.get(campo, "") for campo, col in COLUNAS.items()}
    prazo = valores.get("prazo") or valores.get("prazo_inicial")
    linha["F"] = date.fromisoformat(prazo) if prazo else ""
    return linha


def preencher(wb, registro, dados, chave_pergunta):
    """{aba: {célula: valor}}. Células "Rótulo: valor" mantêm o texto do rótulo do template."""
    saida = {}
    por = lambda aba: saida.setdefault(aba, {})
    modelo = lambda aba, ref: _texto(wb[aba][ref].value)

    def rotular(aba, ref, rotulo, valor):
        atual, marca = modelo(aba, ref), rotulo.rstrip()[-1]
        base = atual.split(marca, 1)[0] + marca if marca in atual else rotulo
        por(aba)[ref] = f"{base} {valor}" if valor else base

    tipos = {c.chave: c.tipo for c in CAMPOS}
    br = lambda d: d.strftime("%d/%m/%Y") if d else ""
    iso_br = lambda v: br(date.fromisoformat(v)) if v else ""
    por("Abertura").update({"A8": registro.descricao, "M14": registro.data_abertura})
    por("Abertura")["N4"] = f"Nº {registro.numero}"
    for chave, aba, ref in _DIRETAS:
        if aba in wb.sheetnames:
            valor = dados.get(chave, "")
            por(aba)[ref] = date.fromisoformat(valor) if valor and tipos[chave] == "data" else valor
    for chave, aba, ref, rotulo in _ROTULADAS:
        if aba in wb.sheetnames:
            rotular(aba, ref, rotulo, dados.get(chave, ""))
    for chave, aba, celulas in _MARCAS:
        if aba in wb.sheetnames:
            escolhidas = dados.get(chave, "").split(" / ")
            por(aba).update({ref: "x" if v in escolhidas else "" for ref, v in celulas.items()})
    rotular("Protocolo", "A5", "Título do Projeto:", registro.descricao)
    rotular("Protocolo", "A6", "Lider do Projeto:", dados.get("moc_responsavel", ""))
    rotular("Protocolo", "N6", "Nº MOC:", registro.numero)
    rotular("Protocolo", "A7", "Data de Abertura MOC:", br(registro.data_abertura))
    rotular("Protocolo", "A8", "Data de Fechamento MOC:", br(registro.data_fechamento))
    rotular("Protocolo", "L8", "Previsão de Término da Projeto:", iso_br(dados.get("moc_data_termino", "")))
    for i, (a, nome, _) in enumerate(AREAS):
        n = 13 + 3 * i
        por("Protocolo")[f"B{n + 1}"] = "X" if dados.get(f"moc_{a}_envolvida") == "Sim" else ""
        por("Protocolo")[f"D{n}"] = dados.get(f"moc_{a}_responsavel", "")
        por("Protocolo")[f"N{n}"] = marcar_coerencia(modelo("Protocolo", f"N{n}"), dados.get(f"moc_{a}_coerente", ""))
    for a, ws in _abas_de_area(wb).items():
        for tipo, (n, obs) in _rodapes(ws).items():
            prefixo = f"moc_{a}_{tipo}"
            base = modelo(ws.title, f"A{n}")
            rotular(ws.title, f"A{n}", base.split(":", 1)[0] + ":", dados.get(f"{prefixo}_nome", ""))
            rotular(ws.title, f"G{n}", "Data:", dados.get(f"{prefixo}_data", ""))
            if obs:
                rotular(ws.title, f"A{obs}", "Observações:", dados.get(f"{prefixo}_obs", ""))
    respostas = dados.get("checklist", {})
    for titulo, itens in perguntas(wb, chave_pergunta) if respostas else []:
        for item in itens:
            if resposta := respostas.get(item["chave"]):
                for r, col in RESPOSTAS:
                    por(titulo)[f"{col}{item['linha']}"] = "x" if r == resposta["r"] else ""
                por(titulo)[f"E{item['linha']}"] = resposta["obs"]
    return saida


def marcar_coerencia(texto, valor):
    """Marca "Sim" ou "Não - ..." na célula de avaliação do Protocolo."""
    opcoes = [m for m in re.findall(r"\([^()]*\)\s*([^()]*)", texto) if valor and norm(m).startswith(norm(valor))]
    return marcar(texto, [o.strip() for o in opcoes], norm)
