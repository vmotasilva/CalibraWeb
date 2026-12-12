import base64
import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings

from auditoria.models import Norma
from shared import supabase_storage as ss
from shared.campos import MARCADOR
from shared.tests_supabase_storage import ENV, FakeSupabase

SUPABASE = override_settings(DEFAULT_FILE_STORAGE="shared.supabase_storage.SupabaseStorage")
B64 = base64.b64encode(b"PK\x03\x04 conteudo de um xlsx " * 50).decode()


def crua(pk, campo="template_xlsx_base64"):
    return Norma.objects.filter(pk=pk).values_list(campo, flat=True).get()


class _Base(TestCase):
    def setUp(self):
        self.fake = FakeSupabase()
        for ctx in (mock.patch.dict(os.environ, ENV), mock.patch.object(ss, "_http", self.fake)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def metodos(self):
        return [m for m, _ in self.fake.chamadas]


class SemSupabaseTests(_Base):
    def test_sem_supabase_o_conteudo_continua_inline(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        self.assertEqual(crua(n.pk), B64)
        self.assertEqual(self.fake.objetos, {})
        self.assertEqual(Norma.objects.get(pk=n.pk).template_xlsx_base64, B64)


@SUPABASE
class ComSupabaseTests(_Base):
    def test_salva_no_bucket_e_deixa_so_a_referencia_no_banco(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        ref = crua(n.pk)
        self.assertTrue(ref.startswith(MARCADOR))
        self.assertLess(len(ref), 200)
        self.assertEqual(len(self.fake.objetos), 1)
        self.assertEqual(next(iter(self.fake.objetos.values())).decode(), B64)
        self.assertEqual(n.template_xlsx_base64, B64)  # instância recém-salva: sem baixar de volta
        self.assertNotIn("GET", self.metodos())

    def test_leitura_baixa_sob_demanda_uma_vez_e_defer_nao_baixa(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        self.fake.chamadas.clear()

        sem = Norma.objects.defer("template_xlsx_base64", "template_docx_base64").get(pk=n.pk)
        self.assertIn("template_xlsx_base64", sem.get_deferred_fields())
        self.assertEqual(self.metodos(), [])  # defer: nada de rede

        carregada = Norma.objects.get(pk=n.pk)
        self.assertEqual(self.metodos(), [])  # carregar a linha também não baixa
        self.assertEqual(base64.b64decode(carregada.template_xlsx_base64)[:2], b"PK")
        carregada.template_xlsx_base64
        self.assertEqual(self.metodos().count("GET"), 1)  # cache por instância

        # campo adiado: ao acessar, carrega a coluna e então baixa o conteúdo
        self.assertEqual(sem.template_xlsx_base64, B64)
        self.assertEqual(self.metodos().count("GET"), 2)

    def test_valor_antigo_inline_continua_legivel_com_supabase_ativo(self):
        n = Norma.objects.create(codigo="N1")
        Norma.objects.filter(pk=n.pk).update(template_xlsx_base64=B64)  # simula dado legado
        self.assertEqual(Norma.objects.get(pk=n.pk).template_xlsx_base64, B64)
        self.assertEqual(self.fake.objetos, {})

    def test_vazio_nao_gera_objeto(self):
        n = Norma.objects.create(codigo="N1")
        self.assertEqual(crua(n.pk), "")
        self.assertEqual(self.fake.objetos, {})
        self.assertEqual(Norma.objects.get(pk=n.pk).template_xlsx_base64, "")

    def test_substituir_apaga_o_objeto_antigo(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        with self.captureOnCommitCallbacks(execute=True):
            n.template_xlsx_base64 = B64[::-1]
            n.save()
        self.assertEqual(len(self.fake.objetos), 1)
        self.assertEqual(next(iter(self.fake.objetos.values())).decode(), B64[::-1])

    def test_limpar_o_campo_apaga_o_objeto(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        with self.captureOnCommitCallbacks(execute=True):
            n.template_xlsx_base64 = ""
            n.save()
        self.assertEqual(self.fake.objetos, {})
        self.assertEqual(crua(n.pk), "")

    def test_salvar_outro_campo_nao_mexe_no_arquivo(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        ref = crua(n.pk)
        with self.captureOnCommitCallbacks(execute=True):
            n = Norma.objects.defer("template_xlsx_base64").get(pk=n.pk)
            n.descricao = "nova"
            n.save()
        self.assertEqual(crua(n.pk), ref)
        self.assertEqual(len(self.fake.objetos), 1)

    def test_excluir_apaga_e_referencia_compartilhada_so_some_com_o_ultimo(self):
        a = Norma.objects.create(codigo="A", template_xlsx_base64=B64)
        b = Norma.objects.create(codigo="B")
        Norma.objects.filter(pk=b.pk).update(template_xlsx_base64=crua(a.pk))  # mesma referência
        with self.captureOnCommitCallbacks(execute=True):
            a.delete()
        self.assertEqual(len(self.fake.objetos), 1)  # B ainda usa
        with self.captureOnCommitCallbacks(execute=True):
            Norma.objects.get(pk=b.pk).delete()
        self.assertEqual(self.fake.objetos, {})

    def test_falha_ao_apagar_orfao_nao_derruba_a_operacao(self):
        n = Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        with mock.patch.object(ss, "_http", return_value=(402, {}, b"quota")):
            with self.assertLogs("shared.arquivos_db", level="ERROR"):
                with self.captureOnCommitCallbacks(execute=True):
                    n.delete()  # o commit já foi feito; a falha do Supabase só é registrada
        self.assertFalse(Norma.objects.filter(pk=n.pk).exists())

    def test_falha_de_upload_nao_grava_a_linha(self):
        with mock.patch.object(ss, "_http", return_value=(500, {}, b"erro")):
            with self.assertRaises(ss.SupabaseStorageError), transaction.atomic():
                Norma.objects.create(codigo="N1", template_xlsx_base64=B64)
        self.assertFalse(Norma.objects.filter(codigo="N1").exists())


class ComandoExternalizarTests(_Base):
    def _rodar(self, *args):
        out = StringIO()
        call_command("externalizar_base64", *args, stdout=out)
        return out.getvalue()

    def _legado(self, codigo, conteudo=B64):
        n = Norma.objects.create(codigo=codigo)
        Norma.objects.filter(pk=n.pk).update(template_xlsx_base64=conteudo)
        return n

    def test_simulacao_nao_altera_nada(self):
        n = self._legado("N1")
        saida = self._rodar("--campo", "auditoria.Norma.template_xlsx_base64")
        self.assertIn("1 linha(s) com conteúdo inline", saida)
        self.assertIn("Simulação", saida)
        self.assertEqual(crua(n.pk), B64)
        self.assertEqual(self.fake.objetos, {})

    def test_apply_move_confere_e_e_repetivel(self):
        n = self._legado("N1")
        self._rodar("--apply")
        ref = crua(n.pk)
        self.assertTrue(ref.startswith(MARCADOR))
        self.assertEqual(len(self.fake.objetos), 1)
        with override_settings(DEFAULT_FILE_STORAGE="shared.supabase_storage.SupabaseStorage"):
            self.assertEqual(Norma.objects.get(pk=n.pk).template_xlsx_base64, B64)  # leitura transparente

        saida = self._rodar("--apply")  # 2ª vez: nada a fazer
        self.assertIn("0 linha(s)", saida)
        self.assertEqual(crua(n.pk), ref)
        self.assertEqual(len(self.fake.objetos), 1)

    def test_falha_deixa_a_linha_intacta_e_sai_com_erro(self):
        n = self._legado("N1")
        with mock.patch.object(ss, "_http", return_value=(500, {}, b"erro")):
            with self.assertRaises(CommandError):
                self._rodar("--apply")
        self.assertEqual(crua(n.pk), B64)

    def test_campo_invalido_e_sem_credenciais(self):
        with self.assertRaises(CommandError):
            self._rodar("--campo", "x.Y.z")
        with mock.patch.dict(os.environ, {"SUPABASE_SERVICE_ROLE_KEY": ""}):
            with self.assertRaises(CommandError):
                self._rodar("--apply")
