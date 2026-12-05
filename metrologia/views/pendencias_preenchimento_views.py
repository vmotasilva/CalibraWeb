# -*- coding: utf-8 -*-
"""Tela de pendências de preenchimento dos campos da planilha FOR.139 que o Calibra ainda não tem."""

import io

import openpyxl
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from metrologia.models import HistoricoCalibracao
from metrologia.services import pendencias_preenchimento_service as svc

XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
POR_PAGINA = 50


def _opcoes(request, fonte):
    return (fonte.get('inativos') == '1', fonte.get('todas') != '1')  # (incluir_inativos, so_ultima)


@login_required
def pendencias_preenchimento_view(request):
    tipo = request.GET.get('tipo') or request.POST.get('tipo') or ''
    inativos, so_ultima = _opcoes(request, request.POST if request.method == 'POST' else request.GET)
    qs_url = f"inativos={'1' if inativos else '0'}&todas={'0' if so_ultima else '1'}"

    if request.method == 'POST' and tipo in svc.TIPOS:
        gravados, erros = 0, []
        for chave, valor in request.POST.items():
            if not chave.startswith('v_'):
                continue
            try:
                gravados += svc.salvar(tipo, int(chave[2:]), valor)
            except svc.ErroPreenchimento as exc:
                erros.append(str(exc))
            except (ValueError, LookupError) as exc:
                erros.append(f'Registro {chave[2:]}: {exc}')
        if gravados:
            messages.success(request, f'{gravados} preenchimento(s) gravado(s).')
        for e in erros[:10]:
            messages.error(request, e)
        return redirect(f"{reverse('metrologia:pendencias_preenchimento')}?tipo={tipo}&{qs_url}"
                        f"&page={request.POST.get('page', 1)}")

    contagem = svc.contagens(inativos, so_ultima)
    cartoes = [{'chave': k, 'rotulo': v[0], 'qtd': contagem[k]} for k, v in svc.TIPOS.items()]
    ctx = {'cartoes': cartoes, 'tipo': tipo, 'inativos': inativos, 'so_ultima': so_ultima,
           'qs_url': qs_url, 'total': sum(contagem.values())}

    if tipo in svc.TIPOS:
        rotulo, _, campo = svc.TIPOS[tipo]
        qs = svc.queryset(tipo, inativos, so_ultima)
        if request.GET.get('formato') == 'xlsx':
            wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Pendências'
            ws.append(['Código', 'Registro', rotulo])
            for o in qs.iterator():
                cod, desc, _ = svc.descrever(tipo, o)
                ws.append([cod, desc, None])
            buf = io.BytesIO(); wb.save(buf)
            resp = HttpResponse(buf.getvalue(), content_type=XLSX_MIME)
            resp['Content-Disposition'] = f'attachment; filename="pendencias_{tipo}.xlsx"'
            return resp
        pagina = Paginator(qs, POR_PAGINA).get_page(request.GET.get('page'))
        ctx.update({
            'rotulo': rotulo, 'campo': campo, 'pagina': pagina,
            'linhas': [dict(zip(('codigo', 'descricao', 'atual'), svc.descrever(tipo, o)), pk=o.pk)
                       for o in pagina],
            'opcoes': HistoricoCalibracao.CRITERIO_RESULTADO_CHOICES,
        })
    return render(request, 'metrologia/pendencias_preenchimento.html', ctx)
