from django.contrib.auth import get_user_model
from datetime import date

from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from laboratorio.models import OcorrenciaLaboratorio
from qms.models import OcorrenciaInstrumento
from shared import ocorrencias as central


def colab(user, nome=None, **extra):
    """Colaborador vinculado ao usuário (os responsáveis das ações são colaboradores)."""
    from rh.models import Colaborador

    return Colaborador.objects.create(matricula=f"m{user.pk}", nome_completo=nome or user.get_username(),
                                      user_django=user, **extra)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class CentralOcorrenciasTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.outro = U.objects.create_user("outro", password="x", is_superuser=True, is_staff=True)
        self.lab_minha = OcorrenciaLaboratorio.objects.create(assunto="Minha", detalhamento="d", criado_por=self.admin)
        self.lab_outra = OcorrenciaLaboratorio.objects.create(assunto="Outra", detalhamento="d", criado_por=self.outro)
        self.met = OcorrenciaInstrumento.objects.create(
            tipo="AVARIA", descricao="quebrou", usuario_responsavel=self.admin
        )

    def test_envolvidas_vem_primeiro_e_contagem(self):
        itens = central.listar_ocorrencias(self.admin, "abertas")
        self.assertEqual(len(itens), 3)
        self.assertTrue(all(i.envolve_usuario for i in itens[:2]))
        self.assertFalse(itens[-1].envolve_usuario)
        self.assertEqual(itens[-1].titulo, "Outra")
        self.assertEqual(central.contar_ocorrencias(self.admin), {"minhas": 2, "abertas": 3})

    def test_anotar_e_encerrar_laboratorio(self):
        r = central.executar_acao(self.admin, f"laboratorio:{self.lab_minha.pk}", "anotar", {"texto": "andamento"})
        self.assertTrue(r.ok)
        self.assertEqual(self.lab_minha.anotacoes_registradas.count(), 1)
        r = central.executar_acao(self.admin, f"laboratorio:{self.lab_minha.pk}", "encerrar", {"texto": "ok"})
        self.assertTrue(r.ok)
        self.lab_minha.refresh_from_db()
        self.assertIsNotNone(self.lab_minha.data_encerramento)
        self.assertEqual(self.lab_minha.observacoes_encerramento, "ok")
        self.assertEqual(central.contar_ocorrencias(self.admin)["abertas"], 2)

    def test_metrologia_mensagem_atribuir_encerrar_reabrir(self):
        uid = f"metrologia:{self.met.pk}"
        self.assertFalse(central.executar_acao(self.admin, uid, "mensagem", {"texto": ""}).ok)
        r = central.executar_acao(self.admin, uid, "mensagem", {"texto": "ver", "destinatarios": [str(self.outro.pk)]})
        self.assertTrue(r.ok)
        self.assertEqual(self.met.mensagens.count(), 1)
        self.assertTrue(central.executar_acao(self.admin, uid, "atribuir", {"responsavel": str(self.outro.pk)}).ok)
        self.assertTrue(central.executar_acao(self.admin, uid, "encerrar", {}).ok)
        self.met.refresh_from_db()
        self.assertEqual((self.met.status, self.met.usuario_responsavel_id), ("ENCERRADA", self.outro.pk))
        self.assertEqual(len(central.listar_ocorrencias(self.admin, "encerradas")), 1)
        self.assertTrue(central.executar_acao(self.admin, uid, "reabrir", {}).ok)

    def test_usuario_sem_acesso_nao_ve_nem_age(self):
        sem = get_user_model().objects.create_user("sem", password="x")
        self.assertEqual(central.listar_ocorrencias(sem, "abertas"), [])
        r = central.executar_acao(sem, f"laboratorio:{self.lab_minha.pk}", "anotar", {"texto": "x"})
        self.assertFalse(r.ok)

    def test_uid_invalido(self):
        self.assertFalse(central.executar_acao(self.admin, "foo:1", "x", {}).ok)
        self.assertFalse(central.executar_acao(self.admin, "laboratorio:abc", "x", {}).ok)

    def test_telas(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("ocorrencias_central"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Minha")
        self.assertContains(resp, "Central de Ocorrências")
        resp = self.client.post(
            reverse("ocorrencias_acao"),
            {"uid": f"laboratorio:{self.lab_minha.pk}", "acao": "anotar", "texto": "via tela", "next_qs": "aba=abertas&x=1"},
        )
        uid = f"laboratorio:{self.lab_minha.pk}"
        self.assertRedirects(
            resp, reverse("ocorrencias_central") + f"?aba=abertas&abrir=laboratorio%3A{self.lab_minha.pk}",
            fetch_redirect_response=False)
        self.assertEqual(self.lab_minha.anotacoes_registradas.count(), 1)
        # o ícone aparece no menu das demais telas
        self.assertContains(self.client.get(reverse("inbox")), reverse("ocorrencias_central"))

    def test_pcp_e_auditoria(self):
        from auditoria.models import ComentarioRespostaAuditoria, ModeloAuditoria, PerguntaAuditoria
        from pcp.models import Formulario, FormularioVersao, Ocorrencia, Pagina, Turno, Verificacao

        from organization.models import Setor

        form = Formulario.objects.create(setor=Setor.objects.create(nome="S"), codigo="FOR.1", titulo="F")
        versao = FormularioVersao.objects.create(formulario=form, revisao="R1")
        pag = Pagina.objects.create(versao=versao, nome="Pagina X")
        ver = Verificacao.objects.create(pagina=pag, data=date(2026, 10, 22), turno=Turno.objects.create(nome="T1", sigla="T1"))
        oc_pcp = Ocorrencia.objects.create(verificacao=ver, tipo="tratativa", descricao="vacuo", criado_por=self.admin)

        modelo = ModeloAuditoria.objects.create(nome="MOD", objeto_auditoria="o", periodicidade="MENSAL")
        pergunta = PerguntaAuditoria.objects.create(modelo=modelo, pergunta="Perg", ordem=1, tipo_resposta="SIM_NAO")
        oc_aud = ComentarioRespostaAuditoria.objects.create(
            pergunta=pergunta, autor=self.admin, texto="falha", requer_tratativa=True, data_referencia=date.today()
        )

        itens = {i.origem: i for i in central.listar_ocorrencias(self.admin, "abertas")}
        self.assertTrue(itens["pcp"].envolve_usuario and itens["auditoria"].envolve_usuario)

        self.assertFalse(central.executar_acao(self.admin, f"pcp:{oc_pcp.pk}", "tratar", {"texto": ""}).ok)
        self.assertTrue(central.executar_acao(self.admin, f"pcp:{oc_pcp.pk}", "tratar", {"texto": "feito"}).ok)
        oc_pcp.refresh_from_db()
        self.assertEqual((oc_pcp.status, oc_pcp.tratada_por_id), ("tratada", self.admin.pk))

        self.assertTrue(central.executar_acao(self.admin, f"auditoria:{oc_aud.pk}", "resolver", {"texto": "corrigido"}).ok)
        oc_aud.refresh_from_db()
        self.assertEqual((oc_aud.status, oc_aud.resolucao), ("RESOLVIDA", "corrigido"))
        self.assertTrue(central.executar_acao(self.admin, f"auditoria:{oc_aud.pk}", "reabrir", {}).ok)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("ocorrencias_central") + "?aba=encerradas").status_code, 200)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class FiltrosPorOrigemTests(TestCase):
    def setUp(self):
        cache.clear()
        from laboratorio.models import CategoriaLaboratorio

        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        c1 = CategoriaLaboratorio.objects.create(nome="Quebra")
        c2 = CategoriaLaboratorio.objects.create(nome="Atraso")
        OcorrenciaLaboratorio.objects.create(assunto="Lab A", detalhamento="d", criado_por=self.admin, categoria=c1)
        OcorrenciaLaboratorio.objects.create(assunto="Lab B", detalhamento="d", criado_por=self.admin, categoria=c2)
        OcorrenciaInstrumento.objects.create(tipo="AVARIA", descricao="x", usuario_responsavel=self.admin)
        self.client.force_login(self.admin)

    def test_contagem_das_outras_origens_nao_zera_ao_filtrar_uma(self):
        resp = self.client.get(reverse("ocorrencias_central"), {"aba": "abertas", "origem": "laboratorio"})
        origens = {k: total for k, _n, _i, total in resp.context["origens"]}
        self.assertEqual(origens["laboratorio"], 2)
        self.assertEqual(origens["metrologia"], 1)
        self.assertEqual([i.origem for i in resp.context["itens"]], ["laboratorio", "laboratorio"])

    def test_filtro_especifico_do_laboratorio(self):
        url = reverse("ocorrencias_central")
        resp = self.client.get(url, {"aba": "abertas", "origem": "laboratorio"})
        chaves = [f[0] for f in resp.context["filtros_origem"]]
        self.assertEqual(chaves, ["setor", "categoria"])
        categorias = dict((f[0], f[2]) for f in resp.context["filtros_origem"])["categoria"]
        self.assertEqual(categorias, ["Atraso", "Quebra"])
        resp = self.client.get(url, {"aba": "abertas", "origem": "laboratorio", "f_categoria": "Quebra"})
        self.assertEqual([i.titulo for i in resp.context["itens"]], ["Lab A"])

    def test_sem_origem_nao_ha_filtros_especificos(self):
        resp = self.client.get(reverse("ocorrencias_central"), {"aba": "abertas"})
        self.assertEqual(resp.context["filtros_origem"], [])

    def test_filtros_de_metrologia_incluem_cotacao(self):
        resp = self.client.get(reverse("ocorrencias_central"), {"aba": "abertas", "origem": "metrologia"})
        filtros = dict((f[0], f[2]) for f in resp.context["filtros_origem"])
        self.assertEqual(filtros["cotacao"], ["Sem cotação em aberto"])
        self.assertIn("Sem tipo", filtros["tipo"])


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PlanoDeAcaoTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)
        self.bia = U.objects.create_user("bia", password="x", is_superuser=True, is_staff=True)
        self.c_admin = colab(self.admin)
        self.c_ana = colab(self.ana)
        self.c_bia = colab(self.bia)
        self.oc = OcorrenciaLaboratorio.objects.create(assunto="Falha", detalhamento="d", criado_por=self.admin)
        self.uid = f"laboratorio:{self.oc.pk}"

    def _acao(self, user, acao, **dados):
        return central.executar_acao(user, self.uid, acao, dados)

    def _item(self, user):
        return next(i for i in central.listar_ocorrencias(user, "abertas") if i.uid == self.uid)

    def test_varias_acoes_com_responsavel_e_prazo(self):
        hoje = date.today().isoformat()
        self.assertFalse(self._acao(self.admin, "nova_acao", texto="x", responsavel="").ok)  # responsável obrigatório
        self.assertFalse(self._acao(self.admin, "nova_acao", texto="x", responsavel=str(self.c_ana.pk), prazo="2001-01-01").ok)
        self.assertTrue(self._acao(self.admin, "nova_acao", texto="Trocar peça", responsavel=str(self.c_ana.pk), prazo=hoje).ok)
        self.assertTrue(self._acao(self.admin, "nova_acao", texto="Validar", responsavel=str(self.c_bia.pk)).ok)
        item = self._item(self.ana)
        self.assertEqual(len(item.plano), 2)
        self.assertEqual(item.responsaveis, ["ana", "bia"])
        self.assertTrue(item.envolve_usuario and item.papel == "Responsável pela ação")
        self.assertEqual(central.contar_ocorrencias(self.bia)["minhas"], 1)

    def test_redirecionar_mantem_historico(self):
        self._acao(self.admin, "nova_acao", texto="Trocar peça", responsavel=str(self.c_ana.pk))
        a1 = self._item(self.admin).plano[0]
        self.assertFalse(self._acao(self.ana, "redirecionar_acao", acao_id=a1.id, responsavel=str(self.c_bia.pk), texto="").ok)
        self.assertFalse(self._acao(self.ana, "redirecionar_acao", acao_id=a1.id, responsavel=str(self.c_ana.pk), texto="m").ok)
        self.assertTrue(self._acao(self.ana, "redirecionar_acao", acao_id=a1.id, responsavel=str(self.c_bia.pk), texto="Férias").ok)
        plano = self._item(self.admin).plano
        self.assertEqual([p.status for p in plano], ["REDIRECIONADA", "ABERTA"])
        self.assertEqual((plano[0].para, plano[1].de, plano[0].resultado), ("bia", "ana", "Férias"))
        self.assertEqual(plano[1].responsavel, "bia")
        self.assertEqual(central.contar_ocorrencias(self.ana)["minhas"], 0)
        self.assertEqual(central.contar_ocorrencias(self.bia)["minhas"], 1)

    def test_concluir_cancelar_e_bloqueio_de_encerramento(self):
        from django.contrib.auth.models import User

        comum = User.objects.create_user("comum", password="x")
        self._acao(self.admin, "nova_acao", texto="A", responsavel=str(self.c_ana.pk))
        aid = self._item(self.admin).plano[0].id
        r = self._acao(self.admin, "encerrar", texto="ok")
        self.assertFalse(r.ok)
        self.assertIn("ações em aberto", r.msg)
        self.assertFalse(self._acao(comum, "concluir_acao", acao_id=aid).ok)  # sem acesso à ocorrência
        self.assertTrue(self._acao(self.ana, "concluir_acao", acao_id=aid, texto="feito").ok)
        self.assertFalse(self._acao(self.ana, "concluir_acao", acao_id=aid).ok)  # já encerrada
        self._acao(self.admin, "nova_acao", texto="B", responsavel=str(self.c_bia.pk))
        bid = [p for p in self._item(self.admin).plano if p.status == "ABERTA"][0].id
        self.assertTrue(self._acao(self.admin, "cancelar_acao", acao_id=bid, texto="desnecessária").ok)
        self.assertTrue(self._acao(self.admin, "encerrar", texto="ok").ok)
        # em ocorrência encerrada não há mais ação nova
        self.assertFalse(self._acao(self.admin, "nova_acao", texto="C", responsavel=str(self.c_ana.pk)).ok)

    def test_acao_aparece_na_caixa_de_entrada(self):
        from shared.inbox import get_user_inbox_items

        self._acao(self.admin, "nova_acao", texto="Trocar peça", responsavel=str(self.c_ana.pk))
        itens = [i for i in get_user_inbox_items(self.ana) if i.module == "Ocorrências"]
        self.assertEqual(len(itens), 1)
        self.assertIn("Trocar peça", itens[0].description)

    def test_tela_exibe_plano_e_acoes(self):
        self._acao(self.admin, "nova_acao", texto="Trocar peça", responsavel=str(self.c_ana.pk))
        self.client.force_login(self.ana)
        resp = self.client.get(reverse("ocorrencias_central"))
        self.assertContains(resp, "data-plano-mount")          # o pop-up monta o widget do plano
        self.assertContains(resp, "shared/plano_acao.js")
        self.assertContains(resp, "0/1 ações concluídas")         # resumo de progresso no card


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OcorrenciaKpiTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)
        self.c_admin = colab(self.admin)
        self.c_ana = colab(self.ana)
        from kpi.models import Indicador

        self.ind = Indicador.objects.create(nome="Late Orders", meta=1, sentido="menor", periodicidade="mensal")
        self.client.force_login(self.admin)

    def _salvar(self, itens):
        import json

        return self.client.post(reverse("kpi:analise_salvar", args=[self.ind.pk]),
                                {"gran": "mensal", "data": "2026-10-01", "setor": "", "itens": json.dumps(itens)})

    def test_nota_ocorrencia_cria_acao_e_entra_na_central_sem_perder_estado(self):
        from kpi.models import AnaliseItem
        from shared.models import AcaoOcorrencia

        r = self._salvar([{"causa": "falta de peça", "notas": [
            {"tipo": "comentario", "texto": "só um comentário"},
            {"tipo": "ocorrencia", "texto": "comprar", "responsaveis": [self.c_ana.pk, self.c_admin.pk]}]}])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["o"], 1)
        nota = AnaliseItem.objects.get(tipo="ocorrencia")
        self.assertEqual(nota.pai.causa, "falta de peça")
        acao = AcaoOcorrencia.objects.get(origem="kpi", ocorrencia_id=nota.pk)
        self.assertEqual(acao.descricao, "comprar")
        self.assertEqual(set(acao.responsaveis.values_list("pk", flat=True)), {self.c_ana.pk, self.c_admin.pk})
        itens = central.listar_ocorrencias(self.ana, "abertas", "kpi")
        self.assertEqual(len(itens), 1)  # o comentário não vira ocorrência
        self.assertTrue(itens[0].envolve_usuario)
        self.assertIn("Late Orders", itens[0].titulo)
        self.assertEqual(itens[0].descricao, "comprar")
        self.assertIn(("Causa", "falta de peça"), itens[0].detalhes)

        # resolver na central (após concluir a ação) e re-salvar o card no painel não perde a resolução
        self.assertFalse(central.executar_acao(self.admin, itens[0].uid, "resolver", {"texto": "ok"}).ok)
        a = itens[0].plano[0]
        self.assertTrue(central.executar_acao(self.ana, itens[0].uid, "concluir_acao", {"acao_id": a.id}).ok)
        self.assertTrue(central.executar_acao(self.admin, itens[0].uid, "resolver", {"texto": "ok"}).ok)
        card = nota.pai
        r = self._salvar([{"id": card.pk, "causa": "falta de peça (editado)",
                           "notas": [{"tipo": "ocorrencia", "id": nota.pk, "texto": "comprar"}]}])
        self.assertEqual(r.status_code, 200, r.content)
        nota.refresh_from_db()
        card.refresh_from_db()
        self.assertEqual((nota.status, nota.resolucao, card.causa), ("RESOLVIDA", "ok", "falta de peça (editado)"))
        self.assertEqual(AcaoOcorrencia.objects.filter(origem="kpi", ocorrencia_id=nota.pk).count(), 1)

    def test_remover_nota_ou_card_limpa_plano(self):
        from kpi.models import AnaliseItem
        from shared.models import AcaoOcorrencia

        self._salvar([{"causa": "x", "notas": [{"tipo": "ocorrencia", "texto": "y", "responsaveis": [self.c_ana.pk]}]}])
        nota = AnaliseItem.objects.get(tipo="ocorrencia")
        self.assertEqual(AcaoOcorrencia.objects.count(), 1)
        card = nota.pai
        self._salvar([{"id": card.pk, "causa": "x", "notas": []}])  # nota removida
        self.assertFalse(AcaoOcorrencia.objects.exists())
        self.assertEqual(AnaliseItem.objects.count(), 1)
        self._salvar([{"id": card.pk, "causa": "x", "notas": [{"tipo": "ocorrencia", "texto": "z", "responsaveis": [self.c_ana.pk]}]}])
        self.assertEqual(AcaoOcorrencia.objects.count(), 1)
        self._salvar([])  # sem cards: tudo some
        self.assertFalse(AcaoOcorrencia.objects.exists())
        self.assertFalse(AnaliseItem.objects.exists())

    def test_ocorrencia_exige_descricao_e_nota_pode_mudar_de_card(self):
        from kpi.models import AnaliseItem
        from shared.models import AcaoOcorrencia

        self.assertEqual(self._salvar([{"causa": "x", "notas": [{"tipo": "ocorrencia", "texto": " "}]}]).status_code, 400)
        self._salvar([{"causa": "A", "notas": [{"tipo": "ocorrencia", "texto": "o1", "responsaveis": [self.c_ana.pk]}]}, {"causa": "B"}])
        nota = AnaliseItem.objects.get(tipo="ocorrencia")
        a, b = AnaliseItem.objects.filter(pai__isnull=True).order_by("ordem")
        # agrupar A e B: a nota (e seu plano) vai para o card que fica
        self._salvar([{"id": a.pk, "causa": "A\nB", "notas": [{"tipo": "ocorrencia", "id": nota.pk, "texto": "o1"}]}])
        nota.refresh_from_db()
        self.assertEqual(nota.pai_id, a.pk)
        self.assertEqual(AcaoOcorrencia.objects.filter(origem="kpi", ocorrencia_id=nota.pk).count(), 1)
        self.assertEqual(AnaliseItem.objects.filter(pai__isnull=True).count(), 1)

    def test_migracao_converte_analise_e_acao_antigas_em_notas(self):
        import importlib

        from django.apps import apps

        from kpi.models import AnaliseCausa, AnaliseItem
        from shared.models import AcaoOcorrencia

        reg = AnaliseCausa.objects.create(indicador=self.ind, granularidade="mensal", periodo=__import__("datetime").date(2026, 10, 1))
        rel = AnaliseItem.objects.create(registro=reg, causa="c1", analise="porque sim", acao="treinar")
        oc = AnaliseItem.objects.create(registro=reg, causa="c2", acao="comprar", tipo="ocorrencia", status="RESOLVIDA", resolucao="feito")
        AcaoOcorrencia.objects.create(origem="kpi", ocorrencia_id=oc.pk, descricao="comprar")
        importlib.import_module("kpi.migrations.0036_analise_item_notas_dados").converter(apps, None)
        nota_rel = AnaliseItem.objects.get(pai=rel)
        self.assertEqual((nota_rel.tipo, nota_rel.texto), ("comentario", "porque sim\nAção: treinar"))
        nota_oc = AnaliseItem.objects.get(pai=oc)
        self.assertEqual((nota_oc.tipo, nota_oc.texto, nota_oc.status, nota_oc.resolucao), ("ocorrencia", "comprar", "RESOLVIDA", "feito"))
        oc.refresh_from_db()
        self.assertEqual((oc.tipo, oc.status), ("comentario", "ABERTA"))
        self.assertTrue(AcaoOcorrencia.objects.filter(origem="kpi", ocorrencia_id=nota_oc.pk).exists())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PopupEFiltroAtrasoTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.c_admin = colab(self.admin)
        self.em_dia = OcorrenciaLaboratorio.objects.create(assunto="Em dia", detalhamento="d", criado_por=self.admin)
        self.atrasada = OcorrenciaLaboratorio.objects.create(assunto="Atrasada", detalhamento="d", criado_por=self.admin)
        self.client.force_login(self.admin)

    def _atrasar(self):
        from shared.models import AcaoOcorrencia

        a = AcaoOcorrencia.objects.create(
            origem="laboratorio", ocorrencia_id=self.atrasada.pk, descricao="X",
            prazo=date(2020, 1, 1), criado_por=self.admin)
        a.responsaveis.add(self.c_admin)

    def test_filtro_em_atraso(self):
        self._atrasar()
        url = reverse("ocorrencias_central")
        resp = self.client.get(url + "?aba=abertas")
        self.assertEqual(resp.context["total_vencidas"], 1)
        self.assertEqual(len(resp.context["itens"]), 2)
        resp = self.client.get(url + "?aba=abertas&atraso=1")
        self.assertEqual([i.titulo for i in resp.context["itens"]], ["Atrasada"])
        self.assertTrue(resp.context["atraso"])
        # o filtro não se aplica às encerradas
        self.assertFalse(self.client.get(url + "?aba=encerradas&atraso=1").context["atraso"])

    def test_popup_com_detalhe_e_abertura_automatica(self):
        self._atrasar()
        uid = f"laboratorio:{self.atrasada.pk}"
        resp = self.client.get(reverse("ocorrencias_central") + "?aba=abertas&abrir=" + uid)
        self.assertContains(resp, f'data-oc-abrir="{uid}"')       # card clicável
        self.assertContains(resp, f'<template data-oc-detalhe="{uid}"')  # conteúdo do pop-up
        self.assertContains(resp, 'id="ocDetalheModal"')
        self.assertContains(resp, "abrirDetalhe('laboratorio:%d')" % self.atrasada.pk)
        # uid desconhecido ou fora da lista não abre nada
        self.assertEqual(self.client.get(reverse("ocorrencias_central") + "?abrir=foo:1").context["abrir"], "")

    def test_acao_preserva_filtros_e_reabre_popup(self):
        resp = self.client.post(reverse("ocorrencias_acao"), {
            "uid": f"laboratorio:{self.em_dia.pk}", "acao": "anotar", "texto": "ok",
            "next_qs": "aba=abertas&origem=laboratorio&atraso=1&abrir=lixo&x=1"})
        self.assertEqual(
            resp["Location"],
            reverse("ocorrencias_central") + f"?aba=abertas&origem=laboratorio&atraso=1&abrir=laboratorio%3A{self.em_dia.pk}")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class VariosResponsaveisEApiTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", first_name="Ana", last_name="Souza", password="x", is_superuser=True, is_staff=True)
        self.bia = U.objects.create_user("bia", first_name="Bia", password="x", is_superuser=True, is_staff=True)
        self.inativo = U.objects.create_user("zeca", first_name="Zeca", password="x", is_active=False)
        self.c_admin = colab(self.admin)
        self.c_ana = colab(self.ana, "Ana Souza")
        self.c_bia = colab(self.bia, "Bia")
        self.c_inativo = colab(self.inativo, is_active=False)
        self.oc = OcorrenciaLaboratorio.objects.create(assunto="Falha", detalhamento="d", criado_por=self.admin)
        self.uid = f"laboratorio:{self.oc.pk}"
        self.client.force_login(self.admin)

    def _post(self, acao, **dados):
        return self.client.post(reverse("ocorrencias_api_plano_acao"), {"uid": self.uid, "acao": acao, **dados})

    def test_busca_ajax_nos_colaboradores(self):
        from rh.models import Colaborador

        Colaborador.objects.create(matricula="900", nome_completo="Beatriz Camargo Lima")  # sem usuário: também é listado
        url = reverse("ocorrencias_api_usuarios")
        res = self.client.get(url, {"q": "camargo"}).json()["results"]
        self.assertEqual([(r["nome"], r["sem_usuario"]) for r in res], [("Beatriz Camargo Lima", True)])
        self.assertIn("sem usuário", res[0]["usuario"])
        self.assertEqual([r["id"] for r in self.client.get(url, {"q": "ana"}).json()["results"]], [self.c_ana.pk])
        self.assertEqual(len(self.client.get(url, {"q": "a s"}).json()["results"]), 1)   # todos os termos
        self.assertEqual([r["id"] for r in self.client.get(url, {"q": "900"}).json()["results"]], [res[0]["id"]])  # matrícula
        self.assertEqual(self.client.get(url, {"q": "zeca"}).json()["results"], [])      # colaborador inativo fora
        # modo "usuario": só quem tem login, devolvendo o id do usuário (telas que ainda atribuem a usuários)
        res = self.client.get(url, {"q": "ana", "modo": "usuario"}).json()["results"]
        self.assertEqual([r["id"] for r in res], [self.ana.pk])
        self.assertEqual(self.client.get(url, {"q": "camargo", "modo": "usuario"}).json()["results"], [])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)  # exige login

    def test_responsavel_sem_usuario_recebe_acao_mas_nao_age(self):
        from rh.models import Colaborador

        sem = Colaborador.objects.create(matricula="901", nome_completo="Sem Login")
        r = self._post("nova_acao", texto="Verificar", responsaveis=[sem.pk, self.c_ana.pk])
        self.assertEqual(r.status_code, 200, r.content)
        acao = r.json()["plano"]["acoes"][0]
        self.assertEqual([x["nome"] for x in acao["responsaveis"]], ["Ana Souza", "Sem Login"])
        self.assertEqual(central.contar_ocorrencias(self.ana)["minhas"], 1)

    def test_acao_com_varios_responsaveis_pela_api(self):
        r = self._post("nova_acao", texto="Trocar peça", responsaveis=[self.c_ana.pk, self.c_bia.pk], prazo="")
        self.assertEqual(r.status_code, 200, r.content)
        acao = r.json()["plano"]["acoes"][0]
        self.assertEqual([x["nome"] for x in acao["responsaveis"]], ["Ana Souza", "Bia"])
        for u in (self.ana, self.bia):
            self.assertEqual(central.contar_ocorrencias(u)["minhas"], 1)
        # qualquer um dos responsáveis conclui
        r = self.client.post(reverse("ocorrencias_api_plano_acao"), {"uid": self.uid, "acao": "concluir_acao", "acao_id": acao["id"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["plano"]["acoes"][0]["status"], "CONCLUIDA")

    def test_responsavel_obrigatorio_e_redirecionar_para_novo_grupo(self):
        self.assertEqual(self._post("nova_acao", texto="x").status_code, 400)
        self.assertEqual(self._post("nova_acao", texto="x", responsaveis=[self.c_inativo.pk]).status_code, 400)
        self._post("nova_acao", texto="x", responsaveis=[self.c_ana.pk, self.c_bia.pk])
        aid = central.plano_json(self.admin, "laboratorio", self.oc.pk)["acoes"][0]["id"]
        # mesmo grupo: recusado; grupo diferente: redireciona e preserva o histórico
        r = self._post("redirecionar_acao", acao_id=aid, texto="m", responsaveis=[self.c_bia.pk, self.c_ana.pk])
        self.assertEqual(r.status_code, 400)
        r = self._post("redirecionar_acao", acao_id=aid, texto="Férias", responsaveis=[self.c_admin.pk, self.c_bia.pk])
        self.assertEqual(r.status_code, 200, r.content)
        acoes = r.json()["plano"]["acoes"]
        self.assertEqual([a["status"] for a in acoes], ["REDIRECIONADA", "ABERTA"])
        self.assertEqual(acoes[0]["para"], "admin, Bia")
        self.assertEqual(acoes[1]["de"], "Ana Souza, Bia")

    def test_api_do_plano_respeita_acesso_e_ocorrencia_encerrada(self):
        from django.contrib.auth.models import User

        url = reverse("ocorrencias_api_plano", args=["laboratorio", self.oc.pk])
        self.assertTrue(self.client.get(url).json()["pode_criar"])
        self.assertEqual(self.client.get(reverse("ocorrencias_api_plano", args=["laboratorio", 99999])).status_code, 404)
        self.assertEqual(self.client.get(reverse("ocorrencias_api_plano", args=["xyz", 1])).status_code, 404)
        self.assertEqual(self._post("encerrar", texto="x").status_code, 400)  # só ações do plano pela API
        central.executar_acao(self.admin, self.uid, "encerrar", {"texto": "ok"})
        self.assertFalse(self.client.get(url).json()["pode_criar"])
        self.client.force_login(User.objects.create_user("comum", password="x"))
        self.assertEqual(self.client.get(url).status_code, 404)  # sem acesso à origem


class MigracaoResponsaveisTests(TransactionTestCase):
    """0002: o responsável único anterior vira o primeiro da lista de responsáveis da ação."""

    def test_copia_responsavel_antigo(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        U = get_user_model()
        executor = MigrationExecutor(connection)
        if ("shared", "0001_initial") not in executor.loader.graph.nodes:
            self.skipTest("migrações desativadas nesta configuração de teste (rode com config.settings)")
        antes, depois = [("shared", "0001_initial")], [("shared", "0002_acaoocorrencia_responsaveis")]
        executor.migrate(antes)
        try:
            AcaoAntiga = executor.loader.project_state(antes).apps.get_model("shared", "AcaoOcorrencia")
            u = U.objects.create_user("ana", password="x")
            AcaoAntiga.objects.create(origem="laboratorio", ocorrencia_id=1, descricao="d", responsavel_id=u.pk)
            AcaoAntiga.objects.create(origem="laboratorio", ocorrencia_id=2, descricao="sem responsável")
            executor = MigrationExecutor(connection)
            executor.migrate(depois)
            Acao = executor.loader.project_state(depois).apps.get_model("shared", "AcaoOcorrencia")
            self.assertEqual(list(Acao.objects.get(ocorrencia_id=1).responsaveis.values_list("pk", flat=True)), [u.pk])
            self.assertEqual(Acao.objects.get(ocorrencia_id=2).responsaveis.count(), 0)
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


class MigracaoColaboradoresTests(TransactionTestCase):
    """0004: responsáveis (usuários) viram os colaboradores vinculados; usuário sem colaborador não tem equivalente."""

    def test_usuarios_viram_colaboradores(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        U = get_user_model()
        executor = MigrationExecutor(connection)
        if ("shared", "0003_comentarioacao") not in executor.loader.graph.nodes:
            self.skipTest("migrações desativadas nesta configuração de teste (rode com config.settings)")
        antes, depois = [("shared", "0003_comentarioacao")], [("shared", "0004_responsaveis_colaboradores")]
        executor.migrate(antes)
        try:
            Antiga = executor.loader.project_state(antes).apps.get_model("shared", "AcaoOcorrencia")
            ana, solto = U.objects.create_user("ana", password="x"), U.objects.create_user("solto", password="x")
            c_ana = colab(ana, "Ana Souza")
            a = Antiga.objects.create(origem="laboratorio", ocorrencia_id=1, descricao="d")
            a.responsaveis.add(ana.pk, solto.pk)
            executor = MigrationExecutor(connection)
            executor.migrate(depois)
            Acao = executor.loader.project_state(depois).apps.get_model("shared", "AcaoOcorrencia")
            self.assertEqual(list(Acao.objects.get(ocorrencia_id=1).responsaveis.values_list("pk", flat=True)), [c_ana.pk])
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SemearAcoesAuditoriaTests(TestCase):
    """0005: ação, prazo e responsáveis antigos de uma ocorrência de Auditoria viram a 1ª ação do plano."""

    def test_semeia_primeira_acao(self):
        from importlib import import_module

        from django.apps import apps

        from auditoria.models import ComentarioRespostaAuditoria as C, ModeloAuditoria, PerguntaAuditoria
        from shared.models import AcaoOcorrencia

        U = get_user_model()
        admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        ana = U.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)
        c_ana = colab(ana, "Ana Souza")
        modelo = ModeloAuditoria.objects.create(nome="MOD", objeto_auditoria="o", periodicidade="MENSAL")
        perg = PerguntaAuditoria.objects.create(modelo=modelo, pergunta="Perg", ordem=1, tipo_resposta="SIM_NAO")

        def nova(**kw):
            return C.objects.create(pergunta=perg, autor=admin, texto="falha", requer_tratativa=True,
                                    data_referencia=date.today(), **kw)

        com = nova(acao="Atualizar o formulário", prazo=date(2026, 11, 6))
        com.responsaveis.add(c_ana)
        so_texto = nova()                                   # sem ação nem responsável: nada a semear
        resolvida = nova(acao="x", status="RESOLVIDA")       # encerrada: não semeia
        import_module("shared.migrations.0005_semear_acoes_auditoria").semear(apps, None)
        import_module("shared.migrations.0005_semear_acoes_auditoria").semear(apps, None)  # idempotente
        a = AcaoOcorrencia.objects.get(origem="auditoria", ocorrencia_id=com.pk)
        self.assertEqual((a.descricao, a.prazo, a.criado_por_id), ("Atualizar o formulário", date(2026, 11, 6), admin.pk))
        self.assertEqual(list(a.responsaveis.all()), [c_ana])
        self.assertEqual(AcaoOcorrencia.objects.count(), 1)
        item = next(i for i in central.listar_ocorrencias(ana, "abertas") if i.uid == f"auditoria:{com.pk}")
        self.assertEqual((len(item.plano), item.responsaveis, item.envolve_usuario), (1, ["Ana Souza"], True))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ComentariosDaAcaoTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", first_name="Ana", password="x", is_superuser=True, is_staff=True)
        self.c_admin = colab(self.admin)
        self.c_ana = colab(self.ana)
        self.oc = OcorrenciaLaboratorio.objects.create(assunto="Falha", detalhamento="d", criado_por=self.admin)
        self.uid = f"laboratorio:{self.oc.pk}"
        self.client.force_login(self.admin)
        self.client.post(reverse("ocorrencias_api_plano_acao"), {
            "uid": self.uid, "acao": "nova_acao", "texto": "Trocar peça", "responsaveis": [self.c_ana.pk]})
        self.aid = central.plano_json(self.admin, "laboratorio", self.oc.pk)["acoes"][0]["id"]

    def _comentar(self, texto):
        return self.client.post(reverse("ocorrencias_api_plano_acao"), {
            "uid": self.uid, "acao": "comentar_acao", "acao_id": self.aid, "texto": texto})

    def test_varios_comentarios_na_acao(self):
        self.assertEqual(self._comentar("Qual peça exatamente?").status_code, 200)
        self.client.force_login(self.ana)
        r = self._comentar("A do lote 7.")
        self.assertEqual(r.status_code, 200, r.content)
        coments = r.json()["plano"]["acoes"][0]["comentarios"]
        self.assertEqual([c["texto"] for c in coments], ["Qual peça exatamente?", "A do lote 7."])
        self.assertEqual(coments[1]["autor"], "ana")

    def test_comentario_vazio_recusado_e_vale_em_acao_encerrada(self):
        self.assertEqual(self._comentar("  ").status_code, 400)
        self.client.post(reverse("ocorrencias_api_plano_acao"), {"uid": self.uid, "acao": "concluir_acao", "acao_id": self.aid})
        self.assertEqual(self._comentar("Obrigado").status_code, 200)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class UnificacaoDeOcorrenciasTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)
        self.c_admin, self.c_ana = colab(self.admin), colab(self.ana)
        self.m1, self.m2, self.m3 = (
            OcorrenciaInstrumento.objects.create(tipo="AVARIA", descricao=f"quebrou {n}", usuario_responsavel=self.admin)
            for n in (1, 2, 3))
        self.lab = OcorrenciaLaboratorio.objects.create(assunto="Lab", detalhamento="d", criado_por=self.admin)

    def _uids(self, user=None):
        return [i.uid for i in central.listar_ocorrencias(user or self.admin, "abertas")]

    def test_unificadas_somem_da_lista_e_aparecem_na_principal(self):
        r = central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk, self.m3.pk])
        self.assertTrue(r.ok, r.msg)
        self.assertEqual(sorted(u for u in self._uids() if u.startswith("metrologia")), [f"metrologia:{self.m1.pk}"])
        principal = next(i for i in central.listar_ocorrencias(self.admin, "abertas") if i.uid == f"metrologia:{self.m1.pk}")
        self.assertEqual(sorted(u["uid"] for u in principal.unificadas), [f"metrologia:{self.m2.pk}", f"metrologia:{self.m3.pk}"])
        self.assertEqual(central.contar_ocorrencias(self.admin)["abertas"], 2)  # principal + laboratório

    def test_exige_mesma_origem_e_ocorrencias_em_aberto(self):
        self.assertFalse(central.unificar(self.admin, "metrologia", self.m1.pk, [self.lab.pk]).ok)  # outro id inexistente nesta origem
        self.assertFalse(central.unificar(self.admin, "metrologia", self.m1.pk, []).ok)
        self.assertFalse(central.unificar(self.admin, "metrologia", self.m1.pk, [self.m1.pk]).ok)
        central.executar_acao(self.admin, f"metrologia:{self.m2.pk}", "encerrar", {})
        self.assertFalse(central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk]).ok)  # encerrada
        sem = get_user_model().objects.create_user("sem", password="x")
        self.assertFalse(central.unificar(sem, "metrologia", self.m1.pk, [self.m3.pk]).ok)  # sem acesso

    def test_acoes_das_unificadas_vao_para_o_plano_da_principal(self):
        central.executar_acao(self.admin, f"metrologia:{self.m2.pk}", "nova_acao",
                              {"texto": "Enviar para calibrar", "responsavel": str(self.c_ana.pk)})
        self.assertTrue(central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk]).ok)
        principal = next(i for i in central.listar_ocorrencias(self.ana, "abertas") if i.uid == f"metrologia:{self.m1.pk}")
        self.assertEqual([p.descricao for p in principal.plano], ["Enviar para calibrar"])
        self.assertTrue(principal.envolve_usuario)
        # uma única ação nova atende a todas
        self.assertTrue(central.executar_acao(self.admin, f"metrologia:{self.m1.pk}", "nova_acao",
                                              {"texto": "Reagendar", "responsavel": str(self.c_admin.pk)}).ok)
        # tratar pela unificada é recusado
        r = central.executar_acao(self.admin, f"metrologia:{self.m2.pk}", "nova_acao",
                                  {"texto": "x", "responsavel": str(self.c_admin.pk)})
        self.assertFalse(r.ok)
        self.assertIn("unificada", r.msg)

    def test_encerrar_e_reabrir_a_principal_vale_para_todas(self):
        central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk, self.m3.pk])
        r = central.executar_acao(self.admin, f"metrologia:{self.m1.pk}", "encerrar", {})
        self.assertTrue(r.ok)
        self.assertIn("2 ocorrência(s) unificada(s)", r.msg)
        for m in (self.m1, self.m2, self.m3):
            m.refresh_from_db()
            self.assertEqual(m.status, "ENCERRADA")
        self.assertTrue(central.executar_acao(self.admin, f"metrologia:{self.m1.pk}", "reabrir", {}).ok)
        for m in (self.m1, self.m2, self.m3):
            m.refresh_from_db()
            self.assertEqual(m.status, "ABERTA")
        # encerradas também ficam agrupadas na principal
        central.executar_acao(self.admin, f"metrologia:{self.m1.pk}", "encerrar", {})
        self.assertEqual([i.uid for i in central.listar_ocorrencias(self.admin, "encerradas")], [f"metrologia:{self.m1.pk}"])

    def test_separar_devolve_a_ocorrencia_a_lista(self):
        central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk])
        self.assertNotIn(f"metrologia:{self.m2.pk}", self._uids())
        self.assertTrue(central.separar(self.admin, "metrologia", self.m2.pk).ok)
        self.assertIn(f"metrologia:{self.m2.pk}", self._uids())
        self.assertFalse(central.separar(self.admin, "metrologia", self.m2.pk).ok)

    def test_unificar_uma_principal_leva_as_unificadas_dela(self):
        central.unificar(self.admin, "metrologia", self.m2.pk, [self.m3.pk])
        self.assertTrue(central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk]).ok)
        principal = next(i for i in central.listar_ocorrencias(self.admin, "abertas") if i.uid == f"metrologia:{self.m1.pk}")
        self.assertEqual(len(principal.unificadas), 2)
        self.assertFalse(central.unificar(self.admin, "metrologia", self.m3.pk, [self.m1.pk]).ok)  # m3 já é unificada

    def test_excluir_a_principal_na_origem_desfaz_o_vinculo(self):
        central.unificar(self.admin, "metrologia", self.m1.pk, [self.m2.pk])
        central.limpar_acoes("metrologia", [self.m1.pk])
        self.assertIn(f"metrologia:{self.m2.pk}", self._uids())

    def test_telas_de_unificar_e_separar(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("ocorrencias_unificar"), {
            "uids": [f"metrologia:{self.m1.pk}", f"metrologia:{self.m2.pk}"], "principal": f"metrologia:{self.m1.pk}",
            "next_qs": "aba=abertas"})
        self.assertEqual(r.status_code, 302)
        self.assertIn(f"abrir=metrologia%3A{self.m1.pk}", r["Location"])
        resp = self.client.get(reverse("ocorrencias_central"), {"aba": "abertas"})
        self.assertContains(resp, "conta como 1 de 2 ocorrências")
        self.assertContains(resp, "data-oc-sel data-uid=", count=3)  # principal, m3 e laboratório (a unificada some)
        # origens misturadas são recusadas
        r = self.client.post(reverse("ocorrencias_unificar"), {
            "uids": [f"metrologia:{self.m3.pk}", f"laboratorio:{self.lab.pk}"], "principal": f"metrologia:{self.m3.pk}"})
        self.assertEqual(r.status_code, 302)
        from shared.models import UnificacaoOcorrencia
        self.assertEqual(UnificacaoOcorrencia.objects.count(), 1)
        r = self.client.post(reverse("ocorrencias_separar"), {"uid": f"metrologia:{self.m2.pk}", "principal": f"metrologia:{self.m1.pk}"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(UnificacaoOcorrencia.objects.count(), 0)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class CitacoesEmComentariosTests(TestCase):
    def setUp(self):
        cache.clear()
        U = get_user_model()
        self.admin = U.objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.ana = U.objects.create_user("ana", password="x", is_superuser=True, is_staff=True)
        self.sem = U.objects.create_user("semacesso", password="x")
        self.c_admin, self.c_ana = colab(self.admin, "Admin Silva"), colab(self.ana, "Ana Souza")
        colab(self.sem, "Sem Acesso")
        self.oc = OcorrenciaLaboratorio.objects.create(assunto="Falha", detalhamento="d", criado_por=self.admin)
        self.uid = f"laboratorio:{self.oc.pk}"
        central.executar_acao(self.admin, self.uid, "nova_acao", {"texto": "Agir", "responsavel": str(self.c_admin.pk)})
        from shared.models import AcaoOcorrencia
        self.acao = AcaoOcorrencia.objects.get()

    def _comentar(self, texto, mencoes):
        return central.executar_acao(self.admin, self.uid, "comentar_acao",
                                     {"texto": texto, "acao_id": self.acao.pk, "mencoes": [str(m) for m in mencoes]})

    def _alertas(self, user):
        from shared.inbox import get_user_inbox_items
        return [i for i in get_user_inbox_items(user) if i.id.startswith("mencao_ocorrencia_")]

    def test_citacao_gera_alerta_e_some_ao_abrir_a_ocorrencia(self):
        r = self._comentar("@Ana Souza veja isto", [self.ana.pk])
        self.assertTrue(r.ok)
        self.assertIn("Citou: Ana Souza", r.msg)
        alertas = self._alertas(self.ana)
        self.assertEqual(len(alertas), 1)
        self.assertIn("Admin Silva citou você", alertas[0].title)
        self.assertIn(f"abrir={self.uid}", alertas[0].url)
        self.assertEqual(self._alertas(self.admin), [])
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(reverse("ocorrencias_central"), {"aba": "abertas", "abrir": self.uid}).status_code, 200)
        self.assertEqual(self._alertas(self.ana), [])

    def test_quem_nao_tem_acesso_nao_e_avisado_e_citacao_apagada_do_texto_e_ignorada(self):
        r = self._comentar("@Sem Acesso olha", [self.sem.pk])
        self.assertTrue(r.ok)
        self.assertIn("Sem acesso", r.msg)
        self.assertEqual(self._alertas(self.sem), [])
        self._comentar("sem citar ninguém", [self.ana.pk])  # id enviado, mas "@Ana Souza" não está no texto
        self.assertEqual(self._alertas(self.ana), [])
        self._comentar("@Admin Silva eu mesmo", [self.admin.pk])  # não cita a si mesmo
        self.assertEqual(self._alertas(self.admin), [])

    def test_plano_json_traz_as_mencoes_do_comentario(self):
        self._comentar("@Ana Souza veja", [self.ana.pk])
        plano = central.plano_json(self.admin, "laboratorio", self.oc.pk)
        self.assertEqual(plano["acoes"][0]["comentarios"][0]["mencoes"], ["Ana Souza"])


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class UnificadasContamComoUmaTests(TestCase):
    """Grupo unificado = uma ocorrência só (selo "N RNC", caixa de entrada), com as informações de todas na principal."""

    def setUp(self):
        cache.clear()
        from metrologia.models import Instrumento

        self.admin = get_user_model().objects.create_user("admin", password="x", is_superuser=True, is_staff=True)
        self.inst = Instrumento.objects.create(tag="AN-02", descricao="Analisador")
        self.ocs = [OcorrenciaInstrumento.objects.create(instrumento=self.inst, tipo="CALIBRACAO", descricao=f"RNC {n}",
                                                         usuario_responsavel=self.admin) for n in (1, 2, 3)]

    def test_selo_de_rnc_e_inbox_contam_o_grupo_uma_vez(self):
        from metrologia.models import Instrumento
        from shared.inbox import get_user_inbox_items
        from shared.ocorrencias import sem_unificadas

        antes = [i for i in get_user_inbox_items(self.admin) if i.module == "Metrologia" and "ocorr" in i.id.lower()]
        central.unificar(self.admin, "metrologia", self.ocs[0].pk, [self.ocs[1].pk, self.ocs[2].pk])
        cache.clear()
        depois = [i for i in get_user_inbox_items(self.admin) if i.module == "Metrologia" and "ocorr" in i.id.lower()]
        self.assertEqual(len(antes) - len(depois), 2)
        self.assertEqual(sem_unificadas("metrologia", OcorrenciaInstrumento.objects.filter(status="ABERTA")).count(), 1)

    def test_principal_traz_as_informacoes_e_o_codigo_do_grupo(self):
        central.unificar(self.admin, "metrologia", self.ocs[0].pk, [self.ocs[1].pk, self.ocs[2].pk])
        principal = OcorrenciaInstrumento.objects.get(pk=self.ocs[0].pk)
        self.assertEqual([u.descricao for u in principal.unificadas], ["RNC 2", "RNC 3"])
        self.assertEqual(principal.codigo_unificacao, f"UNI-MET-{self.ocs[0].pk:04d}")
        self.assertEqual(OcorrenciaInstrumento.objects.get(pk=self.ocs[1].pk).codigo_unificacao, "")
        item = next(i for i in central.listar_ocorrencias(self.admin, "abertas") if i.uid == f"metrologia:{self.ocs[0].pk}")
        self.assertEqual(item.codigo_unificacao, principal.codigo_unificacao)

    def test_telas_da_metrologia_mostram_um_rnc_e_o_conteudo_das_tres(self):
        central.unificar(self.admin, "metrologia", self.ocs[0].pk, [self.ocs[1].pk, self.ocs[2].pk])
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("modulo_metrologia"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "1 RNC")
        self.assertNotContains(resp, "3 RNC")
        self.assertContains(resp, "Ocorrências unificadas (2)")
        self.assertContains(resp, "RNC 3")
