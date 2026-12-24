"""Ferramentas da qualidade da RNC: Pareto na tratativa, no FOR.071 e na importação."""
import openpyxl
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from organization.models import Unidade

from . import formularios
from .models import DetalheRNC, RegistroQualidade as R


class ParetoTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("adm", "a@a.com", "x"))
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        self.reg = R.objects.create(numero="RNC-LAB-001/2026", tipo="RNC", unidade=unidade, descricao="d")

    def test_tratativa_grava_o_pareto_e_conta_como_ferramenta(self):
        url = reverse("registros:tratativa", args=[self.reg.pk])
        self.assertContains(self.client.get(url), "Gráfico de Pareto")
        detalhe = reverse("registros:detalhe", args=[self.reg.pk])
        self.client.post(url, {"par_d0": "Sem padrão", "par_n0": "3", "par_d1": "", "par_n1": "9"})
        self.assertEqual(DetalheRNC.objects.get(registro=self.reg).pareto, [["Sem padrão", 3]])
        self.assertContains(self.client.get(detalhe), "pelo menos duas ferramentas")
        self.client.post(url, {"par_d0": "Sem padrão", "par_n0": "3", "bs_ideias": "Sem padrão"})
        self.assertNotContains(self.client.get(detalhe), "pelo menos duas ferramentas")

    def test_celulas_do_modelo_ordenadas_e_com_outros(self):
        celulas = formularios._celulas_pareto([[f"c{i}", i] for i in range(1, 10)])
        self.assertEqual((celulas["B6"], celulas["C6"]), ("c9", 9))
        self.assertEqual((celulas["B12"], celulas["C12"]), ("Outros", 6))
        self.assertEqual(formularios._celulas_pareto([["a", 1]])["B7"], "")

    def test_leitura_ignora_as_linhas_de_exemplo(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Gráfico de Pareto"
        ws["B6"], ws["C6"], ws["B7"], ws["C7"] = "Sem padrão", 4, "Exemplo 2", 10
        self.assertEqual(formularios._ler_ferramentas(wb, [])["pareto"], [["Sem padrão", 4]])
