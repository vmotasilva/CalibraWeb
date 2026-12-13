# -*- coding: utf-8 -*-
"""O filtro de status feito no banco precisa dar o mesmo resultado da property status_treinamento."""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from organization.models import Setor
from procedures.models import Procedimento, RegistroTreinamento
from procedures.utils.status_filters import filtrar_por_status_treinamento
from rh.models import Colaborador


class FiltroStatusTreinamentoTest(TestCase):
    def setUp(self):
        setor = Setor.objects.create(nome="Setor ST")
        self.colab = Colaborador.objects.create(
            matricula="ST1", nome_completo="Fulano ST", setor=setor, turno="TURNO_1", is_active=True)
        aprovado = Procedimento.objects.create(
            codigo="PRO.ST.1", nome="Com aprovacao", data_aprovacao=date(2026, 6, 1))
        sem_aprov = Procedimento.objects.create(codigo="PRO.ST.2", nome="Sem aprovacao")
        casos = [
            (aprovado, date(2026, 7, 1)),   # OK: depois da aprovação
            (aprovado, date(2026, 6, 1)),   # OK: no dia da aprovação
            (aprovado, date(2026, 1, 1)),   # PENDENTE: antes da aprovação
            (aprovado, None),               # NAO_INICIADO
            (sem_aprov, date(2026, 1, 1)),  # OK: sem aprovação cadastrada
            (sem_aprov, None),              # NAO_INICIADO
        ]
        for proc, data in casos:
            RegistroTreinamento.objects.create(
                colaborador=self.colab, procedimento=proc, tipo="PROCEDIMENTO", data_treinamento=data)

    def _ids_por_property(self, aceita):
        qs = RegistroTreinamento.objects.select_related("procedimento")
        return {r.id for r in qs if r.status_treinamento in aceita}

    def _ids_no_banco(self, status, **kw):
        qs = filtrar_por_status_treinamento(RegistroTreinamento.objects.all(), status, **kw)
        return set(qs.values_list("id", flat=True))

    def test_ok(self):
        self.assertEqual(self._ids_no_banco("OK"), self._ids_por_property({"OK"}))
        self.assertEqual(len(self._ids_no_banco("OK")), 3)

    def test_pendente_inclui_nao_iniciado(self):
        self.assertEqual(self._ids_no_banco("PENDENTE"), self._ids_por_property({"PENDENTE", "NAO_INICIADO"}))
        self.assertEqual(len(self._ids_no_banco("PENDENTE")), 3)

    def test_pendente_estrito(self):
        ids = self._ids_no_banco("PENDENTE", pendente_inclui_nao_iniciado=False)
        self.assertEqual(ids, self._ids_por_property({"PENDENTE"}))
        self.assertEqual(len(ids), 1)

    def test_nao_iniciado(self):
        self.assertEqual(self._ids_no_banco("NAO_INICIADO"), self._ids_por_property({"NAO_INICIADO"}))

    def test_status_desconhecido_nao_retorna_nada(self):
        self.assertEqual(self._ids_no_banco("XYZ"), set())


class ListaTreinamentosComStatusTest(TestCase):
    """A lista filtrada por status não pode mais carregar a tabela inteira (só a página)."""

    def setUp(self):
        self.user = User.objects.create_user(username="st-tester", password="pass12345", is_staff=True)
        self.client.force_login(self.user)
        setor = Setor.objects.create(nome="Setor Lista")
        proc = Procedimento.objects.create(codigo="PRO.L.1", nome="Proc", data_aprovacao=date(2026, 6, 1))
        for i in range(30):
            colab = Colaborador.objects.create(
                matricula=f"L{i}", nome_completo=f"Colab {i}", setor=setor, turno="TURNO_1", is_active=True)
            RegistroTreinamento.objects.create(
                colaborador=colab, procedimento=proc, tipo="PROCEDIMENTO", ativo=True,
                data_treinamento=date(2026, 1, 1) if i % 2 else date(2026, 7, 1))

    def test_lista_procedures_filtra_por_status(self):
        resp = self.client.get(reverse("procedures:treinamentos_list"), {"status": "PENDENTE", "perfil_assoc": "0"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["total_registros"], 15)
        resp = self.client.get(reverse("procedures:treinamentos_list"), {"status": "OK", "perfil_assoc": "0"})
        self.assertEqual(resp.context["total_registros"], 15)

    def test_lista_procedures_nao_usa_lista_em_memoria(self):
        resp = self.client.get(reverse("procedures:treinamentos_list"), {"status": "PENDENTE", "perfil_assoc": "0"})
        self.assertFalse(isinstance(resp.context["treinamentos"].paginator.object_list, list))
