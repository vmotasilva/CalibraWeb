from datetime import timedelta
from io import StringIO

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from fornecedores.models import DocumentoFornecedor, Fornecedor
from shared.models import ArquivoBinario
from shared.storage import DatabaseStorage


class _BaseStorageNoBanco(TestCase):
    """Faz o campo ``DocumentoFornecedor.arquivo`` usar o storage de banco, como na Vercel."""

    def setUp(self):
        campo = DocumentoFornecedor._meta.get_field("arquivo")
        original = campo.storage
        campo.storage = DatabaseStorage()
        self.addCleanup(setattr, campo, "storage", original)
        self.fornecedor = Fornecedor.objects.create(empresa="ACME")

    def _doc(self, nome, conteudo=b"x"):
        d = DocumentoFornecedor(fornecedor=self.fornecedor)
        d.arquivo.save(nome, ContentFile(conteudo), save=True)
        return d

    def _nomes(self):
        return set(ArquivoBinario.objects.values_list("nome", flat=True))


class LimpezaAoSalvarEExcluirTests(_BaseStorageNoBanco):
    def test_substituir_arquivo_apaga_o_antigo(self):
        d = self._doc("a.pdf", b"AAA")
        antigo = d.arquivo.name
        with self.captureOnCommitCallbacks(execute=True):
            d.arquivo.save("b.pdf", ContentFile(b"BBB"), save=True)
        nomes = self._nomes()
        self.assertNotIn(antigo, nomes)
        self.assertIn(d.arquivo.name, nomes)
        self.assertEqual(len(nomes), 1)

    def test_salvar_sem_trocar_arquivo_nao_apaga_nada(self):
        d = self._doc("a.pdf")
        with self.captureOnCommitCallbacks(execute=True):
            d.observacao = "ajuste"
            d.save()
        self.assertEqual(self._nomes(), {d.arquivo.name})

    def test_excluir_registro_apaga_o_arquivo(self):
        d = self._doc("a.pdf")
        with self.captureOnCommitCallbacks(execute=True):
            d.delete()
        self.assertEqual(self._nomes(), set())

    def test_excluir_em_cascata_apaga_arquivos(self):
        self._doc("a.pdf"); self._doc("b.pdf")
        with self.captureOnCommitCallbacks(execute=True):
            self.fornecedor.delete()
        self.assertEqual(self._nomes(), set())

    def test_arquivo_compartilhado_so_e_apagado_quando_ninguem_usa(self):
        d1 = self._doc("a.pdf")
        d2 = DocumentoFornecedor.objects.create(fornecedor=self.fornecedor, arquivo=d1.arquivo.name)
        with self.captureOnCommitCallbacks(execute=True):
            d1.delete()
        self.assertEqual(self._nomes(), {d2.arquivo.name})
        with self.captureOnCommitCallbacks(execute=True):
            d2.delete()
        self.assertEqual(self._nomes(), set())

    def test_rollback_nao_apaga_arquivo(self):
        d = self._doc("a.pdf")
        # sem executar o on_commit (simula transação revertida): o arquivo permanece
        with self.captureOnCommitCallbacks(execute=False):
            d.delete()
        self.assertEqual(len(self._nomes()), 1)


class ComandoLimparOrfaosTests(_BaseStorageNoBanco):
    def _orfao(self, nome, horas):
        a = ArquivoBinario.objects.create(nome=nome, conteudo=b"z" * 100, tamanho=100)
        ArquivoBinario.objects.filter(pk=a.pk).update(criado_em=timezone.now() - timedelta(hours=horas))

    def _rodar(self, *args):
        out = StringIO()
        call_command("limpar_arquivos_orfaos", *args, stdout=out)
        return out.getvalue()

    def test_simulacao_nao_apaga_e_apply_apaga_so_orfaos_antigos(self):
        em_uso = self._doc("ok.pdf").arquivo.name
        self._orfao("velho/orfao.pdf", horas=72)
        self._orfao("novo/recente.pdf", horas=1)

        saida = self._rodar()
        self.assertIn("órfãos: 1", saida)
        self.assertIn("recentes ignorados: 1", saida)
        self.assertIn("Simulação", saida)
        self.assertEqual(len(self._nomes()), 3)

        self._rodar("--apply")
        self.assertEqual(self._nomes(), {em_uso, "novo/recente.pdf"})

    def test_apply_recusa_quando_nada_e_referenciado(self):
        self._orfao("velho/orfao.pdf", horas=72)
        with self.assertRaises(CommandError):
            self._rodar("--apply")
        self.assertEqual(len(self._nomes()), 1)
        self._rodar("--apply", "--forcar")
        self.assertEqual(self._nomes(), set())
