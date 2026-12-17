from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from laboratorio.models import OcorrenciaLaboratorio
from organization.models import Setor
from qms.views_helpers import get_colaborador_for_user
from rh.models import Colaborador

FOTO = "data:image/png;base64," + "A" * 2000


class ConsultasSemFotoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="lab.sem.foto", password="x")
        self.client.force_login(self.user)
        self.setor = Setor.objects.create(nome="Lab")

    def _colab(self, i):
        return Colaborador.objects.create(
            nome_completo=f"Pessoa {i}", matricula=f"F{i}", setor=self.setor, cargo="Op", foto=FOTO,
        )

    def _colunas_foto(self, ctx):
        return [q["sql"] for q in ctx.captured_queries if '"rh_colaborador"."foto"' in q["sql"]]

    def test_lista_de_ocorrencias_nao_le_a_foto_do_colaborador(self):
        for i in range(3):
            OcorrenciaLaboratorio.objects.create(
                assunto=f"A{i}", detalhamento="x", colaborador=self._colab(i), responsavel=self.user, criado_por=self.user,
            )
        self.client.get(reverse("laboratorio:ocorrencias_list"))  # aquece
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("laboratorio:ocorrencias_list"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Pessoa 0")
        self.assertEqual(self._colunas_foto(ctx), [])

    def test_colaborador_do_usuario_chega_sem_foto_mas_com_acesso_lazy(self):
        colab = self._colab(9)
        colab.user_django = self.user
        colab.save()
        with CaptureQueriesContext(connection) as ctx:
            achado = get_colaborador_for_user(self.user)
        self.assertEqual(achado.id, colab.id)
        self.assertEqual(self._colunas_foto(ctx), [])
        self.assertEqual(achado.foto, FOTO)  # carrega sob demanda quando alguém precisa
