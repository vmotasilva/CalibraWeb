from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from metrologia.models import Instrumento, SolicitacaoCotacao, ItemSolicitacaoCotacao
from metrologia.views.novo_fluxo_cotacao import instrumentos_em_cotacao


class CotacaoRapidaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="p")
        self.client.force_login(self.user)
        self.a = Instrumento.objects.create(tag="A-01", descricao="A")
        self.b = Instrumento.objects.create(tag="B-01", descricao="B")

    def test_cria_cotacao_com_instrumentos_selecionados(self):
        r = self.client.post(reverse("metrologia:solicitacao_create"),
                             {"instrumentos_ids": f"{self.a.id},{self.b.id}"})
        sol = SolicitacaoCotacao.objects.get()
        self.assertRedirects(r, reverse("metrologia:solicitacao_detail", args=[sol.id]))
        self.assertEqual(sol.itens.count(), 2)
        self.assertEqual(set(instrumentos_em_cotacao()), {self.a.id, self.b.id})

    def test_ignora_instrumento_ja_em_cotacao(self):
        self.client.post(reverse("metrologia:solicitacao_create"), {"instrumentos_ids": str(self.a.id)})
        self.client.post(reverse("metrologia:solicitacao_create"),
                         {"instrumentos_ids": f"{self.a.id},{self.b.id}"})
        self.assertEqual(SolicitacaoCotacao.objects.count(), 2)
        self.assertEqual(ItemSolicitacaoCotacao.objects.filter(instrumento=self.a).count(), 1)

    def test_encerrada_libera_instrumento(self):
        self.client.post(reverse("metrologia:solicitacao_create"), {"instrumentos_ids": str(self.a.id)})
        SolicitacaoCotacao.objects.get().marcar_concluida()
        self.assertEqual(instrumentos_em_cotacao(), {})

    def test_sem_ids_volta_para_tela_de_instrumentos(self):
        r = self.client.post(reverse("metrologia:solicitacao_create"), {})
        self.assertRedirects(r, reverse("modulo_metrologia"), fetch_redirect_response=False)
        self.assertEqual(SolicitacaoCotacao.objects.count(), 0)

    def test_telas_renderizam_e_mostram_filtro(self):
        self.client.post(reverse("metrologia:solicitacao_create"), {"instrumentos_ids": str(self.a.id)})
        r = self.client.get(reverse("modulo_metrologia"))
        self.assertContains(r, 'data-category="acompanhamento"')
        self.assertContains(r, 'data-acompanhamento="EM_COTACAO"')
        self.assertContains(self.client.get(reverse("metrologia:solicitacao_list")), "SOL-")
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'data-cat="acompanhamento"')

    def test_detalhe_renderiza_enxuto(self):
        self.client.post(reverse("metrologia:solicitacao_create"), {"instrumentos_ids": str(self.a.id)})
        sol = SolicitacaoCotacao.objects.get()
        r = self.client.get(reverse("metrologia:solicitacao_detail", args=[sol.id]))
        self.assertContains(r, "Propostas dos fornecedores")
        self.assertContains(r, "btn-concluir")
        self.assertNotContains(r, "Planejamento de Atendimentos")

    def test_dashboard_nao_prende_a_rolagem_da_pagina(self):
        html = self.client.get(reverse("modulo_metrologia")).content.decode()
        self.assertIn("ajustarAlturaMetrologia", html)
        self.assertNotIn("body { overflow: hidden; }", html)


class SolicitacaoReparoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="p")
        self.client.force_login(self.user)
        self.a = Instrumento.objects.create(tag="R-01", descricao="Paquímetro")

    def test_form_a_partir_da_ocorrencia_preenche_instrumento_e_descricao(self):
        from qms.models import OcorrenciaInstrumento
        oc = OcorrenciaInstrumento.objects.create(
            instrumento=self.a, tipo="AVARIA", descricao="Encosto solto", usuario_responsavel=self.user)
        r = self.client.get(reverse("metrologia:solicitacao_reparo_create"), {"ocorrencia_id": oc.id})
        self.assertContains(r, "R-01")
        self.assertContains(r, "Encosto solto")

    def test_cria_cotacao_de_reparo_vinculada_a_ocorrencia(self):
        from qms.models import OcorrenciaInstrumento
        oc = OcorrenciaInstrumento.objects.create(
            instrumento=self.a, tipo="AVARIA", descricao="x", usuario_responsavel=self.user)
        r = self.client.post(reverse("metrologia:solicitacao_reparo_create"), {
            "instrumento_id": self.a.id, "ocorrencia_id": oc.id, "descricao_reparo": "Trocar encosto"})
        sol = SolicitacaoCotacao.objects.get()
        self.assertRedirects(r, reverse("metrologia:solicitacao_detail", args=[sol.id]))
        item = sol.itens.get()
        self.assertEqual((item.tipo_servico, item.descricao_reparo, item.ocorrencia_id),
                         ("REPARO", "Trocar encosto", oc.id))
        self.assertIn(self.a.id, instrumentos_em_cotacao())

    def test_exige_descricao(self):
        self.client.post(reverse("metrologia:solicitacao_reparo_create"),
                         {"instrumento_id": self.a.id, "descricao_reparo": " "})
        self.assertEqual(SolicitacaoCotacao.objects.count(), 0)

    def test_lista_filtra_por_tipo_e_mostra_selo(self):
        b = Instrumento.objects.create(tag="C-01", descricao="Cal")
        self.client.post(reverse("metrologia:solicitacao_create"), {"instrumentos_ids": str(b.id)})
        self.client.post(reverse("metrologia:solicitacao_reparo_create"),
                         {"instrumento_id": self.a.id, "descricao_reparo": "Quebrado"})
        r = self.client.get(reverse("metrologia:solicitacao_list"), {"tipo": "REPARO"})
        self.assertContains(r, "R-01")
        self.assertNotContains(r, "C-01")
        self.assertContains(r, "bi-tools")

    def test_item_da_cotacao_do_fornecedor_herda_tipo_reparo(self):
        from metrologia.models import ItemCotacao
        from fornecedores.models import Fornecedor
        self.client.post(reverse("metrologia:solicitacao_reparo_create"),
                         {"instrumento_id": self.a.id, "descricao_reparo": "Quebrado"})
        sol = SolicitacaoCotacao.objects.get()
        forn = Fornecedor.objects.create(empresa="Oficina X")
        r = self.client.post(reverse("metrologia:cotacao_fornecedor_create", args=[sol.id]),
                             {"fornecedor": forn.id})
        item = ItemCotacao.objects.get()
        self.assertEqual((item.tipo_servico, item.descricao_servico), ("REPARO", "Quebrado"))
