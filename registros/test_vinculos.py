"""Vínculo dos nomes do "Quem" com colaboradores, métricas e seções da ficha."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from organization.models import Unidade
from registros import outros, plano, vinculos
from registros.importacao import mapa_colaboradores
from registros.models import NomeResponsavel, RegistroQualidade as R
from rh.models import Colaborador
from shared.inbox import get_user_inbox_items
from shared.models import AcaoOcorrencia


def pessoa(nome, matricula, **kw):
    return Colaborador.objects.create(nome_completo=nome, matricula=matricula, grupo="X", **kw)


class VinculoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(self.user)
        self.login = User.objects.create_user("bruno", password="x")
        self.bruno = pessoa("Bruno Alves Lima", "10", user_django=self.login)
        self.carla = pessoa("Carla Dias", "11")
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        self.reg = R.objects.create(numero="PA-LAB-001/2026", tipo="PLANO_ACAO", unidade=unidade, descricao="d")
        self.acao, _ = plano.gravar(self.reg, None, None, {"descricao": "a1", "quem": "Bruno/TI"}, self.user, mapa_colaboradores())

    def test_nomes_pendentes_com_sugestao(self):
        pendentes = {p["chave"]: p for p in vinculos.pendentes()}
        self.assertEqual(set(pendentes), {"bruno", "ti"})
        self.assertEqual(pendentes["bruno"]["sugestao"], "Bruno Alves Lima (10)")
        self.assertEqual(pendentes["bruno"]["abertas"], 1)
        self.assertEqual(pendentes["ti"]["sugestao"], "")

    def test_vincular_cobra_a_pessoa_e_vale_para_a_proxima_importacao(self):
        resposta = self.client.post(reverse("registros:vincular"), {
            "linha": ["1", "2"],
            "chave_1": "bruno", "nome_1": "Bruno", "pessoa_1": "Bruno Alves Lima (10)",
            "chave_2": "ti", "nome_2": "TI", "externo_2": "1",
        })
        self.assertRedirects(resposta, reverse("registros:vincular"))
        self.assertEqual(list(self.acao.responsaveis.all()), [self.bruno])
        self.assertEqual(vinculos.pendentes(), [])
        self.assertIn(f"acao_ocorrencia_{self.acao.pk}", [i.id for i in get_user_inbox_items(self.login)])
        outra, _ = plano.gravar(self.reg, None, None, {"descricao": "a2", "quem": "bruno e TI"}, self.user, mapa_colaboradores())
        self.assertEqual(list(outra.responsaveis.all()), [self.bruno])

        self.client.post(reverse("registros:vincular"), {"desfazer": NomeResponsavel.objects.get(chave="bruno").pk})
        self.assertEqual(list(self.acao.responsaveis.all()), [])

    def test_acao_aberta_exige_colaborador_ou_marca_de_externo(self):
        url = reverse("registros:acao", args=[self.reg.pk])
        dados = {"numero": 2, "descricao": "nova", "status": "Planeada/Planejada"}
        self.assertContains(self.client.post(url, dados), "Selecione o colaborador responsável")
        self.assertContains(self.client.post(url, {**dados, "sem_colaborador": "on"}), "Informe quem é o responsável")
        self.client.post(url, {**dados, "sem_colaborador": "on", "quem": "Fornecedor"})
        self.client.post(url, {**dados, "numero": 3, "responsaveis": [self.carla.pk]})
        self.assertEqual(AcaoOcorrencia.objects.count(), 3)

    def test_selo_sem_vinculo_no_plano(self):
        url = reverse("registros:detalhe", args=[self.reg.pk])
        self.assertContains(self.client.get(url), "sem vínculo")
        for chave in ("bruno", "ti"):
            vinculos.vincular(chave, chave, None, self.user)
        self.assertNotContains(self.client.get(url), "sem vínculo")

    def test_metricas_por_colaborador(self):
        self.acao.responsaveis.set([self.carla])
        AcaoOcorrencia.objects.filter(pk=self.acao.pk).update(prazo="2020-01-01")
        plano.gravar(self.reg, None, None, {"descricao": "sem", "quem": "Zé"}, self.user, mapa_colaboradores())
        linhas, sem = vinculos.por_colaborador(R.objects.all())
        self.assertEqual([(l["pessoa"], l["abertas"], l["atrasadas"]) for l in linhas], [(self.carla, 1, 1)])
        self.assertEqual(sem["total"], 1)
        url = reverse("registros:metricas")
        self.assertContains(self.client.get(url, {"colaborador": self.carla.pk}), "a1")
        self.assertContains(self.client.get(url, {"colaborador": 0}), "Zé")

    def test_telas_abertas_de_um_registro_mostram_o_codigo(self):
        for nome in ("registros:formularios", "registros:vincular"):
            self.assertContains(self.client.get(reverse(nome), {"registro": self.reg.pk}), "PA-LAB-001/2026")
            self.assertNotContains(self.client.get(reverse(nome)), "Aberto a partir do registro")
        url = reverse("registros:formularios") + f"?registro={self.reg.pk}"
        self.assertRedirects(self.client.post(url, {"acao": "descartar"}), url)

    def test_voltar_leva_ao_detalhe_do_registro(self):
        detalhe = f'href="{reverse("registros:detalhe", args=[self.reg.pk])}">Voltar'
        for url in (reverse("registros:editar", args=[self.reg.pk]),
                    reverse("registros:formularios") + f"?registro={self.reg.pk}",
                    reverse("registros:vincular") + f"?registro={self.reg.pk}"):
            self.assertContains(self.client.get(url), detalhe)

    def test_fichas_separadas_em_secoes(self):
        for formulario in outros.FICHAS:
            self.assertTrue(all(c.grupo for c in outros.campos_da_ficha(formulario)), formulario)
        reg = R.objects.create(numero="GM-LAB-001/2026", tipo="GESTAO_MUDANCA", unidade=self.reg.unidade, descricao="d")
        url = reverse("registros:ficha", args=[reg.pk])
        resposta = self.client.get(url)
        self.assertContains(resposta, "Impacto e riscos")
        self.assertContains(resposta, 'class="btn-check" name="tipo_mudanca" value="Processo"')
        self.client.post(url, {"tipo_mudanca": ["Processo"], "solicitante": "Ana"})
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[reg.pk])), "Identificação")
