from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from boards.models import Board, BoardColumn, BoardLabel, BoardSubSection, Card, ChecklistItem
from rh.models import Colaborador


class BoardDetailConsultasTests(TestCase):
    """A tela do quadro não pode fazer consultas por cartão (etiquetas, sub-sessão, responsáveis, checklist)."""

    def setUp(self):
        self.user = User.objects.create_superuser("board.admin", "b@example.com", "x")
        self.client.force_login(self.user)
        self.colab = Colaborador.objects.create(nome_completo="Dono", matricula="B0", cargo="Op")
        self.board = Board.objects.create(nome="Quadro", criado_por=self.colab, todos_colaboradores=True)
        self.col_a = BoardColumn.objects.create(quadro=self.board, nome="A Fazer", ordem=0)
        self.col_b = BoardColumn.objects.create(quadro=self.board, nome="Em andamento", ordem=1)
        self.col_c = BoardColumn.objects.create(quadro=self.board, nome="Concluído", ordem=2)
        self.sub = BoardSubSection.objects.create(coluna=self.col_a, nome="Sub")
        self.etq = BoardLabel.objects.create(quadro=self.board, nome="Urgente")

    def _cartoes(self, n):
        for i in range(n):
            c = Card.objects.create(coluna=self.col_a if i % 2 else self.col_b, titulo=f"T{i}",
                                    subsecao=self.sub if i % 2 else None)
            c.responsaveis.add(self.colab)
            c.etiquetas.add(self.etq)
            ChecklistItem.objects.create(cartao=c, descricao="x")

    def _consultas(self):
        url = reverse("boards:board_detail", args=[self.board.id])
        self.client.get(url)  # aquece caches
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        return len(ctx.captured_queries)

    def test_consultas_nao_crescem_com_o_numero_de_cartoes(self):
        self._cartoes(2)
        poucas = self._consultas()
        self._cartoes(20)
        muitas = self._consultas()
        self.assertEqual(poucas, muitas)

