from datetime import date
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from organization.models import Setor
from procedures import treinamento_stats_cache as tsc
from procedures.models import (
    ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, RegistroTreinamento, SubGrupoTreinamento,
)
from rh.models import Colaborador
from rh.views.views import _calcular_treinamento_stats, _compute_treinamento_stats_por_colaborador_ids


class _CacheFake:
    """Imita o django-redis o suficiente (tem .client.get_client) para exercitar o cache compartilhado."""

    class client:
        get_client = staticmethod(lambda *a, **k: None)

    def __init__(self):
        self.dados = {}
        self.comandos = 0

    def get(self, chave, default=None):
        self.comandos += 1
        return self.dados.get(chave, default)

    def get_many(self, chaves):
        self.comandos += 1
        return {c: self.dados[c] for c in chaves if c in self.dados}

    def set(self, chave, valor, timeout=None):
        self.comandos += 1
        self.dados[chave] = valor

    def set_many(self, mapa, timeout=None):
        self.comandos += 1
        self.dados.update(mapa)


class TreinamentoStatsCacheTests(TestCase):
    def setUp(self):
        self.cache = _CacheFake()
        for alvo in ("procedures.treinamento_stats_cache.cache",):
            patcher = mock.patch(alvo, self.cache)
            patcher.start()
            self.addCleanup(patcher.stop)

        setor = Setor.objects.create(nome="Qualidade")
        self.a, self.b = [
            Colaborador.objects.create(nome_completo=f"Pessoa {i}", matricula=f"M{i}", setor=setor, cargo="Analista")
            for i in range(2)
        ]
        self.proc = Procedimento.objects.create(codigo="P1", nome="Proc 1", data_aprovacao=date(2026, 1, 1))
        perfil = PerfilTreinamento.objects.create(nome="Perfil")
        grupo = GrupoTreinamento.objects.create(perfil=perfil, nome="G")
        self.sub = SubGrupoTreinamento.objects.create(grupo=grupo, nome="S")
        self.sub.procedimentos.set([self.proc])
        for c in (self.a, self.b):
            ColaboradorPerfil.objects.create(colaborador=c, perfil=perfil, data_atribuicao=date(2026, 1, 1))
        RegistroTreinamento.objects.create(
            colaborador=self.a, procedimento=self.proc, data_treinamento=date(2026, 3, 1), ativo=True, tipo="PROCEDIMENTO",
        )

    def _stats(self, *colabs):
        return _compute_treinamento_stats_por_colaborador_ids([c.id for c in colabs])

    def test_segunda_chamada_nao_vai_ao_banco_e_devolve_o_mesmo(self):
        primeira = self._stats(self.a, self.b)
        with CaptureQueriesContext(connection) as ctx:
            segunda = self._stats(self.a, self.b)
        self.assertEqual(len(ctx), 0)
        self.assertEqual(primeira, segunda)
        self.assertEqual(primeira[self.a.id]["vigentes"], 1)
        self.assertEqual(primeira[self.b.id]["pendentes"], 1)

    def test_resultado_igual_ao_calculo_sem_cache(self):
        ids = [self.a.id, self.b.id]
        self.assertEqual(self._stats(self.a, self.b), _calcular_treinamento_stats(ids))

    def test_so_calcula_os_que_faltam(self):
        self._stats(self.a)
        with mock.patch("rh.views.views._calcular_treinamento_stats", wraps=_calcular_treinamento_stats) as calc:
            self._stats(self.a, self.b)
        calc.assert_called_once_with([self.b.id])

    def test_gravar_treinamento_invalida(self):
        antes = self._stats(self.b)[self.b.id]
        self.assertEqual(antes["pendentes"], 1)
        RegistroTreinamento.objects.create(
            colaborador=self.b, procedimento=self.proc, data_treinamento=date(2026, 4, 1), ativo=True, tipo="PROCEDIMENTO",
        )
        depois = self._stats(self.b)[self.b.id]
        self.assertEqual((depois["vigentes"], depois["pendentes"]), (1, 0))

    def test_alterar_procedimentos_do_subgrupo_invalida(self):
        self.assertEqual(self._stats(self.a)[self.a.id]["vigentes"], 1)
        self.sub.procedimentos.clear()
        self.assertEqual(self._stats(self.a)[self.a.id]["vigentes"], 0)

    def test_tempo_zero_desliga(self):
        with mock.patch.dict("os.environ", {"TREINAMENTO_STATS_CACHE_SEGUNDOS": "0"}):
            self._stats(self.a)
            with CaptureQueriesContext(connection) as ctx:
                self._stats(self.a)
        self.assertGreater(len(ctx), 0)
        self.assertFalse([k for k in self.cache.dados if k.startswith(tsc._PREFIXO)])

    def test_uma_leitura_em_lote_por_chamada_quando_tudo_esta_em_cache(self):
        self._stats(self.a, self.b)
        self.cache.comandos = 0
        self._stats(self.a, self.b)
        self.assertEqual(self.cache.comandos, 1)
