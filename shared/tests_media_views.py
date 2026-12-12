from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from shared.media_views import servir_media
from shared.models import ArquivoBinario


class ServirMediaTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", "u@example.com", "x")
        self.rf = RequestFactory()
        ArquivoBinario.objects.create(nome="certs/a.pdf", conteudo=b"%PDF-1.4 conteudo", tamanho=17)

    def _get(self, path="certs/a.pdf", **headers):
        req = self.rf.get("/media/" + path, **headers)
        req.user = self.user
        return servir_media(req, path)

    def test_entrega_com_cabecalhos_de_cache_e_304_sem_ler_o_blob(self):
        r = self._get()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 conteudo")
        self.assertIn("max-age=300", r["Cache-Control"])
        etag = r["ETag"]
        self.assertTrue(etag)

        # Revalidação: 304 e nenhuma leitura do conteúdo (coluna `conteudo`).
        with self.assertNumQueries(1):
            r2 = self._get(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(r2.status_code, 304)

    def test_arquivo_regravado_muda_etag_e_inexistente_da_404(self):
        from django.http import Http404
        etag1 = self._get()["ETag"]
        obj = ArquivoBinario.objects.get(nome="certs/a.pdf")
        obj.conteudo, obj.tamanho = b"novo conteudo maior", 19
        obj.save()
        self.assertNotEqual(self._get()["ETag"], etag1)
        with self.assertRaises(Http404):
            self._get("nao/existe.pdf")
