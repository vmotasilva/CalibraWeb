"""Painel de KPI: lê só os motivos que mostra; o pop-up busca o período que vai editar."""
import json
from datetime import date

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from kpi.models import Indicador, Motivo, SetorIndicador


class PainelMotivosTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('kpi2', 'k@x.com', 'x'))
        self.ind = Indicador.objects.create(nome='SR', meta=95, motivos_diario=True, motivos_semanal=True, motivos_mensal=True)
        self.setor = SetorIndicador.objects.create(indicador=self.ind, nome='Surf')
        for dia in range(1, 29):  # histórico longo: um mês inteiro de lançamentos diários
            Motivo.objects.create(indicador=self.ind, granularidade='diaria', data=date(2026, 9, dia), descricao='Antigo', quantidade=1)
        Motivo.objects.create(indicador=self.ind, granularidade='diaria', data=date(2026, 10, 13), descricao='Risco', quantidade=3)
        Motivo.objects.create(indicador=self.ind, granularidade='diaria', data=date(2026, 10, 13), descricao='Quebra', quantidade=5,
                              setor=self.setor)
        Motivo.objects.create(indicador=self.ind, granularidade='semanal', data=date(2026, 10, 12), descricao='Sem', quantidade=2)
        Motivo.objects.create(indicador=self.ind, granularidade='mensal', data=date(2026, 10, 31), descricao='Mes', quantidade=9)

    def abas(self, query=''):
        r = self.client.get(reverse('kpi:painel') + query)
        self.assertEqual(r.status_code, 200)
        return {t['gran']: t for t in r.context['abas'][0]['motivos_tabs']}, r

    def test_mostra_o_periodo_mais_recente_com_lancamentos(self):
        tabs, _ = self.abas()
        self.assertEqual({a['descricao']: a['total'] for a in tabs['diaria']['top']}, {'Quebra': 5, 'Risco': 3})
        self.assertEqual([a['descricao'] for a in tabs['semanal']['top']], ['Sem'])
        self.assertEqual([a['descricao'] for a in tabs['mensal']['top']], ['Mes'])
        self.assertEqual(tabs['diaria']['data_ref'], '2026-10-13')

    def test_navega_para_um_periodo_antigo_e_no_acumulado(self):
        tabs, _ = self.abas(f'?ind={self.ind.pk}&p_diaria=2026-09-05')
        self.assertEqual([a['descricao'] for a in tabs['diaria']['top']], ['Antigo'])
        tabs, _ = self.abas(f'?ind={self.ind.pk}&p_diaria=acum&mot=0')
        self.assertEqual(tabs['diaria']['top'][0]['descricao'], 'Antigo')
        self.assertEqual(tabs['diaria']['top'][0]['total'], 28)

    def test_setor_ve_so_o_que_e_dele(self):
        tabs, _ = self.abas(f'?ind={self.ind.pk}&setor={self.setor.pk}')
        self.assertEqual([a['descricao'] for a in tabs['diaria']['top']], ['Quebra'])
        self.assertEqual(tabs['semanal']['top'], [])  # o motivo semanal é do geral, não do setor

    def test_nao_le_o_historico_inteiro(self):
        with CaptureQueriesContext(connection) as ctx:
            self.abas()
        leituras = [q['sql'] for q in ctx.captured_queries
                    if 'FROM "kpi_motivo"' in q['sql'] and 'MAX(' not in q['sql'] and 'django_session' not in q['sql']]
        self.assertEqual(len(leituras), 1)
        self.assertIn('"kpi_motivo"."data" >=', leituras[0])
        self.assertIn('"kpi_motivo"."data" <=', leituras[0])
        # e a página não leva mais o histórico dos motivos em JSON
        _, r = self.abas()
        self.assertNotIn('kpi-motivos', r.content.decode())


class MotivosPeriodoTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('kpi3', 'k@x.com', 'x'))
        self.ind = Indicador.objects.create(nome='SR', meta=95, motivos_diario=True, motivos_semanal=True, motivos_mensal=True)
        self.setor = SetorIndicador.objects.create(indicador=self.ind, nome='Surf')
        Motivo.objects.create(indicador=self.ind, granularidade='diaria', data=date(2026, 10, 13), descricao='Geral', quantidade=3)
        Motivo.objects.create(indicador=self.ind, granularidade='diaria', data=date(2026, 10, 13), descricao='Do setor',
                              quantidade=Motivo._meta.get_field('quantidade').to_python('1.50'), setor=self.setor)
        Motivo.objects.create(indicador=self.ind, granularidade='semanal', data=date(2026, 10, 12), descricao='Semana', quantidade=2)
        self.url = reverse('kpi:motivos_periodo', args=[self.ind.pk])

    def pedir(self, **params):
        r = self.client.get(self.url, params)
        return r.status_code, json.loads(r.content)

    def test_devolve_os_motivos_do_periodo(self):
        status, dados = self.pedir(granularidade='diaria', data='2026-10-13')
        self.assertEqual((status, [m['desc'] for m in dados['motivos']]), (200, ['Geral']))
        status, dados = self.pedir(granularidade='diaria', data='2026-10-13', setor=self.setor.pk)
        self.assertEqual([(m['desc'], m['qtd']) for m in dados['motivos']], [('Do setor', '1.50')])
        _, dados = self.pedir(granularidade='semanal', data='2026-10-16')  # sexta: a semana começa em 12/10
        self.assertEqual([m['desc'] for m in dados['motivos']], ['Semana'])
        _, dados = self.pedir(granularidade='diaria', data='2026-10-14')
        self.assertEqual(dados['motivos'], [])

    def test_pedidos_invalidos(self):
        self.assertEqual(self.pedir(granularidade='anual', data='2026-10-13')[0], 400)
        self.assertEqual(self.pedir(granularidade='diaria', data='ontem')[0], 400)
        self.assertEqual(self.pedir(granularidade='diaria', data='2026-10-13', setor=99999)[0], 400)

    def test_exige_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url, {'granularidade': 'diaria', 'data': '2026-10-13'}).status_code, 302)
