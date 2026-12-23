"""Testes com um FOR.164 sintético, no mesmo layout do formulário (sem dados reais)."""
import base64
import io
from datetime import date, datetime, timedelta

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from organization.models import Unidade
from registros import exportacao, importacao, numeracao, servicos
from registros.models import ImportacaoRegistro, RegistroQualidade as R, TemplateControle
from rh.models import Colaborador

CABECALHO = [
    "Data de abertura", "Ano", "Unidade", "Nº do Registro", "Tipo de Solução", "Origem do Problema",
    "Descrição da NC e/ou Melhoria", "Causa Raiz", "Responsável", "Observação\n(se necessário)",
    "Link do registro", "Data de Fechamento Programada", "Data Fechamento", "Status",
]
URL = "https://exemplo.sharepoint.com/arquivo.xlsx?d=1&e=2"


def linha(numero, tipo="RNC", status="Concluído", **kw):
    d = {
        "abertura": datetime(2024, 3, 1), "unidade": "Unidade Teste", "numero": numero, "tipo": tipo,
        "origem": "Auditoria", "descricao": f"Descrição {numero}", "causa": "Causa", "resp": "Maria Souza",
        "obs": None, "link": "arquivo.xlsx", "prevista": datetime(2024, 4, 1), "fechamento": datetime(2024, 3, 20),
        "status": status,
    }
    d.update(kw)
    return d


def planilha(linhas):
    wb = Workbook()
    painel = wb.active
    painel.title = "Dashboard"
    painel["D16"] = "=COUNTIFS('Controle Anual'!$G$5:$G6,\"Auditoria\")"
    ws = wb.create_sheet("Controle Anual")
    ws["D2"] = "CONTROLE ANUAL DOS REGISTROS"
    for i, titulo in enumerate(CABECALHO, 2):
        ws.cell(4, i, titulo)
    for n, d in enumerate(linhas, 5):
        ws.cell(n, 2, d["abertura"]).number_format = "dd/mm/yyyy"
        ws.cell(n, 3, f'=IF(B{n}="","",YEAR(B{n}))')
        for col, chave in zip(range(4, 16), ["unidade", "numero", "tipo", "origem", "descricao", "causa", "resp", "obs",
                                            "link", "prevista", "fechamento", "status"]):
            ws.cell(n, col, d[chave])
        if d["link"]:
            ws.cell(n, 12).hyperlink = URL
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class NumeracaoTests(TestCase):
    def test_normaliza_grafias_usadas(self):
        for bruto in ("RNC-TEC-008/2026", "rnc-tec-8-2026", "RNC TEC-008.2026", "RNC_TEC-08/2026"):
            self.assertEqual(numeracao.normalizar(bruto), "RNC-TEC-008/2026", bruto)

    def test_proximo_numero_por_tipo_unidade_e_ano(self):
        u = Unidade.objects.create(nome="Unidade Teste", codigo="tec")
        R.objects.create(numero="RNC-TEC-009/2026", tipo="RNC", unidade=u, descricao="x")
        R.objects.create(numero="RNC-TEC-020/2025", tipo="RNC", unidade=u, descricao="x")
        self.assertEqual(servicos.proximo_numero("RNC", u, 2026), "RNC-TEC-010/2026")
        self.assertEqual(servicos.proximo_numero("PLANO_ACAO", u, 2026), "PA-TEC-001/2026")


class ImportacaoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.maria = Colaborador.objects.create(matricula="1", nome_completo="Maria da Silva Souza", grupo="G")

    def importar(self, linhas, aceitos=()):
        previa = importacao.criar_previa(planilha(linhas), "controle.xlsx", self.user)
        return previa, importacao.aplicar(previa, set(aceitos), self.user)

    def test_carga_inicial(self):
        _, res = self.importar([
            linha("RNC-TEC-001/2024"),
            linha("MOC-TEC-001/2024", tipo="Gestão de Mudança", status="Em andamento", fechamento=None),
            linha("PA-TEC-001/2024", tipo="Plano de Ação", fechamento="20/03/2024\t"),
        ])
        self.assertEqual(res["criados"], 3)
        self.assertEqual(Unidade.objects.get(nome="Unidade Teste").codigo, "TEC")
        rnc = R.objects.get(numero="RNC-TEC-001/2024")
        self.assertEqual((rnc.link, rnc.link_rotulo, rnc.situacao), (URL, "arquivo.xlsx", R.CONCLUIDO))
        self.assertEqual(list(rnc.responsaveis.all()), [self.maria])  # primeiro + último nome
        moc = R.objects.get(numero="MOC-TEC-001/2024")
        self.assertEqual(moc.tipo, "MOC")
        self.assertEqual(moc.status_rotulo, "Atrasado")
        self.assertEqual(R.objects.get(numero="PA-TEC-001/2024").data_fechamento, date(2024, 3, 20))

    def test_erros_e_avisos_nao_gravam_a_linha_com_erro(self):
        previa = importacao.criar_previa(
            planilha([linha("RNC-TEC-001/2024", fechamento=None), linha("RNC-TEC-001/2024"), linha("", tipo="?")]),
            "c.xlsx", self.user)
        linhas = previa.dados["linhas"]
        self.assertIn("Concluído sem data de fechamento.", linhas[0]["avisos"])
        self.assertEqual([l["acao"] for l in linhas], ["novo", "erro", "erro"])
        self.assertEqual(importacao.aplicar(previa, set(), self.user)["ignorados"], 2)
        self.assertEqual(R.objects.count(), 1)

    def test_reimportar_respeita_o_que_mudou_no_calibra(self):
        self.importar([linha("RNC-TEC-001/2024")])
        reg = R.objects.get()
        reg.causa_raiz, reg.observacao = "Causa revisada no Calibra", "Nota do Calibra"
        reg.save()
        # Planilha antiga: causa igual à da última troca -> mantém o Calibra; célula vazia não apaga.
        _, res = self.importar([linha("RNC-TEC-001/2024", descricao="Descrição nova")])
        reg.refresh_from_db()
        self.assertEqual(res["alterados"], 1)
        self.assertEqual((reg.descricao, reg.causa_raiz, reg.observacao),
                         ("Descrição nova", "Causa revisada no Calibra", "Nota do Calibra"))

    def test_conflito_so_troca_quando_escolhido(self):
        self.importar([linha("RNC-TEC-001/2024")])
        R.objects.update(causa_raiz="No Calibra")
        arquivo = [linha("RNC-TEC-001/2024", causa="No arquivo")]
        previa, res = self.importar(arquivo)
        self.assertEqual(res["conflitos_mantidos"], 1)
        self.assertEqual(R.objects.get().causa_raiz, "No Calibra")
        R.objects.update(causa_raiz="Outra no Calibra")
        _, res = self.importar([linha("RNC-TEC-001/2024", causa="Terceira")], {"RNC-TEC-001/2024|causa_raiz"})
        self.assertEqual(R.objects.get().causa_raiz, "Terceira")

    def test_nao_aplica_duas_vezes(self):
        previa, _ = self.importar([linha("RNC-TEC-001/2024")])
        with self.assertRaises(importacao.ErroImportacao):
            importacao.aplicar(previa, set(), self.user)


class ExportacaoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.unidade = Unidade.objects.create(nome="Unidade Teste", codigo="TEC")
        modelo = planilha([linha("RNC-TEC-099/2020"), linha("RNC-TEC-098/2020")])
        self.template = TemplateControle.objects.create(codigo="FOR.164.R0", arquivo_base64=base64.b64encode(modelo).decode())
        for n in range(1, 5):
            R.objects.create(
                numero=f"RNC-TEC-00{n}/2026", tipo="RNC" if n < 4 else "MOC", unidade=self.unidade,
                data_abertura=date(2026, 1, n), descricao="=1+1 <ação>" if n == 1 else f"D{n}", link=URL if n != 2 else "",
                data_prevista=timezone.localdate() - timedelta(days=1) if n == 3 else None,
            )

    def gerar(self):
        dados = exportacao.gerar(self.template, R.objects.order_by("data_abertura"))
        return dados, load_workbook(io.BytesIO(dados))

    def test_substitui_as_linhas_do_template(self):
        _, wb = self.gerar()
        ws = wb["Controle Anual"]
        self.assertEqual([ws.cell(n, 5).value for n in range(5, 9)], [f"RNC-TEC-00{n}/2026" for n in range(1, 5)])
        self.assertEqual(ws["H5"].value, "=1+1 <ação>")
        self.assertEqual(ws["H5"].data_type, "s")  # texto, nunca fórmula
        self.assertEqual(ws["B5"].value, datetime(2026, 1, 1))
        self.assertEqual(ws["O7"].value, "Atrasado")
        self.assertEqual(ws["F8"].value, "Gestão de Mudança")
        self.assertEqual(ws["L5"].hyperlink.target, URL)
        self.assertIsNone(ws["L6"].hyperlink)

    def test_corrige_as_faixas_do_dashboard(self):
        _, wb = self.gerar()
        self.assertIn("$G$5:$G8", wb["Dashboard"]["D16"].value)
        self.template.corrigir_faixas = False
        _, wb = self.gerar()
        self.assertIn("$G$5:$G6", wb["Dashboard"]["D16"].value)

    def test_ida_e_volta_nao_muda_nada(self):
        dados, _ = self.gerar()
        previa = importacao.criar_previa(dados, "ida-e-volta.xlsx", self.user)
        mudancas = {l["numero"]: l["mudancas"] for l in previa.dados["linhas"] if l["mudancas"]}
        # MOC sai como "Gestão de Mudança", mas o prefixo do número preserva o tipo.
        self.assertEqual(mudancas, {})


class TelasTests(TestCase):
    def setUp(self):
        self.unidade = Unidade.objects.create(nome="Unidade Teste", codigo="TEC")
        self.user = User.objects.create_user("comum", password="x")

    def liberar(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label="core", codename__in=codenames))
        self.client.force_login(User.objects.get(pk=self.user.pk))

    def test_sem_permissao_nao_acessa(self):
        self.client.force_login(self.user)
        for nome in ("lista", "novo", "exportar", "importar", "templates"):
            self.assertEqual(self.client.get(reverse(f"registros:{nome}")).status_code, 302, nome)

    def test_cria_registro_com_numero_automatico(self):
        self.liberar("nav_mod_gestao", "nav_gestao_qualidade", "nav_registros_novo", "nav_registros_lista")
        r = self.client.post(reverse("registros:novo"), {
            "tipo": "RNC", "unidade": self.unidade.pk, "data_abertura": "2026-05-10", "descricao": "Teste",
            "situacao": R.EM_ANDAMENTO,
        })
        self.assertRedirects(r, reverse("registros:detalhe", args=[R.objects.get().pk]), fetch_redirect_response=False)
        self.assertEqual(R.objects.get().numero, "RNC-TEC-001/2026")
        self.assertContains(self.client.get(reverse("registros:lista")), "RNC-TEC-001/2026")

    def test_fluxo_de_envio_de_template_importacao_e_geracao(self):
        admin = User.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(admin)
        dados = planilha([linha("RNC-TEC-001/2024")])
        arquivo = lambda: SimpleUploadedFile("for164.xlsx", dados)
        self.client.post(reverse("registros:templates"), {"formulario": "FOR164", "codigo": "FOR.164.R0", "arquivo": arquivo(), "corrigir_faixas": "on"})
        r = self.client.post(reverse("registros:importar"), {"arquivo": arquivo()})
        previa = ImportacaoRegistro.objects.get()
        self.assertRedirects(r, reverse("registros:previa", args=[previa.pk]))
        self.assertContains(self.client.get(r.url), "RNC-TEC-001/2024")
        self.client.post(r.url)
        self.assertEqual(R.objects.count(), 1)
        r = self.client.get(reverse("registros:exportar"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("FOR.164.R0", r["Content-Disposition"])
        self.assertContains(self.client.get(reverse("registros:templates")), "Em uso")
        self.assertContains(self.client.get(reverse("registros:editar", args=[R.objects.get().pk])), "RNC-TEC-001/2024")
