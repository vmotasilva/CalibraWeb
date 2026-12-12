import io
import os
from io import StringIO
from unittest import mock

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from metrologia.models import ArquivoPadrao
from shared.models import ArquivoBinario
from shared.storage import DatabaseStorage

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    from PyPDF2 import PdfReader


def pdf_pesado(paginas=2, px=1100):
    """PDF 'escaneado': imagens de ruído em alta resolução desenhadas pequenas (compressível por redução de dpi)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842))
    for _ in range(paginas):
        img = Image.frombytes("RGB", (px, px), os.urandom(px * px * 3))
        c.drawImage(ImageReader(img), 40, 400, width=300, height=300)
        c.drawString(40, 380, "Certificado de calibracao")
        c.showPage()
    c.save()
    return buf.getvalue()


def pdf_leve():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(40, 700, "so texto")
    c.save()
    return buf.getvalue()


def paginas(dados):
    return len(PdfReader(io.BytesIO(dados)).pages)


class _Base(TestCase):
    def setUp(self):
        campo = ArquivoPadrao._meta.get_field("arquivo")
        original = campo.storage
        campo.storage = DatabaseStorage()
        self.addCleanup(setattr, campo, "storage", original)
        self.storage = campo.storage

    def _registro(self, nome, dados, codigo="P1"):
        """Registro apontando para um PDF JÁ gravado (sem passar pela compressão do upload)."""
        self.storage.save(nome, ContentFile(dados))
        return ArquivoPadrao.objects.create(nome=codigo, arquivo=nome)

    def _rodar(self, *args):
        out, err = StringIO(), StringIO()
        call_command("comprimir_certificados", *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def _bytes(self, nome):
        return self.storage.open(nome).read()


class ComprimirCertificadosTests(_Base):
    def setUp(self):
        super().setUp()
        self.dados = pdf_pesado()
        self.reg = self._registro("padroes/original.pdf", self.dados)

    def test_simulacao_nao_altera_nada(self):
        saida, _ = self._rodar()
        self.assertIn("simulação", saida)
        self.reg.refresh_from_db()
        self.assertEqual(self.reg.arquivo.name, "padroes/original.pdf")
        self.assertEqual(self._bytes("padroes/original.pdf"), self.dados)

    def test_aplicar_grava_menor_confere_troca_ponteiro_e_apaga_o_antigo(self):
        saida, err = self._rodar("--aplicar")
        self.assertIn("APLICADO", saida)
        self.assertEqual(err, "")
        self.reg.refresh_from_db()
        novo_nome = self.reg.arquivo.name
        self.assertNotEqual(novo_nome, "padroes/original.pdf")
        novo = self._bytes(novo_nome)
        self.assertLess(len(novo), len(self.dados) * 0.5)
        self.assertEqual(paginas(novo), paginas(self.dados))
        self.assertFalse(self.storage.exists("padroes/original.pdf"))
        self.assertEqual(ArquivoBinario.objects.count(), 1)

    def test_falha_ao_gravar_mantem_o_original(self):
        with mock.patch.object(DatabaseStorage, "save", side_effect=OSError("disco cheio")):
            _, err = self._rodar("--aplicar")
        self.assertIn("original mantido", err)
        self.reg.refresh_from_db()
        self.assertEqual(self.reg.arquivo.name, "padroes/original.pdf")
        self.assertEqual(self._bytes("padroes/original.pdf"), self.dados)

    def test_tamanho_gravado_divergente_desfaz_e_mantem_o_original(self):
        with mock.patch.object(DatabaseStorage, "size", return_value=1):
            _, err = self._rodar("--aplicar")
        self.assertIn("original mantido", err)
        self.reg.refresh_from_db()
        self.assertEqual(self.reg.arquivo.name, "padroes/original.pdf")
        self.assertEqual(ArquivoBinario.objects.count(), 1)  # a cópia nova foi desfeita

    def test_pdf_que_nao_fica_menor_nao_e_tocado(self):
        leve = self._registro("padroes/leve.pdf", pdf_leve(), codigo="P2")
        self._rodar("--aplicar")
        leve.refresh_from_db()
        self.assertEqual(leve.arquivo.name, "padroes/leve.pdf")

    def test_arquivo_compartilhado_so_e_apagado_quando_ninguem_mais_usa(self):
        outro = ArquivoPadrao.objects.create(nome="P3", arquivo="padroes/original.pdf")  # mesmo arquivo
        self._rodar("--aplicar")
        self.reg.refresh_from_db()
        outro.refresh_from_db()
        self.assertNotEqual(self.reg.arquivo.name, "padroes/original.pdf")
        self.assertNotEqual(outro.arquivo.name, "padroes/original.pdf")
        self.assertFalse(self.storage.exists("padroes/original.pdf"))  # só some depois do último
        self.assertTrue(self.storage.exists(self.reg.arquivo.name))
        self.assertTrue(self.storage.exists(outro.arquivo.name))

    def test_limite(self):
        self._registro("padroes/outro.pdf", self.dados, codigo="P4")
        self._rodar("--aplicar", "--limite", "1")
        trocados = [r for r in ArquivoPadrao.objects.all() if r.arquivo.name not in ("padroes/original.pdf", "padroes/outro.pdf")]
        self.assertEqual(len(trocados), 1)


class UploadComprimidoTests(_Base):
    def test_upload_novo_ja_sai_comprimido_e_substituir_apaga_o_antigo(self):
        dados = pdf_pesado()
        reg = ArquivoPadrao(nome="P1")
        reg.arquivo.save("novo.pdf", ContentFile(dados), save=True)
        gravado = self._bytes(reg.arquivo.name)
        self.assertLess(len(gravado), len(dados) * 0.5)
        antigo = reg.arquivo.name
        with self.captureOnCommitCallbacks(execute=True):
            reg.arquivo.save("segundo.pdf", ContentFile(pdf_pesado()), save=True)
        self.assertFalse(self.storage.exists(antigo))  # limpeza de órfãos do PR #117
        self.assertEqual(ArquivoBinario.objects.count(), 1)
