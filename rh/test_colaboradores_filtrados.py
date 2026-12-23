from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from organization.models import Setor
from rh.models import Colaborador


class ColaboradoresFiltradosTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(self.user)
        setor = Setor.objects.create(nome="Qualidade")
        self.chefe = Colaborador.objects.create(
            nome_completo="Chefe", matricula="M0", setor=setor, cargo="Gerente"
        )
        self.com_foto = Colaborador.objects.create(
            nome_completo="Com Foto", matricula="M1", setor=setor, cargo="Analista",
            lider=self.chefe,
        )
        self.sem_foto = Colaborador.objects.create(
            nome_completo="Sem Foto", matricula="M2", setor=setor, cargo="Analista",
        )

    def _lista(self):
        resp = self.client.get(reverse("rh:api_colaboradores_filtrados"))
        self.assertEqual(resp.status_code, 200)
        return {c["id"]: c for c in resp.json()["colaboradores"]}

    def test_lista_devolve_os_dados_sem_foto(self):
        dados = self._lista()
        self.assertNotIn("foto", dados[self.com_foto.id])
        self.assertEqual(dados[self.com_foto.id]["lider"], "Chefe")
        self.assertEqual(dados[self.com_foto.id]["setor"], "Qualidade")
        self.assertEqual(dados[self.com_foto.id]["status"], "ATIVO")

    def test_sql_da_lista_nao_seleciona_a_coluna_foto(self):
        with CaptureQueriesContext(connection) as ctx:
            self._lista()
        principais = [q["sql"] for q in ctx.captured_queries if "rh_colaborador" in q["sql"] and "nome_completo" in q["sql"]]
        self.assertTrue(principais)
        for sql in principais:
            select = sql.split(" FROM ")[0]
            self.assertNotIn('"foto"', select)
