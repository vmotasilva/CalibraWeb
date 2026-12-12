"""A norma buscada por ForeignKey não deve trazer os templates DOCX/XLSX (base64) do banco."""
import base64
from datetime import date

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .models import AuditoriaIso, ItemNorma, ModeloAuditoriaIso, Norma

PESADOS = {"template_docx_base64", "template_xlsx_base64"}
B64 = base64.b64encode(b"PK\x03\x04" + b"x" * 5000).decode()


class NormaPorForeignKeyTests(TestCase):
    def setUp(self):
        self.norma = Norma.objects.create(
            codigo="ISO 13485:2016", descricao="desc", template_docx_base64=B64, template_xlsx_base64=B64[::-1],
        )
        self.aud = AuditoriaIso.objects.create(
            norma=self.norma, unidade="A", data_inicio=date(2026, 1, 1), data_fim=date(2026, 1, 2),
        )

    def test_norma_via_fk_nao_traz_os_templates(self):
        aud = AuditoriaIso.objects.get(pk=self.aud.pk)
        with CaptureQueriesContext(connection) as q:
            codigo = aud.norma.codigo  # 1 consulta para a norma
            aud.norma.descricao
        self.assertEqual(codigo, "ISO 13485:2016")
        self.assertEqual(len(q), 1)
        self.assertEqual(PESADOS, PESADOS & aud.norma.get_deferred_fields())
        self.assertNotIn("template_xlsx_base64", q.captured_queries[0]["sql"].split("FROM")[0])

    def test_outras_fks_para_norma_tambem_nao_trazem(self):
        item = ItemNorma.objects.create(norma=self.norma, referencia="4.1", titulo="Geral")
        modelo = ModeloAuditoriaIso.objects.create(norma=self.norma, titulo="M")
        self.assertEqual(PESADOS, PESADOS & ItemNorma.objects.get(pk=item.pk).norma.get_deferred_fields())
        self.assertEqual(PESADOS, PESADOS & ModeloAuditoriaIso.objects.get(pk=modelo.pk).norma.get_deferred_fields())

    def test_quem_precisa_do_template_le_normalmente_com_uma_consulta_extra(self):
        norma = AuditoriaIso.objects.get(pk=self.aud.pk).norma
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(norma.template_docx_base64, B64)
            self.assertEqual(norma.template_xlsx_base64, B64[::-1])
        self.assertLessEqual(len(q), 2)  # uma por campo adiado, só no primeiro acesso
        self.assertEqual(getattr(norma, "template_xlsx_base64", None), B64[::-1])

    def test_manager_padrao_continua_trazendo_tudo(self):
        norma = Norma.objects.get(pk=self.norma.pk)
        self.assertEqual(norma.get_deferred_fields(), set())
        self.assertEqual(norma.template_docx_base64, B64)

    def test_salvar_norma_obtida_por_fk_nao_apaga_os_templates(self):
        norma = AuditoriaIso.objects.get(pk=self.aud.pk).norma
        norma.descricao = "nova descrição"
        norma.save()
        recarregada = Norma.objects.get(pk=self.norma.pk)
        self.assertEqual(recarregada.descricao, "nova descrição")
        self.assertEqual(recarregada.template_docx_base64, B64)
        self.assertEqual(recarregada.template_xlsx_base64, B64[::-1])

    def test_select_related_e_prefetch_respeitam_o_base_manager(self):
        with CaptureQueriesContext(connection) as q:
            auds = list(AuditoriaIso.objects.prefetch_related("norma"))
            [a.norma.codigo for a in auds]
        self.assertEqual(len(q), 2)
        self.assertEqual(PESADOS, PESADOS & auds[0].norma.get_deferred_fields())
