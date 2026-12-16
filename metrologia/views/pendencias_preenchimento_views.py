# -*- coding: utf-8 -*-
"""Tela de pendências de preenchimento dos campos da planilha FOR.139 que o Calibra ainda não tem."""

import io

import openpyxl
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from metrologia.models import CategoriaInstrumento, HistoricoCalibracao
from metrologia.services import pendencias_preenchimento_service as svc

XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
POR_PAGINA = 50


def _resposta_xlsx(conteudo, nome):
    resp = HttpResponse(conteudo, content_type=XLSX_MIME)
    resp['Content-Disposition'] = f'attachment; filename="{nome}.xlsx"'
    return resp


@login_required
@require_POST
def pendencias_preenchimento_importar_view(request):
    """Importa em massa a planilha de pendências preenchida. Sem 'aplicar' só simula."""
    arquivo = request.FILES.get('arquivo')
    destino = reverse('metrologia:pendencias_preenchimento')
    if not arquivo or not arquivo.name.lower().endswith('.xlsx'):
        messages.error(request, 'Envie a planilha preenchida em formato Excel (.xlsx).')
        return redirect(destino)
    aplicar = request.POST.get('aplicar') in ('on', 'true')
    try:
        rel = svc.importar_xlsx(arquivo.read(), aplicar=aplicar)
    except svc.ErroPreenchimento as exc:
        messages.error(request, str(exc))
        return redirect(destino)
    texto = svc.resumo_importacao(rel)
    if aplicar:
        (messages.warning if rel['erros'] else messages.success)(request, texto)
    else:
        messages.info(request, 'SIMULAÇÃO (nada foi gravado). ' + texto)
    return redirect(destino)


def _opcoes(request, fonte):
    return (fonte.get('inativos') == '1', fonte.get('todas') != '1')  # (incluir_inativos, so_ultima)


@login_required
def _ajax(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def pendencias_preenchimento_view(request):
    tipo = request.GET.get('tipo') or request.POST.get('tipo') or ''
    inativos, so_ultima = _opcoes(request, request.POST if request.method == 'POST' else request.GET)
    qs_url = f"inativos={'1' if inativos else '0'}&todas={'0' if so_ultima else '1'}"

    visao = request.GET.get('visao') or request.POST.get('visao') or 'campo'
    if visao == 'categoria':
        return _visao_categoria(request, inativos, so_ultima, qs_url)
    if request.GET.get('formato') == 'xlsx':  # todas as pendências, todos os campos
        return _resposta_xlsx(svc.exportar_xlsx(None, svc.TODAS, inativos, so_ultima), 'pendencias_todas')

    if request.method == 'POST' and request.POST.get('acao') == 'nao_atende' and tipo in svc.TIPOS_NAO_ATENDE:
        sel = [p for p in request.POST.getlist('sel') if p.isdigit()]
        try:
            if not sel:
                raise svc.ErroPreenchimento('Selecione ao menos uma linha.')
            n = svc.marcar_nao_atende(tipo, sel, request.POST.get('justificativa'),
                                      request.POST.get('resultado_encontrado'),
                                      request.POST.get('tipo_rejeicao', 'RESTRICAO'))
            messages.success(request, f'{n} faixa(s) marcada(s) como "não atende".')
        except svc.ErroPreenchimento as exc:
            messages.error(request, str(exc))
        filtro = f"&tag={request.POST['tag']}" if request.POST.get('tag') else ''
        return redirect(f"{reverse('metrologia:pendencias_preenchimento')}?tipo={tipo}&{qs_url}{filtro}")

    if request.method == 'POST' and tipo in svc.TIPOS_TELA:
        gravados, erros = 0, []
        for chave, valor in request.POST.items():
            campo_salvar, pk_txt = tipo, chave[2:]
            if tipo == svc.COMBINADO and chave[:3] in ('ve_', 'vi_'):  # erro e incerteza na mesma linha
                campo_salvar, pk_txt = ('erro' if chave[1] == 'e' else 'incerteza'), chave[3:]
            elif not chave.startswith('v_'):
                continue
            try:
                gravados += svc.salvar(campo_salvar, int(pk_txt), valor)
            except svc.ErroPreenchimento as exc:
                erros.append(str(exc))
            except (ValueError, LookupError) as exc:
                erros.append(f'Registro {chave[2:]}: {exc}')
        if tipo in svc.TIPOS_COM_UPLOAD:
            for chave, arq in request.FILES.items():
                if not chave.startswith('f_'):
                    continue
                try:
                    gravados += svc.salvar_arquivo(tipo, int(chave[2:]), arq)
                except svc.ErroPreenchimento as exc:
                    erros.append(str(exc))
                except (ValueError, LookupError) as exc:
                    erros.append(f'Registro {chave[2:]}: {exc}')
        if _ajax(request):  # upload um a um (JS): resposta curta, sem mensagens/redirect
            return JsonResponse({'gravados': gravados, 'erros': erros[:10]})
        if gravados:
            messages.success(request, f'{gravados} preenchimento(s) gravado(s).')
        for e in erros[:10]:
            messages.error(request, e)
        return redirect(f"{reverse('metrologia:pendencias_preenchimento')}?tipo={tipo}&{qs_url}"
                        f"&page={request.POST.get('page', 1)}")

    cartoes = [{'chave': k, 'rotulo': r, 'qtd': q} for k, r, q in svc.cartoes_tela(inativos, so_ultima)]
    ctx = {'tag': '', 'permite_nao_atende': False, 'cartoes': cartoes, 'tipo': tipo, 'inativos': inativos, 'so_ultima': so_ultima,
           'qs_url': qs_url, 'total': sum(c['qtd'] for c in cartoes)}

    if tipo in svc.TIPOS_TELA:
        rotulo, _, campo = svc.TIPOS_TELA[tipo]
        qs = svc.queryset(tipo, inativos, so_ultima)
        tag = (request.GET.get('tag') or '').strip()
        if tag and tipo in svc.TIPOS_NAO_ATENDE:
            qs = qs.filter(historico__instrumento__tag__iexact=tag)
        if request.GET.get('formato') == 'xlsx':
            return _resposta_xlsx(svc.exportar_xlsx(tipo, svc.TODAS, inativos, so_ultima), f'pendencias_{tipo}')
        pagina = Paginator(qs, POR_PAGINA).get_page(request.GET.get('page'))
        ctx.update({
            'tag': tag, 'permite_nao_atende': tipo in svc.TIPOS_NAO_ATENDE,
            'rotulo': rotulo, 'campo': campo, 'pagina': pagina,
            'linhas': [dict(zip(('codigo', 'descricao', 'atual'), svc.descrever(tipo, o)), pk=o.pk,
                            cert_url=svc.certificado_url(tipo, o),
                            hist_id=svc.historico_id(tipo, o),
                            erro_atual=svc.valor_atual(o, 'erro'), incerteza_atual=svc.valor_atual(o, 'incerteza'),
                            pasta_url=svc.pasta_categoria_url(tipo, o),
                            sugestoes=svc.sugestoes_anexo(o) if tipo == 'anexo_padrao' else [])
                       for o in pagina],
            'opcoes': HistoricoCalibracao.CRITERIO_RESULTADO_CHOICES,
            'codigos': svc.codigos_conhecidos(),
        })
    return render(request, 'metrologia/pendencias_preenchimento.html', ctx)


def _visao_categoria(request, inativos, so_ultima, qs_url):
    """Escolhe-se a categoria e todas as pendências dos seus instrumentos viram uma lista."""
    fonte = request.POST if request.method == 'POST' else request.GET
    cat = fonte.get('categoria', '')
    # camadas de agrupamento: sem o parâmetro = só por tag; "ordem=" vazio = lista sem degraus
    ordem = svc.ordem_valida(fonte.get('ordem')) if 'ordem' in fonte else ['tag']
    ordem_qs = 'ordem=' + ','.join(ordem)
    categoria_id = None if cat == 'sem' else (int(cat) if cat.isdigit() else False)
    url = f"{reverse('metrologia:pendencias_preenchimento')}?visao=categoria&{qs_url}&{ordem_qs}"

    if request.method == 'POST' and categoria_id is not False:
        gravados, erros = 0, []
        for chave, valor in request.POST.items():
            if not chave.startswith('c_'):
                continue
            tipo, _, pk = chave[2:].rpartition('_')
            if tipo not in svc.TIPOS:
                continue
            try:
                gravados += svc.salvar(tipo, int(pk), valor)
            except svc.ErroPreenchimento as exc:
                erros.append(str(exc))
            except (ValueError, LookupError) as exc:
                erros.append(f'Registro {pk}: {exc}')
        for chave, arq in request.FILES.items():
            if not chave.startswith('cf_'):
                continue
            tipo, _, pk = chave[3:].rpartition('_')
            try:
                gravados += svc.salvar_arquivo(tipo, int(pk), arq)
            except svc.ErroPreenchimento as exc:
                erros.append(str(exc))
            except (ValueError, LookupError) as exc:
                erros.append(f'Registro {pk}: {exc}')
        if _ajax(request):
            return JsonResponse({'gravados': gravados, 'erros': erros[:10]})
        if gravados:
            messages.success(request, f'{gravados} preenchimento(s) gravado(s).')
        for e in erros[:10]:
            messages.error(request, e)
        return redirect(f'{url}&categoria={cat}')

    if request.GET.get('formato') == 'xlsx' and categoria_id is not False:
        return _resposta_xlsx(svc.exportar_xlsx(None, categoria_id, inativos, so_ultima),
                              f'pendencias_categoria_{cat}')

    por_cat = svc.contagens_por_categoria(inativos, so_ultima)
    categorias = [{'id': c.pk, 'nome': c.nome, 'qtd': por_cat.get(c.pk, 0)}
                  for c in CategoriaInstrumento.objects.order_by('nome')]
    if por_cat.get(None):
        categorias.append({'id': 'sem', 'nome': 'Sem categoria', 'qtd': por_cat[None]})
    ctx = {'visao': 'categoria', 'categorias': categorias, 'categoria': cat, 'inativos': inativos,
           'so_ultima': so_ultima, 'qs_url': qs_url, 'total': sum(por_cat.values()),
           'opcoes': HistoricoCalibracao.CRITERIO_RESULTADO_CHOICES,
           'codigos': svc.codigos_conhecidos()}
    ctx.update({'ordem': ordem, 'ordem_qs': ordem_qs, 'camadas': _botoes_camadas(ordem)})
    if categoria_id is not False:
        itens = svc.itens_da_categoria(categoria_id, inativos, so_ultima)
        ctx.update({'linhas': svc.agrupar(itens, ordem), 'qtd_itens': len(itens),
                    'qtd_instrumentos': len({i['tag'] for i in itens}),
                    'nome_categoria': next((c['nome'] for c in categorias if str(c['id']) == cat), '')})
    return render(request, 'metrologia/pendencias_preenchimento.html', ctx)


def _botoes_camadas(ordem):
    """Botões das camadas: clicar acrescenta ao fim da ordem; clicar de novo remove."""
    botoes = []
    for chave, rotulo in svc.CAMADAS.items():
        nova = [c for c in ordem if c != chave] if chave in ordem else ordem + [chave]
        botoes.append({'chave': chave, 'rotulo': rotulo,
                       'posicao': ordem.index(chave) + 1 if chave in ordem else 0,
                       'qs': 'ordem=' + ','.join(nova)})
    return botoes


@login_required
def historico_detalhe_popup_view(request, historico_id):
    """Fragmento do pop-up de detalhamento do certificado (o mesmo da tela do instrumento),
    para abrir direto da lista de pendências."""
    from shared.templatetags.nav_access import can_nav_view
    hist = get_object_or_404(HistoricoCalibracao.objects.select_related('instrumento'), pk=historico_id)
    return render(request, 'metrologia/_historico_modal_form.html', {
        'item': hist, 'instrumento': hist.instrumento, 'sem_salvar_carimbar': True,
        'can_editar_historico': can_nav_view(request.user, 'editar_historico_calibracao', 'metrologia'),
        'can_remover_historico': can_nav_view(request.user, 'remover_historico', 'metrologia'),
        'can_carimbar_certificado': False,
    })
