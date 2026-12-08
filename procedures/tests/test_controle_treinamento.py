# -*- coding: utf-8 -*-
"""Controle de Treinamento (FOR.092): campos definidos, upload/substituição e extração por período."""
import io
import os
import re
import zipfile
from datetime import date

import openpyxl
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from organization.models import Setor
from procedures.models import Procedimento, RegistroTreinamento, ParticipanteExterno, TemplateDocumentoTreinamento
from procedures.services import controle_treinamento_service as svc
from rh.models import Colaborador

BASE = os.path.join(settings.BASE_DIR, 'FOR.092.r02_Controle_de_Treinamento.xlsx')
User = get_user_model()


def _marcar_tudo():
    return {b: [c['key'] for c in d['campos']] for b, d in svc.CATALOGO.items()}


class ControleTreinamentoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser('adm', 'a@a.com', 'pw')
        setor = Setor.objects.create(nome='Qualidade')
        cls.colab = Colaborador.objects.create(nome_completo='MARIA DA SILVA', matricula='236', cpf='329.988.698-31',
                                               cargo='ASSISTENTE', setor=setor, grupo='Administrativo', is_active=True)
        cls.proc = Procedimento.objects.create(codigo='DOC.032', nome='Política da Qualidade', numero_revisao='1',
                                               area_conhecimento='Qualidade')
        ext = ParticipanteExterno.objects.create(nome_completo='JOAO EXTERNO', cpf='111.222.333-44', empresa='Fornecedor X')
        RegistroTreinamento.objects.create(colaborador=cls.colab, procedimento=cls.proc, tipo='PROCEDIMENTO',
                                           revisao_treinada='01', data_treinamento=date(2026, 6, 4),
                                           carga_horaria='01:40', facilitador_fornecedor='VINICIUS', custo_treinamento=10)
        RegistroTreinamento.objects.create(participante_externo=ext, tipo='REUNIAO', titulo_treinamento='Alinhamento <A&B>',
                                           data_treinamento=date(2026, 6, 20))
        sem_cpf = Colaborador.objects.create(nome_completo='SEM CPF', matricula='900', cpf=None, grupo='Produtivo',
                                             setor=setor, is_active=True)
        RegistroTreinamento.objects.create(colaborador=sem_cpf, tipo='OUTRO', titulo_treinamento='Sem vínculo',
                                           data_treinamento=date(2026, 6, 21))
        RegistroTreinamento.objects.create(colaborador=cls.colab, procedimento=cls.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 7, 2))  # fora do período
        RegistroTreinamento.objects.create(colaborador=cls.colab, procedimento=cls.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=None)  # ainda não treinado

    def _mapa_base(self):
        pl = svc.Planilha(open(BASE, 'rb').read())
        m = svc.mapeamento_vazio()
        m['campos_marcados'] = _marcar_tudo()
        m['fixos'] = {'estado_unidade': 'BA - Bahia', 'empresa': 'Tecnolens - BA', 'vinculo': 'CLT'}
        svc.sugerir_mapeamento(pl, m)
        return pl, m

    def test_deteccao_automatica_pelo_cabecalho(self):
        pl, m = self._mapa_base()
        t = m['blocos']['TREINAMENTO']['colunas']
        self.assertEqual((t['cpf']['ref'], t['titulo']['ref'], t['data_inicio']['ref'], t['carga_horaria']['ref']),
                         ('B', 'P', 'T', 'X'))
        self.assertEqual(m['blocos']['COLABORADOR']['colunas']['nome']['ref'], 'B')
        self.assertEqual(m['blocos']['PARAMETRO']['celulas']['periodo_fim']['ref'], 'C7')
        self.assertEqual(svc.validar_mapeamento(pl, m), [])

    def test_extracao_inclui_todos_os_treinamentos_do_periodo(self):
        _, m = self._mapa_base()
        saida, resumo = svc.gerar_controle(open(BASE, 'rb').read(), m, date(2026, 6, 1), date(2026, 6, 30))
        self.assertEqual(resumo['registros'], 3)
        self.assertEqual(resumo['participantes'], 3)
        self.assertEqual(len(resumo['pendencias']['cpf']), 1)  # colaborador sem CPF: resolvido na tela
        self.assertIsNone(zipfile.ZipFile(io.BytesIO(saida)).testzip())

        wb = openpyxl.load_workbook(io.BytesIO(saida))
        ws = wb['Controle de Treinamento']
        self.assertEqual(ws['B4'].value, 32998869831)
        self.assertEqual(ws['P4'].value, 'DOC.032 - Política da Qualidade - REV01')
        self.assertEqual(ws['R4'].value, 'DOC.032')
        self.assertEqual(ws['S4'].value, 1)
        self.assertEqual(ws['T4'].value.date(), date(2026, 6, 4))
        self.assertEqual(ws['K4'].value, 'BA - Bahia')
        self.assertAlmostEqual(ws['X4'].value.hour * 60 + ws['X4'].value.minute, 100)
        self.assertEqual(ws['P5'].value, 'Alinhamento <A&B>')
        self.assertEqual(ws['L5'].value, 'Reunião')
        self.assertEqual(ws['B6'].value, None)  # sem CPF
        self.assertIsNone(ws['P7'].value)       # nada do mês seguinte / sem data
        # fórmulas do template preservadas
        self.assertIn('XLOOKUP', ws['C4'].value)
        self.assertIn('$X4*24', ws['Z4'].value)
        # Banco de dados e período
        bd = wb['Banco de Dados']
        self.assertEqual([bd['B2'].value, bd['B3'].value], ['JOAO EXTERNO', 'MARIA DA SILVA'])
        self.assertEqual(bd['C2'].value, 'Fornecedor X')
        self.assertEqual(wb['Dashboard']['C6'].value.date(), date(2026, 6, 1))
        self.assertEqual(wb['Dashboard']['C7'].value.date(), date(2026, 6, 30))

    def test_formatacao_e_estrutura_originais_preservadas(self):
        _, m = self._mapa_base()
        saida, _ = svc.gerar_controle(open(BASE, 'rb').read(), m, date(2026, 6, 1), date(2026, 6, 30))
        orig, novo = zipfile.ZipFile(BASE), zipfile.ZipFile(io.BytesIO(saida))
        faltando = set(orig.namelist()) - set(novo.namelist())
        self.assertEqual(faltando, {'xl/calcChain.xml'})  # único descarte (recriado pelo Excel)
        # estilos, temas, validações de dados e cabeçalho/rodapé intactos
        self.assertEqual(orig.read('xl/styles.xml'), novo.read('xl/styles.xml'))
        a = orig.read('xl/worksheets/sheet4.xml').decode()
        b = novo.read('xl/worksheets/sheet4.xml').decode()
        for trecho in (r'<x:dataValidations.*?</x:dataValidations>', r'<x:headerFooter.*?</x:headerFooter>',
                       r'<x:cols>.*?</x:cols>', r'<x:protectedRanges>.*?</x:protectedRanges>'):
            self.assertEqual(re.search(trecho, a, re.S).group(0), re.search(trecho, b, re.S).group(0))
        self.assertIn('fullCalcOnLoad="1"', novo.read('xl/workbook.xml').decode())

    def test_substituicao_de_revisao_realinha_colunas_pelo_cabecalho(self):
        pl, m = self._mapa_base()
        # "nova revisão": insere uma coluna nova antes de "Título" => tudo desloca uma coluna
        zin = zipfile.ZipFile(BASE)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zout:
            for n in zin.namelist():
                d = zin.read(n)
                if n == 'xl/worksheets/sheet4.xml':
                    x = d.decode()

                    def desloca(mm):
                        col, lin = mm.group(1), mm.group(2)
                        num = svc.col_para_num(col)
                        return f'r="{svc.num_para_col(num + 1) if num >= 16 else col}{lin}"'
                    x = re.sub(r'r="([A-Z]+)(\d+)"', desloca, x)
                    d = x.encode()
                zout.writestr(n, d)
        pl2 = svc.Planilha(buf.getvalue())
        probs = svc.validar_mapeamento(pl2, m)
        self.assertTrue(any(p['campo'] == 'titulo' and p['sugestao'] == 'Q' for p in probs))
        self.assertGreater(svc.realinhar(pl2, m), 0)
        self.assertEqual(m['blocos']['TREINAMENTO']['colunas']['titulo']['ref'], 'Q')
        self.assertEqual([p for p in svc.validar_mapeamento(pl2, m) if p['nivel'] == 'erro'], [])

    def test_fluxo_pelas_views(self):
        self.client.login(username='adm', password='pw')
        url = reverse('procedures:controle_treinamento_config')
        self.assertEqual(self.client.get(url).status_code, 200)
        # 1) marca campos antes do upload
        post = {'acao': 'salvar_campos', 'cpf_formato': 'numero', 'fixo__estado_unidade': 'BA - Bahia'}
        r = self.client.post(url, {**post, 'campo__TREINAMENTO': ['cpf', 'titulo', 'data_inicio'],
                                   'campo__COLABORADOR': ['cpf', 'nome'], 'campo__PARAMETRO': ['periodo_inicio', 'periodo_fim']})
        self.assertEqual(r.status_code, 302)
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertEqual(t.mapeamento_campos['campos_marcados']['TREINAMENTO'], ['cpf', 'titulo', 'data_inicio'])
        # 2) upload; posições são detectadas
        with open(BASE, 'rb') as f:
            r = self.client.post(reverse('procedures:controle_treinamento_upload'),
                                 {'arquivo': SimpleUploadedFile('FOR.092.R2 - Controle de Treinamento.xlsx', f.read())})
        t.refresh_from_db()
        self.assertEqual(t.codigo, 'FOR.092.r02')
        self.assertEqual(t.mapeamento_campos['blocos']['TREINAMENTO']['colunas']['titulo']['ref'], 'P')
        self.assertEqual(self.client.get(url).status_code, 200)
        # prévia e geração
        r = self.client.get(reverse('procedures:controle_treinamento_previa'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        self.assertEqual(r.json()['registros'], 3)
        r = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('FOR.092.r02_Controle_de_Treinamento_20260601_20260630.xlsx', r['Content-Disposition'])
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb['Controle de Treinamento']['P4'].value, 'DOC.032 - Política da Qualidade - REV01')
        self.assertIsNone(wb['Controle de Treinamento']['L4'].value)  # campo não marcado não é preenchido

    def test_tags_dinamicas_do_documento(self):
        _, m = self._mapa_base()
        # coloca tags no título do Dashboard (texto compartilhado do arquivo)
        zin, buf = zipfile.ZipFile(BASE), io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zout:
            for n in zin.namelist():
                d = zin.read(n)
                if n == 'xl/sharedStrings.xml':
                    d = d.decode().replace('CONTROLE DE TREINAMENTO',
                                           'CONTROLE {{PERIODO}} | {{TOTAL_TREINAMENTOS}} | {{TOTAL_HORAS}} | {{EMITIDO_POR}}').encode()
                zout.writestr(n, d)
        saida, resumo = svc.gerar_controle(buf.getvalue(), m, date(2026, 6, 1), date(2026, 6, 30), usuario='Ana & Cia')
        self.assertGreaterEqual(resumo['tags'], 4)
        wb = openpyxl.load_workbook(io.BytesIO(saida))
        txt = wb['Dashboard']['F3'].value
        self.assertEqual(txt, 'CONTROLE 01/06/2026 a 30/06/2026 | 3 | 1:40 | Ana & Cia')
        self.assertNotIn('{{', txt)

    def test_guia_de_tags_lista_controle_de_treinamento(self):
        self.client.login(username='adm', password='pw')
        r = self.client.get(reverse('procedures:templates_config'))
        self.assertContains(r, '{{TOTAL_TREINAMENTOS}}')
        self.assertContains(r, '{{PERIODO_INICIO}}')

    def test_padrao_marca_todos_os_campos_ate_personalizar(self):
        self.client.login(username='adm', password='pw')
        with open(BASE, 'rb') as f:  # upload sem nunca ter salvo a marcação
            self.client.post(reverse('procedures:controle_treinamento_upload'),
                             {'arquivo': SimpleUploadedFile('FOR.092.R2.xlsx', f.read())})
        r = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        ws = wb['Controle de Treinamento']
        self.assertEqual(ws['L4'].value, 'Treinamento')           # categoria
        self.assertEqual(ws['R4'].value, 'DOC.032')               # código
        self.assertEqual(ws['AA4'].value, 'Não')                  # necessita eficácia
        self.assertEqual(wb['Dashboard']['C6'].value.date(), date(2026, 6, 1))
        self.assertEqual(wb['Banco de Dados']['B3'].value, 'MARIA DA SILVA')

    def test_volume_real_integridade_e_cobertura(self):
        import time
        colabs = Colaborador.objects.bulk_create([
            Colaborador(nome_completo=f'COLAB {i:03d}', matricula=f'M{i}', cpf=f'{9000000000 + i}', grupo='Produtivo',
                        cargo='OPERADOR', is_active=True) for i in range(300)])
        regs = [RegistroTreinamento(colaborador=colabs[i % 300], procedimento=self.proc, tipo='PROCEDIMENTO',
                                    revisao_treinada='01', data_treinamento=date(2026, 1 + i % 11, 1 + i % 27),
                                    carga_horaria='00:30', facilitador_fornecedor='FAC', metodologia_treinamento='Tradicional',
                                    necessita_avaliacao_eficacia=bool(i % 5 == 0)) for i in range(3763)]
        RegistroTreinamento.objects.bulk_create(regs)
        _, m = self._mapa_base()
        t0 = time.time()
        saida, resumo = svc.gerar_controle(open(BASE, 'rb').read(), m, date(2026, 1, 1), date(2026, 12, 2))
        self.assertLess(time.time() - t0, 30)
        self.assertGreaterEqual(resumo['registros'], 3763)
        orig, novo = zipfile.ZipFile(BASE), zipfile.ZipFile(io.BytesIO(saida))
        self.assertEqual(set(orig.namelist()) - set(novo.namelist()), {'xl/calcChain.xml'})
        for n in novo.namelist():  # gráficos, tabela dinâmica, comentários, imagens seguem idênticos
            if n.startswith(('xl/charts/', 'xl/pivot', 'xl/drawings/', 'xl/media/', 'xl/comments', 'xl/tables/')) \
                    and n != 'xl/pivotCache/pivotCacheDefinition1.xml':  # esta só ganha refreshOnLoad
                self.assertEqual(orig.read(n), novo.read(n), n)
        wb = openpyxl.load_workbook(io.BytesIO(saida), read_only=True)
        ctl = [r for r in wb['Controle de Treinamento'].iter_rows(min_row=4, max_row=7000, max_col=30, values_only=True) if r[15]]
        banco = {r[0] for r in wb['Banco de Dados'].iter_rows(min_row=2, max_col=9, values_only=True) if r[0]}
        self.assertEqual(len(ctl), resumo['registros'])
        self.assertTrue({r[1] for r in ctl if r[1]} <= banco)  # todo CPF da planilha existe no Banco de Dados (busca nunca falha)
        cob = {c['campo']: c for c in resumo['cobertura'] if c['bloco'] == 'TREINAMENTO'}
        self.assertEqual(cob['facilitador']['vazios'], cob['facilitador']['total'] - cob['facilitador']['preenchidos'])
        self.assertEqual(cob['cpf']['vazios'], 1)  # o colaborador sem CPF do setUpTestData

    def test_caracteres_invalidos_em_xml_sao_removidos(self):
        """Nomes com caracteres de controle/U+FFFE deixavam a aba corrompida (o Excel 'reparava' e apagava dados)."""
        Colaborador.objects.create(nome_completo='ZE\x0b\ufffe\x85 RUIM', matricula='777', cpf='555.666.777-88',
                                   grupo='Produtivo', is_active=True)
        RegistroTreinamento.objects.create(colaborador=Colaborador.objects.get(matricula='777'), procedimento=self.proc,
                                           tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 10),
                                           observacoes='obs\x00\x1f ok')
        _, m = self._mapa_base()
        saida, _ = svc.gerar_controle(open(BASE, 'rb').read(), m, date(2026, 6, 1), date(2026, 6, 30))
        wb = openpyxl.load_workbook(io.BytesIO(saida))
        nomes = {wb['Banco de Dados'].cell(r, 2).value for r in range(2, 10)}
        self.assertIn('ZE RUIM', nomes)

    def test_template_que_ja_traz_dados_pode_ser_reutilizado(self):
        """Limpar e regravar a mesma célula (template com extração anterior) não pode quebrar."""
        _, m = self._mapa_base()
        primeira, _ = svc.gerar_controle(open(BASE, 'rb').read(), m, date(2026, 6, 1), date(2026, 6, 30))
        segunda, resumo = svc.gerar_controle(primeira, m, date(2026, 7, 1), date(2026, 7, 31))
        self.assertEqual(resumo['registros'], 1)
        ws = openpyxl.load_workbook(io.BytesIO(segunda))['Controle de Treinamento']
        self.assertEqual(ws['T4'].value.date(), date(2026, 7, 2))
        self.assertIsNone(ws['P5'].value)  # sobras da extração anterior foram limpas

    def test_avisos_de_cpf_agrupados_por_pessoa(self):
        sem_cpf = Colaborador.objects.get(matricula='900')
        for d in (22, 23, 24):
            RegistroTreinamento.objects.create(colaborador=sem_cpf, procedimento=self.proc, tipo='PROCEDIMENTO',
                                               data_treinamento=date(2026, 6, d))
        pl, m = self._mapa_base()
        cpf = svc.preparar(pl, m, date(2026, 6, 1), date(2026, 6, 30))['pendencias']['cpf']
        self.assertEqual(len(cpf), 1)
        self.assertEqual((cpf[0]['nome'], cpf[0]['qtd']), ('SEM CPF', 4))

    # ------------------------------------------------------------------ cadastro mestre / referências do arquivo
    def _template_com(self, banco=None, ajusta_controle=None):
        """Base limpa + linhas pré-existentes no Banco de Dados (e, opcionalmente, ajuste no XML do Controle)."""
        pl = svc.Planilha(open(BASE, 'rb').read())
        if banco:
            pl.escrever_aba('Banco de Dados', 2, [], banco, {})
        if ajusta_controle:
            parte = pl.aba('Controle de Treinamento')['parte']
            pl._txt[parte] = ajusta_controle(pl.xml_aba('Controle de Treinamento'))
        return pl.salvar()

    def _gerar(self, tpl, ini=date(2026, 6, 1), fim=date(2026, 6, 30)):
        pl = svc.Planilha(tpl)
        m = svc.mapeamento_vazio()
        m['fixos'] = {'estado_unidade': 'ba - bahia', 'empresa': 'Tecnolens - BA', 'vinculo': 'CLT', 'metodologia': 'Tradicional'}
        svc.sugerir_mapeamento(pl, m)
        saida, res = svc.gerar_controle(tpl, m, ini, fim)
        return openpyxl.load_workbook(io.BytesIO(saida)), res

    def test_banco_do_arquivo_e_preservado_e_completado(self):
        tpl = self._template_com(banco={
            2: {'A': 32998869831, 'B': 'MARIA (NOME DO ARQUIVO)', 'D': 'Feminino', 'G': 'CARGO DO ARQUIVO', 'H': 'INDUSTRIAL'},
            3: {'A': 11111111111, 'B': 'ZE ANTIGO', 'D': 'Masculino'},
        })
        wb, res = self._gerar(tpl)
        bd = wb['Banco de Dados']
        linhas = {bd.cell(r, 1).value: [bd.cell(r, c).value for c in range(1, 10)] for r in range(2, 12) if bd.cell(r, 1).value}
        maria = linhas[32998869831]
        self.assertEqual((maria[1], maria[3], maria[6], maria[7]), ('MARIA (NOME DO ARQUIVO)', 'Feminino', 'CARGO DO ARQUIVO', 'INDUSTRIAL'))
        self.assertEqual((maria[2], maria[4], maria[5], maria[8]), ('Tecnolens - BA', 236, 'CLT', 'ATIVO'))  # vazios completados
        self.assertEqual(linhas[11111111111][1], 'ZE ANTIGO')                                               # quem não treinou segue lá
        self.assertIn(11122233344, linhas)                                                                   # participante novo foi incluído
        self.assertEqual((res['banco']['ja_existiam'], res['banco']['atualizados'], res['banco']['novos']), (2, 1, 1))
        pend = {p['campo']: p for p in res['banco']['pendencias']}
        self.assertEqual(pend['genero']['vazios'], 1)           # o externo novo não tem gênero no arquivo
        self.assertEqual(pend['genero']['nomes'], ['JOAO EXTERNO'])

    def test_substituir_apaga_o_cadastro_do_arquivo(self):
        tpl = self._template_com(banco={2: {'A': 11111111111, 'B': 'ZE ANTIGO'}})
        pl = svc.Planilha(tpl)
        m = svc.mapeamento_vazio(); m['opcoes']['banco_modo'] = 'substituir'; svc.sugerir_mapeamento(pl, m)
        saida, res = svc.gerar_controle(tpl, m, date(2026, 6, 1), date(2026, 6, 30))
        bd = openpyxl.load_workbook(io.BytesIO(saida))['Banco de Dados']
        self.assertNotIn(11111111111, {bd.cell(r, 1).value for r in range(2, 10)})

    def _gerar_com_tipos(self, tpl, tipos):
        pl = svc.Planilha(tpl)
        m = svc.mapeamento_vazio()
        m['fixos'] = {'estado_unidade': 'BA - Bahia', 'empresa': 'Tecnolens - BA', 'vinculo': 'CLT', 'metodologia': 'Tradicional'}
        m['tipos'] = tipos
        svc.sugerir_mapeamento(pl, m)
        saida, res = svc.gerar_controle(tpl, m, date(2026, 6, 1), date(2026, 6, 30))
        return openpyxl.load_workbook(io.BytesIO(saida)), res

    def test_tipo_so_aceita_administrativo_ou_produtivo(self):
        # centro de custo "INDUSTRIAL" sem regra: nunca vai cru para a coluna Tipo (o Dashboard conta só os dois valores)
        tpl = self._template_com(banco={2: {'A': 32998869831, 'B': 'MARIA', 'H': 'INDUSTRIAL'}})
        wb, res = self._gerar_com_tipos(tpl, {'pessoas': {}, 'centros': {}})
        ws = wb['Controle de Treinamento']
        valores = {ws.cell(r, 14).value for r in range(4, 7)}
        self.assertTrue(valores <= {'Administrativo', 'Produtivo', None})
        self.assertNotIn('INDUSTRIAL', valores)
        # Maria: sem regra para INDUSTRIAL, mas o cadastro de Pessoas traz o grupo "Administrativo"
        self.assertEqual(ws['N4'].value, 'Administrativo')
        # João externo (sem centro, sem grupo): fica pendente e a célula em branco
        self.assertIsNone(ws['N5'].value)
        self.assertIn('JOAO EXTERNO', [x['nome'] for x in res['pendencias']['tipos']['pendentes'] if x['tipo'] == 'pessoa'])

    def test_tipo_por_centro_de_custo_e_por_pessoa(self):
        tpl = self._template_com(banco={2: {'A': 32998869831, 'B': 'MARIA', 'H': 'INDUSTRIAL'}})
        wb, res = self._gerar_com_tipos(tpl, {'pessoas': {}, 'centros': {'industrial': 'Produtivo'}})
        self.assertEqual(wb['Controle de Treinamento']['N4'].value, 'Produtivo')      # regra do centro vence o grupo do cadastro
        pessoas = {x['nome']: x for x in res['pendencias']['tipos']['pessoas']}
        self.assertEqual((pessoas['MARIA DA SILVA']['tipo'], pessoas['MARIA DA SILVA']['origem']), ('Produtivo', 'centro'))
        # exceção para a pessoa vence a regra do centro
        wb, res = self._gerar_com_tipos(tpl, {'pessoas': {f'c:{self.colab.id}': 'Administrativo'}, 'centros': {'industrial': 'Produtivo'}})
        self.assertEqual(wb['Controle de Treinamento']['N4'].value, 'Administrativo')
        pessoas = {x['nome']: x for x in res['pendencias']['tipos']['pessoas']}
        self.assertEqual(pessoas['MARIA DA SILVA']['origem'], 'pessoa')
        # valor inválido salvo na configuração é ignorado (não vai para a planilha)
        wb, _ = self._gerar_com_tipos(tpl, {'pessoas': {f'c:{self.colab.id}': 'INDUSTRIAL'}, 'centros': {}})
        self.assertEqual(wb['Controle de Treinamento']['N4'].value, 'Administrativo')   # cai no grupo do cadastro

    def test_pendencia_de_tipo_agrupa_por_centro_de_custo(self):
        setor = Setor.objects.create(nome='Fabrica')
        for i in range(3):
            c = Colaborador.objects.create(nome_completo=f'OPERADOR {i}', matricula=f'70{i}', cpf=None, grupo='Operacao', setor=setor, is_active=True)
            RegistroTreinamento.objects.create(colaborador=c, procedimento=self.proc, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 10))
        pl, m = self._mapa_base()
        t = svc.preparar(pl, m, date(2026, 6, 1), date(2026, 6, 30))['pendencias']['tipos']
        grupo = [x for x in t['pendentes'] if x['tipo'] == 'centro' and x['centro'] == 'Fabrica']
        self.assertEqual((len(grupo), grupo[0]['pessoas'], grupo[0]['qtd']), (1, 3, 3))   # uma pendência para as 3 pessoas
        m['tipos']['centros'][svc._norm('Fabrica')] = 'Produtivo'
        pend = svc.preparar(pl, m, date(2026, 6, 1), date(2026, 6, 30))['pendencias']
        self.assertFalse([x for x in pend['tipos']['pendentes'] if x.get('centro') == 'Fabrica'])
        self.assertEqual(pend['total'], len(pend['fixos']) + len(pend['registros']) + len(pend['cpf']) + len(pend['banco'])
                         + len(pend['listas']) + len(pend['tipos']['pendentes']))

    def test_resolver_tipo_por_centro_e_por_pessoa(self):
        self._enviar_template(self._template_com())
        t = lambda: TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO').mapeamento_campos['tipos']
        r = self._resolver(acao='tipo', alvo='centro', centro='ADMINISTRAÇAO DE VENDAS', valor='Administrativo')
        self.assertEqual(r.json()['ok'], True)
        self.assertEqual(t()['centros'], {'administracao de vendas': 'Administrativo'})
        self._resolver(acao='tipo', alvo='pessoa', chave=f'c:{self.colab.id}', valor='Produtivo')
        self.assertEqual(t()['pessoas'], {f'c:{self.colab.id}': 'Produtivo'})
        pessoas = {x['nome']: x for x in self._previa()['pendencias']['tipos']['pessoas']}
        self.assertEqual((pessoas['MARIA DA SILVA']['tipo'], pessoas['MARIA DA SILVA']['origem']), ('Produtivo', 'pessoa'))
        # valor vazio remove a definição (volta à regra)
        self._resolver(acao='tipo', alvo='pessoa', chave=f'c:{self.colab.id}', valor='')
        self.assertEqual(t()['pessoas'], {})
        # validações
        self.assertEqual(self._resolver(acao='tipo', alvo='centro', centro='X', valor='Industrial').status_code, 400)
        self.assertEqual(self._resolver(acao='tipo', alvo='pessoa', chave='zzz', valor='Produtivo').status_code, 400)
        self.assertEqual(self._resolver(acao='tipo', alvo='centro', centro='', valor='Produtivo').status_code, 400)

    def test_grafia_segue_listas_e_validacoes_do_arquivo(self):
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 8), area_conhecimento='qualidade',
                                           categoria_comunicacao='REUNIAO', metodologia_treinamento='loft')
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 9), area_conhecimento='Area Que Nao Existe')
        wb, res = self._gerar(self._template_com())
        ws = wb['Controle de Treinamento']
        linha = next(r for r in range(4, 12) if ws.cell(r, 20).value.date() == date(2026, 6, 8))
        self.assertEqual((ws.cell(linha, 15).value, ws.cell(linha, 12).value, ws.cell(linha, 13).value),
                         ('Qualidade', 'Reunião', 'Loft'))            # grafia oficial (Listas / validações)
        self.assertEqual(ws['K4'].value, 'BA - Bahia')                # "ba - bahia" ajustado à aba Listas
        self.assertIn('Area Que Nao Existe', [x['valor'] for x in res['pendencias']['listas']])  # destoa: vira pendência a resolver

    def test_facilitador_e_carga_horaria_usam_fontes_alternativas(self):
        from procedures.models import ListaPresenca
        instrutor = Colaborador.objects.create(nome_completo='INSTRUTOR FIXO', matricula='801', cpf='777.888.999-00', grupo='X', is_active=True)
        proc2 = Procedimento.objects.create(codigo='DOC.099', nome='Outro', numero_revisao='2', instrutor_fixo=instrutor)
        lp = ListaPresenca.objects.create(titulo='Sessão', data_sessao=date(2026, 6, 12), instrutor_nome='INSTRUTOR DA LISTA',
                                          carga_horaria=2)
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO', lista_presenca=lp,
                                           data_treinamento=date(2026, 6, 12))
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=proc2, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 13))
        wb, _ = self._gerar(self._template_com())
        ws = wb['Controle de Treinamento']
        por_data = {ws.cell(r, 20).value.date(): r for r in range(4, 14) if ws.cell(r, 20).value}
        r1, r2 = por_data[date(2026, 6, 12)], por_data[date(2026, 6, 13)]
        self.assertEqual(ws.cell(r1, 23).value, 'INSTRUTOR DA LISTA')
        self.assertEqual(ws.cell(r1, 24).value.hour, 2)               # 2 h da lista de presença
        self.assertEqual(ws.cell(r2, 23).value, 'INSTRUTOR FIXO')     # instrutor fixo do procedimento

    def test_reuniao_repete_o_titulo_em_nome_do_procedimento(self):
        wb, _ = self._gerar(self._template_com())
        ws = wb['Controle de Treinamento']
        self.assertEqual((ws['P5'].value, ws['Q5'].value, ws['R5'].value, ws['S5'].value),
                         ('Alinhamento <A&B>', 'Alinhamento <A&B>', '-', '-'))

    def test_resultado_com_formula_so_e_sobrescrito_quando_definitivo(self):
        def com_formula(x):
            for lin in (4, 5):
                x = x.replace(f'<x:c r="AC{lin}" s="24" />', f'<x:c r="AC{lin}" s="24" t="str"><x:f>IF($AA{lin}="Não","n/a","No prazo")</x:f><x:v>n/a</x:v></x:c>')
            return x
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 5), necessita_avaliacao_eficacia=True,
                                           avaliacao_eficacia_status='EFICAZ')
        tpl = self._template_com(ajusta_controle=com_formula)
        self.assertIn('<x:f>IF($AA4', zipfile.ZipFile(io.BytesIO(tpl)).read('xl/worksheets/sheet4.xml').decode())
        wb, res = self._gerar(tpl)
        ws = wb['Controle de Treinamento']
        self.assertTrue(str(ws['AC4'].value).startswith('='))   # não avaliado: segue a fórmula do arquivo
        self.assertEqual(ws['AC5'].value, 'Eficaz')             # avaliação concluída: valor definitivo
        self.assertNotIn('resultado', res['ignoradas'])

    def test_filtros_antigos_sao_limpos_e_linhas_ficam_visiveis(self):
        def com_filtro(x):
            x = x.replace('<x:sheetPr>', '<x:sheetPr filterMode="1">', 1)
            return x.replace('<x:autoFilter ref="B3:AD3" />',
                             '<x:autoFilter ref="B3:AD3"><x:filterColumn colId="14"><x:filters><x:filter val="X"/></x:filters></x:filterColumn></x:autoFilter>')
        tpl = self._template_com(ajusta_controle=com_filtro)
        self.assertIn('filterColumn', zipfile.ZipFile(io.BytesIO(tpl)).read('xl/worksheets/sheet4.xml').decode())
        pl = svc.Planilha(tpl); m = svc.mapeamento_vazio(); svc.sugerir_mapeamento(pl, m)
        saida, _ = svc.gerar_controle(tpl, m, date(2026, 6, 1), date(2026, 6, 30))
        x = zipfile.ZipFile(io.BytesIO(saida)).read('xl/worksheets/sheet4.xml').decode()
        self.assertNotIn('filterColumn', x)
        self.assertNotIn('filterMode', x)
        self.assertNotIn('hidden="1"', re.search(r'<x:row r="4".*?>', x).group(0))

    def test_formato_do_cpf_acompanha_o_arquivo(self):
        Colaborador.objects.filter(matricula='236').update(cpf='012.345.678-90')
        # arquivo com CPF como TEXTO -> 11 dígitos com zero à esquerda; como NÚMERO -> sem zeros
        texto, _ = self._gerar(self._template_com(banco={2: {'A': '99999999999', 'B': 'X'}}))
        numero, _ = self._gerar(self._template_com(banco={2: {'A': 99999999999, 'B': 'X'}}))
        self.assertEqual(texto['Controle de Treinamento']['B4'].value, '01234567890')
        self.assertEqual(numero['Controle de Treinamento']['B4'].value, 1234567890)

    # ------------------------------------------------------------------ completar lacunas (módulo de Pessoas + arquivo)
    def _treinou(self, colab, dia, **kw):
        return RegistroTreinamento.objects.create(colaborador=colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                                  data_treinamento=date(2026, 6, dia), **kw)

    def _colab(self, nome, mat, cpf=None):
        return Colaborador.objects.create(nome_completo=nome, matricula=mat, cpf=cpf, grupo='X', is_active=True)

    def _prep(self, tpl, **opcoes):
        pl = svc.Planilha(tpl)
        m = svc.mapeamento_vazio(); m['opcoes'].update(opcoes); svc.sugerir_mapeamento(pl, m)
        return svc.preparar(pl, m, date(2026, 6, 1), date(2026, 6, 30))

    def test_cpf_ausente_e_completado_pelo_cadastro_do_arquivo(self):
        por_mat, por_nome = self._colab('FULANO POR MATRICULA', '9001'), self._colab('BELTRANO DE TAL', '9002')
        self._treinou(por_mat, 23); self._treinou(por_nome, 24)
        tpl = self._template_com(banco={
            2: {'A': 55566677788, 'B': 'NOME DIFERENTE NO ARQUIVO', 'E': 9001},      # casa pela matrícula
            3: {'A': 44455566677, 'B': 'Beltrano de Tal', 'E': 123},                  # casa pelo nome (sem acento/caixa)
        })
        wb, res = self._gerar(tpl)
        ws = wb['Controle de Treinamento']
        cpfs = {ws.cell(r, 2).value for r in range(4, 12)}
        self.assertTrue({55566677788, 44455566677} <= cpfs)
        origens = {(c['campo'], c['origem']) for c in res['completados']}
        self.assertIn(('CPF', 'cadastro do arquivo (por matrícula)'), origens)
        self.assertIn(('CPF', 'cadastro do arquivo (por nome)'), origens)
        self.assertFalse([a for a in res['avisos'] if 'FULANO' in a or 'BELTRANO' in a])

    def test_cpf_ambiguo_nao_e_completado(self):
        c = self._colab('HOMONIMO DA SILVA', '9003'); self._treinou(c, 25)
        tpl = self._template_com(banco={2: {'A': 11111111112, 'B': 'HOMONIMO DA SILVA'}, 3: {'A': 11111111113, 'B': 'HOMONIMO DA SILVA'}})
        prep = self._prep(tpl)
        self.assertIn('HOMONIMO DA SILVA', [x['nome'] for x in prep['pendencias']['cpf']])
        self.assertFalse([x for x in prep['completados'] if x['campo'] == 'CPF'])

    def test_cpf_vem_do_documento_pessoal_do_modulo_de_pessoas(self):
        from rh.models import DocumentoPessoal
        c = self._colab('PESSOA COM DOCUMENTO', '9004'); self._treinou(c, 26)
        DocumentoPessoal.objects.create(colaborador=c, tipo_documento='CPF', numero_documento='123.456.789-09')
        wb, res = self._gerar(self._template_com())
        cpfs = {wb['Controle de Treinamento'].cell(r, 2).value for r in range(4, 12)}
        self.assertIn(12345678909, cpfs)
        self.assertFalse([a for a in res['avisos'] if 'PESSOA COM DOCUMENTO' in a])

    def test_genero_aprendido_do_arquivo_e_sugerido_quando_incerto(self):
        for nome, mat, cpf, dia in (('MARIA OUTRA SOUZA', '9005', '100.000.000-01', 15), ('JOANA NUNCA VISTA', '9006', '100.000.000-02', 16)):
            self._treinou(self._colab(nome, mat, cpf), dia)
        tpl = self._template_com(banco={2: {'A': 32998869831, 'B': 'MARIA DA SILVA', 'D': 'Feminino'},
                                        3: {'A': 22222222222, 'B': 'JOSE ANTIGO', 'D': 'Masculino'}})
        wb, res = self._gerar(tpl)
        bd = wb['Banco de Dados']
        genero = {bd.cell(r, 2).value: bd.cell(r, 4).value for r in range(2, 12) if bd.cell(r, 1).value}
        self.assertEqual(genero['MARIA OUTRA SOUZA'], 'Feminino')       # mesmo primeiro nome já cadastrado: aplicado
        self.assertIsNone(genero['JOANA NUNCA VISTA'])                    # só regra: sugerido, nunca gravado
        sug = {x['nome']: x['valor'] for x in res['sugestoes']}
        self.assertEqual(sug['JOANA NUNCA VISTA'], 'Feminino')
        self.assertIn('JOANA NUNCA VISTA', next(p for p in res['banco']['pendencias'] if p['campo'] == 'genero')['nomes'])

    def test_completar_lacunas_desligado_nao_infere_nada(self):
        self._treinou(self._colab('MARIA OUTRA SOUZA', '9005', '100.000.000-01'), 15)
        self._treinou(self._colab('SEM CPF ARQ', '9007'), 17)
        tpl = self._template_com(banco={2: {'A': 32998869831, 'B': 'MARIA DA SILVA', 'D': 'Feminino'},
                                        3: {'A': 33333333333, 'B': 'SEM CPF ARQ'}})
        prep = self._prep(tpl, completar_lacunas=False)
        self.assertEqual(prep['completados'], [])
        self.assertIn('SEM CPF ARQ', [x['nome'] for x in prep['pendencias']['cpf']])

    def test_empresa_e_vinculo_seguem_o_padrao_predominante_do_arquivo(self):
        banco = {r: {'A': 70000000000 + r, 'B': f'PESSOA {r}', 'C': 'ACME LTDA', 'F': 'CLT'} for r in range(2, 9)}
        self._treinou(self._colab('NOVO NO ARQUIVO', '9008', '100.000.000-03'), 18)
        tpl = self._template_com(banco=banco)
        pl = svc.Planilha(tpl)
        m = svc.mapeamento_vazio(); svc.sugerir_mapeamento(pl, m)           # sem valores fixos configurados
        saida, res = svc.gerar_controle(tpl, m, date(2026, 6, 1), date(2026, 6, 30))
        bd = openpyxl.load_workbook(io.BytesIO(saida))['Banco de Dados']
        linha = next(r for r in range(2, 20) if bd.cell(r, 2).value == 'NOVO NO ARQUIVO')
        self.assertEqual((bd.cell(linha, 3).value, bd.cell(linha, 6).value), ('ACME LTDA', 'CLT'))
        self.assertTrue(any(c['origem'] == 'padrão predominante do arquivo' for c in res['completados']))

    # ------------------------------------------------------------------ gravar CPFs no cadastro de Pessoas
    @staticmethod
    def _cpf_valido_de(base9):
        d = [int(c) for c in base9]
        for n in (9, 10):
            d.append((sum(d[i] * (n + 1 - i) for i in range(n)) * 10 % 11) % 10)
        return ''.join(map(str, d))

    def _enviar_template(self, tpl):
        self.client.login(username='adm', password='pw')
        self.client.post(reverse('procedures:controle_treinamento_upload'),
                         {'arquivo': SimpleUploadedFile('FOR.092.R2.xlsx', tpl)})

    def _gravar(self, ids, ini='2026-06-01', fim='2026-06-30'):
        import json
        return self.client.post(reverse('procedures:controle_treinamento_gravar_cpfs'),
                                data=json.dumps({'ids': ids, 'inicio': ini, 'fim': fim}), content_type='application/json')

    def _previa(self):
        return self.client.get(reverse('procedures:controle_treinamento_previa'),
                               {'inicio': '2026-06-01', 'fim': '2026-06-30'}).json()

    def test_grava_cpf_completado_no_cadastro_de_pessoas(self):
        from rh.models import HistoricoColaborador
        cpf = self._cpf_valido_de('123456789')
        c = self._colab('GRAVAR POR MATRICULA', '9101'); self._treinou(c, 23)
        self._enviar_template(self._template_com(banco={2: {'A': int(cpf), 'B': 'OUTRO NOME NO ARQUIVO', 'E': 9101}}))
        prop = [p for p in self._previa()['propostas_cpf'] if p['colaborador_id'] == c.id]
        self.assertEqual(len(prop), 1)
        self.assertEqual((prop[0]['cpf'], prop[0]['valido']), (cpf, True))
        r = self._gravar([c.id]).json()
        self.assertEqual((r['gravados'], r['ignorados']), (1, []))
        c.refresh_from_db()
        self.assertEqual(c.cpf, f'{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}')       # formato do cadastro de Pessoas
        h = HistoricoColaborador.objects.get(colaborador=c)
        self.assertEqual((h.tipo_mudanca, h.registrado_por.username), ('OUTRO', 'adm'))
        self.assertNotIn(cpf, str(h.dados_novos))                                    # o log não replica o CPF
        r2 = self._gravar([c.id]).json()                                              # já preenchido: não sobrescreve
        self.assertEqual(r2['gravados'], 0)
        self.assertIn('já possui CPF', r2['ignorados'][0]['motivo'])
        c.refresh_from_db()
        self.assertEqual(c.cpf, f'{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}')       # intacto

    def test_nao_grava_cpf_invalido_nem_de_outro_colaborador(self):
        invalido, repetido = self._colab('CPF INVALIDO', '9102'), self._colab('CPF REPETIDO', '9103')
        self._treinou(invalido, 23); self._treinou(repetido, 24)
        self._enviar_template(self._template_com(banco={
            2: {'A': 12345678900, 'B': 'X', 'E': 9102},                    # dígitos verificadores errados
            3: {'A': 32998869831, 'B': 'Y', 'E': 9103}}))                  # já é da Maria (self.colab)
        r = self._gravar([invalido.id, repetido.id]).json()
        motivos = {i['nome']: i['motivo'] for i in r['ignorados']}
        self.assertEqual(r['gravados'], 0)
        self.assertIn('inválido', motivos['CPF INVALIDO'])
        self.assertIn('outro colaborador', motivos['CPF REPETIDO'])
        invalido.refresh_from_db(); repetido.refresh_from_db()
        self.assertFalse(invalido.cpf or repetido.cpf)

    def test_cpf_do_documento_pessoal_tambem_vira_proposta(self):
        from rh.models import DocumentoPessoal
        cpf = self._cpf_valido_de('987654321')
        c = self._colab('PESSOA COM DOC', '9104'); self._treinou(c, 25)
        DocumentoPessoal.objects.create(colaborador=c, tipo_documento='CPF', numero_documento=cpf)
        self._enviar_template(self._template_com())
        prop = {p['colaborador_id']: p for p in self._previa()['propostas_cpf']}
        self.assertIn('documento pessoal', prop[c.id]['origem'])
        self.assertEqual(self._gravar([c.id]).json()['gravados'], 1)

    def test_gravar_cpf_exige_permissao(self):
        c = self._colab('SEM PERMISSAO', '9105'); self._treinou(c, 26)
        self._enviar_template(self._template_com(banco={2: {'A': int(self._cpf_valido_de('111222333')), 'B': 'Z', 'E': 9105}}))
        User.objects.create_user('comum', 'c@c.com', 'pw')
        self.client.login(username='comum', password='pw')
        self.assertEqual(self._previa()['propostas_cpf'], [])                       # nem enxerga as propostas
        self.assertEqual(self._gravar([c.id]).status_code, 403)
        c.refresh_from_db()
        self.assertFalse(c.cpf)


    # ------------------------------------------------------------------ central de pendências (correção definitiva)
    def _resolver(self, **corpo):
        import json
        return self.client.post(reverse('procedures:controle_treinamento_resolver'), data=json.dumps(corpo),
                                content_type='application/json')

    def test_pendencias_sao_agrupadas_para_resolver(self):
        pl, m = self._mapa_base()
        m['fixos'] = {}
        pend = svc.preparar(pl, m, date(2026, 6, 1), date(2026, 6, 30))['pendencias']
        self.assertIn('estado_unidade', [f['campo'] for f in pend['fixos']])
        grupos = {g['grupo']: g for g in pend['registros']}
        self.assertIn('carga_horaria', grupos['Alinhamento <A&B>']['faltando'])   # reunião sem carga horária no Calibra
        self.assertEqual(pend['total'], len(pend['fixos']) + len(pend['registros']) + len(pend['cpf']) + len(pend['banco']) + len(pend['listas'])
                         + len(pend['tipos']['pendentes']))

    def test_resolver_registros_grava_no_calibra_e_lembra_o_padrao(self):
        self._enviar_template(self._template_com())
        com_carga = RegistroTreinamento.objects.get(colaborador=self.colab, data_treinamento=date(2026, 6, 4))
        r = self._resolver(acao='registros', campo='carga_horaria', grupo='Alinhamento <A&B>', valor='1:30',
                           inicio='2026-06-01', fim='2026-06-30', lembrar=True)
        self.assertEqual((r.json()['ok'], r.json()['atualizados']), (True, 1))
        self.assertEqual(RegistroTreinamento.objects.get(titulo_treinamento='Alinhamento <A&B>').carga_horaria, '01:30')
        com_carga.refresh_from_db()
        self.assertEqual(com_carga.carga_horaria, '01:40')                 # nunca sobrescreve o que já existe
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertEqual(t.mapeamento_campos['padroes']['Alinhamento <A&B>']['carga_horaria'], '01:30')
        grupos = {g['grupo']: g for g in self._previa()['pendencias']['registros']}
        self.assertNotIn('carga_horaria', grupos.get('Alinhamento <A&B>', {}).get('faltando', {}))   # pendência sumiu
        self.assertEqual(self._resolver(acao='registros', campo='carga_horaria', grupo='*', valor='99:99',
                                        inicio='2026-06-01', fim='2026-06-30').status_code, 400)

    def test_resolver_registros_exige_permissao(self):
        self._enviar_template(self._template_com())
        User.objects.create_user('comum', 'c@c.com', 'pw')
        self.client.login(username='comum', password='pw')
        r = self._resolver(acao='registros', campo='facilitador', grupo='*', valor='X', inicio='2026-06-01', fim='2026-06-30')
        self.assertEqual(r.status_code, 403)
        self.assertFalse(RegistroTreinamento.objects.filter(facilitador_fornecedor='X').exists())

    def test_resolver_cpf_manual_valida_e_grava_no_cadastro(self):
        self._enviar_template(self._template_com())
        sem_cpf = Colaborador.objects.get(matricula='900')
        self.assertEqual(self._resolver(acao='cpf', colaborador_id=sem_cpf.id, cpf='123.456.789-00').status_code, 400)   # dígitos errados
        self.assertEqual(self._resolver(acao='cpf', colaborador_id=sem_cpf.id, cpf='329.988.698-31').status_code, 400)   # é da Maria
        cpf = self._cpf_valido_de('246813579')
        r = self._resolver(acao='cpf', colaborador_id=sem_cpf.id, cpf=cpf)
        self.assertEqual(r.status_code, 200)
        sem_cpf.refresh_from_db()
        self.assertEqual(sem_cpf.cpf, f'{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}')
        self.assertEqual(self._previa()['pendencias']['cpf'], [])

    def test_resolver_complemento_vale_em_toda_extracao(self):
        self._enviar_template(self._template_com())
        ext = ParticipanteExterno.objects.get(nome_completo='JOAO EXTERNO')
        self.assertEqual(self._resolver(acao='complemento', chave=f'e:{ext.id}', campos={'genero': 'Outro'}).status_code, 400)
        self.assertEqual(self._resolver(acao='complemento', chave='x:1', campos={'genero': 'Masculino'}).status_code, 400)
        self.assertEqual(self._resolver(acao='complemento', chave=f'e:{ext.id}', campos={'genero': 'Masculino'}).status_code, 200)
        pend = self._previa()['pendencias']['banco']
        self.assertNotIn('JOAO EXTERNO', [p['nome'] for p in pend if any(f['campo'] == 'genero' for f in p['faltando'])])
        r = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        bd = openpyxl.load_workbook(io.BytesIO(r.content))['Banco de Dados']
        gen = {bd.cell(i, 2).value: bd.cell(i, 4).value for i in range(2, 12) if bd.cell(i, 1).value}
        self.assertEqual(gen['JOAO EXTERNO'], 'Masculino')

    def test_resolver_lista_de_para_e_aceitar(self):
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 8), area_conhecimento='Producao Industrial')
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 9), area_conhecimento='Spin')
        self._enviar_template(self._template_com())
        fora = {x['valor']: x for x in self._previa()['pendencias']['listas']}
        self.assertEqual(set(fora), {'Producao Industrial', 'Spin'})
        self.assertTrue(fora['Spin']['pode_adicionar'])
        self.assertEqual(self._resolver(acao='lista', campo='area_conhecimento', valor='Producao Industrial', destino='Qualidade').status_code, 200)
        self.assertEqual(self._resolver(acao='lista', campo='area_conhecimento', valor='Spin', aceitar=True).status_code, 200)
        self.assertEqual(self._resolver(acao='lista', campo='area_conhecimento', valor='Spin').status_code, 400)   # sem escolha
        self.assertEqual(self._previa()['pendencias']['listas'], [])
        r = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        areas = {wb['Controle de Treinamento'].cell(i, 15).value for i in range(4, 12)}
        self.assertTrue({'Qualidade', 'Spin'} <= areas)                    # de-para aplicado; aceito mantido
        listas = {wb['Listas'].cell(i, 3).value for i in range(1, 60)}
        self.assertIn('Spin', listas)                                      # aceito passa a constar na aba Listas

    def test_resolver_fixos_preenche_a_coluna(self):
        self._enviar_template(self._template_com())
        self.assertEqual(self._resolver(acao='fixos', valores={'estado_unidade': 'BA - Bahia', 'metodologia': 'Tradicional', 'xpto': 'z'}).status_code, 200)
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertEqual(t.mapeamento_campos['fixos']['estado_unidade'], 'BA - Bahia')
        self.assertEqual(self.client.get(reverse('procedures:controle_treinamento_config')).context['mapa']['fixos'],
                         {'estado_unidade': 'BA - Bahia', 'empresa': 'Tecnolens - BA', 'vinculo': 'CLT', 'metodologia': 'Tradicional'})   # padrões adotados
        pend = self._previa()['pendencias']
        self.assertEqual([f['campo'] for f in pend['fixos']], [])
        r = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        ws = openpyxl.load_workbook(io.BytesIO(r.content))['Controle de Treinamento']
        self.assertEqual((ws['K4'].value, ws['M4'].value), ('BA - Bahia', 'Tradicional'))

    def test_opcoes_vem_das_listas_do_modelo_incluindo_facilitadores(self):
        self._enviar_template(self._template_com())
        opc = self._previa()['pendencias']['opcoes_campos']
        self.assertIn('Qualidade', opc['area_conhecimento'])               # aba Listas: Área de Conhecimento
        self.assertNotIn('Nome A', opc['facilitador'])                     # "Nome A/B/C" da aba Listas são exemplos
        self.assertIn('MARIA DA SILVA', opc['facilitador'])                # colaboradores do módulo de Pessoas
        self.assertIn('VINICIUS', opc['facilitador'])                      # facilitadores já usados nos registros
        self.assertEqual(opc['metodologia'], ['Loft', 'Tradicional'])      # validação de dados da coluna

    def test_preenchimento_livre_aceita_valor_novo_e_inclui_na_lista(self):
        self._enviar_template(self._template_com())
        r = self._resolver(acao='registros', campo='area_conhecimento', grupo='Alinhamento <A&B>', valor='Area Totalmente Nova',
                           inicio='2026-06-01', fim='2026-06-30')
        self.assertEqual(r.status_code, 200)
        r = self._resolver(acao='registros', campo='metodologia', grupo='Alinhamento <A&B>', valor='tradicional',
                           inicio='2026-06-01', fim='2026-06-30')           # já existe na lista (grafia diferente)
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertFalse(t.mapeamento_campos['aceitos'].get('area_conhecimento'))   # área passa a fazer parte da lista do MODELO
        import base64
        guardado = svc.Planilha(base64.b64decode(t.arquivo_base64))
        self.assertIn('Area Totalmente Nova', guardado.valores_coluna_por_cabecalho('Listas', 'Área de Conhecimento'))
        self.assertNotIn('Area Totalmente Nova', [x['valor'] for x in self._previa()['pendencias']['listas']])
        g = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        wb = openpyxl.load_workbook(io.BytesIO(g.content))
        self.assertIn('Area Totalmente Nova', {wb['Controle de Treinamento'].cell(i, 15).value for i in range(4, 12)})
        self.assertIn('Area Totalmente Nova', {wb['Listas'].cell(i, 3).value for i in range(1, 60)})

    def test_destino_digitado_livremente_no_de_para_tambem_e_aceito(self):
        RegistroTreinamento.objects.create(colaborador=self.colab, procedimento=self.proc, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 6, 8), area_conhecimento='Producao')
        self._enviar_template(self._template_com())
        self.assertEqual(self._resolver(acao='lista', campo='area_conhecimento', valor='Producao', destino='Produção Industrial').status_code, 200)
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertEqual(t.mapeamento_campos['de_para']['area_conhecimento'], {'Producao': 'Produção Industrial'})
        import base64
        self.assertIn('Produção Industrial', svc.Planilha(base64.b64decode(t.arquivo_base64)).valores_coluna_por_cabecalho('Listas', 'Área de Conhecimento'))
        self.assertEqual(self._previa()['pendencias']['listas'], [])


    # ------------------------------------------------------------------ lista do modelo, procedimento e regras por código
    def test_aceitar_amplia_a_lista_e_a_validacao_de_dados_do_modelo(self):
        pl = svc.Planilha(self._template_com())
        antes = pl.valores_coluna_por_cabecalho('Listas', 'Área de Conhecimento')
        novos = [f'Area nova {i}' for i in range(20)]            # passa do fim do intervalo original ($C$2:$C$29)
        self.assertEqual(svc.anexar_na_lista(pl, 'area_conhecimento', novos + novos[:3] + [antes[0].upper()]), novos)  # sem duplicar
        depois = pl.valores_coluna_por_cabecalho('Listas', 'Área de Conhecimento')
        self.assertEqual(len(depois), len(antes) + 20)
        col, ln, ultima = pl.coluna_por_cabecalho('Listas', 'Área de Conhecimento')
        self.assertIn(f'Listas!$C$2:$C${ultima}', pl.xml_aba('Controle de Treinamento'))

    def test_area_aplicada_fica_gravada_no_procedimento(self):
        from django.contrib.auth.models import Permission
        p1 = Procedimento.objects.create(codigo='PSQ.001', nome='Apostila', numero_revisao='1')
        p2 = Procedimento.objects.create(codigo='PSQ.002', nome='Outra', numero_revisao='1', area_conhecimento='EHS')
        c = self._colab('FULANO AREA', '9201', '200.000.000-02')
        for proc, dia in ((p1, 12), (p2, 13)):
            RegistroTreinamento.objects.create(colaborador=c, procedimento=proc, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, dia))
        self._enviar_template(self._template_com())
        r = self._resolver(acao='registros', campo='area_conhecimento', grupo='PSQ.001', valor='Qualidade',
                           inicio='2026-06-01', fim='2026-06-30').json()
        self.assertEqual((r['atualizados'], r['procedimentos']), (1, 1))
        p1.refresh_from_db(); p2.refresh_from_db()
        self.assertEqual((p1.area_conhecimento, p2.area_conhecimento), ('Qualidade', 'EHS'))   # referência futura; não sobrescreve
        # quem altera registros mas não procedimentos: registros sim, procedimento não (e o sistema avisa)
        p3 = Procedimento.objects.create(codigo='PSQ.003', nome='Terceira', numero_revisao='1')
        RegistroTreinamento.objects.create(colaborador=c, procedimento=p3, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 14))
        u = User.objects.create_user('editor', 'e@e.com', 'pw')
        u.user_permissions.add(Permission.objects.get(codename='change_registrotreinamento', content_type__app_label='procedures'))
        self.client.login(username='editor', password='pw')
        r = self._resolver(acao='registros', campo='area_conhecimento', grupo='PSQ.003', valor='Qualidade',
                           inicio='2026-06-01', fim='2026-06-30').json()
        p3.refresh_from_db()
        self.assertEqual((r['atualizados'], r['procedimentos'], r['procedimentos_sem_permissao']), (1, 0, True))
        self.assertFalse(p3.area_conhecimento)

    def test_codigo_casa_respeita_a_fronteira_e_o_prefixo_mais_especifico_vence(self):
        self.assertTrue(svc.codigo_casa('PSQ.001', 'PSQ'))
        self.assertTrue(svc.codigo_casa('doc.ehs.040', 'DOC.EHS'))
        self.assertFalse(svc.codigo_casa('DOCX.1', 'DOC'))
        regras = [{'prefixo': 'DOC', 'valor': 'Administrativo'}, {'prefixo': 'DOC.EHS', 'valor': 'EHS'}]
        self.assertEqual((svc._area_por_regra('DOC.EHS.040', regras), svc._area_por_regra('DOC.032', regras)), ('EHS', 'Administrativo'))
        self.assertEqual(svc.prefixos_do_codigo('DOC.EHS.040'), ['DOC.EHS', 'DOC'])

    def test_regras_de_area_por_tipo_de_codigo(self):
        c = self._colab('FULANO REGRA', '9202', '200.000.000-03')
        procs = {cod: Procedimento.objects.create(codigo=cod, nome=cod, numero_revisao='1')
                 for cod in ('PSQ.001', 'PSQ.002', 'DOC.EHS.040', 'DOC.033')}
        for i, proc in enumerate(procs.values()):
            RegistroTreinamento.objects.create(colaborador=c, procedimento=proc, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 10 + i))
        self._enviar_template(self._template_com())
        pref = {p['prefixo']: p for p in self._previa()['pendencias']['prefixos']}
        self.assertEqual((pref['PSQ']['codigos'], pref['PSQ']['qtd']), (2, 2))
        self.assertIn('DOC.EHS', pref)
        self.assertEqual(self._resolver(acao='regra_area', prefixo='x', valor='Qualidade').status_code, 400)
        r = self._resolver(acao='regra_area', prefixo='psq', valor='Qualidade').json()
        self.assertEqual(r['atualizados'], 2)                                # os dois PSQ.* receberam a área
        self._resolver(acao='regra_area', prefixo='DOC.EHS', valor='EHS')
        self._resolver(acao='regra_area', prefixo='DOC', valor='Administrativo', aplicar=False)   # só regra, sem gravar nos procedimentos
        for cod, area in (('PSQ.001', 'Qualidade'), ('PSQ.002', 'Qualidade'), ('DOC.EHS.040', 'EHS'), ('DOC.033', None)):
            procs[cod].refresh_from_db()
            self.assertEqual(procs[cod].area_conhecimento or None, area)
        g = self.client.get(reverse('procedures:controle_treinamento_gerar'), {'inicio': '2026-06-01', 'fim': '2026-06-30'})
        ws = openpyxl.load_workbook(io.BytesIO(g.content))['Controle de Treinamento']
        areas = {ws.cell(r, 18).value: ws.cell(r, 15).value for r in range(4, 14) if ws.cell(r, 18).value in procs}
        self.assertEqual(areas, {'PSQ.001': 'Qualidade', 'PSQ.002': 'Qualidade', 'DOC.EHS.040': 'EHS', 'DOC.033': 'Administrativo'})
        self.assertEqual(self._resolver(acao='regra_area_remover', prefixo='DOC').status_code, 200)
        t = TemplateDocumentoTreinamento.objects.get(funcao='CONTROLE_TREINAMENTO')
        self.assertEqual(sorted(r['prefixo'] for r in t.mapeamento_campos['regras_area']), ['DOC.EHS', 'PSQ'])

    def test_regra_sem_permissao_em_procedimentos_vale_apenas_na_extracao(self):
        proc = Procedimento.objects.create(codigo='PSQ.050', nome='X', numero_revisao='1')
        c = self._colab('FULANO PERM', '9203', '200.000.000-04')
        RegistroTreinamento.objects.create(colaborador=c, procedimento=proc, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 15))
        self._enviar_template(self._template_com())
        User.objects.create_user('comum', 'c@c.com', 'pw')
        self.client.login(username='comum', password='pw')
        r = self._resolver(acao='regra_area', prefixo='PSQ', valor='Qualidade').json()
        proc.refresh_from_db()
        self.assertEqual((r['atualizados'], r['sem_permissao'], proc.area_conhecimento), (0, True, None))
        self.assertEqual(self._previa()['pendencias']['regras_area'], [{'prefixo': 'PSQ', 'valor': 'Qualidade'}])

    # ------------------------------------------------------------------ contexto para decidir uma pendência
    def test_contexto_ajuda_a_decidir_o_facilitador(self):
        lider = self._colab('LIDER DA EQUIPE', '9301', '300.000.000-01')
        a = self._colab('PARTICIPANTE A', '9302', '300.000.000-02')
        a.lider = lider; a.save()
        pendente = Procedimento.objects.create(codigo='DOC.700', nome='Pendente', numero_revisao='1')
        outro = Procedimento.objects.create(codigo='DOC.701', nome='Outro do dia', numero_revisao='1')
        RegistroTreinamento.objects.create(colaborador=a, procedimento=pendente, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 22))
        RegistroTreinamento.objects.create(colaborador=a, procedimento=outro, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 22),
                                           facilitador_fornecedor='FAC DO DIA', carga_horaria='02:00')
        RegistroTreinamento.objects.create(colaborador=lider, procedimento=pendente, tipo='PROCEDIMENTO',
                                           data_treinamento=date(2026, 5, 10), facilitador_fornecedor='FAC HISTORICO')   # outro mês, mesmo procedimento
        self._enviar_template(self._template_com())
        url = reverse('procedures:controle_treinamento_contexto')
        r = self.client.get(url, {'campo': 'facilitador', 'grupo': 'DOC.700', 'inicio': '2026-06-01', 'fim': '2026-06-30'}).json()
        self.assertEqual(r['total_pendentes'], 1)
        self.assertEqual((r['registros'][0]['data'], r['registros'][0]['participantes']), ('22/06/2026', ['PARTICIPANTE A']))
        self.assertEqual([(m['rotulo'], m['valor'], m['carga'], m['qtd']) for m in r['mesmo_dia']],
                         [('DOC.701 - Outro do dia', 'FAC DO DIA', '02:00', 1)])
        sug = {s['valor']: s['origens'] for s in r['sugestoes']}
        self.assertIn('já usado neste procedimento/reunião', sug['FAC HISTORICO'])
        self.assertIn('ministrou outro treinamento no mesmo dia', sug['FAC DO DIA'])
        self.assertIn('líder dos participantes', sug['LIDER DA EQUIPE'])
        # pedido inválido e acesso anônimo
        self.assertEqual(self.client.get(url, {'campo': 'xpto', 'grupo': 'DOC.700', 'inicio': '2026-06-01', 'fim': '2026-06-30'}).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get(url, {'campo': 'facilitador', 'grupo': 'DOC.700', 'inicio': '2026-06-01', 'fim': '2026-06-30'}).status_code, 302)

    def test_contexto_nao_lista_registro_que_ja_tem_padrao_lembrado(self):
        proc = Procedimento.objects.create(codigo='DOC.710', nome='Com padrão', numero_revisao='1')
        a = self._colab('PARTICIPANTE B', '9303', '300.000.000-03')
        RegistroTreinamento.objects.create(colaborador=a, procedimento=proc, tipo='PROCEDIMENTO', data_treinamento=date(2026, 6, 23))
        self._enviar_template(self._template_com())
        self.assertEqual(self._resolver(acao='registros', campo='carga_horaria', grupo='DOC.710', valor='01:00',
                                        inicio='2026-06-01', fim='2026-06-30', lembrar=True).json()['atualizados'], 1)
        r = self.client.get(reverse('procedures:controle_treinamento_contexto'),
                            {'campo': 'carga_horaria', 'grupo': 'DOC.710', 'inicio': '2026-06-01', 'fim': '2026-06-30'}).json()
        self.assertEqual(r['total_pendentes'], 0)
        self.assertEqual(r['historico'], [{'valor': '01:00', 'qtd': 1}])

    def test_tela_tem_icones_com_notificacao_e_popups(self):
        self._enviar_template(self._template_com())
        html = self.client.get(reverse('procedures:controle_treinamento_config')).content.decode()
        for marca in ('id="ctIcones"', 'ctBadge-fixos', 'ctModal-fixos', 'ctModal-avancado', 'ctIconesDin', 'Restaurar padrões (BA - Bahia'):
            self.assertIn(marca, html)

    def test_tela_protege_os_campos_contra_autofill_do_navegador(self):
        self.client.login(username='adm', password='pw')
        self.assertContains(self.client.get(reverse('procedures:controle_treinamento_config')), 'data-lpignore')   # sem arquivo
        self._enviar_template(self._template_com())
        html = self.client.get(reverse('procedures:controle_treinamento_config')).content.decode()
        for marca in ("'data-lpignore': 'true'", "'data-1p-ignore': 'true'", "'data-bwignore': 'true'", "autocomplete: 'off'",
                      'blindar(bf)', 'blindar(linha.nextElementSibling)', "removeAttribute('readonly')"):
            self.assertIn(marca, html)
