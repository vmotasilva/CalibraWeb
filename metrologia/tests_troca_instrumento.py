from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from fornecedores.models import Fornecedor
from metrologia.models import (
    AtendimentoSolicitacao, CotacaoFornecedor, HistoricoCalibracao, Instrumento,
    ItemCotacao, ItemSolicitacaoCotacao, SolicitacaoCotacao,
)
from metrologia.services.troca_instrumento import TrocaInstrumentoErro, trocar_instrumento_item


class TrocaInstrumentoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="p")
        self.client.force_login(self.user)
        self.errado = Instrumento.objects.create(tag="TH-13", descricao="Termohigrômetro")
        self.certo = Instrumento.objects.create(tag="TH-14", descricao="Termohigrômetro")
        self.sol = SolicitacaoCotacao.objects.create()
        self.item = ItemSolicitacaoCotacao.objects.create(solicitacao=self.sol, instrumento=self.errado)
        forn = Fornecedor.objects.create(empresa="Alfa", nome_fantasia="Alfa", endereco="r", uf="SP")
        self.cot = CotacaoFornecedor.objects.create(solicitacao=self.sol, fornecedor=forn, status="ACEITA")
        self.ic = ItemCotacao.objects.create(
            cotacao_fornecedor=self.cot, item_solicitacao=self.item, instrumento=self.errado,
            valor_unitario=Decimal("100"), pode_atender=True)
        self.atend = AtendimentoSolicitacao.objects.create(
            solicitacao=self.sol, item_solicitacao=self.item, item_cotacao=self.ic,
            data_prevista_atendimento=date.today())

    def test_propaga_pela_sequencia(self):
        hist = HistoricoCalibracao.objects.create(
            instrumento=self.errado, item_cotacao=self.ic, atendimento=self.atend,
            data_calibracao=date.today(), aguardando_certificado=True)
        r = trocar_instrumento_item(self.item, self.certo, self.user, "TAG errada")
        self.item.refresh_from_db(); self.ic.refresh_from_db(); hist.refresh_from_db()
        self.assertEqual(self.item.instrumento, self.certo)
        self.assertEqual(self.ic.instrumento, self.certo)
        self.assertEqual(hist.instrumento, self.certo)
        self.assertEqual(self.ic.valor_total, Decimal("100"))
        self.assertEqual(AtendimentoSolicitacao.objects.get(pk=self.atend.pk).item_solicitacao.instrumento, self.certo)
        self.assertIn("TH-13", self.item.notas)
        self.assertEqual(r["historicos"], 1)
        self.errado.refresh_from_db()
        self.assertIsNone(self.errado.data_ultima_calibracao)

    def test_bloqueia_instrumento_ja_na_solicitacao(self):
        ItemSolicitacaoCotacao.objects.create(solicitacao=self.sol, instrumento=self.certo)
        with self.assertRaises(TrocaInstrumentoErro):
            trocar_instrumento_item(self.item, self.certo, self.user)

    def test_bloqueia_com_certificado_lancado(self):
        HistoricoCalibracao.objects.create(
            instrumento=self.errado, item_cotacao=self.ic, data_calibracao=date.today(),
            aguardando_certificado=False)
        with self.assertRaises(TrocaInstrumentoErro):
            trocar_instrumento_item(self.item, self.certo, self.user)

    def test_view(self):
        url = reverse("metrologia:item_solicitacao_trocar_instrumento", args=[self.item.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        resp = self.client.post(url, {"novo_instrumento": self.certo.pk, "motivo": "x"})
        self.assertEqual(resp.status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.instrumento, self.certo)
