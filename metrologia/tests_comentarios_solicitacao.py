from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from metrologia.models import ComentarioSolicitacao, MencaoSolicitacao, SolicitacaoCotacao
from shared.inbox import get_user_inbox_items


class ComentariosSolicitacaoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.autor = User.objects.create_user("autor", password="p", is_staff=True)
        self.ana = User.objects.create_user("ana", password="p", first_name="Ana", last_name="Souza", is_staff=True)
        self.fora = User.objects.create_user("fora", password="p", first_name="Beto", last_name="Lima")
        self.sol = SolicitacaoCotacao.objects.create()
        self.url = reverse("metrologia:solicitacao_detail", args=[self.sol.pk])
        self.client.force_login(self.autor)

    def _comentar(self, texto, *usuarios):
        return self.client.post(reverse("metrologia:solicitacao_comentar", args=[self.sol.pk]),
                                {"texto": texto, "mencoes": [u.pk for u in usuarios]}, follow=True)

    def _citacoes(self, user):
        return [i for i in get_user_inbox_items(user) if i.id.startswith("mencao_solicitacao_")]

    def test_comenta_e_destaca_a_citacao(self):
        resp = self._comentar("Olá @Ana Souza, veja <b>isto</b>", self.ana)
        self.assertContains(resp, '<span class="pa-mencao">@Ana Souza</span>', html=True)
        self.assertContains(resp, "&lt;b&gt;isto&lt;/b&gt;")
        self.assertEqual(MencaoSolicitacao.objects.get().usuario, self.ana)

    def test_alerta_some_quando_a_pessoa_abre_a_solicitacao(self):
        self.assertEqual(self._citacoes(self.ana), [])   # já deixa a inbox dela em cache
        self._comentar("@Ana Souza confira", self.ana)
        self.assertEqual(self._citacoes(self.ana)[0].url, self.url + "#comentarios")
        self.client.force_login(self.ana)
        self.client.get(self.url)
        self.assertEqual(self._citacoes(self.ana), [])

    def test_citacao_apagada_do_texto_nao_avisa(self):
        self._comentar("sem ninguém", self.ana)
        self.assertFalse(MencaoSolicitacao.objects.exists())

    def test_sem_acesso_nao_e_avisado(self):
        resp = self._comentar("@Beto Lima veja", self.fora)
        self.assertContains(resp, "Sem acesso à solicitação")
        self.assertFalse(MencaoSolicitacao.objects.exists())

    def test_comentario_vazio_e_usuario_sem_acesso(self):
        self._comentar("   ")
        self.client.force_login(self.fora)
        resp = self.client.post(reverse("metrologia:solicitacao_comentar", args=[self.sol.pk]), {"texto": "oi"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(ComentarioSolicitacao.objects.exists())
