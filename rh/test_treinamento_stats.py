from datetime import date

from django.test import TestCase

from organization.models import Setor
from procedures.models import (
    ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, RegistroTreinamento, SubGrupoTreinamento,
)
from rh.models import Colaborador
from rh.views.views import _compute_treinamento_stats_por_colaborador_ids

EPOCH = date(1970, 1, 1)


def _referencia(colab_ids, procs_por_colab):
    """Regra original, registro a registro (a função agora agrega no banco)."""
    best, stats = {}, {}
    for t in RegistroTreinamento.objects.filter(colaborador_id__in=colab_ids, ativo=True, procedimento__isnull=False).select_related('procedimento'):
        if t.data_treinamento == EPOCH:
            continue
        rank = (2, t.data_treinamento, t.id) if t.data_treinamento else (1, date.min, t.id)
        k = (t.colaborador_id, t.procedimento_id)
        if k not in best or rank > best[k][0]:
            best[k] = (rank, t)
    for cid in colab_ids:
        pend, ult = 0, None
        for pid in procs_por_colab[cid]:
            t = best.get((cid, pid), (None, None))[1]
            if not t or t.status_treinamento not in ('OK', 'VIGENTE'):
                pend += 1
            dt = t.data_treinamento if t else None
            if dt and dt != EPOCH and (ult is None or dt > ult):
                ult = dt
        stats[cid] = {'vigentes': len(procs_por_colab[cid]) - pend, 'pendentes': pend, 'ultima_data': ult}
    return stats


class TreinamentoStatsAgregadoTests(TestCase):
    def setUp(self):
        setor = Setor.objects.create(nome='Qualidade')
        self.colabs = [
            Colaborador.objects.create(nome_completo=f'Pessoa {i}', matricula=f'M{i}', setor=setor, cargo='Analista')
            for i in range(3)
        ]
        self.p_ok, self.p_vencido, self.p_sem_data, self.p_epoch, self.p_nada, self.p_sem_aprov = [
            Procedimento.objects.create(codigo=f'P{i}', nome=f'Proc {i}', data_aprovacao=ap)
            for i, ap in enumerate([date(2026, 1, 1), date(2026, 6, 1), date(2026, 1, 1), date(2026, 1, 1), date(2026, 1, 1), None])
        ]
        perfil = PerfilTreinamento.objects.create(nome='Perfil')
        grupo = GrupoTreinamento.objects.create(perfil=perfil, nome='G')
        sub = SubGrupoTreinamento.objects.create(grupo=grupo, nome='S')
        sub.procedimentos.set([self.p_ok, self.p_vencido, self.p_sem_data, self.p_epoch, self.p_nada, self.p_sem_aprov])
        for c in self.colabs:
            ColaboradorPerfil.objects.create(colaborador=c, perfil=perfil, data_atribuicao=date(2026, 1, 1))

        def reg(c, p, d, ativo=True):
            RegistroTreinamento.objects.create(colaborador=c, procedimento=p, data_treinamento=d, ativo=ativo, tipo='PROCEDIMENTO')

        a, b, _ = self.colabs
        reg(a, self.p_ok, date(2025, 5, 1)); reg(a, self.p_ok, date(2026, 3, 1))      # o mais recente vale
        reg(a, self.p_vencido, date(2026, 2, 1))                                        # anterior à aprovação
        reg(a, self.p_sem_data, None); reg(a, self.p_epoch, EPOCH)                      # sem data / sentinela
        reg(a, self.p_sem_aprov, date(2024, 1, 1))
        reg(b, self.p_ok, date(2026, 2, 1), ativo=False)                               # inativo é ignorado
        reg(b, self.p_sem_data, None); reg(b, self.p_sem_data, date(2026, 4, 1))       # data válida vence o sem data
        reg(b, self.p_epoch, EPOCH); reg(b, self.p_epoch, None)                        # só sentinela + sem data

    def test_resultado_igual_a_regra_original(self):
        ids = [c.id for c in self.colabs]
        procs = {c.id: {self.p_ok.id, self.p_vencido.id, self.p_sem_data.id, self.p_epoch.id, self.p_nada.id, self.p_sem_aprov.id} for c in self.colabs}
        self.assertEqual(_compute_treinamento_stats_por_colaborador_ids(ids), _referencia(ids, procs))

    def test_cenario_exercita_vigente_pendente_e_ultima_data(self):
        a = self.colabs[0]
        r = _compute_treinamento_stats_por_colaborador_ids([a.id])[a.id]
        # p_ok (2026-03) e p_sem_aprov vigentes; vencido, sem data, sentinela e nada pendentes
        self.assertEqual((r['vigentes'], r['pendentes']), (2, 4))
        self.assertEqual(r['ultima_data'], date(2026, 3, 1))
