import json
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from fornecedores.models import Fornecedor
from metrologia.models import (
    AtendimentoSolicitacao, CotacaoFornecedor, Instrumento, ItemCotacao,
    ItemSolicitacaoCotacao, SolicitacaoCotacao,
)


class PlanejamentoAtendimentosTests(TestCase):
    """Planejamento: campos únicos por agrupamento, desconsiderar com justificativa e ocorrência."""

    def setUp(self):
        self.user = User.objects.create_superuser("adm_m", "m@example.com", "x")
        self.client.force_login(self.user)
        self.fornecedor = Fornecedor.objects.create(empresa="Trescal", nome_fantasia="Trescal", endereco="x", uf="SP")
        self.sol = SolicitacaoCotacao.objects.create(solicitante=self.user) if "solicitante" in {
            f.name for f in SolicitacaoCotacao._meta.get_fields()} else SolicitacaoCotacao.objects.create()
        self.cot = CotacaoFornecedor.objects.create(solicitacao=self.sol, fornecedor=self.fornecedor, numero="COT-T-0001")
        self.atends = {}
        for tag, local in (("RC-01", "NO_LOCAL"), ("RC-02", "NO_LOCAL"), ("ES-01", "NO_LABORATORIO")):
            inst = Instrumento.objects.create(tag=tag, descricao=tag)
            item = ItemSolicitacaoCotacao.objects.create(solicitacao=self.sol, instrumento=inst)
            ic = ItemCotacao.objects.create(
                cotacao_fornecedor=self.cot, item_solicitacao=item, instrumento=inst,
                pode_atender=True, local_atendimento=local, valor_unitario=10,
            )
            self.atends[tag] = AtendimentoSolicitacao.objects.create(
                solicitacao=self.sol, item_solicitacao=item, item_cotacao=ic,
                data_prevista_atendimento=date(2026, 11, 17),
            )

    def _salvar(self, tipo, tags, grupo):
        return self.client.post(
            reverse("metrologia:atendimento_atualizar_dados"),
            data=json.dumps({"tipo": tipo, "cotacao_id": self.cot.id,
                             "atendimentos": [self.atends[t].id for t in tags], "grupo": grupo}),
            content_type="application/json",
        )

    def test_pagina_renderiza_com_campos_unicos_por_agrupamento(self):
        r = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertEqual(html.count('data-grupo-campo="data_realizada"'), 1)   # 1 data para todos os itens
        self.assertEqual(html.count('data-grupo-campo="tecnico_telefone"'), 1)
        self.assertIn('placeholder="(00) 0 0000-0000"', html)               # máscara do telefone
        self.assertIn("mascararTelefone", html)
        self.assertEqual(html.count('data-grupo-campo="data_envio"'), 1)
        self.assertEqual(html.count('data-grupo-campo="data_retorno_previsto"'), 1)
        self.assertEqual(html.count("Desconsiderar</label>"), 3)               # flag em todos
        self.assertEqual(html.count("abrirOcorrenciaAtendimento("), 3 + 1)     # botão em todos (+ definição JS)

    def test_salva_grupo_no_local_em_todos_os_itens(self):
        r = self._salvar("NO_LOCAL", ["RC-01", "RC-02"], {
            "data_realizada": "2026-11-17", "tecnico": "Maria", "tecnico_telefone": "(11) 99999-0000"})
        self.assertEqual(r.json()["atualizados"], 2)
        for tag in ("RC-01", "RC-02"):
            a = AtendimentoSolicitacao.objects.get(pk=self.atends[tag].pk)
            self.assertEqual((a.data_realizada, a.tecnico_responsavel, a.tecnico_telefone),
                             (date(2026, 11, 17), "Maria", "(11) 99999-0000"))

    def test_salva_grupo_laboratorio_e_rejeita_data_invalida(self):
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_envio": "2026-11-18", "data_retorno_previsto": "2026-12-01"})
        a = AtendimentoSolicitacao.objects.get(pk=self.atends["ES-01"].pk)
        self.assertEqual((a.data_envio, a.data_retorno_previsto), (date(2026, 11, 18), date(2026, 12, 1)))
        r = self._salvar("NO_LABORATORIO", ["ES-01"], {"data_envio": "18/11/2026"})
        self.assertEqual(r.status_code, 400)

    def test_desconsiderar_exige_justificativa_e_sai_do_andamento(self):
        url = reverse("metrologia:atendimento_desconsiderar", args=[self.atends["RC-02"].id])
        self.client.post(url, {"desconsiderado": "1", "justificativa": "  "})
        self.assertFalse(AtendimentoSolicitacao.objects.get(pk=self.atends["RC-02"].pk).desconsiderado)

        self.client.post(url, {"desconsiderado": "1", "justificativa": "Instrumento inutilizado"})
        a = AtendimentoSolicitacao.objects.get(pk=self.atends["RC-02"].pk)
        self.assertTrue(a.desconsiderado)
        self.assertEqual((a.justificativa_desconsiderar, a.desconsiderado_por), ("Instrumento inutilizado", self.user))

        # salvar o grupo não altera o item desconsiderado
        self._salvar("NO_LOCAL", ["RC-01", "RC-02"], {"data_realizada": "2026-11-17"})
        self.assertIsNone(AtendimentoSolicitacao.objects.get(pk=self.atends["RC-02"].pk).data_realizada)

        # com os demais concluídos, a solicitação considera só os ativos
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_retorno": "2026-11-20"})
        self.sol.refresh_from_db()
        self.assertEqual(self.sol.status, "REALIZADO")

        self.client.post(url, {"desconsiderado": "0"})
        self.assertFalse(AtendimentoSolicitacao.objects.get(pk=self.atends["RC-02"].pk).desconsiderado)

    def test_botao_de_ocorrencia_usa_o_fluxo_existente(self):
        from qms.models import OcorrenciaInstrumento
        inst = self.atends["RC-01"].item_solicitacao.instrumento
        pagina = reverse("metrologia:solicitacao_detail", args=[self.sol.id])
        dados = {"instrumento_id": inst.id, "tipo": "AVARIA", "descricao": "Caiu", "data_ocorrencia": "2026-11-17"}
        r = self.client.post(reverse("metrologia:registrar_ocorrencia"), dados, HTTP_REFERER=pagina)
        self.assertRedirects(r, pagina)                       # volta para a tela do planejamento
        self.assertEqual(OcorrenciaInstrumento.objects.get().instrumento, inst)
        r = self.client.post(reverse("metrologia:registrar_ocorrencia"), dados)  # sem Referer: não quebra
        self.assertEqual(r.status_code, 302)


class DesconsiderarOcorrenciaEEnviadoTests(TestCase):
    """Justificativa vira ocorrência; envio ao fornecedor vira status de acompanhamento."""

    setUp = PlanejamentoAtendimentosTests.setUp          # mesmas fixtures, sem reexecutar os testes
    _salvar = PlanejamentoAtendimentosTests._salvar

    def _desconsiderar(self, tag, justificativa="Equipamento já estava calibrado"):
        return self.client.post(
            reverse("metrologia:atendimento_desconsiderar", args=[self.atends[tag].id]),
            {"justificativa": justificativa})

    def test_desconsiderar_abre_ocorrencia_com_a_justificativa(self):
        from qms.models import OcorrenciaInstrumento
        self._desconsiderar("RC-01")
        a = AtendimentoSolicitacao.objects.get(pk=self.atends["RC-01"].pk)
        oc = a.ocorrencia_desconsiderar
        self.assertEqual((oc.instrumento.tag, oc.status, oc.usuario_responsavel_id), ("RC-01", "ABERTA", self.user.id))
        self.assertIn("Equipamento já estava calibrado", oc.descricao)
        self.assertIn("COT-T-0001", oc.descricao)
        r = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id]))
        self.assertContains(r, f"Ocorrência #{oc.id}")
        # repetir não duplica
        self._desconsiderar("RC-01", "Outro motivo")
        self.assertEqual(OcorrenciaInstrumento.objects.count(), 1)
        oc.refresh_from_db()
        self.assertIn("Outro motivo", oc.descricao)

    def test_reativar_encerra_a_ocorrencia(self):
        from qms.models import OcorrenciaInstrumento
        self._desconsiderar("RC-01")
        self.client.post(reverse("metrologia:atendimento_desconsiderar", args=[self.atends["RC-01"].id]),
                         {"desconsiderado": "0"})
        oc = OcorrenciaInstrumento.objects.get()
        self.assertEqual(oc.status, "ENCERRADA")
        self.assertIsNotNone(oc.data_encerramento)
        self.assertEqual(oc.mensagens.count(), 1)
        # desconsiderar de novo abre uma nova
        self._desconsiderar("RC-01", "De novo")
        self.assertEqual(OcorrenciaInstrumento.objects.filter(status="ABERTA").count(), 1)

    def test_sem_justificativa_nao_cria(self):
        from qms.models import OcorrenciaInstrumento
        self._desconsiderar("RC-01", "")
        self.assertEqual(OcorrenciaInstrumento.objects.count(), 0)

    def test_enviado_ao_fornecedor_e_status_de_acompanhamento(self):
        from metrologia.models import ItemCotacao
        from metrologia.views.novo_fluxo_cotacao import acompanhamento_instrumentos
        ItemCotacao.objects.all().update(tipo_servico="CALIBRACAO")
        CotacaoFornecedor.objects.update(aprovada=True, status="ACEITA")
        es = self.atends["ES-01"]
        self.assertEqual(acompanhamento_instrumentos()[es.item_solicitacao.instrumento_id]["codigo"],
                         "CALIBRACAO_PROGRAMADA")
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_envio": "2026-11-17", "data_retorno_previsto": "2026-11-30"})
        info = acompanhamento_instrumentos()[es.item_solicitacao.instrumento_id]
        self.assertEqual(info["codigo"], "ENVIADO_FORNECEDOR")
        self.assertIn("17/11/2026", info["label"])
        self.assertIn("30/11/2026", info["label"])
        self.assertContains(self.client.get(reverse("modulo_metrologia")), 'value="ENVIADO_FORNECEDOR"')
        # retornou -> aguardando certificado
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_retorno": "2026-11-20"})
        self.assertEqual(acompanhamento_instrumentos()[es.item_solicitacao.instrumento_id]["codigo"],
                         "AGUARDANDO_CERTIFICADO")

    def test_desconsiderado_nao_aparece_como_enviado(self):
        from metrologia.views.novo_fluxo_cotacao import acompanhamento_instrumentos
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_envio": "2026-11-17"})
        self._desconsiderar("ES-01")
        inst_id = self.atends["ES-01"].item_solicitacao.instrumento_id
        self.assertNotEqual(acompanhamento_instrumentos().get(inst_id, {}).get("codigo"), "ENVIADO_FORNECEDOR")


class AssociarCertificadoTests(TestCase):
    """Botão 'Certificado': N° + resultado concluem a calibração do instrumento."""

    setUp = PlanejamentoAtendimentosTests.setUp
    _salvar = PlanejamentoAtendimentosTests._salvar

    def _preparar(self):
        ItemCotacao.objects.all().update(tipo_servico="CALIBRACAO")
        CotacaoFornecedor.objects.update(aprovada=True, status="ACEITA")

    def _associar(self, tag, numero="CERT-77", resultado="REPROVADO"):
        return self.client.post(
            reverse("metrologia:atendimento_associar_certificado", args=[self.atends[tag].id]),
            {"numero_certificado": numero, "resultado": resultado, "tem_selo_rbc": "on", "criterio_resultado": "FAIXA_TRABALHO"})

    def test_botao_aparece_so_para_realizados_e_olho_removido(self):
        self._preparar()
        url = reverse("metrologia:solicitacao_detail", args=[self.sol.id])
        html = self.client.get(url).content.decode()
        for a in self.atends.values():                          # botão do olho (detalhes) removido
            self.assertNotIn(reverse("metrologia:atendimento_detail", args=[a.id]), html)
        self.assertEqual(html.count("abrirAssociarCertificado("), 1)   # só a definição JS
        self._salvar("NO_LOCAL", ["RC-01", "RC-02"], {"data_realizada": "2026-11-17"})
        html = self.client.get(url).content.decode()
        self.assertEqual(html.count("abrirAssociarCertificado("), 2 + 1)
        self.assertIn('id="modalCertificado"', html)          # corpo do modal é carregado sob demanda
        r = self.client.get(reverse("metrologia:atendimento_certificado_form", args=[self.atends["RC-01"].id]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="numero_certificado"')
        self.assertContains(r, "Erro e incerteza")

    def test_laboratorio_com_retorno_realizado_tem_o_botao(self):
        self._preparar()
        url = reverse("metrologia:solicitacao_detail", args=[self.sol.id])
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_envio": "2026-11-10"})
        self.assertEqual(self.client.get(url).content.decode().count("abrirAssociarCertificado("), 1)
        self._salvar("NO_LABORATORIO", ["ES-01"], {"data_retorno": "2026-11-18"})
        self.assertEqual(self.client.get(url).content.decode().count("abrirAssociarCertificado("), 1 + 1)

    def test_associar_conclui_a_calibracao(self):
        from metrologia.models import HistoricoCalibracao
        from metrologia.views.novo_fluxo_cotacao import acompanhamento_instrumentos
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        r = self._associar("RC-01")
        self.assertEqual(r.status_code, 302)
        h = HistoricoCalibracao.objects.get()
        self.assertEqual((h.numero_certificado, h.resultado, h.aguardando_certificado),
                         ("CERT-77", "REPROVADO", False))
        self.assertNotIn("PENDENTE", h.observacoes)
        self.assertIn("CERT-77", h.observacoes)
        from qms.models import OcorrenciaInstrumento
        oc = OcorrenciaInstrumento.objects.get(descricao__startswith=f"[Histórico #{h.pk}]")
        self.assertEqual((oc.status, oc.tipo, oc.instrumento_id), ("ABERTA", "CALIBRACAO", h.instrumento_id))
        a = AtendimentoSolicitacao.objects.get(pk=self.atends["RC-01"].pk)
        self.assertEqual(a.status, "CONCLUIDA")
        inst_id = a.item_solicitacao.instrumento_id
        self.assertNotIn(inst_id, {i for i, v in acompanhamento_instrumentos().items()
                                   if v["codigo"] == "AGUARDANDO_CERTIFICADO"})
        # a tela mostra o certificado associado em vez do botão
        html = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id])).content.decode()
        self.assertIn("CERT-77", html)
        # associar de novo não altera
        self._associar("RC-01", numero="OUTRO", resultado="APROVADO_SEM_CORRECAO")
        h.refresh_from_db()
        self.assertEqual(h.numero_certificado, "CERT-77")
        self.assertEqual(OcorrenciaInstrumento.objects.filter(descricao__startswith=f"[Histórico #{h.pk}]").count(), 1)

    def test_certificado_associado_pode_ser_reeditado(self):
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        self._associar("RC-01", resultado="APROVADO_SEM_CORRECAO")
        a = self.atends["RC-01"]
        r = self.client.get(reverse("metrologia:atendimento_certificado_form", args=[a.id]) + "?editar=1")
        self.assertContains(r, "CERT-77")
        r = self.client.post(reverse("metrologia:atendimento_editar_certificado", args=[a.id]),
                             {"numero_certificado": "CERT-88", "data_calibracao": "2026-11-17", "resultado": "REPROVADO", "tem_selo_rbc": "on", "criterio_resultado": "FAIXA_TRABALHO"})
        self.assertEqual(r.status_code, 302)
        h = HistoricoCalibracao.objects.get()
        self.assertEqual((h.numero_certificado, h.resultado, h.aguardando_certificado), ("CERT-88", "REPROVADO", False))

    def test_sem_selo_rbc_exige_padroes_com_codigo_e_link(self):
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        url = reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id])
        self.client.post(url, {"numero_certificado": "C-1", "resultado": "APROVADO_SEM_CORRECAO", "criterio_resultado": "MAIOR_ERRO_INCERTEZA"})
        self.assertTrue(HistoricoCalibracao.objects.get().aguardando_certificado)   # sem padrão: não conclui
        self.client.post(url, {"numero_certificado": "C-1", "resultado": "APROVADO_SEM_CORRECAO", "criterio_resultado": "MAIOR_ERRO_INCERTEZA",
                               "padrao_id": ["", ""], "padrao_codigo": ["I02AC548", ""], "padrao_descricao": ["TRANSDUTOR DE TORQUE", ""],
                               "padrao_certref": ["GK258A26 (TRESCAL)", ""], "padrao_validade": ["2027-04-30", ""],
                               "padrao_link": ["drive.google.com/x", ""],
                               "aux_id": [""], "aux_codigo": ["P-159/26"], "aux_descricao": ["Barotermohigrômetro"],
                               "aux_certref": ["1RKKZJ26"], "aux_validade": ["2027-01-31"], "aux_link": [""]})
        h = HistoricoCalibracao.objects.get()
        self.assertFalse(h.aguardando_certificado)
        pd = h.lista_padroes[0]
        self.assertEqual((pd.nome, pd.link, pd.descricao, pd.certificado_ref, str(pd.validade)),
                         ("I02AC548", "https://drive.google.com/x", "TRANSDUTOR DE TORQUE", "GK258A26 (TRESCAL)", "2027-04-30"))
        self.assertEqual([(x.nome, str(x.validade)) for x in h.lista_auxiliares], [("P-159/26", "2027-01-31")])
        self.assertFalse(h.lista_padroes[0].arquivo)
        r = self.client.get(reverse("metrologia:padroes_importaveis"))
        self.assertEqual(r.status_code, 200)
        itens = r.json()["historicos"]
        self.assertEqual(len(itens), 1)
        self.assertEqual({p["codigo"] for p in itens[0]["padroes"]}, {"I02AC548", "P-159/26"})
        self.assertEqual(self.client.get(reverse("metrologia:padroes_importaveis") + f"?historico={h.id}").json()["historicos"], [])

    def test_arquivo_do_padrao_e_anexado(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-5", "resultado": "APROVADO_SEM_CORRECAO", "criterio_resultado": "FAIXA_TRABALHO",
                 "padrao_id": [""], "padrao_key": ["new_padrao_1"], "padrao_codigo": ["PD-9"], "padrao_descricao": [""],
                 "padrao_certref": [""], "padrao_validade": [""], "padrao_link": [""],
                 "arquivo_new_padrao_1": SimpleUploadedFile("pd.pdf", b"%PDF-1.4 pd", content_type="application/pdf")})
            h = HistoricoCalibracao.objects.get()
            pd = h.lista_padroes[0]
            self.assertEqual(pd.nome, "PD-9")
            self.assertEqual(pd.arquivo.read(), b"%PDF-1.4 pd")

    def test_pdf_do_certificado_e_gravado_ao_associar(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            r = self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-9", "resultado": "APROVADO_SEM_CORRECAO", "tem_selo_rbc": "on",
                 "criterio_resultado": "FAIXA_TRABALHO",
                 "certificado": SimpleUploadedFile("cert.pdf", b"%PDF-1.4 teste", content_type="application/pdf")})
            self.assertEqual(r.status_code, 302)
            h = HistoricoCalibracao.objects.get()
            self.assertTrue(h.certificado)
            self.assertEqual(h.certificado.read(), b"%PDF-1.4 teste")

    def test_carimbo_temporario_nao_grava_ate_confirmar(self):
        import tempfile
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from reportlab.pdfgen import canvas
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        buf = BytesIO(); c = canvas.Canvas(buf); c.drawString(50, 750, "cert"); c.save()
        pdf = buf.getvalue()
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-9", "resultado": "APROVADO_SEM_CORRECAO", "tem_selo_rbc": "on",
                 "criterio_resultado": "FAIXA_TRABALHO",
                 "certificado": SimpleUploadedFile("cert.pdf", pdf, content_type="application/pdf")})
            h = HistoricoCalibracao.objects.get()
            original = h.certificado.name
            dados = {"resultado": "APROVADO_SEM_CORRECAO", "data_validacao": "2026-12-13", "nome_validador": "X",
                     "carimbo_x": "100", "carimbo_y": "100", "carimbo_page": "1",
                     "carimbo_pdf_width": "595", "carimbo_pdf_height": "842"}
            # gerar: devolve o PDF carimbado e não grava nada no registro
            r = self.client.post(reverse("carimbo_temporario_gerar", args=[h.id]),
                                 {**dados, "arquivo": SimpleUploadedFile("t.pdf", pdf, content_type="application/pdf")})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF-"))
            self.assertNotEqual(r.content, pdf)
            h.refresh_from_db()
            self.assertEqual(h.certificado.name, original)
            self.assertFalse(h.certificado_carimbado)
            self.assertFalse(h.certificado_validado)
            # arquivo que não é PDF é recusado
            r2 = self.client.post(reverse("carimbo_temporario_gerar", args=[h.id]),
                                  {**dados, "arquivo": SimpleUploadedFile("t.pdf", b"nao e pdf", content_type="application/pdf")})
            self.assertEqual(r2.status_code, 400)
            # salvar link: registra só o link; o PDF não é guardado
            self.assertEqual(h.link_certificado_efetivo, ("", ""))
            r3 = self.client.post(reverse("carimbo_temporario_salvar_link", args=[h.id]),
                                  {"link": "https://drive.google.com/file/d/abc/view"})
            self.assertEqual(r3.status_code, 200)
            self.assertTrue(r3.json()["ok"])
            h.refresh_from_db()
            self.assertEqual(h.link_certificado, "https://drive.google.com/file/d/abc/view")
            self.assertEqual(h.link_certificado_efetivo[1], "arquivo")
            self.assertEqual(h.certificado.name, original)
            self.assertFalse(h.certificado_carimbado)
            # link inválido é recusado
            for ruim in ("", "javascript:alert(1)", "drive.google.com/x", "ftp://x.com/a"):
                r4 = self.client.post(reverse("carimbo_temporario_salvar_link", args=[h.id]), {"link": ruim})
                self.assertEqual(r4.status_code, 400, ruim)

    def test_link_da_pasta_da_categoria(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-9", "resultado": "APROVADO_SEM_CORRECAO", "tem_selo_rbc": "on",
                 "criterio_resultado": "FAIXA_TRABALHO",
                 "certificado": SimpleUploadedFile("cert.pdf", b"%PDF-1.4 teste", content_type="application/pdf")})
        from metrologia.models import CategoriaInstrumento
        h = HistoricoCalibracao.objects.select_related("instrumento__categoria").get()
        cat = h.instrumento.categoria
        if cat is None:
            cat = CategoriaInstrumento.objects.create(nome="CAT-LINK")
            type(h.instrumento).objects.filter(pk=h.instrumento_id).update(categoria=cat)
        pasta = "https://drive.google.com/drive/folders/XYZ"
        r = self.client.post(reverse("metrologia:categoria_link_pasta", args=[cat.id]), {"link_pasta_certificados": pasta})
        self.assertEqual(r.status_code, 302)
        cat.refresh_from_db()
        self.assertEqual(cat.link_pasta_certificados, pasta)
        # sem link específico, vale o da categoria; com link específico, vale o do arquivo
        h = HistoricoCalibracao.objects.select_related("instrumento__categoria").get()
        self.assertEqual(h.link_certificado_efetivo, (pasta, "categoria"))
        HistoricoCalibracao.objects.filter(pk=h.pk).update(link_certificado="https://x.com/arq")
        h = HistoricoCalibracao.objects.select_related("instrumento__categoria").get()
        self.assertEqual(h.link_certificado_efetivo, ("https://x.com/arq", "arquivo"))
        # link inválido é recusado e não altera
        self.client.post(reverse("metrologia:categoria_link_pasta", args=[cat.id]), {"link_pasta_certificados": "javascript:alert(1)"})
        cat.refresh_from_db()
        self.assertEqual(cat.link_pasta_certificados, pasta)
        # lista de categorias mostra o campo e a tela do instrumento mostra o indicador
        lista = self.client.get(reverse("metrologia:categorias_list"))
        self.assertContains(lista, pasta)
        self.assertContains(lista, 'title="Editar link da pasta"')  # lápis (o texto "js-editar" também aparece no script)
        self.assertContains(lista, "bi bi-pencil")
        HistoricoCalibracao.objects.filter(pk=h.pk).update(link_certificado="")
        html = self.client.get(reverse("detalhe_instrumento", args=[h.instrumento_id])).content.decode()
        self.assertIn("Link geral da pasta da categoria", html)
        # limpar o link
        self.client.post(reverse("metrologia:categoria_link_pasta", args=[cat.id]), {"link_pasta_certificados": ""})
        cat.refresh_from_db()
        self.assertEqual(cat.link_pasta_certificados, "")

    def test_apagar_pdf_mantem_registro_e_links(self):
        import tempfile
        from io import BytesIO
        from django.core.files.base import ContentFile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from reportlab.pdfgen import canvas
        from metrologia.models import HistoricoCalibracao
        from shared.storage import DatabaseStorage
        for nome_campo in ("certificado", "certificado_carimbado"):  # storage do banco, como na Vercel
            campo = HistoricoCalibracao._meta.get_field(nome_campo)
            original = campo.storage
            campo.storage = DatabaseStorage()
            self.addCleanup(setattr, campo, "storage", original)
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        buf = BytesIO(); c = canvas.Canvas(buf); c.drawString(50, 750, "cert"); c.save()
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-9", "resultado": "APROVADO_SEM_CORRECAO", "tem_selo_rbc": "on",
                 "criterio_resultado": "FAIXA_TRABALHO",
                 "certificado": SimpleUploadedFile("cert.pdf", buf.getvalue(), content_type="application/pdf")})
            h = HistoricoCalibracao.objects.get()
            h.certificado_carimbado.save("c.pdf", ContentFile(buf.getvalue()))
            HistoricoCalibracao.objects.filter(pk=h.pk).update(link_certificado="https://drive.example/a")
            nomes = [h.certificado.name, h.certificado_carimbado.name]
            storage = h.certificado.storage
            self.assertTrue(all(storage.exists(n) for n in nomes))
            # GET não apaga nada
            self.client.get(reverse("apagar_pdf_certificado", args=[h.id]))
            h.refresh_from_db()
            self.assertTrue(h.certificado and h.certificado_carimbado)
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(reverse("apagar_pdf_certificado", args=[h.id]))
            self.assertEqual(r.status_code, 302)
            h.refresh_from_db()
            self.assertFalse(h.certificado)
            self.assertFalse(h.certificado_carimbado)
            self.assertEqual(h.numero_certificado, "C-9")
            self.assertEqual(h.link_certificado, "https://drive.example/a")
            # os arquivos também saíram do armazenamento
            self.assertFalse(any(storage.exists(n) for n in nomes))
            # repetir não quebra
            self.assertEqual(self.client.post(reverse("apagar_pdf_certificado", args=[h.id])).status_code, 302)

    def test_visualizador_do_certificado(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            self.client.post(
                reverse("metrologia:atendimento_associar_certificado", args=[self.atends["RC-01"].id]),
                {"numero_certificado": "C-9", "resultado": "APROVADO_SEM_CORRECAO", "tem_selo_rbc": "on",
                 "criterio_resultado": "FAIXA_TRABALHO",
                 "certificado": SimpleUploadedFile("cert.pdf", b"%PDF-1.4 teste", content_type="application/pdf")})
            h = HistoricoCalibracao.objects.get()
            r = self.client.get(reverse("visualizar_certificado", args=[h.id]))
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.context["tipo"], "original")
            html0 = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id])).content.decode()
            self.assertNotIn("Calibração REPROVADA: registre a ocorrência", html0)
            self.assertContains(r, "get_certificado_bytes" if False else f"/metrologia/historico/{h.id}/certificado-bytes/")
            self.assertContains(r, "Carimbo de validação")
            # reprovado: badge e botão de ocorrência em destaque na cotação
            HistoricoCalibracao.objects.filter(pk=h.pk).update(resultado="REPROVADO")
            html1 = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id])).content.decode()
            self.assertIn("Reprovado</span>", html1)
            self.assertIn("Calibração REPROVADA: registre a ocorrência", html1)
            HistoricoCalibracao.objects.filter(pk=h.pk).update(resultado="APROVADO_SEM_CORRECAO")
            # carimbar: a versão carimbada substitui o anexo atual; novo anexo zera o carimbo
            from io import BytesIO
            from reportlab.pdfgen import canvas
            buf = BytesIO(); c = canvas.Canvas(buf); c.drawString(50, 750, "cert"); c.save()
            h.certificado.save("c.pdf", __import__("django.core.files.base", fromlist=["ContentFile"]).ContentFile(buf.getvalue()))
            antes = h.certificado.name
            self.client.post(reverse("aplicar_carimbo_certificado", args=[h.id]),
                             {"resultado": "APROVADO_SEM_CORRECAO", "data_validacao": "2026-12-07", "nome_validador": "X",
                              "carimbo_x": "100", "carimbo_y": "100", "carimbo_page": "1",
                              "carimbo_pdf_width": "595", "carimbo_pdf_height": "842"})
            h.refresh_from_db()
            self.assertTrue(h.certificado_validado and h.certificado_carimbado)
            self.assertNotEqual(h.certificado.name, antes)
            self.assertEqual(h.certificado.read(), h.certificado_carimbado.read())
            self.client.post(reverse("anexar_certificado_historico", args=[h.id]),
                             {"certificado": SimpleUploadedFile("n.pdf", buf.getvalue(), content_type="application/pdf")})
            h.refresh_from_db()
            self.assertFalse(h.certificado_validado)
            self.assertFalse(h.certificado_carimbado)
            # rotação: grava o PDF já rotacionado, com a rotação incorporada ao conteúdo (anexo atual e carimbado, se houver)
            from PyPDF2 import PdfReader
            h.refresh_from_db()
            self.client.post(reverse("anexar_certificado_historico", args=[h.id]),
                             {"certificado": SimpleUploadedFile("n.pdf", buf.getvalue(), content_type="application/pdf")})
            h.refresh_from_db()
            rr = self.client.post(reverse("rotacionar_certificado", args=[h.id]), {"rotacoes": '{"1": 90}'})
            self.assertEqual(rr.status_code, 302)
            h.refresh_from_db()
            # a rotação é incorporada ao conteúdo: /Rotate fica 0 e a página passa a ser paisagem
            pg = PdfReader(h.certificado.open("rb")).pages[0]
            self.assertEqual(pg.get("/Rotate") or 0, 0)
            self.assertGreater(float(pg.mediabox.width), float(pg.mediabox.height))
            self.client.post(reverse("rotacionar_certificado", args=[h.id]), {"rotacoes": '{"1": -90}'})
            h.refresh_from_db()
            pg = PdfReader(h.certificado.open("rb")).pages[0]
            self.assertEqual(pg.get("/Rotate") or 0, 0)
            self.assertLess(float(pg.mediabox.width), float(pg.mediabox.height))
            # na tela da cotação aparece o link de visualização
            html = self.client.get(reverse("metrologia:solicitacao_detail", args=[self.sol.id])).content.decode()
            self.assertIn(reverse("visualizar_certificado", args=[h.id]), html)

    def test_realizado_sem_registro_cria_o_historico_ao_associar(self):
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        # realizado antes do recurso: data salva direto, sem registro de calibração
        AtendimentoSolicitacao.objects.filter(pk=self.atends["RC-02"].pk).update(data_realizada=date(2026, 11, 17))
        self.assertEqual(HistoricoCalibracao.objects.count(), 0)
        self._associar("RC-02", resultado="APROVADO_COM_CORRECAO")
        h = HistoricoCalibracao.objects.get()
        self.assertEqual((h.instrumento.tag, h.resultado, h.aguardando_certificado, str(h.data_calibracao)),
                         ("RC-02", "APROVADO_COM_CORRECAO", False, "2026-11-17"))

    def test_validacoes(self):
        from metrologia.models import HistoricoCalibracao
        self._preparar()
        self._salvar("NO_LOCAL", ["RC-01"], {"data_realizada": "2026-11-17"})
        self._associar("RC-01", numero="")
        self._associar("RC-01", numero="S/N")
        self._associar("RC-01", resultado="")
        self._associar("RC-01", resultado="XYZ")
        self.assertTrue(HistoricoCalibracao.objects.get().aguardando_certificado)
        # sem data de realização não dá para associar
        self._associar("RC-02")
        self.assertEqual(HistoricoCalibracao.objects.count(), 1)
