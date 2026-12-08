"""Fluxo de revisão/correção antes de importar treinamentos (Excel)."""
import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from procedures.importacao_treinamentos import (
    Indices, aplicar_correcoes, df_para_registros, procedimentos_pendentes, registros_para_df, validar_dataframe,
)
from procedures.models import ParticipanteExterno, Procedimento, RegistroTreinamento
from rh.models import Colaborador
from shared import planilha as pd


def _xlsx(linhas):
    df = pd.DataFrame(linhas)
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return SimpleUploadedFile('t.xlsx', buf.getvalue(),
                              content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


class ImportacaoRevisaoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('adm', 'a@a.com', 'x')
        self.client.force_login(self.user)
        self.col = Colaborador.objects.create(matricula='1000', nome_completo='Maria Souza Lima')
        self.col2 = Colaborador.objects.create(matricula='2000', nome_completo='Joao Pereira')
        self.proc = Procedimento.objects.create(codigo='POP.001', nome='Proc 1', numero_revisao='01')
        self.linhas = [
            # 2: ok, com procedimento
            {'matricula': '1000', 'nome_colaborador': 'Maria Souza Lima', 'tipo': 'INDUSTRIAL', 'codigo_documento': 'POP.001',
             'titulo_treinamento': 'POP.001 - Proc 1 - REV01', 'data_inicio_treinamento': '2026-01-10'},
            # 3: reunião, sem procedimento (a coluna tipo traz a área) -> NÃO é erro
            {'matricula': '1000', 'nome_colaborador': 'Maria Souza Lima', 'tipo': 'EHS', 'codigo_documento': None,
             'titulo_treinamento': 'SubComitê EHS', 'data_inicio_treinamento': '2026-02-10'},
            # 4: matrícula 0, nome conhecido -> o sistema propõe a matrícula
            {'matricula': '0', 'nome_colaborador': 'Joao Pereira', 'tipo': 'INDUSTRIAL', 'codigo_documento': None,
             'titulo_treinamento': 'Reunião X', 'data_inicio_treinamento': '2026-03-10'},
            # 5: procedimento não cadastrado
            {'matricula': '1000', 'nome_colaborador': 'Maria Souza Lima', 'tipo': 'INDUSTRIAL', 'codigo_documento': 'POP.999',
             'titulo_treinamento': 'POP.999 - Verificação do Teste - REV03', 'data_inicio_treinamento': '2026-04-10'},
            # 6: matrícula existe mas é de outra pessoa
            {'matricula': '1000', 'nome_colaborador': 'Carlos Andrade', 'tipo': 'OUTRO', 'codigo_documento': None,
             'titulo_treinamento': 'Reunião Y', 'data_inicio_treinamento': '2026-05-10'},
        ]

    def _enviar(self, linhas=None):
        return self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(linhas or self.linhas)})

    def _revisar(self, dados):
        return self.client.post(reverse('procedures:lista_presenca_importar_revisar'), dados)

    # ---- 1. procedimento é opcional
    def test_treinamento_sem_procedimento_nao_e_erro(self):
        df = pd.DataFrame([self.linhas[1]])
        self.assertEqual(validar_dataframe(df), [])

    def test_sem_procedimento_e_sem_titulo_e_erro(self):
        l = dict(self.linhas[1], titulo_treinamento=None)
        p = validar_dataframe(pd.DataFrame([l]))
        self.assertIn('titulo_treinamento', p[0]['erros'])

    # ---- 3. matrícula x nome
    def test_matricula_zero_propoe_matricula_do_sistema_pelo_nome(self):
        p = validar_dataframe(pd.DataFrame([self.linhas[2]]))[0]
        self.assertTrue(p['proposta_matricula'])
        self.assertEqual(p['valores']['matricula'], '2000')       # já vem preenchida com a proposta
        self.assertEqual(p['sugestoes']['matricula']['valor'], '2000')

    def test_matricula_de_outra_pessoa_e_questionada(self):
        p = validar_dataframe(pd.DataFrame([self.linhas[4]]))[0]
        self.assertTrue(p['confirmavel_matricula'])
        self.assertIn('pertence a Maria Souza Lima', p['erros']['matricula'])

    def test_nome_abreviado_nao_e_questionado(self):
        l = dict(self.linhas[0], nome_colaborador='MARIA SOUZA')
        self.assertEqual(validar_dataframe(pd.DataFrame([l])), [])

    # ---- 2. proposta de cadastro de procedimentos
    def test_pendentes_propoe_nome_e_revisao(self):
        df = pd.DataFrame(self.linhas)
        g = procedimentos_pendentes(df, Indices())
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]['codigo'], g[0]['nome'], g[0]['revisao']), ('POP.999', 'Verificação do Teste', '03'))

    def test_cadastrar_procedimento_e_importar(self):
        self._enviar()
        r = self._revisar({
            'acao': 'importar',
            'acao_proc__POP999': 'cadastrar', 'proc_nome__POP999': 'Verificação do Teste', 'proc_rev__POP999': '03',
            'matricula__4': '2000',
            'matricula_ok__6': '1',
        })
        self.assertEqual(r.status_code, 302)
        novo = Procedimento.objects.get(codigo='POP.999')
        self.assertEqual((novo.nome, novo.numero_revisao), ('Verificação do Teste', '03'))
        self.assertEqual(RegistroTreinamento.objects.count(), 5)
        self.assertTrue(RegistroTreinamento.objects.filter(procedimento=novo).exists())

    def test_importar_sem_procedimento_nao_cadastra(self):
        self._enviar()
        self._revisar({'acao': 'importar', 'acao_proc__POP999': 'sem_procedimento',
                       'matricula__4': '2000', 'matricula_ok__6': '1'})
        self.assertFalse(Procedimento.objects.filter(codigo='POP.999').exists())
        self.assertEqual(RegistroTreinamento.objects.count(), 5)
        self.assertTrue(RegistroTreinamento.objects.filter(procedimento__isnull=True).count() >= 4)

    # ---- fluxo geral
    def test_upload_com_erros_nao_grava_e_vai_para_revisao(self):
        r = self._enviar()
        self.assertRedirects(r, reverse('procedures:lista_presenca_importar_revisar'), fetch_redirect_response=False)
        self.assertEqual(RegistroTreinamento.objects.count(), 0)
        r = self.client.get(reverse('procedures:lista_presenca_importar_revisar'))
        self.assertContains(r, 'não cadastrados')
        self.assertContains(r, 'name="acao_proc__POP999"')
        self.assertContains(r, 'name="matricula_ok__6"')

    def test_sem_decidir_matricula_divergente_continua_na_revisao(self):
        self._enviar()
        r = self._revisar({'acao': 'importar'})  # cadastra POP.999 e aceita a matrícula proposta, mas a linha 6 segue pendente
        self.assertEqual(r.status_code, 200)
        self.assertEqual(RegistroTreinamento.objects.count(), 0)
        self.assertFalse(Procedimento.objects.filter(codigo='POP.999').exists())  # nada gravado até concluir

    def test_ignorar_e_importar_so_validas(self):
        self._enviar()
        r = self._revisar({'acao': 'importar', 'ignorar__6': '1', 'matricula__4': '2000'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RegistroTreinamento.objects.count(), 4)

        RegistroTreinamento.objects.all().delete()
        self._enviar()
        self._revisar({'acao': 'importar_validas'})  # linhas 4 (matrícula 0 sem ajuste) e 6 (divergente) ficam de fora
        self.assertEqual(RegistroTreinamento.objects.count(), 3)

    def test_cancelar_descarta_staging(self):
        self._enviar()
        self._revisar({'acao': 'cancelar'})
        self.assertNotIn('import_treinamentos_staging', self.client.session)
        self.assertEqual(RegistroTreinamento.objects.count(), 0)

    def test_planilha_sem_erros_importa_direto(self):
        r = self._enviar(self.linhas[:2])
        self.assertEqual(RegistroTreinamento.objects.count(), 2)
        self.assertNotEqual(r.url, reverse('procedures:lista_presenca_importar_revisar'))

    def test_serializacao_preserva_linha_original(self):
        df = pd.DataFrame(self.linhas)
        regs = aplicar_correcoes(df_para_registros(df), {}, {2})  # descarta a linha 2 do Excel
        self.assertEqual([p['linha'] for p in validar_dataframe(registros_para_df(regs))], [4, 5, 6])

    def test_revisao_sem_staging_redireciona(self):
        r = self.client.get(reverse('procedures:lista_presenca_importar_revisar'))
        self.assertRedirects(r, reverse('procedures:lista_presenca_importar'), fetch_redirect_response=False)


class CpfEExternoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('adm', 'a@a.com', 'x')
        self.client.force_login(self.user)
        self.maria = Colaborador.objects.create(matricula='1000', nome_completo='Maria Souza Lima', cpf='01234567890')
        self.joao = Colaborador.objects.create(matricula='2000', nome_completo='Joao Pereira', cpf='98765432100')
        self.base = {'tipo': 'REUNIAO', 'titulo_treinamento': 'Reunião', 'data_inicio_treinamento': '2026-03-10'}

    def _p(self, **kw):
        return validar_dataframe(pd.DataFrame([dict(self.base, **kw)]))

    def test_cpf_localiza_colaborador_quando_matricula_e_nome_nao_ajudam(self):
        # CPF numérico no Excel perde o zero à esquerda; nome inútil ("0")
        p = self._p(matricula='0', nome_colaborador='0', cpf_colaborador=1234567890)[0]
        self.assertEqual(p['valores']['matricula'], '1000')
        self.assertTrue(p['proposta_matricula'])
        self.assertEqual(p['sugestoes']['matricula']['origem'], 'CPF')

    def test_cpf_tem_prioridade_sobre_nome(self):
        p = self._p(matricula='999', nome_colaborador='Joao Pereira', cpf_colaborador='012.345.678-90')[0]
        self.assertEqual(p['sugestoes']['matricula']['valor'], '1000')

    def test_matricula_de_outra_pessoa_segundo_o_cpf_e_questionada(self):
        p = self._p(matricula='1000', nome_colaborador='Maria Souza Lima', cpf_colaborador='98765432100')[0]
        self.assertTrue(p['confirmavel_matricula'])
        self.assertIn('CPF informado pertence a Joao Pereira', p['erros']['matricula'])

    def test_cpf_confirma_a_pessoa_mesmo_com_nome_diferente(self):
        self.assertEqual(self._p(matricula='1000', nome_colaborador='M. Lima', cpf_colaborador='01234567890'), [])

    def test_sem_cpf_nem_nome_pode_ser_externo(self):
        p = self._p(matricula='0', nome_colaborador='0')[0]
        self.assertIn('sem CPF ou nome válido', p['erros']['matricula'])
        self.assertTrue(p['pode_externo'])

    def test_externo_marcado_na_revisao_e_importado_sem_duplicar(self):
        linhas = [dict(self.base, matricula='0', nome_colaborador='Camila Carneiro', cpf_colaborador=None, empresa='ACME'),
                  dict(self.base, matricula='0', nome_colaborador='Camila Carneiro', cpf_colaborador=None, empresa='ACME',
                       data_inicio_treinamento='2026-04-10')]
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(linhas)})
        r = self.client.get(reverse('procedures:lista_presenca_importar_revisar'))
        self.assertContains(r, 'name="externo__2"')
        r = self.client.post(reverse('procedures:lista_presenca_importar_revisar'), {
            'acao': 'importar', 'externo_visto__2': '1', 'externo__2': '1', 'externo_visto__3': '1', 'externo__3': '1'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ParticipanteExterno.objects.filter(nome_completo='Camila Carneiro').count(), 1)
        self.assertEqual(RegistroTreinamento.objects.filter(participante_externo__isnull=False).count(), 2)

    def test_desmarcar_externo_volta_a_ser_pendencia(self):
        linhas = [dict(self.base, matricula='0', nome_colaborador='Camila Carneiro')]
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(linhas)})
        r = self.client.post(reverse('procedures:lista_presenca_importar_revisar'),
                             {'acao': 'importar', 'externo_visto__2': '1'})  # checkbox desmarcado
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ParticipanteExterno.objects.count(), 0)

    def test_externo_sem_nome_usa_cpf_e_ignora_zeros(self):
        linhas = [dict(self.base, matricula='0', nome_colaborador='0', cpf_colaborador=12239562579, empresa='0')]
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(linhas)})
        self.client.post(reverse('procedures:lista_presenca_importar_revisar'),
                         {'acao': 'importar', 'externo_visto__2': '1', 'externo__2': '1'})
        e = ParticipanteExterno.objects.get()
        self.assertEqual((e.cpf, e.empresa), ('12239562579', None))
        self.assertIn('12239562579', e.nome_completo)
