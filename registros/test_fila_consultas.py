from datetime import date

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from registros import importacao_formularios as imp
from registros.models import ImportacaoRegistro, RegistroQualidade as R
from registros.test_formularios import ACAO, PREENCHIDO, Base, for071


class FilaImportacaoConsultasTests(Base):
    """A fila de prévias não pode fazer consultas por arquivo pendente."""

    def _pendentes(self, quantos, inicio=1):
        for i in range(inicio, inicio + quantos):
            numero = f"RNC-TEC-{i:03d}/2026"
            R.objects.create(numero=numero, tipo="RNC", unidade=self.unidade, descricao=f"Registro {i}",
                             data_abertura=date(2026, 2, 1), origem="Processo")
            dados = for071({**PREENCHIDO, "C5": numero}, [ACAO])
            imp.criar_previa(dados, f"RNC-TEC-{i:03d}-2026.xlsx", self.user)

    def _consultas(self):
        self.client.force_login(self.user)
        url = reverse("registros:formularios")
        self.client.get(url)  # aquece caches
        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return len(ctx.captured_queries)

    def test_consultas_nao_crescem_com_o_numero_de_arquivos(self):
        self._pendentes(2)
        poucas = self._consultas()
        self._pendentes(10, inicio=3)
        muitas = self._consultas()
        self.assertEqual(poucas, muitas)

    def test_resultado_da_fila_igual_ao_calculo_individual(self):
        self._pendentes(3)
        for item in ImportacaoRegistro.objects.all():
            numero = imp.numero_sugerido(item.dados)
            sozinho = imp.comparar(item.dados, numero)
            em_lote = imp.comparar(item.dados, numero, imp.carregar_contexto([item]))
            self.assertEqual(sozinho, em_lote)
