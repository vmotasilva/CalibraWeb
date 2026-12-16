"""Templates da planilha de controle de calibração e verificação (FOR.139)."""
import base64
import io
from datetime import date
from decimal import Decimal

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from core.models import UnidadeMedida
from metrologia.models import (
    CategoriaInstrumento, FaixaMedicao, HistoricoCalibracao, Instrumento,
    ResultadoFaixaCalibracao, TemplatePlanilhaMetrologia,
)
from metrologia.services import planilha_controle_service as svc
from organization.models import Setor

ULTIMA_LINHA_MODELO = 9  # curta de propósito: força a extensão das linhas nos testes


def _xlsx_modelo():
    """Réplica reduzida do FOR.139: cabeçalho em 2 linhas, fórmulas, listas e formatação."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Equipamento XX'
    ws['D2'] = 'CONTROLE DE CALIBRAÇÃO E VERIFICAÇÃO'
    for campo in svc.CAMPOS.values():
        if campo['key'] not in ('nominal', 'tolerancia'):
            ws[f"{campo['coluna']}4"] = campo['label']
    ws['M4'] = 'Tolerância do Processo'
    ws.merge_cells('M4:N4')
    ws['M5'], ws['N5'] = 'Nominal', 'Tolerancia \n(+/-)'
    ws['B4'] = 'Código'
    ws['X4'] = 'Critério de Aceitação\nErro Máximo Admissível (EMA)\n(2 x tolerância / 4)'
    ws['AD4'] = 'Reprovado / Restrição'
    ws['AD5'] = 'Status'
    ws['AE5'] = 'Faixa de restrição\n(Equipamento não validado)'
    ws['AF4'] = 'Verificação'
    for r in range(6, ULTIMA_LINHA_MODELO + 1):
        ws[f'X{r}'] = f'=IF(N{r}="","-",N{r}*2/4)'
        ws[f'AA{r}'] = f'=IF(Y{r}="","-",Y{r}+Z{r})'
        ws[f'AC{r}'] = f'=IF(Z{r}="","-",IF(AA{r}>X{r}*3,"Reprovado / Restrição",ifs(AA{r}<=X{r},"Aprovado",AA{r}>X{r},"Com correção")))'
        if r > 6:
            ws[f'AD{r}'] = '-'
    dv = DataValidation(type='list', formula1='"Ativo,Inativo"', allow_blank=True)
    dv.add(f'Q6:Q{ULTIMA_LINHA_MODELO}')
    ws.add_data_validation(dv)
    ws.conditional_formatting.add(
        f'AC6:AC{ULTIMA_LINHA_MODELO}',
        CellIsRule(operator='equal', formula=['"Reprovado / Restrição"'],
                   fill=PatternFill(bgColor='FFFF9900')))
    ws.freeze_panes = 'A6'
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


class DeteccaoTemplateTests(TestCase):
    def test_detecta_cabecalho_e_colunas_padrao(self):
        info = svc.analisar_template(_xlsx_modelo())
        self.assertEqual(info['aba_modelo'], 'Equipamento XX')
        self.assertEqual(info['linha_cabecalho'], 4)
        self.assertEqual(info['primeira_linha_dados'], 6)
        esperado = {k: c['coluna'] for k, c in svc.CAMPOS.items()}
        self.assertEqual(info['mapeamento'], esperado)
        self.assertEqual(info['nao_encontrados'], [])

    def test_rejeita_planilha_que_nao_e_o_formulario(self):
        wb = openpyxl.Workbook()
        wb.active['A1'] = 'Qualquer coisa'
        saida = io.BytesIO()
        wb.save(saida)
        with self.assertRaises(svc.ErroPlanilhaMetrologia):
            svc.analisar_template(saida.getvalue())

    def test_rejeita_arquivo_corrompido(self):
        with self.assertRaises(svc.ErroPlanilhaMetrologia):
            svc.analisar_template(b'isto nao e um xlsx')


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('metro', 'm@example.com', 'x')
        self.client.force_login(self.user)
        conteudo = _xlsx_modelo()
        info = svc.analisar_template(conteudo)
        self.template = TemplatePlanilhaMetrologia.objects.create(
            codigo='FOR.139.r01', nome='Controle', padrao=True,
            arquivo_base64=base64.b64encode(conteudo).decode(),
            nome_arquivo_original='for139.xlsx',
            aba_modelo=info['aba_modelo'], linha_cabecalho=info['linha_cabecalho'],
            primeira_linha_dados=info['primeira_linha_dados'],
            mapeamento_colunas=info['mapeamento'])
        self.kg = UnidadeMedida.objects.create(nome='kg')
        self.cat_bal = CategoriaInstrumento.objects.create(nome='Balança')
        self.cat_term = CategoriaInstrumento.objects.create(nome='Termômetro')
        self.setor = Setor.objects.create(nome='HMC')

    def instrumento(self, tag, cat, **kw):
        return Instrumento.objects.create(
            tag=tag, descricao='Balança Digital', categoria=cat, setor=self.setor,
            fabricante='Frazzano', modelo='FZ-40', serie='661842', localizacao='Capela',
            aplicacao='Pesar materiais', documento_referencia='POP.554',
            frequencia_meses=12, **kw)


class GeracaoPlanilhaTests(_Base):
    def _gera(self, categorias, preencher=True):
        dados, resumo = svc.gerar_planilha(self.template, categorias, preencher=preencher)
        return openpyxl.load_workbook(io.BytesIO(dados)), resumo

    def test_uma_aba_por_categoria_sem_a_aba_modelo(self):
        wb, resumo = self._gera([self.cat_bal, self.cat_term], preencher=False)
        self.assertEqual(wb.sheetnames, ['Equipamento Balança', 'Equipamento Termômetro'])
        self.assertEqual(resumo['linhas'], 0)

    def test_planilha_em_branco_mantem_cabecalho_listas_e_formatacao(self):
        wb, _ = self._gera([self.cat_bal], preencher=False)
        ws = wb['Equipamento Balança']
        self.assertEqual(ws['B4'].value, 'Código')
        self.assertEqual(ws['AA6'].value, '=IF(Y6="","-",ABS(Y6)+ABS(Z6))')
        self.assertEqual(ws.freeze_panes, 'A6')
        self.assertIn('M4:N4', [str(r) for r in ws.merged_cells.ranges])
        self.assertEqual([str(d.sqref) for d in ws.data_validations.dataValidation],
                         [f'Q6:Q{ULTIMA_LINHA_MODELO}'])
        self.assertEqual([str(r.sqref) for r in ws.conditional_formatting],
                         [f'AC6:AC{ULTIMA_LINHA_MODELO}'])

    def test_preenche_uma_linha_por_calibracao_e_faixa(self):
        inst = self.instrumento('LW-01', self.cat_bal, tolerancia_processo=Decimal('0.08'))
        f1 = FaixaMedicao.objects.create(
            instrumento=inst, unidade=self.kg, valor_minimo=Decimal('0.5'),
            valor_maximo=Decimal('40'), resolucao=Decimal('0.1'),
            nominal=Decimal('1.58'), tolerancia_mais_menos=Decimal('0.08'))
        f2 = FaixaMedicao.objects.create(
            instrumento=inst, unidade=self.kg, valor_minimo=Decimal('40'),
            valor_maximo=Decimal('100'), tolerancia_mais_menos=Decimal('0.2'))
        h = HistoricoCalibracao.objects.create(
            instrumento=inst, data_calibracao=date(2025, 7, 15), data_aprovacao=date(2025, 8, 22),
            numero_certificado='V3X9E925', fornecedor='Trescal', responsavel='Vinicius',
            link_certificado='https://drive.example/cert', observacoes='ok')
        ResultadoFaixaCalibracao.objects.create(
            historico=h, faixa=f1, valor_minimo=f1.valor_minimo, valor_maximo=f1.valor_maximo,
            nominal=f1.nominal, tolerancia=f1.tolerancia_mais_menos,
            erro=Decimal('0.025'), incerteza=Decimal('0.001'))
        ResultadoFaixaCalibracao.objects.create(
            historico=h, faixa=f2, valor_minimo=f2.valor_minimo, valor_maximo=f2.valor_maximo,
            tolerancia=f2.tolerancia_mais_menos, erro=Decimal('9'), incerteza=Decimal('1'))

        wb, resumo = self._gera([self.cat_bal])
        ws = wb['Equipamento Balança']
        self.assertEqual(resumo['linhas'], 2)

        r6 = {k: ws[f"{c['coluna']}6"].value for k, c in svc.CAMPOS.items()}
        self.assertEqual(r6['codigo'], 'LW-01')
        self.assertEqual(r6['setor'], 'HMC')
        self.assertEqual(r6['fabricante'], 'Frazzano')
        self.assertEqual(r6['faixa_indicacao'], '0.5 a 40')
        self.assertEqual(r6['unidade'], 'kg')
        self.assertEqual(r6['resolucao'], 0.1)
        self.assertEqual(r6['nominal'], 1.58)
        self.assertEqual(r6['tolerancia'], 0.08)
        self.assertEqual(r6['requerimento'], 'Calibração')
        self.assertEqual(r6['frequencia'], 'Anual')
        self.assertEqual(r6['status_equipamento'], 'Ativo')
        self.assertEqual(r6['numero_certificado'], 'V3X9E925')
        self.assertEqual(r6['fornecedor'], 'Trescal')
        self.assertEqual(r6['erro'], 0.025)
        self.assertEqual(r6['incerteza'], 0.001)
        self.assertEqual(r6['data_proxima'], '=EDATE(R6,12)')
        self.assertEqual(r6['restricao_status'], '-')
        self.assertEqual(r6['data_avaliacao'].date(), date(2025, 8, 22))
        # Fórmulas do template e colunas manuais intactas
        self.assertEqual(r6['ema'], '=IF(N6="","-",N6*2/4)')
        self.assertEqual(r6['aplicacao'], 'Pesar materiais')
        self.assertEqual(r6['documento_referencia'], 'POP.554')
        # Segunda faixa na linha seguinte, mesmo certificado
        self.assertEqual(ws['I7'].value, '40 a 100')
        self.assertEqual(ws['S7'].value, 'V3X9E925')
        self.assertEqual(ws['Y7'].value, 9)

    def test_instrumento_sem_calibracao_vira_linha_de_identificacao(self):
        self.instrumento('BA-02', self.cat_bal)
        wb, resumo = self._gera([self.cat_bal])
        ws = wb['Equipamento Balança']
        self.assertEqual(resumo['linhas'], 1)
        self.assertEqual(ws['B6'].value, 'BA-02')
        self.assertIsNone(ws['R6'].value)
        self.assertIsNone(ws['U6'].value)

    def test_nao_mistura_categorias(self):
        self.instrumento('BA-01', self.cat_bal)
        self.instrumento('TE-01', self.cat_term)
        wb, _ = self._gera([self.cat_bal, self.cat_term])
        self.assertEqual(wb['Equipamento Balança']['B6'].value, 'BA-01')
        self.assertEqual(wb['Equipamento Termômetro']['B6'].value, 'TE-01')
        self.assertIsNone(wb['Equipamento Balança']['B7'].value)

    def test_estende_linhas_alem_do_modelo_com_formulas_listas_e_formatacao(self):
        for i in range(1, 15):  # 14 linhas > 4 do modelo (linhas 6-9)
            self.instrumento(f'BA-{i:02d}', self.cat_bal)
        wb, _ = self._gera([self.cat_bal])
        ws = wb['Equipamento Balança']
        self.assertEqual(ws['B19'].value, 'BA-14')
        self.assertEqual(ws['X19'].value, '=IF(N19="","-",N19*2/4)')
        self.assertEqual(ws['AD19'].value, '-')
        self.assertEqual([str(d.sqref) for d in ws.data_validations.dataValidation], ['Q6:Q19'])
        self.assertEqual([str(r.sqref) for r in ws.conditional_formatting], ['AC6:AC19'])

    def test_resultado_reprovado_marca_status_de_restricao(self):
        inst = self.instrumento('BA-01', self.cat_bal)
        f = FaixaMedicao.objects.create(
            instrumento=inst, unidade=self.kg, valor_minimo=1, valor_maximo=2,
            tolerancia_mais_menos=Decimal('0.1'))
        h = HistoricoCalibracao.objects.create(
            instrumento=inst, data_calibracao=date(2025, 1, 1), numero_certificado='X1')
        ResultadoFaixaCalibracao.objects.create(
            historico=h, faixa=f, valor_minimo=1, valor_maximo=2, tolerancia=Decimal('0.1'),
            erro=Decimal('5'), incerteza=Decimal('1'))
        wb, _ = self._gera([self.cat_bal])
        self.assertEqual(wb['Equipamento Balança']['AD6'].value, 'Reprovado')

    def test_ifs_ganha_prefixo_xlfn_para_nao_dar_name_error(self):
        wb, _ = self._gera([self.cat_bal], preencher=False)
        ws = wb['Equipamento Balança']
        self.assertIn('_xlfn.IFS(', ws['AC6'].value)
        self.assertNotIn(' ifs(', ws['AC6'].value.lower().replace('_xlfn.ifs(', ''))

    def test_template_ja_preenchido_nao_vaza_dados_nem_outras_abas(self):
        wb = openpyxl.load_workbook(io.BytesIO(svc.conteudo_do_template(self.template)))
        ws = wb.active
        ws['B6'], ws['S6'], ws['Y6'], ws['AD6'], ws['AD7'] = 'VELHO-1', 'CERT-VELHO', 5, 'Reprovado', 'Restrição'
        outra = wb.create_sheet('Equipamento Outro')
        outra['B6'] = 'OUTRO-1'
        saida = io.BytesIO()
        wb.save(saida)
        self.template.arquivo_base64 = base64.b64encode(saida.getvalue()).decode()
        self.template.save()

        wb2, _ = self._gera([self.cat_bal])
        self.assertEqual(wb2.sheetnames, ['Equipamento Balança'])  # sem sufixo '(2)'
        ws2 = wb2['Equipamento Balança']
        self.assertIsNone(ws2['B6'].value)
        self.assertIsNone(ws2['S6'].value)
        self.assertIsNone(ws2['Y6'].value)
        self.assertEqual(ws2['AD6'].value, '-')
        self.assertEqual(ws2['AD7'].value, '-')
        self.assertEqual(ws2['AA6'].value, '=IF(Y6="","-",ABS(Y6)+ABS(Z6))')

    def test_restricao_parcial_x_reprovado_total(self):
        inst = self.instrumento('MC-02', self.cat_bal)
        fa = FaixaMedicao.objects.create(instrumento=inst, unidade=self.kg, valor_minimo=0,
                                         valor_maximo=20, tolerancia_mais_menos=Decimal('0.1'))
        fb = FaixaMedicao.objects.create(instrumento=inst, unidade=self.kg, valor_minimo=20,
                                         valor_maximo=50, tolerancia_mais_menos=Decimal('0.1'))

        def calibra(dia, erros):
            h = HistoricoCalibracao.objects.create(
                instrumento=inst, data_calibracao=dia, numero_certificado=f'X{dia.year}')
            for fx, e in zip((fa, fb), erros):
                ResultadoFaixaCalibracao.objects.create(
                    historico=h, faixa=fx, valor_minimo=fx.valor_minimo, valor_maximo=fx.valor_maximo,
                    tolerancia=Decimal('0.1'), erro=Decimal(e), incerteza=Decimal('0.01'))
        calibra(date(2024, 1, 1), ('5', '0.01'))   # só a 1ª faixa reprovada -> Restrição
        calibra(date(2025, 1, 1), ('5', '5'))      # todas reprovadas -> Reprovado
        ws = self._gera([self.cat_bal])[0]['Equipamento Balança']
        self.assertEqual([ws[f'AD{r}'].value for r in (6, 7, 8, 9)],
                         ['Restrição', '-', 'Reprovado', 'Reprovado'])
        self.assertEqual(ws['AE6'].value, '0 a 20')
        self.assertIsNone(ws['AE7'].value)
        self.assertIsNone(ws['AE8'].value)

    def test_proxima_data_cadastrada_diferente_vira_data_fixa(self):
        inst = self.instrumento('BA-01', self.cat_bal)
        HistoricoCalibracao.objects.create(instrumento=inst, data_calibracao=date(2025, 1, 10),
                                           numero_certificado='A1')  # próxima = +12 meses (padrão)
        HistoricoCalibracao.objects.create(instrumento=inst, data_calibracao=date(2025, 6, 10),
                                           numero_certificado='A2', proxima_calibracao=date(2025, 9, 1))
        ws = self._gera([self.cat_bal])[0]['Equipamento Balança']
        self.assertEqual(ws['U6'].value, '=EDATE(R6,12)')
        self.assertEqual(ws['U7'].value.date(), date(2025, 9, 1))

    def test_instrumentos_sem_categoria_vao_para_aba_propria(self):
        Instrumento.objects.create(tag='ZZ-01', descricao='Sem cat')
        self.instrumento('BA-01', self.cat_bal)
        wb, resumo = svc.gerar_planilha(self.template, [self.cat_bal], incluir_sem_categoria=True)
        wb = openpyxl.load_workbook(io.BytesIO(wb))
        self.assertEqual(wb.sheetnames, ['Equipamento Balança', 'Equipamento Sem categoria'])
        self.assertEqual(wb['Equipamento Sem categoria']['B6'].value, 'ZZ-01')
        self.assertEqual(wb['Equipamento Balança']['B6'].value, 'BA-01')
        wb2, _ = svc.gerar_planilha(self.template, [self.cat_bal])  # sem a opção, não entra
        self.assertEqual(openpyxl.load_workbook(io.BytesIO(wb2)).sheetnames, ['Equipamento Balança'])

    def test_eme_usa_modulos_inclusive_nas_linhas_estendidas(self):
        for i in range(1, 15):  # além das linhas do modelo
            self.instrumento(f'BA-{i:02d}', self.cat_bal)
        ws = self._gera([self.cat_bal])[0]['Equipamento Balança']
        self.assertEqual(ws['AA6'].value, '=IF(Y6="","-",ABS(Y6)+ABS(Z6))')
        self.assertEqual(ws['AA19'].value, '=IF(Y19="","-",ABS(Y19)+ABS(Z19))')

    def test_nome_da_aba_respeita_limite_e_unicidade(self):
        a = CategoriaInstrumento.objects.create(nome='Medidor de Partículas Aerotransportadas')
        b = CategoriaInstrumento.objects.create(nome='Medidor de Partículas Aerotransportadas 2')
        wb, _ = self._gera([a, b], preencher=False)
        self.assertEqual(len(set(s.lower() for s in wb.sheetnames)), 2)
        self.assertTrue(all(len(s) <= 31 for s in wb.sheetnames))

    def test_sem_categorias_e_erro(self):
        with self.assertRaises(svc.ErroPlanilhaMetrologia):
            svc.gerar_planilha(self.template, [])


class LinkCertificadoPlanilhaTests(_Base):
    def _links(self, **params):
        from metrologia.services import planilha_controle_service as svc
        inst = self.instrumento('LK-01', self.cat_bal)
        h = HistoricoCalibracao.objects.create(
            instrumento=inst, data_calibracao=date(2025, 7, 15), numero_certificado='X1',
            link_certificado='https://drive.example/cert')
        return inst, h, svc

    def test_prioriza_link_do_calibra_e_flag_alterna_para_externo(self):
        inst, h, svc = self._links()
        h.certificado.save('c.pdf', SimpleUploadedFile('c.pdf', b'%PDF-1.4'))
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test')[0]
        interno = l['link_certificado']
        self.assertTrue(interno.startswith('https://calibra.test/metrologia/certificado/ver/'))
        # o link abre o PDF sem login; token adulterado é recusado
        self.client.logout()
        r = self.client.get(interno.replace('https://calibra.test', ''))
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/pdf'))
        ruim = interno.replace('https://calibra.test', '').rstrip('/')
        ruim = ruim[:-1] + ('A' if ruim[-1] != 'A' else 'B') + '/'
        self.assertEqual(self.client.get(ruim).status_code, 404)
        self.assertEqual(self.client.get('/metrologia/historico/%d/certificado-bytes/' % h.pk).status_code, 302)
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test', link_externo=True)[0]
        self.assertEqual(l['link_certificado'], 'https://drive.example/cert')

    def test_sem_arquivo_usa_link_externo(self):
        inst, h, svc = self._links()
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test')[0]
        self.assertEqual(l['link_certificado'], 'https://drive.example/cert')

    def test_sem_link_definitivo_usa_a_pasta_da_categoria(self):
        inst, h, svc = self._links()
        HistoricoCalibracao.objects.filter(pk=h.pk).update(link_certificado='')
        # nem arquivo nem link, e a categoria ainda sem pasta: coluna vazia
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test')[0]
        self.assertFalse(l['link_certificado'])
        self.cat_bal.link_pasta_certificados = 'https://drive.example/pasta-balancas'
        self.cat_bal.save()
        inst = type(inst).objects.get(pk=inst.pk)
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test')[0]
        self.assertEqual(l['link_certificado'], 'https://drive.example/pasta-balancas')
        # o link específico do arquivo continua tendo prioridade sobre a pasta
        HistoricoCalibracao.objects.filter(pk=h.pk).update(link_certificado='https://drive.example/cert')
        inst = type(inst).objects.get(pk=inst.pk)
        l = svc.linhas_do_instrumento(inst, 'https://calibra.test')[0]
        self.assertEqual(l['link_certificado'], 'https://drive.example/cert')


class ViewsPlanilhaTests(_Base):
    def test_lista(self):
        r = self.client.get(reverse('metrologia:templates_planilha_list'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'FOR.139.r01')
        self.assertContains(r, 'Balança')

    def test_upload_detecta_mapeamento(self):
        arq = SimpleUploadedFile('for139r02.xlsx', _xlsx_modelo())
        r = self.client.post(reverse('metrologia:template_planilha_upload'), {
            'codigo': 'FOR.139.r02', 'nome': 'Nova revisão', 'arquivo': arq, 'padrao': 'on'})
        self.assertEqual(r.status_code, 302)
        novo = TemplatePlanilhaMetrologia.objects.get(codigo='FOR.139.r02')
        self.assertEqual(novo.mapeamento_colunas['codigo'], 'B')
        self.assertEqual(novo.primeira_linha_dados, 6)
        self.assertTrue(novo.padrao)
        self.template.refresh_from_db()
        self.assertFalse(self.template.padrao)

    def test_upload_invalido_nao_cria_template(self):
        arq = SimpleUploadedFile('x.xlsx', b'lixo')
        self.client.post(reverse('metrologia:template_planilha_upload'),
                         {'codigo': 'FOR.139.r09', 'nome': 'x', 'arquivo': arq})
        self.assertFalse(TemplatePlanilhaMetrologia.objects.filter(codigo='FOR.139.r09').exists())

    def test_extrair_devolve_xlsx_com_aba_por_categoria(self):
        self.instrumento('BA-01', self.cat_bal)
        r = self.client.get(reverse('metrologia:extrair_planilha_controle'),
                            {'categorias': str(self.cat_bal.id)})
        self.assertEqual(r.status_code, 200)
        self.assertIn('spreadsheetml', r['Content-Type'])
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Equipamento Balança'])
        self.assertEqual(wb.active['B6'].value, 'BA-01')

    def test_extrair_em_branco_todas_as_categorias(self):
        self.instrumento('BA-01', self.cat_bal)
        r = self.client.get(reverse('metrologia:extrair_planilha_controle'), {'modo': 'branco'})
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(len(wb.sheetnames), 2)
        self.assertIsNone(wb['Equipamento Balança']['B6'].value)

    def test_extrair_todas_inclui_sem_categoria_e_selecao_so_se_pedido(self):
        Instrumento.objects.create(tag='ZZ-01', descricao='Sem cat')
        url = reverse('metrologia:extrair_planilha_controle')
        wb = openpyxl.load_workbook(io.BytesIO(self.client.get(url).content))
        self.assertIn('Equipamento Sem categoria', wb.sheetnames)
        r = self.client.get(url, {'categorias': str(self.cat_bal.id)})
        self.assertNotIn('Equipamento Sem categoria', openpyxl.load_workbook(io.BytesIO(r.content)).sheetnames)
        r = self.client.get(url, {'categorias': str(self.cat_bal.id), 'sem_categoria': '1'})
        self.assertIn('Equipamento Sem categoria', openpyxl.load_workbook(io.BytesIO(r.content)).sheetnames)

    def test_extrair_sem_template_redireciona(self):
        TemplatePlanilhaMetrologia.objects.all().delete()
        r = self.client.get(reverse('metrologia:extrair_planilha_controle'))
        self.assertRedirects(r, reverse('metrologia:templates_planilha_list'))

    def test_mapeamento_manual_valida_letras(self):
        url = reverse('metrologia:template_planilha_mapeamento', args=[self.template.id])
        self.client.post(url, {'primeira_linha_dados': '6', 'col_codigo': 'B', 'col_setor': 'B'})
        self.template.refresh_from_db()
        self.assertEqual(self.template.mapeamento_colunas['setor'], 'D')  # nada foi salvo
        self.client.post(url, {'primeira_linha_dados': '7', 'col_codigo': 'c', 'col_setor': 'D',
                               'prefixo_aba': 'Eq. '})
        self.template.refresh_from_db()
        self.assertEqual(self.template.mapeamento_colunas, {'codigo': 'C', 'setor': 'D'})
        self.assertEqual(self.template.primeira_linha_dados, 7)
        self.assertEqual(self.template.prefixo_aba, 'Eq. ')

    def test_download_devolve_arquivo_original(self):
        r = self.client.get(reverse('metrologia:template_planilha_download', args=[self.template.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, base64.b64decode(self.template.arquivo_base64))

    def test_exige_login(self):
        self.client.logout()
        r = self.client.get(reverse('metrologia:templates_planilha_list'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r['Location'])


class ImportacaoAplicacaoDocumentoTests(_Base):
    def _planilha(self, linhas):
        """Planilha FOR.139 com (codigo, aplicacao, documento) por linha, em uma aba."""
        wb = openpyxl.load_workbook(io.BytesIO(svc.conteudo_do_template(self.template)))
        ws = wb.active
        for i, (cod, apl, doc) in enumerate(linhas):
            ws[f'B{6 + i}'], ws[f'L{6 + i}'], ws[f'W{6 + i}'] = cod, apl, doc
        wb.create_sheet('Resumo')['A1'] = 'nada a ver'
        saida = io.BytesIO()
        wb.save(saida)
        return saida.getvalue()

    def setUp(self):
        super().setUp()
        from metrologia.services import importacao_planilha_service as imp
        self.imp = imp
        self.a = Instrumento.objects.create(tag='BA-01', descricao='Balança')
        self.b = Instrumento.objects.create(tag='BA-02', descricao='Balança', aplicacao='Já tinha')

    def test_simulacao_nao_grava(self):
        rel = self.imp.importar(self._planilha([('BA-01', 'Pesar', 'POP.1')]))
        self.assertEqual(len(rel['atualizados']), 1)
        self.a.refresh_from_db()
        self.assertEqual(self.a.aplicacao, '')
        self.assertEqual(rel['abas_ignoradas'], ['Resumo'])

    def test_grava_so_campos_vazios_e_reporta_conflito(self):
        rel = self.imp.importar(self._planilha([
            ('ba-01 ', 'Pesar', 'POP.1'), ('BA-02', 'Outra', 'POP.2'), ('XX-99', 'a', 'b')]), aplicar=True)
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.aplicacao, self.a.documento_referencia), ('Pesar', 'POP.1'))
        self.assertEqual((self.b.aplicacao, self.b.documento_referencia), ('Já tinha', 'POP.2'))
        self.assertEqual(rel['nao_encontrados'], ['XX-99'])
        self.assertEqual([c['tag'] for c in rel['conflitos']], ['BA-02'])

    def test_sobrescrever_troca_o_existente(self):
        self.imp.importar(self._planilha([('BA-02', 'Outra', '')]), aplicar=True, sobrescrever=True)
        self.b.refresh_from_db()
        self.assertEqual(self.b.aplicacao, 'Outra')

    def test_ultimo_valor_vence_e_sinaliza_variacao_vazios_ignorados(self):
        rel = self.imp.importar(self._planilha([
            ('BA-01', 'Antigo', 'N/A'), ('BA-01', 'Recente', '-'), ('BA-01', '', None)]), aplicar=True)
        self.a.refresh_from_db()
        self.assertEqual(self.a.aplicacao, 'Recente')
        self.assertEqual(self.a.documento_referencia, '')
        self.assertEqual(rel['com_variacoes'], [{'tag': 'BA-01', 'campos': ['aplicacao']}])

    def test_documento_longo_nao_e_importado(self):
        rel = self.imp.importar(self._planilha([('BA-01', 'x', 'D' * 300)]), aplicar=True)
        self.a.refresh_from_db()
        self.assertEqual(self.a.documento_referencia, '')
        self.assertEqual(rel['valores_longos'][0]['tamanho'], 300)

    def test_view_simula_e_aplica(self):
        url = reverse('metrologia:importar_aplicacao_documento')
        dados = self._planilha([('BA-01', 'Pesar', 'POP.1')])
        self.client.post(url, {'arquivo': SimpleUploadedFile('p.xlsx', dados)})
        self.a.refresh_from_db()
        self.assertEqual(self.a.aplicacao, '')
        self.client.post(url, {'arquivo': SimpleUploadedFile('p.xlsx', dados), 'aplicar': 'on'})
        self.a.refresh_from_db()
        self.assertEqual(self.a.aplicacao, 'Pesar')

    def test_arquivo_invalido(self):
        r = self.client.post(reverse('metrologia:importar_aplicacao_documento'),
                             {'arquivo': SimpleUploadedFile('p.xlsx', b'lixo')}, follow=True)
        self.assertContains(r, 'Não foi possível abrir')


class FrequenciaHerdaCategoriaTests(_Base):
    def test_instrumento_sem_frequencia_herda_da_categoria(self):
        self.cat_bal.frequencia_calibracao_meses = 6
        self.cat_bal.save()
        inst = Instrumento.objects.create(tag='BA-01', descricao='x', categoria=self.cat_bal)
        self.assertIsNone(inst.frequencia_meses)
        self.assertEqual(inst.frequencia_efetiva_meses, 6)
        inst.frequencia_meses = 3
        self.assertEqual(inst.frequencia_efetiva_meses, 3)  # valor próprio vence
        sem_cat = Instrumento.objects.create(tag='ZZ-01', descricao='y')
        self.assertEqual(sem_cat.frequencia_efetiva_meses, 12)

    def test_proxima_data_do_historico_usa_periodicidade_da_categoria(self):
        self.cat_bal.frequencia_calibracao_meses = 6
        self.cat_bal.save()
        inst = Instrumento.objects.create(tag='BA-01', descricao='x', categoria=self.cat_bal)
        h = HistoricoCalibracao.objects.create(instrumento=inst, data_calibracao=date(2025, 1, 10),
                                               numero_certificado='A1')
        self.assertEqual(h.proxima_calibracao, date(2025, 7, 10))
        inst.refresh_from_db()
        self.assertEqual(inst.data_proxima_calibracao, date(2025, 7, 10))

    def test_planilha_usa_frequencia_da_categoria_no_edate_e_no_texto(self):
        self.cat_bal.frequencia_calibracao_meses = 6
        self.cat_bal.save()
        inst = Instrumento.objects.create(tag='BA-01', descricao='x', categoria=self.cat_bal)
        HistoricoCalibracao.objects.create(instrumento=inst, data_calibracao=date(2025, 1, 10),
                                           numero_certificado='A1')
        dados, _ = svc.gerar_planilha(self.template, [self.cat_bal])
        ws = openpyxl.load_workbook(io.BytesIO(dados))['Equipamento Balança']
        self.assertEqual(ws['P6'].value, 'Semestral')
        self.assertEqual(ws['U6'].value, '=EDATE(R6,6)')  # sem data fixa: bate com a automação

    def test_categoria_com_nova_frequencia_aplicada_aos_instrumentos_faz_herdar(self):
        inst = Instrumento.objects.create(tag='BA-01', descricao='x', categoria=self.cat_bal,
                                          frequencia_meses=12)
        HistoricoCalibracao.objects.create(instrumento=inst, data_calibracao=date(2025, 1, 10),
                                           numero_certificado='A1')
        r = self.client.post(
            reverse('metrologia:categoria_bulk_update_frequencia', args=[self.cat_bal.id]),
            {'frequencia_calibracao_meses': '4', 'aplicar_instrumentos': 'on'})
        self.assertEqual(r.status_code, 302)
        inst.refresh_from_db()
        self.assertIsNone(inst.frequencia_meses)
        self.assertEqual(inst.frequencia_efetiva_meses, 4)
        self.assertEqual(inst.data_proxima_calibracao, date(2025, 5, 10))

    def test_edicao_com_campo_vazio_volta_a_herdar(self):
        inst = Instrumento.objects.create(tag='BA-01', descricao='x', categoria=self.cat_bal,
                                          frequencia_meses=3)
        from importlib import import_module
        migra = import_module('metrologia.migrations.0051_instrumento_herdar_frequencia_categoria')
        self.cat_bal.frequencia_calibracao_meses = 3
        self.cat_bal.save()
        from django.apps import apps
        migra.herdar(apps, None)
        inst.refresh_from_db()
        self.assertIsNone(inst.frequencia_meses)  # igual à categoria -> herda
        outra = Instrumento.objects.create(tag='BA-02', descricao='x', categoria=self.cat_bal,
                                           frequencia_meses=24)
        migra.herdar(apps, None)
        outra.refresh_from_db()
        self.assertEqual(outra.frequencia_meses, 24)  # valor próprio diferente é preservado


class EquipamentoSubstituidoTests(_Base):
    """Código herdado por outro equipamento: cada calibração mostra o equipamento calibrado."""

    def setUp(self):
        super().setUp()
        from metrologia.services import importacao_planilha_service as imp
        self.imp = imp
        self.inst = Instrumento.objects.create(
            tag='TH-01', descricao='Termohigrômetro', fabricante='Minipa', modelo='MT-241 A', serie='3022347')

    def _hist(self, dia, cert, **kw):
        return HistoricoCalibracao.objects.create(
            instrumento=self.inst, data_calibracao=dia, numero_certificado=cert, **kw)

    def _linhas(self):
        return {l['numero_certificado']: l for l in svc.linhas_do_instrumento(self.inst)}

    def test_nova_calibracao_guarda_o_equipamento_da_epoca(self):
        h = self._hist(date(2023, 7, 7), '1691/23')
        self.assertEqual((h.equip_fabricante, h.equip_modelo, h.equip_serie), ('Minipa', 'MT-241 A', '3022347'))

    def test_substituicao_preserva_o_equipamento_antigo(self):
        self._hist(date(2023, 7, 7), '1691/23')
        self.inst.registrar_identidade_nos_historicos(status='Inativo')
        self.inst.fabricante, self.inst.modelo, self.inst.serie = 'AKSO', 'AK28new', 'X1'
        self.inst.save()
        self._hist(date(2025, 8, 11), 'ABC25')
        linhas = self._linhas()
        self.assertEqual((linhas['1691/23']['fabricante'], linhas['1691/23']['serie']), ('Minipa', '3022347'))
        self.assertEqual(linhas['1691/23']['status_equipamento'], 'Inativo')
        self.assertEqual((linhas['ABC25']['fabricante'], linhas['ABC25']['serie']), ('AKSO', 'X1'))
        self.assertEqual(linhas['ABC25']['status_equipamento'], 'Ativo')

    def test_historico_sem_identidade_usa_o_cadastro_atual(self):
        h = self._hist(date(2023, 7, 7), '1691/23')
        HistoricoCalibracao.objects.filter(pk=h.pk).update(equip_fabricante='', equip_modelo='', equip_serie='')
        self.assertEqual(self._linhas()['1691/23']['fabricante'], 'Minipa')

    def _planilha(self, linhas):
        wb = openpyxl.load_workbook(io.BytesIO(svc.conteudo_do_template(self.template)))
        ws = wb.active
        for i, (cod, fab, mod, ser, st, cert, dia, link) in enumerate(linhas):
            n = 6 + i
            ws[f'B{n}'], ws[f'F{n}'], ws[f'G{n}'], ws[f'H{n}'], ws[f'Q{n}'] = cod, fab, mod, ser, st
            ws[f'S{n}'], ws[f'R{n}'] = cert, dia
            if link:
                ws[f'T{n}'] = cert
                ws[f'T{n}'].hyperlink = link
        saida = io.BytesIO()
        wb.save(saida)
        return saida.getvalue()

    def test_importa_historico_tolerando_data_trocada(self):
        h1 = self._hist(date(2023, 4, 7), '1676/23')   # sistema com dia/mês invertidos
        h2 = self._hist(date(2025, 8, 11), 'ABC25')
        arq = self._planilha([
            ('TH-01', 'Minipa', 'MT-241 A', '3022347', 'Inativo', '1676/23', date(2023, 7, 4), 'https://x.test/1'),
            ('TH-01', 'AKSO', 'AK28new', 'X1', 'Ativo', 'ABC25', date(2025, 8, 11), ''),
            ('TH-01', 'AKSO', 'AK28new', 'X1', 'Ativo', 'NOVO26', date(2026, 5, 20), ''),
            ('ZZ-9', 'a', 'b', 'c', 'Ativo', 'Q1', date(2026, 1, 1), ''),
        ])
        simul = self.imp.importar_historico(arq)
        h1.refresh_from_db(); self.assertEqual(h1.equip_status, '')
        self.assertEqual(len(simul['datas_trocadas']), 1)
        self.assertEqual(len(simul['sem_correspondencia']), 1)
        self.assertEqual(simul['tags_nao_encontradas'], ['ZZ-9'])

        self.inst.fabricante = 'AKSO'; self.inst.save()
        # como em produção logo após a migração: calibrações existentes sem identidade gravada
        HistoricoCalibracao.objects.filter(pk__in=[h1.pk, h2.pk]).update(
            equip_fabricante='', equip_modelo='', equip_serie='')
        self.imp.importar_historico(arq, aplicar=True)
        h1.refresh_from_db(); h2.refresh_from_db()
        self.assertEqual((h1.equip_fabricante, h1.equip_status, h1.link_certificado), ('Minipa', 'Inativo', 'https://x.test/1'))
        self.assertEqual(h1.data_calibracao, date(2023, 4, 7))  # a data não é alterada
        self.assertEqual(h2.equip_serie, 'X1')

    def test_normaliza_ifs_com_prefixo_xludf(self):
        wb = openpyxl.Workbook(); ws = wb.active
        ws['A1'] = '=IF(1,2,_xludf.ifs(1<2,"a",1>2,"b"))'
        ws['A2'] = '=ifs(1<2,"a")'
        svc._normalizar_formulas(ws)
        self.assertEqual(ws['A1'].value, '=IF(1,2,_xlfn.IFS(1<2,"a",1>2,"b"))')
        self.assertEqual(ws['A2'].value, '=_xlfn.IFS(1<2,"a")')

    def test_corrige_datas_invertidas_em_simulacao_e_aplicando(self):
        h = self._hist(date(2023, 4, 7), '1676/23', data_aprovacao=date(2023, 7, 22))
        ok = self._hist(date(2025, 8, 11), 'ABC25')
        arq = self._planilha([
            ('TH-01', 'Minipa', 'MT', '1', 'Inativo', '1676/23', date(2023, 7, 4), ''),
            ('TH-01', 'AKSO', 'AK', '2', 'Ativo', 'ABC25', date(2025, 8, 11), ''),
        ])
        wb = openpyxl.load_workbook(io.BytesIO(arq)); ws = wb.active
        ws['AH6'] = date(2023, 7, 22); ws['AH7'] = date(2025, 8, 11)
        b = io.BytesIO(); wb.save(b); arq = b.getvalue()

        rel = self.imp.corrigir_datas_invertidas(arq)
        self.assertEqual((len(rel['corrigidas']), rel['ja_corretas']), (1, 1))
        h.refresh_from_db(); self.assertEqual(h.data_calibracao, date(2023, 4, 7))

        self.imp.corrigir_datas_invertidas(arq, aplicar=True)
        h.refresh_from_db(); ok.refresh_from_db()
        self.assertEqual(h.data_calibracao, date(2023, 7, 4))
        self.assertEqual(h.proxima_calibracao, date(2024, 7, 4))
        self.assertEqual(h.data_aprovacao, date(2023, 7, 22))
        self.assertEqual(ok.data_calibracao, date(2025, 8, 11))


class PendenciasPreenchimentoTests(_Base):
    def setUp(self):
        super().setUp()
        from metrologia.services import pendencias_preenchimento_service as pend
        self.pend = pend
        self.inst = Instrumento.objects.create(tag='BA-01', descricao='Balança', categoria=self.cat_bal)
        self.fx = FaixaMedicao.objects.create(
            instrumento=self.inst, unidade=self.kg, valor_minimo=0, valor_maximo=100)
        self.h = HistoricoCalibracao.objects.create(
            instrumento=self.inst, data_calibracao=date(2026, 1, 10), numero_certificado='C1')
        self.r = ResultadoFaixaCalibracao.objects.create(
            historico=self.h, faixa=self.fx, valor_minimo=0, valor_maximo=100)

    def test_contagens_e_preenchimento(self):
        c = self.pend.contagens()
        # 'aplicacao_unidade' só existe para equipamento com mais de uma unidade
        sem_registro = ('aplicacao_unidade', 'anexo_padrao')  # dependem de várias unidades / de um padrão
        self.assertTrue(all(c[k] == 1 for k in self.pend.TIPOS if k not in sem_registro), c)
        self.assertEqual(c['aplicacao_unidade'], 0)
        self.assertEqual(c['anexo_padrao'], 0)
        self.pend.salvar('aplicacao', self.inst.pk, 'Pesar')
        self.pend.salvar('nominal', self.fx.pk, '50,5')
        self.pend.salvar('tolerancia', self.fx.pk, '2')
        self.pend.salvar('link_certificado', self.h.pk, 'https://drive.test/x')
        self.pend.salvar('criterio_resultado', self.h.pk, 'FAIXA_TRABALHO')
        self.pend.salvar('erro', self.r.pk, '0,3')
        self.pend.salvar('incerteza', self.r.pk, '0,31')
        self.pend.salvar('documento_referencia', self.inst.pk, 'PCP.049')
        self.pend.salvar('padroes_utilizados', self.h.pk, 'PAD-01')
        self.assertEqual(self.pend.contagens()['anexo_padrao'], 1)  # padrão criado, ainda sem anexo
        self.assertEqual(self.pend.contagens()['anexo_certificado'], 0)  # o link já preencheu
        padrao = self.h.padroes_arquivo.get()
        self.pend.salvar('anexo_padrao', padrao.pk, 'https://drive.test/padrao')
        self.assertTrue(all(v == 0 for v in self.pend.contagens().values()))
        self.r.refresh_from_db()
        self.assertEqual(self.r.eme, Decimal('0.61'))
        self.assertEqual(svc.linhas_do_instrumento(Instrumento.objects.get(pk=self.inst.pk))[0]['resultado_escolhido'],
                         'Faixa de Trabalho')

    def test_padrao_reutilizado_herda_anexo_e_auxiliar_opcional(self):
        from metrologia.models import ArquivoPadrao
        outra = HistoricoCalibracao.objects.create(
            instrumento=self.inst, data_calibracao=date(2025, 1, 5), numero_certificado='C0')
        ArquivoPadrao.objects.create(historico=outra, nome='PAD-01', link='https://drive.test/p1')
        self.assertIn(('https://drive.test/p1', 'cert. C0 — 05/01/2025'),
                      self.pend.sugestoes_anexo(ArquivoPadrao(nome='pad-01', tipo='PADRAO')))
        self.assertIn('PAD-01', self.pend.codigos_conhecidos())
        self.pend.salvar('padroes_utilizados', self.h.pk, 'pad-01; aux:TERM-9')
        p = self.h.padroes_arquivo.get(tipo='PADRAO')
        self.assertEqual((p.nome, p.link), ('PAD-01', 'https://drive.test/p1'))  # herdou, sem pendência de anexo
        self.assertEqual(self.h.padroes_arquivo.filter(tipo='AUXILIAR').count(), 1)
        self.assertEqual(self.pend.contagens()['anexo_padrao'], 0)  # auxiliar sem anexo não é pendência

    def test_faixa_rejeitada_nao_gera_pendencia_de_erro_incerteza_nem_criterio(self):
        self.r.rejeitada = True
        self.r.justificativa_rejeicao = 'Certificado não cobre a faixa de trabalho solicitada.'
        self.r.save()
        c = self.pend.contagens()
        self.assertEqual((c['erro'], c['incerteza'], c['criterio_resultado']), (0, 0, 0))
        self.assertEqual(c['link_certificado'], 1)  # o restante continua pendente

    def test_faixa_rejeitada_com_evidencias_pelo_modal(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import RequestFactory
        from metrologia.views.views import aplicar_edicao_historico_modal
        rf = RequestFactory()
        k = self.r.pk
        req = rf.post('/x', {'data_calibracao': '2026-01-10', f'rejeitada_faixa_{k}': 'on',
                             f'justificativa_rejeicao_{k}': 'fora da faixa',
                             f'resultado_encontrado_{k}': 'cobre 0 a 50',
                             f'evidencias_{k}': [SimpleUploadedFile('a.pdf', b'%PDF-1'), SimpleUploadedFile('b.png', b'x')]})
        aplicar_edicao_historico_modal(req, self.h)
        self.r.refresh_from_db()
        self.assertTrue(self.r.rejeitada)
        self.assertEqual(self.r.evidencias.count(), 2)
        self.assertEqual(self.h.criterio_resultado, '')  # nada é alterado automaticamente
        ev = self.r.evidencias.first()
        req = rf.post('/x', {'data_calibracao': '2026-01-10', f'rejeitada_faixa_{k}': 'on',
                             f'justificativa_rejeicao_{k}': 'fora da faixa', f'remover_evidencia_{k}': str(ev.pk)})
        aplicar_edicao_historico_modal(req, self.h)
        self.assertEqual(self.r.evidencias.count(), 1)
        req = rf.post('/x', {'data_calibracao': '2026-01-10', f'erro_faixa_{k}': '0,1', f'incerteza_faixa_{k}': '0,1'})
        aplicar_edicao_historico_modal(req, self.h)  # desmarcar limpa a rejeição e as evidências
        self.r.refresh_from_db()
        self.assertFalse(self.r.rejeitada)
        self.assertEqual((self.r.evidencias.count(), self.r.justificativa_rejeicao), (0, ''))

    def test_nao_atende_preserva_erro_incerteza_e_reprovacao_reprova_certificado(self):
        from django.test import RequestFactory
        from metrologia.views.views import aplicar_edicao_historico_modal
        rf = RequestFactory()
        k = self.r.pk
        dados = {'data_calibracao': '2026-01-10', f'rejeitada_faixa_{k}': 'on',
                 f'justificativa_rejeicao_{k}': 'fora da faixa',
                 f'erro_faixa_{k}': '2,52', f'incerteza_faixa_{k}': '17,2',
                 f'tipo_rejeicao_{k}': 'RESTRICAO'}
        aplicar_edicao_historico_modal(rf.post('/x', dados), self.h)
        self.r.refresh_from_db()
        self.h.refresh_from_db()
        self.assertTrue(self.r.rejeitada)
        self.assertEqual((str(self.r.erro), str(self.r.incerteza)), ('2.5200', '17.2000'))
        self.assertEqual(self.r.tipo_rejeicao, 'RESTRICAO')
        self.assertNotEqual(self.h.resultado, 'REPROVADO')
        dados[f'tipo_rejeicao_{k}'] = 'REPROVACAO'
        aplicar_edicao_historico_modal(rf.post('/x', dados), self.h)
        self.r.refresh_from_db()
        self.h.refresh_from_db()
        self.assertEqual(self.r.tipo_rejeicao, 'REPROVACAO')
        self.assertEqual(self.h.resultado, 'REPROVADO')

    def test_marcar_nao_atende_em_lote_pela_tela(self):
        url = reverse('metrologia:pendencias_preenchimento')
        r = self.client.post(url, {'tipo': 'erro', 'acao': 'nao_atende', 'sel': [self.r.pk]})
        self.r.refresh_from_db()
        self.assertFalse(self.r.rejeitada)  # sem justificativa não grava
        r = self.client.post(url, {'tipo': 'erro', 'acao': 'nao_atende', 'sel': [self.r.pk],
                                   'justificativa': 'Certificado não cobre a faixa', 'tag': 'BA-01'})
        self.assertEqual(r.status_code, 302)
        self.r.refresh_from_db()
        self.assertTrue(self.r.rejeitada)
        self.assertEqual(self.r.justificativa_rejeicao, 'Certificado não cobre a faixa')
        c = self.pend.contagens()
        self.assertEqual((c['erro'], c['incerteza']), (0, 0))
        self.assertContains(self.client.get(url, {'tipo': 'erro', 'tag': 'BA-01'}), 'Marcar selecionadas')

    def test_criterio_faixa_de_trabalho_nao_exige_erro_e_incerteza(self):
        self.h.criterio_resultado = 'FAIXA_TRABALHO'
        self.h.save()
        c = self.pend.contagens()
        self.assertEqual((c['erro'], c['incerteza']), (0, 0))
        self.h.criterio_resultado = 'MAIOR_ERRO_INCERTEZA'
        self.h.save()
        c = self.pend.contagens()
        self.assertEqual((c['erro'], c['incerteza']), (1, 1))

    def test_rbc_nao_exige_padroes(self):
        self.h.tem_selo_rbc = True
        self.h.save()
        c = self.pend.contagens()
        self.assertEqual((c['padroes_utilizados'], c['anexo_padrao']), (0, 0))

    def test_valores_invalidos_e_vazios(self):
        self.assertFalse(self.pend.salvar('aplicacao', self.inst.pk, '  '))
        for tipo, pk, v in (('nominal', self.fx.pk, 'abc'), ('link_certificado', self.h.pk, 'drive/x'),
                            ('criterio_resultado', self.h.pk, 'X')):
            with self.assertRaises(self.pend.ErroPreenchimento):
                self.pend.salvar(tipo, pk, v)

    def test_tela_lista_e_grava_e_exporta(self):
        url = reverse('metrologia:pendencias_preenchimento')
        self.assertContains(self.client.get(url), 'Pendências de preenchimento')
        self.assertContains(self.client.get(url, {'tipo': 'aplicacao'}), 'BA-01')
        r = self.client.post(url, {'tipo': 'aplicacao', f'v_{self.inst.pk}': 'Pesar'})
        self.assertEqual(r.status_code, 302)
        self.inst.refresh_from_db(); self.assertEqual(self.inst.aplicacao, 'Pesar')
        xl = self.client.get(url, {'tipo': 'documento_referencia', 'formato': 'xlsx'})
        self.assertEqual(openpyxl.load_workbook(io.BytesIO(xl.content)).active['C2'].value, 'BA-01')


class AnaliseSemErroTests(_Base):
    def test_analise_nao_da_value_quando_falta_erro_ou_tolerancia(self):
        conteudo, _ = svc.gerar_planilha(self.template, CategoriaInstrumento.objects.all(), preencher=False)
        ws = openpyxl.load_workbook(io.BytesIO(conteudo)).worksheets[0]
        f = ws['AC6'].value
        f = f.text if hasattr(f, 'text') else f
        self.assertIn('NOT(ISNUMBER(AA6))', f)
        self.assertIn('NOT(ISNUMBER(X6))', f)
        self.assertIn('_xlfn.IFS', f)


class PendenciasPorCategoriaTests(PendenciasPreenchimentoTests):
    def test_visao_por_categoria_agrupa_e_grava(self):
        outra = Instrumento.objects.create(tag='TE-01', descricao='Termômetro', categoria=self.cat_term)
        por_cat = self.pend.contagens_por_categoria()
        # erro e incerteza aparecem juntos (1 linha por resultado) na visão por categoria: 12 tipos
        # - aplicacao_unidade - anexo_padrao (dependem de várias unidades / de um padrão) - 1 (erro+incerteza)
        self.assertEqual(por_cat[self.cat_bal.pk], 9)
        self.assertEqual(por_cat[self.cat_term.pk], 2)  # aplicação e documento

        grupos = self.pend.pendencias_da_categoria(self.cat_bal.pk)
        self.assertEqual([g['tag'] for g in grupos], ['BA-01'])
        self.assertEqual(len(grupos[0]['itens']), 9)

        url = reverse('metrologia:pendencias_preenchimento')
        r = self.client.get(url, {'visao': 'categoria', 'categoria': self.cat_bal.pk})
        self.assertContains(r, 'BA-01'); self.assertNotContains(r, 'TE-01')
        item = next(i for i in grupos[0]['itens'] if i['tipo'] == 'aplicacao')
        r = self.client.post(url, {'visao': 'categoria', 'categoria': self.cat_bal.pk,
                                   f"c_aplicacao_{item['pk']}": 'Pesar'})
        self.assertEqual(r.status_code, 302)
        self.inst.refresh_from_db(); self.assertEqual(self.inst.aplicacao, 'Pesar')
        self.assertEqual(self.pend.pendencias_da_categoria(None), [])
        self.assertEqual(outra.categoria_id, self.cat_term.pk)


class PendenciasImportacaoExcelTests(PendenciasPreenchimentoTests):
    def _preencher(self, conteudo, valores):
        wb = openpyxl.load_workbook(io.BytesIO(conteudo)); ws = wb['Pendências']
        for row in ws.iter_rows(min_row=2):
            v = valores.get(row[0].value)
            if v is not None:
                row[5].value = v
        b = io.BytesIO(); wb.save(b)
        return b.getvalue()

    def test_exporta_preenche_e_reimporta(self):
        arq = self.pend.exportar_xlsx()
        ws = openpyxl.load_workbook(io.BytesIO(arq))['Pendências']
        self.assertEqual(ws.max_row - 1, 10)
        cheio = self._preencher(arq, {
            'aplicacao': 'Pesar', 'nominal': '50,5', 'erro': '0,3', 'incerteza': '0,31',
            'criterio_resultado': 'Faixa de Trabalho', 'link_certificado': 'drive/errado'})

        simul = self.pend.importar_xlsx(cheio)
        self.assertEqual((simul['gravaveis'], len(simul['erros']), simul['em_branco']), (5, 1, 4))
        self.inst.refresh_from_db(); self.assertEqual(self.inst.aplicacao, '')  # simulação não grava

        rel = self.pend.importar_xlsx(cheio, aplicar=True)
        self.assertEqual(rel['gravaveis'], 5)
        self.inst.refresh_from_db(); self.h.refresh_from_db(); self.r.refresh_from_db()
        self.assertEqual(self.inst.aplicacao, 'Pesar')
        self.assertEqual(self.h.criterio_resultado, 'FAIXA_TRABALHO')
        self.assertEqual(self.h.link_certificado or '', '')   # link inválido recusado
        self.assertEqual(self.r.eme, Decimal('0.61'))

    def test_planilha_fora_do_padrao_e_exportacao_por_categoria(self):
        wb = openpyxl.Workbook(); wb.active['A1'] = 'x'
        b = io.BytesIO(); wb.save(b)
        with self.assertRaises(self.pend.ErroPreenchimento):
            self.pend.importar_xlsx(b.getvalue())
        Instrumento.objects.create(tag='TE-01', descricao='Termômetro', categoria=self.cat_term)
        ws = openpyxl.load_workbook(io.BytesIO(self.pend.exportar_xlsx(None, self.cat_term.pk)))['Pendências']
        self.assertEqual({r[2].value for r in ws.iter_rows(min_row=2)}, {'TE-01'})

    def test_view_importar(self):
        arq = self._preencher(self.pend.exportar_xlsx(), {'aplicacao': 'Pesar'})
        r = self.client.post(reverse('metrologia:pendencias_preenchimento_importar'),
                             {'arquivo': SimpleUploadedFile('p.xlsx', arq), 'aplicar': 'on'})
        self.assertEqual(r.status_code, 302)
        self.inst.refresh_from_db(); self.assertEqual(self.inst.aplicacao, 'Pesar')


class AplicacaoPorUnidadeTests(_Base):
    def setUp(self):
        super().setUp()
        from metrologia.services import pendencias_preenchimento_service as pend
        from metrologia.services import importacao_planilha_service as imp
        self.pend, self.imp = pend, imp
        self.c = UnidadeMedida.objects.create(nome='°C')
        self.pct = UnidadeMedida.objects.create(nome='%')
        self.inst = Instrumento.objects.create(
            tag='TH-01', descricao='Termohigrômetro', categoria=self.cat_term, aplicacao='Geral')
        self.f_c = FaixaMedicao.objects.create(instrumento=self.inst, unidade=self.c, valor_minimo=-20, valor_maximo=70)
        self.f_c2 = FaixaMedicao.objects.create(instrumento=self.inst, unidade=self.c, valor_minimo=5, valor_maximo=15)
        self.f_p = FaixaMedicao.objects.create(instrumento=self.inst, unidade=self.pct, valor_minimo=20, valor_maximo=99)

    def test_pendencia_uma_por_unidade_e_extracao(self):
        self.assertEqual(self.pend.queryset('aplicacao_unidade').count(), 2)   # °C e %
        self.assertEqual(self.pend.queryset('aplicacao').count(), 0)           # a geral não vale
        for fx, txt in ((self.f_c, 'Temperatura da câmara'), (self.f_p, 'Umidade do ambiente')):
            self.pend.salvar('aplicacao_unidade', fx.pk, txt)
        self.assertEqual(self.pend.queryset('aplicacao_unidade').count(), 0)
        linhas = svc.linhas_do_instrumento(Instrumento.objects.get(pk=self.inst.pk))
        por_un = {l['unidade']: l['aplicacao'] for l in linhas}
        self.assertEqual(por_un, {'°C': 'Temperatura da câmara', '%': 'Umidade do ambiente'})

    def test_instrumento_de_uma_unidade_continua_com_aplicacao_geral(self):
        unico = Instrumento.objects.create(tag='BA-01', descricao='Balança', categoria=self.cat_bal)
        FaixaMedicao.objects.create(instrumento=unico, unidade=self.kg, valor_minimo=0, valor_maximo=10)
        self.assertEqual(self.pend.queryset('aplicacao').filter(pk=unico.pk).count(), 1)
        self.assertNotIn(unico.pk, {f.instrumento_id for f in self.pend.queryset('aplicacao_unidade')})

    def test_importa_aplicacao_por_unidade(self):
        wb = openpyxl.load_workbook(io.BytesIO(svc.conteudo_do_template(self.template)))
        ws = wb.active
        for i, (un, apl) in enumerate((('ºC', 'Temperatura'), ('%', 'Umidade'))):
            ws[f'B{6 + i}'], ws[f'K{6 + i}'], ws[f'L{6 + i}'] = 'TH-01', un, apl
        b = io.BytesIO(); wb.save(b)
        self.imp.importar(b.getvalue(), aplicar=True, sobrescrever=True)
        valores = {a.unidade.nome: a.aplicacao for a in self.inst.aplicacoes_unidade.all()}
        self.assertEqual(valores, {'°C': 'Temperatura', '%': 'Umidade'})

    def test_restricao_e_por_unidade(self):
        h = HistoricoCalibracao.objects.create(
            instrumento=self.inst, data_calibracao=date(2026, 1, 10), numero_certificado='C1')
        for fx, res in ((self.f_c, 'REPROVADO'), (self.f_c2, 'REPROVADO'), (self.f_p, 'APROVADO_SEM_CORRECAO')):
            r = ResultadoFaixaCalibracao.objects.create(
                historico=h, faixa=fx, valor_minimo=fx.valor_minimo, valor_maximo=fx.valor_maximo)
            ResultadoFaixaCalibracao.objects.filter(pk=r.pk).update(resultado=res)
        status = {(l['unidade'], l['faixa_indicacao']): l['restricao_status']
                  for l in svc.linhas_do_instrumento(Instrumento.objects.get(pk=self.inst.pk))}
        # todas as faixas de °C reprovaram -> "Reprovado" para °C; % passou
        self.assertEqual(status[('°C', '-20 a 70')], 'Reprovado')
        self.assertEqual(status[('°C', '5 a 15')], 'Reprovado')
        self.assertEqual(status[('%', '20 a 99')], '-')


class CamadasDeOrdenacaoTests(_Base):
    def setUp(self):
        super().setUp()
        from metrologia.services import pendencias_preenchimento_service as pend
        self.pend = pend
        self.a = Instrumento.objects.create(tag='BA-01', descricao='Balança A', categoria=self.cat_bal,
                                            aplicacao='x', documento_referencia='y')
        self.b = Instrumento.objects.create(tag='BA-02', descricao='Balança B', categoria=self.cat_bal,
                                            aplicacao='x', documento_referencia='y')
        for inst, cert, dia in ((self.a, 'C1', date(2026, 1, 10)), (self.a, 'C0', date(2025, 1, 10)),
                                (self.b, 'C1', date(2026, 1, 10))):
            HistoricoCalibracao.objects.create(
                instrumento=inst, data_calibracao=dia, numero_certificado=cert)

    def _itens(self):
        return self.pend.itens_da_categoria(self.cat_bal.pk, so_ultima=False)

    def _titulos(self, ordem):
        return [(l['nivel'], l['titulo'], l['qtd']) for l in self.pend.agrupar(self._itens(), ordem)
                if l['tipo_linha'] == 'cabecalho']

    def test_ordem_valida(self):
        self.assertEqual(self.pend.ordem_valida('tipo, tag,tipo,xx'), ['tipo', 'tag'])
        self.assertEqual(self.pend.ordem_valida(''), [])
        self.assertEqual(self.pend.ordem_valida(None), [])

    def test_tag_depois_certificado(self):
        t = self._titulos(['tag', 'certificado'])
        self.assertEqual(t[0][:2], (0, 'BA-01 — Balança A'))
        # dentro da tag: certificado mais recente primeiro
        self.assertEqual([x[1] for x in t if x[0] == 1][:2], ['Certificado C1 — 10/01/2026', 'Certificado C0 — 10/01/2025'])
        self.assertEqual(sum(1 for x in t if x[0] == 0), 2)

    def test_certificado_depois_tag_inverte_a_hierarquia(self):
        t = self._titulos(['certificado', 'tag'])
        self.assertTrue(t[0][1].startswith('Certificado C1'))
        # o certificado C1 de 10/01/2026 tem duas tags (BA-01 e BA-02) por baixo
        filhos = [x[1] for x in t[1:3]]
        self.assertEqual(filhos, ['BA-01 — Balança A', 'BA-02 — Balança B'])

    def test_tipo_primeiro_e_tres_degraus(self):
        t = self._titulos(['tipo', 'tag', 'certificado'])
        primeiro_tipo = min(self._itens(), key=lambda i: i['ordem_tipo'])['rotulo']
        self.assertEqual(t[0][:2], (0, primeiro_tipo))
        self.assertEqual({x[0] for x in t}, {0, 1, 2})
        linhas = self.pend.agrupar(self._itens(), ['tipo', 'tag', 'certificado'])
        self.assertTrue(all(l['nivel'] == 3 for l in linhas if l['tipo_linha'] == 'item'))

    def test_sem_camadas_e_lista_simples(self):
        linhas = self.pend.agrupar(self._itens(), [])
        self.assertTrue(all(l['tipo_linha'] == 'item' for l in linhas))
        self.assertEqual(len(linhas), len(self._itens()))

    def test_view_aceita_ordem_e_mantem_apos_salvar(self):
        url = reverse('metrologia:pendencias_preenchimento')
        r = self.client.get(url, {'visao': 'categoria', 'categoria': self.cat_bal.pk,
                                  'ordem': 'certificado,tag', 'todas': '1'})
        self.assertContains(r, 'Certificado C1')
        self.assertContains(r, '1º')
        r = self.client.get(url, {'visao': 'categoria', 'categoria': self.cat_bal.pk, 'ordem': 'lixo'})
        self.assertEqual(r.status_code, 200)
        item = next(i for i in self._itens() if i['tipo'] == 'link_certificado')
        r = self.client.post(url, {'visao': 'categoria', 'categoria': self.cat_bal.pk,
                                   'ordem': 'tipo,tag', f"c_link_certificado_{item['pk']}": 'https://d.test/1'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('ordem=tipo,tag', r['Location'])
