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


def _pdf_imagem_flate(img, colorspace_fn, bpc=8, dados=None):
    """PDF de uma página com uma imagem Flate crua e o espaço de cor montado por ``colorspace_fn(writer)``."""
    import zlib

    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject,
                               StreamObject)

    wr = PdfWriter()
    pagina = wr.add_blank_page(595, 842)
    st = StreamObject()
    st._data = zlib.compress(dados if dados is not None else img.tobytes())
    st.update({
        NameObject("/Filter"): NameObject("/FlateDecode"), NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(img.width),
        NameObject("/Height"): NumberObject(img.height), NameObject("/BitsPerComponent"): NumberObject(bpc),
        NameObject("/ColorSpace"): colorspace_fn(wr),
    })
    conteudo = DecodedStreamObject()
    conteudo.set_data(b"q 595 0 0 842 0 0 cm /Im0 Do Q")
    pagina[NameObject("/Contents")] = wr._add_object(conteudo)
    pagina[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): wr._add_object(st)})})
    saida = BytesIO()
    wr.write(saida)
    return saida.getvalue()


def _foto_suave(tamanho):
    """Imagem colorida e suave (como uma foto): comprime muito bem em JPEG, mas é grande em Flate."""
    w, h = tamanho
    canais = [Image.effect_noise((w // 16, h // 16), 70 + 30 * i).resize((w, h), Image.BICUBIC) for i in range(3)]
    return Image.merge("RGB", canais)


class TiposDeImagemNoPdfTests(TestCase):
    """Espaços de cor que antes eram ignorados (PDF voltava idêntico)."""

    def _comprimir(self, pdf):
        from pypdf import PdfReader

        from shared.utils.pdf_compress import comprimir_pdf

        novo = comprimir_pdf(pdf, dpi_max=150, qualidade=60)
        PdfReader(BytesIO(novo)).pages[0]  # continua sendo um PDF legível
        return novo

    def test_icc_based_e_comprimido(self):
        from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject, NumberObject

        def cs(wr):
            icc = DecodedStreamObject()
            icc.set_data(b"\0" * 128)
            icc[NameObject("/N")] = NumberObject(3)
            return ArrayObject([NameObject("/ICCBased"), wr._add_object(icc)])

        pdf = _pdf_imagem_flate(_foto_suave((1700, 2200)), cs)
        self.assertLess(len(self._comprimir(pdf)), len(pdf) * 0.3)

    def test_indexed_8_e_4_bits_sao_comprimidos(self):
        from pypdf.generic import ArrayObject, ByteStringObject, NameObject, NumberObject

        def cs_indexed(n):
            return lambda wr: None

        foto = _foto_suave((1700, 2200))
        for cores, bpc in ((256, 8), (16, 4)):
            pal = foto.quantize(cores, dither=Image.NONE)
            if bpc == 8:
                dados = pal.tobytes()
            else:
                px, w = pal.tobytes(), pal.width
                dados = b"".join(
                    bytes(((px[y * w + x] << 4) | (px[y * w + x + 1] if x + 1 < w else 0)) for x in range(0, w, 2))
                    for y in range(pal.height))
            paleta = bytes(pal.getpalette()[:cores * 3])
            pdf = _pdf_imagem_flate(pal, lambda wr: ArrayObject([
                NameObject("/Indexed"), NameObject("/DeviceRGB"), NumberObject(cores - 1), ByteStringObject(paleta)]),
                bpc=bpc, dados=dados)
            self.assertLess(len(self._comprimir(pdf)), len(pdf) * 0.6, f"{cores} cores")

    def test_scan_cinza_salvo_como_rgb_vira_um_canal(self):
        from pypdf import PdfReader
        from pypdf.generic import NameObject

        cinza = _foto_suave((1200, 1600)).convert("L")
        pdf = _pdf_imagem_flate(cinza.convert("RGB"), lambda wr: NameObject("/DeviceRGB"))
        novo = self._comprimir(pdf)
        obj = next(iter(PdfReader(BytesIO(novo)).pages[0]["/Resources"]["/XObject"].values())).get_object()
        self.assertEqual(obj["/ColorSpace"], "/DeviceGray")

    def test_imagem_colorida_continua_rgb(self):
        from pypdf import PdfReader
        from pypdf.generic import NameObject

        pdf = _pdf_imagem_flate(_foto_suave((1200, 1600)), lambda wr: NameObject("/DeviceRGB"))
        novo = self._comprimir(pdf)
        obj = next(iter(PdfReader(BytesIO(novo)).pages[0]["/Resources"]["/XObject"].values())).get_object()
        self.assertEqual(obj["/ColorSpace"], "/DeviceRGB")


@override_settings(COMPRESSOR_MAX_PDF_MB=4, PERMISSIONS_ENFORCEMENT="off")
class TamanhoAlvoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("bia", password="x", is_superuser=True, is_staff=True)

    def _enviar(self, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.user)
        arq = SimpleUploadedFile("a.pdf", self.pdf, content_type="application/pdf")
        return self.client.post(reverse("compressor:api_pdf"), {"arquivo": arq, **extra})

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pdf = _pdf_com_foto((1500, 1500))

    def test_sem_alvo_usa_so_o_nivel_escolhido(self):
        r = self._enviar(nivel="leve")
        self.assertEqual(r["X-Nivel-Usado"], "leve")

    def test_com_alvo_endurece_o_nivel_ate_caber(self):
        leve = len(self._enviar(nivel="leve").content)
        alvo_mb = leve * 0.4 / 1024 / 1024  # exige bem menos do que o nível leve consegue
        r = self._enviar(nivel="leve", alvo_mb=str(alvo_mb))
        self.assertNotEqual(r["X-Nivel-Usado"], "leve")
        self.assertLess(len(r.content), leve)

    def test_alvo_impossivel_devolve_o_melhor_possivel(self):
        r = self._enviar(nivel="leve", alvo_mb="0.001")
        self.assertEqual(r["X-Nivel-Usado"], "maximo")
        self.assertEqual(r.status_code, 200)

    def test_alvo_invalido_e_ignorado(self):
        self.assertEqual(self._enviar(nivel="forte", alvo_mb="abc").status_code, 200)
