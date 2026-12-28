import base64

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from organization.models import Unidade
from procedures.services.controle_treinamento_service import ErroPlanilha
from registros import exportacao, formularios, importacao, importacao_formularios as imp_form, numeracao, outros, plano, servicos, vinculos
from registros.forms import AcaoForm, AtualizacaoForm, FichaForm, RegistroForm, TemplateForm, TratativaForm
from registros.models import DetalheRNC, ImportacaoRegistro, NomeResponsavel, RegistroQualidade as R, TemplateControle
from rh.models import Colaborador
from shared.ocorrencias import invalidar_counts
from shared.permissions import has_view_access

LIMITE_ARQUIVO = 4 * 1024 * 1024  # a hospedagem recusa requisições acima de 4,5 MB


def _negado(request, view_name):
    if has_view_access(request.user, view_name):
        return None
    messages.error(request, "Você não tem permissão para acessar esta função.")
    return redirect("home")


STATUS_DO_FILTRO = (("EM_ANDAMENTO", "Em andamento"), ("atrasado", "Atrasado"),
                    ("CONCLUIDO", "Concluído"), ("CANCELADO", "Cancelado"))


def _status_marcados(params):
    pedidos = params.getlist("status") if hasattr(params, "getlist") else [params.get("status", "")]
    return [valor for valor, _ in STATUS_DO_FILTRO if valor in pedidos]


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
    if marcados := _status_marcados(params):  # "Em andamento" não inclui os atrasados
        vencido = Q(situacao=R.EM_ANDAMENTO, data_prevista__lt=hoje)
        no_prazo = Q(situacao=R.EM_ANDAMENTO) & (Q(data_prevista__gte=hoje) | Q(data_prevista__isnull=True))
        escolha = Q()
        for status in marcados:
            escolha |= {"atrasado": vencido, R.EM_ANDAMENTO: no_prazo}.get(status, Q(situacao=status))
        qs = qs.filter(escolha)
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
        "status_opcoes": STATUS_DO_FILTRO,
        "status_marcados": (marcados := _status_marcados(request.GET)),
        "status_resumo": ", ".join(rotulo for valor, rotulo in STATUS_DO_FILTRO if valor in marcados) or "Todos os status",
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
        return redirect("registros:detalhe", pk=reg.pk) if has_view_access(request.user, "registros:detalhe") else redirect("registros:lista")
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
    template = TemplateControle.objects.filter(ativo=True, formulario="FOR164").first()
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
        "historico": ImportacaoRegistro.objects.filter(situacao=ImportacaoRegistro.APLICADA, formulario="FOR164")
        .defer("dados").select_related("enviado_por")[:10],
    })


@login_required
def previa(request, pk):
    if (r := _negado(request, "registros:previa")):
        return r
    registro = get_object_or_404(ImportacaoRegistro, pk=pk, enviado_por=request.user, situacao=ImportacaoRegistro.PREVIA, formulario="FOR164")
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
            formulario = form.cleaned_data["formulario"]
            if formulario == "FOR164":
                exportacao.validar_template(dados)
            else:
                formularios.validar_template(formulario, dados)
        except (ErroPlanilha, importacao.ErroImportacao) as e:
            messages.error(request, str(e))
        else:
            TemplateControle.objects.filter(ativo=True, formulario=formulario).update(ativo=False)
            TemplateControle.objects.create(
                formulario=formulario,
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


@login_required
def detalhe(request, pk):
    if (r := _negado(request, "registros:detalhe")):
        return r
    reg = get_object_or_404(R.objects.select_related("unidade"), pk=pk)
    mapa = importacao.mapa_colaboradores()
    # Aberta, sem ninguém vinculado e com algum nome que não foi marcado como "não é colaborador".
    sem_vinculo = lambda a, v: a.aberta and not a.responsaveis.all() and not (
        v["quem"] and all(mapa.get(importacao.norm(n)) == () for n in importacao.nomes_de(v["quem"])))
    # Para o filtro: os colaboradores vinculados e os nomes que não ligam a ninguém do cadastro.
    pessoas = lambda a, v: sorted({c.nome_completo for c in a.responsaveis.all()} |
                                  {n for n in importacao.nomes_de(v["quem"]) if not mapa.get(importacao.norm(n))})
    acoes = [{"acao": a, "v": (v := plano.valores(a, c)), "prazo": a.prazo, "sem_vinculo": sem_vinculo(a, v),
              "pessoas": pessoas(a, v)}
             for a, c in plano.acoes_do_registro(reg)]
    responsaveis_do_plano = sorted({n for l in acoes for n in l["pessoas"]}, key=importacao.norm)
    rnc = getattr(reg, "rnc", None)
    ferramentas = sum(bool(x) for x in (rnc.ishikawa, rnc.porques, rnc.brainstorming, rnc.pareto)) if rnc else 0
    ativos = set(TemplateControle.objects.filter(ativo=True).values_list("formulario", flat=True))
    gerar = []
    if "FOR071" in ativos and reg.tipo == "RNC":
        gerar.append(("FOR071", "Gerar RNC (FOR.071)"))
    formulario = FICHA_DO_TIPO.get(reg.tipo)
    if formulario in ativos:
        codigo = "LATAM-FR-QMS-19" if formulario == "MOC" else formulario.replace("FOR", "FOR.")
        gerar.append((formulario, f"Gerar {reg.get_tipo_display()} ({codigo})"))
    if "FOR134" in ativos:
        gerar.append(("FOR134", "Gerar plano de ação (FOR.134)"))
    ficha_linhas = []
    if formulario:
        dados = outros.ficha_do(reg).dados
        secoes = {}
        for c in outros.campos_da_ficha(formulario):
            if valor := dados.get(c.chave):
                if c.tipo == "data":
                    valor = date.fromisoformat(valor).strftime("%d/%m/%Y")
                secoes.setdefault(c.grupo or "Dados", []).append((c.titulo, valor, c.tipo == "area"))
        ficha_linhas = list(secoes.items())
        if respostas := dados.get("checklist"):
            total = lambda r: sum(1 for v in respostas.values() if v["r"] == r)
            resumo = f"{total('S')} Sim · {total('N')} Não · {total('NA')} N/A"
            ficha_linhas.append(("Checklists das áreas", [("Respostas", resumo, False)]))
    return render(request, "registros/detalhe.html", {
        "ficha": ficha_linhas,
        "tem_ficha": bool(formulario),
        "causa_raiz_a3": reg.tipo == "A3",
        "registro": reg,
        "rnc": rnc,
        "poucas_ferramentas": reg.tipo == "RNC" and ferramentas < 2,
        "acoes": acoes,
        "responsaveis_do_plano": responsaveis_do_plano,
        "gerar": gerar if has_view_access(request.user, "registros:exportar") else [],
        "pode_editar": has_view_access(request.user, "registros:editar"),
        "pode_importar": has_view_access(request.user, "registros:formularios"),
    })


FICHA_DO_TIPO = {"GESTAO_MUDANCA": "FOR137", "REVISAO_GERENCIAL": "FOR135", "A3": "FOR114", "MOC": "MOC"}


@login_required
def ficha(request, pk):
    if (r := _negado(request, "registros:ficha")):
        return r
    reg = get_object_or_404(R.objects.select_related("unidade"), pk=pk, tipo__in=FICHA_DO_TIPO)
    formulario = FICHA_DO_TIPO[reg.tipo]
    checklist = []
    if formulario in outros.COM_CHECKLIST:
        template = TemplateControle.objects.filter(ativo=True, formulario=formulario).first()
        if template:
            checklist = formularios.perguntas_do_template(template)
    form = FichaForm(request.POST or None, formulario=formulario, ficha=outros.ficha_do(reg), checklist=checklist)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Ficha salva.")
        return redirect("registros:detalhe", pk=pk)
    return render(request, "registros/ficha.html", {
        "registro": reg,
        "form": form,
        "grupos": form.grupos(),
        "sem_template": formulario in outros.COM_CHECKLIST and not checklist,
    })


@login_required
def tratativa(request, pk):
    if (r := _negado(request, "registros:tratativa")):
        return r
    reg = get_object_or_404(R, pk=pk, tipo__in=["RNC", "A3"])
    detalhe_ = getattr(reg, "rnc", None) or DetalheRNC(registro=reg)
    form = TratativaForm(request.POST or None, instance=detalhe_)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Tratativa salva.")
        return redirect("registros:detalhe", pk=pk)
    campos = lambda prefixo: [form[n] for n in form.fields if n.startswith(prefixo)]
    grupo = lambda *nomes: [form[n] for n in nomes if n in form.fields]
    return render(request, "registros/tratativa.html", {
        "registro": reg,
        "form": form,
        "nao_conformidade": grupo("classificacao", "frequencia", "risco", "requisito", "evidencia", "contencao",
                                  "disposicao"),
        "verificacao": grupo("evidencia_implementacao", "avaliacao_regulatoria", "eficacia_criterio", "eficacia",
                             "eficacia_data", "eficacia_responsavel"),
        "pareto": form.linhas_pareto(),
        "ishikawa": campos("ish_"),
        "porques": [campos(f"pq{b}_") for b in range(3)],
        "brainstorming": campos("bs_"),
    })


@login_required
def acao(request, pk, acao_id=None):
    if (r := _negado(request, "registros:acao")):
        return r
    reg = get_object_or_404(R, pk=pk)
    modal = request.headers.get("x-modal") == "1" and acao_id is not None
    alvo = comp = None
    if acao_id:
        par = next(((a, c) for a, c in plano.acoes_do_registro(reg) if a.pk == acao_id), None)
        if par is None:
            raise Http404
        alvo, comp = par
        inicial = plano.valores(alvo, comp)
        inicial.update(numero=comp.numero, prazo=alvo.prazo, prazo_inicial=comp.prazo_inicial or alvo.prazo,
                       quem=comp.quem, responsaveis=list(alvo.responsaveis.all()),
                       sem_colaborador=_externo(alvo, comp))
    else:
        inicial = {"numero": plano.proximo_numero(reg)}
    form = AcaoForm(request.POST or None, initial=inicial, vinculados=alvo.responsaveis.all() if alvo else ())
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)
        pessoas = d.pop("responsaveis")
        d.pop("sem_colaborador")
        for campo in ("prazo", "prazo_inicial"):
            d[campo] = d[campo].isoformat() if d[campo] else ""
        d["numero"] = str(d["numero"])
        quem = d.pop("quem")
        novo_prazo = form.cleaned_data["prazo"]
        alvo, comp = plano.gravar(reg, alvo, comp, d, request.user, {})
        alvo.responsaveis.set(pessoas)
        alvo.prazo = novo_prazo or comp.prazo_inicial
        alvo.save(update_fields=["prazo"])
        comp.quem, comp.prazo_inicial = quem, form.cleaned_data["prazo_inicial"]
        comp.save()
        invalidar_counts(request.user)
        messages.success(request, "Ação salva.")
        return JsonResponse({"ok": True}) if modal else redirect("registros:detalhe", pk=pk)
    contexto = {"registro": reg, "form": form, "nova": acao_id is None, "acao": alvo}
    return render(request, "registros/_acao_editar.html" if modal else "registros/acao.html", contexto)


@login_required
def acao_ver(request, pk, acao_id):
    """Pop-up da ação: mostra, atualiza o andamento e edita."""
    if (r := _negado(request, "registros:acao_ver")):
        return r
    reg = get_object_or_404(R, pk=pk)
    par = next(((a, c) for a, c in plano.acoes_do_registro(reg) if a.pk == acao_id), None)
    if par is None:
        raise Http404
    alvo, comp = par
    pode_editar = has_view_access(request.user, "registros:acao_editar")
    v = plano.valores(alvo, comp)
    atualizacao = AtualizacaoForm(
        request.POST or None, prefix="rapida",
        initial={"status": v["status"], "prazo": alvo.prazo, "eficaz": comp.eficaz})
    if request.method == "POST":
        if not pode_editar:
            return HttpResponse(status=403)
        if atualizacao.is_valid():
            d = atualizacao.cleaned_data
            novos = {"status": d["status"], "eficaz": d["eficaz"], "prazo": d["prazo"].isoformat() if d["prazo"] else ""}
            if texto := d["comentario"].strip():
                autor = getattr(getattr(request.user, "colaborador", None), "nome_completo", "") or request.user.get_username()
                nota = f"{timezone.localdate():%d/%m/%Y} - {autor}: {texto}"
                novos["comentarios"] = f"{comp.comentarios}\n{nota}".strip()
            plano.gravar(reg, alvo, comp, novos, request.user, {})
            invalidar_counts(request.user)
            messages.success(request, "Ação atualizada.")
            return JsonResponse({"ok": True})
    form = None
    if pode_editar:
        inicial = {**v, "numero": comp.numero, "prazo": alvo.prazo, "prazo_inicial": comp.prazo_inicial or alvo.prazo,
                   "quem": comp.quem, "responsaveis": list(alvo.responsaveis.all()),
                   "sem_colaborador": _externo(alvo, comp)}
        form = AcaoForm(initial=inicial, vinculados=alvo.responsaveis.all())
    detalhes = [(plano.ROTULOS[k], v[k]) for k in ("problema", "descricao", "como", "recursos", "comentarios") if v[k]]
    dados = [(plano.ROTULOS[k], v[k]) for k in ("status", "quem", "classificacao", "prioridade", "entrada", "referencia",
                                               "momento", "lab", "kpi", "eficaz") if v[k]]
    data = lambda d: d.strftime("%d/%m/%Y") if d else ""
    dados += [(t, data(d)) for t, d in (("1º prazo", comp.prazo_inicial), ("Prazo atual", alvo.prazo)) if d]
    return render(request, "registros/_acao_modal.html", {
        "registro": reg, "acao": alvo, "numero": comp.numero, "detalhes": detalhes, "dados": dados,
        "responsaveis": alvo.responsaveis.all(), "atualizacao": atualizacao, "form": form,
        "somente_atualizacao": request.method == "POST",
    })


def _externo(acao, comp):
    """A ação está marcada como de um responsável que não é colaborador."""
    return bool(comp.quem) and not acao.responsaveis.all() and NomeResponsavel.objects.filter(
        colaborador=None, chave=importacao.norm(comp.quem)).exists()


@login_required
def responsaveis(request):
    """Liga os nomes escritos no "Quem" ao cadastro de colaboradores."""
    if (r := _negado(request, "registros:vincular")):
        return r
    pessoas = vinculos.pessoas_para_vincular()
    if request.method == "POST":
        if desfazer := request.POST.get("desfazer", ""):
            if vinculo := NomeResponsavel.objects.filter(pk=desfazer if desfazer.isdigit() else 0).first():
                vinculos.desfazer(vinculo, request.user)
                messages.success(request, "Vínculo desfeito.")
            return _voltar_para("registros:vincular", _de_onde_veio(request))
        nomes = acoes = 0
        desconhecidos = []
        for i in request.POST.getlist("linha"):
            chave, nome = request.POST.get(f"chave_{i}", ""), request.POST.get(f"nome_{i}", "")
            texto = request.POST.get(f"pessoa_{i}", "").strip()
            externo = bool(request.POST.get(f"externo_{i}"))
            if not chave or not (texto or externo):
                continue
            if not externo and texto not in pessoas:
                desconhecidos.append(nome)
                continue
            acoes += vinculos.vincular(chave, nome, None if externo else pessoas[texto], request.user)
            nomes += 1
        if nomes:
            invalidar_counts(request.user)
            messages.success(request, f"{nomes} nome(s) vinculado(s); {acoes} ação(ões) atualizada(s).")
        if desconhecidos:
            messages.warning(request, f"Escolha um colaborador da lista para: {', '.join(desconhecidos)}.")
        return _voltar_para("registros:vincular", _de_onde_veio(request))
    pendentes = vinculos.pendentes()
    return render(request, "registros/responsaveis.html", {
        "pendentes": pendentes[:150], "restantes": max(len(pendentes) - 150, 0), "pessoas": pessoas,
        "vinculos": NomeResponsavel.objects.select_related("colaborador"), "origem": _de_onde_veio(request),
    })


@login_required
def colaboradores(request):
    """Métricas das ações por colaborador, com os mesmos filtros de tipo, unidade e ano da lista."""
    if (r := _negado(request, "registros:metricas")):
        return r
    registros = _filtrar({k: request.GET.get(k, "") for k in ("tipo", "unidade", "ano")})
    linhas, sem_vinculo = vinculos.por_colaborador(registros)
    escolhido = request.GET.get("colaborador", "")
    detalhe = pessoa = None
    if escolhido.isdigit():
        detalhe = vinculos.acoes_da_pessoa(registros, int(escolhido))
        pessoa = Colaborador.objects.filter(pk=int(escolhido)).first()
    filtros = request.GET.copy()
    filtros.pop("colaborador", None)
    return render(request, "registros/colaboradores.html", {
        "linhas": linhas, "sem_vinculo": sem_vinculo, "detalhe": detalhe, "pessoa": pessoa,
        "filtros": filtros.urlencode(), "tipos": R.TIPOS,
        "unidades": Unidade.objects.filter(registros_qualidade__isnull=False).distinct(),
        "anos": [d.year for d in R.objects.dates("data_abertura", "year", order="DESC")],
        "pode_vincular": has_view_access(request.user, "registros:vincular"),
    })


@login_required
def gerar_formulario(request, pk, formulario):
    if (r := _negado(request, "registros:gerar")):
        return r
    reg = get_object_or_404(R.objects.select_related("unidade"), pk=pk)
    template = TemplateControle.objects.filter(ativo=True, formulario=formulario).first()
    do_outro_tipo = (formulario == "FOR071" and reg.tipo != "RNC") or (
        formulario in outros.FICHAS and FICHA_DO_TIPO.get(reg.tipo) != formulario)
    if template is None or formulario == "FOR164" or do_outro_tipo:
        messages.error(request, "Não há template para este formulário.")
        return redirect("registros:detalhe", pk=pk)
    try:
        dados = formularios.gerar(template, reg)
    except (ErroPlanilha, importacao.ErroImportacao) as e:
        messages.error(request, f"Não foi possível gerar o formulário: {e}")
        return redirect("registros:detalhe", pk=pk)
    imp_form.marcar_troca(reg, formulario)
    resposta = HttpResponse(dados, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    codigo = "".join(c for c in template.codigo if c.isalnum() or c in ".-_") or formulario
    resposta["Content-Disposition"] = f'attachment; filename="{codigo} - {reg.numero.replace("/", "-")}.xlsx"'
    return resposta


def _de_onde_veio(request):
    """O registro de onde a pessoa abriu a tela (?registro=id), para lembrar qual documento é."""
    valor = request.GET.get("registro", "")
    return R.objects.filter(pk=valor).only("pk", "numero", "descricao").first() if valor.isdigit() else None


def _voltar_para(nome, origem):
    return redirect(reverse(nome) + (f"?registro={origem.pk}" if origem else ""))


@login_required
def importar_formularios(request):
    """Envio de formulários preenchidos (um ou vários) e fila de prévias pendentes."""
    if (r := _negado(request, "registros:formularios")):
        return r
    origem = _de_onde_veio(request)
    pendentes = ImportacaoRegistro.objects.filter(
        situacao=ImportacaoRegistro.PREVIA, enviado_por=request.user).exclude(formulario="FOR164").order_by("id")
    if request.method == "POST":
        acao_ = request.POST.get("acao")
        if acao_ in ("confirmar_simples", "confirmar_mantendo"):
            criterio = imp_form.precisa_revisar if acao_ == "confirmar_simples" else imp_form.decisao_estrutural
            feitas, restam = 0, 0
            for item in pendentes:
                numero = imp_form.numero_sugerido(item.dados)
                previa_ = imp_form.comparar(item.dados, numero)
                if criterio(item.dados, previa_):
                    restam += 1
                    continue
                imp_form.aplicar(item, numero, request.user)
                feitas += 1
            messages.success(request, f"{feitas} arquivo(s) gravado(s); {restam} precisam de revisão.")
            return _voltar_para("registros:formularios", origem)
        if acao_ == "descartar":
            pendentes.delete()
            return _voltar_para("registros:formularios", origem)
        erros, enviados = [], 0
        for arquivo in request.FILES.getlist("arquivo"):
            try:
                imp_form.criar_previa(_ler_envio(arquivo), arquivo.name, request.user)
                enviados += 1
            except importacao.ErroImportacao as e:
                erros.append(f"{arquivo.name}: {e}")
        if request.headers.get("x-envio") == "fila":
            return JsonResponse({"ok": not erros, "erro": "; ".join(erros)})
        for erro in erros:
            messages.error(request, erro)
        if enviados:
            messages.success(request, f"{enviados} arquivo(s) lido(s). Revise abaixo.")
        return _voltar_para("registros:formularios", origem)
    fila = []
    pendentes = list(pendentes)
    contexto = imp_form.carregar_contexto(pendentes)  # registros e ações de todos os arquivos, em poucas consultas
    for item in pendentes:
        numero = imp_form.numero_sugerido(item.dados)
        previa_ = imp_form.comparar(item.dados, numero, contexto)
        fila.append({"item": item, "numero": numero, "previa": previa_,
                     "revisar": imp_form.precisa_revisar(item.dados, previa_)})
    return render(request, "registros/formularios.html", {"fila": fila, "origem": origem})


@login_required
def previa_formulario(request, pk):
    if (r := _negado(request, "registros:formularios")):
        return r
    item = get_object_or_404(
        ImportacaoRegistro.objects.exclude(formulario="FOR164"),
        pk=pk, enviado_por=request.user, situacao=ImportacaoRegistro.PREVIA)
    lido = item.dados
    origem = _de_onde_veio(request)
    numero = (numeracao.normalizar(request.POST.get("numero")) if "numero" in request.POST
              else imp_form.numero_sugerido(lido) or (origem.numero if origem else ""))
    if request.method == "POST" and request.POST.get("acao") == "aplicar":
        if numero != request.POST.get("numero_previsto"):
            messages.warning(request, "O número mudou: confira a prévia antes de confirmar.")
        else:
            try:
                imp_form.aplicar(
                    item, numero, request.user, conflitos=set(request.POST.getlist("conflito")),
                    todos_do_arquivo=bool(request.POST.get("todos")), como_novas=set(request.POST.getlist("como_nova")))
            except importacao.ErroImportacao as e:
                messages.error(request, str(e))
            else:
                messages.success(request, f"{numero} atualizado.")
                return _voltar_para("registros:formularios", origem)
    return render(request, "registros/previa_formulario.html", {
        "importacao": item, "lido": lido, "numero": numero, "origem": origem, "previa": imp_form.comparar(lido, numero),
    })
