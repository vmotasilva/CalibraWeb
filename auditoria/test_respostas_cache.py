from datetime import date
from unittest import mock

from django.test import TestCase

from auditoria import respostas_cache
from auditoria.models import ModeloAuditoria, PerguntaAuditoria, RegistroAuditoria, RespostaAuditoria


class _CacheFake:
    class client:
        get_client = staticmethod(lambda *a, **k: None)

    def __init__(self):
        self.dados = {}

    def get(self, chave, default=None):
        return self.dados.get(chave, default)

    def set(self, chave, valor, timeout=None):
        self.dados[chave] = valor


class RespostasCacheTests(TestCase):
    def setUp(self):
        self.cache = _CacheFake()
        patcher = mock.patch("auditoria.respostas_cache.cache", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.modelo = ModeloAuditoria.objects.create(nome="M", objeto_auditoria="5S", periodicidade="DIARIA")
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="P", ordem=1, tipo_resposta="SIM_NAO", ativo=True
        )
        self.registro = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="A", data_auditoria=date(2026, 12, 1),
            periodo_inicio=date(2026, 12, 1), periodo_fim=date(2026, 12, 1),
        )
        self.resposta = RespostaAuditoria.objects.create(registro=self.registro, pergunta=self.pergunta, valor="Sim")

    def _qs(self):
        return (
            RespostaAuditoria.objects.filter(pergunta=self.pergunta)
            .select_related("registro")
            .only("id", "pergunta_id", "valor", "registro_id", "registro__data_auditoria")
            .order_by("registro__data_auditoria", "id")
        )

    def _obter(self):
        return [(r.pergunta_id, r.valor, r.registro.data_auditoria) for r in respostas_cache.obter(self._qs())]

    def test_segunda_leitura_nao_vai_ao_banco(self):
        esperado = [(self.pergunta.id, "Sim", date(2026, 12, 1))]
        self.assertEqual(self._obter(), esperado)
        with self.assertNumQueries(0):
            self.assertEqual(self._obter(), esperado)

    def test_gravar_resposta_invalida(self):
        respostas_cache.conectar_invalidacao()
        self._obter()
        self.resposta.valor = "Não"
        self.resposta.save()
        self.assertEqual(self._obter(), [(self.pergunta.id, "Não", date(2026, 12, 1))])

    def test_excluir_registro_invalida(self):
        respostas_cache.conectar_invalidacao()
        self._obter()
        self.registro.delete()
        self.assertEqual(self._obter(), [])

    def test_tempo_zero_desliga(self):
        with mock.patch.dict("os.environ", {"AUDITORIA_RESPOSTAS_CACHE_SEGUNDOS": "0"}):
            self._obter()
            with self.assertNumQueries(1):
                self._obter()
        self.assertFalse([k for k in self.cache.dados if k.startswith("aud:resp:") and k != respostas_cache._VERSAO])

    def test_sem_cache_compartilhado_le_do_banco(self):
        with mock.patch("auditoria.respostas_cache.cache", object()):
            with self.assertNumQueries(1):
                self.assertEqual(len(respostas_cache.obter(self._qs())), 1)
