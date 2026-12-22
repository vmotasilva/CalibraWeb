# -*- coding: utf-8 -*-
"""Relatório das rotas que mais leem linhas do banco (ver shared/middleware/egress_metrics.py)."""
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse, JsonResponse
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils.html import escape

from shared.middleware import egress_metrics


def _dias(request):
    try:
        return max(1, min(int(request.GET.get("dias", 2)), 14))
    except ValueError:
        return 2


@staff_member_required
def egress_metricas_view(request):
    if not request.user.is_superuser:
        return HttpResponse("Acesso restrito a superusuários.", status=403)
    dias = _dias(request)
    dados = egress_metrics.ler_dias(dias)
    if dados is None:
        return HttpResponse("Medição indisponível: o cache não é Redis.", status=503)
    ordem = request.GET.get("ordem")
    ordem = ordem if ordem in ("consultas", "linhas") else "bytes"
    ranking = sorted(dados.items(), key=lambda kv: kv[1][ordem], reverse=True)
    if request.GET.get("format") == "json":
        return JsonResponse({"dias": dias, "rotas": [{"rota": r, **v} for r, v in ranking]})
    total = sum(v[ordem] for _, v in ranking) or 1
    linhas = "".join(
        f"<tr><td>{escape(r)}</td><td align=right>{v['bytes'] / 1e6:,.1f}</td><td align=right>{v['linhas']:,}</td>"
        f"<td align=right>{100 * v[ordem] / total:.1f}%</td>"
        f"<td align=right>{v['requisicoes']:,}</td><td align=right>{v['bytes'] / max(v['requisicoes'], 1) / 1e3:,.0f}</td>"
        f"<td align=right>{v['linhas'] // max(v['requisicoes'], 1):,}</td>"
        f"<td align=right>{v['consultas'] // max(v['requisicoes'], 1)}</td><td align=right>{v['consultas']:,}</td></tr>"
        for r, v in ranking[:60]
    )
    html = (
        f"<h3>Consumo do banco por rota (últimos {dias} dia(s), ordenado por {ordem}; só requisições com muitas linhas, bytes ou consultas; MB é estimativa)</h3>"
        "<table border=1 cellpadding=4 style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>"
        f"<tr><th>Rota</th><th>MB (est.)</th><th>Linhas</th><th>% do total ({ordem})</th><th>Requisições</th><th>KB/req.</th><th>Linhas/req.</th><th>Consultas/req.</th><th>Consultas</th></tr>"
        f"{linhas}</table>"
    )
    return HttpResponse(html)


def _texto_do_padrao(padrao):
    texto = str(padrao.pattern)
    return texto[1:] if texto.startswith("^") else texto


def todas_as_rotas(resolver=None, prefixo=""):
    """Todas as rotas do projeto no mesmo formato de ``resolver_match.route``."""
    resolver = resolver or get_resolver()
    rotas = []
    for item in resolver.url_patterns:
        texto = prefixo + _texto_do_padrao(item)
        if isinstance(item, URLResolver):
            rotas.extend(todas_as_rotas(item, texto))
        elif isinstance(item, URLPattern):
            rotas.append(texto.rstrip("$"))
    return rotas


_ROTAS_FORA_DA_ANALISE = egress_metrics._IGNORAR_ROTAS + ("admin/", "__debug__", "api/schema", "accounts/")


@staff_member_required
def acessos_view(request):
    """Acessos estimados por rota nos últimos N dias, e as rotas que não tiveram nenhum acesso."""
    if not request.user.is_superuser:
        return HttpResponse("Acesso restrito a superusuários.", status=403)
    try:
        dias = max(1, min(int(request.GET.get("dias", 7)), 60))
    except ValueError:
        dias = 7
    acessos = egress_metrics.ler_acessos(dias)
    if acessos is None:
        return HttpResponse("Contagem indisponível: o cache não é Redis.", status=503)
    ranking = sorted(acessos.items(), key=lambda kv: kv[1], reverse=True)
    sem_acesso = sorted(
        r for r in set(todas_as_rotas())
        if r not in acessos and not r.startswith(_ROTAS_FORA_DA_ANALISE)
    )
    if request.GET.get("format") == "json":
        return JsonResponse({
            "dias": dias,
            "amostra": egress_metrics._amostra_acessos(),
            "acessos": [{"rota": r, "acessos": n} for r, n in ranking],
            "sem_acesso": sem_acesso,
        })
    linhas = "".join(f"<tr><td>{escape(r)}</td><td align=right>{n:,}</td></tr>" for r, n in ranking)
    sem = "".join(f"<li>{escape(r)}</li>" for r in sem_acesso)
    html = (
        f"<h3>Acessos por rota (últimos {dias} dia(s); estimativa, amostra 1/{egress_metrics._amostra_acessos() or 'off'})</h3>"
        "<table border=1 cellpadding=4 style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>"
        f"<tr><th>Rota</th><th>Acessos</th></tr>{linhas}</table>"
        f"<h3>Rotas sem nenhum acesso no período ({len(sem_acesso)})</h3>"
        f"<ul style='font-family:sans-serif;font-size:13px'>{sem}</ul>"
    )
    return HttpResponse(html)
