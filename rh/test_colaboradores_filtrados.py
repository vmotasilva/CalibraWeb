import base64

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from organization.models import Setor
from rh.models import Colaborador

PIXEL = base64.b64encode(b"\x89PNG-conteudo-de-teste" * 50).decode()


class ColaboradoresFiltradosFotoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(self.user)
        setor = Setor.objects.create(nome="Qualidade")
        self.chefe = Colaborador.objects.create(
            nome_completo="Chefe", matricula="M0", setor=setor, cargo="Gerente"
        )
        self.com_foto = Colaborador.objects.create(
            nome_completo="Com Foto", matricula="M1", setor=setor, cargo="Analista",
            lider=self.chefe, foto=f"data:image/png;base64,{PIXEL}",
        )
        self.sem_foto = Colaborador.objects.create(
            nome_completo="Sem Foto", matricula="M2", setor=setor, cargo="Analista",
        )

    def _lista(self):
        resp = self.client.get(reverse("rh:api_colaboradores_filtrados"))
        self.assertEqual(resp.status_code, 200)
        return {c["id"]: c for c in resp.json()["colaboradores"]}

    def test_lista_nao_traz_base64_e_aponta_para_a_url_da_foto(self):
        dados = self._lista()
        url = dados[self.com_foto.id]["foto"]
        self.assertTrue(url.startswith(reverse("rh:api_foto_colaborador", args=[self.com_foto.id])))
        self.assertNotIn(PIXEL[:40], str(dados))
        self.assertEqual(dados[self.sem_foto.id]["foto"], "")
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
            # Length("foto") é permitido; a coluna crua não.
            self.assertNotIn('"rh_colaborador"."foto"', select.replace("LENGTH(\"rh_colaborador\".\"foto\")", ""))

    def test_endpoint_devolve_imagem_com_cache(self):
        resp = self.client.get(reverse("rh:api_foto_colaborador", args=[self.com_foto.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/png")
        self.assertIn("max-age=86400", resp["Cache-Control"])
        self.assertEqual(resp.content, base64.b64decode(PIXEL))

    def test_endpoint_404_sem_foto(self):
        resp = self.client.get(reverse("rh:api_foto_colaborador", args=[self.sem_foto.id]))
        self.assertEqual(resp.status_code, 404)

    def test_endpoint_respeita_visibilidade(self):
        comum = User.objects.create_user("comum", "c@example.com", "x")
        Colaborador.objects.create(
            nome_completo="Comum", matricula="M9", cargo="Operador", user_django=comum,
        )
        self.client.force_login(comum)
        resp = self.client.get(reverse("rh:api_foto_colaborador", args=[self.com_foto.id]))
        self.assertEqual(resp.status_code, 404)

    def test_foto_nova_muda_a_versao_da_url(self):
        antes = self._lista()[self.com_foto.id]["foto"]
        self.com_foto.foto = f"data:image/png;base64,{PIXEL}{PIXEL}"
        self.com_foto.save()
        depois = self._lista()[self.com_foto.id]["foto"]
        self.assertNotEqual(antes, depois)
