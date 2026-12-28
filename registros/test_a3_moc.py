"""A3 (FOR.114) e MOC sintéticos (mesmas células dos formulários, sem dados reais)."""
import io
from datetime import date, datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from registros import formularios, importacao_formularios as imp, moc, plano
from registros.models import DetalheFormulario, DetalheRNC, RegistroQualidade as R
from registros.test_formularios import Base, _bytes


CHECK = "Check List (Folha de Verificaçã"
FERRAMENTAS_A3 = {
    ("Gráfico de Pareto", "B6"): "Setup", ("Gráfico de Pareto", "C6"): 9,
    ("Gráfico de Pareto", "B7"): "Quebra", ("Gráfico de Pareto", "C7"): 4,
    **{("Gráfico de Pareto", f"B{n}"): None for n in range(8, 13)},
    (CHECK, "D4"): "Bancada", (CHECK, "I4"): datetime(2026, 4, 3), (CHECK, "C7"): "Gabarito", (CHECK, "F7"): True,
    (CHECK, "G7"): "Gasto", (CHECK, "C8"): "Limpeza", (CHECK, "E8"): True,
    ("Gráfico Geral", "B5"): "Título: Defeitos", ("Gráfico Geral", "B7"): "Risco", ("Gráfico Geral", "C7"): 12,
    ("Carta de Tendência", "B7"): "Peças", ("Carta de Tendência", "C7"): 5, ("Carta de Tendência", "E7"): 7.5,
    ("Antes x Depois", "B6"): "Bancada", ("Antes x Depois", "J6"): "Sem padrão", ("Antes x Depois", "R6"): "Padronizada",
}


def for114(valores=None, ferramentas=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "A3"
    for n in range(28, 43):
        for col in "MNO":
            ws[f"{col}{n}"] = False
    for ref, texto in {"B2": "A3", "C2": "Problema:", "B4": "A3 Nº:", "D4": "Laboratório:", "F27": "Descrição",
                       **(valores or {})}.items():
        ws[ref] = texto
    for faixa in ("B8:E17", "F11:O17", "B19:E30", "B32:E50", "F44:O50"):
        ws.merge_cells(faixa)
    ish = wb.create_sheet("Diagrama de Ishikawa")
    for linha in (7, 10, 13, 16, 20, 23, 26, 29):
        for col in (2, 13, 27):
            ish.merge_cells(start_row=linha, start_column=col, end_row=linha + 1, end_column=col + 6)
    pq = wb.create_sheet("5 Porquês")
    pq["C7"], pq["C19"] = "1° Por quê?", "1° Por quê?"
    bs = wb.create_sheet("Brainstorming")
    bs["B4"], bs["B12"], bs["B16"] = "PARTICIPANTES", "PROBLEMA ", "IDEIAS"
    for nome in ("Gráfico de Pareto", "Check List (Folha de Verificaçã", "Gráfico Geral", "Carta de Tendência",
                 "Antes x Depois"):
        wb.create_sheet(nome)
    for n in range(6, 13):
        wb["Gráfico de Pareto"][f"B{n}"], wb["Gráfico de Pareto"][f"C{n}"] = f"Exemplo {n - 5}", 20 - n
    wb["Gráfico Geral"]["B5"], wb["Gráfico Geral"]["B7"], wb["Gráfico Geral"]["C7"] = "Título: XXXX", "Exemplo 1", 35
    wb["Carta de Tendência"]["B7"], wb["Carta de Tendência"]["C7"] = "Exemplo 1", 50
    for n in range(7, 28):
        wb["Check List (Folha de Verificaçã"][f"E{n}"] = wb["Check List (Folha de Verificaçã"][f"F{n}"] = False
    for (aba, ref), texto in (ferramentas or {}).items():
        wb[aba][ref] = texto
    return _bytes(wb)


A3 = {"C4": "TEC-A3-001-2026", "E4": "Unidade Teste", "D2": "Retrabalho alto", "C5": datetime(2026, 4, 1),
      "E5": "Maria Souza", "G6": "X", "B8": "Histórico\nem duas linhas", "F28": "Treinar equipe",
      "G28": "Planeada / Planejada", "H28": "Y", "I28": "Maria Souza", "J28": datetime(2099, 1, 10), "M28": True}


def moc_arquivo(valores=None):
    wb = Workbook()
    ab = wb.active
    ab.title = "Abertura"
    ab["F1"] = "Gestão de Mudança\nMOC (Management of Change)"
    pr = wb.create_sheet("Protocolo")
    ma = wb.create_sheet("Meio Ambiente")
    ma["A2"], ma["B2"] = "A mudança irá gerar:", "Sim"
    ma["A3"], ma["A4"] = "Resíduos?", "Emissões?"
    ma["A6"], ma["G6"], ma["A7"] = "Responsável:      ", "Data:", "Observações: "
    pl = wb.create_sheet("Plano de execução")
    pl["A2"], pl["A21"], pl["G21"], pl["A22"] = "O que", "Responsável:  ", "Data:", "Observações: "
    ap = wb.create_sheet("Aprovação")
    ap["B72"], ap["D72"], ap["M72"] = "Responsável pela Mudança (nome):", "Visto:", "Data:"
    pr["N13"] = "A avaliação está preenchida e coerente?\n(  ) Sim       (  ) Não"
    for (aba, ref), texto in (valores or {}).items():
        wb[aba][ref] = texto
    return _bytes(wb)


MOC = {
    ("Abertura", "A8"): "Nova máquina", ("Abertura", "A14"): "Maria Souza", ("Abertura", "M14"): datetime(2026, 5, 1),
    ("Abertura", "J16"): "x", ("Abertura", "O24"): "x", ("Abertura", "C22"): "x", ("Abertura", "E22"): "Ana",
    ("Protocolo", "N13"): "A avaliação está preenchida e coerente?\n(X) Sim       (  ) Não",
    ("Meio Ambiente", "C3"): "x", ("Meio Ambiente", "E3"): "sem resíduo",
    ("Meio Ambiente", "A6"): "Responsável: Ana", ("Meio Ambiente", "G6"): "Data: 02/05/2026",
    ("Plano de execução", "A3"): "Instalar", ("Plano de execução", "B3"): "Máquina velha",
    ("Plano de execução", "C3"): "Fornecedor", ("Plano de execução", "F3"): datetime(2099, 2, 1),
    ("Plano de execução", "G3"): "R$ 10", ("Plano de execução", "H3"): "Concluído",
    ("Aprovação", "C7"): "Ana", ("Aprovação", "F7"): "x", ("Aprovação", "J65"): "x",
    ("Aprovação", "D72"): "Visto: AB",
}


class _Base(Base):
    def ida_e_volta(self, reg, codigo, template, arquivo):
        dados = formularios.gerar(self.template(codigo, template), reg)
        imp.marcar_troca(reg, codigo)
        lido = formularios.ler(dados, arquivo)
        res = imp.comparar(lido, reg.numero)
        self.assertEqual((res["erro"], res["mudancas"]), ("", []))
        self.assertEqual([a["mudancas"] for a in res["acoes"] if a["acao"] != "igual"], [])
        # sem a base da última troca, o que o arquivo traz também tem de ser igual ao Calibra
        atual = imp.valores_atuais(R.objects.get(pk=reg.pk), codigo)
        for campo, valor in atual.items():
            if valor and campo != "unidade":
                self.assertEqual(imp._texto(lido["campos"].get(campo)), imp._texto(valor), campo)
        return load_workbook(io.BytesIO(dados))


class A3Tests(_Base):
    def test_importa_e_reexporta_sem_mudar(self):
        reg = self.importar(for114(A3), "sem numero.xlsx")
        self.assertEqual((reg.numero, reg.tipo, reg.descricao, reg.data_abertura),
                         ("A3-TEC-001/2026", "A3", "Retrabalho alto", date(2026, 4, 1)))
        self.assertEqual(reg.ficha.dados["a3_ferramentas"], "Brainstorming")
        v = plano.valores(*plano.acoes_do_registro(reg)[0])
        self.assertEqual((v["prioridade"], v["eficaz"], v["prazo_inicial"]), ("S", "Eficaz", "2099-01-10"))
        DetalheRNC.objects.create(
            registro=reg, ishikawa={"metodo": "Sem padrão"}, brainstorming={"participantes": "Ana\nBia", "ideias": "Treinar"},
            porques=[{"problema": "P", "itens": [["Por quê?", "Porque"]] + [["", ""]] * 4, "causa": "C"}])
        reg = R.objects.get(pk=reg.pk)
        wb = self.ida_e_volta(reg, "FOR114", for114(), "A3-TEC-001-2026.xlsx")
        self.assertEqual((wb["A3"]["C4"].value, wb["A3"]["M28"].value, wb["A3"]["N28"].value), ("TEC-A3-001-2026", True, False))
        self.assertTrue(wb["A3"].column_dimensions["P"].hidden)

    def test_telas(self):
        self.client.force_login(self.user)
        reg = R.objects.create(numero="A3-TEC-002/2026", tipo="A3", unidade=self.unidade, descricao="x")
        url = reverse("registros:tratativa", args=[reg.pk])
        self.assertNotContains(self.client.get(url), 'name="classificacao"')
        self.client.post(url, {"causa_raiz": "Falta de padrão", "ish_metodo": "Sem padrão"})
        reg.refresh_from_db()
        self.assertEqual((reg.causa_raiz, reg.rnc.ishikawa), ("Falta de padrão", {"metodo": "Sem padrão"}))
        self.client.post(reverse("registros:ficha", args=[reg.pk]), {"a3_lider": "Ana", "a3_ferramentas": ["Check List"]})
        self.assertEqual(DetalheFormulario.objects.get().dados, {"a3_lider": "Ana", "a3_ferramentas": "Check List"})
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[reg.pk])), "Ferramentas de causa raiz")


class FerramentasA3Tests(_Base):
    def test_modelo_em_branco_nao_vira_dado(self):
        campos = formularios.ler(for114(A3), "a.xlsx")["campos"]
        self.assertEqual(campos["pareto"], [])
        self.assertEqual([c for c, v in campos.items() if v and c.startswith(("a3_check", "a3_geral", "a3_carta", "a3_antes"))], [])

    def test_importa_as_tabelas_e_reexporta_sem_mudar(self):
        reg = self.importar(for114(A3, FERRAMENTAS_A3), "sem numero.xlsx")
        d = reg.ficha.dados
        self.assertEqual(reg.rnc.pareto, [["Setup", 9], ["Quebra", 4]])
        self.assertEqual((d["a3_check_descricao"], d["a3_check_data"], d["a3_check_itens"]),
                         ("Bancada", "2026-04-03", "Gabarito | Não | Gasto\nLimpeza | Sim"))
        self.assertEqual((d["a3_geral_titulo"], d["a3_geral_itens"]), ("Defeitos", "Risco | 12"))
        self.assertEqual((d["a3_carta_status"], d["a3_carta_valores"]), ("Peças", "6=5; 8=7.5"))
        self.assertEqual(d["a3_antes_depois"], "Bancada | Sem padrão | Padronizada")
        wb = self.ida_e_volta(reg, "FOR114", for114(), "A3-TEC-001-2026.xlsx")
        self.assertEqual((wb[CHECK]["F7"].value, wb[CHECK]["E8"].value, wb[CHECK]["E7"].value), (True, True, False))
        self.assertEqual((wb["Gráfico de Pareto"]["B6"].value, wb["Gráfico Geral"]["C7"].value,
                          wb["Carta de Tendência"]["E7"].value, wb["Antes x Depois"]["R6"].value),
                         ("Setup", 12, 7.5, "Padronizada"))


class MocTests(_Base):
    def test_importa_e_reexporta_sem_mudar(self):
        reg = self.importar(moc_arquivo(MOC), "MOC-TEC-001-2026.xlsx")
        self.assertEqual((reg.tipo, reg.descricao, reg.data_abertura), ("MOC", "Nova máquina", date(2026, 5, 1)))
        d = reg.ficha.dados
        self.assertEqual((d["moc_duracao"], d["moc_tipo"], d["moc_ma_envolvida"], d["moc_ma_coerente"]),
                         ("Temporária", moc.TIPOS[1], "Sim", "Sim"))
        self.assertEqual((d["moc_ma_inicio"], d["moc_eficacia"], d["moc_ma_rodape_data"], d["moc_final_visto"]),
                         ("Aprovado", "Parcialmente", "02/05/2026", "AB"))
        self.assertEqual([(v["r"], v["obs"]) for v in d["checklist"].values()], [("N", "sem resíduo")])
        v = plano.valores(*plano.acoes_do_registro(reg)[0])
        self.assertEqual((v["como"], v["recursos"], v["status"]), ("Fornecedor", "R$ 10", plano.COMPLETA))
        wb = self.ida_e_volta(reg, "MOC", moc_arquivo(), "MOC-TEC-001-2026.xlsx")
        self.assertEqual(wb["Protocolo"]["N6"].value, "Nº MOC: MOC-TEC-001/2026")
        self.assertIn("E22:K22", [str(f) for f in wb["Abertura"].merged_cells.ranges])

    def test_tela_salva_area_e_checklist(self):
        self.client.force_login(self.user)
        self.client.post(reverse("registros:templates"), {
            "formulario": "MOC", "codigo": "LATAM-FR-QMS-19", "arquivo": SimpleUploadedFile("m.xlsx", moc_arquivo())})
        reg = R.objects.create(numero="MOC-TEC-002/2026", tipo="MOC", unidade=self.unidade, descricao="x")
        url = reverse("registros:ficha", args=[reg.pk])
        self.assertContains(self.client.get(url), "Resíduos?")
        self.client.post(url, {"moc_ma_inicio": ["Aprovado"], "ck0_r": "S"})
        d = DetalheFormulario.objects.get().dados
        self.assertEqual((d["moc_ma_inicio"], [v["r"] for v in d["checklist"].values()]), ("Aprovado", ["S"]))
        self.assertEqual(self.client.get(reverse("registros:gerar", args=[reg.pk, "MOC"])).status_code, 200)
        self.assertEqual(self.client.get(reverse("registros:gerar", args=[reg.pk, "FOR114"])).status_code, 302)
