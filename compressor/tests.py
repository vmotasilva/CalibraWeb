import os
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

User = get_user_model()


def _pdf_com_foto(tamanho=(1500, 1500)):
    """PDF de uma página com uma foto grande (ruído) em JPEG de alta qualidade."""
    foto = Image.frombytes("RGB", tamanho, os.urandom(tamanho[0] * tamanho[1] * 3))
    jpg = BytesIO()
    foto.save(jpg, "JPEG", quality=95)
    jpg.seek(0)
    saida = BytesIO()
    c = canvas.Canvas(saida, pagesize=(595, 842))
    c.drawImage(ImageReader(jpg), 0, 0, width=595, height=842)
    c.save()
    return saida.getvalue()


@override_settings(COMPRESSOR_MAX_PDF_MB=4, PERMISSIONS_ENFORCEMENT="off")
class CompressorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)

    def setUp(self):
        self.client.force_login(self.user)

    def _enviar(self, conteudo, nome="certificado.pdf", **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile
        arq = SimpleUploadedFile(nome, conteudo, content_type="application/pdf")
        return self.client.post(reverse("compressor:api_pdf"), {"arquivo": arq, **extra})

    def test_pagina_exige_login(self):
        self.client.logout()
        r = self.client.get(reverse("compressor:pagina"))
        self.assertEqual(r.status_code, 302)

    def test_pagina_abre(self):
        r = self.client.get(reverse("compressor:pagina"))
        self.assertContains(r, "Compressor de PDF e imagens")

    def test_comprime_pdf_e_devolve_menor(self):
        original = _pdf_com_foto()
        self.assertGreater(len(original), 2.6 * 1024 * 1024)  # acima do limite padrão do Django para memória
        r = self._enviar(original, nivel="forte")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("certificado_comprimido.pdf", r["Content-Disposition"])
        self.assertEqual(int(r["X-Tamanho-Original"]), len(original))
        self.assertEqual(int(r["X-Tamanho-Final"]), len(r.content))
        self.assertLess(len(r.content), len(original))
        self.assertTrue(r.content.startswith(b"%PDF-"))

    def test_pdf_pequeno_volta_igual(self):
        c = BytesIO()
        pdf = canvas.Canvas(c)
        pdf.drawString(10, 10, "oi")
        pdf.save()
        r = self._enviar(c.getvalue())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, c.getvalue())

    def test_rejeita_arquivo_que_nao_e_pdf(self):
        r = self._enviar(b"nao sou pdf" * 100)
        self.assertEqual(r.status_code, 400)

    def test_rejeita_acima_do_limite(self):
        with override_settings(COMPRESSOR_MAX_PDF_MB=0.001):
            r = self._enviar(b"%PDF-" + b"0" * 5000)
            self.assertEqual(r.status_code, 413)
            r = self._enviar(b"%PDF-" + b"0" * 200000)  # recusado já pelo tamanho do corpo
            self.assertEqual(r.status_code, 413)

    def test_sem_arquivo_e_metodo_get(self):
        self.assertEqual(self.client.post(reverse("compressor:api_pdf")).status_code, 400)
        self.assertEqual(self.client.get(reverse("compressor:api_pdf")).status_code, 405)

    def test_api_exige_login_e_csrf(self):
        self.client.logout()
        self.assertEqual(self._enviar(b"%PDF-1").status_code, 302)
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        r = c.post(reverse("compressor:api_pdf"), {})
        self.assertEqual(r.status_code, 403)

    def test_nome_do_arquivo_e_sanitizado(self):
        r = self._enviar(_pdf_com_foto((900, 900)), nome='Relatório "final"/..\\x.PDF')
        self.assertEqual(r.status_code, 200)
        self.assertRegex(r["Content-Disposition"], r'filename="[A-Za-z0-9._-]+_comprimido\.pdf"')
