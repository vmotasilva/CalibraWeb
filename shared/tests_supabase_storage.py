import os
from io import StringIO
from unittest import mock
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

from fornecedores.models import DocumentoFornecedor, Fornecedor
from shared import supabase_storage as ss
from shared.media_views import servir_media
from shared.models import ArquivoBinario
from shared.supabase_storage import SupabaseStorage, SupabaseStorageError, chave

ENV = {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "k", "SUPABASE_STORAGE_BUCKET": "b"}


class FakeSupabase:
    """Imita (de forma simplificada) os endpoints de objetos do Supabase Storage."""

    def __init__(self):
        self.objetos = {}
        self.chamadas = []

    def __call__(self, method, url, data=None, headers=None, timeout=30):
        self.chamadas.append((method, url))
        assert headers["Authorization"] == "Bearer k" and headers["apikey"] == "k"
        resto = url.split("/storage/v1/", 1)[1]
        autenticado = resto.startswith("object/authenticated/")
        if autenticado:
            resto = resto[len("object/authenticated/"):]
        elif resto.startswith("object/list/"):
            return 200, {}, b"[]"
        else:
            resto = resto[len("object/"):]
        bucket, _, key = resto.partition("/")
        assert bucket == "b"
        key = unquote(key)
        if method == "POST":
            self.objetos[key] = bytes(data)
            return 200, {}, b"{}"
        if method == "DELETE":
            self.objetos.pop(key, None)
            return 200, {}, b"{}"
        if key not in self.objetos:
            return 404, {}, b'{"error":"not_found"}'
        corpo = self.objetos[key]
        cab = {"Content-Length": str(len(corpo)), "ETag": f'"etag-{len(corpo)}"',
               "Last-Modified": "Wed, 01 Jan 2026 10:00:00 GMT"}
        return 200, cab, (b"" if method == "HEAD" else corpo)


class _Base(TestCase):
    def setUp(self):
        self.fake = FakeSupabase()
        for ctx in (mock.patch.dict(os.environ, ENV), mock.patch.object(ss, "_http", self.fake)):
            ctx.start()
            self.addCleanup(ctx.stop)


class SupabaseStorageTests(_Base):
    def test_salvar_abrir_existir_tamanho_apagar(self):
        st = SupabaseStorage()
        nome = st.save("docs/a.pdf", ContentFile(b"%PDF-conteudo"))
        self.assertEqual(nome, "docs/a.pdf")
        self.assertTrue(st.exists(nome))
        self.assertEqual(st.size(nome), 13)
        self.assertEqual(st.open(nome).read(), b"%PDF-conteudo")
        st.delete(nome)
        self.assertFalse(st.exists(nome))
        with self.assertRaises(FileNotFoundError):
            st.open(nome)
        st.delete(nome)  # apagar de novo não explode

    def test_nome_repetido_nao_sobrescreve(self):
        st = SupabaseStorage()
        a = st.save("x/a.pdf", ContentFile(b"1"))
        b = st.save("x/a.pdf", ContentFile(b"22"))
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.fake.objetos), 2)

    def test_chave_normaliza_acentos_de_forma_deterministica(self):
        self.assertEqual(chave("certificados/ok_1.pdf"), "certificados/ok_1.pdf")
        k = chave("certificados/Certificação nº 5.pdf")
        self.assertRegex(k, r"^certificados/Certificacao_no_5-[0-9a-f]{8}\.pdf$")
        self.assertEqual(k, chave("certificados/Certificação nº 5.pdf"))
        self.assertNotEqual(k, chave("certificados/Certificação nº 6.pdf"))
        st = SupabaseStorage()
        st.save("certificados/Certificação.pdf", ContentFile(b"abc"))
        self.assertTrue(st.exists("certificados/Certificação.pdf"))

    def test_sem_configuracao_da_erro_claro(self):
        with mock.patch.dict(os.environ, {"SUPABASE_URL": ""}):
            with self.assertRaises(SupabaseStorageError):
                SupabaseStorage().exists("a.pdf")

    def test_upload_recusado_levanta_erro(self):
        with mock.patch.object(ss, "_http", return_value=(413, {}, b"too big")):
            with self.assertRaises(SupabaseStorageError):
                SupabaseStorage().save("a.pdf", ContentFile(b"x"))


@override_settings(DEFAULT_FILE_STORAGE="shared.supabase_storage.SupabaseStorage")
class MediaSupabaseTests(_Base):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("u", "u@example.com", "x")
        self.rf = RequestFactory()
        SupabaseStorage().save("c/a.pdf", ContentFile(b"%PDF-1"))

    def _get(self, path="c/a.pdf", **h):
        req = self.rf.get("/media/" + path, **h)
        req.user = self.user
        return servir_media(req, path)

    def test_entrega_e_304_sem_baixar_o_arquivo(self):
        r = self._get()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1")
        self.assertIn("max-age=300", r["Cache-Control"])
        self.fake.chamadas.clear()
        r2 = self._get(HTTP_IF_NONE_MATCH=r["ETag"])
        self.assertEqual(r2.status_code, 304)
        self.assertEqual([m for m, _ in self.fake.chamadas], ["HEAD"])  # nenhum GET do conteúdo

    def test_inexistente_da_404(self):
        with self.assertRaises(Http404):
            self._get("nao/existe.pdf")


class MigracaoTests(_Base):
    def _banco(self, nome, dados):
        return ArquivoBinario.objects.create(nome=nome, conteudo=dados, tamanho=len(dados))

    def _rodar(self, *args):
        out = StringIO()
        call_command("migrar_arquivos_para_supabase", *args, stdout=out)
        return out.getvalue()

    def test_simulacao_nao_envia_nada(self):
        self._banco("a/1.pdf", b"AAA")
        self.assertIn("Simulação", self._rodar())
        self.assertEqual(self.fake.objetos, {})

    def test_apply_envia_verifica_e_remove_so_se_pedido(self):
        self._banco("a/1.pdf", b"AAA")
        self._banco("a/Relatório final.pdf", b"BBBB")
        self._rodar("--apply")
        self.assertEqual(sorted(len(v) for v in self.fake.objetos.values()), [3, 4])
        self.assertEqual(ArquivoBinario.objects.count(), 2)  # sem --remover-do-banco, o banco fica intacto

        saida = self._rodar("--apply", "--remover-do-banco")  # repetível: já estão no bucket
        self.assertIn("já estavam no bucket: 2", saida)
        self.assertEqual(ArquivoBinario.objects.count(), 0)
        self.assertIn("VACUUM FULL", saida)

    def test_falha_de_upload_nao_remove_do_banco(self):
        self._banco("a/1.pdf", b"AAA")
        with mock.patch.object(ss, "_http", return_value=(500, {}, b"erro")):
            with self.assertRaises(CommandError):
                self._rodar("--apply", "--remover-do-banco")
        self.assertEqual(ArquivoBinario.objects.count(), 1)

    def test_remover_sem_apply_e_recusado(self):
        with self.assertRaises(CommandError):
            self._rodar("--remover-do-banco")

    def test_sem_credenciais_o_apply_recusa(self):
        self._banco("a/1.pdf", b"AAA")
        with mock.patch.dict(os.environ, {"SUPABASE_SERVICE_ROLE_KEY": ""}):
            with self.assertRaises(CommandError):
                self._rodar("--apply")


class LimpezaNoSupabaseTests(_Base):
    def test_substituir_e_excluir_apagam_do_bucket(self):
        campo = DocumentoFornecedor._meta.get_field("arquivo")
        original = campo.storage
        campo.storage = SupabaseStorage()
        self.addCleanup(setattr, campo, "storage", original)
        forn = Fornecedor.objects.create(empresa="ACME")
        d = DocumentoFornecedor(fornecedor=forn)
        d.arquivo.save("a.pdf", ContentFile(b"AAA"), save=True)
        antigo = d.arquivo.name
        with self.captureOnCommitCallbacks(execute=True):
            d.arquivo.save("b.pdf", ContentFile(b"BBB"), save=True)
        self.assertFalse(SupabaseStorage().exists(antigo))
        self.assertTrue(SupabaseStorage().exists(d.arquivo.name))
        with self.captureOnCommitCallbacks(execute=True):
            d.delete()
        self.assertEqual(self.fake.objetos, {})
