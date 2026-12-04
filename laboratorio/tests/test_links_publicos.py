from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from laboratorio import cf_retrabalho as cf
from laboratorio import hc_rendimento as hc
from laboratorio.models import LinkPublico, RendimentoHCRegistro, RetrabalhoCFRegistro


class LinkPublicoTests(TestCase):
    def setUp(self):
        hc.garantir_padroes()
        cf.garantir_padroes()
        RendimentoHCRegistro.objects.create(data=date(2026, 12, 1), qtd_lentes=100, qtd_retrabalho=4)
        self.hc = LinkPublico.objects.create(tela="hc", rotulo="TV")
        self.cf = LinkPublico.objects.create(tela="cf", atualizar_minutos=0)

    def url(self, link):
        return reverse("laboratorio:publico_dashboard", args=[link.token])

    def test_token_gerado_e_unico(self):
        self.assertGreaterEqual(len(self.hc.token), 40)
        self.assertNotEqual(self.hc.token, self.cf.token)

    def test_acesso_anonimo_somente_leitura(self):
        r = self.client.get(self.url(self.hc))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertNotIn("Novo lançamento", html)
        self.assertNotIn(reverse("laboratorio:hc_registros"), html)
        self.assertIn("somente leitura", html)
        self.assertIn("noindex", r["X-Robots-Tag"])
        self.assertEqual(r["Referrer-Policy"], "no-referrer")
        self.assertIn("window.location.reload", html)  # atualização automática (5 min)
        self.assertIn("* 60 * 1000", html)

    def test_atualizacao_desligada(self):
        self.assertNotIn("window.location.reload", self.client.get(self.url(self.cf)).content.decode())

    def test_filtros_funcionam(self):
        r = self.client.get(self.url(self.hc), {"aba": "motivo", "inicio": "2026-12-01", "fim": "2026-12-31"})
        self.assertEqual(r.context["aba"], "motivo")

    def test_abas_de_colaborador_ocultas(self):
        r = self.client.get(self.url(self.hc), {"aba": "colaborador"})
        self.assertEqual(r.context["aba"], "consolidado")
        self.assertNotIn("colaborador", [a[0] for a in r.context["abas"]])
        r = self.client.get(self.url(self.hc), {"aba": "diaria", "data": "2026-12-01"})
        self.assertNotIn("Por colaborador", r.content.decode())
        for aba in ("colaborador", "cxt"):
            r = self.client.get(self.url(self.cf), {"aba": aba})
            self.assertEqual(r.context["aba"], "geral")
            self.assertTrue({"colaborador", "cxt"}.isdisjoint(a[0] for a in r.context["abas"]))

    def test_revogado_e_invalido_dao_404(self):
        self.assertEqual(self.client.get(reverse("laboratorio:publico_dashboard", args=["nao-existe"])).status_code, 404)
        self.hc.ativo = False
        self.hc.save()
        self.assertEqual(self.client.get(self.url(self.hc)).status_code, 404)

    def test_so_leitura_e_contabiliza_acesso(self):
        self.assertEqual(self.client.post(self.url(self.hc)).status_code, 405)
        self.client.get(self.url(self.hc))
        self.hc.refresh_from_db()
        self.assertEqual(self.hc.acessos, 1)
        self.assertIsNotNone(self.hc.ultimo_acesso)

    def test_token_nao_abre_telas_de_edicao(self):
        for nome in ("hc_registros", "hc_registro_create", "hc_config_campos", "cf_registros", "cf_importar"):
            r = self.client.get(reverse(f"laboratorio:{nome}"))
            self.assertEqual(r.status_code, 302)
            self.assertIn("login", r["Location"])

    def test_gestao_exige_permissao(self):
        U = get_user_model()
        comum = U.objects.create_user("comum", "c@c.com", "x")
        self.client.force_login(comum)
        self.assertEqual(self.client.get(reverse("laboratorio:links_publicos")).status_code, 403)
        adm = U.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(adm)
        r = self.client.get(reverse("laboratorio:links_publicos"))
        self.assertContains(r, self.hc.token)
        self.client.post(reverse("laboratorio:link_publico_criar"), {"tela": "cf", "rotulo": "X", "atualizar_minutos": "10"})
        novo = LinkPublico.objects.get(rotulo="X")
        self.assertEqual((novo.tela, novo.atualizar_minutos, novo.criado_por), ("cf", 10, adm))
        self.client.post(reverse("laboratorio:link_publico_acao", args=[novo.pk]), {"acao": "revogar"})
        novo.refresh_from_db()
        self.assertFalse(novo.ativo)
        self.client.post(reverse("laboratorio:link_publico_acao", args=[novo.pk]), {"acao": "excluir"})
        self.assertFalse(LinkPublico.objects.filter(pk=novo.pk).exists())

    def test_dashboard_logado_continua_completo(self):
        adm = get_user_model().objects.create_superuser("adm2", "a@a.com", "x")
        self.client.force_login(adm)
        html = self.client.get(reverse("laboratorio:hc_dashboard")).content.decode()
        self.assertIn("Novo lançamento", html)
        self.assertIn("Link público", html)
        self.assertIn("colaborador", [a[0] for a in self.client.get(reverse("laboratorio:cf_dashboard")).context["abas"]])
