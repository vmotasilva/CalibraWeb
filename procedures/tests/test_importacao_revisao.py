"""Fluxo de revisão/correção antes de importar treinamentos (Excel)."""
import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from procedures.importacao_treinamentos import (
    aplicar_correcoes, df_para_registros, registros_para_df, validar_dataframe,
)
from procedures.models import Procedimento, RegistroTreinamento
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
        self.col = Colaborador.objects.create(matricula='1000', nome_completo='Maria Souza')
        self.proc = Procedimento.objects.create(codigo='POP.001', nome='Proc 1', numero_revisao='01')
        self.linhas = [
            # ok
            {'matricula': '1000', 'tipo': 'INDUSTRIAL', 'codigo_documento': 'POP.001', 'titulo_treinamento': 'POP 1',
             'data_inicio_treinamento': '2026-01-10'},
            # reunião (tipo é a área; sem código) -> sugere OUTRO
            {'matricula': '1000', 'tipo': 'EHS', 'codigo_documento': None, 'titulo_treinamento': 'SubComitê EHS',
             'data_inicio_treinamento': '2026-02-10'},
            # matrícula 0, nome conhecido -> sugestão de matrícula
            {'matricula': '0', 'nome_colaborador': 'Maria Souza', 'tipo': 'OUTRO', 'codigo_documento': None,
             'titulo_treinamento': 'Reunião X', 'data_inicio_treinamento': '2026-03-10'},
            # procedimento inexistente
            {'matricula': '1000', 'tipo': 'INDUSTRIAL', 'codigo_documento': 'POP.999', 'titulo_treinamento': 'Y',
             'data_inicio_treinamento': '2026-04-10'},
        ]

    def test_validacao_aponta_linhas_e_sugestoes(self):
        df = pd.DataFrame(self.linhas)
        problemas = validar_dataframe(df)
        por_linha = {p['linha']: p for p in problemas}
        self.assertEqual(sorted(por_linha), [3, 5])  # linhas do Excel (cabeçalho = 1)
        self.assertIn('codigo_documento', por_linha[3]['erros'])
        self.assertEqual(por_linha[3]['sugestoes']['tipo']['valor'], 'OUTRO')
        self.assertIn('codigo_documento', por_linha[5]['erros'])

    def test_matricula_zero_com_nome_conhecido_e_resolvida_pelo_nome(self):
        df = pd.DataFrame([self.linhas[2]])
        self.assertEqual(validar_dataframe(df), [])

    def test_upload_com_erros_nao_grava_e_vai_para_revisao(self):
        r = self.client.post(reverse('procedures:lista_presenca_importar'), {
            'arquivo': _xlsx(self.linhas), 'criar_listas_automaticamente': 'on',
        })
        self.assertRedirects(r, reverse('procedures:lista_presenca_importar_revisar'), fetch_redirect_response=False)
        self.assertEqual(RegistroTreinamento.objects.count(), 0)
        r = self.client.get(reverse('procedures:lista_presenca_importar_revisar'))
        self.assertContains(r, 'precisam de atenção')
        self.assertContains(r, 'name="tipo__3"')

    def test_correcao_na_revisao_importa_tudo(self):
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas)})
        r = self.client.post(reverse('procedures:lista_presenca_importar_revisar'), {
            'acao': 'importar',
            'tipo__3': 'OUTRO',            # reunião
            'codigo_documento__5': 'POP.001',  # corrige o código
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RegistroTreinamento.objects.count(), 4)
        self.assertNotIn('import_treinamentos_staging', self.client.session)

    def test_erro_remanescente_continua_na_revisao(self):
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas)})
        r = self.client.post(reverse('procedures:lista_presenca_importar_revisar'), {'acao': 'importar'})
        self.assertEqual(r.status_code, 200)  # nada corrigido: segue na tela
        self.assertEqual(RegistroTreinamento.objects.count(), 0)

    def test_ignorar_linhas_e_importar_so_validas(self):
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas)})
        r = self.client.post(reverse('procedures:lista_presenca_importar_revisar'),
                             {'acao': 'importar', 'ignorar__3': '1', 'ignorar__5': '1'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RegistroTreinamento.objects.count(), 2)

        RegistroTreinamento.objects.all().delete()
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas)})
        self.client.post(reverse('procedures:lista_presenca_importar_revisar'), {'acao': 'importar_validas'})
        self.assertEqual(RegistroTreinamento.objects.count(), 2)

    def test_cancelar_descarta_staging(self):
        self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas)})
        self.client.post(reverse('procedures:lista_presenca_importar_revisar'), {'acao': 'cancelar'})
        self.assertNotIn('import_treinamentos_staging', self.client.session)
        self.assertEqual(RegistroTreinamento.objects.count(), 0)

    def test_planilha_sem_erros_importa_direto(self):
        r = self.client.post(reverse('procedures:lista_presenca_importar'), {'arquivo': _xlsx(self.linhas[:1])})
        self.assertEqual(RegistroTreinamento.objects.count(), 1)
        self.assertNotEqual(r.url, reverse('procedures:lista_presenca_importar_revisar'))

    def test_serializacao_preserva_linha_original(self):
        df = pd.DataFrame(self.linhas)
        regs = aplicar_correcoes(df_para_registros(df), {}, {2})  # descarta a linha 2 do Excel
        df2 = registros_para_df(regs)
        self.assertEqual([p['linha'] for p in validar_dataframe(df2)], [3, 5])

    def test_revisao_sem_staging_redireciona(self):
        r = self.client.get(reverse('procedures:lista_presenca_importar_revisar'))
        self.assertRedirects(r, reverse('procedures:lista_presenca_importar'), fetch_redirect_response=False)
