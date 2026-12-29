from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from auditoria.models import (
    ComentarioRespostaAuditoria, ModeloAuditoria, PerguntaAuditoria, RegistroAuditoria, RespostaAuditoria, TopicoAuditoria,
)
from auditoria.views import _build_resumo_respostas_registro


class ResumoRegistroConsultasTests(TestCase):
    """Resumo do registro: nº de consultas fixo e nomes de tópicos iguais à hierarquia."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="aud.resumo", password="x")
        self.client.force_login(self.user)

    def _registro(self, topicos, perguntas_por_topico):
        modelo = ModeloAuditoria.objects.create(
            nome=f"M{topicos}-{perguntas_por_topico}", objeto_auditoria="5S", periodicidade="DIARIA"
        )
        raiz = TopicoAuditoria.objects.create(modelo=modelo, nome="Raiz", ordem=1)
        registro = RegistroAuditoria.objects.create(
            modelo=modelo, alvo="A", data_auditoria=date(2026, 12, 1),
            periodo_inicio=date(2026, 12, 1), periodo_fim=date(2026, 12, 1),
        )
        ordem = 0
        for t in range(topicos):
            filho = TopicoAuditoria.objects.create(modelo=modelo, parent=raiz, nome=f"Filho{t}", ordem=t + 1)
            neto = TopicoAuditoria.objects.create(modelo=modelo, parent=filho, nome=f"Neto{t}", ordem=1)
            for _ in range(perguntas_por_topico):
                ordem += 1
                p = PerguntaAuditoria.objects.create(
                    modelo=modelo, pergunta=f"P{ordem}", ordem=ordem, tipo_resposta="SIM_NAO",
                    ativo=True, obrigatoria=True, topico=neto,
                )
                RespostaAuditoria.objects.create(registro=registro, pergunta=p, valor="Sim")
        return registro

    def test_nomes_dos_topicos_seguem_a_hierarquia(self):
        registro = self._registro(2, 1)
        resumo = _build_resumo_respostas_registro(registro)
        nomes = [b["nome"] for b in resumo["blocos"]]
        self.assertEqual(nomes, ["Raiz > Filho0 > Neto0", "Raiz > Filho1 > Neto1"])
        self.assertEqual(resumo["preenchidas"], 2)

    def test_resposta_de_pergunta_inativa_continua_no_resumo(self):
        registro = self._registro(1, 2)
        inativa = PerguntaAuditoria.objects.filter(modelo=registro.modelo).first()
        PerguntaAuditoria.objects.filter(pk=inativa.pk).update(ativo=False)
        resumo = _build_resumo_respostas_registro(registro)
        ids = [linha["pergunta_id"] for b in resumo["blocos"] for linha in b["linhas"]]
        self.assertIn(inativa.pk, ids)

    def test_consultas_nao_crescem_com_topicos_e_perguntas(self):
        def consultas(registro):
            with CaptureQueriesContext(connection) as ctx:
                _build_resumo_respostas_registro(registro)
            return len(ctx)

        pequeno = consultas(self._registro(1, 2))
        grande = consultas(self._registro(6, 8))
        self.assertEqual(pequeno, grande, f"{pequeno} -> {grande}")

    def test_endpoint_inline_consultas_constantes(self):
        def post(registro):
            pergunta = registro.modelo.perguntas.first()
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.post(
                    reverse("auditoria:api_atualizar_resposta_inline", args=[registro.pk]),
                    {"pergunta_id": pergunta.pk, "valor": "Não"},
                )
            self.assertEqual(resp.status_code, 200, resp.content)
            return len(ctx)

        pequeno = post(self._registro(1, 2))
        grande = post(self._registro(6, 8))
        self.assertEqual(pequeno, grande, f"{pequeno} -> {grande}")

    def test_endpoint_inline_nao_le_comentarios_e_mantem_o_resumo(self):
        registro = self._registro(2, 2)
        pergunta = registro.modelo.perguntas.first()
        ComentarioRespostaAuditoria.objects.create(registro=registro, pergunta=pergunta, texto="Um comentário", autor=self.user)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.post(
                reverse("auditoria:api_atualizar_resposta_inline", args=[registro.pk]),
                {"pergunta_id": pergunta.pk, "valor": "Não"},
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse([q for q in ctx.captured_queries if "auditoria_comentariorespostaauditoria" in q["sql"]])
        dados = resp.json()
        completo = _build_resumo_respostas_registro(registro)
        self.assertEqual(dados["preenchidas"], completo["preenchidas"])
        self.assertEqual(dados["total_perguntas"], completo["total_perguntas"])
        self.assertEqual(dados["percentual_preenchimento"], completo["percentual_preenchimento"])
        self.assertEqual([b["total_respondido"] for b in dados["blocos_resumo"]], [b["total_respondido"] for b in completo["blocos"]])

    def test_resumo_completo_continua_trazendo_comentarios(self):
        registro = self._registro(1, 2)
        pergunta = registro.modelo.perguntas.first()
        ComentarioRespostaAuditoria.objects.create(registro=registro, pergunta=pergunta, texto="Visível", autor=self.user)
        linhas = [l for b in _build_resumo_respostas_registro(registro)["blocos"] for l in b["linhas"]]
        self.assertIn("Visível", [c for l in linhas for c in l["comentarios"]])
        linhas = [l for b in _build_resumo_respostas_registro(registro, com_ocorrencias=False)["blocos"] for l in b["linhas"]]
        self.assertEqual([c for l in linhas for c in l["comentarios"]], [])
