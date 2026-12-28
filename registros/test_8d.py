"""8D (FOR.106) sintético: mesmas abas e células do formulário, sem dados reais."""
import io
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from registros import formularios, importacao_formularios as imp, plano, relatorios
from registros.importacao import mapa_colaboradores
from registros.models import DetalheFormulario, RegistroQualidade as R
from registros.test_a3_moc import _Base
from registros.test_formularios import _bytes


def for106(valores=None):
    wb = Workbook()
    d1 = wb.active
    d1.title = "D1 Problem Description"
    for nome in ("D2 Team member", "D3 Containment action", "D4 Identified with Process flow",
                 "D4 Identified with fishbone", "D4 Verified &D5 D6 D7", "D8 closure"):
        wb.create_sheet(nome)
    d1["A1"], d1["B3"] = "D1:PROBLEM DESCRIPTION", "Who is affected by the problem?"
    d4 = wb["D4 Verified &D5 D6 D7"]
    for n in range(8, 18):
        for col in "JKMNOP":
            d4[f"{col}{n}"] = "Q:  \nA:  "
    d8 = wb["D8 closure"]
    for ref in ("F4", "J4", "F5", "J5"):
        d8[ref] = " £"
    d8["N4"], d8["N5"] = "Closed Date/ Data de encerramento:", "Approved by/ Aprovado por:"
    for (aba, ref), texto in (valores or {}).items():
        wb[aba][ref] = texto
    return _bytes(wb)


D3, D4, P = "D3 Containment action", "D4 Verified &D5 D6 D7", "D4 Identified with fishbone"
PREENCHIDO = {
    ("D1 Problem Description", "A56"): "Registro: 8D-TEC-001/2026 · Unidade: Unidade Teste · Abertura: 01/04/2026",
    ("D1 Problem Description", "B4"): "Cliente da linha 1", ("D1 Problem Description", "C4"): "Linha 2",
    ("D1 Problem Description", "B50"): "Peça fora da medida",
    ("D2 Team member", "C4"): "Maria Souza", ("D2 Team member", "B7"): "Ana", ("D2 Team member", "C7"): "Qualidade",
    (D3, "B4"): 1, (D3, "C4"): "Segregar lote", (D3, "D4"): "Maria Souza", (D3, "E4"): "Concluído · 02/04/2026",
    (P, "B10"): "Falta de treino", (P, "J20"): "Umidade",
    (D4, "D8"): "Treinamento", (D4, "I8"): "Y", (D4, "J8"): "Q: Por que errou?\nA: Sem treino",
    (D4, "Q8"): "Treinar equipe", (D4, "R8"): "Maria Souza", (D4, "S8"): date(2099, 1, 10),
    (D4, "X8"): "Revisar procedimento", (D4, "Y8"): "POP-1", (D4, "Z8"): "Maria Souza", (D4, "AA8"): date(2099, 2, 1),
    ("D8 closure", "F4"): "R", ("D8 closure", "N5"): "Approved by/ Aprovado por: Ana",
}


class OitoDTests(_Base):
    def test_importa_e_reexporta_sem_mudar(self):
        reg = self.importar(for106(PREENCHIDO), "sem numero.xlsx")
        self.assertEqual((reg.numero, reg.tipo, reg.descricao, reg.data_abertura),
                         ("8D-TEC-001/2026", "8D", "Peça fora da medida", date(2026, 4, 1)))
        d = reg.ficha.dados
        self.assertEqual((d["d1_quem_afetado"], d["d1_quem_afetado_nao"], d["d2_membros"]),
                         ("Cliente da linha 1", "Linha 2", "Ana ; Qualidade"))
        self.assertEqual((d["ish_oc_mao_de_obra"], d["ish_oc_meio_ambiente"], d["d4o1_validado"], d["d4o1_porques"]),
                         ("Falta de treino", "Umidade", "Sim", "Q: Por que errou? A: Sem treino"))
        self.assertEqual((d["d8_resultado"], d["d8_aprovador"]), ("Aceito", "Ana"))
        acoes = [plano.valores(a, c) for a, c in plano.acoes_do_registro(reg)]
        self.assertEqual([(v["descricao"], v["referencia"], v["classificacao"], v["problema"]) for v in acoes], [
            ("Segregar lote", "D3", "", ""), ("Treinar equipe", "", "Corretiva", "Treinamento"),
            ("Revisar procedimento", "", "Preventiva", "Treinamento")])
        self.assertEqual((acoes[0]["status"], acoes[0]["prazo_inicial"]), (plano.COMPLETA, "2026-04-02"))

        wb = self.ida_e_volta(reg, "FOR106", for106(), "8D-TEC-001-2026.xlsx")
        self.assertEqual((wb[D3]["C4"].value, wb[D4]["Q8"].value, wb[D4]["X8"].value, wb[D4]["J8"].value),
                         ("Segregar lote", "Treinar equipe", "Revisar procedimento", "Q: Por que errou?\nA: Sem treino"))
        self.assertEqual((wb["D8 closure"]["F4"].value, wb["D8 closure"]["J4"].value), ("R", "£"))
        self.assertTrue(wb[D3].column_dimensions["H"].hidden)
        self.assertTrue(wb[D4].column_dimensions["AE"].hidden)

    def test_acao_fica_na_linha_do_fator_e_limite_de_linhas(self):
        reg = R.objects.create(numero="8D-TEC-002/2026", tipo="8D", unidade=self.unidade, descricao="Problema x")
        DetalheFormulario.objects.create(registro=reg, dados={"d4o1_fator": "Outro", "d4f1_fator": "Inspeção"})
        nova = lambda **kw: plano.gravar(reg, None, None, kw, self.user, mapa_colaboradores())
        nova(descricao="Calibrar", problema="Inspeção")
        nova(descricao="Solta")
        wb = load_workbook(io.BytesIO(formularios.gerar(self.template("FOR106", for106()), reg)))
        ws = wb[D4]
        self.assertEqual((ws["Q13"].value, ws["Q9"].value, ws["Q8"].value), ("Calibrar", "Solta", ""))
        self.assertIn("8D-TEC-002/2026", wb["D1 Problem Description"]["A56"].value)
        self.assertEqual(wb["D1 Problem Description"]["B50"].value, "Problema x")
        for i in range(8):
            nova(descricao=f"Conter {i}", referencia="D3")
        with self.assertRaisesMessage(formularios.ErroPlanilha, "contenção"):
            formularios.gerar(self.template("FOR106", for106()), reg)

    def test_telas_e_relatorio(self):
        self.client.force_login(self.user)
        self.client.post(reverse("registros:templates"), {
            "formulario": "FOR106", "codigo": "FOR.106", "arquivo": SimpleUploadedFile("8d.xlsx", for106())})
        reg = R.objects.create(numero="8D-TEC-003/2026", tipo="8D", unidade=self.unidade, descricao="x")
        self.assertEqual(relatorios.formulario_do_registro(reg), "FOR106")
        detalhe = self.client.get(reverse("registros:detalhe", args=[reg.pk]))
        self.assertContains(detalhe, "Gerar 8D (FOR.106)")
        self.assertNotContains(detalhe, "FOR.134")
        url = reverse("registros:ficha", args=[reg.pk])
        self.assertContains(self.client.get(url), "Ishikawa da fuga")
        self.client.post(url, {"d2_lider": "Ana", "d8_efetivo": ["Sim"]})
        self.assertEqual(DetalheFormulario.objects.get().dados, {"d2_lider": "Ana", "d8_efetivo": "Sim"})
        self.assertContains(self.client.get(reverse("registros:acao", args=[reg.pk])), "Etapa do 8D")
        self.assertEqual(self.client.get(reverse("registros:gerar", args=[reg.pk, "FOR106"])).status_code, 200)
