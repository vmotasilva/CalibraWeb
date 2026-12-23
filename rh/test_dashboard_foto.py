import base64

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from organization.models import Setor
from rh.models import Colaborador

PIXEL = base64.b64encode(b"\x89PNG-conteudo-de-teste" * 80).decode()


class DashboardRHFotoTests(TestCase):
    """A lista do RH não leva o base64 das fotos no HTML nem no SQL: a imagem vem da URL com cache."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("rh.admin", "a@example.com", "x"))
        setor = Setor.objects.create(nome="Qualidade")
        self.chefe = Colaborador.objects.create(
            nome_completo="Chefe Foto", matricula="C0", setor=setor, foto=f"data:image/png;base64,{PIXEL}",
        )
        self.com_foto = Colaborador.objects.create(
            nome_completo="Com Foto", matricula="C1", setor=setor, lider=self.chefe,
            foto=f"data:image/png;base64,{PIXEL}",
        )
        self.sem_foto = Colaborador.objects.create(nome_completo="Sem Foto", matricula="C2", setor=setor)

    def _abrir(self):
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("modulo_rh"))
        self.assertEqual(resposta.status_code, 200)
        return resposta, ctx

    def test_html_usa_url_da_foto_e_nao_o_base64(self):
        resposta, _ = self._abrir()
        html = resposta.content.decode()
        self.assertNotIn(PIXEL[:60], html)
        url = reverse("rh:api_foto_colaborador", args=[self.com_foto.id])
        self.assertIn(f"{url}?v=", html)
        self.assertNotIn(reverse("rh:api_foto_colaborador", args=[self.sem_foto.id]), html)

    def test_sql_da_lista_nao_le_a_coluna_foto(self):
        _, ctx = self._abrir()
        for q in ctx.captured_queries:
            sql = q["sql"].replace('LENGTH("rh_colaborador"."foto")', "")  # só o tamanho, para a URL de cache
            if "FROM \"rh_colaborador\"" in sql and "nome_completo" in sql:
                for alias in ('"rh_colaborador"', "T3", "T4", "T5", "T6"):
                    self.assertNotIn(f'{alias}."foto"'.replace('"rh_colaborador".', '"rh_colaborador".'), sql)

    def test_endpoint_da_foto_continua_servindo_a_imagem(self):
        resposta = self.client.get(reverse("rh:api_foto_colaborador", args=[self.com_foto.id]))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], "image/png")
