from datetime import date, datetime, timezone as dt_tz
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from auditoria import respostas_cache
from auditoria.models import (
    ComentarioRespostaAuditoria, ModeloAuditoria, PerguntaAuditoria, RegistroAuditoria, RespostaAuditoria,
    TopicoAuditoria,
)
from auditoria.views import _semanas_por_texto


class _CacheFake:
    class client:
        get_client = staticmethod(lambda *a, **k: None)

    def __init__(self):
        self.dados = {}

    def get(self, chave, default=None):
        return self.dados.get(chave, default)

    def set(self, chave, valor, timeout=None):
        self.dados[chave] = valor


class _Base(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="aud.egress", password="x")
        self.client.force_login(self.user)
        self.modelo = ModeloAuditoria.objects.create(nome="M", objeto_auditoria="5S", periodicidade="SEMANAL")
        raiz = TopicoAuditoria.objects.create(modelo=self.modelo, nome="Raiz", ordem=1)
        self.topico = TopicoAuditoria.objects.create(modelo=self.modelo, parent=raiz, nome="Filho", ordem=1)
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="P1", ordem=1, tipo_resposta="SIM_NAO", ativo=True, topico=self.topico,
        )

    def _registro(self, dia, **extra):
        return RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="A", data_auditoria=dia, periodo_inicio=dia, periodo_fim=dia,
            observacoes="OBS-LONGA", grid_itens="G1\nG2", **extra,
        )


class SemanasPorTextoTests(_Base):
    def setUp(self):
        super().setUp()
        self.cache = _CacheFake()
        patcher = mock.patch("auditoria.respostas_cache.cache", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        respostas_cache.conectar_invalidacao()

    def _comentario(self, registro, texto):
        return ComentarioRespostaAuditoria.objects.create(
            registro=registro, pergunta=self.pergunta, texto=texto, autor=self.user,
        )

    def test_conta_semanas_distintas_ignorando_caixa_e_pontuacao(self):
        # 1 e 2/12 estão na mesma semana ISO; 9/12 é a semana seguinte.
        self._comentario(self._registro(date(2026, 12, 1)), "Piso sujo.")
        self._comentario(self._registro(date(2026, 12, 2)), "piso   sujo")
        self._comentario(self._registro(date(2026, 12, 9)), "PISO SUJO")
        self._comentario(self._registro(date(2026, 12, 9)), "Outra coisa")
        res = _semanas_por_texto([self.pergunta.id])
        self.assertEqual(res[(self.pergunta.id, "piso sujo")], 2)
        self.assertEqual(res[(self.pergunta.id, "outra coisa")], 1)

    def test_nao_le_colunas_do_registro_que_nao_usa(self):
        self._comentario(self._registro(date(2026, 12, 1)), "x")
        with CaptureQueriesContext(connection) as ctx:
            _semanas_por_texto([self.pergunta.id])
        sql = " ".join(q["sql"] for q in ctx.captured_queries)
        self.assertNotIn("observacoes", sql)
        self.assertNotIn("grid_itens", sql)

    def test_segunda_chamada_vem_do_cache_e_novo_comentario_invalida(self):
        reg = self._registro(date(2026, 12, 1))
        self._comentario(reg, "a")
        self.assertEqual(_semanas_por_texto([self.pergunta.id])[(self.pergunta.id, "a")], 1)
        with self.assertNumQueries(0):
            _semanas_por_texto([self.pergunta.id])
        self._comentario(self._registro(date(2026, 12, 9)), "a")
        self.assertEqual(_semanas_por_texto([self.pergunta.id])[(self.pergunta.id, "a")], 2)


class RegistrosPorModeloTests(_Base):
    def test_respostas_lidas_uma_vez_e_consultas_nao_crescem_com_topicos(self):
        def abrir():
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.id]))
            self.assertEqual(resp.status_code, 200)
            return ctx

        reg = self._registro(date.today())
        RespostaAuditoria.objects.create(registro=reg, pergunta=self.pergunta, valor="Sim")
        abrir()  # aquece caches de permissão etc.
        pequeno = abrir()
        leituras = [q for q in pequeno.captured_queries if 'FROM "auditoria_respostaauditoria"' in q["sql"]]
        self.assertEqual(len(leituras), 1, [q["sql"][:80] for q in leituras])

        for i in range(2, 8):
            t = TopicoAuditoria.objects.create(modelo=self.modelo, parent=self.topico, nome=f"N{i}", ordem=i)
            p = PerguntaAuditoria.objects.create(
                modelo=self.modelo, pergunta=f"P{i}", ordem=i, tipo_resposta="SIM_NAO", ativo=True, topico=t,
            )
            RespostaAuditoria.objects.create(registro=reg, pergunta=p, valor="Sim")
        grande = abrir()
        self.assertEqual(len(pequeno), len(grande), f"{len(pequeno)} -> {len(grande)}")


class ExportarRespostasExcelTests(_Base):
    def test_exporta_e_so_le_as_colunas_usadas_das_respostas(self):
        from openpyxl import load_workbook

        reg = self._registro(date(2026, 12, 1))
        RespostaAuditoria.objects.create(registro=reg, pergunta=self.pergunta, valor="Conforme", grid_item="item-x")
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("auditoria:exportar_respostas_excel", args=[self.modelo.id]))
        self.assertEqual(resp.status_code, 200)
        ws = load_workbook(BytesIO(resp.content))["Respostas"]
        valores = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn("Conforme", valores)
        leituras = [q["sql"] for q in ctx.captured_queries if 'FROM "auditoria_respostaauditoria"' in q["sql"]]
        self.assertTrue(leituras)
        for sql in leituras:
            self.assertNotIn('"grid_item"', sql)
            self.assertNotIn('"amostra_id"', sql)
