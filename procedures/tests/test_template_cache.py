import base64
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from procedures import template_cache
from procedures.models import TemplateDocumentoTreinamento


class TemplateCacheTests(TestCase):
    def setUp(self):
        template_cache.limpar_local()
        self.addCleanup(template_cache.limpar_local)
        self.conteudo = base64.b64encode(b"conteudo-do-template" * 100).decode()
        self.t = TemplateDocumentoTreinamento.objects.create(
            funcao="CONTROLE_TREINAMENTO", codigo="FOR.092", nome="Controle", tipo_arquivo="xlsx",
            arquivo_base64=self.conteudo,
        )

    def _carregar(self):
        return TemplateDocumentoTreinamento.objects.defer("arquivo_base64").get(pk=self.t.pk)

    def test_primeira_leitura_vai_ao_banco_e_a_segunda_nao(self):
        self.assertEqual(template_cache.conteudo_base64(self._carregar()), self.conteudo)
        t = self._carregar()
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(template_cache.conteudo_base64(t), self.conteudo)
        self.assertEqual(len(ctx), 0)

    def test_consulta_adiada_nao_traz_o_arquivo(self):
        with CaptureQueriesContext(connection) as ctx:
            self._carregar()
        self.assertNotIn("arquivo_base64", ctx.captured_queries[0]["sql"].split(" FROM ")[0])

    def test_salvar_troca_a_chave_e_devolve_o_conteudo_novo(self):
        template_cache.conteudo_base64(self._carregar())
        novo = base64.b64encode(b"outro-conteudo").decode()
        t = self._carregar()
        t.arquivo_base64 = novo
        t.save()
        self.assertEqual(template_cache.conteudo_base64(self._carregar()), novo)

    def test_conteudo_ja_carregado_ou_atribuido_tem_prioridade(self):
        t = TemplateDocumentoTreinamento.objects.get(pk=self.t.pk)
        t.arquivo_base64 = "atribuido"
        self.assertEqual(template_cache.conteudo_base64(t), "atribuido")

    def test_tempo_zero_desliga(self):
        with mock.patch.dict("os.environ", {"TREINAMENTO_TEMPLATE_CACHE_SEGUNDOS": "0"}):
            template_cache.conteudo_base64(self._carregar())
            t = self._carregar()
            with CaptureQueriesContext(connection) as ctx:
                template_cache.conteudo_base64(t)
        self.assertEqual(len(ctx), 1)

    def test_none_devolve_vazio(self):
        self.assertEqual(template_cache.conteudo_base64(None), "")
