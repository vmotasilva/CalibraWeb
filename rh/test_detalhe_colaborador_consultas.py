from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from organization.models import Setor
from procedures.models import ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, SubGrupoTreinamento
from rh.models import Colaborador


class DetalheColaboradorConsultasTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(username="rh.detalhe", password="x"))
        setor = Setor.objects.create(nome="Qualidade")
        self.colab = Colaborador.objects.create(nome_completo="Fulano", matricula="D1", setor=setor, cargo="Analista")
        self.perfil = PerfilTreinamento.objects.create(nome="Perfil", codigo="PF1")
        ColaboradorPerfil.objects.create(colaborador=self.colab, perfil=self.perfil, data_atribuicao=date(2026, 1, 1))
        self._n = 0

    def _grupo(self, subgrupos=2, procs=2):
        self._n += 1
        grupo = GrupoTreinamento.objects.create(perfil=self.perfil, nome=f"G{self._n}", ordem=self._n)
        for s in range(subgrupos):
            sub = SubGrupoTreinamento.objects.create(grupo=grupo, nome=f"S{self._n}-{s}", ordem=s)
            sub.procedimentos.set([
                Procedimento.objects.create(codigo=f"P{self._n}-{s}-{p}", nome="x", data_aprovacao=date(2026, 1, 1))
                for p in range(procs)
            ])

    def _consultas(self):
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("rh:detalhe_colaborador", args=[self.colab.id]))
        self.assertEqual(resposta.status_code, 200)
        return len(ctx)

    def test_consultas_nao_crescem_com_grupos_subgrupos_e_procedimentos(self):
        self._grupo(1, 1)
        self._consultas()  # aquece caches de permissão/sessão
        pequeno = self._consultas()
        for _ in range(4):
            self._grupo(3, 3)
        grande = self._consultas()
        self.assertEqual(pequeno, grande)

    def test_ordem_de_grupos_e_procedimentos_e_mantida(self):
        self._grupo(1, 2)
        self._grupo(1, 2)
        resposta = self.client.get(reverse("rh:detalhe_colaborador", args=[self.colab.id]))
        grupos = list(resposta.context["matriz_treinamentos"]["PF1"]["grupos"].values())
        self.assertEqual([g["grupo"].nome for g in grupos], ["G1", "G2"])
        codigos = [p["procedimento"].codigo for g in grupos for sg in g["subgrupos"].values() for p in sg["procedimentos"]]
        self.assertEqual(codigos, sorted(codigos[:2]) + sorted(codigos[2:]))
