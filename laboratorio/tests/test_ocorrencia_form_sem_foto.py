import base64

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from organization.models import Setor
from rh.models import Colaborador

PIXEL = base64.b64encode(b"\x89PNG-conteudo-de-teste" * 80).decode()


class OcorrenciaFormSemFotoTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(username="oc.foto", password="x"))
        setor = Setor.objects.create(nome="Coating")
        for i in range(5):
            Colaborador.objects.create(
                nome_completo=f"Pessoa {i}", matricula=f"OC{i}", setor=setor, foto=f"data:image/png;base64,{PIXEL}",
            )

    def test_formulario_lista_colaboradores_sem_ler_a_foto(self):
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("laboratorio:ocorrencia_create"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Pessoa 3")  # a lista continua completa
        colab = [q["sql"] for q in ctx.captured_queries if 'FROM "rh_colaborador"' in q["sql"] and "nome_completo" in q["sql"]]
        self.assertTrue(colab)
        for sql in colab:
            self.assertNotIn('"rh_colaborador"."foto"', sql)
