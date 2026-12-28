from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from laboratorio.models import OcorrenciaLaboratorio
from rh.models import Colaborador
from shared.models import AcaoOcorrencia


class CentralOcorrenciasConsultasTests(TestCase):
    """A Central de Ocorrências não pode fazer consultas por ocorrência."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser(username="central.adm", password="x")
        self.client.force_login(self.user)
        self.colab = Colaborador.objects.create(nome_completo="Fulano", matricula="CE0", cargo="Op", user_django=self.user)

    def _ocorrencias(self, n, inicio=0):
        for i in range(inicio, inicio + n):
            oc = OcorrenciaLaboratorio.objects.create(
                assunto=f"Oc {i}", detalhamento="x", responsavel=self.user, criado_por=self.user, colaborador=self.colab)
            a = AcaoOcorrencia.objects.create(origem="laboratorio", ocorrencia_id=oc.pk, descricao="Agir", criado_por=self.user)
            a.responsaveis.add(self.colab)

    def _consultas(self):
        url = reverse("ocorrencias_central")
        self.client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return len(ctx.captured_queries)

    def test_consultas_nao_crescem_com_o_numero_de_ocorrencias(self):
        self._ocorrencias(2)
        poucas = self._consultas()
        self._ocorrencias(10, inicio=2)
        muitas = self._consultas()
        self.assertEqual(poucas, muitas)
