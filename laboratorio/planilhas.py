"""Modelo de planilha (para importar) e exportação dos registros de Rendimento HC e Retrabalho CF.

Os cabeçalhos seguem o formato que o importador reconhece sozinho, então uma planilha exportada pode ser reimportada
(em outro ambiente, por exemplo) e o modelo vazio já vem pronto para ser preenchido.
"""
import io
import re
from collections import defaultdict
from datetime import datetime, time

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill

from .hc_importacao import ALIAS_MATERIAL
from .models import (
    CFCadastro,
    CFCampoFormulario,
    HCCadastro,
    HCCampoFormulario,
    RendimentoHCItem,
    RetrabalhoCFItem,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_ORIGEM_NOME = dict(CFCadastro.ORIGEM_CHOICES)


def _nome_curto_material(m):
    """Mesmo critério do importador para reconhecer a coluna do material."""
    for nome, aliases in ALIAS_MATERIAL.items():
        if m.nome == nome:
            return {"ORMA": "Orma", "POLY": "Poly", "STYLIS": "Stylis", "POLYBLUEUV": "Poly Blue UV",
                    "OUTROSFABRICANTES": "Outros Fabricantes"}[aliases[0]]
    return m.nome.split("/")[0].strip()


# --------------------------------------------------------------------------- colunas
def _turno_forms(nome):
    """'TURNO 02' -> '2º turno' (como o Forms grava na aba Respostas)."""
    m = re.search(r"[1-9]", nome or "")
    return f"{m.group()}º turno" if m else (nome or "")


def _inicio(r):
    """Carimbo do lançamento (colunas 'Start time'/'Completion time'): data + hora; sem hora, meia-noite da data."""
    return datetime.combine(r.data, r.hora or time(0, 0))


def colunas_hc():
    """[(cabeçalho, função(registro, quantidades) -> valor)] exatamente na ordem/nomes da aba 'Respostas' da planilha
    original (exportação do Microsoft Forms): Id, Start time, Completion time, Email, Name, Turno, Data, ..., Date."""
    materiais = list(HCCadastro.objects.filter(tipo=HCCadastro.TIPO_MATERIAL, ativo=True))
    motivos = list(HCCadastro.objects.filter(tipo=HCCadastro.TIPO_MOTIVO, ativo=True))

    def curto(m):
        n = _nome_curto_material(m)
        return "Poly BLUE UV" if n == "Poly Blue UV" else n

    def nome_usuario(r, q=None):
        return (r.usuario.get_full_name() or r.usuario.get_username()) if r.usuario_id else None

    cols = [
        ("Id", lambda r, q: int(r.chave_importacao[3:]) if (r.chave_importacao or "").startswith("id:") else r.pk),
        ("Start time", lambda r, q: _inicio(r)),
        ("Completion time", lambda r, q: _inicio(r)),
        ("Email", lambda r, q: (r.usuario.email if r.usuario_id and r.usuario.email else "anônima")),
        ("Name", nome_usuario),
        ("Turno", lambda r, q: _turno_forms(r.turno_nome)),
        ("Data", lambda r, q: r.data),
        ("Colaborador", lambda r, q: r.colaborador_display),
        ("Número da Garra", lambda r, q: r.numero_garra),
        ("Tipo de Garra", lambda r, q: r.tipo_garra.nome if r.tipo_garra_id else ""),
        ("Quantidade de Lentes", lambda r, q: r.qtd_lentes),
    ]
    cols += [(f"Quantidade de {curto(m)}", (lambda m: lambda r, q: q.get((RendimentoHCItem.PROD_MATERIAL, m.pk)))(m)) for m in materiais]
    cols.append(("Teve Retrabalho ?", lambda r, q: "Sim" if r.teve_retrabalho else "Não"))
    cols += [
        (("Quantidade Retrabalho Poly BLUE UV" if curto(m) == "Poly BLUE UV" else f"Quantidade Retrabalho de {curto(m)}"),
         (lambda m: lambda r, q: q.get((RendimentoHCItem.RET_MATERIAL, m.pk)))(m))
        for m in materiais
    ]
    cols += [(f"Retrabalho {m.nome}", (lambda m: lambda r, q: q.get((RendimentoHCItem.RET_MOTIVO, m.pk)))(m)) for m in motivos]
    cols += [
        ("I", lambda r, q: None),
        ("Retrabalho Total", lambda r, q: r.qtd_retrabalho),
        ("Date", lambda r, q: r.data),
    ]
    return cols


def colunas_cf():
    motivos = list(CFCadastro.objects.filter(tipo="MOTIVO", ativo=True))
    cols = [
        ("Id", lambda r, q: int(r.chave_importacao[3:]) if (r.chave_importacao or "").startswith("id:") else None),
        ("Data", lambda r, q: r.data),
        ("Hora", lambda r, q: r.hora.strftime("%H:%M") if r.hora else ""),
        ("Turno", lambda r, q: r.turno_nome),
        ("Número do Lote", lambda r, q: r.numero_lote),
        ("Total de Lentes no Lote", lambda r, q: r.total_lentes),
        ("Máquina", lambda r, q: r.maquina_nome),
        ("Tratamento", lambda r, q: r.tratamento_nome),
        ("Colaborador CF - Responsável Inspeção do Lote", lambda r, q: r.colaborador_cf_display),
        ("Necessidade Retrabalho?", lambda r, q: "Sim" if r.teve_retrabalho else "Não"),
    ]
    # a planilha original ordena os blocos AR, HC, CF (o cadastro traz AR, CF, HC)
    ordem_origem = {"AR": 0, "HC": 1, "CF": 2}
    motivos.sort(key=lambda m: ordem_origem.get(m.grupo, 9))  # sort estável: mantém a ordem do cadastro dentro do bloco
    cols += [(_cabecalho_motivo_cf(m), (lambda m: lambda r, q: q.get(m.pk))(m)) for m in motivos]
    cols += [
        ("Lote Reprovado?", lambda r, q: "Sim" if r.reprovado else "Não"),
        ("Motivo da Reprovação", lambda r, q: r.motivo_reprovacao),
        ("Colaborador AR - Responsável Montagem Lote", lambda r, q: r.colaborador_ar_display),
    ]
    cols += [(c.rotulo, (lambda c: lambda r, q: (r.extras or {}).get(c.chave))(c)) for c in CFCampoFormulario.objects.filter(sistema=False)]
    cols += [("Observações", lambda r, q: r.observacoes), ("Retrabalho Total", lambda r, q: r.qtd_retrabalho)]
    return cols


def _inicio(r):
    """Data/hora do preenchimento (Start time da planilha): data do lote + hora do lançamento."""
    if r.hora:
        return datetime.combine(r.data, r.hora)
    return datetime.combine(r.data, time(0, 0))


# nomes de motivo que a planilha original escreve diferente do cadastro do sistema: (origem, nome no sistema) -> nome na planilha
_NOME_MOTIVO_PLANILHA = {
    ("AR", "Batida / Risco de Anel"): "Batida _ Risco de Anel",
    ("HC", "Outros motivos"): "Outros motivos HC",
}


def _cabecalho_motivo_cf(m):
    nome = _NOME_MOTIVO_PLANILHA.get((m.grupo, m.nome), m.nome)
    return f"Retrabalho {m.grupo} - {m.grupo} - {nome}"


def _turno_cf(nome):
    """'TURNO 01' -> '1º Turno' (como está na aba 'Respostas' da planilha Retrabalho CF)."""
    m = re.fullmatch(r"\s*TURNO\s*0*([1-9])\s*", nome or "", re.IGNORECASE)
    return f"{m.group(1)}º Turno" if m else (nome or "")


def colunas_cf_respostas():
    """Colunas idênticas (nome e ordem) à aba 'Respostas' da planilha Retrabalho CF."""
    motivos = list(CFCadastro.objects.filter(tipo="MOTIVO", ativo=True))
    cols = [
        ("Id", lambda r, q: int(r.chave_importacao[3:]) if (r.chave_importacao or "").startswith("id:") else None),
        ("Start time", lambda r, q: _inicio(r)),
        ("Completion time", lambda r, q: _inicio(r)),
        ("Email", lambda r, q: (r.usuario.email if r.usuario_id else "")),
        ("Name", lambda r, q: ((r.usuario.get_full_name() or r.usuario.get_username()) if r.usuario_id else "")),
        ("Turno", lambda r, q: _turno_cf(r.turno_nome)),
        ("Data", lambda r, q: r.data),
        ("Número do Lote", lambda r, q: int(r.numero_lote) if (r.numero_lote or "").isdigit() else r.numero_lote),
        ("Total de Lentes no Lote", lambda r, q: r.total_lentes),
        ("Máquina", lambda r, q: r.maquina_nome),
        ("Tratamento", lambda r, q: r.tratamento_nome),
        ("Colaborador CF - Responsável Inspeção do Lote", lambda r, q: r.colaborador_cf_display),
        ("Necessidade Retrabalho?", lambda r, q: "Sim" if r.teve_retrabalho else "Não"),
    ]
    # a planilha original ordena os blocos AR, HC, CF (o cadastro traz AR, CF, HC)
    ordem_origem = {"AR": 0, "HC": 1, "CF": 2}
    motivos.sort(key=lambda m: ordem_origem.get(m.grupo, 9))  # sort estável: mantém a ordem do cadastro dentro do bloco
    cols += [(_cabecalho_motivo_cf(m), (lambda m: lambda r, q: q.get(m.pk))(m)) for m in motivos]
    cols += [
        ("Lote Reprovado?", lambda r, q: "Sim" if r.reprovado else "Não"),
        ("Motivo da Reprovação", lambda r, q: r.motivo_reprovacao),
        ("Colaborador AR - Responsável Montagem Lote", lambda r, q: r.colaborador_ar_display),
        ("i", lambda r, q: None),
        ("Retrabalho Total", lambda r, q: r.qtd_retrabalho),
        ("Date", lambda r, q: r.data),
    ]
    # dados que a planilha original não tem: ficam depois das colunas padrão, para não se perderem
    cols += [(c.rotulo, (lambda c: lambda r, q: (r.extras or {}).get(c.chave))(c)) for c in CFCampoFormulario.objects.filter(sistema=False)]
    return cols


def _exportar_cf_respostas(qs):
    cols = colunas_cf_respostas()
    quantidades = defaultdict(dict)
    for i in RetrabalhoCFItem.objects.filter(registro__in=qs).values_list("registro_id", "motivo_id", "quantidade"):
        quantidades[i[0]][i[1]] = i[2]
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Respostas")

    def celula(v):
        v = _valor(v)
        c = WriteOnlyCell(ws, value=v)
        if isinstance(v, datetime):
            c.number_format = "dd/mm/yyyy hh:mm:ss"
        elif hasattr(v, "year"):
            c.number_format = "dd/mm/yyyy"
        return c

    linhas = ([celula(f(r, quantidades.get(r.pk, {}))) for _h, f in cols]
              for r in qs.select_related("usuario").order_by("data", "hora", "id").iterator(chunk_size=1000))
    _escrever(ws, wb, [h for h, _f in cols], linhas)
    carimbo = timezone.localtime().strftime("%Y%m%d_%H%M")
    return _resposta(wb, f"Respostas_retrabalho_cf_{carimbo}.xlsx")


# --------------------------------------------------------------------------- instruções do modelo
INSTRUCOES = {
    "hc": [
        ("Como usar", "Preencha a aba 'Respostas' (um lançamento por linha, uma linha por garra) e importe em HMC > HC > Importar Planilha."),
        ("Data", "Obrigatória. Formato dd/mm/aaaa."),
        ("Quantidade de Lentes", "Obrigatória. Total de lentes da garra."),
        ("Turno / Tipo de Garra / Tratamento", "Use exatamente os nomes cadastrados (Regras de Turno, Cadastros base e Tratamentos)."),
        ("Colaborador", "Nome do colaborador (o sistema vincula ao RH; apelidos da Equipe HC também são reconhecidos)."),
        ("Quantidade de <material> / Quantidade Retrabalho de <material>", "Lentes produzidas e retrabalhadas por material. Deixe em branco o que não se aplica."),
        ("Retrabalho <motivo>", "Quantidade retrabalhada por motivo. O total de retrabalho é a soma desses campos."),
        ("Id", "Opcional. Se informado, evita duplicar o lançamento ao reimportar a mesma planilha."),
        ("Colunas extras", "Colunas 'Teve Retrabalho ?' e 'Retrabalho Total' são informativas (calculadas pelo sistema)."),
        ("Formato", "Mesmo layout da aba 'Respostas' do Forms. 'Start time'/'Completion time' trazem data e hora do lançamento; 'Email'/'Name' o usuário que lançou."),
    ],
    "cf": [
        ("Como usar", "Preencha a aba 'Respostas' (uma linha por lote inspecionado) e importe em HMC > Controle Final > Importar Planilha."),
        ("Data", "Obrigatória. Formato dd/mm/aaaa."),
        ("Total de Lentes no Lote", "Obrigatória."),
        ("Turno / Máquina / Tratamento", "Use os nomes cadastrados; nomes diferentes ficam como texto até serem vinculados em Integrações."),
        ("Colaborador CF / Colaborador AR", "Inspetor do lote e responsável pela montagem."),
        ("Retrabalho <origem> - <origem> - <motivo>", "Quantidade retrabalhada por motivo (AR, HC ou CF). O total de retrabalho é a soma desses campos."),
        ("Lote Reprovado? / Motivo da Reprovação", "Sim/Não e, se reprovado, o motivo cadastrado."),
        ("Id", "Opcional. Se informado, evita duplicar o lote ao reimportar a mesma planilha."),
        ("Colunas extras", "'Necessidade Retrabalho?' e 'Retrabalho Total' são informativas (calculadas pelo sistema)."),
    ],
}


# --------------------------------------------------------------------------- geração
def _resposta(wb, nome_arquivo):
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type=XLSX)
    resp["Content-Disposition"] = f'attachment; filename="{nome_arquivo}"'
    return resp


def _valor(v):
    if v is None or isinstance(v, (int, float)):
        return v
    return v if hasattr(v, "year") else str(v)


def _escrever(ws, wb, cabecalhos, linhas):
    estilo_fonte, estilo_fundo = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="14284B")
    for i in range(len(cabecalhos)):
        ws.column_dimensions[_letra(i + 1)].width = 16
    cab = []
    for h in cabecalhos:
        c = WriteOnlyCell(ws, value=h)
        c.font, c.fill = estilo_fonte, estilo_fundo
        cab.append(c)
    ws.append(cab)
    ws.freeze_panes = "A2"
    for linha in linhas:
        ws.append(linha)


def _letra(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _planilha(cols, linhas, instrucoes):
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Respostas")
    _escrever(ws, wb, [h for h, _f in cols], linhas)
    ws2 = wb.create_sheet("Instruções")
    ws2.column_dimensions["A"].width = 48
    ws2.column_dimensions["B"].width = 110
    for par in [("Campo", "Orientação")] + instrucoes:
        ws2.append(list(par))
    return wb


def modelo(kind):
    cols = colunas_hc() if kind == "hc" else colunas_cf()
    nome = "modelo_rendimento_hc.xlsx" if kind == "hc" else "modelo_retrabalho_cf.xlsx"
    return _resposta(_planilha(cols, [], INSTRUCOES[kind]), nome)


def exportar(kind, qs):
    """Exporta os registros (queryset já filtrado) no formato do importador."""
    if kind == "hc":
        cols = colunas_hc()
        quantidades = defaultdict(dict)
        for i in RendimentoHCItem.objects.filter(registro__in=qs).values_list("registro_id", "tipo", "cadastro_id", "quantidade"):
            quantidades[i[0]][(i[1], i[2])] = i[3]
        qs = qs.select_related("usuario")
        nome = "rendimento_hc"
    else:
        return _exportar_cf_respostas(qs)
    linhas = ([_valor(f(r, quantidades.get(r.pk, {}))) for _h, f in cols] for r in qs.order_by("data", "id").iterator(chunk_size=1000))
    carimbo = timezone.localtime().strftime("%Y%m%d_%H%M")
    return _resposta(_planilha(cols, linhas, INSTRUCOES[kind]), f"{nome}_{carimbo}.xlsx")
