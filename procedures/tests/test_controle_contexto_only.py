from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from procedures.models import ListaPresenca, Procedimento, RegistroTreinamento
from rh.models import Colaborador


class ControleContextoApiColunasTests(TestCase):
    """O endpoint carrega só as colunas necessárias (.only): nenhum campo adiado pode ser lido depois."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(username='ctx', password='x'))
        lider = Colaborador.objects.create(nome_completo='Lia Líder', matricula='L1', cargo='Líder')
        colab = Colaborador.objects.create(nome_completo='Caio Colab', matricula='C1', cargo='Op', lider=lider)
        proc = Procedimento.objects.create(codigo='PRO.1', nome='Proc', area_conhecimento='Qualidade')
        lp = ListaPresenca.objects.create(codigo='LP1', titulo='T', instrutor_nome='Ivo Instrutor', data_sessao=date(2026, 3, 1))
        RegistroTreinamento.objects.create(colaborador=colab, procedimento=proc, data_treinamento=date(2026, 3, 1),
                                           tipo='PROCEDIMENTO')  # pendente: nada informa o facilitador
        com_lista = Colaborador.objects.create(nome_completo='Edu', matricula='C3', cargo='Op', lider=lider)
        RegistroTreinamento.objects.create(colaborador=com_lista, procedimento=proc, data_treinamento=date(2026, 3, 1),
                                           tipo='PROCEDIMENTO', lista_presenca=lp)  # facilitador vem da lista de presença
        outro = Colaborador.objects.create(nome_completo='Duda', matricula='C2', cargo='Op', lider=lider)
        RegistroTreinamento.objects.create(colaborador=outro, procedimento=proc, data_treinamento=date(2026, 3, 2),
                                           tipo='PROCEDIMENTO', facilitador_fornecedor='Externo SA')

    def test_facilitador_e_area_respondem_sem_campos_adiados(self):
        for campo in ('facilitador', 'carga_horaria', 'metodologia', 'area_conhecimento'):
            r = self.client.get(reverse('procedures:controle_treinamento_contexto'),
                                {'campo': campo, 'grupo': 'PRO.1', 'inicio': '2026-03-01', 'fim': '2026-03-31'})
            self.assertEqual(r.status_code, 200, campo)
            self.assertIn('registros', r.json())
        r = self.client.get(reverse('procedures:controle_treinamento_contexto'),
                            {'campo': 'facilitador', 'grupo': 'PRO.1', 'inicio': '2026-03-01', 'fim': '2026-03-31'})
        dados = r.json()
        self.assertEqual(dados['total_pendentes'], 1)  # os outros dois já têm facilitador
        self.assertIn('Caio Colab', dados['registros'][0]['participantes'])


class ApiDemandasPorPerfilColunasTests(TestCase):
    """api_demandas_por_perfil carrega só data/procedimento dos registros (.only) e ainda calcula a demanda."""

    def test_demanda_desconta_quem_ja_esta_em_dia(self):
        from procedures.models import GrupoTreinamento, PerfilTreinamento, SubGrupoTreinamento

        self.client.force_login(get_user_model().objects.create_superuser(username='dem', password='x'))
        perfil = PerfilTreinamento.objects.create(nome='Perfil')
        sub = SubGrupoTreinamento.objects.create(grupo=GrupoTreinamento.objects.create(perfil=perfil, nome='G'), nome='S')
        proc = Procedimento.objects.create(codigo='PRO.9', nome='Proc 9', data_aprovacao=date(2026, 1, 1))
        sub.procedimentos.set([proc])
        em_dia = Colaborador.objects.create(nome_completo='Em Dia', matricula='D1', cargo='Op')
        atrasado = Colaborador.objects.create(nome_completo='Atrasado', matricula='D2', cargo='Op')
        from procedures.models import ColaboradorPerfil
        for c in (em_dia, atrasado):
            ColaboradorPerfil.objects.create(colaborador=c, perfil=perfil, data_atribuicao=date(2026, 1, 1))
        RegistroTreinamento.objects.create(colaborador=em_dia, procedimento=proc, data_treinamento=date(2026, 2, 1), tipo='PROCEDIMENTO')
        RegistroTreinamento.objects.create(colaborador=atrasado, procedimento=proc, data_treinamento=date(2025, 12, 1), tipo='PROCEDIMENTO')
        r = self.client.get(reverse('procedures:api_demandas_por_perfil'), {'perfil_id': perfil.id})
        self.assertEqual(r.status_code, 200)
        dados = r.json()
        self.assertNotIn('error', dados)
        self.assertEqual(dados['total_pendentes'], 1)
