from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from fornecedores.models import Fornecedor
from metrologia.models import (
    AtendimentoSolicitacao, CotacaoFornecedor, Instrumento, ItemCotacao,
    ItemSolicitacaoCotacao, SolicitacaoCotacao,
)
from metrologia.services.fluxo_etapas import avaliar, mover


class FluxoEtapasTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="p")
        self.client.force_login(self.user)
        self.sol = SolicitacaoCotacao.objects.create()

    def _com_planejamento(self):
        inst = Instrumento.objects.create(tag="TH-01", descricao="T")
        item = ItemSolicitacaoCotacao.objects.create(solicitacao=self.sol, instrumento=inst)
        forn = Fornecedor.objects.create(empresa="A", nome_fantasia="A", endereco="r", uf="SP")
        cot = CotacaoFornecedor.objects.create(solicitacao=self.sol, fornecedor=forn, status="ACEITA", aprovada=True)
        ic = ItemCotacao.objects.create(cotacao_fornecedor=cot, item_solicitacao=item, instrumento=inst,
                                        valor_unitario=Decimal("10"), pode_atender=True, local_atendimento="NO_LOCAL")
        at = AtendimentoSolicitacao.objects.create(solicitacao=self.sol, item_solicitacao=item, item_cotacao=ic,
                                                   data_prevista_atendimento=date.today())
        return at

    def test_sem_itens_etapa_atual_e_instrumentos(self):
        etapas, atual = avaliar(self.sol)
        self.assertEqual(etapas[atual]['chave'], 'itens')

    def test_avancar_sem_criterio_e_bloqueado(self):
        r = mover(self.sol, 'propostas')
        self.assertFalse(r['ok'])
        self.assertTrue(r['pendencias'])

    def test_planejada_esta_em_execucao_e_nao_conclui(self):
        self._com_planejamento()
        etapas, atual = avaliar(self.sol)
        self.assertEqual(etapas[atual]['chave'], 'execucao')
        self.assertFalse(mover(self.sol, 'concluida')['ok'])

    def test_voltar_com_atendimentos_e_bloqueado_para_propostas(self):
        self._com_planejamento()
        r = mover(self.sol, 'propostas')
        self.assertFalse(r['ok'])

    def test_voltar_para_planejamento_permitido(self):
        self._com_planejamento()
        self.assertTrue(mover(self.sol, 'planejamento')['ok'])

    def test_conclui_e_reabre(self):
        at = self._com_planejamento()
        at.data_realizada = date.today()
        at.save()
        from metrologia.models import HistoricoCalibracao
        HistoricoCalibracao.objects.create(
            instrumento=at.item_solicitacao.instrumento, item_cotacao=at.item_cotacao,
            atendimento=at, data_calibracao=date.today(), aguardando_certificado=False)
        r = mover(self.sol, 'concluida')
        self.assertTrue(r['ok'], r)
        self.sol.refresh_from_db()
        self.assertEqual(self.sol.status, 'CONCLUIDA')
        r = mover(self.sol, 'execucao')
        self.assertTrue(r['ok'])
        self.sol.refresh_from_db()
        self.assertNotEqual(self.sol.status, 'CONCLUIDA')

    def test_tela_e_endpoint(self):
        resp = self.client.get(reverse('metrologia:solicitacao_detail', args=[self.sol.pk]))
        self.assertContains(resp, 'fluxograma-etapas')
        r = self.client.post(reverse('metrologia:solicitacao_mover_etapa', args=[self.sol.pk]), {'etapa': 'planejamento'})
        self.assertEqual(r.status_code, 400)
