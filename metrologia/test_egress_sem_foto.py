import base64
from datetime import date

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from metrologia.models import CategoriaInstrumento, Instrumento
from organization.models import Setor
from rh.models import Colaborador

PIXEL = base64.b64encode(b"\x89PNG-conteudo-de-teste" * 80).decode()


class MetrologiaSemFotoTests(TestCase):
    """As listas de usuários responsáveis (nome e setor) não podem ler a foto base64 do colaborador."""

    def setUp(self):
        self.user = User.objects.create_superuser(username="metro.admin", password="x")
        self.client.force_login(self.user)
        self.setor = Setor.objects.create(nome="Metrologia")
        for i in range(4):
            u = User.objects.create_user(username=f"metro{i}", password="x", first_name=f"Fulano{i}")
            Colaborador.objects.create(
                user_django=u, nome_completo=f"Colab Metro {i}", matricula=f"MT{i}", setor=self.setor,
                foto=f"data:image/png;base64,{PIXEL}",
            )
        self.inst = Instrumento.objects.create(
            tag="TAG-EG", descricao="Paquímetro", fabricante="F", modelo="M", setor=self.setor,
            categoria=CategoriaInstrumento.objects.create(nome="Cat"), ativo=True,
            responsavel=Colaborador.objects.first(), data_proxima_calibracao=date(2020, 1, 1),  # vencido: entra na caixa de entrada
        )

    def _sem_foto(self, url):
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        for q in ctx.captured_queries:
            self.assertNotIn('"rh_colaborador"."foto"', q["sql"], q["sql"][:160])
            self.assertNotRegex(q["sql"], r'T\d+\."foto"')
        return resposta

    def test_detalhe_do_instrumento_nao_le_a_foto(self):
        resposta = self._sem_foto(reverse("detalhe_instrumento", args=[self.inst.id]))
        self.assertContains(resposta, "Fulano0")  # a lista de responsáveis continua completa

    def test_dashboard_nao_le_a_foto(self):
        self._sem_foto(reverse("modulo_metrologia"))
