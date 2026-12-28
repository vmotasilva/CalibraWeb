"""FOR.137 (Gestão de Mudança) e FOR.135 (Revisão Gerencial).

Os campos são descritos pelos rótulos do próprio formulário; o valor fica na célula seguinte ao rótulo (ou na
linha de baixo, nos títulos de seção). O que não existe em RegistroQualidade é guardado na ficha do registro.
"""
import hashlib
import re
from datetime import date, datetime

from registros import a3, d8, moc
from registros.campos import Campo
from registros.importacao import _data, _texto, norm
from registros.models import ComplementoAcao, DetalheFormulario


def C(chave, rotulos, titulo, *a, **kw):
    return Campo(chave, (rotulos,) if isinstance(rotulos, str) else rotulos, titulo, *a, **kw)


SIM_NAO = ("Sim", "Não")
# Campos que são do próprio registro (não da ficha).
DO_REGISTRO = ("unidade", "numero", "data_abertura")

CAMPOS = {
    "FOR137": [
        C("unidade", "Unidade", "Unidade", "texto"),
        C("data_abertura", "Data da abertura", "Data de abertura", "data"),
        C("numero", "Nº do Registro", "Nº do registro", "texto"),
        C("solicitante", "Solicitante:", "Solicitante", "texto"),
        C("tipo_mudanca", "Tipo de mudança", "Tipo de mudança", "marca", opcoes=(
            "Regulatório", "QMS/SGI", "Projetos", "Produto", "Software", "Processo", "Equipamento", "Organizacional",
            "Layout", "Insumo", "Outros:")),
        C("prioridade", "Prioridade de mudança", "Prioridade", "marca", opcoes=("Urgente", "Alto", "Médio", "Baixo")),
        C("areas_impactadas", ("Área (s) impactada", "Área impactada"), "Área(s) impactada(s)", "texto"),
        C("area_avaliadora", "Área avaliadora", "Área avaliadora", "texto"),
        C("situacao_antes", "Situação (Antes", "Situação antes da mudança"),
        C("situacao_projetada", ("Situação Projetada", "Descrição da mudança"), "Situação projetada"),
        C("justificativa", "Justificativa:", "Justificativa"),
        C("beneficios", "Benefícios", "Benefícios"),
        C("data_mudanca", "Data da Mudança", "Data da mudança / projeto", "texto"),
        C("evidencia_antes", "EVIDÊNCIA", "Evidência antes da mudança", onde="abaixo"),
        C("processos", "Quais processos serão", "Processos afetados"),
        C("modulos", "Quais módulos", "Módulos do sistema afetados"),
        C("como_afeta", "Como a mudança afeta", "Como afeta o processo atual"),
        C("consequencia", "Consequência de não", "Consequência de não realizar"),
        C("riscos", "Riscos identificados", "Riscos identificados"),
        C("tratamento", ("Tratamento dos riscos", "Tratatamento dos riscos"), "Tratamento dos riscos"),
        C("contingencia", "Plano de contingência", "Plano de contingência"),
        C("areas_implantacao", "Áreas envolvidas", "Áreas envolvidas na implantação"),
        C("observacoes", "Observações", "Observações"),
        C("implantada", "Mudança será implantada", "Mudança será implantada", "marca", opcoes=SIM_NAO),
        C("parecer1", "Justificativa / parecer", "Justificativa / parecer (1)"),
        C("decisor1", "Responsável pela decisão", "Responsável pela decisão (1)", "texto"),
        C("decisao_data1", "Data:", "Data da decisão (1)", "data"),
        C("parecer2", "Justificativa / parecer", "Justificativa / parecer (2)", vez=1),
        C("decisor2", "Responsável pela decisão", "Responsável pela decisão (2)", "texto", vez=1),
        C("decisao_data2", "Data:", "Data da decisão (2)", "data", vez=1),
        C("solicitante_informado", "Solicitante informado", "Solicitante informado", "marca", opcoes=SIM_NAO),
        C("data_informada", "Data informada", "Data informada", "data"),
        C("observacoes_analise", "Observações", "Observações da análise", vez=1),
        C("testes", "TESTES PÓS", "Testes pós-mudança", onde="abaixo"),
        C("avaliacao_impacto", "AVALIAÇÃO DO IMPACTO", "Avaliação do impacto pós-mudança", onde="abaixo"),
        C("evidencia_depois", "EVIDÊNCIA", "Evidência depois da mudança", vez=1, onde="abaixo"),
        C("avaliacao", "Avaliação da mudança", "Avaliação da mudança", "marca",
          opcoes=("Eficaz", "Parcialmente eficaz", "Não eficaz")),
        C("ehs_nome", "EHS / TST", "EHS / TST: responsável", "texto", onde="linha"),
        C("projeto_nome", ("Responsável pelo Projeto", "Responsável pela avaliação"), "Responsável pelo projeto", "texto",
          onde="linha"),
        C("unidade_nome", "Responsável pela Unidade", "Responsável pela unidade", "texto", onde="linha"),
    ],
    "FOR135": [
        C("unidade", "Laboratório", "Unidade", "texto"),
        C("periodo", "Período desta", "Período desta revisão", "texto"),
        C("numero", "Nº Registro", "Nº do registro", "texto"),
        C("data_abertura", "Data da realização", "Data da reunião", "data"),
        C("representante", "Representante da Direção", "Representante da Direção", "texto"),
        C("responsavel_unidade", "Responsável pela Unidade", "Responsável pela unidade", "texto"),
        C("participantes", "Participantes", "Participantes"),
    ],
}
ITENS_RG = [
    "Ações de acompanhamento de análises críticas anteriores", "Resultados de auditorias",
    "Satisfação e reclamações de clientes", "Desempenho de processo e conformidade do produto",
    "Situação das ações preventivas e corretivas", "Mudanças que possam afetar o sistema da qualidade",
    "Recomendações para melhoria", "Recursos para o sistema de gestão da qualidade", "Análise de fornecedores",
    "Adequação das políticas e procedimentos", "Comunicação as autoridades regulatórias",
    "Requisitos regulatórios aplicáveis, novos ou revisados",
]
CAMPOS_ITEM = [
    Campo(f"{prefixo}{i}", (), f"{i}. {nome}: {sufixo}")
    for i, nome in enumerate(ITENS_RG, 1)
    for prefixo, sufixo in (("assunto", "descrição do assunto"), ("analise", "análise da diretoria"))
]
LINHA_DATA = {"ehs_nome": "ehs_data", "projeto_nome": "projeto_data", "unidade_nome": "unidade_data"}
ROTULOS = {c.chave: c.titulo for lista in (*CAMPOS.values(), CAMPOS_ITEM) for c in lista}
ROTULOS.update({c.chave: c.titulo for c in (*a3.CAMPOS, *moc.CAMPOS, *d8.CAMPOS)})
ROTULOS.update({"ehs_data": "EHS / TST: data", "projeto_data": "Responsável pelo projeto: data",
                "unidade_data": "Responsável pela unidade: data", "checklist": "Checklists das áreas"})
EXTRAS = {"FOR114": a3, "MOC": moc, "FOR106": d8}
DO_REGISTRO_COMPARADOS = {"FOR114": ("descricao",), "MOC": ("descricao", "data_fechamento"), "FOR106": ("data_fechamento",)}
COM_CHECKLIST = ("FOR137", "MOC")
FICHAS = (*CAMPOS, *EXTRAS)
RESPOSTAS = (("S", "E", "Sim"), ("N", "F", "Não"), ("NA", "G", "N/A"))


# Seções da tela do FOR.137 e do FOR.135: (título, primeiro campo). O A3, o MOC e o 8D já trazem a seção em cada campo.
SECOES = {
    "FOR137": (("Identificação", "solicitante"), ("Descrição da mudança", "situacao_antes"),
               ("Impacto e riscos", "processos"), ("Análise e decisão", "implantada"),
               ("Pós-mudança e eficácia", "testes"), ("Responsáveis", "ehs_nome")),
    "FOR135": (("Reunião", "representante"), ("Itens da análise", "assunto1")),
}
# A data da mudança vem antes da evidência no formulário, mas na tela fica com a identificação.
NA_SECAO = {"data_mudanca": "Identificação", "periodo": "Reunião"}


def campos_da_ficha(formulario):
    """Campos editáveis na tela, na ordem do formulário."""
    if formulario in EXTRAS:
        return list(EXTRAS[formulario].CAMPOS)
    saida = []
    for c in CAMPOS[formulario]:
        if c.chave in DO_REGISTRO:
            continue
        saida.append(c)
        if c.chave in LINHA_DATA:
            saida.append(Campo(LINHA_DATA[c.chave], (), ROTULOS[LINHA_DATA[c.chave]], "data"))
    saida += CAMPOS_ITEM if formulario == "FOR135" else []
    inicios = {chave: titulo for titulo, chave in SECOES[formulario]}
    secao, agrupados = SECOES[formulario][0][0], []
    for c in saida:
        secao = inicios.get(c.chave, secao)
        agrupados.append(c._replace(grupo=NA_SECAO.get(c.chave, secao)))
    return agrupados


def aba_principal(wb):
    """(formulário, aba) do FOR.137/FOR.135, ou (None, None)."""
    for ws in wb.worksheets:
        titulo = norm(ws["C2"].value)
        if titulo.startswith("relatorio de gestao de mudanca"):
            return "FOR137", ws
        if titulo.startswith("relatorio de revisao gerencial"):
            return "FOR135", ws
    return None, None


def _depois_de(ws, cel):
    """Primeira coluna depois do rótulo (que pode ser mesclado)."""
    for faixa in ws.merged_cells.ranges:
        if cel.coordinate in faixa:
            return faixa.max_col + 1
    return cel.column + 1


def celulas(ws, formulario):
    """{chave: referência da célula do valor}."""
    achados, vezes, usadas = {}, {}, set()
    for linha in ws.iter_rows(max_col=8):
        for cel in linha:
            texto = norm(cel.value) if cel.coordinate not in usadas else ""
            if not texto:
                continue
            if formulario == "FOR135" and cel.column == 2 and (m := re.match(r"(\d{1,2}) ", texto)) and cel.row > 11:
                n = int(m.group(1))
                achados[f"assunto{n}"], achados[f"analise{n}"] = f"C{cel.row}", f"D{cel.row}"
                continue
            candidatos = [
                (len(norm(r)), c) for c in CAMPOS[formulario] for r in c.rotulos
                if texto.startswith(norm(r)) and (":" not in r or str(cel.value).strip().startswith(r.split()[0]))
            ]
            if not candidatos:
                continue
            tam, melhor = max(candidatos, key=lambda x: x[0])
            grupo = [c for _, c in candidatos if c.rotulos == melhor.rotulos]
            vez = vezes.get(melhor.rotulos, 0)
            vezes[melhor.rotulos] = vez + 1
            campo = next((c for c in grupo if c.vez == vez), None)
            if campo is None or campo.chave in achados:
                continue
            if campo.onde == "abaixo":
                ref = f"{cel.column_letter}{cel.row + 1}"
            else:
                ref = ws.cell(cel.row, _depois_de(ws, cel)).coordinate
            achados[campo.chave] = ref
            usadas.add(ref)
            if campo.onde == "linha":
                achados[LINHA_DATA[campo.chave]] = f"G{cel.row}"
    return achados


def abas_checklist(wb):
    return [ws for ws in wb.worksheets if norm(ws["B3"].value).startswith("referencia")]


def chave_pergunta(aba, texto):
    primeira = norm(str(texto).split("\n")[0])
    return f"{norm(aba)}|{primeira[:70]}|{hashlib.md5(norm(texto).encode()).hexdigest()[:6]}"


def perguntas(wb):
    """[(aba, [{linha, chave, numero, pergunta}])] dos checklists de EHS."""
    saida = []
    for ws in abas_checklist(wb):
        itens = []
        for n in range(4, ws.max_row + 1):
            numero, pergunta = ws[f"B{n}"].value, ws[f"C{n}"].value
            if pergunta and re.fullmatch(r"\d+(\.0)?", _texto(numero)):
                itens.append({"linha": n, "chave": chave_pergunta(ws.title, pergunta), "numero": _texto(numero),
                              "pergunta": _texto(pergunta)})
        saida.append((ws.title, itens))
    return saida


def ler_checklist(wb, avisos):
    respostas = {}
    for aba, itens in perguntas(wb):
        ws = wb[aba]
        for item in itens:
            marcadas = [r for r, col, _ in RESPOSTAS if norm(ws[f"{col}{item['linha']}"].value) == "x"]
            obs = _texto(ws[f"H{item['linha']}"].value)
            if len(marcadas) > 1:
                avisos.append(f"{aba}, pergunta {item['numero']}: mais de uma resposta marcada.")
            if len(marcadas) == 1 or obs:
                respostas[item["chave"]] = {"r": marcadas[0] if len(marcadas) == 1 else "", "obs": obs}
    return respostas


def ler_campos(ws, formulario, avisos, marcados):
    campos = {}
    tipos = {c.chave: c.tipo for c in [*CAMPOS[formulario], *CAMPOS_ITEM]}
    for chave, ref in celulas(ws, formulario).items():
        bruto = ws[ref].value
        tipo = tipos.get(chave, "data")
        if tipo == "data":
            campos[chave], aviso = _data(bruto)
            if aviso and not campos[chave]:
                avisos.append(f"{ROTULOS[chave]}: {aviso}")
        elif tipo == "marca":
            # "Outros:__Manutenção____" vira "Outros: Manutenção"
            campos[chave] = " / ".join(" ".join(m.replace("_", " ").split()) for m in marcados(_texto(bruto)))
        elif isinstance(bruto, (date, datetime)):
            campos[chave] = bruto.strftime("%d/%m/%Y")
        else:
            texto = _texto(bruto)
            # Modelos do formulário em branco ("GM-XXX-XX/20XX", "28/") não são dados.
            campos[chave] = "" if texto == "28/" or "XXX" in texto else texto
    return campos


def ficha_do(registro):
    return getattr(registro, "ficha", None) or DetalheFormulario(registro=registro)


MOMENTOS = [rotulo for _, rotulo in ComplementoAcao.MOMENTOS]
