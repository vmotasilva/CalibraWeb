"""Links públicos (sem login) de visualização dos dashboards de HC e CF — somente leitura."""
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.db.models import F

from .models import LinkPublico
from .views_cf import montar_dashboard_cf
from .views_hc import _pode_gerir_links, montar_dashboard_hc

TEMPLATES = {LinkPublico.TELA_HC: "laboratorio/hc_dashboard.html", LinkPublico.TELA_CF: "laboratorio/cf_dashboard.html"}
MONTADORES = {LinkPublico.TELA_HC: montar_dashboard_hc, LinkPublico.TELA_CF: montar_dashboard_cf}
MAX_ATUALIZAR_MIN = 1440


@require_GET
@never_cache
def publico_dashboard(request, token):
    """Dashboard em modo leitura: sem login, sem menu, sem botões de edição; só os filtros de consulta."""
    link = LinkPublico.objects.filter(token=token, ativo=True).first()
    if link is None:
        raise Http404("Link inválido ou revogado.")
    LinkPublico.objects.filter(pk=link.pk).update(acessos=F("acessos") + 1, ultimo_acesso=timezone.now())
    ctx = MONTADORES[link.tela](request, publico=True)
    ctx.update(base_template="laboratorio/publico_base.html", titulo=link.get_tela_display(), link_publico=link,
               atualizar_minutos=min(link.atualizar_minutos, MAX_ATUALIZAR_MIN), agora=timezone.localtime())
    resp = render(request, TEMPLATES[link.tela], ctx)
    resp["X-Robots-Tag"] = "noindex, nofollow"
    resp["Referrer-Policy"] = "no-referrer"  # o token não vaza para os CDNs de CSS/JS
    return resp


# --------------------------------------------------------------------------- gestão dos links (logado)
def _exigir_gestao(request):
    if not _pode_gerir_links(request.user):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied


@login_required
def links_publicos(request):
    _exigir_gestao(request)
    links = []
    for l in LinkPublico.objects.select_related("criado_por"):
        l.url = request.build_absolute_uri(f"/laboratorio/publico/{l.token}/")
        links.append(l)
    return render(request, "laboratorio/links_publicos.html", {"links": links, "telas": LinkPublico.TELAS})


@login_required
@require_POST
def link_publico_criar(request):
    _exigir_gestao(request)
    tela = request.POST.get("tela")
    if tela not in dict(LinkPublico.TELAS):
        return redirect("laboratorio:links_publicos")
    try:
        minutos = max(0, min(int(request.POST.get("atualizar_minutos", 5)), MAX_ATUALIZAR_MIN))
    except ValueError:
        minutos = 5
    LinkPublico.objects.create(tela=tela, rotulo=(request.POST.get("rotulo") or "").strip()[:120],
                               atualizar_minutos=minutos, criado_por=request.user)
    return redirect("laboratorio:links_publicos")


@login_required
@require_POST
def link_publico_acao(request, pk):
    """Revoga, reativa ou exclui um link."""
    _exigir_gestao(request)
    link = get_object_or_404(LinkPublico, pk=pk)
    acao = request.POST.get("acao")
    if acao == "excluir":
        link.delete()
    elif acao in ("revogar", "reativar"):
        link.ativo = acao == "reativar"
        link.save(update_fields=["ativo"])
    return redirect("laboratorio:links_publicos")
