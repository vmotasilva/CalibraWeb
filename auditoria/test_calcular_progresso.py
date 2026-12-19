from datetime import date

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from auditoria.models import ModeloAuditoria, PerguntaAuditoria, RegistroAuditoria, RespostaAuditoria


class CalcularProgressoTests(TestCase):
    def _registro(self, perguntas, respondidas, vazias=0):
        modelo = ModeloAuditoria.objects.create(nome=f"M{perguntas}", objeto_auditoria="5S", periodicidade="DIARIA")
        ps = [
            PerguntaAuditoria.objects.create(
                modelo=modelo, pergunta=f"P{i}", ordem=i, tipo_resposta="SIM_NAO", ativo=True, obrigatoria=True
            )
            for i in range(perguntas)
        ]
        registro = RegistroAuditoria.objects.create(
            modelo=modelo, alvo="A", data_auditoria=date(2026, 12, 1),
            periodo_inicio=date(2026, 12, 1), periodo_fim=date(2026, 12, 1),
        )
        for p in ps[:respondidas]:
            RespostaAuditoria.objects.create(registro=registro, pergunta=p, valor="Sim")
        for p in ps[respondidas:respondidas + vazias]:
            RespostaAuditoria.objects.create(registro=registro, pergunta=p, valor="")
        return registro

    def test_percentual_ignora_respostas_vazias(self):
        registro = self._registro(perguntas=4, respondidas=1, vazias=2)
        self.assertEqual(registro.calcular_progresso(), 25)

    def test_sem_perguntas_obrigatorias_usa_todas_as_ativas(self):
        registro = self._registro(perguntas=2, respondidas=1)
        PerguntaAuditoria.objects.filter(modelo=registro.modelo).update(obrigatoria=False)
        self.assertEqual(registro.calcular_progresso(), 50)

    def test_consultas_nao_crescem_com_o_numero_de_perguntas(self):
        pequeno = self._registro(perguntas=2, respondidas=1)
        grande = self._registro(perguntas=30, respondidas=10)
        with CaptureQueriesContext(connection) as c1:
            pequeno.calcular_progresso()
        with CaptureQueriesContext(connection) as c2:
            grande.calcular_progresso()
        self.assertEqual(len(c1), len(c2), f"{len(c1)} -> {len(c2)}")
