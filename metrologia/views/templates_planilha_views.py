# -*- coding: utf-8 -*-
"""
Templates da planilha de controle de calibração e verificação (FOR.139):
cadastro da revisão do formulário, mapeamento de colunas e extração da planilha
(padrão em branco ou preenchida com os dados do Calibra), uma aba por categoria.
"""

import base64
import re
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from metrologia.models import CategoriaInstrumento, TemplatePlanilhaMetrologia
from metrologia.services import planilha_controle_service as svc

XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
LISTA = 'metrologia:templates_planilha_list'


@login_required
def templates_planilha_list_view(request):
    templates = list(TemplatePlanilhaMetrologia.objects.defer('arquivo_base64'))
    for t in templates:
        mapa = t.mapeamento_colunas or {}
        t.linhas_mapa = [
            dict(c, letra=mapa.get(k, ''), sem_coluna=k not in mapa)
            for k, c in svc.CAMPOS.items()
        ]
        t.qtd_sem_coluna = sum(1 for l in t.linhas_mapa if l['sem_coluna'])
    categorias = list(CategoriaInstrumento.objects.order_by('nome'))
    return render(request, 'metrologia/templates_planilha_lista.html', {
        'templates': templates,
        'categorias': categorias,
        'tem_template_ativo': any(t.ativo for t in templates),
    })


@login_required
@require_POST
def template_planilha_upload_view(request):
    """Cadastra uma revisão do formulário (ou substitui o arquivo de um código existente)."""
    codigo = (request.POST.get('codigo') or '').strip()
    nome = (request.POST.get('nome') or '').strip()
    arquivo = request.FILES.get('arquivo')
    if not codigo or not nome:
        messages.error(request, 'Código da revisão e nome são obrigatórios.')
        return redirect(LISTA)
    if not arquivo or not arquivo.name.lower().endswith('.xlsx'):
        messages.error(request, 'Envie a planilha em formato Excel (.xlsx).')
        return redirect(LISTA)

    conteudo = arquivo.read()
    try:
        info = svc.analisar_template(conteudo, aba=(request.POST.get('aba_modelo') or '').strip() or None)
    except svc.ErroPlanilhaMetrologia as exc:
        messages.error(request, str(exc))
        return redirect(LISTA)

    arquivo.seek(0)
    template, criado = TemplatePlanilhaMetrologia.objects.update_or_create(
        codigo=codigo,
        defaults={
            'nome': nome,
            'descricao': (request.POST.get('descricao') or '').strip(),
            'arquivo': arquivo,
            'arquivo_base64': base64.b64encode(conteudo).decode('ascii'),
            'nome_arquivo_original': arquivo.name,
            'tamanho_arquivo': len(conteudo),
            'aba_modelo': info['aba_modelo'],
            'linha_cabecalho': info['linha_cabecalho'],
            'primeira_linha_dados': info['primeira_linha_dados'],
            'mapeamento_colunas': info['mapeamento'],
            'ativo': True,
            'criado_por': request.user,
        })
    if request.POST.get('padrao') in ('on', 'true') or not (
            TemplatePlanilhaMetrologia.objects.exclude(pk=template.pk).filter(padrao=True).exists()):
        template.padrao = True
        template.save()

    aviso = ''
    if info['nao_encontrados']:
        nomes = ', '.join(svc.CAMPOS[k]['label'] for k in info['nao_encontrados'])
        aviso = f' Colunas não localizadas pelo cabeçalho (ajuste o mapeamento): {nomes}.'
    messages.success(
        request,
        f"Template '{template.codigo}' {'cadastrado' if criado else 'atualizado'}: aba-modelo "
        f"'{info['aba_modelo']}', {len(info['mapeamento'])} colunas mapeadas.{aviso}")
    return redirect(LISTA)


@login_required
@require_POST
def template_planilha_mapeamento_view(request, template_id):
    """Ajuste manual das letras de coluna e das opções do template."""
    template = get_object_or_404(TemplatePlanilhaMetrologia, pk=template_id)
    mapa, erros = {}, []
    for key, campo in svc.CAMPOS.items():
        letra = (request.POST.get(f'col_{key}') or '').strip().upper()
        if not letra:
            continue
        if not re.fullmatch(r'[A-Z]{1,3}', letra):
            erros.append(f"'{letra}' não é uma coluna válida ({campo['label']}).")
            continue
        mapa[key] = letra
    repetidas = {l for l in mapa.values() if list(mapa.values()).count(l) > 1}
    if repetidas:
        erros.append('Duas colunas usam a mesma letra: ' + ', '.join(sorted(repetidas)) + '.')

    primeira = (request.POST.get('primeira_linha_dados') or '').strip()
    if not primeira.isdigit() or int(primeira) < 2:
        erros.append('A primeira linha de dados deve ser um número a partir de 2.')

    if erros:
        for e in erros:
            messages.error(request, e)
        return redirect(LISTA)

    template.mapeamento_colunas = mapa
    template.primeira_linha_dados = int(primeira)
    template.prefixo_aba = request.POST.get('prefixo_aba', template.prefixo_aba)[:30]
    template.save()
    messages.success(request, f"Mapeamento de '{template.codigo}' salvo.")
    return redirect(LISTA)


@login_required
def template_planilha_download_view(request, template_id):
    """Baixa o arquivo do template exatamente como foi enviado."""
    template = get_object_or_404(TemplatePlanilhaMetrologia, pk=template_id)
    try:
        conteudo = svc.conteudo_do_template(template)
    except svc.ErroPlanilhaMetrologia:
        raise Http404('Arquivo do template não encontrado.')
    resp = HttpResponse(conteudo, content_type=XLSX_MIME)
    nome = template.nome_arquivo_original or f'{template.codigo}.xlsx'
    resp['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resp


@login_required
@require_POST
def template_planilha_toggle_view(request, template_id):
    template = get_object_or_404(TemplatePlanilhaMetrologia, pk=template_id)
    if request.POST.get('action') == 'set_padrao':
        template.padrao, template.ativo = True, True
        template.save()
        messages.success(request, f"'{template.codigo}' é agora o template padrão.")
    else:
        template.ativo = not template.ativo
        if not template.ativo:
            template.padrao = False
        template.save()
        messages.success(request, f"'{template.codigo}' {'ativado' if template.ativo else 'desativado'}.")
    return redirect(LISTA)


@login_required
@require_POST
def template_planilha_delete_view(request, template_id):
    template = get_object_or_404(TemplatePlanilhaMetrologia, pk=template_id)
    codigo = template.codigo
    template.delete()
    messages.success(request, f"Template '{codigo}' excluído.")
    return redirect(LISTA)


@login_required
def extrair_planilha_controle_view(request):
    """
    Extrai a planilha de controle (FOR.139), uma aba por categoria.

    Parâmetros (GET): ``template_id`` (senão o padrão ativo), ``categorias`` (ids separados
    por vírgula; vazio = todas) ``modo`` = ``preenchida`` (padrão) ou ``branco`` e ``link_externo=1`` (coluna do certificado
    prioriza o link externo em vez do de visualização do Calibra).
    """
    template = None
    tid = request.GET.get('template_id', '')
    if tid.isdigit():
        template = TemplatePlanilhaMetrologia.objects.filter(pk=int(tid), ativo=True).first()
    if template is None:
        template = (TemplatePlanilhaMetrologia.objects.filter(ativo=True, padrao=True).first()
                    or TemplatePlanilhaMetrologia.objects.filter(ativo=True).first())
    if template is None:
        messages.error(request, 'Cadastre e ative um template da planilha FOR.139 antes de extrair.')
        return redirect(LISTA)

    ids = [int(x) for x in request.GET.get('categorias', '').split(',') if x.strip().isdigit()]
    categorias = CategoriaInstrumento.objects.order_by('nome')
    if ids:
        categorias = categorias.filter(pk__in=ids)
    preencher = request.GET.get('modo', 'preenchida') != 'branco'
    # Sem categorias escolhidas = todas, e então os instrumentos sem categoria também entram.
    sem_cat = (not ids) or request.GET.get('sem_categoria') == '1'

    try:
        conteudo, resumo = svc.gerar_planilha(
            template, categorias, preencher=preencher, incluir_sem_categoria=sem_cat,
            base_url=request.build_absolute_uri('/').rstrip('/'),
            link_externo=request.GET.get('link_externo') == '1')
    except svc.ErroPlanilhaMetrologia as exc:
        messages.error(request, str(exc))
        return redirect(LISTA)

    base = re.sub(r'[^\w.\-]+', '_', template.codigo)
    sufixo = date.today().strftime('%Y%m%d') if preencher else 'em_branco'
    resp = HttpResponse(conteudo, content_type=XLSX_MIME)
    resp['Content-Disposition'] = f'attachment; filename="{base}_Controle_Calibracao_{sufixo}.xlsx"'
    resp['Access-Control-Expose-Headers'] = 'Content-Disposition'
    return resp


@login_required
@require_POST
def importar_aplicacao_documento_view(request):
    """
    Importa Aplicação e Documento de referência da planilha FOR.139 já preenchida.
    Sem ``aplicar`` apenas simula (mostra o que seria gravado).
    """
    from metrologia.services import importacao_planilha_service as imp

    arquivo = request.FILES.get('arquivo')
    if not arquivo or not arquivo.name.lower().endswith('.xlsx'):
        messages.error(request, 'Envie a planilha preenchida em formato Excel (.xlsx).')
        return redirect(LISTA)
    aplicar = request.POST.get('aplicar') in ('on', 'true')
    if request.POST.get('corrigir_datas') in ('on', 'true'):
        try:
            rel = imp.corrigir_datas_invertidas(arquivo.read(), aplicar=aplicar)
        except svc.ErroPlanilhaMetrologia as exc:
            messages.error(request, str(exc))
            return redirect(LISTA)
        texto = imp.resumo_datas_texto(rel)
        if aplicar:
            messages.success(request, texto)
        else:
            messages.info(request, 'SIMULAÇÃO (nada foi gravado). ' + texto)
        return redirect(LISTA)
    if request.POST.get('historico') in ('on', 'true'):
        try:
            rel = imp.importar_historico(arquivo.read(), aplicar=aplicar,
                                         sobrescrever=request.POST.get('sobrescrever') in ('on', 'true'))
        except svc.ErroPlanilhaMetrologia as exc:
            messages.error(request, str(exc))
            return redirect(LISTA)
        texto = imp.resumo_historico_texto(rel)
        if aplicar:
            messages.success(request, texto)
        else:
            messages.info(request, 'SIMULAÇÃO (nada foi gravado). ' + texto)
        return redirect(LISTA)
    try:
        rel = imp.importar(arquivo.read(), aplicar=aplicar,
                           sobrescrever=request.POST.get('sobrescrever') in ('on', 'true'))
    except svc.ErroPlanilhaMetrologia as exc:
        messages.error(request, str(exc))
        return redirect(LISTA)
    texto = imp.resumo_texto(rel)
    if aplicar:
        messages.success(request, texto)
    else:
        messages.info(request, 'SIMULAÇÃO (nada foi gravado). ' + texto)
    return redirect(LISTA)
