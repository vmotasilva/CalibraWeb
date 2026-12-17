# -*- coding: utf-8 -*-
"""Relatório das rotas que mais leem linhas do banco (ver shared/middleware/egress_metrics.py)."""
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse, JsonResponse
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
    ordem = "consultas" if request.GET.get("ordem") == "consultas" else "linhas"
    ranking = sorted(dados.items(), key=lambda kv: kv[1][ordem], reverse=True)
    if request.GET.get("format") == "json":
        return JsonResponse({"dias": dias, "rotas": [{"rota": r, **v} for r, v in ranking]})
    total = sum(v["linhas"] for _, v in ranking) or 1
    linhas = "".join(
        f"<tr><td>{escape(r)}</td><td align=right>{v['linhas']:,}</td><td align=right>{100 * v['linhas'] / total:.1f}%</td>"
        f"<td align=right>{v['requisicoes']:,}</td><td align=right>{v['linhas'] // max(v['requisicoes'], 1):,}</td>"
        f"<td align=right>{v['consultas'] // max(v['requisicoes'], 1)}</td><td align=right>{v['consultas']:,}</td></tr>"
        for r, v in ranking[:60]
    )
    html = (
        f"<h3>Consumo do banco por rota (últimos {dias} dia(s), ordenado por {ordem}; só requisições com muitas linhas ou muitas consultas)</h3>"
        "<table border=1 cellpadding=4 style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>"
        "<tr><th>Rota</th><th>Linhas</th><th>% do total</th><th>Requisições</th><th>Linhas/req.</th><th>Consultas/req.</th><th>Consultas</th></tr>"
        f"{linhas}</table>"
    )
    return HttpResponse(html)
