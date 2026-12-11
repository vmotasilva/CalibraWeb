"""Central de Ocorrências: tela única para listar e tratar ocorrências de todos os módulos."""
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from shared import ocorrencias as central

ABAS = (("minhas", "Envolvem você"), ("abertas", "Todas em aberto"), ("encerradas", "Encerradas"))
ORDENS = (
    ("urgencia", "Mais urgentes (atrasadas primeiro)"),
    ("prazo", "Prazo mais próximo"),
    ("recentes", "Mais recentes"),
    ("antigas", "Mais antigas"),
)
_FUTURO = date.max
PAGINA = 20


def _ordenar(itens, ordem):
    if ordem == "prazo":
        return sorted(itens, key=lambda i: (i.prazo or _FUTURO, -i.data_ordem.timestamp()))
    if ordem == "recentes":
        return sorted(itens, key=lambda i: -i.data_ordem.timestamp())
    if ordem == "antigas":
        return sorted(itens, key=lambda i: i.data_ordem.timestamp())
    # urgência: atrasadas (mais dias primeiro), depois por prazo; sem prazo por último.
    # O destaque "envolve você" é só visual e não altera a posição.
    return sorted(itens, key=lambda i: (not i.vencida, -i.dias_atraso, i.prazo or _FUTURO, i.data_ordem.timestamp()))


def _lista_para(request):
    aba = (request.GET.get("aba") or "").strip()
    origem = (request.GET.get("origem") or "").strip()
    q = (request.GET.get("q") or "").strip().lower()
    atraso = request.GET.get("atraso") == "1"
    resp = (request.GET.get("resp") or "").strip()
    try:
        limite = max(PAGINA, min(int(request.GET.get("limite") or PAGINA), 1000))
    except ValueError:
        limite = PAGINA
    ordem = (request.GET.get("ordem") or "").strip()
    if ordem not in {o for o, _ in ORDENS}:
        ordem = "urgencia"
    if aba not in {a for a, _ in ABAS}:
        aba = ""
    if origem not in central.ORIGENS:
        origem = ""

    # Sempre carrega todas as origens: os contadores das demais origens não podem zerar ao filtrar uma delas.
    todas_abertas = central.listar_ocorrencias(request.user, "abertas", "")
    abertas = [i for i in todas_abertas if not origem or i.origem == origem]
    encerradas = None
    if aba == "encerradas":
        encerradas = central.listar_ocorrencias(request.user, "encerradas", origem)

    minhas = [i for i in abertas if i.envolve_usuario]
    # Sem aba escolhida: prioriza o que envolve o usuário; se não há nada, mostra todas.
    if not aba:
        aba = "minhas" if minhas else "abertas"
    itens = {"minhas": minhas, "abertas": abertas, "encerradas": encerradas or []}[aba]
    if aba == "encerradas":
        atraso = False
    elif atraso:
        itens = [i for i in itens if i.vencida]
    responsaveis = sorted({n for i in itens for n in i.responsaveis}, key=str.casefold)
    if resp:
        itens = [i for i in itens if resp in i.responsaveis]

    # Filtros específicos da origem selecionada (ex.: Auditoria → Modelo; Laboratório → Setor e Categoria).
    filtros_origem, f_params = [], []
    if origem:
        for chave, rotulo in central.ORIGENS[origem].FILTROS:
            sel = (request.GET.get(f"f_{chave}") or "").strip()
            valores = {}
            for i in itens:
                v = i.facetas.get(chave)
                if v and v[0]:
                    valores[v[0]] = v[1]
            if sel and sel not in valores:
                valores[sel] = sel.casefold()
            filtros_origem.append((chave, rotulo, sorted(valores, key=lambda v: valores[v]), sel))
            if sel:
                f_params.append((f"f_{chave}", sel))
        for chave, _rotulo, _vals, sel in filtros_origem:
            if sel:
                itens = [i for i in itens if (i.facetas.get(chave) or ("",))[0] == sel]
    itens = _ordenar(itens, "recentes" if aba == "encerradas" and not request.GET.get("ordem") else ordem)
    if q:
        itens = [
            i for i in itens
            if q in f"{i.titulo} {i.descricao} {i.origem_nome} {' '.join(i.responsaveis)} {' '.join(u['titulo'] + ' ' + u['descricao'] for u in i.unificadas)}".lower()
        ]
    por_origem = {}
    for i in todas_abertas:
        por_origem[i.origem] = por_origem.get(i.origem, 0) + 1
    return {
        "itens": itens[:limite],
        "itens_todos": itens,
        "total_itens": len(itens),
        "limite": limite,
        "proximo_limite": limite + PAGINA,
        "restantes": max(0, len(itens) - limite),
        "resumo": {
            "abertas": len(abertas),
            "vencidas": sum(1 for i in abertas if i.vencida),
            "minhas": len(minhas),
            "sem_responsavel": sum(1 for i in abertas if not i.responsaveis),
        },
        "aba": aba,
        "abas": [
            (a, nome, len(minhas) if a == "minhas" else len(abertas) if a == "abertas" else None)
            for a, nome in ABAS
        ],
        "origem": origem,
        "origens": [(k, o.nome, o.icon, por_origem.get(k, 0)) for k, o in central.ORIGENS.items()],
        "q": q,
        "atraso": atraso,
        "resp": resp,
        "filtros_origem": filtros_origem,
        "extra_qs_base": urlencode([(k, v) for k, v in (("ordem", request.GET.get("ordem") and ordem), ("resp", resp), ("q", q)) if v]),
        "extra_qs": urlencode([(k, v) for k, v in (("ordem", request.GET.get("ordem") and ordem), ("resp", resp), ("q", q)) if v] + f_params),
        "responsaveis": responsaveis,
        "ordem": ordem,
        "ordens": ORDENS,
        "total_vencidas": sum(1 for i in abertas if i.vencida),
    }


@login_required
def ocorrencias_central_view(request):
    ctx = _lista_para(request)
    abrir = (request.GET.get("abrir") or "").strip()
    uids = [i.uid for i in ctx["itens_todos"]]
    ctx["abrir"] = abrir if abrir in uids else ""
    if ctx["abrir"] and uids.index(abrir) >= len(ctx["itens"]):  # garante que o card reaberto esteja renderizado
        ctx["itens"] = ctx["itens_todos"][:uids.index(abrir) + 1]
        ctx["restantes"] = len(ctx["itens_todos"]) - len(ctx["itens"])
        ctx["limite"] = len(ctx["itens"])
        ctx["proximo_limite"] = ctx["limite"] + PAGINA
    if ctx["abrir"]:  # abrir a ocorrência dá baixa nos alertas de citação dela
        central.marcar_mencoes_lidas(request.user, ctx["abrir"])
    ctx["next_qs"] = request.GET.urlencode()
    return render(request, "shared/ocorrencias_central.html", ctx)


@login_required
@require_POST
def ocorrencias_acao_view(request):
    res = central.executar_acao(
        request.user,
        request.POST.get("uid", ""),
        request.POST.get("acao", ""),
        {
            "texto": request.POST.get("texto", ""),
            "destinatarios": request.POST.getlist("destinatarios"),
            "responsaveis": request.POST.getlist("responsaveis"),
            "responsavel": request.POST.get("responsavel", "") or next(iter(request.POST.getlist("responsaveis")), ""),
            "prazo": request.POST.get("prazo", ""),
            "acao_id": request.POST.get("acao_id", ""),
        },
    )
    return _voltar(request, res, request.POST.get("uid", ""))


def _voltar(request, res, uid_abrir: str):
    """Mostra o resultado e volta para a lista com os mesmos filtros, reabrindo o pop-up da ocorrência tratada."""
    from urllib.parse import parse_qsl

    (messages.success if res.ok else messages.error)(request, res.msg)
    qs = (request.POST.get("next_qs") or "").strip()
    # next_qs vem do próprio formulário; mantém apenas parâmetros conhecidos da listagem
    permitido = {"aba", "origem", "q", "atraso", "resp", "ordem", "limite"}
    params = [(k, v) for k, v in parse_qsl(qs) if k in permitido or k.startswith("f_")]
    if uid_abrir:
        params.append(("abrir", uid_abrir))
    qs = urlencode(params)
    return redirect(reverse("ocorrencias_central") + (f"?{qs}" if qs else ""))


@login_required
@require_POST
def ocorrencias_unificar_view(request):
    """Unifica as ocorrências marcadas (mesma origem) na principal escolhida."""
    uids = [u for u in request.POST.getlist("uids") if ":" in u]
    principal = request.POST.get("principal", "")
    origens = {u.partition(":")[0] for u in uids} | {principal.partition(":")[0]}
    pk_principal = principal.partition(":")[2]
    if len(origens) != 1 or principal not in uids or not pk_principal.isdigit():
        res = central.ResultadoAcao(False, "Selecione ocorrências de uma mesma origem e indique a principal.")
    else:
        res = central.unificar(request.user, origens.pop(), int(pk_principal), [u.partition(":")[2] for u in uids])
    return _voltar(request, res, principal if res.ok else "")


@login_required
@require_POST
def ocorrencias_separar_view(request):
    """Desfaz a unificação de uma ocorrência; reabre o pop-up da principal."""
    uid = request.POST.get("uid", "")
    origem, _, pk = uid.partition(":")
    res = central.separar(request.user, origem, int(pk)) if pk.isdigit() else central.ResultadoAcao(False, "Ocorrência inválida.")
    return _voltar(request, res, request.POST.get("principal", "") if res.ok else "")


@login_required
def api_usuarios_view(request):
    """Busca (AJAX) de usuários para escolher responsáveis: ?q=texto (nome, colaborador ou login)."""
    return JsonResponse({"results": central.buscar_usuarios(request.GET.get("q", ""), so_usuarios=request.GET.get("modo") == "usuario")})


@login_required
def api_plano_view(request, origem, pk):
    """Plano de ação da ocorrência (usado pelo widget das telas de origem)."""
    dados = central.plano_json(request.user, origem, pk)
    if dados is None:
        return JsonResponse({"erro": "Ocorrência não encontrada ou sem acesso."}, status=404)
    return JsonResponse(dados)


@login_required
@require_POST
def api_plano_acao_view(request):
    """Executa uma ação do plano (nova, concluir, redirecionar, cancelar) e devolve o plano atualizado."""
    uid = request.POST.get("uid", "")
    acao = request.POST.get("acao", "")
    if acao not in central.ACOES_PLANO:
        return JsonResponse({"ok": False, "erro": "Ação inválida."}, status=400)
    res = central.executar_acao(request.user, uid, acao, {
        "texto": request.POST.get("texto", ""),
        "responsaveis": request.POST.getlist("responsaveis"),
        "prazo": request.POST.get("prazo", ""),
        "acao_id": request.POST.get("acao_id", ""),
        "mencoes": request.POST.getlist("mencoes"),
    })
    origem, _, pk = uid.partition(":")
    plano = central.plano_json(request.user, origem, int(pk)) if pk.isdigit() else None
    return JsonResponse({"ok": res.ok, "mensagem": res.msg, "erro": "" if res.ok else res.msg, "plano": plano},
                        status=200 if res.ok else 400)
