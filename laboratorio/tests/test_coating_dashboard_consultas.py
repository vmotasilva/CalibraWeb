import json
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from laboratorio.models import (
    CicloManutencaoCoating, ManutencaoRealizadaCoating, RegistroCoating, RegraTurnoCoating,
    TratamentoAntiReflexo, TurnoCoating,
)
from maquinas.models import CategoriaMaquina, Maquina
from organization.models import Setor


class CoatingDashboardConsultasTests(TestCase):
    """O dashboard não pode fazer uma consulta por tratamento×dia nem por registro (manutenções)."""

    def setUp(self):
        cache.clear()
        self.client.force_login(get_user_model().objects.create_superuser(username="coating.dash", password="x"))
        self.regra = RegraTurnoCoating.objects.create(nome="Turno 01", hora_inicio=time(0, 0), hora_fim=time(23, 59))
        categoria = CategoriaMaquina.objects.create(nome="Evaporadora")
        setor = Setor.objects.create(nome="Coating")
        self.maquina = Maquina.objects.create(codigo="EVAPD", categoria=categoria, setor=setor)
        self.ciclo = CicloManutencaoCoating.objects.create(
            maquina=self.maquina, nome="Limpeza", tipo="LIMPEZA", criterio="LOTES", limite_lotes=5, ordem=0,
        )
        self.hoje = timezone.localdate()

    def _tratamentos(self, n):
        return [TratamentoAntiReflexo.objects.get_or_create(nome=f"TRAT{i}")[0] for i in range(n)]

    def _registros(self, tratamentos, dias):
        for delta in range(dias):
            dia = self.hoje - timedelta(days=delta)
            turno, _ = TurnoCoating.objects.get_or_create(data=dia, regra=self.regra)
            base = timezone.make_aware(datetime.combine(dia, time(6, 0)))
            for t_idx, trat in enumerate(tratamentos):
                lote = 100 * delta + t_idx + 1
                for lado in ("CC", "CX"):
                    reg = RegistroCoating.objects.create(
                        turno_coating=turno, maquina=self.maquina, lote=lote, tratamento=trat, lado=lado,
                        hora_entrada=base + timedelta(minutes=60 * t_idx),
                        hora_saida=base + timedelta(minutes=60 * t_idx + 40),
                    )
                    ManutencaoRealizadaCoating.objects.create(registro=reg, ciclo=self.ciclo)

    def _get(self, **params):
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("laboratorio:dashboard_coating"), {"periodo": "15", **params})
        self.assertEqual(resp.status_code, 200)
        return len(ctx), resp

    def test_consultas_nao_crescem_com_tratamentos_dias_e_registros(self):
        self._registros(self._tratamentos(1), 2)
        self._get()  # aquece caches
        pequeno, _ = self._get()

        self._registros(self._tratamentos(4), 12)
        self._get()
        grande, resp = self._get()

        self.assertEqual(pequeno, grande, f"consultas cresceram: {pequeno} -> {grande}")
        self.assertEqual(resp.status_code, 200)

    def test_graficos_por_tratamento_mantem_os_valores(self):
        trats = self._tratamentos(2)
        self._registros(trats, 3)
        # Um lote extra do 2º tratamento hoje (2 registros = 1 lote a mais).
        turno = TurnoCoating.objects.get(data=self.hoje, regra=self.regra)
        base = timezone.make_aware(datetime.combine(self.hoje, time(15, 0)))
        for lado in ("CC", "CX"):
            RegistroCoating.objects.create(
                turno_coating=turno, maquina=self.maquina, lote=999, tratamento=trats[1], lado=lado,
                hora_entrada=base, hora_saida=base + timedelta(minutes=30),
            )

        _, resp = self._get(periodo="7")
        datasets = {d["label"]: d["data"] for d in json.loads(resp.context["datasets_dia"])}
        self.assertEqual(set(datasets), {"TRAT0", "TRAT1"})
        # Dias em ordem cronológica: o último é hoje; só os 3 últimos dias têm registros.
        self.assertEqual(datasets["TRAT0"][-3:], [1, 1, 1])
        self.assertEqual(datasets["TRAT1"][-3:], [1, 1, 2])
        self.assertEqual(sum(datasets["TRAT0"]), 3)
        self.assertEqual(sum(datasets["TRAT1"]), 4)

        semanal = {d["label"]: d["data"] for d in json.loads(resp.context["datasets_sem"])}
        self.assertEqual(sum(semanal["TRAT0"]), 3)
        self.assertEqual(sum(semanal["TRAT1"]), 4)
        mensal = {d["label"]: d["data"] for d in json.loads(resp.context["datasets_mes"])}
        self.assertEqual(sum(mensal["TRAT1"]), 4)
