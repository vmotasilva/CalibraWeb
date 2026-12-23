from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from auditoria.models import (
    ComentarioRespostaAuditoria, ModeloAuditoria, PerguntaAuditoria, RegistroAuditoria,
)
from auditoria.views import _ocorrencias_abertas_disponiveis


class OcorrenciasDisponiveisColunasTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="aud.det", password="x")
        self.client.force_login(self.user)
        self.modelo = ModeloAuditoria.objects.create(nome="M", objeto_auditoria="5S", periodicidade="DIARIA")
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="P1", ordem=1, tipo_resposta="SIM_NAO", ativo=True,
        )
        self.atual = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="A", data_auditoria=date(2026, 12, 2),
            periodo_inicio=date(2026, 12, 2), periodo_fim=date(2026, 12, 2),
        )
        self.antigo = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="A", data_auditoria=date(2026, 12, 1),
            periodo_inicio=date(2026, 12, 1), periodo_fim=date(2026, 12, 1), observacoes="OBS-GRANDE" * 50,
        )
        for i in range(3):
            ComentarioRespostaAuditoria.objects.create(
                registro=self.antigo, pergunta=self.pergunta, autor=self.user,
                texto=f"Piso sujo {i % 2}", data_referencia=date(2026, 12, 1), requer_tratativa=bool(i % 2),
            )

    def test_agrupa_igual_e_nao_le_o_registro_nem_colunas_extras(self):
        with CaptureQueriesContext(connection) as ctx:
            result = _ocorrencias_abertas_disponiveis(self.atual)
        itens = result[str(self.pergunta.id)]
        self.assertEqual(sorted(i["ocorrencias"] for i in itens), [1, 2])
        self.assertTrue(all(i["texto"].startswith("Piso sujo") for i in itens))
        principal = [
            q["sql"] for q in ctx.captured_queries
            if 'FROM "auditoria_comentariorespostaauditoria"' in q["sql"] and "criado_em" in q["sql"].split("FROM")[0]
        ][0]
        self.assertNotIn("observacoes", principal)  # sem join com o registro
        self.assertNotIn('"auditoria_comentariorespostaauditoria"."resolucao"', principal)

    def test_pagina_do_registro_continua_abrindo(self):
        resposta = self.client.get(reverse("auditoria:registro_detail", args=[self.atual.pk]))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Piso sujo")
