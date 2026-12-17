from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from laboratorio.models import (
    CicloManutencaoCoating, ItemChecklistCiclo, RegistroCoating, RegraTurnoCoating,
    TratamentoAntiReflexo, TurnoCoating,
)
from maquinas.models import CategoriaMaquina, Maquina
from organization.models import Setor


class CoatingPainelConsultasTests(TestCase):
    """O nº de consultas do painel não pode crescer com máquinas, ciclos, itens ou registros."""

    def setUp(self):
        cache.clear()
        self.client.force_login(get_user_model().objects.create_superuser(username="coating.consultas", password="x"))
        self.regra = RegraTurnoCoating.objects.create(nome="Turno 01", hora_inicio=time(0, 0), hora_fim=time(23, 59))
        self.turno = TurnoCoating.objects.create(data=timezone.localdate(), regra=self.regra)
        self.categoria = CategoriaMaquina.objects.create(nome="Evaporadora")
        self.setor = Setor.objects.create(nome="Coating")
        self.tratamento = TratamentoAntiReflexo.objects.create(nome="CRIZAL")
        self.base = timezone.make_aware(datetime.combine(timezone.localdate(), time(6, 0)))

    def _maquina(self, codigo, ciclos=3, itens=3):
        maquina = Maquina.objects.create(codigo=codigo, categoria=self.categoria, setor=self.setor)
        for c in range(ciclos):
            ciclo = CicloManutencaoCoating.objects.create(
                maquina=maquina, nome=f"Ciclo {c}", tipo="LIMPEZA", criterio="LOTES", limite_lotes=5, ordem=c,
            )
            for i in range(itens):
                ItemChecklistCiclo.objects.create(ciclo=ciclo, texto=f"Item {i}", ordem=i)
        return maquina

    def _registros(self, maquina, lotes):
        for lote in range(1, lotes + 1):
            for lado in ("CC", "CX"):
                RegistroCoating.objects.create(
                    turno_coating=self.turno, maquina=maquina, lote=lote, tratamento=self.tratamento, lado=lado,
                    hora_entrada=self.base + timedelta(minutes=60 * lote),
                    hora_saida=self.base + timedelta(minutes=60 * lote + 40),
                )

    def _consultas(self, maquina):
        # Com o histórico em cache (situação normal em produção); o 1º acesso só aquece.
        cache.clear()
        self.client.get(reverse("laboratorio:coating_painel"), {"maquina": maquina.id})
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("laboratorio:coating_painel"), {"maquina": maquina.id})
        self.assertEqual(resp.status_code, 200)
        return len(ctx), resp

    def test_consultas_nao_crescem_com_maquinas_ciclos_e_registros(self):
        m1 = self._maquina("EVAP1", ciclos=2, itens=2)
        self._registros(m1, 2)
        pequeno, _ = self._consultas(m1)

        for n in range(2, 7):
            self._maquina(f"EVAP{n}", ciclos=4, itens=4)
        self._registros(m1, 5)  # a página mostra 10 registros por vez
        grande, resp = self._consultas(m1)

        self.assertEqual(len(resp.context["registros"]), 10)
        self.assertEqual(pequeno, grande, f"consultas cresceram: {pequeno} -> {grande}")
