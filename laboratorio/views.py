import json
import io
from collections import Counter
from datetime import date, datetime, timedelta, time
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from shared.permissions import nav_permission_required, user_has_nav_perm
from django.views.decorators.http import require_POST
from django.http import HttpResponse
from django.db.models import Count, IntegerField, OuterRef, Prefetch, Q, Max, Subquery
from django.db.models.functions import Coalesce, TruncDate
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.http import JsonResponse
from rh.models import Colaborador
import json
from collections import defaultdict

from .forms import (
    CategoriaLaboratorioForm,
    OcorrenciaAnotacaoForm,
    OcorrenciaEncerramentoForm,
    OcorrenciaLaboratorioForm,
    TratamentoAntiReflexoForm,
    RegraTurnoCoatingForm,
    RegistroCoatingForm,
    NovoLoteCoatingForm,
    TurnoCoatingForm,
    EquipeCoatingForm,
    FluxoProcessoTMSForm,
    EtapaProcessoTMSForm,
)
from django.db.models import Q
from . import coating_cache
from .models import (
    CategoriaLaboratorio, 
    OcorrenciaLaboratorio, 
    OcorrenciaLaboratorioAnotacao,
    TratamentoAntiReflexo,
    RegraTurnoCoating,
    TurnoCoating,
    RegistroCoating,
    CicloManutencaoCoating,
    ManutencaoRealizadaCoating,
    EquipeCoating,
    ItemChecklistCiclo,
    RespostaChecklistManutencao,
    FluxoProcessoTMS,
    EtapaProcessoTMS,
    PlanoHomologacao,
    EtapaHomologacao,
)
from maquinas.models import Maquina
from .coating_horarios import (
    analisar_horarios as analisar_horarios_coating,
    anotar_conflito_horario,
    filtro_conflito_horario,
    mix_servico_mantido,
    parse_hora as parse_hora_coating,
    regra_turno_para,
    validar_horarios_com_conflitos as validar_horarios_coating,
)


def _atualizar_turno_coating(registro):
    """
    Atualiza o turno_coating do registro com base na sua hora_entrada.
    Se não tiver hora_entrada, mantém o turno atual (não faz nada).
    """
    if not registro.hora_entrada:
        return
        
    hora_entrada = registro.hora_entrada
    if isinstance(hora_entrada, str):
        from django.utils.dateparse import parse_datetime
        parsed = parse_datetime(hora_entrada)
        if parsed:
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed)
            hora_entrada = parsed
            registro.hora_entrada = parsed
            
    from datetime import datetime
    if not isinstance(hora_entrada, datetime):
        return
        
    hora_time = timezone.localtime(hora_entrada).time()
    regra_encontrada = regra_turno_para(hora_time, RegraTurnoCoating.objects.filter(ativo=True))

    if regra_encontrada:
        data_escolhida = timezone.localtime(registro.hora_entrada).date()
        turno_diario, created = TurnoCoating.objects.get_or_create(
            data=data_escolhida,
            regra=regra_encontrada
        )
        registro.turno_coating = turno_diario


def _so_conflito_de_horario(anomalias):
    return bool(anomalias) and all(a["codigo"] == "overlap" for a in anomalias)


def _resposta_anomalias_coating(anomalias):
    if _so_conflito_de_horario(anomalias):
        # Pode ser mix de serviço (lote inserido no meio de outro): o usuário confirma e reenvia
        texto = "Conflito de horário com outro lote na mesma máquina:\n" + "\n".join(
            f"• {a['detalhe']}" for a in anomalias
        )
        return JsonResponse(
            {"success": False, "error": texto, "anomalias": anomalias, "requer_confirmacao_mix": True}, status=400
        )
    texto = "Horários inválidos — corrija antes de salvar:\n" + "\n".join(
        f"• {a['titulo']}: {a['detalhe']}" for a in anomalias
    )
    return JsonResponse({"success": False, "error": texto, "anomalias": anomalias}, status=400)


def _mix_servico_liberado(anomalias, confirmou, mantido):
    """Só o conflito de horário pode ser liberado, e só com o mix de serviço confirmado (agora ou antes)."""
    return _so_conflito_de_horario(anomalias) and (confirmou or mantido)


def _registrar_mix_servico(registro, anomalias, confirmou, usuario):
    """Grava o mix de serviço: confirmado agora, mantido (mesmos horários) ou desfeito (sem conflito)."""
    if not anomalias:
        registro.mix_servico = False
        registro.mix_servico_confirmado_por = None
        registro.mix_servico_confirmado_em = None
    elif confirmou:
        registro.mix_servico = True
        registro.mix_servico_confirmado_por = usuario
        registro.mix_servico_confirmado_em = timezone.now()


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_week(value):
    if not value:
        return None
    try:
        iso_year, iso_week = value.split("-W", maxsplit=1)
        return date.fromisocalendar(int(iso_year), int(iso_week), 1)
    except (TypeError, ValueError):
        return None


def _format_week_label(week_start):
    if not week_start:
        return ""
    week_end = week_start + timedelta(days=6)
    iso_year, iso_week, _ = week_start.isocalendar()
    return f"Semana {iso_week:02d}/{iso_year} ({week_start.strftime('%d/%m/%Y')} a {week_end.strftime('%d/%m/%Y')})"


def _is_absenteismo_ocorrencia(ocorrencia):
    categoria_nome = (ocorrencia.categoria.nome if ocorrencia.categoria else "")
    texto = f"{categoria_nome} {ocorrencia.assunto or ''}".lower()
    return "falta de colaborador" in texto or "absenteismo" in texto or "absente\u00edsmo" in texto


def _duracao_em_horas(ocorrencia):
    duracao = ocorrencia.duracao
    if not duracao and ocorrencia.data_abertura and not ocorrencia.data_encerramento:
        duracao = timezone.now() - ocorrencia.data_abertura
    if not duracao:
        return Decimal("0")
    return Decimal(str(duracao.total_seconds())) / Decimal("3600")


def _build_contexto_personalizado(ocorrencia):
    if ocorrencia.colaborador:
        return ocorrencia.colaborador.nome_completo

    if ocorrencia.maquina:
        return str(ocorrencia.maquina)

    return "-"


def _calcular_media_duracao(ocorrencias):
    duracoes = [ocorrencia.duracao for ocorrencia in ocorrencias if ocorrencia.duracao]
    if not duracoes:
        return None

    total = sum(duracoes, timedelta())
    return total / len(duracoes)


def _get_ocorrencia_detail_queryset():
    return OcorrenciaLaboratorio.objects.select_related("categoria", "responsavel", "criado_por").prefetch_related(
        "anotacoes_registradas__usuario"
    )


def _can_user_close_occurrence(user, ocorrencia):
    if not user.is_authenticated:
        return False
    if user_has_nav_perm(user, "core.nav_laboratorio_encerrar_qualquer_ocorrencia"):
        return True
    return ocorrencia.criado_por_id == user.id


def _build_ocorrencia_detail_context(
    request,
    ocorrencia,
    notes_form=None,
    close_form=None,
    open_modal=None,
    close_next=None,
):
    detail_url = reverse("laboratorio:ocorrencia_detail", args=[ocorrencia.pk])
    return {
        "ocorrencia": ocorrencia,
        "current_path": detail_url,
        "can_close_occurrence": _can_user_close_occurrence(request.user, ocorrencia),
        "close_next": close_next or request.GET.get("next") or detail_url,
        "notes_form": notes_form or OcorrenciaAnotacaoForm(),
        "close_form": close_form or OcorrenciaEncerramentoForm(instance=ocorrencia),
        "anotacoes_registradas": list(ocorrencia.anotacoes_registradas.all()),
        "open_modal": open_modal or request.GET.get("modal") or "",
    }


def _build_ocorrencia_form_context(form):
    categorias_sugestoes = CategoriaLaboratorio.objects.order_by("nome")
    maquinas_modal = []
    colaboradores_modal = []
    maquinas_categorias_map = {}
    colaboradores_setores_map = {}

    for maquina in form.fields["maquina"].queryset.select_related("categoria", "setor"):
        categoria_filtro = str(maquina.categoria_id) if maquina.categoria_id else "__none__"
        categoria_nome = maquina.categoria.nome if maquina.categoria_id else "Sem categoria"
        maquinas_categorias_map[categoria_filtro] = categoria_nome
        maquinas_modal.append(
            {
                "id": maquina.pk,
                "nome": maquina.display_name,
                "categoria_filtro": categoria_filtro,
                "categoria_nome": categoria_nome,
                "setor_nome": maquina.setor.nome if maquina.setor_id else "",
            }
        )

    for colaborador in form.fields["colaborador"].queryset.select_related("setor"):
        setor_filtro = str(colaborador.setor_id) if colaborador.setor_id else "__none__"
        setor_nome = colaborador.setor.nome if colaborador.setor_id else "Sem setor"
        colaboradores_setores_map[setor_filtro] = setor_nome
        colaboradores_modal.append(
            {
                "id": colaborador.pk,
                "nome": colaborador.nome_completo,
                "setor_filtro": setor_filtro,
                "setor_nome": setor_nome,
                "matricula": colaborador.matricula,
            }
        )

    maquina_atual = next(
        (
            maquina
            for maquina in maquinas_modal
            if str(maquina["id"]) == str(form["maquina"].value() or "")
        ),
        None,
    )
    colaborador_atual = next(
        (
            colaborador
            for colaborador in colaboradores_modal
            if str(colaborador["id"]) == str(form["colaborador"].value() or "")
        ),
        None,
    )

    maquinas_categorias_modal = [
        {"id": filtro, "nome": nome}
        for filtro, nome in sorted(
            maquinas_categorias_map.items(),
            key=lambda item: (item[1] == "Sem categoria", item[1].lower()),
        )
    ]
    colaboradores_setores_modal = [
        {"id": filtro, "nome": nome}
        for filtro, nome in sorted(
            colaboradores_setores_map.items(),
            key=lambda item: (item[1] == "Sem setor", item[1].lower()),
        )
    ]

    return {
        "categorias_sugestoes": categorias_sugestoes,
        "categorias_json": [
            {
                "id": categoria.id,
                "nome": categoria.nome,
                "impacto": categoria.impacto,
                "exige_colaborador": categoria.exige_colaborador,
                "exige_maquina": categoria.exige_maquina,
            }
            for categoria in categorias_sugestoes
        ],
        "maquinas_modal": maquinas_modal,
        "maquinas_categorias_modal": maquinas_categorias_modal,
        "colaboradores_modal": colaboradores_modal,
        "colaboradores_setores_modal": colaboradores_setores_modal,
        "maquina_resumo": maquina_atual["nome"] if maquina_atual else "Nenhuma máquina selecionada.",
        "maquina_detalhe": (
            "Categoria: "
            + maquina_atual["categoria_nome"]
            + (f" | Setor: {maquina_atual['setor_nome']}" if maquina_atual and maquina_atual["setor_nome"] else "")
        )
        if maquina_atual
        else "Abra o pop-up para filtrar por categoria e escolher a máquina.",
        "colaborador_resumo": colaborador_atual["nome"] if colaborador_atual else "Nenhum colaborador selecionado.",
        "colaborador_detalhe": (
            "Setor: "
            + colaborador_atual["setor_nome"]
            + (f" | Matrícula: {colaborador_atual['matricula']}" if colaborador_atual and colaborador_atual["matricula"] else "")
        )
        if colaborador_atual
        else "Abra o pop-up para filtrar por setor e escolher o colaborador.",
    }


@login_required
def modulo_laboratorio_view(request):
    ocorrencias = list(
        OcorrenciaLaboratorio.objects.select_related("categoria", "responsavel")[:6]
    )
    hoje = timezone.localdate()
    inicio_mes = hoje.replace(day=1)
    ocorrencias_mes = list(
        OcorrenciaLaboratorio.objects.filter(
            data_abertura__date__gte=inicio_mes,
            data_abertura__date__lte=hoje,
        )
    )

    context = {
        "total_ocorrencias": OcorrenciaLaboratorio.objects.count(),
        "ocorrencias_abertas": OcorrenciaLaboratorio.objects.filter(data_encerramento__isnull=True).count(),
        "categorias_ativas": CategoriaLaboratorio.objects.filter(ativo=True).count(),
        "media_mes": OcorrenciaLaboratorio.formatar_duracao(_calcular_media_duracao(ocorrencias_mes)),
        "ocorrencias_recentes": ocorrencias,
    }
    return render(request, "laboratorio/modulo_laboratorio.html", context)


def _filtrar_ocorrencias(request, params=None):
    """Aplica os filtros da listagem (querystring) e devolve (queryset, filtros, semana_inicio)."""
    params = request.GET if params is None else params
    ocorrencias = OcorrenciaLaboratorio.objects.select_related(
        "categoria",
        "responsavel",
        "colaborador",
        "maquina",
    ).defer("colaborador__foto")  # a foto (base64) não é exibida aqui
    filtros = {
        "q": (params.get("q") or "").strip(),
        "categoria": params.get("categoria") or "",
        "responsavel": params.get("responsavel") or "",
        "semana": params.get("semana") or "",
        "impacto": params.get("impacto") or "",
        "status": params.get("status") or "",
        "inicio": params.get("inicio") or "",
        "fim": params.get("fim") or "",
    }

    semana_inicio = _parse_week(filtros["semana"])
    semana_fim = semana_inicio + timedelta(days=6) if semana_inicio else None
    inicio = _parse_date(filtros["inicio"])
    fim = _parse_date(filtros["fim"])

    if filtros["q"]:
        termo = filtros["q"]
        ocorrencias = ocorrencias.filter(
            Q(assunto__icontains=termo)
            | Q(detalhamento__icontains=termo)
            | Q(consequencias__icontains=termo)
        )

    if filtros["categoria"]:
        ocorrencias = ocorrencias.filter(categoria_id=filtros["categoria"])

    if filtros["responsavel"]:
        ocorrencias = ocorrencias.filter(responsavel_id=filtros["responsavel"])

    if filtros["impacto"]:
        ocorrencias = ocorrencias.filter(impacto=filtros["impacto"])

    if filtros["status"] == "abertas":
        ocorrencias = ocorrencias.filter(data_encerramento__isnull=True)
    elif filtros["status"] == "encerradas":
        ocorrencias = ocorrencias.filter(data_encerramento__isnull=False)

    if semana_inicio and semana_fim:
        ocorrencias = ocorrencias.filter(data_abertura__date__lte=semana_fim).filter(
            Q(data_encerramento__isnull=True) | Q(data_encerramento__date__gte=semana_inicio)
        )

    if inicio:
        ocorrencias = ocorrencias.filter(data_abertura__date__gte=inicio)
    if fim:
        ocorrencias = ocorrencias.filter(data_abertura__date__lte=fim)

    return ocorrencias, filtros, semana_inicio


@login_required
def ocorrencias_list(request):
    total_registros = OcorrenciaLaboratorio.objects.count()
    ocorrencias, filtros, semana_inicio = _filtrar_ocorrencias(request)
    total_filtrados = ocorrencias.count()

    from django.contrib.auth import get_user_model
    responsaveis = get_user_model().objects.order_by("first_name", "username")

    context = {
        "ocorrencias": ocorrencias.order_by("-data_abertura"),
        "categorias": CategoriaLaboratorio.objects.order_by("nome"),
        "responsaveis": responsaveis,
        "impacto_choices": CategoriaLaboratorio.IMPACTO_CHOICES,
        "filtros": filtros,
        "semana_filtro_label": _format_week_label(semana_inicio),
        "total_filtrados": total_filtrados,
        "total_registros": total_registros,
    }
    return render(request, "laboratorio/ocorrencias_list.html", context)


@login_required
def ocorrencias_export_xlsx(request):
    """Exporta para Excel as ocorrencias, respeitando os filtros aplicados na listagem."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    # O periodo da exportacao substitui os filtros de data da listagem (inicio/fim/semana).
    params = request.GET.copy()
    for chave in ("inicio", "fim", "semana"):
        params.pop(chave, None)
    ocorrencias, _filtros, _semana = _filtrar_ocorrencias(request, params)

    # Periodo: traz tudo que esteve "ativo" em algum momento dele, ou seja, aberto dentro do periodo,
    # encerrado dentro do periodo ou aberto antes e ainda sem encerramento/encerrado depois.
    periodo_inicio = _parse_date(request.GET.get("periodo_inicio"))
    periodo_fim = _parse_date(request.GET.get("periodo_fim"))
    if periodo_inicio:
        ocorrencias = ocorrencias.filter(
            Q(data_encerramento__isnull=True) | Q(data_encerramento__date__gte=periodo_inicio)
        )
    if periodo_fim:
        ocorrencias = ocorrencias.filter(data_abertura__date__lte=periodo_fim)
    ocorrencias = ocorrencias.order_by("-data_abertura")

    wb = Workbook()
    ws = wb.active
    ws.title = "Ocorrencias"
    cabecalho = [
        "ID", "Categoria", "Assunto", "Detalhamento", "Consequencias", "Impacto", "Status",
        "Responsavel", "Colaborador", "Maquina", "Abertura", "Encerramento", "Duracao",
        "Horas de indisponibilidade", "Perda de producao", "Unidade da perda",
        "Impacto financeiro", "Observacoes do encerramento", "Criado por",
    ]
    ws.append(cabecalho)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3864")
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    def _nome(usuario):
        return (usuario.get_full_name() or usuario.username) if usuario else ""

    def _dt(valor):
        return timezone.localtime(valor).replace(tzinfo=None) if valor else None

    impacto_nome = dict(CategoriaLaboratorio.IMPACTO_CHOICES)
    for o in ocorrencias:
        ws.append([
            o.pk,
            o.categoria.nome if o.categoria else "",
            o.assunto,
            o.detalhamento,
            o.consequencias,
            impacto_nome.get(o.impacto, o.impacto),
            o.status,
            _nome(o.responsavel),
            str(o.colaborador) if o.colaborador else "",
            str(o.maquina) if o.maquina else "",
            _dt(o.data_abertura),
            _dt(o.data_encerramento),
            o.duracao_formatada,
            o.horas_indisponibilidade,
            o.perda_producao,
            o.unidade_perda_producao,
            o.impacto_financeiro,
            o.observacoes_encerramento,
            _nome(o.criado_por),
        ])

    for col in (11, 12):
        for row in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            row[0].number_format = "DD/MM/YYYY HH:MM"
    for row in ws.iter_rows(min_row=2, min_col=17, max_col=17):
        row[0].number_format = '#,##0.00'

    larguras = {1: 8, 2: 24, 3: 30, 4: 50, 5: 40, 6: 10, 7: 12, 8: 28, 9: 28, 10: 18, 11: 18, 12: 18,
                13: 14, 14: 16, 15: 14, 16: 14, 17: 16, 18: 40, 19: 24}
    for idx in range(1, len(cabecalho) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = larguras.get(idx, 16)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    buffer = io.BytesIO()
    wb.save(buffer)
    nome = f"ocorrencias_laboratorio_{timezone.localdate().strftime('%Y%m%d')}.xlsx"
    resp = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{nome}"'
    return resp


@login_required
def ocorrencia_create(request):
    if request.method == "POST":
        form = OcorrenciaLaboratorioForm(request.POST, user=request.user)
        if form.is_valid():
            ocorrencia = form.save(commit=False)
            if not ocorrencia.criado_por_id:
                ocorrencia.criado_por = request.user
            ocorrencia.save()
            messages.success(request, f"Ocorrencia '{ocorrencia.assunto}' registrada com sucesso.")
            return redirect("laboratorio:ocorrencias_list")
    else:
        initial = {}
        maquina_id = (request.GET.get("maquina_id") or "").strip()
        if maquina_id:
            initial["maquina"] = maquina_id
        form = OcorrenciaLaboratorioForm(initial=initial, user=request.user)

    context = {
        "form": form,
        "titulo": "Nova ocorrencia",
        "acao": "Registrar ocorrencia",
        "duracao_atual": "Sera calculada automaticamente ao informar o encerramento.",
    }
    context.update(_build_ocorrencia_form_context(form))
    return render(request, "laboratorio/ocorrencia_form.html", context)


@login_required
def ocorrencia_update(request, pk):
    ocorrencia = get_object_or_404(OcorrenciaLaboratorio, pk=pk)
    if request.method == "POST":
        form = OcorrenciaLaboratorioForm(request.POST, instance=ocorrencia, user=request.user)
        if form.is_valid():
            ocorrencia = form.save()
            messages.success(request, f"Ocorrencia '{ocorrencia.assunto}' atualizada com sucesso.")
            return redirect("laboratorio:ocorrencias_list")
    else:
        form = OcorrenciaLaboratorioForm(instance=ocorrencia, user=request.user)

    context = {
        "form": form,
        "titulo": "Atualizar ocorrencia",
        "acao": "Salvar alteracoes",
        "duracao_atual": ocorrencia.duracao_formatada,
        "ocorrencia": ocorrencia,
    }
    context.update(_build_ocorrencia_form_context(form))
    return render(request, "laboratorio/ocorrencia_form.html", context)


@login_required
def ocorrencia_detail(request, pk):
    ocorrencia = get_object_or_404(
        _get_ocorrencia_detail_queryset(),
        pk=pk,
    )
    return render(request, "laboratorio/ocorrencia_detail.html", _build_ocorrencia_detail_context(request, ocorrencia))


@login_required
def ocorrencia_notes(request, pk):
    ocorrencia = get_object_or_404(
        _get_ocorrencia_detail_queryset(),
        pk=pk,
    )
    detail_url = reverse("laboratorio:ocorrencia_detail", args=[ocorrencia.pk])
    if request.method != "POST":
        return redirect(detail_url)

    form = OcorrenciaAnotacaoForm(request.POST)
    if form.is_valid():
        anotacao = form.save(commit=False)
        anotacao.ocorrencia = ocorrencia
        anotacao.usuario = request.user
        anotacao.save()
        messages.success(request, f"Nova anotacao registrada para a ocorrencia '{ocorrencia.assunto}'.")
        return redirect(detail_url)

    context = _build_ocorrencia_detail_context(
        request,
        ocorrencia,
        notes_form=form,
        open_modal="anotacoes",
    )
    return render(request, "laboratorio/ocorrencia_detail.html", context)


@login_required
def ocorrencia_close(request, pk):
    ocorrencia = get_object_or_404(
        _get_ocorrencia_detail_queryset(),
        pk=pk,
    )
    detail_url = reverse("laboratorio:ocorrencia_detail", args=[ocorrencia.pk])
    if request.method != "POST":
        return redirect(detail_url)

    if not _can_user_close_occurrence(request.user, ocorrencia):
        messages.error(
            request,
            "Apenas quem criou a ocorrencia ou um usuario staff/superuser pode encerra-la.",
        )
        return redirect(detail_url)

    close_next = request.POST.get("next") or detail_url
    ja_estava_encerrada = bool(ocorrencia.data_encerramento)
    form = OcorrenciaEncerramentoForm(request.POST, instance=ocorrencia)
    if form.is_valid():
        ocorrencia = form.save()
        if ja_estava_encerrada:
            messages.success(
                request,
                f"Dados de encerramento da ocorrencia '{ocorrencia.assunto}' atualizados com sucesso.",
            )
        else:
            messages.success(request, f"Ocorrencia '{ocorrencia.assunto}' encerrada com sucesso.")
        return redirect(close_next)

    context = _build_ocorrencia_detail_context(
        request,
        ocorrencia,
        close_form=form,
        open_modal="encerramento",
        close_next=close_next,
    )
    return render(request, "laboratorio/ocorrencia_detail.html", context)


@login_required
def ocorrencia_delete(request, pk):
    ocorrencia = get_object_or_404(OcorrenciaLaboratorio, pk=pk)
    if request.method != "POST":
        return redirect("laboratorio:ocorrencia_detail", pk=ocorrencia.pk)

    assunto = ocorrencia.assunto
    ocorrencia.delete()
    messages.success(request, f"Ocorrencia '{assunto}' excluida com sucesso.")
    return redirect("laboratorio:ocorrencias_list")


@login_required
def categorias_list(request):
    categorias = CategoriaLaboratorio.objects.annotate(total_ocorrencias=Count("ocorrencias")).order_by("nome")
    return render(
        request,
        "laboratorio/categorias_list.html",
        {"categorias": categorias},
    )


@login_required
def categoria_create(request):
    if request.method == "POST":
        form = CategoriaLaboratorioForm(request.POST)
        if form.is_valid():
            categoria = form.save()
            messages.success(request, f"Categoria '{categoria.nome}' criada com sucesso.")
            return redirect("laboratorio:categorias_list")
    else:
        form = CategoriaLaboratorioForm()

    return render(
        request,
        "laboratorio/categoria_form.html",
        {"form": form, "titulo": "Nova categoria", "acao": "Salvar categoria"},
    )


@login_required
def categoria_update(request, pk):
    categoria = get_object_or_404(CategoriaLaboratorio, pk=pk)
    if request.method == "POST":
        form = CategoriaLaboratorioForm(request.POST, instance=categoria)
        if form.is_valid():
            categoria = form.save()
            messages.success(request, f"Categoria '{categoria.nome}' atualizada com sucesso.")
            return redirect("laboratorio:categorias_list")
    else:
        form = CategoriaLaboratorioForm(instance=categoria)

    return render(
        request,
        "laboratorio/categoria_form.html",
        {"form": form, "titulo": "Editar categoria", "acao": "Salvar alteracoes", "categoria": categoria},
    )


@login_required
def _build_dashboard_context(request):
    hoje = timezone.localdate()
    inicio_padrao = hoje.replace(day=1)

    semana = request.GET.get("semana") or ""
    inicio_param = request.GET.get("inicio") or ""
    fim_param = request.GET.get("fim") or ""

    semana_inicio = _parse_week(semana)
    semana_fim = semana_inicio + timedelta(days=6) if semana_inicio else None

    if semana_inicio and semana_fim:
        inicio_str = semana_inicio.strftime("%Y-%m-%d")
        fim_str = semana_fim.strftime("%Y-%m-%d")
    else:
        inicio_str = inicio_param or inicio_padrao.strftime("%Y-%m-%d")
        fim_str = fim_param or hoje.strftime("%Y-%m-%d")

    impacto = request.GET.get("impacto") or ""

    inicio = _parse_date(inicio_str)
    fim = _parse_date(fim_str)

    ocorrencias = OcorrenciaLaboratorio.objects.select_related(
        "categoria",
        "responsavel",
        "colaborador",
        "maquina",
    )

    if semana_inicio and semana_fim:
        ocorrencias = ocorrencias.filter(data_abertura__date__lte=semana_fim).filter(
            Q(data_encerramento__isnull=True) | Q(data_encerramento__date__gte=semana_inicio)
        )
    else:
        if inicio:
            ocorrencias = ocorrencias.filter(data_abertura__date__gte=inicio)
        if fim:
            ocorrencias = ocorrencias.filter(data_abertura__date__lte=fim)

    if impacto:
        ocorrencias = ocorrencias.filter(impacto=impacto)

    ocorrencias_lista = list(ocorrencias.order_by("-data_abertura"))
    total = len(ocorrencias_lista)
    abertas = sum(1 for ocorrencia in ocorrencias_lista if not ocorrencia.data_encerramento)
    encerradas = total - abertas
    media_duracao = _calcular_media_duracao(ocorrencias_lista)
    taxa_encerramento = (encerradas / total * 100) if total else 0
    total_absenteismo_horas = sum(
        (_duracao_em_horas(ocorrencia) for ocorrencia in ocorrencias_lista if _is_absenteismo_ocorrencia(ocorrencia)),
        Decimal("0"),
    )



    # Calcular totais por categoria, incluindo horas (em horas e minutos)
    categoria_horas = {}
    categoria_counter = Counter()
    sem_categoria_total = 0
    sem_categoria_horas = 0
    for ocorrencia in ocorrencias_lista:
        nome = ocorrencia.categoria.nome if ocorrencia.categoria else "Sem categoria definida"
        horas = float(_duracao_em_horas(ocorrencia))
        if ocorrencia.categoria:
            categoria_counter[nome] += 1
            categoria_horas[nome] = categoria_horas.get(nome, 0) + horas
        else:
            sem_categoria_total += 1
            sem_categoria_horas += horas
    if sem_categoria_total:
        categoria_counter["Sem categoria definida"] = sem_categoria_total
        categoria_horas["Sem categoria definida"] = sem_categoria_horas

    def formatar_horas_minutos(valor_horas):
        total_min = int(round(valor_horas * 60))
        horas = total_min // 60
        minutos = total_min % 60
        if horas:
            return f"{horas}h {minutos}min"
        return f"{minutos}min"

    por_categoria = [
        {"nome": nome, "total": total_categoria, "horas": categoria_horas.get(nome, 0), "horas_formatada": formatar_horas_minutos(categoria_horas.get(nome, 0))}
        for nome, total_categoria in categoria_counter.most_common(10)
    ]

    # Remover cálculo e uso de por_assunto
    por_assunto = []

    perdas_por_unidade_map = {}
    for ocorrencia in ocorrencias_lista:
        if not ocorrencia.perda_producao:
            continue
        unidade = ocorrencia.unidade_perda_producao or "Sem unidade definida"
        perdas_por_unidade_map[unidade] = perdas_por_unidade_map.get(unidade, Decimal("0")) + ocorrencia.perda_producao

    perdas_por_unidade = [
        {"unidade": unidade, "total": total_perdido}
        for unidade, total_perdido in sorted(
            perdas_por_unidade_map.items(),
            key=lambda item: item[1],
            reverse=True,
        )
    ]

    resumo_executivo = []
    if total:
        resumo_executivo.append(
            f"{total} ocorrencias registradas no periodo, com taxa de encerramento de {taxa_encerramento:.1f}% e {abertas} ainda em aberto."
        )
        if por_categoria:
            resumo_executivo.append(
                f"A categoria mais recorrente foi {por_categoria[0]['nome']} ({por_categoria[0]['total']} registros)."
            )
        if por_assunto:
            resumo_executivo.append(
                f"O assunto mais recorrente foi {por_assunto[0]['nome']} ({por_assunto[0]['total']} registros)."
            )
    else:
        resumo_executivo.append("Nao ha ocorrencias no periodo selecionado para compor o relatorio gerencial.")

    por_periodo_qs = (
        ocorrencias.annotate(periodo=TruncDate("data_abertura"))
        .values("periodo")
        .annotate(total=Count("id"))
        .order_by("periodo")
    )
    por_periodo = [
        {"periodo": item["periodo"].strftime("%d/%m/%Y"), "total": item["total"]}
        for item in por_periodo_qs
        if item["periodo"]
    ]

    ocorrencias_recentes = ocorrencias_lista[:20]
    ocorrencias_recentes_por_categoria = []
    grupos_recentes = {}

    for ocorrencia in ocorrencias_recentes:
        categoria_nome = ocorrencia.categoria.nome if ocorrencia.categoria else "Sem categoria definida"
        if categoria_nome not in grupos_recentes:
            grupos_recentes[categoria_nome] = {
                "categoria": categoria_nome,
                "ocorrencias": [],
                "total_horas": 0.0,
            }
            ocorrencias_recentes_por_categoria.append(grupos_recentes[categoria_nome])

        grupos_recentes[categoria_nome]["ocorrencias"].append(
            {
                "obj": ocorrencia,
                "contexto_personalizado": _build_contexto_personalizado(ocorrencia),
            }
        )
        grupos_recentes[categoria_nome]["total_horas"] += float(_duracao_em_horas(ocorrencia))

    for grupo in ocorrencias_recentes_por_categoria:
        grupo["total"] = len(grupo["ocorrencias"])
        grupo["total_horas_formatada"] = formatar_horas_minutos(grupo["total_horas"])

    context = {
        "inicio": inicio_str,
        "fim": fim_str,
        "semana": semana,
        "semana_filtro_label": _format_week_label(semana_inicio),
        "impacto": impacto,
        "impacto_choices": CategoriaLaboratorio.IMPACTO_CHOICES,
        "total": total,
        "abertas": abertas,
        "encerradas": encerradas,
        "taxa_encerramento": taxa_encerramento,
        "media_duracao": OcorrenciaLaboratorio.formatar_duracao(media_duracao),
        "total_absenteismo_horas": total_absenteismo_horas,
        "perdas_por_unidade": perdas_por_unidade,
        "por_categoria": por_categoria,
        "por_assunto": por_assunto,  # Mantido vazio para compatibilidade do template
        "por_periodo": por_periodo,
        "resumo_executivo": resumo_executivo,
        "ocorrencias_recentes_por_categoria": ocorrencias_recentes_por_categoria,
        "chart_periodo_labels": json.dumps([item["periodo"] for item in por_periodo]),
        "chart_periodo_values": json.dumps([item["total"] for item in por_periodo]),
    }
    return context


@login_required
def dashboard_laboratorio(request):
    context = _build_dashboard_context(request)
    return render(request, "laboratorio/dashboard_laboratorio.html", context)


@login_required
def dashboard_laboratorio_pdf(request):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    context = _build_dashboard_context(request)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
        title="Dashboard gerencial do laboratorio",
    )

    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    subtitle_style = styles["Heading3"]
    label_style = ParagraphStyle(
        "LabelStyle",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#4B5563"),
    )
    small_style = ParagraphStyle(
        "SmallStyle",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
    )

    periodo_exibicao = f"{context['inicio']} a {context['fim']}"
    if context.get("semana_filtro_label"):
        periodo_exibicao = context["semana_filtro_label"]

    impacto_filtro = "Todos"
    if context.get("impacto"):
        impacto_filtro = dict(CategoriaLaboratorio.IMPACTO_CHOICES).get(context["impacto"], context["impacto"])

    story = [
        Paragraph("Relatorio Gerencial - Dashboard Laboratorio", title_style),
        Paragraph(
            f"Gerado em: {timezone.localtime().strftime('%d/%m/%Y %H:%M')} | Periodo: {periodo_exibicao} | Impacto: {impacto_filtro}",
            label_style,
        ),
        Spacer(1, 10),
        Paragraph("Indicadores principais", subtitle_style),
        Spacer(1, 6),
    ]

    indicadores_data = [
        ["Total", "Abertas", "Encerradas", "Taxa encerramento", "Duracao media", "Absenteismo (h)"],
        [
            str(context["total"]),
            str(context["abertas"]),
            str(context["encerradas"]),
            f"{context['taxa_encerramento']:.1f}%",
            context["media_duracao"],
            f"{context['total_absenteismo_horas']:.2f}",
        ],
    ]
    indicadores_table = Table(indicadores_data, colWidths=[95, 95, 95, 130, 130, 130])
    indicadores_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5E7EB")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111827")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D1D5DB")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                ("TOPPADDING", (0, 0), (-1, 0), 8),
            ]
        )
    )
    story.append(indicadores_table)
    story.append(Spacer(1, 12))

    story.append(Paragraph("Resumo executivo", subtitle_style))
    for linha in context["resumo_executivo"]:
        story.append(Paragraph(f"- {linha}", small_style))
    story.append(Spacer(1, 10))

    story.append(Paragraph("Categorias mais recorrentes", subtitle_style))
    categorias_data = [["Categoria", "Total"]]
    categorias_data.extend([[item["nome"], str(item["total"])] for item in context["por_categoria"]])
    if len(categorias_data) == 1:
        categorias_data.append(["Sem dados", "0"])
    categorias_table = Table(categorias_data, colWidths=[560, 120])
    categorias_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
                ("ALIGN", (1, 1), (1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(categorias_table)
    story.append(Spacer(1, 12))

    story.append(Paragraph("Ocorrencias recentes por categoria", subtitle_style))
    if not context["ocorrencias_recentes_por_categoria"]:
        story.append(Paragraph("Sem ocorrencias para o recorte selecionado.", label_style))
    else:
        for grupo in context["ocorrencias_recentes_por_categoria"]:
            story.append(Spacer(1, 4))
            story.append(Paragraph(f"Categoria: {grupo['categoria']} ({grupo['total']} registros)", label_style))

            ocorrencias_data = [["Informacao", "Detalhamento", "Abertura", "Duracao", "Impacto"]]
            for item in grupo["ocorrencias"]:
                ocorrencia = item["obj"]
                ocorrencias_data.append(
                    [
                        Paragraph(item["contexto_personalizado"], small_style),
                        Paragraph((ocorrencia.detalhamento or "-")[:220], small_style),
                        ocorrencia.data_abertura.strftime("%d/%m/%Y %H:%M"),
                        ocorrencia.duracao_formatada,
                        ocorrencia.get_impacto_display(),
                    ]
                )

            ocorrencias_table = Table(ocorrencias_data, colWidths=[160, 330, 90, 70, 70])
            ocorrencias_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F9FAFB")),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E5E7EB")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(ocorrencias_table)

    doc.build(story)
    buffer.seek(0)

    response = HttpResponse(buffer, content_type="application/pdf")
    data_arquivo = timezone.localdate().strftime("%Y%m%d")
    response["Content-Disposition"] = (
        f'attachment; filename="dashboard_laboratorio_{data_arquivo}.pdf"'
    )
    return response


@login_required
def tratamento_list(request):
    tratamentos = TratamentoAntiReflexo.objects.all()
    return render(
        request,
        "laboratorio/tratamento_list.html",
        {"tratamentos": tratamentos},
    )


@login_required
def tratamento_create(request):
    if request.method == "POST":
        form = TratamentoAntiReflexoForm(request.POST)
        if form.is_valid():
            tratamento = form.save()
            messages.success(request, f"Tratamento '{tratamento.nome}' criado com sucesso.")
            return redirect("laboratorio:tratamento_list")
    else:
        form = TratamentoAntiReflexoForm()

    return render(
        request,
        "laboratorio/tratamento_form.html",
        {"form": form, "titulo": "Novo Tratamento Antirreflexo", "acao": "Salvar tratamento"},
    )


@login_required
def tratamento_update(request, pk):
    tratamento = get_object_or_404(TratamentoAntiReflexo, pk=pk)
    if request.method == "POST":
        form = TratamentoAntiReflexoForm(request.POST, instance=tratamento)
        if form.is_valid():
            tratamento = form.save()
            messages.success(request, f"Tratamento '{tratamento.nome}' atualizado com sucesso.")
            return redirect("laboratorio:tratamento_list")
    else:
        form = TratamentoAntiReflexoForm(instance=tratamento)

    return render(
        request,
        "laboratorio/tratamento_form.html",
        {"form": form, "titulo": "Editar Tratamento Antirreflexo", "acao": "Salvar alterações", "tratamento": tratamento},
    )


# Colunas ordenáveis do Painel de Coating (chave do ?ordem= -> campo do queryset)
ORDENACAO_PAINEL_COATING = {
    'data': 'turno_coating__data',
    'turno': 'turno_coating__regra__nome',
    'lote': 'lote',
    'lado': 'lado',
    'tratamento': 'tratamento__nome',
    'entrada': 'hora_entrada',
    'saida': 'hora_saida',
    'rodando': 'tempo_rodando_ordem',
    'preparacao': 'preparacao__nome_completo',
    'montagem': 'montagem__nome_completo',
}
ORDENACAO_PADRAO_COATING = ('lote', 'desc')


def _links_ordenacao_coating(request, ordem, direcao):
    """Monta, para cada coluna ordenável, a URL do próximo estado do clique.

    Ciclo: crescente -> decrescente -> padrão (lote decrescente). Os demais
    filtros da URL são preservados e a página volta para 1.
    """
    from urllib.parse import urlencode

    params = request.GET.copy()
    for chave in ('ordem', 'dir', 'page'):
        params.pop(chave, None)

    links = {}
    for coluna in ORDENACAO_PAINEL_COATING:
        ativa = coluna == ordem
        if not ativa or (coluna, direcao) == ORDENACAO_PADRAO_COATING:
            proximo = (coluna, 'asc')
        elif direcao == 'asc':
            proximo = (coluna, 'desc')
        else:
            proximo = ORDENACAO_PADRAO_COATING

        query = params.copy()
        if proximo != ORDENACAO_PADRAO_COATING:
            query['ordem'], query['dir'] = proximo
        links[coluna] = {
            'url': '?' + query.urlencode(),
            'ativa': ativa,
            'direcao': direcao if ativa else '',
        }

    # Sufixo para manter a ordenação em paginação/abas/busca
    sufixo = ''
    if (ordem, direcao) != ORDENACAO_PADRAO_COATING:
        sufixo = '&' + urlencode({'ordem': ordem, 'dir': direcao})
    return links, sufixo


def _simular_historico_coating(maquina, ciclos):
    """Percorre TODO o histórico de lotes e manutenções de uma máquina para calcular contadores e
    status dos ciclos de manutenção. É a parte cara da tela de coating (centenas de linhas por máquina);
    o resultado só contém tipos simples e é guardado em cache por pouco tempo (ver coating_cache)."""
    # Busca todo o historico de lotes da maquina para simular os contadores
    lotes_historico = list(RegistroCoating.objects.filter(maquina=maquina).order_by('turno_coating__data', 'lote', 'id').values('id', 'lote', 'turno_coating__data', 'tratamento_id'))
    
    # Só os ciclos ativos entram na simulação: manutenções de ciclos inativos/removidos não afetam nenhum status
    # e eram lidas, com as colunas do ciclo em join, a cada recálculo do histórico (milhares de linhas por máquina).
    ciclos_por_id = {c.id: c for c in ciclos}
    # Contagem de itens vem dos ciclos já carregados (no painel o checklist vem em prefetch); só o total de itens
    # feitos precisa de subconsulta (dois Count() sobre relações 1-N no mesmo JOIN multiplicariam as linhas).
    itens_por_ciclo = {c.id: len(c.itens_checklist.all()) for c in ciclos}
    respostas_feitas = (
        RespostaChecklistManutencao.objects.filter(manutencao=OuterRef('pk'), feito=True).order_by()
        .values('manutencao').annotate(n=Count('id')).values('n')
    )
    manutencoes = list(ManutencaoRealizadaCoating.objects.filter(
        registro__maquina=maquina, ciclo_id__in=list(ciclos_por_id),
    ).annotate(
        itens_feitos=Coalesce(Subquery(respostas_feitas, output_field=IntegerField()), 0),
    ).values('registro_id', 'ciclo_id', 'itens_feitos', 'valor_aferido'))

    manut_map = {}
    for m in manutencoes:
        ciclo_m = ciclos_por_id[m['ciclo_id']]
        total_itens = itens_por_ciclo[m['ciclo_id']]
        if ciclo_m.tipo == 'VERIFICACAO':
            valor = m['valor_aferido']
            vmin = ciclo_m.valor_minimo
            vmax = ciclo_m.valor_maximo
            status_m = 'OK'
            if valor is not None:
                if vmin is not None and valor < vmin:
                    status_m = 'FORA_LIMITE'
                if vmax is not None and valor > vmax:
                    status_m = 'FORA_LIMITE'
            else:
                # Se não informaram o valor, mas deveriam
                if vmin is not None or vmax is not None:
                    status_m = 'NOK'
        else:
            status_m = 'PARCIAL' if total_itens > 0 and m['itens_feitos'] < total_itens else 'OK'
        
        manut_map.setdefault(m['registro_id'], []).append((m['ciclo_id'], status_m))
        
    # Agrupa registros (CC/CX) do mesmo lote. Um lote que atravessa a virada
    # de dia (turno 2 -> turno 3) tem registros em datas de turno diferentes;
    # nesse caso deve continuar contando como UM único lote.
    lotes_agrupados = {}
    ultimo_key = None
    for reg_dict in lotes_historico:
        data_reg = reg_dict['turno_coating__data']
        lote_key = (data_reg, reg_dict['lote'])
        if (ultimo_key is not None and ultimo_key[1] == reg_dict['lote']
                and data_reg is not None and ultimo_key[0] is not None
                and 0 <= (data_reg - ultimo_key[0]).days <= 1):
            lote_key = ultimo_key
        grupo = lotes_agrupados.setdefault(lote_key, {'rids': [], 'tratamentos': set()})
        grupo['rids'].append(reg_dict['id'])
        if reg_dict['tratamento_id']:
            grupo['tratamentos'].add(reg_dict['tratamento_id'])
        ultimo_key = lote_key
        
    counters = {c.id: 0 for c in ciclos}
    never_done = {c.id: True for c in ciclos}
    last_period = {c.id: None for c in ciclos}
    last_maint_date = {c.id: None for c in ciclos}
    registro_status = {}
    
    # Pre-fetch tratamentos_especificos for cycles
    ciclos_tratamentos_map = {c.id: {t.id for t in c.tratamentos_especificos.all()} for c in ciclos}
    
    first_lote_date = lotes_historico[0]['turno_coating__data'] if lotes_historico else None

    for lote_key, lote_data in lotes_agrupados.items():
        data_lote = lote_key[0]
        rids = lote_data['rids']
        tratamentos_lote = lote_data['tratamentos']
        
        for cid, c_trats in ciclos_tratamentos_map.items():
            if not c_trats or c_trats.intersection(tratamentos_lote):
                counters[cid] += 1
            
        m_cids_lote = {}
        for rid in rids:
            for cid, m_status in manut_map.get(rid, []):
                m_cids_lote[cid] = m_status
            
        ciclos_status_lote = {}
        for c in ciclos:
            # Determinar período atual baseado na data do lote
            if c.criterio == 'DIARIO':
                curr_period = f"{data_lote.year}-{data_lote.month:02d}-{data_lote.day:02d}"
            elif c.criterio == 'SEMANAL':
                curr_period = f"{data_lote.isocalendar()[0]}-W{data_lote.isocalendar()[1]}"
            elif c.criterio == 'QUINZENAL':
                curr_period = f"{data_lote.year}-{data_lote.month:02d}-Q{1 if data_lote.day <= 15 else 2}"
            elif c.criterio == 'MENSAL':
                curr_period = f"{data_lote.year}-{data_lote.month:02d}"
            else:
                curr_period = None

            estourou = False
            if c.id in m_cids_lote:
                status = m_cids_lote[c.id] # OK or PARCIAL
                counters[c.id] = 0
                never_done[c.id] = False
                last_period[c.id] = curr_period
                last_maint_date[c.id] = data_lote
                lotes_passados_val = 0
            else:
                if c.criterio == 'LOTES':
                    lotes_passados_val = counters[c.id]
                    if counters[c.id] >= c.limite_lotes:
                        status = 'PENDENTE'
                        estourou = True
                    else:
                        status = 'S_FAROL'
                elif c.criterio == 'DIAS':
                    if last_maint_date[c.id] is not None:
                        dias_passados = (data_lote - last_maint_date[c.id]).days
                    elif first_lote_date is not None:
                        dias_passados = (data_lote - first_lote_date).days
                    else:
                        dias_passados = 0
                    lotes_passados_val = dias_passados
                    if dias_passados >= c.limite_lotes:
                        status = 'PENDENTE'
                        estourou = True
                    else:
                        status = 'S_FAROL'
                elif c.criterio == 'LIVRE':
                    status = 'S_FAROL'
                    lotes_passados_val = 0
                else: # Criterio Calendário
                    lotes_passados_val = 0
                    if last_period[c.id] == curr_period:
                        status = 'S_FAROL'
                    else:
                        status = 'PENDENTE'
                        estourou = True
                        
            ciclos_status_lote[c.id] = {
                'status': status,
                'estourou': estourou,
                'lotes_passados': lotes_passados_val
            }
            
        for rid in rids:
            registro_status[rid] = ciclos_status_lote

    return {
        'registro_status': registro_status,
        'counters': counters,
        'never_done': never_done,
        'last_period': last_period,
        'last_maint_date': last_maint_date,
        'first_lote_date': first_lote_date,
        'ultimo_lote': lotes_historico[-1]['lote'] if lotes_historico else None,
        'ultima_data': lotes_historico[-1]['turno_coating__data'] if lotes_historico else None,
    }


@login_required
def coating_painel(request):
    from django.core.paginator import Paginator
    
    # Process form submission
    if request.method == "POST":
        if "btn_salvar_registro" in request.POST:
            registro_form = NovoLoteCoatingForm(request.POST)
            if registro_form.is_valid():
                cleaned_data = registro_form.cleaned_data
                
                # Descobrir a regra de turno baseado na hora_entrada
                hora_entrada = cleaned_data['hora_entrada']
                hora_time = timezone.localtime(hora_entrada).time() if hora_entrada else None
                regras = RegraTurnoCoating.objects.filter(ativo=True)
                
                regra_encontrada = None
                if hora_time:
                    for regra in regras:
                        # Lógica simples de verificação se a hora está entre inicio e fim
                        # Pode precisar de ajustes se o turno virar a meia noite
                        if regra.hora_inicio <= regra.hora_fim:
                            if regra.hora_inicio <= hora_time <= regra.hora_fim:
                                regra_encontrada = regra
                                break
                        else:
                            # Turno vira a meia noite (ex: 22:00 as 06:00)
                            if hora_time >= regra.hora_inicio or hora_time <= regra.hora_fim:
                                regra_encontrada = regra
                                break
                            
                if regra_encontrada:
                    data_escolhida = hora_entrada.date() if hora_entrada else timezone.localdate()
                    # Pega ou cria o Turno Diário para a data e regra
                    turno_diario, created = TurnoCoating.objects.get_or_create(
                        data=data_escolhida,
                        regra=regra_encontrada
                    )
                    
                    lado_alvo = cleaned_data.get('lado_entrada', 'CC')
                    
                    # Verifica se o lote já existe para a máquina e turno
                    lote_existente = RegistroCoating.objects.filter(
                        turno_coating=turno_diario,
                        maquina=cleaned_data['maquina'],
                        lote=cleaned_data['lote']
                    ).exists()
                    
                    if lote_existente:
                        messages.error(request, f"O lote {cleaned_data['lote']} já está registrado para esta máquina no {turno_diario}.")
                        return redirect("laboratorio:coating_painel")
                    
                    # Salva CC e CX casados
                    RegistroCoating.objects.create(
                        turno_coating=turno_diario,
                        maquina=cleaned_data['maquina'],
                        lote=cleaned_data['lote'],
                        tratamento=cleaned_data['tratamento'],
                        hora_entrada=hora_entrada if lado_alvo == 'CC' else None,
                        lado='CC'
                    )
                    RegistroCoating.objects.create(
                        turno_coating=turno_diario,
                        maquina=cleaned_data['maquina'],
                        lote=cleaned_data['lote'],
                        tratamento=cleaned_data['tratamento'],
                        hora_entrada=hora_entrada if lado_alvo == 'CX' else None,
                        lado='CX'
                    )
                    
                    messages.success(request, "Lote adicionado com sucesso para CC e CX. Turno detectado automaticamente.")
                    return redirect("laboratorio:coating_painel")
                else:
                    messages.error(request, "Nenhum turno ativo encontrado para o horário de entrada informado.")
            else:
                messages.error(request, "Erro ao adicionar registro. Verifique os dados inseridos.")
    
    # Initialize form for GET
    registro_form = NovoLoteCoatingForm()
    
    # Modo Auditoria e Busca por Lote
    audit_mode = request.GET.get('audit') == 'true'
    anomaly_filter = request.GET.get('anomaly', '')
    lote_search = request.GET.get('lote_search', '').strip()
    date_search = request.GET.get('date_search', '').strip()
    active_tab = request.GET.get('tab', '').strip()
    
    base_qs = RegistroCoating.objects.all().select_related(
        'turno_coating', 'turno_coating__regra', 'maquina', 'tratamento', 'preparacao', 'montagem'
    )
    
    if lote_search:
        base_qs = base_qs.filter(lote__icontains=lote_search)
        
    if date_search:
        try:
            filter_date = datetime.strptime(date_search, '%Y-%m-%d').date()
            base_qs = base_qs.filter(turno_coating__data=filter_date)
        except ValueError:
            pass

    # Filtros avançados (pop-up): competência (AAAA-MM), turno, tratamento, preparação e montagem
    filtros = {
        chave: request.GET.get(chave, '').strip()
        for chave in ('competencia', 'turno', 'tratamento', 'preparacao', 'montagem')
    }
    if filtros['competencia']:
        try:
            ano_c, mes_c = (int(p) for p in filtros['competencia'].split('-'))
            base_qs = base_qs.filter(turno_coating__data__year=ano_c, turno_coating__data__month=mes_c)
        except ValueError:
            filtros['competencia'] = ''
    if filtros['turno'].isdigit():
        base_qs = base_qs.filter(turno_coating__regra_id=int(filtros['turno']))
    else:
        filtros['turno'] = ''
    for chave, campo in (('tratamento', 'tratamento_id'), ('preparacao', 'preparacao_id'), ('montagem', 'montagem_id')):
        if filtros[chave].isdigit():
            base_qs = base_qs.filter(**{campo: int(filtros[chave])})
        else:
            filtros[chave] = ''
    filtros_ativos = sum(1 for v in filtros.values() if v)
    qs_filtros = ''.join(f'&{k}={v}' for k, v in filtros.items() if v)

    if audit_mode:
        from django.db.models import F, ExpressionWrapper, DurationField

        if anomaly_filter == 'over_24h':
            base_qs = base_qs.annotate(
                duracao=ExpressionWrapper(F('hora_saida') - F('hora_entrada'), output_field=DurationField())
            ).filter(duracao__gt=timedelta(hours=24))
        elif anomaly_filter == 'negative':
            base_qs = base_qs.filter(hora_saida__lte=F('hora_entrada'))
        elif anomaly_filter == 'missing':
            base_qs = base_qs.filter(Q(hora_entrada__isnull=True, hora_saida__isnull=False) | Q(hora_entrada__isnull=False, hora_saida__isnull=True))
        elif anomaly_filter == 'overlap':
            base_qs = anotar_conflito_horario(base_qs).filter(filtro_conflito_horario())
        else:
            base_qs = anotar_conflito_horario(base_qs.annotate(
                duracao=ExpressionWrapper(F('hora_saida') - F('hora_entrada'), output_field=DurationField())
            )).filter(
                Q(duracao__gt=timedelta(hours=24)) | 
                Q(hora_saida__lte=F('hora_entrada')) | 
                Q(hora_entrada__isnull=True, hora_saida__isnull=False) | 
                Q(hora_entrada__isnull=False, hora_saida__isnull=True) |
                filtro_conflito_horario()
            )

    # Ordenação: padrão é lote decrescente; demais colunas via ?ordem=<coluna>&dir=asc|desc
    ordem = request.GET.get('ordem', '').strip()
    direcao = request.GET.get('dir', '').strip()
    if ordem not in ORDENACAO_PAINEL_COATING or direcao not in ('asc', 'desc'):
        ordem, direcao = ORDENACAO_PADRAO_COATING
    campo_ordem = ORDENACAO_PAINEL_COATING[ordem]
    from django.db.models import F, ExpressionWrapper, DurationField
    if ordem == 'rodando':
        base_qs = base_qs.annotate(
            tempo_rodando_ordem=ExpressionWrapper(F('hora_saida') - F('hora_entrada'), output_field=DurationField())
        )
    expr_ordem = F(campo_ordem).asc(nulls_last=True) if direcao == 'asc' else F(campo_ordem).desc(nulls_last=True)
    todos_registros = base_qs.order_by(expr_ordem, '-lote', 'lado', '-id')

    # --- Paginação Server-side filtrada pela máquina ativa ---
    evaporadoras = Maquina.objects.filter(
        Q(categoria__nome__icontains='evaporadora') | 
        Q(nome__icontains='evaporadora')
    ).distinct().order_by("codigo", "fabricante")
    
    if not evaporadoras.exists():
        evaporadoras = Maquina.objects.all().order_by("codigo", "fabricante")

    # Identificar máquina selecionada por URL (?equipamento=DLX1200, ?tab=16, ?maquina=16)
    equip_param = request.GET.get('equipamento', '').strip()
    tab_param = request.GET.get('tab', '').strip()
    maquina_param = request.GET.get('maquina', '').strip()
    target_sel = equip_param or tab_param or maquina_param

    maquina_ativa = None
    if target_sel:
        clean_sel = target_sel.replace('evap-', '')
        if clean_sel.isdigit():
            maquina_ativa = evaporadoras.filter(id=int(clean_sel)).first()
        else:
            maquina_ativa = evaporadoras.filter(codigo__iexact=clean_sel).first()
            
    if not maquina_ativa and evaporadoras.exists():
        maquina_ativa = evaporadoras.first()

    # Filtrar QuerySet pela máquina ativa ANTES de paginar
    if maquina_ativa:
        qs_maquina = todos_registros.filter(maquina=maquina_ativa)
    else:
        qs_maquina = todos_registros

    page_num = request.GET.get('page', 1)
    paginator = Paginator(qs_maquina, 10)
    registros_page = paginator.get_page(page_num)

    # Zebra striping por lote
    current_lote = None
    group_idx = 0
    for reg in registros_page:
        if current_lote is None:
            current_lote = reg.lote
        elif reg.lote != current_lote:
            current_lote = reg.lote
            group_idx = 1 - group_idx
        reg.bg_group = group_idx

    registros = list(registros_page)

    # Update form queryset to only show these machines
    registro_form.fields["maquina"].queryset = evaporadoras
    # Ciclos ativos (e seus itens de checklist) de todas as máquinas em 2 consultas, em vez de
    # 1 por máquina + 1 por item de cada registro exibido. O formulário acima mantém a
    # queryset sem prefetch.
    evaporadoras = evaporadoras.prefetch_related(Prefetch(
        'ciclos_coating',
        queryset=CicloManutencaoCoating.objects.filter(ativo=True).prefetch_related('itens_checklist', 'tratamentos_especificos'),
        to_attr='ciclos_ativos',
    ))
    # Configuração de Ciclos de Manutenção
    alertas_ciclos = {}
    status_maquinas = {}

    for maquina in evaporadoras:
        ciclos = maquina.ciclos_ativos
        status_maquinas[maquina.id] = []
        maquina.em_alerta = False
        
        hist = coating_cache.obter(maquina, ciclos, _simular_historico_coating)
        registro_status = hist['registro_status']
        counters = hist['counters']
        never_done = hist['never_done']
        last_period = hist['last_period']
        last_maint_date = hist['last_maint_date']
        first_lote_date = hist['first_lote_date']
        ultimo_lote = hist['ultimo_lote']
        ultima_data = hist['ultima_data']

        # Anexa o status calculated a cada registro renderizado na pagina
        import json
        for reg in registros:
            if reg.maquina_id == maquina.id:
                rs = registro_status.get(reg.id, {})
                status_list = []
                ok_cids = []
                ciclos_json_data = []
                
                for c in ciclos:
                    c_status_info = rs.get(c.id, {'status': 'S_FAROL', 'estourou': False, 'lotes_passados': 0})
                    
                    # Tratar caso o dict base não tenha as novas chaves
                    if isinstance(c_status_info, str):
                        c_status_info = {'status': c_status_info, 'estourou': False, 'lotes_passados': 0}
                        
                    status = c_status_info['status']
                    
                    status_list.append({
                        'ciclo': c,
                        'status': status
                    })
                    if status == 'OK':
                        ok_cids.append(c.id)
                        
                    # Prepare JSON for modal
                    itens_list = [{'id': it.id, 'ordem': it.ordem, 'texto': it.texto} for it in c.itens_checklist.all()]
                    ciclos_json_data.append({
                        'ciclo': {
                            'id': c.id,
                            'nome': c.nome,
                            'tipo': c.tipo,
                            'criterio': c.criterio,
                            'itens': itens_list,
                            'valor_minimo': c.valor_minimo if c.valor_minimo is not None else None,
                            'valor_maximo': c.valor_maximo if c.valor_maximo is not None else None
                        },
                        'estourou': c_status_info['estourou'],
                        'lotes_passados': c_status_info.get('lotes_passados', 0),
                        'limite': c.limite_lotes
                    })
                    
                reg.ciclos_status_list = status_list
                reg.ok_cids = ok_cids
                
                # Escape quotes properly so it can be safely used in HTML templates
                reg.ciclos_status_json_lote = json.dumps(ciclos_json_data).replace("'", "\\'").replace('"', '&quot;')
                
                reg.limpezas_ok = sum(1 for s in status_list if s['ciclo'].tipo == 'LIMPEZA' and s['status'] == 'OK')
                reg.limpezas_pendentes = sum(1 for s in status_list if s['ciclo'].tipo == 'LIMPEZA' and s['status'] in ['PENDENTE', 'PARCIAL', 'NOK'])
                reg.trocas_ok = sum(1 for s in status_list if s['ciclo'].tipo == 'TROCA' and s['status'] == 'OK')
                reg.trocas_pendentes = sum(1 for s in status_list if s['ciclo'].tipo == 'TROCA' and s['status'] in ['PENDENTE', 'PARCIAL', 'NOK'])
                reg.verificacoes_ok = sum(1 for s in status_list if s['ciclo'].tipo == 'VERIFICACAO' and s['status'] == 'OK')
                reg.verificacoes_pendentes = sum(1 for s in status_list if s['ciclo'].tipo == 'VERIFICACAO' and s['status'] in ['PENDENTE', 'PARCIAL', 'NOK'])
                reg.verificacoes_alerta = sum(1 for s in status_list if s['ciclo'].tipo == 'VERIFICACAO' and s['status'] == 'FORA_LIMITE')
        
        # Prepara o status global atual da maquina
        hoje = timezone.now().date()
        for ciclo in ciclos:
            itens = [{'id': it.id, 'texto': it.texto, 'ordem': it.ordem} for it in ciclo.itens_checklist.all()]
            
            if ciclo.criterio == 'LOTES':
                count = counters.get(ciclo.id, 0)
                estourou_agora = count >= ciclo.limite_lotes
                estourou_proximo = count == (ciclo.limite_lotes - 1)
                lotes_passados = count
            elif ciclo.criterio == 'DIAS':
                if last_maint_date[ciclo.id] is not None:
                    dias_passados = (hoje - last_maint_date[ciclo.id]).days
                elif first_lote_date is not None:
                    dias_passados = (hoje - first_lote_date).days
                else:
                    dias_passados = 0
                count = dias_passados
                estourou_agora = dias_passados >= ciclo.limite_lotes
                estourou_proximo = dias_passados == (ciclo.limite_lotes - 1)
                lotes_passados = dias_passados
            elif ciclo.criterio == 'LIVRE':
                count = 0
                estourou_agora = False
                estourou_proximo = False
                lotes_passados = 0
            else:
                count = 0
                if ciclo.criterio == 'DIARIO':
                    curr_period = f"{hoje.year}-{hoje.month:02d}-{hoje.day:02d}"
                elif ciclo.criterio == 'SEMANAL':
                    curr_period = f"{hoje.isocalendar()[0]}-W{hoje.isocalendar()[1]}"
                elif ciclo.criterio == 'QUINZENAL':
                    curr_period = f"{hoje.year}-{hoje.month:02d}-Q{1 if hoje.day <= 15 else 2}"
                elif ciclo.criterio == 'MENSAL':
                    curr_period = f"{hoje.year}-{hoje.month:02d}"
                else:
                    curr_period = None
                    
                estourou_agora = last_period[ciclo.id] != curr_period
                estourou_proximo = False
                lotes_passados = 0

            status_maquinas[maquina.id].append({
                "ciclo": {
                    "id": ciclo.id,
                    "nome": ciclo.nome,
                    "tipo": ciclo.tipo,
                    "criterio": ciclo.criterio,
                    "itens": itens
                },
                "count": count,
                "lotes_passados": lotes_passados,
                "limite": ciclo.limite_lotes,
                "estourou": estourou_agora
            })
            
            if estourou_agora or estourou_proximo:
                maquina.em_alerta = True
                if maquina.id not in alertas_ciclos:
                    alertas_ciclos[maquina.id] = {
                        "maquina": maquina,
                        "alertas": []
                    }
                alertas_ciclos[maquina.id]["alertas"].append({
                    "ciclo": ciclo,
                    "lotes_passados": lotes_passados,
                    "ultimo_lote": ultimo_lote if ultimo_lote is not None else "N/A",
                    "data": last_maint_date[ciclo.id] if last_maint_date[ciclo.id] else ultima_data,
                    "estourou_agora": estourou_agora,
                    "nunca_feito": never_done[ciclo.id]
                })

    # Cálculo dos tempos Rodando e Parado (NOVA LÓGICA COM CONSULTA DB PARA PRECISÃO NA PAGINAÇÃO)
    # Primeiro lote do turno e próxima entrada de cada registro da página, numa única consulta de ≤ 10 linhas.
    # (Antes lia TODAS as entradas dos turnos/máquinas da página e escolhia em Python: milhares de linhas.)
    mesmos_turno_maquina = RegistroCoating.objects.filter(
        turno_coating_id=OuterRef('turno_coating_id'), maquina_id=OuterRef('maquina_id'),
    )
    info_turno_maquina = {}
    if registros:
        for _id, primeiro_id, prox_entrada in RegistroCoating.objects.filter(
            pk__in=[r.pk for r in registros]
        ).annotate(
            primeiro_id=Subquery(
                mesmos_turno_maquina.filter(hora_entrada__isnull=False).order_by('hora_entrada', 'id').values('id')[:1]
            ),
            prox_entrada=Subquery(
                mesmos_turno_maquina.filter(
                    hora_entrada__gt=Coalesce(OuterRef('hora_entrada'), OuterRef('hora_saida'))
                ).order_by('hora_entrada').values('hora_entrada')[:1]
            ),
        ).values_list('id', 'primeiro_id', 'prox_entrada'):
            info_turno_maquina[_id] = (primeiro_id, prox_entrada)

    for reg in registros:
        reg.hora_entrada_dt = reg.hora_entrada
        reg.hora_saida_dt = reg.hora_saida

        if reg.hora_entrada_dt and timezone.is_aware(reg.hora_entrada_dt):
            reg.hora_entrada_dt = timezone.localtime(reg.hora_entrada_dt).replace(tzinfo=None)
        if reg.hora_saida_dt and timezone.is_aware(reg.hora_saida_dt):
            reg.hora_saida_dt = timezone.localtime(reg.hora_saida_dt).replace(tzinfo=None)

        if isinstance(reg.hora_entrada_dt, time):
            reg.hora_entrada_dt = datetime.combine(reg.turno_coating.data, reg.hora_entrada_dt)
        if isinstance(reg.hora_saida_dt, time):
            reg.hora_saida_dt = datetime.combine(reg.turno_coating.data, reg.hora_saida_dt)

        reg.hora_inicio_turno = None
        reg.hora_fim_turno = None
        if reg.turno_coating and reg.turno_coating.regra:
            if reg.turno_coating.regra.hora_inicio:
                reg.hora_inicio_turno = datetime.combine(reg.turno_coating.data, reg.turno_coating.regra.hora_inicio)
            if reg.turno_coating.regra.hora_fim:
                reg.hora_fim_turno = datetime.combine(reg.turno_coating.data, reg.turno_coating.regra.hora_fim)

        # Normalização (Turno 3 ou horários na madrugada)
        if reg.hora_inicio_turno:
            if reg.hora_entrada_dt and reg.hora_entrada_dt.hour < 12 and reg.hora_inicio_turno.hour > 12:
                reg.hora_entrada_dt += timedelta(days=1)
            if reg.hora_saida_dt and reg.hora_saida_dt.hour < 12 and reg.hora_inicio_turno.hour > 12:
                reg.hora_saida_dt += timedelta(days=1)
            if reg.hora_fim_turno and reg.hora_fim_turno.hour < 12 and reg.hora_inicio_turno.hour > 12:
                reg.hora_fim_turno += timedelta(days=1)

        # Tempo Rodando
        if reg.hora_entrada_dt and reg.hora_saida_dt:
            td = reg.hora_saida_dt - reg.hora_entrada_dt
            seconds = int(td.total_seconds())
            reg.tempo_rodando = (datetime.min + timedelta(seconds=max(0, seconds))).time()
        else:
            reg.tempo_rodando = None

        # Tempo Parado
        td_parado = timedelta(0)

        # Descobrir se é o PRIMEIRO lote do turno para essa máquina (entradas carregadas acima)
        primeiro_do_turno_id, prox_entrada = info_turno_maquina.get(reg.pk, (None, None))

        is_first = (primeiro_do_turno_id is not None and primeiro_do_turno_id == reg.id)

        # Gap Anterior (Aplicado apenas ao primeiro)
        if is_first and reg.hora_entrada_dt and reg.hora_inicio_turno:
            if reg.hora_entrada_dt > reg.hora_inicio_turno:
                td_parado += reg.hora_entrada_dt - reg.hora_inicio_turno

        # Gap Posterior
        if reg.hora_saida_dt:
            # Descobrir qual é o PRÓXIMO lote do turno na mesma máquina
            if prox_entrada is not None:
                prox_hora_entrada_dt = prox_entrada
                if prox_hora_entrada_dt and timezone.is_aware(prox_hora_entrada_dt):
                    prox_hora_entrada_dt = timezone.localtime(prox_hora_entrada_dt).replace(tzinfo=None)
                if isinstance(prox_hora_entrada_dt, time):
                    prox_hora_entrada_dt = datetime.combine(reg.turno_coating.data, prox_hora_entrada_dt)
                
                if reg.hora_inicio_turno and prox_hora_entrada_dt.hour < 12 and reg.hora_inicio_turno.hour > 12:
                    prox_hora_entrada_dt += timedelta(days=1)
                
                if prox_hora_entrada_dt > reg.hora_saida_dt:
                    td_parado += prox_hora_entrada_dt - reg.hora_saida_dt
            else:
                # É o último lote do turno (não há próxima entrada)
                if reg.hora_fim_turno and reg.hora_fim_turno > reg.hora_saida_dt:
                    td_parado += reg.hora_fim_turno - reg.hora_saida_dt

        # Atribuir o tempo parado formatado
        seconds = int(td_parado.total_seconds())
        reg.tempo_parado = (datetime.min + timedelta(seconds=max(0, seconds))).time()


    maquinas_com_registros = set(r.maquina_id for r in registros)

    max_lote = RegistroCoating.objects.aggregate(max_lote=Max('lote'))['max_lote']
    proximo_lote = (max_lote or 0) + 1

    max_por_maquina = dict(
        RegistroCoating.objects.filter(maquina_id__in=[m.id for m in evaporadoras])
        .order_by().values('maquina_id').annotate(max_lote=Max('lote')).values_list('maquina_id', 'max_lote')
    )
    proximos_lotes_map = {maq.id: (max_por_maquina.get(maq.id) or 0) + 1 for maq in evaporadoras}

    active_tab = str(maquina_ativa.id) if maquina_ativa else ''
    active_equipamento = maquina_ativa.codigo if maquina_ativa else ''

    links_ordenacao, qs_ordenacao = _links_ordenacao_coating(request, ordem, direcao)

    # Opções do pop-up de filtros
    meses_pt = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
    competencias_opcoes = [
        {'valor': f'{d.year}-{d.month:02d}', 'rotulo': f'{meses_pt[d.month - 1]}/{d.year}'}
        for d in TurnoCoating.objects.dates('data', 'month', order='DESC')
    ]
    registros_all = RegistroCoating.objects.all()
    # Só id e nome: Colaborador carrega a foto em base64 e estes filtros só listam nomes.
    colaboradores_prep = Colaborador.objects.filter(
        id__in=registros_all.exclude(preparacao__isnull=True).values('preparacao_id')
    ).only('id', 'nome_completo').order_by('nome_completo')
    colaboradores_mont = Colaborador.objects.filter(
        id__in=registros_all.exclude(montagem__isnull=True).values('montagem_id')
    ).only('id', 'nome_completo').order_by('nome_completo')

    context = {
        "filtros": filtros,
        "filtros_ativos": filtros_ativos,
        "qs_filtros": qs_filtros,
        "competencias_opcoes": competencias_opcoes,
        "turnos_opcoes": RegraTurnoCoating.objects.filter(ativo=True),
        "tratamentos_opcoes": TratamentoAntiReflexo.objects.all().order_by('nome'),
        "preparacao_opcoes": colaboradores_prep,
        "montagem_opcoes": colaboradores_mont,
        "registros": registros,
        "registros_page": registros_page,
        "maquina_ativa": maquina_ativa,
        "active_equipamento": active_equipamento,
        "maquinas_com_registros": maquinas_com_registros,
        "registro_form": registro_form,
        "alertas_ciclos": alertas_ciclos,
        "status_maquinas": status_maquinas,
        "evaporadoras": evaporadoras,
        "proximo_lote": proximo_lote,
        "proximos_lotes_map_json": json.dumps(proximos_lotes_map),
        "equipe": EquipeCoating.objects.select_related('colaborador').all().order_by('colaborador__nome_completo'),
        "audit_mode": audit_mode,
        "anomaly_filter": anomaly_filter,
        "lote_search": lote_search,
        "date_search": date_search,
        "active_tab": active_tab,
        "ordem": ordem,
        "direcao": direcao,
        "ordenacao_padrao": (ordem, direcao) == ORDENACAO_PADRAO_COATING,
        "links_ordenacao": links_ordenacao,
        "qs_ordenacao": qs_ordenacao,
    }

    return render(request, "laboratorio/coating_painel.html", context)

@login_required
@require_POST
def registro_coating_delete(request, pk):
    try:
        registro = RegistroCoating.objects.get(pk=pk)
    except RegistroCoating.DoesNotExist:
        messages.warning(request, "Este lote já foi excluído anteriormente.")
        return redirect("laboratorio:coating_painel")
        
    # Validação TOTP para operadores sem privilégio
    if not (request.user.is_staff or request.user.is_superuser):
        autorizador_username = request.POST.get('autorizador_username', '').strip()
        
        if not autorizador_username:
            messages.error(request, "Autorização negada: Credenciais do supervisor não fornecidas.")
            return redirect("laboratorio:coating_painel")
            
        from django.contrib.auth import get_user_model
        User = get_user_model()
        
        autorizador = User.objects.filter(username__iexact=autorizador_username, is_active=True).first()
        if not autorizador or not (autorizador.is_staff or autorizador.is_superuser):
            messages.error(request, "Autorização negada: O usuário informado não tem privilégios de supervisor.")
            return redirect("laboratorio:coating_painel")
            
        is_isento = autorizador.groups.filter(name='Isentos 2FA').exists()
        
        if not is_isento:
            autorizador_totp = request.POST.get('autorizador_totp', '').strip()
            if not autorizador_totp:
                messages.error(request, "Autorização negada: Código do autenticador não fornecido.")
                return redirect("laboratorio:coating_painel")
                
            from django_otp.plugins.otp_totp.models import TOTPDevice
            devices = TOTPDevice.objects.filter(user=autorizador, confirmed=True)
            if not devices.exists():
                messages.error(request, "Autorização negada: O supervisor informado não possui autenticador configurado.")
                return redirect("laboratorio:coating_painel")
                
            is_valid = False
            if autorizador_totp.isdigit() and len(autorizador_totp) == 6:
                token_int = int(autorizador_totp)
                for device in devices:
                    try:
                        if device.verify_token(token_int):
                            is_valid = True
                            break
                    except Exception:
                        continue
                        
            if not is_valid:
                messages.error(request, "Autorização negada: Código do autenticador inválido.")
                return redirect("laboratorio:coating_painel")
    
    lote_num = registro.lote
    
    registros_do_lote = RegistroCoating.objects.filter(
        lote=registro.lote,
        maquina=registro.maquina,
        turno_coating=registro.turno_coating
    )
    qtd = registros_do_lote.count()
    registros_do_lote.delete()
    
    messages.success(request, f"Lote {lote_num} excluído com sucesso ({qtd} registros removidos).")
    return redirect("laboratorio:coating_painel")

@login_required
@require_POST
def api_editar_linha_coating(request):
    import json
    try:
        data = json.loads(request.body)
        registro_id = data.get('id')
        registro = get_object_or_404(RegistroCoating, pk=registro_id)

        # Valida os horários resultantes ANTES de qualquer gravação (inclusive a do lote CC/CX)
        try:
            entrada = parse_hora_coating(data['hora_entrada']) if 'hora_entrada' in data else registro.hora_entrada
            saida = parse_hora_coating(data['hora_saida']) if 'hora_saida' in data else registro.hora_saida
        except ValueError as e:
            return JsonResponse({'success': False, 'error': str(e)}, status=400)
        maquina_final = data.get('maquina_id') or registro.maquina_id
        anomalias = validar_horarios_coating(registro.pk, maquina_final, entrada, saida, registro.lado)
        confirmou_mix = data.get('confirmar_mix_servico') is True
        if anomalias and not _mix_servico_liberado(
            anomalias, confirmou_mix, mix_servico_mantido(registro, entrada, saida)
        ):
            return _resposta_anomalias_coating(anomalias)

        if 'lote' in data or 'maquina_id' in data or 'tratamento_id' in data:
            registros = RegistroCoating.objects.filter(
                lote=registro.lote,
                maquina=registro.maquina,
                turno_coating=registro.turno_coating
            )
            update_data = {}
            if 'lote' in data: update_data['lote'] = data['lote']
            if 'maquina_id' in data: update_data['maquina_id'] = data['maquina_id']
            if 'tratamento_id' in data: update_data['tratamento_id'] = data['tratamento_id']
            registros.update(**update_data)
            registro.refresh_from_db()
            
        registro.hora_entrada = entrada
        registro.hora_saida = saida
        if 'preparacao_id' in data:
            val = data['preparacao_id']
            registro.preparacao_id = val if val else None
        if 'montagem_id' in data:
            val = data['montagem_id']
            registro.montagem_id = val if val else None
        if 'observacao' in data:
            val = data['observacao']
            if val is None or str(val).strip() == 'None':
                val = ''
            registro.observacao = val

        _registrar_mix_servico(registro, anomalias, confirmou_mix, request.user)
        _atualizar_turno_coating(registro)
        registro.save()
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_POST
def editar_lote_completo_coating(request):
    try:
        data = json.loads(request.body)
        registro_id = data.get('id')
        lote_novo = data.get('lote')
        maquina_id = data.get('maquina_id')
        tratamento_id = data.get('tratamento_id')
        
        registro = get_object_or_404(RegistroCoating, pk=registro_id)
        
        registros = RegistroCoating.objects.filter(
            lote=registro.lote,
            maquina=registro.maquina,
            turno_coating=registro.turno_coating
        )
        
        registros.update(
            lote=lote_novo,
            maquina_id=maquina_id,
            tratamento_id=tratamento_id
        )
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
@require_POST
def atualizar_celula_coating(request):
    try:
        data = json.loads(request.body)
        registro_id = data.get('id')
        campo = data.get('campo')
        valor = data.get('valor')
        
        registro = get_object_or_404(RegistroCoating, pk=registro_id)
        
        if campo in ['limpeza', 'troca']:
            setattr(registro, campo, valor.lower() == 'true')
        elif campo in ['preparacao_id', 'montagem_id']:
            if not valor:
                setattr(registro, campo, None)
            else:
                setattr(registro, campo, int(valor))
        elif campo in ['hora_entrada', 'hora_saida']:
            horarios_gravados = (registro.hora_entrada, registro.hora_saida)
            if not valor:
                setattr(registro, campo, None)
            else:
                from django.utils.dateparse import parse_datetime
                parsed = parse_datetime(valor)
                if not parsed:
                    return JsonResponse({'success': False, 'error': 'Formato de data inválido.'}, status=400)
                
                # Auto-ajuste de data se o usuário preencher apenas a hora e ela cruzar a meia-noite
                if campo == 'hora_saida' and registro.hora_entrada:
                    # Precisamos garantir que estamos comparando na mesma "base" (aware/naive)
                    parsed_compare = parsed
                    entrada_compare = registro.hora_entrada
                    from django.utils import timezone
                    if timezone.is_aware(parsed_compare) and timezone.is_naive(entrada_compare):
                        entrada_compare = timezone.make_aware(entrada_compare)
                    elif timezone.is_naive(parsed_compare) and timezone.is_aware(entrada_compare):
                        parsed_compare = timezone.make_aware(parsed_compare)
                        
                    if parsed_compare < entrada_compare:
                        parsed += timedelta(days=1)
                        
                setattr(registro, campo, parsed)

            entrada = parse_hora_coating(registro.hora_entrada)
            saida = parse_hora_coating(registro.hora_saida)
            anomalias = validar_horarios_coating(registro.pk, registro.maquina_id, entrada, saida, registro.lado)
            confirmou_mix = data.get('confirmar_mix_servico') is True
            mantido = mix_servico_mantido(registro, entrada, saida, horarios_gravados)
            if anomalias and not _mix_servico_liberado(anomalias, confirmou_mix, mantido):
                return _resposta_anomalias_coating(anomalias)
            _registrar_mix_servico(registro, anomalias, confirmou_mix, request.user)
        else:
            return JsonResponse({'success': False, 'error': 'Campo não permitido para edição rápida.'}, status=400)

        _atualizar_turno_coating(registro)
        registro.save()
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
@require_POST
def api_analisar_horarios_coating(request):
    """Somente leitura: anomalias, contexto dos lotes vizinhos e sugestões de correção dos horários."""
    try:
        data = json.loads(request.body)
        registro = get_object_or_404(
            RegistroCoating.objects.select_related('maquina', 'tratamento', 'turno_coating', 'mix_servico_confirmado_por'),
            pk=data.get('id')
        )
        entrada = parse_hora_coating(data.get('hora_entrada'))
        saida = parse_hora_coating(data.get('hora_saida'))
        maquina = Maquina.objects.filter(pk=data['maquina_id']).first() if data.get('maquina_id') else None
        tratamento = TratamentoAntiReflexo.objects.filter(pk=data['tratamento_id']).first() if data.get('tratamento_id') else None
        lote = int(data['lote']) if str(data.get('lote') or '').isdigit() else None
    except (ValueError, json.JSONDecodeError) as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

    resultado = analisar_horarios_coating(registro, entrada, saida, maquina=maquina, tratamento=tratamento, lote=lote)
    return JsonResponse({'success': True, **resultado})

@login_required
def equipe_coating_list(request):
    """Equipe HMC: Preparação e Montagem (Coating), Inspeção do Controle Final e HC numa só tela."""
    from . import equipe_hmc

    if request.method == "POST":  # adicionar colaborador
        colab = Colaborador.objects.filter(pk=request.POST.get("colaborador") or 0).first()
        if colab is None:
            messages.error(request, "Selecione um colaborador da lista.")
        else:
            marcou = lambda k: request.POST.get(k) == "on"
            equipe_hmc.salvar(colab, marcou("preparar"), marcou("montar"), marcou("cf"), marcou("hc"),
                              (request.POST.get("apelidos") or "").strip())
            messages.success(request, f"{colab.nome_completo} adicionado à Equipe HMC.")
        return redirect("laboratorio:equipe_coating_list")

    return render(request, "laboratorio/equipe_coating_list.html", {"equipe": equipe_hmc.matriz()})


@login_required
@require_POST
def equipe_coating_delete(request, pk):
    """Remove o colaborador (pk do RH) de todas as listas da Equipe HMC."""
    from . import equipe_hmc

    colab = get_object_or_404(Colaborador, pk=pk)
    equipe_hmc.remover(colab)
    messages.success(request, f"{colab.nome_completo} removido da Equipe HMC.")
    return redirect("laboratorio:equipe_coating_list")


@login_required
@require_POST
def equipe_coating_update(request, pk):
    """Atualiza as colunas do colaborador (pk do RH) na Equipe HMC."""
    from . import equipe_hmc

    colab = get_object_or_404(Colaborador, pk=pk)
    marcou = lambda k: request.POST.get(k) == "on"
    equipe_hmc.salvar(colab, marcou("preparar"), marcou("montar"), marcou("cf"), marcou("hc"),
                      (request.POST.get("apelidos") or "").strip() if "apelidos" in request.POST else None)
    messages.success(request, f"{colab.nome_completo} atualizado na Equipe HMC.")
    return redirect("laboratorio:equipe_coating_list")

@login_required
def ciclo_coating_list(request):
    evaporadoras = Maquina.objects.filter(
        Q(categoria__nome__icontains='evaporadora') | 
        Q(nome__icontains='evaporadora')
    ).distinct().order_by("codigo", "fabricante")
    
    if not evaporadoras.exists():
        evaporadoras = Maquina.objects.filter(setor__nome__icontains='laboratorio', status=True).order_by("codigo", "fabricante")
        if not evaporadoras.exists():
            evaporadoras = Maquina.objects.filter(status=True).order_by("codigo", "fabricante")

    from .models import TratamentoAntiReflexo
    tratamentos = TratamentoAntiReflexo.objects.filter(ativo=True).order_by('nome')

    # Pre-calcular contagens para o template (inclui inativos na gestao)
    for maq in evaporadoras:
        ciclos = list(maq.ciclos_coating.all())
        maq.num_ciclos = len(ciclos)
        maq.num_limpezas = sum(1 for c in ciclos if c.tipo == 'LIMPEZA')
        maq.num_trocas = sum(1 for c in ciclos if c.tipo == 'TROCA')
        maq.num_verificacoes = sum(1 for c in ciclos if c.tipo == 'VERIFICACAO')
    return render(request, "laboratorio/ciclo_coating_list.html", {
        "maquinas": evaporadoras,
        "tratamentos": tratamentos,
    })

@login_required
def api_obter_ciclos_maquina(request):
    try:
        maquina_id = request.GET.get('maquina_id')
        ciclos = list(CicloManutencaoCoating.objects.filter(maquina_id=maquina_id).values('id', 'tipo', 'nome').order_by('tipo', 'nome'))
        return JsonResponse({'success': True, 'ciclos': ciclos})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_POST
def api_reordenar_ciclos(request):
    import json
    try:
        data = json.loads(request.body)
        ciclos_ordem = data.get('ciclos', [])
        
        for index, ciclo_id in enumerate(ciclos_ordem):
            CicloManutencaoCoating.objects.filter(id=ciclo_id).update(ordem=index)
            
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_POST
def api_toggle_ciclo_ativo(request):
    import json
    try:
        data = json.loads(request.body)
        ciclo_id = data.get('ciclo_id')
        
        ciclo = CicloManutencaoCoating.objects.get(id=ciclo_id)
        ciclo.ativo = not ciclo.ativo
        ciclo.save()
        
        return JsonResponse({'success': True, 'ativo': ciclo.ativo})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_POST
def copiar_ciclos_coating(request):
    try:
        maquina_destino_id = request.POST.get('maquina_destino_id')
        ciclos_ids = request.POST.getlist('ciclos_ids')
        
        destino = get_object_or_404(Maquina, pk=maquina_destino_id)
        count = 0
        
        for cid in ciclos_ids:
            ciclo_orig = CicloManutencaoCoating.objects.get(pk=cid)
            itens_orig = list(ciclo_orig.itens_checklist.all())
            
            # Duplicar
            ciclo_orig.pk = None
            ciclo_orig.maquina = destino
            ciclo_orig.save()
            count += 1
            
            for item in itens_orig:
                item.pk = None
                item.ciclo = ciclo_orig
                item.save()
                
        messages.success(request, f"{count} manutenções copiadas para a máquina {destino.codigo}.")
    except Exception as e:
        messages.error(request, f"Erro ao copiar ciclos: {str(e)}")
        
    return redirect('laboratorio:ciclo_coating_list')

@login_required
@require_POST
def ciclo_coating_create(request):
    try:
        maquina_id = request.POST.get('maquina_id')
        tipo = request.POST.get('tipo')
        nome = request.POST.get('nome')
        criterio = request.POST.get('criterio', 'LOTES')
        limite_lotes = request.POST.get('limite_lotes')
        valor_minimo = request.POST.get('valor_minimo')
        valor_maximo = request.POST.get('valor_maximo')
        
        maquina = get_object_or_404(Maquina, pk=maquina_id)
        
        try:
            lim_val = int(limite_lotes) if limite_lotes else 1
        except (ValueError, TypeError):
            lim_val = 1
        
        ciclo = CicloManutencaoCoating.objects.create(
            maquina=maquina,
            tipo=tipo,
            nome=nome,
            criterio=criterio,
            limite_lotes=lim_val,
            valor_minimo=float(valor_minimo) if valor_minimo else None,
            valor_maximo=float(valor_maximo) if valor_maximo else None
        )
        
        tratamentos_ids = request.POST.getlist('tratamentos')
        if tratamentos_ids:
            ciclo.tratamentos_especificos.set(tratamentos_ids)
        
        messages.success(request, f"Ciclo '{nome}' adicionado para a máquina {maquina.codigo}.")
    except Exception as e:
        messages.error(request, f"Erro ao adicionar ciclo: {str(e)}")
        
    return redirect("laboratorio:ciclo_coating_list")

@login_required
@require_POST
def ciclo_coating_update(request, pk):
    ciclo = get_object_or_404(CicloManutencaoCoating, pk=pk)
    try:
        limite_lotes = request.POST.get('limite_lotes')
        try:
            lim_val = int(limite_lotes) if limite_lotes else ciclo.limite_lotes
        except (ValueError, TypeError):
            lim_val = ciclo.limite_lotes
            
        ciclo.tipo = request.POST.get('tipo', ciclo.tipo)
        ciclo.nome = request.POST.get('nome', ciclo.nome)
        ciclo.criterio = request.POST.get('criterio', ciclo.criterio)
        ciclo.limite_lotes = lim_val
        
        valor_minimo = request.POST.get('valor_minimo')
        valor_maximo = request.POST.get('valor_maximo')
        ciclo.valor_minimo = float(valor_minimo) if valor_minimo else None
        ciclo.valor_maximo = float(valor_maximo) if valor_maximo else None
        
        ciclo.save()
        tratamentos = request.POST.getlist('tratamentos')
        if tratamentos:
            ciclo.tratamentos_especificos.set(tratamentos)
        else:
            ciclo.tratamentos_especificos.clear()
        
        tratamentos_ids = request.POST.getlist('tratamentos')
        if tratamentos_ids:
            ciclo.tratamentos_especificos.set(tratamentos_ids)
        else:
            ciclo.tratamentos_especificos.clear()
            
        messages.success(request, f"Ciclo '{ciclo.nome}' atualizado com sucesso.")
    except Exception as e:
        messages.error(request, f"Erro ao atualizar ciclo: {str(e)}")
        
    return redirect("laboratorio:ciclo_coating_list")

@login_required
def configurar_checklist_ciclo(request, ciclo_id):
    ciclo = get_object_or_404(CicloManutencaoCoating, pk=ciclo_id)
    if request.method == "POST":
        action = request.POST.get('action')
        if action == 'add':
            texto = request.POST.get('texto')
            ordem = request.POST.get('ordem', '1')
            if texto:
                ItemChecklistCiclo.objects.create(
                    ciclo=ciclo,
                    texto=texto,
                    ordem=int(ordem) if ordem.isdigit() else 1
                )
                messages.success(request, "Item adicionado ao checklist.")
        elif action == 'delete':
            item_id = request.POST.get('item_id')
            ItemChecklistCiclo.objects.filter(id=item_id, ciclo=ciclo).delete()
            messages.success(request, "Item removido do checklist.")
        return redirect('laboratorio:configurar_checklist_ciclo', ciclo_id=ciclo.id)
        
    return render(request, "laboratorio/ciclo_checklist_config.html", {
        "ciclo": ciclo,
    })

@login_required
@require_POST
def ciclo_coating_delete(request, pk):
    try:
        ciclo = get_object_or_404(CicloManutencaoCoating, pk=pk)
        nome = ciclo.nome
        maq = ciclo.maquina.codigo
        ciclo.delete()
        messages.success(request, f"Ciclo '{nome}' removido da máquina {maq}.")
    except Exception as e:
        if type(e).__name__ == 'ProtectedError' or 'protected foreign keys' in str(e):
            messages.error(request, f"Não é possível excluir o ciclo '{nome}'. Ele já possui manutenções registradas no histórico de lotes e está protegido para fins de auditoria.")
        else:
            messages.error(request, f"Erro ao remover ciclo: {str(e)}")
        
    return redirect("laboratorio:ciclo_coating_list")


@login_required
def regra_turno_list(request):
    regras = RegraTurnoCoating.objects.all()
    return render(request, "laboratorio/regra_turno_list.html", {"regras": regras})


@login_required
def regra_turno_create(request):
    if request.method == "POST":
        form = RegraTurnoCoatingForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Regra de turno criada com sucesso.")
            return redirect("laboratorio:regra_turno_list")
    else:
        form = RegraTurnoCoatingForm()
    
    return render(
        request, 
        "laboratorio/regra_turno_form.html", 
        {"form": form, "titulo": "Nova Regra de Turno", "acao": "Salvar regra"}
    )


@login_required
def regra_turno_update(request, pk):
    regra = get_object_or_404(RegraTurnoCoating, pk=pk)
    if request.method == "POST":
        form = RegraTurnoCoatingForm(request.POST, instance=regra)
        if form.is_valid():
            form.save()
            messages.success(request, "Regra de turno atualizada com sucesso.")
            return redirect("laboratorio:regra_turno_list")
    else:
        form = RegraTurnoCoatingForm(instance=regra)
        
    return render(
        request, 
        "laboratorio/regra_turno_form.html", 
        {"form": form, "titulo": "Editar Regra de Turno", "acao": "Salvar alterações"}
    )

@login_required
@require_POST
def registrar_manutencao_coating(request):
    try:
        registro_id = request.POST.get('registro_id')
        ciclo_ids = request.POST.getlist('ciclos')
        observacao = request.POST.get('observacao', '').strip()
        
        registro = get_object_or_404(RegistroCoating, pk=registro_id)
        
        # Validação: Pelo menos um item do checklist deve ser marcado
        for cid in ciclo_ids:
            ciclo = get_object_or_404(CicloManutencaoCoating, pk=cid)
            itens_checklist = ciclo.itens_checklist.all()
            if itens_checklist.exists():
                algum_feito = any(request.POST.get(f'checklist_{ciclo.id}_{item.id}') == 'on' for item in itens_checklist)
                if not algum_feito:
                    messages.error(request, f"Para a manutenção '{ciclo.nome}', é obrigatório preencher pelo menos um item do checklist.")
                    url_redirecionamento = request.META.get('HTTP_REFERER', reverse('laboratorio:coating_painel'))
                    return redirect(url_redirecionamento)
        
        tipo_filtro = request.POST.get('tipo_filtro')
        
        # Encontra ambos os lados (CC e CX) deste lote
        registros_do_lote = RegistroCoating.objects.filter(
            lote=registro.lote,
            maquina=registro.maquina,
            turno_coating=registro.turno_coating
        )
        
        if tipo_filtro:
            ManutencaoRealizadaCoating.objects.filter(
                registro__in=registros_do_lote,
                ciclo__tipo=tipo_filtro
            ).delete()
        else:
            ManutencaoRealizadaCoating.objects.filter(registro__in=registros_do_lote).delete()
        
        for reg in registros_do_lote:
            for cid in ciclo_ids:
                ciclo = get_object_or_404(CicloManutencaoCoating, pk=cid)
                
                valor_aferido_str = request.POST.get(f'valor_aferido_{ciclo.id}')
                if valor_aferido_str:
                    valor_aferido_str = valor_aferido_str.replace(',', '.')
                try:
                    valor_aferido = float(valor_aferido_str) if valor_aferido_str else None
                except ValueError:
                    valor_aferido = None
                
                manut = ManutencaoRealizadaCoating.objects.create(
                    registro=reg, 
                    ciclo=ciclo,
                    observacao=observacao if observacao else None,
                    valor_aferido=valor_aferido
                )
                
                for item in ciclo.itens_checklist.all():
                    chk_name = f'checklist_{ciclo.id}_{item.id}'
                    feito = request.POST.get(chk_name) == 'on'
                    RespostaChecklistManutencao.objects.create(
                        manutencao=manut,
                        item=item,
                        feito=feito
                    )
            
        messages.success(request, f"Manutenções atualizadas com sucesso para o Lote {registro.lote} (lados CC e CX).")
    except Exception as e:
        messages.error(request, f"Erro ao registrar manutenção: {str(e)}")
        
    return redirect("laboratorio:coating_painel")

@login_required
def run_migrate_view(request):
    if request.user.is_superuser:
        from django.core.management import call_command
        try:
            call_command('migrate')
            return HttpResponse("Migrações aplicadas com sucesso no banco de dados!")
        except Exception as e:
            return HttpResponse(f"Erro: {str(e)}")
        return HttpResponse("Migrações aplicadas com sucesso.")
    return HttpResponse("Acesso negado.", status=403)


@login_required
@require_POST
def api_recalcular_turno_registro(request):
    """
    Recalcula o turno de um único registro pelo seu pk,
    com base na hora_entrada e nas regras de turno ativas.
    """
    try:
        data = json.loads(request.body)
        pk = data.get('id')
        if not pk:
            return JsonResponse({'success': False, 'error': 'ID não informado.'}, status=400)

        registro = get_object_or_404(RegistroCoating, pk=pk)
        turno_anterior = str(registro.turno_coating) if registro.turno_coating else '—'

        _atualizar_turno_coating(registro)
        registro.save(update_fields=['turno_coating'])

        turno_novo = str(registro.turno_coating) if registro.turno_coating else '—'
        return JsonResponse({
            'success': True,
            'turno_anterior': turno_anterior,
            'turno_novo': turno_novo,
            'changed': turno_anterior != turno_novo,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


@login_required
@require_POST
def api_recalcular_todos_turnos(request):
    """
    Recalcula o turno de TODOS os RegistroCoating que possuem hora_entrada,
    com base nas regras de turno ativas.
    Apenas superusuários, staff ou quem tem a permissão especial podem executar.
    """
    if not (
        user_has_nav_perm(request.user, "core.nav_laboratorio_coating_recalcular_todos")
    ):
        return JsonResponse({'success': False, 'error': 'Acesso negado.'}, status=403)

    try:
        registros = RegistroCoating.objects.select_related(
            'turno_coating', 'turno_coating__regra'
        ).filter(hora_entrada__isnull=False)

        atualizados = 0
        sem_regra = 0
        sem_mudanca = 0

        for reg in registros:
            turno_id_antes = reg.turno_coating_id
            _atualizar_turno_coating(reg)

            if reg.turno_coating_id != turno_id_antes:
                reg.save(update_fields=['turno_coating'])
                atualizados += 1
            else:
                sem_mudanca += 1

        return JsonResponse({
            'success': True,
            'atualizados': atualizados,
            'sem_mudanca': sem_mudanca,
            'sem_regra': sem_regra,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
def obter_manutencoes_lote(request):
    try:
        registro_id = request.GET.get('id')
        tipo_filtro = request.GET.get('tipo', '')
        registro = get_object_or_404(RegistroCoating, pk=registro_id)
        
        registros = RegistroCoating.objects.filter(
            turno_coating=registro.turno_coating,
            maquina=registro.maquina,
            lote=registro.lote
        )
        
        qs = ManutencaoRealizadaCoating.objects.filter(registro__in=registros).select_related('ciclo')
        if tipo_filtro:
            qs = qs.filter(ciclo__tipo=tipo_filtro)
            
        manutencoes = qs.prefetch_related('respostas_checklist')
        
        dados = {}
        for m in manutencoes:
            cid = m.ciclo_id
            if cid not in dados:
                dados[cid] = {
                    'valor_aferido': m.valor_aferido if m.valor_aferido is not None else '',
                    'checklists': []
                }
            for resp in m.respostas_checklist.all():
                if resp.feito:
                    dados[cid]['checklists'].append(resp.item_id)
                    
        return JsonResponse({'success': True, 'manutencoes': dados})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
def obter_observacoes_lote(request):
    try:
        registro_id = request.GET.get('id')
        registro = get_object_or_404(RegistroCoating, pk=registro_id)
        
        # Busca ambos os registros do lote na mesma máquina e turno
        registros = RegistroCoating.objects.filter(
            turno_coating=registro.turno_coating,
            maquina=registro.maquina,
            lote=registro.lote
        )
        
        obs_cc = ""
        obs_cx = ""
        id_cc = None
        id_cx = None
        
        for reg in registros:
            if reg.lado == 'CC':
                obs_cc = reg.observacao or ""
                id_cc = reg.id
            elif reg.lado == 'CX':
                obs_cx = reg.observacao or ""
                id_cx = reg.id
                
        return JsonResponse({
            'success': True,
            'obs_cc': obs_cc,
            'obs_cx': obs_cx,
            'id_cc': id_cc,
            'id_cx': id_cx,
            'lote': registro.lote
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
def configurar_checklist_ciclo(request, ciclo_id):
    ciclo = get_object_or_404(CicloManutencaoCoating, pk=ciclo_id)
    if request.method == "POST":
        action = request.POST.get('action')
        if action == 'add':
            texto = request.POST.get('texto')
            ordem = request.POST.get('ordem', '1')
            if texto:
                ItemChecklistCiclo.objects.create(
                    ciclo=ciclo,
                    texto=texto,
                    ordem=int(ordem) if ordem.isdigit() else 1
                )
                messages.success(request, "Item adicionado ao checklist.")
        elif action == 'delete':
            item_id = request.POST.get('item_id')
            ItemChecklistCiclo.objects.filter(id=item_id, ciclo=ciclo).delete()
            messages.success(request, "Item removido do checklist.")
        return redirect('laboratorio:configurar_checklist_ciclo', ciclo_id=ciclo.id)
        
    return render(request, "laboratorio/ciclo_checklist_config.html", {
        "ciclo": ciclo,
    })

@login_required
@require_POST
def ciclo_coating_delete(request, pk):
    try:
        ciclo = get_object_or_404(CicloManutencaoCoating, pk=pk)
        nome = ciclo.nome
        maq = ciclo.maquina.codigo
        ciclo.delete()
        messages.success(request, f"Ciclo '{nome}' removido da máquina {maq}.")
    except Exception as e:
        if type(e).__name__ == 'ProtectedError' or 'protected foreign keys' in str(e):
            messages.error(request, f"Não é possível excluir o ciclo '{nome}'. Ele já possui manutenções registradas no histórico de lotes e está protegido para fins de auditoria.")
        else:
            messages.error(request, f"Erro ao remover ciclo: {str(e)}")
        
    return redirect("laboratorio:ciclo_coating_list")


@login_required
def regra_turno_list(request):
    regras = RegraTurnoCoating.objects.all()
    return render(request, "laboratorio/regra_turno_list.html", {"regras": regras})


@login_required
def regra_turno_create(request):
    if request.method == "POST":
        form = RegraTurnoCoatingForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Regra de turno criada com sucesso.")
            return redirect("laboratorio:regra_turno_list")
    else:
        form = RegraTurnoCoatingForm()
    
    return render(
        request, 
        "laboratorio/regra_turno_form.html", 
        {"form": form, "titulo": "Nova Regra de Turno", "acao": "Salvar regra"}
    )

@login_required
@require_POST
def salvar_observacoes_lote(request):
    try:
        data = json.loads(request.body)
        id_cc = data.get('id_cc')
        id_cx = data.get('id_cx')
        obs_cc = data.get('obs_cc', '')
        obs_cx = data.get('obs_cx', '')
        
        if id_cc:
            reg_cc = RegistroCoating.objects.get(pk=id_cc)
            reg_cc.observacao = obs_cc
            reg_cc.save()
            
        if id_cx:
            reg_cx = RegistroCoating.objects.get(pk=id_cx)
            reg_cx.observacao = obs_cx
            reg_cx.save()
            
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@nav_permission_required('core.nav_laboratorio_coating_dashboard')
def dashboard_coating(request):
    from django.utils import timezone
    from datetime import timedelta, datetime, time, date
    from django.db.models import Count, Avg, F, ExpressionWrapper, DurationField, Sum, Min, Max
    import json
    
    user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
    is_mobile = any(x in user_agent for x in ['mobile', 'android', 'iphone', 'ipad'])
    default_periodo = '1' if is_mobile else '7'
    
    periodo = request.GET.get('periodo', default_periodo)
    maquina_id = request.GET.get('maquina', '').strip()
    turno_id = request.GET.get('turno', '').strip()
    apenas_dias_uteis = request.GET.get('apenas_dias_uteis') in ['1', 'true', 'on', 'True']
    apenas_fim_semana = request.GET.get('apenas_fim_semana') in ['1', 'true', 'on', 'True']
    data_de_str = request.GET.get('data_de', '').strip()
    data_ate_str = request.GET.get('data_ate', '').strip()
    
    hoje = timezone.localtime().date()

    # Filtros compartilhados com o Painel: competência (AAAA-MM), tratamento, preparação e montagem
    competencia = request.GET.get('competencia', '').strip()
    filtro_tratamento = request.GET.get('tratamento', '').strip()
    filtro_preparacao = request.GET.get('preparacao', '').strip()
    filtro_montagem = request.GET.get('montagem', '').strip()
    inicio_comp = None
    if competencia:
        try:
            ano_c, mes_c = (int(p) for p in competencia.split('-'))
            inicio_comp = date(ano_c, mes_c, 1)
        except ValueError:
            competencia = ''

    if inicio_comp:
        inicio = inicio_comp
        fim = (inicio_comp.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        periodo = 'custom'
    elif data_de_str and data_ate_str:
        try:
            inicio = datetime.strptime(data_de_str, '%Y-%m-%d').date()
            fim = datetime.strptime(data_ate_str, '%Y-%m-%d').date()
            if inicio > fim:
                inicio, fim = fim, inicio
            periodo = 'custom'
        except ValueError:
            inicio = hoje - timedelta(days=7)
            fim = hoje
            periodo = '7'
    elif periodo == '1':
        inicio = hoje
        fim = hoje
    elif periodo == '7':
        inicio = hoje - timedelta(days=7)
        fim = hoje
    elif periodo == '15':
        inicio = hoje - timedelta(days=15)
        fim = hoje
    elif periodo == '30':
        inicio = hoje - timedelta(days=30)
        fim = hoje
    elif periodo == 'mes':
        inicio = hoje.replace(day=1)
        fim = hoje
    elif periodo == 'ano':
        inicio = hoje.replace(month=1, day=1)
        fim = hoje
    else:
        inicio = hoje - timedelta(days=7)
        fim = hoje
        periodo = '7'
        
    dias_totais = (fim - inicio).days + 1
    dias_todos = [inicio + timedelta(days=i) for i in range(dias_totais)]
    
    if apenas_dias_uteis:
        dias = [d for d in dias_todos if d.weekday() < 5]  # 0=Segunda, 4=Sexta
    elif apenas_fim_semana:
        dias = [d for d in dias_todos if d.weekday() >= 5]  # 5=Sábado, 6=Domingo
    else:
        dias = dias_todos
    
    qs_registros = RegistroCoating.objects.filter(
        turno_coating__data__gte=inicio, 
        turno_coating__data__lte=fim
    ).select_related('maquina', 'turno_coating', 'turno_coating__regra', 'tratamento')
    
    qs_manutencoes = ManutencaoRealizadaCoating.objects.filter(
        registro__turno_coating__data__gte=inicio, 
        registro__turno_coating__data__lte=fim
    ).select_related('ciclo', 'registro', 'registro__turno_coating')
    
    if apenas_dias_uteis or apenas_fim_semana:
        qs_registros = qs_registros.filter(turno_coating__data__in=dias)
        qs_manutencoes = qs_manutencoes.filter(registro__turno_coating__data__in=dias)
    
    if maquina_id:
        try:
            m_id_int = int(maquina_id)
            qs_registros = qs_registros.filter(maquina_id=m_id_int)
            qs_manutencoes = qs_manutencoes.filter(registro__maquina_id=m_id_int)
        except ValueError:
            pass
            
    if turno_id:
        try:
            t_id_int = int(turno_id)
            qs_registros = qs_registros.filter(turno_coating__regra_id=t_id_int)
            qs_manutencoes = qs_manutencoes.filter(registro__turno_coating__regra_id=t_id_int)
        except ValueError:
            pass

    for valor, campo in (
        (filtro_tratamento, 'tratamento_id'),
        (filtro_preparacao, 'preparacao_id'),
        (filtro_montagem, 'montagem_id'),
    ):
        if valor.isdigit():
            qs_registros = qs_registros.filter(**{campo: int(valor)})
            qs_manutencoes = qs_manutencoes.filter(**{f'registro__{campo}': int(valor)})

    maquinas_ids = RegistroCoating.objects.values_list('maquina_id', flat=True).order_by().distinct()
    maquinas = Maquina.objects.filter(id__in=maquinas_ids).order_by('codigo')
    if not maquinas.exists():
        maquinas = Maquina.objects.filter(status=True).order_by('codigo')

    turnos_disponiveis = RegraTurnoCoating.objects.filter(ativo=True).order_by('hora_inicio')
    if not turnos_disponiveis.exists():
        turnos_disponiveis = RegraTurnoCoating.objects.all().order_by('hora_inicio')
    
    # Período display
    if periodo == '1':
        periodo_display = "Hoje"
    elif periodo == '7':
        periodo_display = "Últimos 7 dias"
    elif periodo == '15':
        periodo_display = "Últimos 15 dias"
    elif periodo == '30':
        periodo_display = "Últimos 30 dias"
    elif periodo == 'mes':
        periodo_display = "Este Mês"
    elif periodo == 'ano':
        periodo_display = "Este Ano"
    else:
        periodo_display = f"{inicio.strftime('%d/%m/%Y')} até {fim.strftime('%d/%m/%Y')}"
        
    if apenas_dias_uteis:
        periodo_display += " (Seg a Sex)"
    elif apenas_fim_semana:
        periodo_display += " (Sáb-Dom)"
    
    # KPI 1: Total Lotes
    total_lotes = qs_registros.count() * 0.5
    if total_lotes.is_integer():
        total_lotes = int(total_lotes)
    
    # KPI 2: Maquina mais produtiva
    maquina_counts = qs_registros.values('maquina__codigo').annotate(total=Count('id')).order_by('-total')
    maq_mais_produtiva = maquina_counts.first()['maquina__codigo'] if maquina_counts else 'N/A'
    
    # KPI 3 e 4: Tempos Médios
    tempos = qs_registros.filter(hora_entrada__isnull=False, hora_saida__isnull=False).aggregate(
        rodando=Avg(
            ExpressionWrapper(
                F('hora_saida') - F('hora_entrada'),
                output_field=DurationField()
            )
        )
    )
    avg_rodando = tempos['rodando']
    if avg_rodando:
        t_sec = int(avg_rodando.total_seconds())
        avg_rodando_str = f"{t_sec // 3600:02d}:{(t_sec % 3600) // 60:02d}:{t_sec % 60:02d}"
    else:
        avg_rodando_str = '00:00:00'
    
    registros_ord = qs_registros.order_by('maquina_id', 'turno_coating__data', 'hora_entrada')
    tempos_parados = []
    last_saida = {}
    for r in registros_ord:
        if not r.hora_entrada or not r.hora_saida:
            continue
        key = (r.maquina_id, r.turno_coating.data)
        if key in last_saida:
            dt_entrada = r.hora_entrada
            dt_saida_ant = last_saida[key]
            if dt_entrada > dt_saida_ant:
                tempos_parados.append((dt_entrada - dt_saida_ant).total_seconds())
        last_saida[key] = r.hora_saida
        
    if tempos_parados:
        avg_parado_sec = int(sum(tempos_parados) / len(tempos_parados))
        avg_parado_str = f"{avg_parado_sec // 3600:02d}:{(avg_parado_sec % 3600) // 60:02d}:{avg_parado_sec % 60:02d}"
    else:
        avg_parado_str = '00:00:00'
        
    # Charts Data Preparation
    def get_week_label(d):
        start = d - timedelta(days=d.weekday())
        end = start + timedelta(days=6)
        return f"{start.strftime('%d/%m')} - {end.strftime('%d/%m')}"
        
    def get_month_label(d):
        meses = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez']
        return f"{meses[d.month - 1]}/{d.year}"

    # Group days into weeks and months for labels
    labels_dia = [d.strftime('%d/%m') for d in dias]
    
    weeks_dict = {}
    months_dict = {}
    for d in dias:
        w_lbl = get_week_label(d)
        if w_lbl not in weeks_dict:
            weeks_dict[w_lbl] = []
        weeks_dict[w_lbl].append(d)
        
        m_lbl = get_month_label(d)
        if m_lbl not in months_dict:
            months_dict[m_lbl] = []
        months_dict[m_lbl].append(d)
        
    labels_sem = list(weeks_dict.keys())
    labels_mes = list(months_dict.keys())

    tratamentos_db = qs_registros.values('tratamento__nome', 'tratamento__cor').order_by().distinct()
    
    datasets_dia = []
    datasets_sem = []
    datasets_mes = []
    
    default_colors = ['#0d6efd', '#198754', '#ffc107', '#dc3545', '#6f42c1', '#fd7e14', '#0dcaf0', '#6c757d']
    
    # Uma única consulta agrupada por (tratamento, dia) em vez de uma contagem
    # por tratamento × dia/semana/mês (dezenas de consultas por requisição).
    registros_por_trat_dia = {}
    for row in qs_registros.values('tratamento__nome', 'turno_coating__data').annotate(n=Count('id')).order_by():
        por_dia_trat = registros_por_trat_dia.setdefault(row['tratamento__nome'], {})
        por_dia_trat[row['turno_coating__data']] = por_dia_trat.get(row['turno_coating__data'], 0) + row['n']

    def _meio_lote(total):
        c = total * 0.5
        return c if not c.is_integer() else int(c)

    for i, trat in enumerate(tratamentos_db):
        trat_nome = trat['tratamento__nome']
        trat_cor = trat['tratamento__cor'] or default_colors[i % len(default_colors)]
        trat_label = trat_nome if trat_nome else 'Sem Tratamento'
        por_dia_trat = registros_por_trat_dia.get(trat_nome, {})

        data_dia = [_meio_lote(por_dia_trat.get(d, 0)) for d in dias]
        data_sem = [_meio_lote(sum(por_dia_trat.get(d, 0) for d in w_dias)) for w_dias in weeks_dict.values()]
        data_mes = [_meio_lote(sum(por_dia_trat.get(d, 0) for d in m_dias)) for m_dias in months_dict.values()]
            
        base_dataset = {
            'label': trat_label,
            'backgroundColor': trat_cor,
            'borderColor': trat_cor,
            'borderWidth': 1
        }
        
        datasets_dia.append({**base_dataset, 'data': data_dia})
        datasets_sem.append({**base_dataset, 'data': data_sem, 'type': 'line', 'tension': 0.3, 'fill': False})
        datasets_mes.append({**base_dataset, 'data': data_mes, 'type': 'bar'})

    # Visualizações alternativas: por máquina e por máquina + tratamento
    contagem_chart = {}
    for row in qs_registros.values(
        'maquina__codigo', 'tratamento__nome', 'tratamento__cor', 'turno_coating__data'
    ).annotate(n=Count('id')).order_by():
        chave = (
            row['maquina__codigo'] or 'Sem Máquina',
            row['tratamento__nome'] or 'Sem Tratamento',
            row['tratamento__cor'],
        )
        por_dia = contagem_chart.setdefault(chave, {})
        por_dia[row['turno_coating__data']] = por_dia.get(row['turno_coating__data'], 0) + row['n']

    def _lotes(total_registros):
        v = total_registros * 0.5
        return int(v) if v.is_integer() else v

    def _serie_periodos(por_dia):
        return {
            'dia': [_lotes(por_dia.get(d, 0)) for d in dias],
            'sem': [_lotes(sum(por_dia.get(d, 0) for d in w)) for w in weeks_dict.values()],
            'mes': [_lotes(sum(por_dia.get(d, 0) for d in m)) for m in months_dict.values()],
        }

    maquinas_chart = sorted({c[0] for c in contagem_chart})
    cores_maquina = ['#0d6efd', '#fd7e14', '#198754', '#6f42c1', '#dc3545', '#0dcaf0', '#ffc107', '#d63384', '#20c997', '#6c757d']
    datasets_maq = {'dia': [], 'sem': [], 'mes': []}
    datasets_maq_trat = {'dia': [], 'sem': [], 'mes': []}

    for i, maq in enumerate(maquinas_chart):
        cor_maq = cores_maquina[i % len(cores_maquina)]
        total_maq = {}
        for (m, _t, _c), por_dia in contagem_chart.items():
            if m == maq:
                for d, n in por_dia.items():
                    total_maq[d] = total_maq.get(d, 0) + n
        for per, data in _serie_periodos(total_maq).items():
            datasets_maq[per].append({
                'label': maq, 'data': data, 'backgroundColor': cor_maq,
                'borderColor': cor_maq, 'borderWidth': 1,
            })

    for (maq, trat, cor), por_dia in sorted(contagem_chart.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        cor = cor or default_colors[len(datasets_maq_trat['dia']) % len(default_colors)]
        for per, data in _serie_periodos(por_dia).items():
            datasets_maq_trat[per].append({
                'label': f'{maq} - {trat}', 'data': data, 'backgroundColor': cor,
                'borderColor': cor, 'borderWidth': 1, 'stack': maq, 'stackLabel': maq,
            })

    # Manutenções (Doughnut - Realizados vs Pendentes no Período)
    ciclos_ativos =CicloManutencaoCoating.objects.filter(ativo=True)
    
    total_lotes_periodo = qs_registros.count() * 0.5
    
    realizados_total = qs_manutencoes.count()
    esperado_total = 0
    
    qtd_maquinas = qs_registros.values('maquina_id').distinct().count() or 1
    dias_base_count = len(dias) or 1
    
    for ciclo in ciclos_ativos:
        if ciclo.criterio == 'LOTES' and ciclo.limite_lotes:
            esperado_total += (total_lotes_periodo / ciclo.limite_lotes) * qtd_maquinas
        elif ciclo.criterio == 'DIAS' and ciclo.limite_lotes:
            esperado_total += (dias_base_count / ciclo.limite_lotes) * qtd_maquinas
        elif ciclo.criterio == 'DIARIO':
            esperado_total += (dias_base_count / 1) * qtd_maquinas
        elif ciclo.criterio == 'SEMANAL':
            esperado_total += (dias_base_count / 7) * qtd_maquinas
        elif ciclo.criterio == 'QUINZENAL':
            esperado_total += (dias_base_count / 15) * qtd_maquinas
        elif ciclo.criterio == 'MENSAL':
            esperado_total += (dias_base_count / 30) * qtd_maquinas
            
    esperado_total = max(int(esperado_total), 1)
    pendentes_total = max(esperado_total - realizados_total, 0)
    
    manut_datasets_dia = [{
        'data': [realizados_total, pendentes_total],
        'backgroundColor': ['#198754', '#dc3545'],
        'borderWidth': 0
    }]
    manut_datasets_sem = manut_datasets_dia
    manut_datasets_mes = manut_datasets_dia
    
    # Grid Analítico de Produção
    def format_timedelta(td):
        if not td: return '00:00:00'
        total_seconds = int(td.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    grid_raw = qs_registros.filter(hora_entrada__isnull=False, hora_saida__isnull=False).select_related(
        'turno_coating', 'maquina', 'turno_coating__regra'
    ).prefetch_related(
        'manutencoes', 'manutencoes__ciclo'
    ).order_by('turno_coating__data', 'maquina__codigo', 'turno_coating__regra__nome', 'hora_entrada', 'id')

    # Agrupar registros por turno/maquina
    from collections import defaultdict
    
    groups = defaultdict(list)
    for reg in grid_raw:
        regra_nome = reg.turno_coating.regra.nome if reg.turno_coating and reg.turno_coating.regra else 'Sem Turno'
        key = (reg.turno_coating.data, reg.maquina.codigo, regra_nome)
        groups[key].append(reg)

    grid_rows = []
    sorted_keys = sorted(groups.keys(), key=lambda x: (x[0], x[1], x[2]), reverse=True)

    for key in sorted_keys:
        data, maquina, turno = key
        lista_regs = groups[key]
        
        rodando_sec_total = 0.0
        parada_sec_total = 0.0
        lotes_set = set()
        detalhes_lotes = []
        
        # 1. Normalizar horarios
        for reg in lista_regs:
            reg.hora_entrada_dt = reg.hora_entrada
            reg.hora_saida_dt = reg.hora_saida
            
            if reg.hora_entrada_dt and timezone.is_aware(reg.hora_entrada_dt):
                reg.hora_entrada_dt = timezone.localtime(reg.hora_entrada_dt).replace(tzinfo=None)
            if reg.hora_saida_dt and timezone.is_aware(reg.hora_saida_dt):
                reg.hora_saida_dt = timezone.localtime(reg.hora_saida_dt).replace(tzinfo=None)
                
            if isinstance(reg.hora_entrada_dt, time):
                reg.hora_entrada_dt = datetime.combine(reg.turno_coating.data, reg.hora_entrada_dt)
            if isinstance(reg.hora_saida_dt, time):
                reg.hora_saida_dt = datetime.combine(reg.turno_coating.data, reg.hora_saida_dt)
                
            reg.hora_inicio_turno = None
            reg.hora_fim_turno = None
            if reg.turno_coating and reg.turno_coating.regra:
                if reg.turno_coating.regra.hora_inicio:
                    reg.hora_inicio_turno = datetime.combine(reg.turno_coating.data, reg.turno_coating.regra.hora_inicio)
                if reg.turno_coating.regra.hora_fim:
                    reg.hora_fim_turno = datetime.combine(reg.turno_coating.data, reg.turno_coating.regra.hora_fim)
            
            if reg.hora_inicio_turno and reg.hora_fim_turno:
                if reg.turno_coating.regra.hora_fim < reg.turno_coating.regra.hora_inicio:
                    reg.hora_fim_turno += timedelta(days=1)
                    
            if reg.hora_entrada_dt and reg.hora_saida_dt:
                diff = (reg.hora_saida_dt - reg.hora_entrada_dt).total_seconds()
                reg.tempo_rodando_sec = max(0, diff)
            else:
                reg.tempo_rodando_sec = 0

        # 2. Calcular gaps
        for i, reg in enumerate(lista_regs):
            td_parado_sec = 0
            motivo_gap = ""
            
            if i == 0 and reg.hora_entrada_dt and reg.hora_inicio_turno:
                if reg.hora_entrada_dt > reg.hora_inicio_turno:
                    td_parado_sec += (reg.hora_entrada_dt - reg.hora_inicio_turno).total_seconds()
                    motivo_gap += f"Abertura de Turno ({reg.hora_inicio_turno.strftime('%H:%M')})"
                    
            if reg.hora_saida_dt:
                if i < len(lista_regs) - 1:
                    prox_reg = lista_regs[i+1]
                    if prox_reg.hora_entrada_dt and prox_reg.hora_entrada_dt > reg.hora_saida_dt:
                        td_parado_sec += (prox_reg.hora_entrada_dt - reg.hora_saida_dt).total_seconds()
                        if motivo_gap: motivo_gap += " e "
                        motivo_gap += "Até Próxima Entrada"
                else:
                    if reg.hora_fim_turno and reg.hora_fim_turno > reg.hora_saida_dt:
                        td_parado_sec += (reg.hora_fim_turno - reg.hora_saida_dt).total_seconds()
                        if motivo_gap: motivo_gap += " e "
                        motivo_gap += f"Até Fim do Turno ({reg.hora_fim_turno.strftime('%H:%M')})"
                        
            td_parado_sec = max(0, td_parado_sec)
            reg.tempo_parado_sec = td_parado_sec
            
            lotes_set.add(reg.lote)
            
            manuts = list(reg.manutencoes.all())  # já vem de prefetch_related('manutencoes__ciclo')
            manutencao_str = ", ".join([m.ciclo.nome for m in manuts]) if manuts else "Não"
            manutencao_count = len(manuts)
            
            limpezas_list = [m.ciclo.nome for m in manuts if getattr(m.ciclo, 'tipo', '') == 'limpeza']
            trocas_list = [m.ciclo.nome for m in manuts if getattr(m.ciclo, 'tipo', '') == 'troca']
            verif_list = [m.ciclo.nome for m in manuts if getattr(m.ciclo, 'tipo', '') == 'verificacao']

            obs_text = reg.observacao if reg.observacao and str(reg.observacao).strip() != 'None' else ''
            
            detalhes_lotes.append({
                'id': reg.id,
                'lote': reg.lote,
                'lado': reg.lado,
                'maquina_id': reg.maquina_id,
                'tratamento_id': reg.tratamento_id,
                'hora_entrada_raw': reg.hora_entrada.strftime('%Y-%m-%dT%H:%M') if reg.hora_entrada else '',
                'hora_saida_raw': reg.hora_saida.strftime('%Y-%m-%dT%H:%M') if reg.hora_saida else '',
                'preparacao_id': reg.preparacao_id or '',
                'montagem_id': reg.montagem_id or '',
                'entrada': reg.hora_entrada_dt.strftime('%H:%M') if reg.hora_entrada_dt else '-',
                'saida': reg.hora_saida_dt.strftime('%H:%M') if reg.hora_saida_dt else '-',
                'rodando': format_timedelta(timedelta(seconds=reg.tempo_rodando_sec)),
                'parado': format_timedelta(timedelta(seconds=reg.tempo_parado_sec)),
                'motivo_gap': motivo_gap if motivo_gap else '-',
                'manutencao': manutencao_str,
                'manutencao_count': manutencao_count,
                'limpezas': limpezas_list,
                'trocas': trocas_list,
                'verificacoes': verif_list,
                'observacao': obs_text
            })

        lotes_processed = set()
        for reg in lista_regs:
            if reg.lote not in lotes_processed:
                rodando_sec_total += reg.tempo_rodando_sec
                lotes_processed.add(reg.lote)
            parada_sec_total += reg.tempo_parado_sec

        detalhes_json = json.dumps(detalhes_lotes)

        grid_lotes = len(lista_regs) * 0.5
        
        grid_rows.append({
            'data': data.strftime('%d/%m/%Y'),
            'maquina': maquina,
            'turno': turno,
            'lotes': grid_lotes if not grid_lotes.is_integer() else int(grid_lotes),
            'horas_rodando': format_timedelta(timedelta(seconds=rodando_sec_total)),
            'horas_parada': format_timedelta(timedelta(seconds=parada_sec_total)),
            'raw_sec_rodando': rodando_sec_total,
            'raw_sec_parada': parada_sec_total,
            'detalhes_json': detalhes_json
        })

    # Agrupar para o Grid Analítico de KPI com Subtotais
    kpi_agrupados = {}
    for row in grid_rows:
        maq_nome = row['maquina'].codigo if hasattr(row['maquina'], 'codigo') else str(row['maquina'])
        tur_nome = str(row['turno'])
        key = (maq_nome, tur_nome)
        if key not in kpi_agrupados:
            kpi_agrupados[key] = {
                'maquina': maq_nome,
                'turno': tur_nome,
                'datas': set(),
                'total_lotes': 0,
                'total_sec_rodando': 0,
                'total_sec_parada': 0,
            }
        
        kpi_agrupados[key]['datas'].add(row['data'])
        kpi_agrupados[key]['total_lotes'] += row['lotes']
        kpi_agrupados[key]['total_sec_rodando'] += row['raw_sec_rodando']
        kpi_agrupados[key]['total_sec_parada'] += row['raw_sec_parada']

    # 1. Estruturar Grupos por Máquina com Subtotal
    maq_chaves = sorted(list(set(k[0] for k in kpi_agrupados.keys())))
    kpi_grupos_maq = []
    
    for maq in maq_chaves:
        itens = []
        sub_lotes = 0
        sub_sec_rodando = 0
        sub_sec_parada = 0
        soma_med_dia_rod = 0
        
        turnos_da_maq = sorted([k for k in kpi_agrupados.keys() if k[0] == maq], key=lambda x: x[1])
        for key in turnos_da_maq:
            kpi = kpi_agrupados[key]
            tot_l = kpi['total_lotes']
            dias_op = len(kpi['datas'])
            
            med_dia_rod = kpi['total_sec_rodando'] / dias_op if dias_op > 0 else 0
            med_lot_rod = kpi['total_sec_rodando'] / tot_l if tot_l > 0 else 0
            med_lot_par = kpi['total_sec_parada'] / tot_l if tot_l > 0 else 0
            
            sub_lotes += tot_l
            sub_sec_rodando += kpi['total_sec_rodando']
            sub_sec_parada += kpi['total_sec_parada']
            soma_med_dia_rod += med_dia_rod
            
            itens.append({
                'maquina': maq,
                'turno': kpi['turno'],
                'total_lotes': tot_l if not isinstance(tot_l, float) or not tot_l.is_integer() else int(tot_l),
                'media_dia_rodando': format_timedelta(timedelta(seconds=med_dia_rod)),
                'media_lote_rodando': format_timedelta(timedelta(seconds=med_lot_rod)),
                'media_lote_parada': format_timedelta(timedelta(seconds=med_lot_par)),
            })
            
        sub_count = len(itens)
        sub_med_dia_rod = soma_med_dia_rod / sub_count if sub_count > 0 else 0
        sub_med_lot_rod = sub_sec_rodando / sub_lotes if sub_lotes > 0 else 0
        sub_med_lot_par = sub_sec_parada / sub_lotes if sub_lotes > 0 else 0
        
        subtotal = {
            'titulo': f'Subtotal {maq}',
            'total_lotes': sub_lotes if not isinstance(sub_lotes, float) or not sub_lotes.is_integer() else int(sub_lotes),
            'media_dia_rodando': format_timedelta(timedelta(seconds=sub_med_dia_rod)),
            'media_lote_rodando': format_timedelta(timedelta(seconds=sub_med_lot_rod)),
            'media_lote_parada': format_timedelta(timedelta(seconds=sub_med_lot_par)),
        }
        
        kpi_grupos_maq.append({
            'grupo': maq,
            'itens': itens,
            'subtotal': subtotal
        })

    # 2. Estruturar Grupos por Turno com Subtotal
    turno_chaves = sorted(list(set(k[1] for k in kpi_agrupados.keys())))
    kpi_grupos_turno = []
    
    for tur in turno_chaves:
        itens = []
        sub_lotes = 0
        sub_sec_rodando = 0
        sub_sec_parada = 0
        soma_med_dia_rod = 0
        
        maqs_do_turno = sorted([k for k in kpi_agrupados.keys() if k[1] == tur], key=lambda x: x[0])
        for key in maqs_do_turno:
            kpi = kpi_agrupados[key]
            tot_l = kpi['total_lotes']
            dias_op = len(kpi['datas'])
            
            med_dia_rod = kpi['total_sec_rodando'] / dias_op if dias_op > 0 else 0
            med_lot_rod = kpi['total_sec_rodando'] / tot_l if tot_l > 0 else 0
            med_lot_par = kpi['total_sec_parada'] / tot_l if tot_l > 0 else 0
            
            sub_lotes += tot_l
            sub_sec_rodando += kpi['total_sec_rodando']
            sub_sec_parada += kpi['total_sec_parada']
            soma_med_dia_rod += med_dia_rod
            
            itens.append({
                'turno': tur,
                'maquina': kpi['maquina'],
                'total_lotes': tot_l if not isinstance(tot_l, float) or not tot_l.is_integer() else int(tot_l),
                'media_dia_rodando': format_timedelta(timedelta(seconds=med_dia_rod)),
                'media_lote_rodando': format_timedelta(timedelta(seconds=med_lot_rod)),
                'media_lote_parada': format_timedelta(timedelta(seconds=med_lot_par)),
            })
            
        sub_count = len(itens)
        sub_med_dia_rod = soma_med_dia_rod / sub_count if sub_count > 0 else 0
        sub_med_lot_rod = sub_sec_rodando / sub_lotes if sub_lotes > 0 else 0
        sub_med_lot_par = sub_sec_parada / sub_lotes if sub_lotes > 0 else 0
        
        subtotal = {
            'titulo': f'Subtotal {tur}',
            'total_lotes': sub_lotes if not isinstance(sub_lotes, float) or not sub_lotes.is_integer() else int(sub_lotes),
            'media_dia_rodando': format_timedelta(timedelta(seconds=sub_med_dia_rod)),
            'media_lote_rodando': format_timedelta(timedelta(seconds=sub_med_lot_rod)),
            'media_lote_parada': format_timedelta(timedelta(seconds=sub_med_lot_par)),
        }
        
        kpi_grupos_turno.append({
            'grupo': tur,
            'itens': itens,
            'subtotal': subtotal
        })

    # 3. Total Geral
    total_lotes_geral = 0
    total_sec_rodando_geral = 0
    total_sec_parada_geral = 0
    soma_med_dia_rod_geral = 0

    for kpi in kpi_agrupados.values():
        tot_l = kpi['total_lotes']
        dias_op = len(kpi['datas'])
        med_dia = kpi['total_sec_rodando'] / dias_op if dias_op > 0 else 0

        total_lotes_geral += tot_l
        total_sec_rodando_geral += kpi['total_sec_rodando']
        total_sec_parada_geral += kpi['total_sec_parada']
        soma_med_dia_rod_geral += med_dia

    total_itens_geral = len(kpi_agrupados)
    med_dia_rod_geral = soma_med_dia_rod_geral / total_itens_geral if total_itens_geral > 0 else 0
    med_lot_rod_geral = total_sec_rodando_geral / total_lotes_geral if total_lotes_geral > 0 else 0
    med_lot_par_geral = total_sec_parada_geral / total_lotes_geral if total_lotes_geral > 0 else 0

    kpi_total_geral = {
        'titulo': 'TOTAL GERAL',
        'total_lotes': total_lotes_geral if not isinstance(total_lotes_geral, float) or not total_lotes_geral.is_integer() else int(total_lotes_geral),
        'media_dia_rodando': format_timedelta(timedelta(seconds=med_dia_rod_geral)),
        'media_lote_rodando': format_timedelta(timedelta(seconds=med_lot_rod_geral)),
        'media_lote_parada': format_timedelta(timedelta(seconds=med_lot_par_geral)),
    }

    tratamentos = TratamentoAntiReflexo.objects.filter(ativo=True).order_by('nome')
    equipe = EquipeCoating.objects.filter(colaborador__is_active=True).select_related('colaborador').order_by('colaborador__nome_completo')

    meses_pt = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
    competencias_opcoes = [
        {'valor': f'{d.year}-{d.month:02d}', 'rotulo': f'{meses_pt[d.month - 1]}/{d.year}'}
        for d in TurnoCoating.objects.dates('data', 'month', order='DESC')
    ]
    if inicio_comp:
        periodo_display = f'{meses_pt[inicio_comp.month - 1]}/{inicio_comp.year}'
        if apenas_dias_uteis:
            periodo_display += " (Seg a Sex)"
        elif apenas_fim_semana:
            periodo_display += " (Sáb-Dom)"
    todos_registros = RegistroCoating.objects.all()

    return render(request, "laboratorio/dashboard_coating.html", {
        "competencia": competencia,
        "competencias_opcoes": competencias_opcoes,
        "tratamento_selecionado": int(filtro_tratamento) if filtro_tratamento.isdigit() else "",
        "preparacao_selecionada": int(filtro_preparacao) if filtro_preparacao.isdigit() else "",
        "montagem_selecionada": int(filtro_montagem) if filtro_montagem.isdigit() else "",
        "preparacao_opcoes": Colaborador.objects.filter(
            id__in=todos_registros.exclude(preparacao__isnull=True).values('preparacao_id')
        ).order_by('nome_completo'),
        "montagem_opcoes": Colaborador.objects.filter(
            id__in=todos_registros.exclude(montagem__isnull=True).values('montagem_id')
        ).order_by('nome_completo'),
        "kpi_grupos_maq": kpi_grupos_maq,
        "kpi_grupos_turno": kpi_grupos_turno,
        "kpi_total_geral": kpi_total_geral,
        "maquinas": maquinas,
        "maquina_selecionada": int(maquina_id) if maquina_id and maquina_id.isdigit() else "",
        "turnos_disponiveis": turnos_disponiveis,
        "turno_selecionado": int(turno_id) if turno_id and turno_id.isdigit() else "",
        "tratamentos": tratamentos,
        "equipe": equipe,
        "periodo": periodo,
        "periodo_display": periodo_display,
        "data_de": inicio.strftime('%Y-%m-%d'),
        "data_ate": fim.strftime('%Y-%m-%d'),
        "apenas_dias_uteis": apenas_dias_uteis,
        "apenas_fim_semana": apenas_fim_semana,
        "total_lotes": total_lotes,
        "maq_mais_produtiva": maq_mais_produtiva,
        "avg_rodando": avg_rodando_str,
        "avg_parado": avg_parado_str,
        "datasets_maq_json": json.dumps(datasets_maq),
        "datasets_maq_trat_json": json.dumps(datasets_maq_trat),
        "labels_dia": json.dumps(labels_dia),
        "labels_sem": json.dumps(labels_sem),
        "labels_mes": json.dumps(labels_mes),
        "datasets_dia": json.dumps(datasets_dia),
        "datasets_sem": json.dumps(datasets_sem),
        "datasets_mes": json.dumps(datasets_mes),
        "manut_datasets_dia": json.dumps(manut_datasets_dia),
        "manut_realizadas": realizados_total,
        "manut_pendentes": pendentes_total,
        "manut_datasets_sem": json.dumps(manut_datasets_sem),
        "manut_datasets_mes": json.dumps(manut_datasets_mes),
        "grid_rows": grid_rows,
        "kpi_grupos_maq": kpi_grupos_maq,
        "kpi_grupos_turno": kpi_grupos_turno,
    })

@login_required
@nav_permission_required('core.nav_laboratorio_coating_importacao')
def baixar_modelo_importacao_coating(request):
    from shared import planilha as pd
    import io
    
    df = pd.DataFrame([
        ['24/07/2026', 'TURNO 01', 'DLX1200', '1', 'BLUE CUT', 'CC', 'Atraso na liberação'],
        ['24/07/2026', 'TURNO 01', 'DLX1200', '1', 'BLUE CUT', 'CX', ''],
    ], columns=['Data (DD/MM/YYYY)', 'Turno', 'Maquina', 'Lote', 'Tratamento', 'Lado', 'Observacao'])
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Lotes')
    
    response = HttpResponse(
        output.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename=Modelo_Importacao_Lotes.xlsx'
    return response

@login_required
@require_POST
@nav_permission_required('core.nav_laboratorio_coating_importacao')
def importar_lotes_coating(request):
    from shared import planilha as pd
    from django.db import transaction
    
    if 'arquivo' not in request.FILES:
        messages.error(request, 'Nenhum arquivo selecionado.')
        return redirect('laboratorio:coating_painel')
        
    arquivo = request.FILES['arquivo']
    try:
        if arquivo.name.endswith('.csv'):
            df = pd.read_csv(arquivo, sep=';', encoding='latin1')
        else:
            df = pd.read_excel(arquivo)
            
        lotes_criados = 0
        erros = []
        
        with transaction.atomic():
            for index, row in df.iterrows():
                try:
                    data_str = str(row.get('Data (DD/MM/YYYY)', '')).strip()
                    turno_nome = str(row.get('Turno', '')).strip()
                    maq_nome = str(row.get('Maquina', '')).strip()
                    lote_val = str(row.get('Lote', '')).strip()
                    trat_nome = str(row.get('Tratamento', '')).strip()
                    lado_val = str(row.get('Lado', '')).strip().upper()
                    obs_val = str(row.get('Observacao', '')).strip()
                    
                    if obs_val == 'nan' or obs_val.lower() == 'none':
                        obs_val = ''
                        
                    if not (data_str and turno_nome and maq_nome and lote_val and trat_nome and lado_val):
                        continue # Pula linha vazia
                        
                    # Conversões
                    data_obj = datetime.strptime(data_str.split(' ')[0], '%d/%m/%Y').date()
                    
                    # Buscar Turno (cria Registro de Turno se nao existir para a data)
                    regra_turno = RegraTurnoCoating.objects.filter(nome__iexact=turno_nome).first()
                    if not regra_turno:
                        raise ValueError(f"Turno '{turno_nome}' não encontrado.")
                        
                    turno_obj, _ = TurnoCoating.objects.get_or_create(
                        data=data_obj,
                        regra=regra_turno,
                        defaults={'aberto': False}
                    )
                    
                    # Máquina
                    maquina = Maquina.objects.filter(nome__iexact=maq_nome, setor__nome__iexact='COATING').first()
                    if not maquina:
                        raise ValueError(f"Máquina '{maq_nome}' não encontrada no setor Coating.")
                        
                    # Tratamento
                    tratamento = TratamentoAntiReflexo.objects.filter(nome__iexact=trat_nome).first()
                    if not tratamento:
                        raise ValueError(f"Tratamento '{trat_nome}' não encontrado.")
                        
                    # Cria ou atualiza
                    registro, created = RegistroCoating.objects.update_or_create(
                        turno_coating=turno_obj,
                        maquina=maquina,
                        lote=int(lote_val),
                        lado=lado_val,
                        defaults={
                            'tratamento': tratamento,
                            'observacao': obs_val if obs_val else None
                        }
                    )
                    if created:
                        lotes_criados += 1
                        
                except Exception as row_e:
                    erros.append(f"Linha {index + 2}: {str(row_e)}")
                    
        if erros:
            messages.warning(request, f"Importação concluída com {len(erros)} erros. Lotes criados: {lotes_criados}. Detalhes: {', '.join(erros[:5])}...")
        else:
            messages.success(request, f"Importação concluída com sucesso! {lotes_criados} registros criados.")
            
    except Exception as e:
        messages.error(request, f"Erro fatal ao processar o arquivo: {str(e)}")
        
    return redirect('laboratorio:coating_painel')

@login_required
def api_verificar_lote_coating(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    lote_str = request.GET.get('lote', '').strip()
    if not lote_str:
        return JsonResponse({'exists': False})
    try:
        lote_num = int(lote_str)
        exists = RegistroCoating.objects.filter(lote=lote_num).exists()
        return JsonResponse({'exists': exists})
    except ValueError:
        return JsonResponse({'exists': False})


# ==============================================================================
# TMS - TEMPOS E MOVIMENTOS / PREVISÃO DE PRODUÇÃO & ANÁLISE DE GARGALOS
# ==============================================================================

@login_required
def tms_dashboard(request):
    """
    Cockpit Principal do TMS: visualização do fluxo, identificação do gargalo,
    gráficos de balanceamento e calculadora de previsão de produção interativa.
    """
    fluxos = FluxoProcessoTMS.objects.filter(ativo=True).order_by("nome")
    
    # Se não houver fluxos ativos, buscar todos os cadastrados
    if not fluxos.exists():
        fluxos = FluxoProcessoTMS.objects.all().order_by("nome")
    
    fluxo_id = request.GET.get("fluxo_id")
    fluxo_selecionado = None

    if fluxo_id:
        fluxo_selecionado = FluxoProcessoTMS.objects.filter(id=fluxo_id).first()
    
    if not fluxo_selecionado and fluxos.exists():
        fluxo_selecionado = fluxos.first()

    metricas = None
    previsao_exemplo = None

    if fluxo_selecionado:
        metricas = fluxo_selecionado.calcular_metricas()
        # Previsão padrão de 500 peças
        demanda_padrao = float(request.GET.get("demanda", 500))
        tipo_unidade_padrao = request.GET.get("tipo_unidade", fluxo_selecionado.unidade_medida)
        previsao_exemplo = fluxo_selecionado.simular_previsao(
            demanda_unidades=demanda_padrao,
            tipo_unidade=tipo_unidade_padrao
        )

    context = {
        "fluxos": fluxos,
        "fluxo_selecionado": fluxo_selecionado,
        "metricas": metricas,
        "previsao_exemplo": previsao_exemplo,
        "metricas_json": json.dumps(metricas) if metricas else "null",
    }
    return render(request, "laboratorio/tms_dashboard.html", context)


@login_required
def api_tms_simular(request):
    """
    Endpoint AJAX para cálculo em tempo real de Previsão de Produção,
    detecção de Gargalos e simulação 'What-If' com ajustes nos postos/tempos.
    """
    if request.method not in ["GET", "POST"]:
        return JsonResponse({"error": "Método não permitido"}, status=405)

    if request.method == "POST":
        try:
            data = json.loads(request.body or "{}")
        except Exception:
            data = request.POST.dict()
    else:
        data = request.GET.dict()

    fluxo_id = data.get("fluxo_id")
    fluxo = get_object_or_404(FluxoProcessoTMS, id=fluxo_id)

    demanda = float(data.get("demanda") or 0.0)
    tipo_unidade = data.get("tipo_unidade") or fluxo.unidade_medida
    horas_dia = float(data.get("horas_dia") or fluxo.horas_trabalho_dia or 8.8)
    etapas_override = data.get("etapas_override") or {}

    # Se etapas_override vier como string JSON
    if isinstance(etapas_override, str):
        try:
            etapas_override = json.loads(etapas_override)
        except Exception:
            etapas_override = {}

    resultado = fluxo.simular_previsao(
        demanda_unidades=demanda,
        tipo_unidade=tipo_unidade,
        horas_dia_simulada=horas_dia,
        etapas_override=etapas_override
    )

    return JsonResponse({"success": True, "resultado": resultado})


@login_required
def tms_fluxos_list(request):
    """Lista e gerenciamento de Linhas/Fluxos de Produção do TMS."""
    fluxos_qs = FluxoProcessoTMS.objects.all().prefetch_related("etapas")
    
    lista_fluxos = []
    for fl in fluxos_qs:
        m = fl.calcular_metricas()
        lista_fluxos.append({
            "obj": fl,
            "total_etapas": m["total_etapas"],
            "gargalo": m["gargalo"],
            "capacidade_dia_pecas": m["capacidade_maxima_dia_pecas"],
            "capacidade_dia_pares": m["capacidade_maxima_dia_pares"],
            "eficiencia_linha": m["eficiencia_balanceamento_pct"],
            "lead_time_min": m["lead_time_teorico_unitario_min"],
        })

    context = {
        "fluxos": lista_fluxos,
        "total_fluxos": len(lista_fluxos),
    }
    return render(request, "laboratorio/tms_fluxos_list.html", context)


@login_required
def tms_fluxo_create(request):
    """Criação de novo Fluxo de Produção TMS."""
    if request.method == "POST":
        form = FluxoProcessoTMSForm(request.POST)
        if form.is_valid():
            fluxo = form.save()
            messages.success(request, f"Fluxo '{fluxo.nome}' criado com sucesso!")
            return redirect("laboratorio:tms_etapas_list", fluxo_id=fluxo.id)
    else:
        form = FluxoProcessoTMSForm()

    return render(request, "laboratorio/tms_fluxo_form.html", {
        "form": form,
        "titulo": "Novo Fluxo de Produção TMS",
        "acao": "Criar Fluxo",
    })


@login_required
def tms_fluxo_update(request, pk):
    """Edição de Fluxo de Produção TMS."""
    fluxo = get_object_or_404(FluxoProcessoTMS, pk=pk)
    if request.method == "POST":
        form = FluxoProcessoTMSForm(request.POST, instance=fluxo)
        if form.is_valid():
            form.save()
            messages.success(request, f"Fluxo '{fluxo.nome}' atualizado com sucesso!")
            return redirect("laboratorio:tms_fluxos_list")
    else:
        form = FluxoProcessoTMSForm(instance=fluxo)

    return render(request, "laboratorio/tms_fluxo_form.html", {
        "form": form,
        "fluxo": fluxo,
        "titulo": f"Editar Fluxo: {fluxo.nome}",
        "acao": "Salvar Alterações",
    })


@login_required
@require_POST
def tms_fluxo_delete(request, pk):
    """Exclusão de Fluxo de Produção TMS."""
    fluxo = get_object_or_404(FluxoProcessoTMS, pk=pk)
    nome = fluxo.nome
    fluxo.delete()
    messages.success(request, f"Fluxo '{nome}' excluído com sucesso.")
    return redirect("laboratorio:tms_fluxos_list")


@login_required
@require_POST
def tms_fluxo_duplicar(request, pk):
    """Duplica um fluxo e todas as suas etapas (útil para simulações Kaizen)."""
    origem = get_object_or_404(FluxoProcessoTMS, pk=pk)
    
    novo_nome = f"{origem.nome} (Cópia)"
    contador = 1
    while FluxoProcessoTMS.objects.filter(nome=novo_nome).exists():
        contador += 1
        novo_nome = f"{origem.nome} (Cópia {contador})"

    novo_fluxo = FluxoProcessoTMS.objects.create(
        nome=novo_nome,
        codigo=f"{origem.codigo}-COP" if origem.codigo else "",
        descricao=f"Cópia criada a partir de '{origem.nome}'. {origem.descricao}",
        horas_trabalho_dia=origem.horas_trabalho_dia,
        dias_trabalho_mes=origem.dias_trabalho_mes,
        unidade_medida=origem.unidade_medida,
        fator_conversao_par=origem.fator_conversao_par,
        tamanho_padrao_lote=origem.tamanho_padrao_lote,
        ativo=origem.ativo,
    )

    for etapa in origem.etapas.all():
        EtapaProcessoTMS.objects.create(
            fluxo=novo_fluxo,
            ordem=etapa.ordem,
            nome=etapa.nome,
            codigo=etapa.codigo,
            tipo_posto=etapa.tipo_posto,
            maquina=etapa.maquina,
            tempo_ciclo_segundos=etapa.tempo_ciclo_segundos,
            tempo_setup_minutos=etapa.tempo_setup_minutos,
            postos_paralelos=etapa.postos_paralelos,
            eficiencia_oee=etapa.eficiencia_oee,
            perda_refugo_pct=etapa.perda_refugo_pct,
            observacoes=etapa.observacoes,
            ativo=etapa.ativo,
        )

    messages.success(request, f"Fluxo duplicado como '{novo_nome}' com {origem.etapas.count()} etapas.")
    return redirect("laboratorio:tms_etapas_list", fluxo_id=novo_fluxo.id)


@login_required
def tms_etapas_list(request, fluxo_id):
    """Listagem e configuração das etapas de um fluxo de produção específico."""
    fluxo = get_object_or_404(FluxoProcessoTMS, id=fluxo_id)
    metricas = fluxo.calcular_metricas()

    context = {
        "fluxo": fluxo,
        "metricas": metricas,
        "etapas": metricas["etapas"],
    }
    return render(request, "laboratorio/tms_etapas_list.html", context)


@login_required
def tms_etapa_create(request, fluxo_id):
    """Adiciona uma nova etapa a um fluxo de produção."""
    fluxo = get_object_or_404(FluxoProcessoTMS, id=fluxo_id)
    if request.method == "POST":
        form = EtapaProcessoTMSForm(request.POST, fluxo_id=fluxo.id, simples=True)
        if form.is_valid():
            etapa = form.save(commit=False)
            etapa.fluxo = fluxo
            etapa.save()
            messages.success(request, f"Etapa '{etapa.nome}' cadastrada com sucesso!")
            return redirect("laboratorio:tms_etapas_list", fluxo_id=fluxo.id)
    else:
        form = EtapaProcessoTMSForm(fluxo_id=fluxo.id, simples=True)

    return render(request, "laboratorio/tms_etapa_form.html", {
        "form": form,
        "fluxo": fluxo,
        "titulo": f"Nova Etapa - {fluxo.nome}",
        "acao": "Criar Etapa",
        "simples": True,
    })


@login_required
def tms_etapa_update(request, pk):
    """Edição de uma etapa de processo existente."""
    etapa = get_object_or_404(EtapaProcessoTMS, pk=pk)
    fluxo = etapa.fluxo
    if request.method == "POST":
        form = EtapaProcessoTMSForm(request.POST, instance=etapa)
        if form.is_valid():
            form.save()
            messages.success(request, f"Etapa '{etapa.nome}' atualizada com sucesso!")
            return redirect("laboratorio:tms_etapas_list", fluxo_id=fluxo.id)
    else:
        form = EtapaProcessoTMSForm(instance=etapa)

    return render(request, "laboratorio/tms_etapa_form.html", {
        "form": form,
        "etapa": etapa,
        "fluxo": fluxo,
        "titulo": f"Editar Etapa: {etapa.nome}",
        "acao": "Salvar Alterações",
    })


@login_required
@require_POST
def tms_etapa_delete(request, pk):
    """Exclusão de uma etapa de processo."""
    etapa = get_object_or_404(EtapaProcessoTMS, pk=pk)
    fluxo_id = etapa.fluxo_id
    nome = etapa.nome
    etapa.delete()
    messages.success(request, f"Etapa '{nome}' removida.")
    return redirect("laboratorio:tms_etapas_list", fluxo_id=fluxo_id)


@login_required
@require_POST
def api_tms_reordenar_etapas(request):
    """Reordena as etapas via AJAX (drag & drop ou botões)."""
    try:
        data = json.loads(request.body or "{}")
        ordem_ids = data.get("ordem_ids", [])
        for index, etapa_id in enumerate(ordem_ids, start=1):
            EtapaProcessoTMS.objects.filter(id=etapa_id).update(ordem=index)
        return JsonResponse({"success": True})
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)}, status=400)


@login_required
def tms_exportar_excel(request, fluxo_id):
    """Exporta o estudo completo de TMS e capacidade para planilha Excel."""
    from shared import planilha as pd

    fluxo = get_object_or_404(FluxoProcessoTMS, id=fluxo_id)
    metricas = fluxo.calcular_metricas()

    dados_etapas = []
    for e in metricas["etapas"]:
        dados_etapas.append({
            "Ordem": e["ordem"],
            "Etapa": e["nome"],
            "Código": e["codigo"] or "-",
            "Tipo de Posto": e["tipo_posto_display"],
            "Máquina": e["maquina_codigo"] or "-",
            "Tempo Ciclo (s)": e["tempo_ciclo_segundos"],
            "Setup (min)": e["tempo_setup_minutos"],
            "Postos Paralelos": e["postos_paralelos"],
            "Eficiência OEE (%)": f"{e['eficiencia_oee']}%",
            "Refugo (%)": f"{e['perda_refugo_pct']}%",
            "TC Efetivo (s)": e["tc_efetivo_segundos"],
            "Capacidade (Pçs/Hora)": e["capacidade_hora_pecas"],
            "Capacidade (Pçs/Dia)": e["capacidade_dia_pecas"],
            "Capacidade (Pares/Dia)": e["capacidade_dia_pares"],
            "Capacidade (Pçs/Mês)": e["capacidade_mes_pecas"],
            "Taxa de Utilização (%)": f"{e['utilizacao_pct']}%",
            "Status": "GARGALO (RESTRIÇÃO)" if e["is_gargalo"] else "Operacional",
        })

    df_etapas = pd.DataFrame(dados_etapas)

    # Resumo Geral
    df_resumo = pd.DataFrame([
        {"Indicador": "Linha / Fluxo", "Valor": fluxo.nome},
        {"Indicador": "Jornada de Trabalho (h/dia)", "Valor": f"{fluxo.horas_trabalho_dia} h"},
        {"Indicador": "Dias Úteis no Mês", "Valor": f"{fluxo.dias_trabalho_mes} dias"},
        {"Indicador": "Posto Gargalo", "Valor": metricas["gargalo"]["nome"] if metricas["gargalo"] else "Nenhum"},
        {"Indicador": "Capacidade Máxima da Linha (Peças/Hora)", "Valor": metricas["capacidade_maxima_hora_pecas"]},
        {"Indicador": "Capacidade Máxima da Linha (Peças/Dia)", "Valor": metricas["capacidade_maxima_dia_pecas"]},
        {"Indicador": "Capacidade Máxima da Linha (Pares/Dia)", "Valor": metricas["capacidade_maxima_dia_pares"]},
        {"Indicador": "Capacidade Máxima da Linha (Peças/Mês)", "Valor": metricas["capacidade_maxima_mes_pecas"]},
        {"Indicador": "Eficiência de Balanceamento da Linha", "Valor": f"{metricas['eficiencia_balanceamento_pct']}%"},
        {"Indicador": "Lead Time Teórico Unitário (Minutos)", "Valor": f"{metricas['lead_time_teorico_unitario_min']} min"},
    ])

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_resumo.to_excel(writer, sheet_name="Resumo Geral", index=False)
        df_etapas.to_excel(writer, sheet_name="Detalhamento Etapas TMS", index=False)

    output.seek(0)
    nome_arquivo = f"TMS_{fluxo.nome.replace(' ', '_')}_{timezone.now().strftime('%Y%m%d')}.xlsx"
    response = HttpResponse(
        output.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{nome_arquivo}"'
    return response


@login_required
def tms_carregar_template_exemplo(request):
    """Cria um fluxo de exemplo completo e realista de Laboratório de Lentes/Coating."""
    nome_padrao = "Linha de Produção - Lentes & Coating AR"
    
    if FluxoProcessoTMS.objects.filter(nome=nome_padrao).exists():
        messages.info(request, f"O fluxo de exemplo '{nome_padrao}' já existe.")
        fluxo = FluxoProcessoTMS.objects.get(nome=nome_padrao)
        return redirect("laboratorio:tms_dashboard")

    fluxo = FluxoProcessoTMS.objects.create(
        nome=nome_padrao,
        codigo="LINHA-LAB-01",
        descricao="Fluxo padrão de fabricação e tratamento antirreflexo de lentes oftálmicas com balanceamento de postos.",
        horas_trabalho_dia=8.8,
        dias_trabalho_mes=22,
        unidade_medida=FluxoProcessoTMS.UNIDADE_PECAS,
        fator_conversao_par=2.0,
        tamanho_padrao_lote=60,
    )

    etapas_modelo = [
        {"ordem": 1, "nome": "01 - Triagem e Bloqueio de Lentes", "codigo": "ET-01", "tipo_posto": "MANUAL", "tc": 25.0, "setup": 5.0, "postos": 2, "oee": 90.0, "refugo": 0.5},
        {"ordem": 2, "nome": "02 - Gerador de Curvas / Surfaçagem", "codigo": "ET-02", "tipo_posto": "MAQUINA", "tc": 45.0, "setup": 10.0, "postos": 3, "oee": 88.0, "refugo": 1.2},
        {"ordem": 3, "nome": "03 - Polimento e Desbloqueio", "codigo": "ET-03", "tipo_posto": "MAQUINA", "tc": 50.0, "setup": 8.0, "postos": 3, "oee": 85.0, "refugo": 0.8},
        {"ordem": 4, "nome": "04 - Lavagem e Ultrassom", "codigo": "ET-04", "tipo_posto": "HIBRIDO", "tc": 30.0, "setup": 15.0, "postos": 1, "oee": 92.0, "refugo": 0.3},
        {"ordem": 5, "nome": "05 - Montagem nos Anéis de Coating", "codigo": "ET-05", "tipo_posto": "MANUAL", "tc": 18.0, "setup": 5.0, "postos": 2, "oee": 90.0, "refugo": 0.4},
        {"ordem": 6, "nome": "06 - Câmara de Alto Vácuo (Coating AR)", "codigo": "ET-06", "tipo_posto": "MAQUINA", "tc": 80.0, "setup": 20.0, "postos": 2, "oee": 82.0, "refugo": 2.0},
        {"ordem": 7, "nome": "07 - Controle de Qualidade & Inspeção", "codigo": "ET-07", "tipo_posto": "MANUAL", "tc": 35.0, "setup": 0.0, "postos": 2, "oee": 95.0, "refugo": 1.5},
        {"ordem": 8, "nome": "08 - Embalagem e Etiquetagem", "codigo": "ET-08", "tipo_posto": "MANUAL", "tc": 20.0, "setup": 2.0, "postos": 1, "oee": 92.0, "refugo": 0.1},
    ]

    for item in etapas_modelo:
        EtapaProcessoTMS.objects.create(
            fluxo=fluxo,
            ordem=item["ordem"],
            nome=item["nome"],
            codigo=item["codigo"],
            tipo_posto=item["tipo_posto"],
            tempo_ciclo_segundos=item["tc"],
            tempo_setup_minutos=item["setup"],
            postos_paralelos=item["postos"],
            eficiencia_oee=item["oee"],
            perda_refugo_pct=item["refugo"],
        )

    messages.success(request, f"Fluxo de exemplo '{nome_padrao}' criado com 8 etapas completas!")
    return redirect("laboratorio:tms_dashboard")



# ==============================================================================
# HOMOLOGAÇÕES DE TRATAMENTOS - Acompanhamento de planos de teste
# ==============================================================================

def _parse_data_iso(valor):
    valor = (valor or "").strip()
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


@login_required
def homologacoes_resumo(request):
    """Matriz Tratamento x Máquina com o status do plano de testes mais recente de cada par."""
    planos = list(
        PlanoHomologacao.objects.select_related("tratamento", "maquina").prefetch_related("etapas")
    )
    # Plano mais recente de cada par (a lista já vem ordenada por data do plano desc)
    ultimo = {}
    for plano in planos:
        ultimo.setdefault((plano.tratamento_id, plano.maquina_id), plano)

    maquinas = sorted({p.maquina for p in planos}, key=lambda m: m.codigo)
    tratamentos = list(TratamentoAntiReflexo.objects.filter(ativo=True).order_by("nome"))
    ids_ativos = {t.id for t in tratamentos}
    tratamentos += [
        t for t in sorted({p.tratamento for p in planos}, key=lambda t: t.nome) if t.id not in ids_ativos
    ]

    linhas = []
    for t in tratamentos:
        celulas = [ultimo.get((t.id, m.id)) for m in maquinas]
        linhas.append({"tratamento": t, "celulas": celulas, "planos": [p for p in celulas if p]})

    contagem = Counter(p.status for p in ultimo.values())
    context = {
        "maquinas": maquinas,
        "linhas": linhas,
        "planos": planos,
        "kpis": {
            "total": len(ultimo),
            "aprovados": contagem.get(PlanoHomologacao.RESULTADO_APROVADO, 0),
            "reprovados": contagem.get(PlanoHomologacao.RESULTADO_REPROVADO, 0),
            "andamento": contagem.get(PlanoHomologacao.STATUS_EM_ANDAMENTO, 0),
            "nao_iniciados": contagem.get(PlanoHomologacao.STATUS_NAO_INICIADO, 0),
        },
        "tratamentos_form": TratamentoAntiReflexo.objects.filter(ativo=True).order_by("nome"),
        "maquinas_form": Maquina.objects.filter(status=True).order_by("codigo"),
        "hoje": timezone.localdate().isoformat(),
    }
    return render(request, "laboratorio/homologacoes_resumo.html", context)


@login_required
@require_POST
def homologacao_plano_create(request):
    """Abre um novo plano de testes (com as etapas padrão) para um tratamento em uma máquina."""
    tratamento = TratamentoAntiReflexo.objects.filter(pk=request.POST.get("tratamento") or 0).first()
    maquina = Maquina.objects.filter(pk=request.POST.get("maquina") or 0).first()
    if not tratamento or not maquina:
        messages.error(request, "Selecione o tratamento e a máquina do plano de testes.")
        return redirect("laboratorio:homologacoes_resumo")

    plano = PlanoHomologacao.objects.create(
        tratamento=tratamento,
        maquina=maquina,
        data_plano=_parse_data_iso(request.POST.get("data_plano")) or timezone.localdate(),
        criado_por=request.user,
    )
    plano.criar_etapas_padrao()
    messages.success(request, f"Plano de testes criado: {tratamento.nome} em {maquina.codigo}.")
    return redirect("laboratorio:homologacao_plano_detail", pk=plano.pk)


@login_required
def homologacao_plano_detail(request, pk):
    """Acompanhamento das etapas de um plano de testes (datas, resultado e observações)."""
    plano = get_object_or_404(
        PlanoHomologacao.objects.select_related("tratamento", "maquina").prefetch_related("etapas"), pk=pk
    )

    if request.method == "POST":
        etapas = list(plano.etapas.all())
        for etapa in etapas:
            etapa.data = _parse_data_iso(request.POST.get(f"data_{etapa.pk}"))
            etapa.observacoes = (request.POST.get(f"obs_{etapa.pk}") or "").strip()
        EtapaHomologacao.objects.bulk_update(etapas, ["data", "observacoes"])

        resultado = request.POST.get("resultado") or ""
        plano.resultado = resultado if resultado in dict(PlanoHomologacao.RESULTADO_CHOICES) else ""
        plano.observacoes = (request.POST.get("observacoes") or "").strip()
        plano.data_plano = _parse_data_iso(request.POST.get("data_plano")) or plano.data_plano
        plano.save()
        messages.success(request, "Plano de testes atualizado.")
        return redirect("laboratorio:homologacao_plano_detail", pk=plano.pk)

    outros = (
        PlanoHomologacao.objects.filter(tratamento=plano.tratamento, maquina=plano.maquina)
        .exclude(pk=plano.pk)
        .prefetch_related("etapas")
    )
    return render(
        request,
        "laboratorio/homologacao_plano_detail.html",
        {"plano": plano, "etapas": plano.etapas.all(), "outros_planos": outros},
    )


@login_required
@require_POST
def homologacao_plano_delete(request, pk):
    plano = get_object_or_404(PlanoHomologacao, pk=pk)
    nome = str(plano)
    plano.delete()
    messages.success(request, f"Plano de testes excluído: {nome}.")
    return redirect("laboratorio:homologacoes_resumo")


@login_required
@require_POST
def homologacoes_importar(request):
    """Importa a aba 'Dados' da planilha de acompanhamento de testes (planos já realizados)."""
    from .homologacao_import import PlanilhaInvalida, importar_planilha, resumo_texto

    arquivo = request.FILES.get("planilha")
    if not arquivo:
        messages.error(request, "Selecione a planilha de acompanhamento (.xlsx ou .xlsm).")
    elif not arquivo.name.lower().endswith((".xlsx", ".xlsm")):
        messages.error(request, "Formato inválido: envie um arquivo .xlsx ou .xlsm.")
    elif arquivo.size > 10 * 1024 * 1024:
        messages.error(request, "A planilha excede o limite de 10 MB.")
    else:
        try:
            relatorio = importar_planilha(arquivo)
            messages.success(request, "Importação concluída: " + resumo_texto(relatorio))
        except PlanilhaInvalida as exc:
            messages.error(request, str(exc))
    return redirect("laboratorio:homologacoes_resumo")
