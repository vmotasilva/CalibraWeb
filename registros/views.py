import base64

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from organization.models import Unidade
from procedures.services.controle_treinamento_service import ErroPlanilha
from registros import exportacao, importacao, servicos
from registros.forms import RegistroForm, TemplateForm
from registros.models import ImportacaoRegistro, RegistroQualidade as R, TemplateControle
from shared.permissions import has_view_access

LIMITE_ARQUIVO = 4 * 1024 * 1024  # a hospedagem recusa requisições acima de 4,5 MB


def _negado(request, view_name):
    if has_view_access(request.user, view_name):
        return None
    messages.error(request, "Você não tem permissão para acessar esta função.")
    return redirect("home")


def _filtrar(params):
    """Aplica os filtros da lista (também usados na exportação)."""
    qs = R.objects.all()
    hoje = timezone.localdate()
    if params.get("unidade", "").isdigit():
        qs = qs.filter(unidade_id=int(params["unidade"]))
    if params.get("tipo") in dict(R.TIPOS):
        qs = qs.filter(tipo=params["tipo"])
    if params.get("ano", "").isdigit():
        qs = qs.filter(data_abertura__year=int(params["ano"]))
    status = params.get("status", "")
    vencido = Q(situacao=R.EM_ANDAMENTO, data_prevista__lt=hoje)
    if status == "atrasado":
        qs = qs.filter(vencido)
    elif status == R.EM_ANDAMENTO:
        qs = qs.filter(situacao=status).exclude(vencido)
    elif status in dict(R.SITUACOES):
        qs = qs.filter(situacao=status)
    busca = params.get("q", "").strip()
    if busca:
        qs = qs.filter(Q(numero__icontains=busca) | Q(descricao__icontains=busca) | Q(responsaveis_texto__icontains=busca))
    return qs


@login_required
def lista(request):
    if (r := _negado(request, "registros:lista")):
        return r
    qs = _filtrar(request.GET)
    hoje = timezone.localdate()
    resumo = qs.aggregate(
        total=Count("pk"),
        concluidos=Count("pk", filter=Q(situacao=R.CONCLUIDO)),
        cancelados=Count("pk", filter=Q(situacao=R.CANCELADO)),
        atrasados=Count("pk", filter=Q(situacao=R.EM_ANDAMENTO, data_prevista__lt=hoje)),
        abertos=Count("pk", filter=Q(situacao=R.EM_ANDAMENTO)),
    )
    resumo["em_andamento"] = resumo["abertos"] - resumo["atrasados"]
    pagina = Paginator(qs.select_related("unidade").defer("sincronia"), 50).get_page(request.GET.get("page"))
    filtros = request.GET.copy()
    filtros.pop("page", None)
    return render(request, "registros/lista.html", {
        "pagina": pagina,
        "resumo": resumo,
        "filtros": filtros.urlencode(),
        "unidades": Unidade.objects.filter(registros_qualidade__isnull=False).distinct(),
        "anos": [d.year for d in R.objects.dates("data_abertura", "year", order="DESC")],
        "tipos": R.TIPOS,
        "pode_novo": has_view_access(request.user, "registros:novo"),
        "pode_editar": has_view_access(request.user, "registros:editar"),
        "pode_exportar": has_view_access(request.user, "registros:exportar"),
        "pode_importar": has_view_access(request.user, "registros:importar"),
        "pode_templates": has_view_access(request.user, "registros:templates"),
    })


def _formulario(request, instancia):
    form = RegistroForm(request.POST or None, instance=instancia)
    if request.method == "POST" and form.is_valid():
        reg = servicos.salvar_registro(form, request.user)
        messages.success(request, f"Registro {reg.numero} salvo.")
        return redirect("registros:lista")
    return render(request, "registros/form.html", {"form": form, "registro": instancia, "origens": R.ORIGENS})


@login_required
def novo(request):
    if (r := _negado(request, "registros:novo")):
        return r
    return _formulario(request, R())


@login_required
def editar(request, pk):
    if (r := _negado(request, "registros:editar")):
        return r
    return _formulario(request, get_object_or_404(R, pk=pk))


@login_required
def exportar(request):
    if (r := _negado(request, "registros:exportar")):
        return r
    template = TemplateControle.objects.filter(ativo=True).first()
    if template is None:
        messages.error(request, "Envie o arquivo do FOR.164 em Templates antes de gerar o controle.")
        return redirect("registros:lista")
    registros = list(
        _filtrar(request.GET).select_related("unidade").prefetch_related("responsaveis").order_by(F("ordem").asc(nulls_last=True), "data_abertura", "numero")
    )
    try:
        dados = exportacao.gerar(template, registros)
    except (ErroPlanilha, importacao.ErroImportacao) as e:
        messages.error(request, f"Não foi possível gerar o controle: {e}")
        return redirect("registros:lista")
    for reg, valores in exportacao.linhas_da_planilha(registros):
        valores.update(tipo=reg.tipo, situacao=reg.situacao)
        reg.sincronia = {c: valores[c] for c in importacao.CAMPOS}
    R.objects.bulk_update(registros, ["sincronia"])
    resposta = HttpResponse(dados, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    codigo = "".join(c for c in template.codigo if c.isalnum() or c in ".-_") or "FOR.164"
    nome = f"{codigo} - Controle Anual dos Registros {timezone.localdate():%Y-%m-%d}.xlsx"
    resposta["Content-Disposition"] = f'attachment; filename="{nome}"'
    return resposta


def _ler_envio(arquivo):
    if not arquivo:
        raise importacao.ErroImportacao("Escolha o arquivo .xlsx.")
    if arquivo.size > LIMITE_ARQUIVO:
        raise importacao.ErroImportacao("Arquivo acima de 4 MB.")
    return arquivo.read()


@login_required
def importar(request):
    if (r := _negado(request, "registros:importar")):
        return r
    if request.method == "POST":
        arquivo = request.FILES.get("arquivo")
        try:
            previa_ = importacao.criar_previa(_ler_envio(arquivo), arquivo.name if arquivo else "", request.user)
        except importacao.ErroImportacao as e:
            messages.error(request, str(e))
        else:
            return redirect("registros:previa", pk=previa_.pk)
    return render(request, "registros/importar.html", {
        "historico": ImportacaoRegistro.objects.filter(situacao=ImportacaoRegistro.APLICADA)
        .defer("dados").select_related("enviado_por")[:10],
    })


@login_required
def previa(request, pk):
    if (r := _negado(request, "registros:previa")):
        return r
    registro = get_object_or_404(ImportacaoRegistro, pk=pk, enviado_por=request.user, situacao=ImportacaoRegistro.PREVIA)
    if request.method == "POST":
        try:
            res = importacao.aplicar(registro, set(request.POST.getlist("conflito")), request.user)
        except importacao.ErroImportacao as e:
            messages.error(request, str(e))
            return redirect("registros:importar")
        messages.success(
            request,
            f"Importação concluída: {res['criados']} novos, {res['alterados']} alterados, {res['iguais']} sem mudança, "
            f"{res['ignorados']} ignorados, {res['conflitos_mantidos']} conflitos mantidos como no Calibra.",
        )
        return redirect("registros:lista")
    linhas = importacao.comparar(registro.dados["linhas"])
    contagem = {a: sum(1 for l in linhas if l["acao"] == a) for a in ("novo", "alterar", "igual", "erro")}
    return render(request, "registros/previa.html", {
        "importacao": registro,
        "linhas": [l for l in linhas if l["acao"] != "igual" or l["avisos"]],
        "contagem": contagem,
        "unidades_novas": importacao.unidades_novas(linhas),
    })


@login_required
def templates(request):
    if (r := _negado(request, "registros:templates")):
        return r
    form = TemplateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        arquivo = form.cleaned_data["arquivo"]
        try:
            dados = _ler_envio(arquivo)
            exportacao.validar_template(dados)
        except (ErroPlanilha, importacao.ErroImportacao) as e:
            messages.error(request, str(e))
        else:
            TemplateControle.objects.filter(ativo=True).update(ativo=False)
            TemplateControle.objects.create(
                codigo=form.cleaned_data["codigo"], nome_arquivo=arquivo.name[:255],
                arquivo_base64=base64.b64encode(dados).decode("ascii"),
                corrigir_faixas=form.cleaned_data["corrigir_faixas"], enviado_por=request.user,
            )
            messages.success(request, "Template salvo. Ele passa a ser usado na geração do controle.")
            return redirect("registros:templates")
    return render(request, "registros/templates.html", {
        "form": form,
        "lista": TemplateControle.objects.defer("arquivo_base64").select_related("enviado_por"),
    })
