"""Vínculo dos nomes do "Quem" com colaboradores, métricas, seções da ficha e pop-up da ação."""
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from organization.models import Unidade
from registros import outros, plano, vinculos
from registros.importacao import mapa_colaboradores
from registros.models import NomeResponsavel, RegistroQualidade as R, ResponsavelExterno
from rh.models import Colaborador
from shared.inbox import get_user_inbox_items
from shared.models import AcaoOcorrencia
from shared.ocorrencias import listar_ocorrencias


def pessoa(nome, matricula, **kw):
    return Colaborador.objects.create(nome_completo=nome, matricula=matricula, grupo="X", **kw)


class VinculoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(self.user)
        self.login = User.objects.create_user("bruno", password="x")
        self.bruno = pessoa("Bruno Alves Lima", "10", user_django=self.login)
        self.carla = pessoa("Carla Dias", "11")
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        self.reg = R.objects.create(numero="PA-LAB-001/2026", tipo="PLANO_ACAO", unidade=unidade, descricao="d")
        self.acao, _ = plano.gravar(self.reg, None, None, {"descricao": "a1", "quem": "Bruno/TI"}, self.user, mapa_colaboradores())

    def test_nomes_pendentes_com_sugestao(self):
        pendentes = {p["chave"]: p for p in vinculos.pendentes()}
        self.assertEqual(set(pendentes), {"bruno", "ti"})
        self.assertEqual(pendentes["bruno"]["sugestao"], "Bruno Alves Lima (10)")
        self.assertEqual(pendentes["bruno"]["abertas"], 1)
        self.assertEqual(pendentes["ti"]["sugestao"], "")

    def test_vincular_cobra_a_pessoa_e_vale_para_a_proxima_importacao(self):
        resposta = self.client.post(reverse("registros:vincular"), {
            "linha": ["1", "2"],
            "chave_1": "bruno", "nome_1": "Bruno", "pessoa_1": "Bruno Alves Lima (10)",
            "chave_2": "ti", "nome_2": "TI", "externo_2": "1",
        })
        self.assertRedirects(resposta, reverse("registros:vincular"))
        self.assertEqual(list(self.acao.responsaveis.all()), [self.bruno])
        self.assertEqual(vinculos.pendentes(), [])
        self.assertIn(f"acao_ocorrencia_{self.acao.pk}", [i.id for i in get_user_inbox_items(self.login)])
        outra, _ = plano.gravar(self.reg, None, None, {"descricao": "a2", "quem": "bruno e TI"}, self.user, mapa_colaboradores())
        self.assertEqual(list(outra.responsaveis.all()), [self.bruno])

        self.client.post(reverse("registros:vincular"), {"desfazer": NomeResponsavel.objects.get(chave="bruno").pk})
        self.assertEqual(list(self.acao.responsaveis.all()), [])

    def test_colaborador_inativo_pode_ser_vinculado_e_continua_na_acao(self):
        saiu = pessoa("Eduardo Reis", "12", is_active=False)
        plano.gravar(self.reg, None, None, {"descricao": "antiga", "quem": "Eduardo"}, self.user, mapa_colaboradores())
        sugestao = {p["chave"]: p["sugestao"] for p in vinculos.pendentes()}["eduardo"]
        self.assertEqual(sugestao, "Eduardo Reis (12) - inativo")
        self.client.post(reverse("registros:vincular"),
                         {"linha": "1", "chave_1": "eduardo", "nome_1": "Eduardo", "pessoa_1": sugestao})
        acao = AcaoOcorrencia.objects.get(descricao="antiga")
        self.assertEqual(list(acao.responsaveis.all()), [saiu])
        url = reverse("registros:acao_editar", args=[self.reg.pk, acao.pk])
        self.assertContains(self.client.get(url), "Eduardo Reis (inativo)")
        self.client.post(url, {"numero": 2, "descricao": "antiga", "status": "Planeada/Planejada",
                               "responsaveis": [saiu.pk]})
        self.assertEqual(list(acao.responsaveis.all()), [saiu])
        # Em outra ação, o inativo não é oferecido.
        self.assertNotContains(self.client.get(reverse("registros:acao", args=[self.reg.pk])), "Eduardo Reis")

    def test_acao_aberta_exige_colaborador_ou_marca_de_externo(self):
        url = reverse("registros:acao", args=[self.reg.pk])
        dados = {"numero": 2, "descricao": "nova", "status": "Planeada/Planejada"}
        self.assertContains(self.client.post(url, dados), "Selecione o colaborador responsável")
        self.assertContains(self.client.post(url, {**dados, "sem_colaborador": "on"}), "Informe quem é o responsável")
        self.client.post(url, {**dados, "sem_colaborador": "on", "quem": "Fornecedor"})
        self.client.post(url, {**dados, "numero": 3, "responsaveis": [self.carla.pk]})
        self.assertEqual(AcaoOcorrencia.objects.count(), 3)

    def test_selo_sem_vinculo_no_plano(self):
        url = reverse("registros:detalhe", args=[self.reg.pk])
        self.assertContains(self.client.get(url), "sem vínculo")
        for chave in ("bruno", "ti"):
            vinculos.vincular(chave, chave, None, self.user)
        self.assertNotContains(self.client.get(url), "sem vínculo")

    def test_metricas_por_colaborador(self):
        self.acao.responsaveis.set([self.carla])
        AcaoOcorrencia.objects.filter(pk=self.acao.pk).update(prazo="2020-01-01")
        plano.gravar(self.reg, None, None, {"descricao": "sem", "quem": "Zé"}, self.user, mapa_colaboradores())
        linhas, sem = vinculos.por_colaborador(R.objects.all())
        self.assertEqual([(l["pessoa"], l["abertas"], l["atrasadas"]) for l in linhas], [(self.carla, 1, 1)])
        self.assertEqual(sem["total"], 1)
        url = reverse("registros:metricas")
        self.assertContains(self.client.get(url, {"colaborador": self.carla.pk}), "a1")
        self.assertContains(self.client.get(url, {"colaborador": 0}), "Zé")
        tela = self.client.get(url, {"colaborador": self.carla.pk, "ano": "2026"})
        self.assertContains(tela, f"Ações de {self.carla.nome_completo}")
        self.assertContains(tela, reverse("registros:acao_ver", args=[self.reg.pk, self.acao.pk]))
        self.assertContains(tela, "Ver de todos os anos")
        self.assertNotContains(tela, "% concluídas")  # sem a tabela de todos os colaboradores

    def test_telas_abertas_de_um_registro_mostram_o_codigo(self):
        for nome in ("registros:formularios", "registros:vincular"):
            self.assertContains(self.client.get(reverse(nome), {"registro": self.reg.pk}), "PA-LAB-001/2026")
            self.assertNotContains(self.client.get(reverse(nome)), "Aberto a partir do registro")
        url = reverse("registros:formularios") + f"?registro={self.reg.pk}"
        self.assertRedirects(self.client.post(url, {"acao": "descartar"}), url)

    def test_voltar_leva_ao_detalhe_do_registro(self):
        detalhe = f'href="{reverse("registros:detalhe", args=[self.reg.pk])}">Voltar'
        for url in (reverse("registros:editar", args=[self.reg.pk]),
                    reverse("registros:formularios") + f"?registro={self.reg.pk}",
                    reverse("registros:vincular") + f"?registro={self.reg.pk}"):
            self.assertContains(self.client.get(url), detalhe)

    def test_fichas_separadas_em_secoes(self):
        for formulario in outros.FICHAS:
            self.assertTrue(all(c.grupo for c in outros.campos_da_ficha(formulario)), formulario)
        reg = R.objects.create(numero="GM-LAB-001/2026", tipo="GESTAO_MUDANCA", unidade=self.reg.unidade, descricao="d")
        url = reverse("registros:ficha", args=[reg.pk])
        resposta = self.client.get(url)
        self.assertContains(resposta, "Impacto e riscos")
        self.assertContains(resposta, 'class="btn-check" name="tipo_mudanca" value="Processo"')
        self.client.post(url, {"tipo_mudanca": ["Processo"], "solicitante": "Ana"})
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[reg.pk])), "Identificação")


class PopupDaAcaoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(self.user)
        self.carla = pessoa("Carla Dias", "11")
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        self.reg = R.objects.create(numero="PA-LAB-001/2026", tipo="PLANO_ACAO", unidade=unidade, descricao="d")
        self.acao, _ = plano.gravar(self.reg, None, None, {"descricao": "Validar software", "quem": "Carla Dias"},
                                    self.user, mapa_colaboradores())
        self.url = reverse("registros:acao_ver", args=[self.reg.pk, self.acao.pk])

    def salvar(self, acao=None, **dados):
        url = reverse("registros:acao_editar", args=[self.reg.pk, (acao or self.acao).pk])
        base = {"numero": 1, "descricao": "Validar software", "status": "Planeada/Planejada",
                "responsaveis": [self.carla.pk]}
        return self.client.post(url, {**base, **dados}, headers={"x-modal": "1"})

    def test_detalhe_abre_o_popup_em_uma_tela_so(self):
        self.assertContains(self.client.get(reverse("registros:detalhe", args=[self.reg.pk])), f'data-url="{self.url}"')
        resposta = self.client.get(self.url)
        for texto in ("Validar software", "PA-LAB-001/2026", "Carla Dias", "Mais detalhes", "Salvar"):
            self.assertContains(resposta, texto)
        self.assertNotContains(resposta, "nav-tabs")

    def test_filtro_por_responsavel_no_plano(self):
        plano.gravar(self.reg, None, None, {"descricao": "outra", "quem": "Zé/Carla Dias"}, self.user, mapa_colaboradores())
        resposta = self.client.get(reverse("registros:detalhe", args=[self.reg.pk]))
        self.assertEqual(resposta.context["responsaveis_do_plano"], ["Carla Dias", "Zé"])
        self.assertContains(resposta, 'data-pessoas="|Carla Dias|Zé|"')

    def test_salvar_muda_status_e_acrescenta_comentario(self):
        resposta = self.salvar(status=plano.COMPLETA, eficaz="Eficaz", prazo="2026-05-10",
                               comentarios="antes", novo_comentario="Validado")
        self.assertEqual(resposta.json(), {"ok": True})
        acao, comp = plano.acoes_do_registro(self.reg)[0]
        self.assertEqual((acao.status, comp.eficaz, str(acao.prazo)), ("CONCLUIDA", "Eficaz", "2026-05-10"))
        self.assertTrue(comp.comentarios.startswith("antes\n"))
        self.assertIn("adm: Validado", comp.comentarios)
        self.assertEqual(list(acao.responsaveis.all()), [self.carla])

    def test_adiar_o_prazo_tira_o_atraso(self):
        self.salvar(prazo="2020-01-01", prazo_inicial="2020-01-01")
        self.salvar(status="Retardo/Atrasada", prazo="2099-01-01", prazo_inicial="2020-01-01")
        acao, comp = plano.acoes_do_registro(self.reg)[0]
        self.assertEqual(plano.valores(acao, comp)["status"], "Planeada/Planejada")

    def test_erro_volta_o_formulario_sem_a_pagina(self):
        resposta = self.salvar(responsaveis=[])
        self.assertContains(resposta, "Selecione o colaborador responsável")
        self.assertNotContains(resposta, "<html")

    def test_acao_antiga_sem_vinculo_pode_ser_atualizada(self):
        antiga, _ = plano.gravar(self.reg, None, None, {"descricao": "antiga", "quem": "Fulano"},
                                 self.user, mapa_colaboradores())
        resposta = self.salvar(antiga, numero=2, descricao="antiga", quem="Fulano", responsaveis=[],
                               status=plano.COMPLETA)
        self.assertEqual(resposta.json(), {"ok": True})

    def test_quem_so_consulta_ve_sem_formulario(self):
        leitor = User.objects.create_user("leitor", password="x")
        self.client.force_login(leitor)
        with patch("registros.views.has_view_access", lambda u, v: v == "registros:acao_ver"):
            resposta = self.client.get(self.url)
        self.assertContains(resposta, "Validar software")
        self.assertNotContains(resposta, "<form")


class FiltroDeStatusTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("adm", "a@a.com", "x"))
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        casos = (("001", R.EM_ANDAMENTO, "2099-01-01"), ("002", R.EM_ANDAMENTO, "2020-01-01"),
                 ("003", R.EM_ANDAMENTO, None), ("004", R.CONCLUIDO, None), ("005", R.CANCELADO, None))
        for n, situacao, prevista in casos:
            R.objects.create(numero=f"RNC-LAB-{n}/2026", tipo="RNC", unidade=unidade, descricao="d",
                             situacao=situacao, data_prevista=prevista)

    def numeros(self, *status):
        resposta = self.client.get(reverse("registros:lista"), {"status": list(status)})
        return sorted(r.numero[8:11] for r in resposta.context["pagina"])

    def test_um_ou_mais_status(self):
        self.assertEqual(self.numeros(), ["001", "002", "003", "004", "005"])
        self.assertEqual(self.numeros("EM_ANDAMENTO"), ["001", "003"])
        self.assertEqual(self.numeros("EM_ANDAMENTO", "atrasado"), ["001", "002", "003"])
        self.assertEqual(self.numeros("atrasado", "CANCELADO"), ["002", "005"])

    def test_os_marcados_continuam_na_tela_e_na_exportacao(self):
        resposta = self.client.get(reverse("registros:lista"), {"status": ["atrasado", "CONCLUIDO"]})
        self.assertContains(resposta, "Atrasado, Concluído")
        self.assertContains(resposta, "status=atrasado&amp;status=CONCLUIDO")


class CaixaDeEntradaTests(TestCase):
    def test_acao_do_registro_aparece_como_corretiva_ou_preventiva(self):
        cache.clear()
        user = User.objects.create_superuser("ana", "a@a.com", "x")
        ana = pessoa("Ana Reis", "21", user_django=user)
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        reg = R.objects.create(numero="RNC-LAB-004/2026", tipo="RNC", unidade=unidade, descricao="d")
        for texto, classe in (("limpar", "Preventiva"), ("calibrar", "")):
            plano.gravar(reg, None, None, {"descricao": texto, "quem": "Ana Reis", "classificacao": classe},
                         user, mapa_colaboradores())
        AcaoOcorrencia.objects.create(origem="pcp", ocorrencia_id=1, descricao="outra", criado_por=user
                                      ).responsaveis.add(ana)
        itens = {i.description: i for i in get_user_inbox_items(user) if i.id.startswith("acao_ocorrencia")}
        self.assertEqual({i.module for i in itens.values()}, {"Ações Corretivas/Preventivas", "Ocorrências"})
        self.assertEqual(itens["limpar"].title, "Ação preventiva atribuída a você (RNC-LAB-004/2026)")
        self.assertEqual(itens["calibrar"].title, "Ação corretiva/preventiva atribuída a você (RNC-LAB-004/2026)")
        self.assertEqual(itens["outra"].module, "Ocorrências")
        self.client.force_login(user)
        self.assertContains(self.client.get("/inbox/"), "Ações corretivas/preventivas")


class ResponsaveisNaCentralTests(TestCase):
    def test_nomes_do_formulario_aparecem_um_a_um_pelo_cadastro(self):
        cache.clear()
        user = User.objects.create_superuser("ana", "a@a.com", "x")
        ana = pessoa("Ana Reis Lima", "31", user_django=user)
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        reg = R.objects.create(numero="RNC-LAB-005/2026", tipo="RNC", unidade=unidade, descricao="d",
                               responsaveis_texto="Ana Lima / Carlos Souza")
        reg.responsaveis.add(ana)
        outro = R.objects.create(numero="RNC-LAB-006/2026", tipo="RNC", unidade=unidade, descricao="e",
                                 responsaveis_texto="Ana Reis e Carlos Souza")
        outro.responsaveis.add(ana)
        itens = [i for i in listar_ocorrencias(user, "abertas", "registro")]
        self.assertEqual([sorted(i.responsaveis) for i in itens], [["Ana Reis Lima", "Carlos Souza"]] * 2)

    def test_nome_ligado_a_varias_pessoas_externos_e_empresas(self):
        cache.clear()
        user = User.objects.create_superuser("ana", "a@a.com", "x")
        ana, bia = pessoa("Ana Reis", "41"), pessoa("Bia Luz", "42")
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        reg = R.objects.create(numero="RNC-LAB-007/2026", tipo="RNC", unidade=unidade, descricao="d",
                               responsaveis_texto="Qualidade")
        acao, _ = plano.gravar(reg, None, None, {"descricao": "a", "quem": "Qualidade"}, user, mapa_colaboradores())
        self.client.force_login(user)
        url = reverse("registros:vincular")
        self.client.post(url, {
            "linha": ["1"], "chave_1": "qualidade", "nome_1": "Qualidade",
            "pessoa_1": [vinculos.rotulo(ana), vinculos.rotulo(bia), ""],
            "novo_1": ["EMPRESA:Metalab Ltda", "PESSOA:João Consultor"],
        })
        self.assertEqual(set(acao.responsaveis.all()), {ana, bia})
        self.assertEqual(set(ResponsavelExterno.objects.values_list("nome", "tipo")),
                         {("Metalab Ltda", "EMPRESA"), ("João Consultor", "PESSOA")})
        item = listar_ocorrencias(user, "abertas", "registro")[0]
        self.assertEqual(sorted(item.responsaveis), ["Ana Reis", "Bia Luz", "João Consultor", "Metalab Ltda"])
        self.assertContains(self.client.get(url), "Metalab Ltda")
        self.client.post(url, {"desfazer": NomeResponsavel.objects.get(chave="qualidade").pk})
        self.assertEqual(list(acao.responsaveis.all()), [])

    def test_externo_cadastrado_nao_fica_pendente_e_pode_ser_excluido(self):
        user = User.objects.create_superuser("ana", "a@a.com", "x")
        unidade = Unidade.objects.create(nome="Lab", codigo="LAB")
        R.objects.create(numero="RNC-LAB-008/2026", tipo="RNC", unidade=unidade, descricao="d",
                         responsaveis_texto="Metalab")
        self.client.force_login(user)
        url = reverse("registros:vincular")
        self.client.post(url, {"cadastrar_externo": "1", "externo_nome": "Metalab", "externo_tipo": "EMPRESA"})
        self.assertEqual(vinculos.pendentes(), [])
        self.client.post(url, {"excluir_externo": ResponsavelExterno.objects.get().pk})
        self.assertEqual([p["nome"] for p in vinculos.pendentes()], ["Metalab"])


class ResponsaveisColunasTests(VinculoTests):
    """A tela de vínculos não lê colunas que não usa (complemento inteiro, CPF e demais dados do colaborador)."""

    def test_tela_nao_le_colunas_desnecessarias(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            resposta = self.client.get(reverse("registros:vincular"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Bruno Alves Lima (10)")  # a lista de pessoas continua completa
        for q in ctx.captured_queries:
            if " LIMIT " in q["sql"]:
                continue  # buscas de uma linha (ex.: colaborador do usuário logado, pelo layout); só as listas contam
            self.assertNotIn('"cpf"', q["sql"])
            self.assertNotIn('"registros_complementoacao"."como"', q["sql"])
            self.assertNotIn('"registros_complementoacao"."recursos"', q["sql"])
        self.assertIn("bruno", {p["chave"] for p in vinculos.pendentes()})
