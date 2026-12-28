import io
import zipfile
from unittest.mock import patch

from django.urls import reverse

from registros import relatorios as lote
from registros.models import RegistroQualidade as R
from registros.test_formularios import ACAO, PREENCHIDO, Base, for071, for134


class RelatoriosTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.template("FOR071", for071({}))
        self.reg = self.importar(for071(PREENCHIDO, [ACAO]))
        self.outro = R.objects.create(numero="A3-TEC-001/2026", tipo="A3", unidade=self.unidade, descricao="sem template")

    def baixar(self, ids, **kw):
        return self.client.post(reverse("registros:gerar_lote"),
                                {"registro": ids, **kw})

    def test_tela_mostra_templates_e_filtra_por_tipo_e_responsavel(self):
        url = reverse("registros:relatorios")
        resposta = self.client.get(url)
        self.assertContains(resposta, "Falta enviar")
        self.assertContains(resposta, self.outro.numero)
        for filtro in ({"tipo": "RNC"}, {"responsavel": "Maria Souza"}):
            resposta = self.client.get(url, filtro)
            self.assertContains(resposta, self.reg.numero)
            self.assertNotContains(resposta, self.outro.numero)

    def test_zip_traz_so_o_formulario_do_tipo_e_avisa_o_que_faltou(self):
        self.template("FOR134", for134(""))
        resposta = self.baixar([self.reg.pk, self.outro.pk])
        self.assertEqual(resposta["Content-Type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(resposta.content)) as zf:
            self.assertEqual(sorted(zf.namelist()), ["FOR071 - RNC-TEC-001-2026.xlsx", "avisos.txt"])
            self.assertIn("A3-TEC-001/2026: falta enviar o template FOR114", zf.read("avisos.txt").decode())
        detalhe = self.client.get(reverse("registros:detalhe", args=[self.reg.pk]))
        self.assertNotContains(detalhe, "Gerar plano de ação (FOR.134)")

    def test_plano_de_acao_puro_sai_no_for134(self):
        self.template("FOR134", for134(""))
        pa = R.objects.create(numero="PA-TEC-001/2026", tipo="PLANO_ACAO", unidade=self.unidade, descricao="plano")
        with zipfile.ZipFile(io.BytesIO(self.baixar([pa.pk]).content)) as zf:
            self.assertEqual(zf.namelist(), ["FOR134 - PA-TEC-001-2026.xlsx"])
        detalhe = self.client.get(reverse("registros:detalhe", args=[pa.pk]))
        self.assertContains(detalhe, "Gerar plano de ação (FOR.134)")

    def test_sem_nada_a_gerar_ou_lote_grande_demais_volta_para_a_tela(self):
        destino = reverse("registros:relatorios") + "?tipo=A3"
        self.assertRedirects(self.baixar([self.outro.pk], filtros="tipo=A3"), destino, fetch_redirect_response=False)
        with patch.object(lote, "LIMITE_BYTES", 10):
            self.assertRedirects(self.baixar([self.reg.pk], filtros="tipo=A3"), destino, fetch_redirect_response=False)
        with patch.object(lote, "LIMITE_REGISTROS", 1):
            self.assertEqual(self.baixar([self.reg.pk, self.outro.pk]).status_code, 302)
