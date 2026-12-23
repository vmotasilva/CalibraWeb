"""FOR.071 e FOR.134 sintéticos (mesmos rótulos e células dos formulários, sem dados reais)."""
import base64
import io
from datetime import date, datetime

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from organization.models import Unidade
from registros import formularios, importacao_formularios as imp, plano
from registros.models import DetalheRNC, ImportacaoRegistro, RegistroQualidade as R, TemplateControle
from rh.models import Colaborador
from shared.models import AcaoOcorrencia
from shared.ocorrencias import listar_ocorrencias

MARCAS = {
    "C6": "(   ) Auditoria      (   ) Processo      (   ) Testes de Qualidade   (   ) Outros",
    "C8": "(   )  Crítico     (    )   Maior     (   )  Menor    (   ) Oportunidade de Melhoria",
    "C13": "(     ) Rara     (     ) Ocasional     (     ) Frequente",
    "C14": "(     ) Baixo    (     ) Médio     (     ) Alto",
    "C18": "(     ) Aprovar sob concessão   (     ) Rejeitar    (    ) Corrigir",
    "C22": "(    ) Eficaz     (     ) Não eficaz",
}
ROTULOS = {
    "B4": "Unidade:", "B5": "Nº da RNC:", "F5": "Data da Abertura:", "B6": "Origem:", "B8": "Classificação",
    "B9": "Requerimento/Requisito:", "B10": "Descrição da Não Conformidade:", "B11": "Evidência da Não Conformidade:",
    "B13": "Frequência:", "B14": "Risco:", "B16": "Causa Raiz:", "B17": "Ação de Contenção:",
    "B18": "Ação sobre a Não conformidade:", "B22": "Análise Crítica da Eficácia:",
    "B23": "Evidência da Implementação:", "B24": "Responsável:", "F24": "Data do Fechamento:",
}
CABECALHO_PLANO = ["Nº Ação | Acción", "Input", "Problema", "Lab", "KPI", "Descrição", "Classificação", "Status",
                   "Prioridad", "Quem", "1° Deadline", "Deadline", "COMENTARIOS", "Ação Eficaz"]


def _plano(ws, numero, acoes):
    ws["D5"] = numero
    for i, titulo in enumerate(CABECALHO_PLANO, 2):
        ws.cell(8, i, titulo)
    for n in range(9, 21):
        ws.cell(n, 2, n - 8)
    for n, a in enumerate(acoes, 9):
        for col, valor in a.items():
            ws[f"{col}{n}"] = valor


def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def for071(valores=None, acoes=()):
    wb = Workbook()
    ws = wb.active
    ws.title = "Relatório de Não Conformidade"
    for ref, v in {**ROTULOS, **MARCAS, **(valores or {})}.items():
        ws[ref] = v
    _plano(wb.create_sheet("Plano de Ação"), "", list(acoes))
    wb.create_sheet("Diagrama de Ishikawa")
    wb.create_sheet("5 Porquês")
    wb.create_sheet("Brainstorming")
    return _bytes(wb)


def for134(numero, acoes=()):
    wb = Workbook()
    wb.active.title = "Plano de ação"
    wb.active["D3"] = "Área"
    _plano(wb.active, numero, list(acoes))
    return _bytes(wb)


def marcar(ref, rotulo):
    return formularios._marcar(MARCAS[ref], [rotulo])


ACAO = {"G": "Treinar equipe", "H": "Corretiva", "I": "En Curso/Andamento", "J": "S", "K": "Maria Souza",
        "L": datetime(2099, 1, 10)}
PREENCHIDO = {
    "C4": "Unidade Teste", "C5": "RNC-TEC-001/2026", "G5": datetime(2026, 2, 1), "C6": marcar("C6", "Processo"),
    "C8": marcar("C8", "Maior"), "C10": "Peça fora do padrão", "C14": marcar("C14", "Alto"),
    "C16": "Falta de método", "C24": "Maria Souza",
}


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.maria = Colaborador.objects.create(matricula="1", nome_completo="Maria Souza", grupo="G")
        self.unidade = Unidade.objects.create(nome="Unidade Teste", codigo="TEC")

    def importar(self, dados, nome="RNC-TEC-001-2026.xlsx", **kw):
        previa = imp.criar_previa(dados, nome, self.user)
        numero = imp.numero_sugerido(previa.dados)
        imp.aplicar(previa, numero, self.user, **kw)
        return R.objects.get(numero=numero)

    def template(self, formulario, dados):
        return TemplateControle.objects.create(
            formulario=formulario, codigo=formulario, arquivo_base64=base64.b64encode(dados).decode())


class ImportacaoFormularioTests(Base):
    def test_le_rnc_e_cria_registro_e_acoes(self):
        reg = self.importar(for071(PREENCHIDO, [ACAO]))
        self.assertEqual((reg.tipo, reg.unidade, reg.origem, reg.data_abertura),
                         ("RNC", self.unidade, "Processo", date(2026, 2, 1)))
        self.assertEqual((reg.rnc.classificacao, reg.rnc.risco, reg.rnc.frequencia), ("MAIOR", "ALTO", ""))
        acao = AcaoOcorrencia.objects.get(origem="registro", ocorrencia_id=reg.pk)
        self.assertEqual((acao.status, acao.prazo, list(acao.responsaveis.all())),
                         ("ABERTA", date(2099, 1, 10), [self.maria]))

    def test_conflito_mantem_calibra_e_acao_nao_duplica(self):
        reg = self.importar(for071(PREENCHIDO, [ACAO]))
        R.objects.filter(pk=reg.pk).update(causa_raiz="Revisada no Calibra")
        outra = {**PREENCHIDO, "C16": "Outra causa"}
        previa = imp.criar_previa(for071(outra, [{**ACAO, "I": "Completa/Concluído"}]), "a.xlsx", self.user)
        res = imp.comparar(previa.dados, reg.numero)
        self.assertEqual([(m["campo"], m["conflito"]) for m in res["mudancas"]], [("causa_raiz", True)])
        imp.aplicar(previa, reg.numero, self.user)
        reg.refresh_from_db()
        self.assertEqual(reg.causa_raiz, "Revisada no Calibra")
        self.assertEqual(AcaoOcorrencia.objects.get().status, "CONCLUIDA")

    def test_gravar_em_lote_mantem_o_calibra_nos_conflitos(self):
        R.objects.create(numero="RNC-TEC-001/2026", tipo="RNC", unidade=self.unidade, descricao="Do FOR.164")
        self.client.force_login(self.user)
        url = reverse("registros:formularios")
        self.client.post(url, {"arquivo": [SimpleUploadedFile("RNC-TEC-001-2026.xlsx", for071(PREENCHIDO))]})
        self.client.post(url, {"acao": "confirmar_simples"})
        self.assertFalse(DetalheRNC.objects.exists())
        self.client.post(url, {"acao": "confirmar_mantendo"})
        self.assertEqual((R.objects.get().descricao, DetalheRNC.objects.get().classificacao), ("Do FOR.164", "MAIOR"))

    def test_numero_divergente_exige_escolha(self):
        previa = imp.criar_previa(for134("PA-TEC-001/2025", [ACAO]), "Plano-TEC-001-2026.xlsx", self.user)
        self.assertEqual(imp.numero_sugerido(previa.dados), "")
        self.assertTrue(imp.precisa_revisar(previa.dados, imp.comparar(previa.dados, "")))

    def test_texto_diferente_no_mesmo_numero_pergunta(self):
        reg = self.importar(for071(PREENCHIDO, [ACAO]))
        previa = imp.criar_previa(for071(PREENCHIDO, [{**ACAO, "G": "Comprar gabarito"}]), "a.xlsx", self.user)
        self.assertTrue(imp.comparar(previa.dados, reg.numero)["acoes"][0]["duvida"])
        imp.aplicar(previa, reg.numero, self.user, como_novas={"0"})
        self.assertEqual(AcaoOcorrencia.objects.count(), 2)


class IdaEVoltaTests(Base):
    def test_exportar_e_reimportar_nao_muda_nada(self):
        reg = self.importar(for071(PREENCHIDO, [
            ACAO,
            {"G": "Concluída", "I": "Completa/Concluído", "L": datetime(2020, 1, 1), "M": datetime(2020, 2, 1), "O": "Eficaz"},
            {"G": "Vencida", "I": "Planeada/Planejada", "L": datetime(2020, 3, 1)},
        ]))
        DetalheRNC.objects.filter(registro=reg).update(
            ishikawa={"materiais": "a\nb\nc\nd\ne\nf", "problema": "p"},
            porques=[{"problema": "x", "itens": [["por quê?", "porque"]] + [["", ""]] * 4, "causa": "c"}],
            brainstorming={"participantes": "Ana\nBia", "ideias": "uma\nduas"}, disposicao="CORRIGIR", eficacia="EFICAZ")
        R.objects.filter(pk=reg.pk).update(origem="Manutenção", data_fechamento=date(2026, 3, 1))
        reg = R.objects.select_related("unidade", "rnc").get(pk=reg.pk)
        for formulario, modelo in (("FOR071", for071()), ("FOR134", for134("PA-XXX-XX/20XX"))):
            with self.subTest(formulario=formulario):
                dados = formularios.gerar(self.template(formulario, modelo), reg)
                imp.marcar_troca(reg, formulario)
                previa = imp.criar_previa(dados, f"{reg.numero.replace('/', '-')}.xlsx", self.user)
                res = imp.comparar(previa.dados, reg.numero)
                self.assertEqual(res["erro"], "")
                self.assertEqual(res["mudancas"], [])
                self.assertEqual([(a["acao"], a["mudancas"]) for a in res["acoes"]], [("igual", [])] * 3)
                ws = load_workbook(io.BytesIO(dados))["Plano de Ação" if formulario == "FOR071" else "Plano de ação"]
                self.assertTrue(ws.column_dimensions["P"].hidden)
                self.assertEqual(ws["L9"].value, datetime(2099, 1, 10))
                if formulario == "FOR071":
                    rnc = load_workbook(io.BytesIO(dados))["Relatório de Não Conformidade"]
                    self.assertEqual(rnc["G5"].value, datetime(2026, 2, 1))
                self.assertEqual(ws["I11"].value, "Retardo/Atrasada")
                self.assertEqual(ws["J9"].value, "S" if formulario == "FOR071" else "Y")


class TelasFormularioTests(Base):
    def test_fluxo_completo(self):
        self.client.force_login(self.user)
        for formulario, dados in (("FOR071", for071()), ("FOR134", for134("x"))):
            self.client.post(reverse("registros:templates"), {
                "formulario": formulario, "codigo": formulario, "arquivo": SimpleUploadedFile("m.xlsx", dados)})
        url = reverse("registros:formularios")
        R.objects.create(numero="RNC-TEC-001/2026", tipo="RNC", unidade=self.unidade, descricao="Peça fora do padrão",
                         data_abertura=date(2026, 2, 1), origem="Processo")
        self.client.post(url, {"arquivo": [SimpleUploadedFile("RNC-TEC-001-2026.xlsx", for071(PREENCHIDO, [ACAO]))]})
        previa = ImportacaoRegistro.objects.get()
        self.assertContains(self.client.get(url), "Pronto")
        self.assertContains(self.client.get(reverse("registros:previa_formulario", args=[previa.pk])), "Treinar equipe")
        self.client.post(url, {"acao": "confirmar_simples"})
        reg = R.objects.get()
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[reg.pk])), "Treinar equipe")
        self.assertContains(self.client.get(reverse("registros:tratativa", args=[reg.pk])), "Ishikawa")
        r = self.client.post(reverse("registros:tratativa", args=[reg.pk]), {
            "causa_raiz": "Nova", "ish_metodo": "sem padrão", "pq0_p0": "Por quê?", "pq0_r0": "Porque sim",
            "eficacia_responsavel": self.maria.pk})
        self.assertContains(r, "não pode ser responsável")
        self.client.post(reverse("registros:tratativa", args=[reg.pk]), {
            "causa_raiz": "Nova", "ish_metodo": "sem padrão", "pq0_p0": "Por quê?", "pq0_r0": "Porque sim"})
        reg = R.objects.get()
        self.assertEqual((reg.causa_raiz, reg.rnc.ishikawa), ("Nova", {"metodo": "sem padrão"}))
        acao_id = AcaoOcorrencia.objects.get().pk
        editar = reverse("registros:acao_editar", args=[reg.pk, acao_id])
        self.assertContains(self.client.get(editar), "Treinar equipe")
        self.client.post(editar, {"numero": 1, "descricao": "Treinar todos", "status": plano.COMPLETA,
                                  "responsaveis": [self.maria.pk], "prazo": "2099-02-01", "prazo_inicial": "2099-01-10"})
        acao = AcaoOcorrencia.objects.get()
        self.assertEqual((acao.descricao, acao.status, acao.prazo), ("Treinar todos", "CONCLUIDA", date(2099, 2, 1)))
        for formulario in ("FOR071", "FOR134"):
            self.assertEqual(self.client.get(reverse("registros:gerar", args=[reg.pk, formulario])).status_code, 200)
        itens = listar_ocorrencias(self.user, origem="registro")
        self.assertEqual([i.titulo.split(" — ")[0] for i in itens], ["RNC-TEC-001/2026"])
        self.assertEqual(len(itens[0].plano), 1)
