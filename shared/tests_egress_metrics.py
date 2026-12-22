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

    def hincrby(self, chave, campo, valor):
        h = self.hashes.setdefault(chave, {})
        h[campo.encode()] = int(h.get(campo.encode(), 0)) + valor
        return h[campo.encode()]

    def expire(self, chave, segundos):
        self.expirou[chave] = segundos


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


class BytesTests(TestCase):
    def test_tamanho_da_linha_estima_texto_bytes_e_numeros(self):
        linha = ("abcde", b"xyz", memoryview(b"12"), None, 7)
        self.assertEqual(egress_metrics._tamanho_linha(linha), 4 * 5 + 5 + 3 + 2 + 1 + 8)

    def test_soma_bytes_das_linhas_lidas_do_banco(self):
        from django.db import connection

        get_user_model().objects.create_user(username="bytes.um", password="x")
        get_user_model().objects.create_user(username="bytes.dois", password="x")
        contador = egress_metrics._Contador()
        with connection.execute_wrapper(contador):
            usuarios = list(get_user_model().objects.all())
            primeiro = get_user_model().objects.filter(username="bytes.um").first()
        self.assertEqual(len(usuarios), 2)
        self.assertIsNotNone(primeiro)
        self.assertGreater(contador.bytes, 2 * 50)  # duas linhas de usuário, cada uma com hash de senha etc.
        antes = contador.bytes
        list(get_user_model().objects.all())  # fora do wrapper: não soma
        self.assertEqual(contador.bytes, antes)

    def test_registrar_grava_bytes_e_relatorio_ordena_por_bytes(self):
        redis = _FakeRedis()
        egress_metrics.registrar("leve/", 5000, 3, 1_000, redis=redis)
        egress_metrics.registrar("pesada/", 10, 3, 9_000_000, redis=redis)
        with mock.patch.object(egress_metrics, "cliente_redis", return_value=redis), \
                mock.patch.dict("os.environ", {"EGRESS_METRICS": "off"}):
            admin = get_user_model().objects.create_superuser(username="bytes.admin", password="x")
            self.client.force_login(admin)
            dados = self.client.get("/metricas/egress/?format=json").json()["rotas"]
            html = self.client.get("/metricas/egress/").content.decode()
        self.assertEqual([r["rota"] for r in dados], ["pesada/", "leve/"])
        self.assertEqual(dados[0]["bytes"], 9_000_000)
        self.assertIn("9.0", html)  # MB estimados

    def test_requisicao_com_muitos_bytes_e_poucas_linhas_tambem_grava(self):
        redis = _FakeRedis()
        with mock.patch.object(egress_metrics, "cliente_redis", return_value=redis), \
                mock.patch.dict("os.environ", {"EGRESS_METRICS_MIN_LINHAS": "100000", "EGRESS_METRICS_MIN_CONSULTAS": "100000",
                                               "EGRESS_METRICS_MIN_BYTES": "1"}):
            admin = get_user_model().objects.create_superuser(username="bytes.admin2", password="x")
            self.client.force_login(admin)
            self.client.get("/metricas/egress/?format=json")
        self.assertIn(b"metricas/egress/|b", {k for k in redis.hashes[egress_metrics.chave_do_dia()]})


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
        self.assertEqual(rotas["a/"], {"rota": "a/", "linhas": 800, "bytes": 0, "consultas": 3, "requisicoes": 2})
        self.assertEqual(self.client.get("/metricas/egress/?format=json&ordem=linhas").json()["rotas"][0]["rota"], "b/")

    def test_relatorio_so_para_superusuario(self):
        comum = get_user_model().objects.create_user(username="egress.comum", password="x", is_staff=True)
        self.client.force_login(comum)
        with mock.patch.dict("os.environ", {"EGRESS_METRICS": "off"}):
            self.assertEqual(self.client.get("/metricas/egress/").status_code, 403)


class ContadorDeAcessosTests(TestCase):
    def setUp(self):
        self.redis = _FakeRedis()
        self.user = get_user_model().objects.create_superuser(username="acessos.admin", password="x")
        self.client.force_login(self.user)

    def _acessos(self):
        return {k.decode(): v for k, v in self.redis.hashes.get(egress_metrics.chave_acessos_do_dia(), {}).items()}

    def test_conta_cada_acesso_quando_a_amostra_e_um(self):
        for _ in range(3):
            self.assertTrue(egress_metrics.contar_acesso("rh/", amostra=1, redis=self.redis))
        self.assertEqual(self._acessos(), {"rh/": 3})
        self.assertEqual(self.redis.expirou[egress_metrics.chave_acessos_do_dia()], egress_metrics.RETENCAO_ACESSOS)

    def test_amostra_pondera_o_acesso_sorteado(self):
        self.assertTrue(egress_metrics.contar_acesso("rh/", amostra=4, redis=self.redis, sorteio=lambda: 0.1))
        self.assertFalse(egress_metrics.contar_acesso("rh/", amostra=4, redis=self.redis, sorteio=lambda: 0.9))
        self.assertEqual(self._acessos(), {"rh/": 4})

    def test_rotas_ignoradas_e_desligado(self):
        for rota in ("static/x", "metricas/egress/", "sem-rota"):
            self.assertFalse(egress_metrics.contar_acesso(rota, amostra=1, redis=self.redis))
        self.assertFalse(egress_metrics.contar_acesso("rh/", amostra=0, redis=self.redis))
        self.assertEqual(self._acessos(), {})

    def test_middleware_conta_o_acesso_da_rota(self):
        with mock.patch.object(egress_metrics, "cliente_redis", return_value=self.redis), \
                mock.patch.dict("os.environ", {"EGRESS_ACESSOS_AMOSTRA": "1", "EGRESS_METRICS_MIN_LINHAS": "100000",
                                               "EGRESS_METRICS_MIN_CONSULTAS": "100000"}):
            self.client.get("/rh/api/setores/")
        self.assertIn("rh/api/setores/", self._acessos())

    def test_relatorio_lista_acessos_e_rotas_sem_acesso(self):
        egress_metrics.contar_acesso("rh/api/setores/", amostra=1, redis=self.redis)
        with mock.patch.object(egress_metrics, "cliente_redis", return_value=self.redis):
            resp = self.client.get("/metricas/acessos/?format=json&dias=7")
        dados = resp.json()
        self.assertEqual(dados["acessos"], [{"rota": "rh/api/setores/", "acessos": 1}])
        self.assertIn("rh/api/cargos/", dados["sem_acesso"])
        self.assertNotIn("rh/api/setores/", dados["sem_acesso"])
        self.assertFalse([r for r in dados["sem_acesso"] if r.startswith(("admin/", "metricas/"))])

    def test_relatorio_so_para_superusuario(self):
        comum = get_user_model().objects.create_user(username="acessos.comum", password="x", is_staff=True)
        self.client.force_login(comum)
        self.assertEqual(self.client.get("/metricas/acessos/").status_code, 403)
