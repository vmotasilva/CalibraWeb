from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from shared.middleware import egress_metrics


class _FakePipeline:
    def __init__(self, redis):
        self.redis, self.ops = redis, []

    def hincrby(self, chave, campo, valor):
        self.ops.append((chave, campo, valor))

    def expire(self, chave, segundos):
        self.redis.expirou[chave] = segundos

    def execute(self):
        for chave, campo, valor in self.ops:
            h = self.redis.hashes.setdefault(chave, {})
            h[campo.encode()] = int(h.get(campo.encode(), 0)) + valor


class _FakeRedis:
    def __init__(self):
        self.hashes, self.expirou = {}, {}

    def pipeline(self):
        return _FakePipeline(self)

    def hgetall(self, chave):
        return dict(self.hashes.get(chave, {}))


class ContadorTests(TestCase):
    def test_conta_so_select_e_usa_rowcount(self):
        contador = egress_metrics._Contador()
        cursor = mock.Mock(rowcount=250)
        ctx = {"cursor": cursor}
        for sql, many in (("SELECT 1", False), ("  with x as (select 1) select * from x", False),
                          ("UPDATE t SET a=1", False), ("INSERT INTO t VALUES (1)", True)):
            contador(lambda *a: None, sql, (), many, ctx)
        self.assertEqual((contador.consultas, contador.linhas), (2, 500))

    def test_rowcount_negativo_conta_zero(self):
        self.assertEqual(egress_metrics._linhas_da_consulta(mock.Mock(rowcount=-1)), 0)


class EgressMetricsTests(TestCase):
    def setUp(self):
        self.redis = _FakeRedis()
        patcher = mock.patch.object(egress_metrics, "cliente_redis", return_value=self.redis)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = get_user_model().objects.create_superuser(username="egress.admin", password="x")
        self.client.force_login(self.user)

    def _rota(self, rota="admin/login/"):
        return self.redis.hashes.get(egress_metrics.chave_do_dia(), {}).get(f"{rota}|h".encode())

    def test_requisicao_pesada_e_gravada_por_rota(self):
        with mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "1"}), \
                mock.patch.object(egress_metrics, "_linhas_da_consulta", return_value=7):  # SQLite não informa rowcount
            self.client.get("/metricas/egress/?format=json")
        dia = self.redis.hashes[egress_metrics.chave_do_dia()]
        campos = {k.decode() for k in dia}
        self.assertIn("metricas/egress/|r", campos)
        self.assertIn("metricas/egress/|q", campos)
        self.assertEqual(dia[b"metricas/egress/|h"], 1)
        self.assertEqual(dia[b"metricas/egress/|r"], 7 * dia[b"metricas/egress/|q"])
        self.assertEqual(self.redis.expirou[egress_metrics.chave_do_dia()], egress_metrics.RETENCAO_SEGUNDOS)

    def test_requisicao_leve_nao_grava(self):
        with mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "100000", "EGRESS_METRICS_MIN_CONSULTAS": "100000"}):
            self.client.get("/metricas/egress/?format=json")
        self.assertEqual(self.redis.hashes, {})

    def test_muitas_consultas_com_poucas_linhas_tambem_grava(self):
        with mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "100000", "EGRESS_METRICS_MIN_CONSULTAS": "1"}):
            self.client.get("/metricas/egress/?format=json")
        self.assertEqual(self._rota("metricas/egress/"), 1)

    def test_relatorio_ordena_por_consultas(self):
        egress_metrics.registrar("poucas-linhas/", 10, 900, redis=self.redis)
        egress_metrics.registrar("muitas-linhas/", 5000, 3, redis=self.redis)
        resp = self.client.get("/metricas/egress/?format=json&ordem=consultas")
        self.assertEqual([r["rota"] for r in resp.json()["rotas"][:2]], ["poucas-linhas/", "muitas-linhas/"])

    def test_desligado_por_variavel_de_ambiente(self):
        with mock.patch.dict("os.environ", {"EGRESS_METRICS": "off", "EGRESS_METRICS_MIN_LINHAS": "1"}):
            self.client.get("/metricas/egress/?format=json")
        self.assertEqual(self.redis.hashes, {})

    def test_sem_redis_nao_quebra_a_requisicao(self):
        with mock.patch.object(egress_metrics, "cliente_redis", return_value=None), \
                mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "1"}):
            resposta = self.client.get("/metricas/egress/?format=json")
        self.assertEqual(resposta.status_code, 503)  # a view avisa; o middleware não levantou erro

    def test_erro_do_redis_nao_derruba_a_pagina(self):
        with mock.patch.object(egress_metrics, "registrar", side_effect=RuntimeError("redis fora")), \
                mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "1"}):
            resposta = self.client.get("/metricas/egress/?format=json")
        self.assertEqual(resposta.status_code, 200)

    def test_relatorio_soma_e_ordena_por_linhas(self):
        egress_metrics.registrar("a/", 500, 2, redis=self.redis)
        egress_metrics.registrar("a/", 300, 1, redis=self.redis)
        egress_metrics.registrar("b/", 1000, 1, redis=self.redis)
        with mock.patch.dict("os.environ", {"EGRESS_METRICS": "off"}):
            dados = self.client.get("/metricas/egress/?format=json").json()
        rotas = {r["rota"]: r for r in dados["rotas"]}
        self.assertEqual(rotas["a/"], {"rota": "a/", "linhas": 800, "consultas": 3, "requisicoes": 2})
        self.assertEqual(dados["rotas"][0]["rota"], "b/")

    def test_relatorio_so_para_superusuario(self):
        comum = get_user_model().objects.create_user(username="egress.comum", password="x", is_staff=True)
        self.client.force_login(comum)
        with mock.patch.dict("os.environ", {"EGRESS_METRICS": "off"}):
            self.assertEqual(self.client.get("/metricas/egress/").status_code, 403)
