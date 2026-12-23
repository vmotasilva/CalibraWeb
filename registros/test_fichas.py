"""FOR.137 e FOR.135 sintéticos (mesmos rótulos e células dos formulários, sem dados reais)."""
import io
from datetime import date, datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from registros import formularios, importacao_formularios as imp, outros, plano
from registros.models import DetalheFormulario, RegistroQualidade as R
from registros.test_formularios import Base, _bytes
from shared.models import AcaoOcorrencia

CABECALHO_137 = [
    "Nº Ação | Acción", "Check List / Imput", "Referência (Nº) do Check List / Imput", "Problema / Necessidade", "KPI",
    "Descrição da Ação", "Classificação|\nClasificación", "Situação da Mudança", "Status", "Prioridad",
    "Quem|Quién?\nResponsavel", "Quando| Cuando\n1° Deadline", "Quando| Cuando\n2º Deadline", "COMENTARIOS",
    "Ação Eficaz | Acción Eficaz?",
]
TIPO = "(  ) Regulatório    (  ) QMS/SGI    (  ) Outros:__________"
SIM_NAO = "(  ) Sim          (  ) Não"


def for137(valores=None, acoes=(), respostas=()):
    wb = Workbook()
    ws = wb.active
    ws.title = "Relatório de Gestão de Mudança"
    for ref, texto in {
        "C2": "Relatório de Gestão de Mudança", "B5": "Unidade:", "F5": "Data da abertura:", "B6": "Solicitante:",
        "F6": "Nº do Registro:", "G6": "GM-XXX-XX/20XX", "B7": "Tipo de mudança:", "C7": TIPO,
        "B14": "Situação Projetada (Após Mudança):", "B15": "Justificativa:", "B18": "EVIDÊNCIA:\n(antes)",
        "B42": "Mudança será implantada:", "C42": SIM_NAO, "B43": "Justificativa / parecer:",
        "B44": "Responsável pela decisão:", "F44": "Data:", "B45": "Justificativa / parecer:",
        "B46": "Responsável pela decisão:", "F46": "Data:", "B50": "TESTES PÓS-MUDANÇA",
        "B58": "EHS / TST", **(valores or {}),
    }.items():
        ws[ref] = texto
    for faixa in ("C5:E5", "G5:H5", "C6:E6", "G6:H6", "C7:H7", "B18:H18", "B19:H19", "B58:C58", "D58:F58", "C44:E44"):
        ws.merge_cells(faixa)
    pl = wb.create_sheet("Plano de ação")
    for i, titulo in enumerate(CABECALHO_137, 2):
        pl.cell(8, i, titulo)
    for n in range(9, 16):
        pl.cell(n, 2, n - 8)
    for n, a in enumerate(acoes, 9):
        for col, valor in a.items():
            pl[f"{col}{n}"] = valor
    ck = wb.create_sheet("H & S")
    ck["B3"] = "Referência (Nº)"
    for n, pergunta in ((5, "Há EPI disponível?"), (6, "O pessoal foi treinado?")):
        ck[f"B{n}"], ck[f"C{n}"] = n - 4, pergunta
    for ref, v in dict(respostas).items():
        ck[ref] = v
    return _bytes(wb)


def for135(valores=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Relatório de Revisão Gerencial"
    for ref, texto in {
        "C2": "RELATÓRIO DE REVISÃO GERENCIAL", "B4": "Laboratório:", "D4": "Período desta Revisão Gerencial:",
        "E4": "28/", "B5": "Nº Registro:", "C5": "RG-XXX-XX/20XX", "D5": "Data da realização desta reunião:",
        "B7": "Participantes:", "B13": "1. Ações de acompanhamento", "B14": "2. Resultados de auditorias",
        **(valores or {}),
    }.items():
        ws[ref] = texto
    return _bytes(wb)


ACAO = {"C": "H & S", "D": "2", "G": "Treinar equipe", "I": "Antes da Mudança", "J": "En Curso/Andamento",
        "M": datetime(2099, 1, 10)}
PREENCHIDO = {
    "C5": "Unidade Teste", "G5": datetime(2026, 2, 1), "C6": "Maria Souza", "G6": "GM-TEC-001/2026",
    "C7": "(X) Regulatório    (  ) QMS/SGI    (X) Outros:__Sistema__", "C14": "Novo fluxo", "B19": "Foto no drive",
    "C42": "(X) Sim          (  ) Não", "C43": "Aprovado", "C45": "Aprovado também", "G46": datetime(2026, 3, 1),
    "D58": "Ana", "G58": datetime(2026, 4, 1),
}


class GestaoMudancaTests(Base):
    def test_le_formulario_plano_e_checklist(self):
        reg = self.importar(for137(PREENCHIDO, [ACAO], {"E5": "x", "H6": "agendar"}), "GM-TEC-001-2026.xlsx")
        self.assertEqual((reg.tipo, reg.data_abertura, reg.descricao), ("GESTAO_MUDANCA", date(2026, 2, 1), "Novo fluxo"))
        d = reg.ficha.dados
        self.assertEqual(d["tipo_mudanca"], "Regulatório / Outros: Sistema")
        self.assertEqual((d["parecer1"], d["parecer2"], d["decisao_data2"]), ("Aprovado", "Aprovado também", "2026-03-01"))
        self.assertEqual((d["evidencia_antes"], d["ehs_nome"], d["ehs_data"]), ("Foto no drive", "Ana", "2026-04-01"))
        self.assertEqual(sorted((v["r"], v["obs"]) for v in d["checklist"].values()), [("", "agendar"), ("S", "")])
        v = plano.valores(*plano.acoes_do_registro(reg)[0])
        self.assertEqual((v["entrada"], v["referencia"], v["momento"]), ("H & S", "2", "Antes da Mudança"))

    def test_exportar_e_reimportar_nao_muda_nada(self):
        reg = self.importar(for137(PREENCHIDO, [ACAO], {"E5": "x", "G6": "x"}), "GM-TEC-001-2026.xlsx")
        dados = formularios.gerar(self.template("FOR137", for137()), reg)
        imp.marcar_troca(reg, "FOR137")
        previa = imp.criar_previa(dados, "GM-TEC-001-2026.xlsx", self.user)
        res = imp.comparar(previa.dados, reg.numero)
        self.assertEqual((res["erro"], res["mudancas"]), ("", []))
        self.assertEqual([(a["acao"], a["mudancas"]) for a in res["acoes"]], [("igual", [])])
        self.assertTrue(load_workbook(io.BytesIO(dados))["Plano de ação"].column_dimensions["Q"].hidden)

    def test_tela_salva_checklist_e_campos(self):
        self.client.force_login(self.user)
        self.client.post(reverse("registros:templates"), {
            "formulario": "FOR137", "codigo": "FOR.137", "arquivo": SimpleUploadedFile("m.xlsx", for137())})
        reg = R.objects.create(numero="GM-TEC-002/2026", tipo="GESTAO_MUDANCA", unidade=self.unidade, descricao="x")
        url = reverse("registros:ficha", args=[reg.pk])
        self.assertContains(self.client.get(url), "Há EPI disponível?")
        self.client.post(url, {"solicitante": "Maria", "tipo_mudanca": ["QMS/SGI"], "ck0_r": "N", "ck0_obs": "falta"})
        d = DetalheFormulario.objects.get().dados
        self.assertEqual((d["solicitante"], d["tipo_mudanca"], [v["r"] for v in d["checklist"].values()]),
                         ("Maria", "QMS/SGI", ["N"]))
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[reg.pk])), "1 Não")
        self.assertEqual(self.client.get(reverse("registros:gerar", args=[reg.pk, "FOR137"])).status_code, 200)
        self.assertFalse(AcaoOcorrencia.objects.exists())


class RevisaoGerencialTests(Base):
    def test_exportar_e_reimportar_nao_muda_nada(self):
        reg = self.importar(for135({
            "C4": "Unidade Teste", "E5": datetime(2026, 5, 2), "C5": "RG-TEC-001/2026", "C7": "Ana\nBia",
            "C13": "Atas anteriores", "D14": "Sem achados",
        }), "RG-TEC-001-2026.xlsx")
        self.assertEqual(reg.ficha.dados, {"participantes": "Ana\nBia", "assunto1": "Atas anteriores",
                                           "analise2": "Sem achados"})
        dados = formularios.gerar(self.template("FOR135", for135()), reg)
        imp.marcar_troca(reg, "FOR135")
        previa = imp.criar_previa(dados, "RG-TEC-001-2026.xlsx", self.user)
        res = imp.comparar(previa.dados, reg.numero)
        self.assertEqual((res["erro"], res["mudancas"]), ("", []))
        self.assertIsNotNone(outros.aba_principal(load_workbook(io.BytesIO(dados)))[1])
