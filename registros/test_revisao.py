"""Registro criado pela importação de um FOR.135 (Revisão Gerencial)."""
from django.contrib.auth.models import User
from django.test import TestCase
from organization.models import Unidade

from . import importacao_formularios as imp
from .models import ImportacaoRegistro, RegistroQualidade as R


class RegistroDaRevisaoGerencialTests(TestCase):
    def test_descricao_e_responsavel_vem_do_relatorio(self):
        user = User.objects.create_superuser("adm", "a@a.com", "x")
        Unidade.objects.create(nome="Lab", codigo="LAB")
        importacao = ImportacaoRegistro.objects.create(nome_arquivo="rg.xlsx", formulario="FOR135", enviado_por=user, dados={
            "formulario": "FOR135", "numero_interno": "RG-LAB-001/2026", "numero_arquivo": "", "area": "Lab",
            "avisos": [], "acoes": [],
            "campos": {"periodo": "2025/2026", "representante": "Ana Exemplo", "data_abertura": "2026-08-03"},
        })
        imp.aplicar(importacao, "RG-LAB-001/2026", user)
        reg = R.objects.get()
        self.assertEqual(reg.descricao, "Revisão Gerencial - 2025/2026")
        self.assertEqual(reg.responsaveis_texto, "Ana Exemplo")
