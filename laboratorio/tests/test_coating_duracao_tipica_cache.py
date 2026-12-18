from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from laboratorio.coating_horarios import DURACAO_PADRAO, duracao_tipica
from laboratorio.models import RegistroCoating, RegraTurnoCoating, TratamentoAntiReflexo, TurnoCoating
from maquinas.models import CategoriaMaquina, Maquina
from organization.models import Setor


class DuracaoTipicaCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        regra = RegraTurnoCoating.objects.create(nome="Turno 01", hora_inicio=time(0, 0), hora_fim=time(23, 59))
        self.turno = TurnoCoating.objects.create(data=timezone.localdate(), regra=regra)
        categoria = CategoriaMaquina.objects.create(nome="Evaporadora")
        setor = Setor.objects.create(nome="Coating")
        self.maquina = Maquina.objects.create(codigo="DLX1", categoria=categoria, setor=setor)
        self.outra = Maquina.objects.create(codigo="DLX2", categoria=categoria, setor=setor)
        self.trat = TratamentoAntiReflexo.objects.create(nome="BLUE CUT")
        self.base = timezone.make_aware(datetime.combine(timezone.localdate(), time(1, 0)))
        for i in range(6):
            self._ciclo(self.maquina, i, minutos=60)

    def _ciclo(self, maquina, i, minutos):
        entrada = self.base + timedelta(hours=i * 2)
        return RegistroCoating.objects.create(
            turno_coating=self.turno, maquina=maquina, lote=100 + i, tratamento=self.trat, lado="CC",
            hora_entrada=entrada, hora_saida=entrada + timedelta(minutes=minutos),
        )

    def test_mediana_e_segunda_chamada_sem_consulta(self):
        valor, base, confiavel = duracao_tipica(self.maquina, self.trat)
        self.assertEqual(valor, timedelta(minutes=60))
        self.assertTrue(confiavel)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(duracao_tipica(self.maquina, self.trat)[0], timedelta(minutes=60))
        self.assertEqual(len(ctx), 0)

    def test_gravar_lote_da_maquina_recalcula(self):
        duracao_tipica(self.maquina, self.trat)
        for i in range(6, 20):
            self._ciclo(self.maquina, i, minutos=100)
        self.assertEqual(duracao_tipica(self.maquina, self.trat)[0], timedelta(minutes=100))

    def test_outra_maquina_nao_e_afetada_e_sem_historico_usa_padrao(self):
        duracao_tipica(self.maquina, self.trat)
        self.assertEqual(duracao_tipica(self.outra, self.trat)[0], DURACAO_PADRAO)
        with CaptureQueriesContext(connection) as ctx:
            duracao_tipica(self.maquina, self.trat)
        self.assertEqual(len(ctx), 0)

    @override_settings(COATING_HISTORICO_CACHE_SEGUNDOS=0)
    def test_ttl_zero_desliga(self):
        duracao_tipica(self.maquina, self.trat)
        with CaptureQueriesContext(connection) as ctx:
            duracao_tipica(self.maquina, self.trat)
        self.assertGreater(len(ctx), 0)
