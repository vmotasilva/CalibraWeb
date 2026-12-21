import json
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from laboratorio.models import RegistroCoating, RegraTurnoCoating, TratamentoAntiReflexo, TurnoCoating
from maquinas.models import CategoriaMaquina, Maquina
from organization.models import Setor


class AnalisarHorariosColunasTests(TestCase):
    """O contexto de lotes vizinhos lê só as colunas que usa e não faz consultas por linha."""

    def setUp(self):
        cache.clear()
        self.client.force_login(get_user_model().objects.create_superuser(username="coating.ah", password="x"))
        regra = RegraTurnoCoating.objects.create(nome="Turno 01", hora_inicio=time(0, 0), hora_fim=time(23, 59))
        hoje = timezone.localdate()
        turno = TurnoCoating.objects.create(data=hoje, regra=regra)
        maquina = Maquina.objects.create(
            codigo="EVAPH", categoria=CategoriaMaquina.objects.create(nome="Evaporadora"),
            setor=Setor.objects.create(nome="Coating"),
        )
        trat = TratamentoAntiReflexo.objects.create(nome="CRIZAL")
        base = timezone.make_aware(datetime.combine(hoje, time(0, 30)))
        self.registros = []
        for lote in range(1, 9):
            for lado in ("CC", "CX"):
                self.registros.append(RegistroCoating.objects.create(
                    turno_coating=turno, maquina=maquina, lote=lote, tratamento=trat, lado=lado,
                    hora_entrada=base + timedelta(minutes=120 * lote),
                    hora_saida=base + timedelta(minutes=120 * lote + 60),
                    observacao="OBSERVACAO-LONGA",
                ))

    def _analisar(self, registro, **extra):
        corpo = {
            "id": registro.id, "lote": registro.lote, "maquina_id": registro.maquina_id,
            "tratamento_id": registro.tratamento_id,
            "hora_entrada": timezone.localtime(registro.hora_entrada).strftime("%Y-%m-%dT%H:%M"),
            "hora_saida": timezone.localtime(registro.hora_saida).strftime("%Y-%m-%dT%H:%M"),
            **extra,
        }
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.post(
                reverse("laboratorio:api_analisar_horarios_coating"), json.dumps(corpo), content_type="application/json"
            )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["success"])
        return resp.json(), [q["sql"] for q in ctx.captured_queries]

    def test_nao_le_colunas_desnecessarias_nem_faz_consulta_por_linha(self):
        dados, sqls = self._analisar(self.registros[6])
        vizinhos = dados["contexto"]["vizinhos"]
        self.assertGreaterEqual(len(vizinhos), 3)
        # (a busca do próprio registro por id lê todas as colunas de propósito)
        lotes = [
            q for q in sqls
            if '"laboratorio_registrocoating"' in q and "hora_entrada" in q
            and '"laboratorio_registrocoating"."id" = ' not in q
        ]
        self.assertTrue(lotes)
        for sql in lotes:
            self.assertNotIn('"observacao"', sql)
        # Campo adiado vira "WHERE id = N LIMIT 21" por linha; só a busca do próprio registro pode existir.
        por_id = [q for q in sqls if 'WHERE "laboratorio_registrocoating"."id" = ' in q]
        self.assertEqual(len(por_id), 1, por_id)
