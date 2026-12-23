from datetime import datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from laboratorio import coating_cache
from laboratorio.models import (
    CicloManutencaoCoating,
    ItemChecklistCiclo,
    ManutencaoRealizadaCoating,
    RegistroCoating,
    RespostaChecklistManutencao,
    RegraTurnoCoating,
    TratamentoAntiReflexo,
    TurnoCoating,
)
from maquinas.models import CategoriaMaquina, Maquina
from organization.models import Setor


def _consultas_historico(ctx):
    return [q for q in ctx.captured_queries if "laboratorio_manutencaorealizadacoating" in q["sql"] and "itens_feitos" in q["sql"]]


class CoatingHistoricoCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.force_login(get_user_model().objects.create_superuser(username="coating.cache", password="x"))
        regra = RegraTurnoCoating.objects.create(nome="Turno 01", hora_inicio=time(0, 0), hora_fim=time(23, 59))
        self.turno = TurnoCoating.objects.create(data=timezone.localdate(), regra=regra)
        self.maquina = Maquina.objects.create(
            codigo="DLX1200",
            categoria=CategoriaMaquina.objects.create(nome="Evaporadora"),
            setor=Setor.objects.create(nome="Coating"),
        )
        self.trat = TratamentoAntiReflexo.objects.create(nome="CRIZAL")
        CicloManutencaoCoating.objects.create(maquina=self.maquina, nome="Limpeza", tipo="LIMPEZA", criterio="LOTES", limite_lotes=2)
        self.base = timezone.make_aware(datetime.combine(timezone.localdate(), time(8, 0)))
        self._lote(101)

    def _lote(self, numero):
        for lado in ("CC", "CX"):
            RegistroCoating.objects.create(
                turno_coating=self.turno, maquina=self.maquina, lote=numero, tratamento=self.trat, lado=lado,
                hora_entrada=self.base + timedelta(minutes=numero), hora_saida=self.base + timedelta(minutes=numero + 10),
            )

    def _painel(self):
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("laboratorio:coating_painel"))
        self.assertEqual(resposta.status_code, 200)
        return resposta, ctx

    def test_segunda_abertura_nao_refaz_o_historico(self):
        _, primeira = self._painel()
        _, segunda = self._painel()
        self.assertEqual(len(_consultas_historico(primeira)), 1)
        self.assertEqual(len(_consultas_historico(segunda)), 0)

    def test_gravar_lote_invalida_o_cache(self):
        self._painel()
        self._lote(102)
        self._lote(103)
        resposta, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)
        # 3 lotes sem manutenção e limite 2: o alerta de ciclo estourado aparece
        alertas = resposta.context["alertas_ciclos"][self.maquina.id]["alertas"]
        self.assertTrue(alertas[0]["estourou_agora"])

    def test_tratamentos_especificos_do_ciclo_invalidam_o_cache(self):
        ciclo = CicloManutencaoCoating.objects.get(maquina=self.maquina)
        self._painel()
        ciclo.tratamentos_especificos.add(self.trat)
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 0)
        ciclo.tratamentos_especificos.clear()
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)

    def test_alterar_data_do_turno_invalida_o_cache(self):
        self._painel()
        self.turno.data = self.turno.data - timedelta(days=1)
        self.turno.save()
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)

    def test_ttl_padrao_e_de_seis_horas(self):
        self.assertEqual(coating_cache._ttl(), 21600)

    def test_gravar_em_uma_maquina_nao_invalida_as_outras(self):
        outra = Maquina.objects.create(codigo="DLX1500", categoria=self.maquina.categoria, setor=self.maquina.setor)
        CicloManutencaoCoating.objects.create(maquina=outra, nome="Limpeza", tipo="LIMPEZA", criterio="LOTES", limite_lotes=2)
        self._painel()
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 0)
        RegistroCoating.objects.create(
            turno_coating=self.turno, maquina=outra, lote=900, tratamento=self.trat, lado="CC",
            hora_entrada=self.base, hora_saida=self.base + timedelta(minutes=5),
        )
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)  # só a máquina gravada foi recalculada

    def test_resposta_de_checklist_invalida_so_a_maquina(self):
        ciclo = CicloManutencaoCoating.objects.get(maquina=self.maquina)
        item = ItemChecklistCiclo.objects.create(ciclo=ciclo, texto="Limpar")
        reg = RegistroCoating.objects.filter(maquina=self.maquina).first()
        manut = ManutencaoRealizadaCoating.objects.create(registro=reg, ciclo=ciclo)
        self._painel()
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 0)
        RespostaChecklistManutencao.objects.create(manutencao=manut, item=item, feito=True)
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)

    def test_contagem_de_checklist_nao_multiplica_linhas(self):
        ciclo = CicloManutencaoCoating.objects.get(maquina=self.maquina)
        itens = [ItemChecklistCiclo.objects.create(ciclo=ciclo, texto=f"Tarefa {i}") for i in range(3)]
        reg = RegistroCoating.objects.filter(maquina=self.maquina).first()
        manut = ManutencaoRealizadaCoating.objects.create(registro=reg, ciclo=ciclo)
        for i, item in enumerate(itens):
            RespostaChecklistManutencao.objects.create(manutencao=manut, item=item, feito=i == 0)
        from laboratorio.views import _simular_historico_coating

        with CaptureQueriesContext(connection) as ctx:
            hist = _simular_historico_coating(self.maquina, [ciclo])
        sql = _consultas_historico(ctx)[0]["sql"]
        self.assertNotIn("LEFT OUTER JOIN", sql)  # sem JOIN multiplicador
        # 1 de 3 itens feitos => manutenção parcial no registro
        self.assertIn("PARCIAL", repr(hist))

    def test_alterar_ciclo_muda_a_chave(self):
        self._painel()
        CicloManutencaoCoating.objects.filter(maquina=self.maquina).update(limite_lotes=5)  # update() não dispara sinal
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)

    @override_settings(COATING_HISTORICO_CACHE_SEGUNDOS=0)
    def test_ttl_zero_desliga_o_cache(self):
        self._painel()
        _, ctx = self._painel()
        self.assertEqual(len(_consultas_historico(ctx)), 1)

    def test_resultado_igual_com_e_sem_cache(self):
        sem_cache = None
        with override_settings(COATING_HISTORICO_CACHE_SEGUNDOS=0):
            resposta, _ = self._painel()
            sem_cache = resposta.context["status_maquinas"]
        cache.clear()
        self._painel()
        resposta, _ = self._painel()  # servido do cache
        self.assertEqual(resposta.context["status_maquinas"], sem_cache)

    def test_falha_do_cache_nao_quebra(self):
        class CacheQuebrado:
            def get(self, *a, **k):
                raise RuntimeError("redis fora")

            set = get

        with mock.patch.object(coating_cache, "cache", CacheQuebrado()):
            resposta, _ = self._painel()
        self.assertEqual(resposta.status_code, 200)


class CoatingHistoricoColunasTests(CoatingHistoricoCacheTests):
    """O recálculo do histórico lê só o que usa: ciclos ativos e poucas colunas por manutenção."""

    def test_manutencoes_de_ciclo_inativo_nao_sao_lidas_e_status_nao_muda(self):
        from laboratorio.views import _simular_historico_coating

        ativo = CicloManutencaoCoating.objects.get(maquina=self.maquina)
        inativo = CicloManutencaoCoating.objects.create(
            maquina=self.maquina, nome="Antigo", tipo="TROCA", criterio="LOTES", limite_lotes=9, ativo=False,
        )
        reg = RegistroCoating.objects.filter(maquina=self.maquina).first()
        ManutencaoRealizadaCoating.objects.create(registro=reg, ciclo=ativo)
        ManutencaoRealizadaCoating.objects.create(registro=reg, ciclo=inativo)
        with CaptureQueriesContext(connection) as ctx:
            hist = _simular_historico_coating(self.maquina, [ativo])
        sql = _consultas_historico(ctx)[0]["sql"]
        self.assertIn("ciclo_id", sql.split("WHERE", 1)[1])  # filtra pelos ciclos ativos
        self.assertNotIn("laboratorio_ciclomanutencaocoating", sql)  # sem join com colunas do ciclo
        self.assertEqual(hist["registro_status"][reg.id][ativo.id]["status"], "OK")
        self.assertNotIn(inativo.id, hist["registro_status"][reg.id])
