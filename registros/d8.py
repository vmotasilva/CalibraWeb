"""FOR.106 (8D - Método para Solução de Problemas).

O formulário não tem campo de número, unidade ou data: a geração escreve uma linha de identificação abaixo do D1.
O plano de ação fica em duas abas: D3 (contenção) e a tabela de D4 a D7, onde cada linha é um fator, com a ação
corretiva (D5/D6) e a preventiva (D7) ao lado. Desenhos, fotos e as cores de importância não são importados.
"""
import re
from datetime import date

from procedures.services.controle_treinamento_service import ErroPlanilha
from registros.campos import Campo
from registros.importacao import _data, _texto, norm

# (linha da pergunta, chave, título, tem "não é")
PERGUNTAS = [
    (3, "quem_afetado", "Quem é afetado pelo problema?", True),
    (6, "quem_observou", "Quem observou o problema pela primeira vez?", True),
    (9, "quem_informado", "Quem recebeu a informação do problema?", False),
    (12, "tipo", "Que tipo de problema é esse?", True),
    (15, "identificacao", "O que tem o problema (peça, lote etc.)?", True),
    (18, "processo", "O que está acontecendo com o processo e a contenção?", True),
    (21, "evidencia", "Há amostra ou evidência do problema?", False),
    (24, "onde_observado", "Onde o problema foi observado?", True),
    (27, "onde_ocorre", "Onde o problema ocorre (processo, área)?", False),
    (30, "quando_primeiro", "Quando o problema foi percebido pela primeira vez?", True),
    (33, "quando_desde", "Quando foi notado desde então?", False),
    (36, "quantidade", "Quantidade do problema (ppm)", True),
    (39, "custo", "Quanto o problema custa (reais, pessoas, tempo)?", True),
    (42, "tendencia", "Qual é a tendência (contínua, aleatória, cíclica)?", True),
    (45, "reincidencia", "O problema já ocorreu anteriormente?", False),
]
# chave -> (título, primeira linha das causas na aba de Ishikawa, colunas)
CATEGORIAS = [
    ("mao_de_obra", "Mão de obra", "BF", False), ("maquina", "Máquina", "JN", False),
    ("material", "Material", "RV", False), ("metodo", "Método", "BF", True),
    ("meio_ambiente", "Meio ambiente", "JN", True), ("medidas", "Medidas", "RV", True),
]
CAUSAS = (("oc", "ocorrência", (10, 13, 16), (20, 23, 26), "Z18"),
          ("fg", "fuga", (42, 45, 48), (52, 55, 58), "Z50"))
# tabela de verificação: (prefixo, título, primeira linha)
FATORES = (("d4o", "ocorrência", 8), ("d4f", "fuga", 13))
VAGAS_FATOR = 5
COLUNAS_PORQUE = "JKMNOP"  # a coluna L é oculta no formulário
FLUXO = range(6, 43)  # B a I
MEMBROS = range(7, 19)
LINHAS_D3 = range(4, 11)
LINHAS_PLANO = range(8, 18)
ID_D3, ID_D5, ID_D7 = "H", "AE", "AF"
MARCADA = "R"  # caixa marcada na fonte Wingdings 2 (a vazia é "£")


def _campos():
    out = []

    def campo(chave, titulo, tipo="area", grupo="", **kw):
        out.append(Campo(chave, (), titulo, tipo, grupo=grupo, **kw))

    for _, chave, titulo, tem_nao in PERGUNTAS:
        campo(f"d1_{chave}", f"É: {titulo}", grupo="D1 · É / Não é")
        if tem_nao:
            campo(f"d1_{chave}_nao", f"Não é: {titulo}", grupo="D1 · É / Não é")
    campo("d1_declaracao", "1B. Declaração do problema", grupo="D1 · Declaração do problema")
    campo("d2_patrocinador", "Patrocinador", "texto", "D2 · Equipe")
    campo("d2_lider", "Líder", "texto", "D2 · Equipe")
    campo("d2_membros", "Membros (um por linha: nome ; setor)", grupo="D2 · Equipe")
    campo("d4_fluxo", "4.1 Fluxo de processo (uma etapa por linha: etapa | Occur ou Escape | pessoa | máquina | "
                      "método | material | medição | ambiente)", grupo="D4 · Fluxo de processo")
    for sigla, nome, *_ in CAUSAS:
        for chave, titulo, _, _ in CATEGORIAS:
            campo(f"ish_{sigla}_{chave}", f"{titulo} (uma causa por linha)", grupo=f"D4 · Ishikawa da {nome}")
    for prefixo, nome, _ in FATORES:
        for i in range(1, VAGAS_FATOR + 1):
            grupo = f"D4 · Verificação das causas de {nome}"
            campo(f"{prefixo}{i}_fator", f"{i}. Fator selecionado", "texto", grupo)
            campo(f"{prefixo}{i}_plano", f"{i}. Plano de investigação", grupo=grupo)
            campo(f"{prefixo}{i}_resp", f"{i}. Responsável pela investigação", "texto", grupo)
            campo(f"{prefixo}{i}_data", f"{i}. Data de entrega", "data", grupo)
            campo(f"{prefixo}{i}_resultado", f"{i}. Resultado do experimento", grupo=grupo)
            campo(f"{prefixo}{i}_validado", f"{i}. Fator validado?", "marca", grupo, opcoes=("Sim", "Não"))
            campo(f"{prefixo}{i}_porques", f"{i}. 5 porquês (um por linha: Q: pergunta A: resposta)", grupo=grupo)
    campo("d8_resultado", "Resultado do acompanhamento", "marca", "D8 · Encerramento", opcoes=("Aceito", "Rejeitado"))
    campo("d8_efetivo", "Efetividade", "marca", "D8 · Encerramento", opcoes=("Sim", "Não"))
    campo("d8_aprovador", "Aprovado por", "texto", "D8 · Encerramento")
    return out


CAMPOS = _campos()
_TIPO = {c.chave: c.tipo for c in CAMPOS}


def _aba(wb, inicio):
    return next((ws for ws in wb.worksheets if ws.title.lower().startswith(inicio)), None)


def reconhece(wb):
    return all(_aba(wb, a) is not None for a in ("d1 problem", "d2 team", "d3 containment", "d4 verified"))


def _linhas(texto):
    return [l.strip() for l in (texto or "").split("\n") if l.strip()]


def _distribuir(refs, texto):
    linhas = _linhas(texto)
    if len(linhas) > len(refs):
        linhas = linhas[: len(refs) - 1] + ["\n".join(linhas[len(refs) - 1:])]
    return {ref: (linhas[i] if i < len(linhas) else "") for i, ref in enumerate(refs)}


def _juntar(ws, refs):
    return "\n".join(l for r in refs for l in _linhas(_texto(ws[r].value)))


def _causas(sigla_linhas):
    """{chave: [células]} de um dos dois diagramas."""
    _, _, acima, abaixo, _ = sigla_linhas
    return {chave: [f"{c}{n}" for n in (abaixo if embaixo else acima) for c in colunas]
            for chave, _, colunas, embaixo in CATEGORIAS}


def _porque(linha):
    m = re.fullmatch(r"\s*q:\s*(.*?)\s*a:\s*(.*)", linha, re.I)
    return f"Q: {m[1]}\nA: {m[2]}" if m else linha


def _ler_porque(valor):
    texto = " ".join(_linhas(_texto(valor)))
    return "" if re.fullmatch(r"q:\s*a:\s*", texto, re.I) else texto


def _depois_do_rotulo(valor):
    """O D8 escreve o valor na mesma célula do rótulo, depois dos dois-pontos."""
    return _texto(valor).rpartition(":")[2].strip()


def ler(wb, avisos):
    d1, d2, d4, d8 = (_aba(wb, a) for a in ("d1 problem", "d2 team", "d4 verified", "d8"))
    campos = {}
    identificacao = dict(p.split(":", 1) for p in _texto(d1["A56"].value).split("·") if ":" in p)
    identificacao = {norm(k): v.strip() for k, v in identificacao.items()}
    numero = identificacao.get("registro", "")
    campos["unidade"] = identificacao.get("unidade", "")
    if identificacao.get("abertura"):
        campos["data_abertura"], _ = _data(identificacao["abertura"])

    for linha, chave, _, tem_nao in PERGUNTAS:
        campos[f"d1_{chave}"] = _juntar(d1, [f"B{linha + 1}", f"B{linha + 2}"])
        if tem_nao:
            campos[f"d1_{chave}_nao"] = _juntar(d1, [f"C{linha + 1}", f"C{linha + 2}"])
    campos["d1_declaracao"] = _juntar(d1, ["B50", "B51", "B52"])

    campos["d2_patrocinador"], campos["d2_lider"] = _texto(d2["C3"].value), _texto(d2["C4"].value)
    membros = ((_texto(d2[f"B{n}"].value), _texto(d2[f"C{n}"].value)) for n in MEMBROS)
    campos["d2_membros"] = "\n".join(f"{a} ; {b}" if b else a for a, b in membros if a or b)

    if (ws := _aba(wb, "d4 identified with process")) is not None:
        etapas = []
        for n in FLUXO:
            valores = [_texto(ws[f"{c}{n}"].value) for c in "BCDEFGHI"]
            while valores and not valores[-1]:
                valores.pop()
            if valores:
                etapas.append(" | ".join(valores))
        campos["d4_fluxo"] = "\n".join(etapas)
    if (ws := _aba(wb, "d4 identified with fishbone")) is not None:
        for diagrama in CAUSAS:
            for chave, refs in _causas(diagrama).items():
                campos[f"ish_{diagrama[0]}_{chave}"] = _juntar(ws, refs)

    for prefixo, _, primeira in FATORES:
        for i in range(VAGAS_FATOR):
            n, p = primeira + i, f"{prefixo}{i + 1}_"
            campos[p + "fator"], campos[p + "plano"] = _texto(d4[f"D{n}"].value), _texto(d4[f"E{n}"].value)
            campos[p + "resp"], campos[p + "resultado"] = _texto(d4[f"F{n}"].value), _texto(d4[f"H{n}"].value)
            campos[p + "data"], aviso = _data(d4[f"G{n}"].value)
            if aviso and not campos[p + "data"]:
                avisos.append(f"Linha {n} da verificação: {aviso}")
            validado = norm(d4[f"I{n}"].value)
            campos[p + "validado"] = {"s": "Sim", "y": "Sim", "sim": "Sim", "yes": "Sim",
                                      "n": "Não", "nao": "Não", "no": "Não"}.get(validado, "")
            campos[p + "porques"] = "\n".join(filter(None, (_ler_porque(d4[f"{c}{n}"].value) for c in COLUNAS_PORQUE)))

    if d8 is not None:
        marcada = lambda ref: _texto(d8[ref].value) not in ("", "£")
        um = lambda pares: next((r for ref, r in pares if marcada(ref)), "") if sum(
            marcada(ref) for ref, _ in pares) == 1 else ""
        campos["d8_resultado"] = um((("F4", "Aceito"), ("J4", "Rejeitado")))
        campos["d8_efetivo"] = um((("F5", "Sim"), ("J5", "Não")))
        campos["data_fechamento"], _ = _data(_depois_do_rotulo(d8["N4"].value))
        campos["d8_aprovador"] = _depois_do_rotulo(d8["N5"].value)
    return campos, numero


def _status(texto, rotulos_status):
    """Aceita o rótulo inteiro ou só uma das grafias ("Concluído", "Atrasada")."""
    junto = lambda t: norm(t).replace(" ", "")
    procurado = junto(texto)
    return next((r for r in rotulos_status if procurado and procurado in map(junto, [r, *r.split("/")])), "")


def ler_plano(wb, avisos, rotulos_status):
    acoes = []

    def nova(linha, coluna_id, ws, **campos):
        item = {k: v for k, v in campos.items()}
        for campo in ("prazo_inicial", "prazo"):
            bruto = item.get(campo)
            item[campo], aviso = _data(bruto)
            if aviso and not item[campo]:
                avisos.append(f"{ws.title}, linha {linha}: {aviso}")
        item.update(posicao=str(len(acoes) + 1), numero=item.get("numero", ""), linha=linha,
                    coluna_id=coluna_id, id=_texto(ws[f"{coluna_id}{linha}"].value))
        acoes.append(item)

    ws = _aba(wb, "d3 containment")
    for n in LINHAS_D3:
        descricao = _texto(ws[f"C{n}"].value)
        if not descricao:
            continue
        situacao = _texto(ws[f"E{n}"].value)
        status = _status(situacao.split("·")[0], rotulos_status)
        datas = re.findall(r"\d{1,2}/\d{1,2}/\d{4}", situacao)
        nova(n, ID_D3, ws, numero=re.sub(r"\.0$", "", _texto(ws[f"B{n}"].value)), descricao=descricao,
             quem=_texto(ws[f"D{n}"].value), referencia="D3", status=status,
             prazo_inicial=datas[0] if datas else "", prazo=datas[1] if len(datas) > 1 else "",
             comentarios="" if status or datas else situacao)

    ws = _aba(wb, "d4 verified")
    for n in LINHAS_PLANO:
        v = lambda c: _texto(ws[f"{c}{n}"].value)
        fator = v("D")
        if v("Q") or v("U"):
            nova(n, ID_D5, ws, descricao=v("Q") or v("U"), como=v("U") if v("Q") else "", quem=v("R") or v("V"),
                 prazo_inicial=ws[f"S{n}"].value, prazo=ws[f"W{n}"].value, comentarios=v("T"), problema=fator,
                 classificacao="Corretiva")
        if v("X"):
            implementada, _ = _data(ws[f"AB{n}"].value)
            nova(n, ID_D7, ws, descricao=v("X"), entrada=v("Y"), quem=v("Z"), prazo_inicial=ws[f"AA{n}"].value,
                 problema=fator, classificacao="Preventiva",
                 status=_status("Completa", rotulos_status) if implementada else "")
    return acoes


def _data_br(valor):
    return f"{date.fromisoformat(valor):%d/%m/%Y}" if valor else ""


def _data_de(valor):
    return date.fromisoformat(valor) if valor else ""


def _etapa(acao, valores):
    if norm(valores.get("referencia", "")).startswith("d3"):
        return "d3"
    if norm(valores.get("referencia", "")).startswith("d7") or valores.get("classificacao") == "Preventiva":
        return "d7"
    return "d5"


def _preencher_plano(dados, acoes):
    """(células do D3, células da tabela de D5 a D7) a partir de [(ação, valores)]."""
    por_etapa = {"d3": [], "d5": [], "d7": []}
    for acao, valores in acoes:
        por_etapa[_etapa(acao, valores)].append((acao, valores))
    for etapa, vagas, nome in (("d3", len(LINHAS_D3), "contenção (D3)"), ("d5", len(LINHAS_PLANO), "ações corretivas (D5)"),
                               ("d7", len(LINHAS_PLANO), "ações preventivas (D7)")):
        if len(por_etapa[etapa]) > vagas:
            raise ErroPlanilha(f"O FOR.106 tem {vagas} linhas para {nome} e o registro tem {len(por_etapa[etapa])} ações.")

    d3 = {}
    for i, n in enumerate(LINHAS_D3):
        acao, v = por_etapa["d3"][i] if i < len(por_etapa["d3"]) else (None, {})
        situacao = " · ".join(filter(None, [v.get("status"), _data_br(v.get("prazo_inicial")),
                                            _data_br(v.get("prazo"))]))
        d3.update({f"B{n}": v.get("numero", ""), f"C{n}": v.get("descricao", ""), f"D{n}": v.get("quem", ""),
                   f"E{n}": situacao, f"{ID_D3}{n}": acao.pk if acao else ""})

    fator_da_linha = {primeira + i: norm(dados.get(f"{prefixo}{i + 1}_fator", ""))
                      for prefixo, _, primeira in FATORES for i in range(VAGAS_FATOR)}
    tabela = {f"{c}{n}": "" for n in LINHAS_PLANO for c in ("Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z",
                                                             "AA", "AB", ID_D5, ID_D7)}
    for etapa in ("d5", "d7"):
        livres, soltas = list(LINHAS_PLANO), []
        linhas = {}
        for acao, v in por_etapa[etapa]:  # primeiro, as ações na linha do seu fator
            problema = norm(v.get("problema", ""))
            n = next((n for n in livres if problema and fator_da_linha[n] == problema), None)
            if n is None:
                soltas.append((acao, v))
            else:
                livres.remove(n)
                linhas[n] = (acao, v)
        livres.sort(key=lambda n: bool(fator_da_linha[n]))  # sem fator antes, para não associar o que não é
        linhas.update(zip(livres, soltas))
        for n, (acao, v) in linhas.items():
            if etapa == "d5":
                como = v.get("como", "")
                tabela.update({f"Q{n}": v["descricao"], f"R{n}": v["quem"], f"S{n}": _data_de(v["prazo_inicial"]),
                               f"T{n}": v["comentarios"], f"U{n}": como, f"V{n}": v["quem"] if como else "",
                               f"W{n}": _data_de(v["prazo"]), f"{ID_D5}{n}": acao.pk})
            else:
                fim = acao.encerrada_em if v["status"] == "Completa" else None
                tabela.update({f"X{n}": v["descricao"], f"Y{n}": v["entrada"], f"Z{n}": v["quem"],
                               f"AA{n}": _data_de(v["prazo_inicial"]), f"AB{n}": fim.date() if fim else "",
                               f"{ID_D7}{n}": acao.pk})
    return d3, tabela


def preencher(wb, registro, dados, acoes):
    """{aba: {célula: valor}}. `acoes`: [(ação, valores)] do plano do registro."""
    d1, d2, d4 = (_aba(wb, a) for a in ("d1 problem", "d2 team", "d4 verified"))
    identificacao = [f"Registro: {registro.numero}", f"Unidade: {registro.unidade.nome}",
                     f"Abertura: {registro.data_abertura:%d/%m/%Y}"]
    celulas = {"A56": " · ".join(identificacao)}
    for linha, chave, _, tem_nao in PERGUNTAS:
        celulas[f"B{linha + 1}"], celulas[f"B{linha + 2}"] = dados.get(f"d1_{chave}", ""), ""
        if tem_nao:
            celulas[f"C{linha + 1}"], celulas[f"C{linha + 2}"] = dados.get(f"d1_{chave}_nao", ""), ""
    declaracao = dados.get("d1_declaracao") or registro.descricao
    celulas.update({"B50": declaracao, "B51": "", "B52": ""})
    saida = {d1.title: celulas}

    membros = [l.split(";", 1) for l in _linhas(dados.get("d2_membros"))]
    if len(membros) > len(MEMBROS):
        raise ErroPlanilha(f"O FOR.106 tem {len(MEMBROS)} linhas de equipe e a ficha tem {len(membros)} membros.")
    equipe = {"C3": dados.get("d2_patrocinador", ""), "C4": dados.get("d2_lider", "")}
    for i, n in enumerate(MEMBROS):
        par = membros[i] if i < len(membros) else [""]
        equipe[f"B{n}"], equipe[f"C{n}"] = par[0].strip(), par[1].strip() if len(par) > 1 else ""
    saida[d2.title] = equipe

    if (ws := _aba(wb, "d4 identified with process")) is not None:
        etapas = _linhas(dados.get("d4_fluxo"))
        if len(etapas) > len(FLUXO):
            raise ErroPlanilha(f"O FOR.106 tem {len(FLUXO)} linhas de fluxo de processo e a ficha tem {len(etapas)}.")
        fluxo = {}
        for i, n in enumerate(FLUXO):
            partes = [p.strip() for p in etapas[i].split("|")] if i < len(etapas) else []
            fluxo.update({f"{c}{n}": partes[j] if j < len(partes) else "" for j, c in enumerate("BCDEFGHI")})
        saida[ws.title] = fluxo
    if (ws := _aba(wb, "d4 identified with fishbone")) is not None:
        espinha = {}
        for diagrama in CAUSAS:
            for chave, refs in _causas(diagrama).items():
                espinha.update(_distribuir(refs, dados.get(f"ish_{diagrama[0]}_{chave}")))
            espinha[diagrama[4]] = declaracao
        saida[ws.title] = espinha

    d3, tabela = _preencher_plano(dados, acoes)
    saida[_aba(wb, "d3 containment").title] = d3
    for prefixo, _, primeira in FATORES:
        for i in range(VAGAS_FATOR):
            n, p = primeira + i, f"{prefixo}{i + 1}_"
            porques = [_porque(l) for l in _linhas(dados.get(p + "porques"))]
            if len(porques) > len(COLUNAS_PORQUE):
                porques = porques[: len(COLUNAS_PORQUE) - 1] + ["\n".join(porques[len(COLUNAS_PORQUE) - 1:])]
            tabela.update({f"D{n}": dados.get(p + "fator", ""), f"E{n}": dados.get(p + "plano", ""),
                           f"F{n}": dados.get(p + "resp", ""), f"G{n}": _data_de(dados.get(p + "data", "")),
                           f"H{n}": dados.get(p + "resultado", ""),
                           f"I{n}": {"Sim": "S", "Não": "N"}.get(dados.get(p + "validado", ""), "")})
            # sem porquês, fica o "Q: / A:" do formulário em branco
            tabela.update({f"{c}{n}": porques[j] if j < len(porques) else "Q:  \nA:  "
                           for j, c in enumerate(COLUNAS_PORQUE)})
    saida[d4.title] = tabela

    if (ws := _aba(wb, "d8")) is not None:
        caixa = lambda campo, valor: MARCADA if valor in dados.get(campo, "").split(" / ") else "£"
        fecho = f"{registro.data_fechamento:%d/%m/%Y}" if registro.data_fechamento else ""
        saida[ws.title] = {
            "F4": caixa("d8_resultado", "Aceito"), "J4": caixa("d8_resultado", "Rejeitado"),
            "F5": caixa("d8_efetivo", "Sim"), "J5": caixa("d8_efetivo", "Não"),
            "N4": f"Closed Date / Data de encerramento: {fecho}".rstrip(),
            "N5": f"Approved by / Aprovado por: {dados.get('d8_aprovador', '')}".rstrip(),
        }
    return saida


def quadros(wb):
    """{aba: faixas a mesclar} onde o formulário em branco deixa as células de resposta soltas."""
    respostas = []
    for linha, _, _, tem_nao in PERGUNTAS:
        respostas += [f"{c}{linha + 1}:{c}{linha + 2}" for c in ("BC" if tem_nao else "B")]
    saida = {_aba(wb, "d1 problem").title: [*respostas, "B50:C52", "A56:C56"]}
    if (ws := _aba(wb, "d4 identified with fishbone")) is not None:
        saida[ws.title] = ["Z18:AD24", "Z50:AD56"]
    return saida


def ocultas(wb):
    return {_aba(wb, "d3 containment").title: [ID_D3], _aba(wb, "d4 verified").title: [ID_D5, ID_D7]}
