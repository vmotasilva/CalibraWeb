# -*- coding: utf-8 -*-
"""
Views para o módulo RH (Recursos Humanos)
"""

from datetime import date, timedelta
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.http import require_http_methods, require_POST
from django.views.decorators.cache import cache_page
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q, Prefetch, Count, Max
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.db.models.functions import Length
from django.urls import reverse
import base64
import binascii
from django.core.paginator import Paginator
from django.core.cache import cache
import logging
import json
import secrets

logger = logging.getLogger(__name__)

# Imports dos models
from rh.models import Colaborador, Ocorrencia, Ferias, PlanejamentoHoraExtra, VencimentoFerias, ConfiguracaoFerias
from organization.models import Setor, CentroCusto, HierarquiaSetor
from procedures.models import (
    ColaboradorPerfil, GrupoTreinamento, PerfilTreinamento, Procedimento, RegistroTreinamento, SubGrupoTreinamento,
)

# Imports dos forms
from rh.forms import ColaboradorForm, OcorrenciaForm, FeriasForm, PlanejamentoHoraExtraForm, VencimentoFeriasForm

# Imports dos helpers
from qms.views_helpers import get_all_subordinates, get_colaborador_for_user
from procedures import treinamento_stats_cache
from shared.permissions import has_view_access


SPECIAL_VIEW_ALL_COLABORADORES_PERM = 'core.nav_pessoas_ver_todos_colaboradores'
SPECIAL_REGISTRAR_FERIAS_TODOS_PERM = 'core.nav_pessoas_registrar_ferias_todos'
SPECIAL_PERFIL_RH_PERM = 'core.nav_pessoas_perfil_rh'
SPECIAL_VER_SALARIO_PERM = 'core.nav_pessoas_ver_salario'
SPECIAL_VER_CPF_PERM = 'core.nav_pessoas_ver_cpf'
SPECIAL_FERIAS_CONFIGURACAO_PERM = 'core.nav_pessoas_ferias_configuracao'
FERIAS_STATUS_PERM = 'core.nav_pessoas_ferias_status'


def _has_special_view_all_colaboradores_perm(user):
    return bool(user and user.has_perm(SPECIAL_VIEW_ALL_COLABORADORES_PERM))


def _has_special_registrar_ferias_todos_perm(user):
    return bool(user and user.has_perm(SPECIAL_REGISTRAR_FERIAS_TODOS_PERM))


def _has_perfil_rh_perm(user):
    """Permissão especial que equivale às liberações do setor RH/DP/Qualidade (a regra do setor segue como fallback)."""
    return bool(user and user.has_perm(SPECIAL_PERFIL_RH_PERM))


def _has_ver_salario_perm(user):
    return bool(user and user.has_perm(SPECIAL_VER_SALARIO_PERM))


def _has_ver_cpf_perm(user):
    return bool(user and user.has_perm(SPECIAL_VER_CPF_PERM))


def can_user_see_cpf(user):
    """
    CPF é visível para: superusuário/staff, quem tem a permissão especial "Ver CPF",
    e para quem já via antes (permissões de salário/ver todos, gerentes, diretores e RH/DP).
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff or _has_ver_cpf_perm(user):
        return True
    if _has_ver_salario_perm(user) or _has_special_view_all_colaboradores_perm(user):
        return True
    try:
        colab = get_colaborador_for_user(user)
    except Exception:
        colab = None
    if not colab:
        return False
    setor_nome = colab.setor.nome.upper() if colab.setor else ""
    cargo_upper = str(colab.cargo).upper()
    return bool(
        "GERENTE" in cargo_upper
        or "DIRETOR" in cargo_upper
        or HierarquiaSetor.objects.filter(Q(gerente=colab) | Q(diretor=colab)).exists()
        or any(k in setor_nome for k in ["RH", "DP"])
    )


def can_user_manage_ferias_for(request_user, target_colaborador=None):
    """
    Define se o usuário pode registrar, editar ou gerenciar férias para um colaborador.
    Retorna True se:
    - Superusuário ou staff
    - Possui a permissão especial de registrar férias de qualquer pessoa (nav_pessoas_registrar_ferias_todos)
    - Pertence ao setor RH/DP/Qualidade
    - Ou tem acesso hierárquico ao colaborador (lider, supervisor, gerente, diretor)
    """
    if not request_user or not request_user.is_authenticated:
        return False

    if request_user.is_superuser or request_user.is_staff:
        return True

    if _has_special_registrar_ferias_todos_perm(request_user) or _has_perfil_rh_perm(request_user):
        return True

    try:
        usuario_logado = get_colaborador_for_user(request_user)
    except Exception:
        usuario_logado = None

    if usuario_logado and _is_admin_setor(usuario_logado):
        return True

    if target_colaborador is not None:
        return can_user_access_colaborador(request_user, target_colaborador)

    return True


def _has_nav_view_access(user, view_name: str) -> bool:
    try:
        return bool(has_view_access(user, view_name))
    except Exception:
        return True


def _get_status_colaborador(colab):
    """
    Determina o status de um colaborador baseado em seus campos.
    Prioridade: Desligado > Afastado > Em Férias > Ativo
    """
    if not colab.is_active:
        return 'Desligado'
    elif colab.afastado:
        return 'Afastado'
    elif colab.em_ferias:
        return 'Em Férias'
    else:
        return 'ATIVO'


def _compute_treinamento_stats_por_colaborador_ids(colaborador_ids):
    """Estatísticas de treinamento por colaborador, com cache compartilhado (ver treinamento_stats_cache)."""
    return treinamento_stats_cache.obter(colaborador_ids, _calcular_treinamento_stats)


def _calcular_treinamento_stats(colaborador_ids):
    """Retorna contagens de treinamentos por colaborador usando a mesma regra do detalhe.

    Regra:
    - Considera apenas procedimentos exigidos pelos perfis ativos (respeitando seleção de grupos/subgrupos).
    - Dedupe por procedimento (se aparecer em mais de um perfil, conta 1x).
    - Para cada procedimento, escolhe o "último" registro priorizando data válida (não nula e != 1970-01-01).
      Se não houver data válida, cai para o registro mais recente sem data.
    - Pendente: sem registro OU status_treinamento não em ('OK','VIGENTE').
    """
    colaborador_ids = [int(cid) for cid in (colaborador_ids or []) if cid is not None]
    if not colaborador_ids:
        return {}

    procedimentos_por_colab = {cid: set() for cid in colaborador_ids}

    cps = (
        ColaboradorPerfil.objects.filter(colaborador_id__in=colaborador_ids, ativo=True)
        .select_related('perfil')
        .prefetch_related('perfil__grupos__subgrupos__procedimentos')
    )

    for cp in cps:
        selecao = cp.grupos_selecionados or {}
        grupos_ids = set(selecao.get('grupos') or [])
        subgrupos_ids = set(selecao.get('subgrupos') or [])

        perfil = cp.perfil
        grupos = list(getattr(perfil, 'grupos', []).all())
        if grupos_ids:
            grupos = [g for g in grupos if g.id in grupos_ids]

        for grupo in grupos:
            subgrupos = list(getattr(grupo, 'subgrupos', []).all())
            if subgrupos_ids:
                subgrupos = [sg for sg in subgrupos if sg.id in subgrupos_ids]

            for subgrupo in subgrupos:
                for proc in subgrupo.procedimentos.all():
                    procedimentos_por_colab[cp.colaborador_id].add(proc.id)

    all_proc_ids = set()
    for proc_set in procedimentos_por_colab.values():
        all_proc_ids.update(proc_set)

    base_stats = {cid: {'vigentes': 0, 'pendentes': 0, 'ultima_data': None} for cid in colaborador_ids}
    if not all_proc_ids:
        return base_stats

    EPOCH_DATE = date(1970, 1, 1)

    # Agregado no banco: por (colaborador, procedimento) só importam a data mais recente válida (não
    # nula e != 1970-01-01) e se existe algum registro sem data. Evita trazer ~12 mil registros completos
    # (com a lista de presença inteira) a cada abertura da tela.
    data_valida = Q(data_treinamento__isnull=False) & ~Q(data_treinamento=EPOCH_DATE)
    resumo = (
        RegistroTreinamento.objects.filter(
            colaborador_id__in=colaborador_ids,
            procedimento_id__in=list(all_proc_ids),
            procedimento__isnull=False,
            ativo=True,
        )
        .values('colaborador_id', 'procedimento_id')
        .annotate(
            ultima_valida=Max('data_treinamento', filter=data_valida),
            sem_data=Count('id', filter=Q(data_treinamento__isnull=True)),
        )
    )
    aprovacao_por_proc = dict(
        Procedimento.objects.filter(id__in=list(all_proc_ids)).values_list('id', 'data_aprovacao')
    )

    # best[(colab_id, proc_id)] = data do "último" registro (None = só há registro sem data)
    best = {}
    for r in resumo:
        if r['ultima_valida'] is not None:
            best[(r['colaborador_id'], r['procedimento_id'])] = r['ultima_valida']
        elif r['sem_data']:
            best[(r['colaborador_id'], r['procedimento_id'])] = None

    def _vigente(cid, pid):
        if (cid, pid) not in best:
            return False, None
        dt = best[(cid, pid)]
        if dt is None:
            return False, None  # NAO_INICIADO
        aprov = aprovacao_por_proc.get(pid)
        return (aprov is None or dt >= aprov), dt

    for cid in colaborador_ids:
        proc_ids = procedimentos_por_colab.get(cid) or set()
        total = len(proc_ids)
        if total == 0:
            continue

        pendentes = 0
        ultima_data = None
        for pid in proc_ids:
            vigente, dt = _vigente(cid, pid)
            if not vigente:
                pendentes += 1
            if dt and dt != EPOCH_DATE:
                if ultima_data is None or dt > ultima_data:
                    ultima_data = dt

        base_stats[cid] = {
            'vigentes': total - pendentes,
            'pendentes': pendentes,
            'ultima_data': ultima_data,
        }

    return base_stats
def can_user_access_colaborador(request_user, target_colaborador):
    """
    Verifica se o usuário logado pode acessar as informações de um colaborador.
    Retorna True se:
    - É superusuário
    - É staff (RH/DP/Qualidade)
    - É o próprio colaborador
    - É lider/supervisor/gerente do colaborador (direto ou indireto)
    """
    if request_user.is_superuser or request_user.is_staff:
        return True

    if _has_special_view_all_colaboradores_perm(request_user):
        return True
    
    usuario_logado = get_colaborador_for_user(request_user)
    if not usuario_logado:
        return False
    
    # Verificar se é gerente ou diretor (hierarquia)
    if HierarquiaSetor.objects.filter(Q(gerente=usuario_logado) | Q(diretor=usuario_logado)).exists():
        return True
    
    # Verificar se é o próprio colaborador
    if usuario_logado.id == target_colaborador.id:
        return True
    
    # ✅ NOVO: Verificar se é subordinado direto (lider, supervisor, gerente)
    if Colaborador.objects.filter(
        Q(lider=usuario_logado) | Q(vice_lider=usuario_logado) | Q(supervisor=usuario_logado) | Q(gerente=usuario_logado),
        id=target_colaborador.id
    ).exists():
        return True
    
    # Verificar se é subordinado indireto
    subordinados = get_all_subordinates(usuario_logado)
    if target_colaborador.id in subordinados:
        return True
    
    return False


def _is_admin_setor(colaborador):
    setor_nome = (colaborador.setor.nome.upper() if getattr(colaborador, 'setor', None) else "")
    return any(k in setor_nome for k in ["RH", "DP", "QUALIDADE"])


def can_user_register_ocorrencia(request_user, target_colaborador=None):
    """Define se o usuário pode registrar ocorrência.

    Regra (alinhada ao solicitado):
    - Superuser/staff sempre pode.
    - Quem tem permissão Django `rh.add_ocorrencia` pode.
    - RH/DP/Qualidade pode.
    - Liderança (líder imediato/supervisor/gerente) pode registrar para subordinados.
    """
    if request_user.is_superuser or request_user.is_staff:
        return True

    if request_user.has_perm('rh.add_ocorrencia') or _has_perfil_rh_perm(request_user):
        return True

    try:
        usuario_logado = get_colaborador_for_user(request_user)
    except Exception:
        usuario_logado = None

    if not usuario_logado:
        return False

    if _is_admin_setor(usuario_logado):
        return True

    # Se não há alvo específico, permitir apenas se for liderança (tem subordinados) ou hierarquia
    if target_colaborador is None:
        if HierarquiaSetor.objects.filter(
            Q(gerente=usuario_logado) | Q(supervisor=usuario_logado) | Q(diretor=usuario_logado)
        ).exists():
            return True

        if Colaborador.objects.filter(
            Q(lider=usuario_logado) | Q(vice_lider=usuario_logado) | Q(supervisor=usuario_logado) | Q(gerente=usuario_logado)
        ).exists():
            return True

        cargo_upper = str(getattr(usuario_logado, 'cargo', '')).upper()
        if any(k in cargo_upper for k in ["LIDER", "LÍDER", "SUPERVISOR", "GERENTE"]):
            return True

        return False

    # Com alvo: não liberar para auto-registro (exceto admins acima)
    if usuario_logado.id == target_colaborador.id:
        return False

    # Subordinação direta
    if (
        getattr(target_colaborador, 'lider_id', None) == usuario_logado.id
        or getattr(target_colaborador, 'vice_lider_id', None) == usuario_logado.id
        or getattr(target_colaborador, 'supervisor_id', None) == usuario_logado.id
        or getattr(target_colaborador, 'gerente_id', None) == usuario_logado.id
    ):
        return True

    # Subordinação indireta
    try:
        subordinados = get_all_subordinates(usuario_logado)
    except Exception:
        subordinados = set()

    return target_colaborador.id in subordinados


def get_colaboradores_acessiveis(request_user):
    """
    Retorna queryset de colaboradores que o usuário tem permissão de acesso.
    """
    if request_user.is_superuser or request_user.is_staff:
        return Colaborador.objects.all()

    if _has_special_view_all_colaboradores_perm(request_user):
        return Colaborador.objects.all()
    
    usuario_logado = get_colaborador_for_user(request_user)
    if not usuario_logado:
        return Colaborador.objects.none()
    
    # ✅ NOVO: Se é gerente, diretor, LÍDER ou SUPERVISOR, pode ver seus subordinados
    if HierarquiaSetor.objects.filter(Q(gerente=usuario_logado) | Q(diretor=usuario_logado)).exists():
        subordinados_ids = get_all_subordinates(usuario_logado)
        subordinados_ids.add(usuario_logado.id)
        return Colaborador.objects.filter(id__in=subordinados_ids)
    
    # Verificar se é líder ou supervisor - que também têm subordinados
    subordinados_como_lider = Colaborador.objects.filter(
        Q(lider=usuario_logado) | Q(vice_lider=usuario_logado) | Q(supervisor=usuario_logado) | Q(gerente=usuario_logado)
    ).exists()
    
    if subordinados_como_lider:
        subordinados_ids = get_all_subordinates(usuario_logado)
        subordinados_ids.add(usuario_logado.id)
        return Colaborador.objects.filter(id__in=subordinados_ids)
    
    # Caso contrário, pode ver apenas a si mesmo
    return Colaborador.objects.filter(id=usuario_logado.id)


@login_required
def modulo_rh_view(request):
    """Dashboard principal do módulo de RH com filtros avançados."""
    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
    
    colab = None
    try:
        colab = get_colaborador_for_user(request.user)
    except Exception:
        pass

    # 1. VISIBILIDADE - usar regra centralizada (mesma da API/paginação)
    ids_permitidos = set(
        get_colaboradores_acessiveis(request.user).values_list("id", flat=True)
    )
    can_see_salary = False

    # Verificar se é superusuário (mesmo sem Colaborador associado)
    # SUPERUSERS SEMPRE VÊM TODOS SEM LIMITAÇÕES
    if request.user.is_superuser or request.user.is_staff:
        can_see_salary = True  # Também ver salários
    elif _has_special_view_all_colaboradores_perm(request.user) or _has_ver_salario_perm(request.user):
        can_see_salary = True
    elif colab:
        setor_nome = (colab.setor.nome.upper() if colab.setor else "")

        # Permissão para ver salário - gerentes, diretores e RH
        if ("GERENTE" in str(colab.cargo).upper() or
            "DIRETOR" in str(colab.cargo).upper() or
            HierarquiaSetor.objects.filter(Q(gerente=colab) | Q(diretor=colab)).exists() or
            any(k in setor_nome for k in ["RH", "DP"])):
            can_see_salary = True

    # Pré-carregar férias ativas usando Prefetch
    prefetch_ferias = Prefetch(
        'ferias_set',
        queryset=Ferias.objects.filter(
            aprovada=True,
            data_inicio__lte=date.today(),
            data_fim__gte=date.today()
        ).order_by('-data_inicio')
    )

    # QuerySet base com filtros de visibilidade - otimizado
    # A foto (base64) não vem do banco aqui: o template usa a URL `api_foto_colaborador?v=<tamanho>`, que o
    # navegador guarda em cache. Os joins com líder/supervisor/gerente também não trazem a foto deles.
    funcionarios_base = Colaborador.objects.filter(
        id__in=list(ids_permitidos)
    ).select_related(
        'setor', 'centro_custo', 'lider', 'supervisor', 'gerente'
    ).defer(
        'foto', 'lider__foto', 'supervisor__foto', 'gerente__foto'
    ).annotate(
        foto_tam=Length('foto')
    ).prefetch_related(
        prefetch_ferias
    ).order_by("nome_completo")

    # Extrair opções de filtro usando dados já carregados em memória
    # EVITAR: .exclude().values_list() - reavalia o queryset inteiro!
    
    # ⚡ OTIMIZAÇÃO: Buscar líderes, supervisores e gerentes únicos dos colaboradores visíveis
    # Usar queries separadas e eficientes para popular os filtros
    
    # Setores únicos dos colaboradores visíveis
    setor_ids = funcionarios_base.values_list('setor_id', flat=True).distinct()
    setores_filtro = Setor.objects.filter(id__in=setor_ids).order_by('nome')
    
    # Líderes únicos (excluindo nulos)
    lider_ids = funcionarios_base.exclude(lider__isnull=True).values_list('lider_id', flat=True).distinct()
    lideres_filtro = Colaborador.objects.defer('foto').filter(id__in=lider_ids).order_by('nome_completo')
    
    # Supervisores únicos (excluindo nulos)
    supervisor_ids = funcionarios_base.exclude(supervisor__isnull=True).values_list('supervisor_id', flat=True).distinct()
    supervisores_filtro = Colaborador.objects.defer('foto').filter(id__in=supervisor_ids).order_by('nome_completo')
    
    # Gerentes únicos (excluindo nulos)
    gerente_ids = funcionarios_base.exclude(gerente__isnull=True).values_list('gerente_id', flat=True).distinct()
    gerentes_filtro = Colaborador.objects.defer('foto').filter(id__in=gerente_ids).order_by('nome_completo')
    
    # Turnos únicos dos colaboradores visíveis - como tuplas (codigo, nome) para o template
    from core.models import TURNOS_CHOICES
    turnos_dict = dict(TURNOS_CHOICES)
    # Usar set() para garantir unicidade e depois ordenar
    turnos_usados = set(funcionarios_base.exclude(turno__isnull=True).exclude(turno='').values_list('turno', flat=True))
    # Criar lista ordenada de tuplas (codigo, nome) apenas para turnos válidos
    turnos_filtro = sorted(
        [(codigo, turnos_dict.get(codigo, codigo)) for codigo in turnos_usados if codigo in turnos_dict],
        key=lambda x: x[1]  # Ordenar pelo nome do turno
    )
    
    # ⚡ OTIMIZAÇÃO: Contar TODOS os colaboradores acessíveis ANTES do filtro
    total_all_colaboradores = funcionarios_base.count()
    
    # Usar todos os colaboradores visíveis (sem filtros de busca ainda)
    funcionarios_visiveis = funcionarios_base
    
    # ⚡ OTIMIZAÇÃO: Aplicar busca por nome ANTES de paginar
    # Isso reduz drasticamente o resultado se o usuário está buscando alguém
    busca = request.GET.get('q', '').strip()
    if busca:
        q_filter = Q(nome_completo__icontains=busca) | Q(matricula__icontains=busca)
        if busca.isdigit():
            q_filter |= Q(id=int(busca))
        funcionarios_visiveis = funcionarios_visiveis.filter(q_filter)
    
    # Contar colaboradores após aplicar busca (para exibir "X/200")
    total_colaboradores_filtrados = funcionarios_visiveis.count()
    
    # Aplicar paginação ANTES de calcular estatísticas (lazy evaluation)
    # ⚡ OTIMIZAÇÃO: Mostrar 50 por página
    paginator = Paginator(funcionarios_visiveis, 50)
    page = request.GET.get('page')
    try:
        funcionarios_page = paginator.page(page)
    except PageNotAnInteger:
        funcionarios_page = paginator.page(1)
    except EmptyPage:
        funcionarios_page = paginator.page(paginator.num_pages)
    
    # Buscar IDs dos colaboradores da página atual
    colaboradores_ids = list(funcionarios_page.object_list.values_list('id', flat=True))
    trein_stats = _compute_treinamento_stats_por_colaborador_ids(colaboradores_ids)
    
    # Atribuir dados aos colaboradores da página
    for f in funcionarios_page.object_list:
        stats = trein_stats.get(f.id, {'vigentes': 0, 'pendentes': 0, 'ultima_data': None})
        f.trein_vigentes = stats['vigentes']
        f.trein_pendentes = stats['pendentes']
        f.trein_ultima_data = stats['ultima_data']

    # Pré-carregar CentroCusto uma única vez
    centros = CentroCusto.objects.all().order_by("codigo")

    ctx = {
        "funcionarios": funcionarios_page,
        "lideres_filtro": lideres_filtro,
        "setores_filtro": setores_filtro,
        "supervisores_filtro": supervisores_filtro,
        "gerentes_filtro": gerentes_filtro,
        "turnos_filtro": turnos_filtro,
        "centros": centros,
        "can_see_salary": can_see_salary,
        "can_edit": True,
        "total_colaboradores_filtrados": total_colaboradores_filtrados,  # Colaboradores após busca
        "total_colaboradores": total_all_colaboradores,  # Total de colaboradores acessíveis
        "busca": busca,  # Manter valor na busca
    }
    
    return render(request, "rh/dashboard.html", ctx)


@login_required
def detalhe_colaborador_view(request, colab_id):
    """Visualiza detalhes completos do colaborador com permissões granulares."""
    if not (_has_nav_view_access(request.user, 'detalhe_colaborador') or _has_nav_view_access(request.user, 'rh:detalhe_colaborador')):
        messages.error(request, "Acesso Negado. Você não tem permissão para acessar detalhe de colaborador.")
        return redirect("modulo_rh")

    alvo = get_object_or_404(Colaborador, id=colab_id)
    
    # Verificar permissão de acesso
    if not can_user_access_colaborador(request.user, alvo):
        messages.error(request, "Acesso Negado. Você não tem permissão para ver este colaborador.")
        return redirect("modulo_rh")
    
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass

    # Busca hierarquia por setor/turno
    supervisor_rh = None
    gerente_rh = None

    if alvo.setor and alvo.turno:
        hierarquia = HierarquiaSetor.objects.filter(
            setor=alvo.setor, turno=alvo.turno
        ).first()

        if not hierarquia:
            hierarquia = HierarquiaSetor.objects.filter(
                setor=alvo.setor, turno="ADM"
            ).first()

        if hierarquia:
            supervisor_rh = hierarquia.supervisor
            gerente_rh = hierarquia.gerente

    # Permissão para ver salário
    can_see_salary = False
    if request.user.is_superuser or _has_ver_salario_perm(request.user):
        can_see_salary = True
    elif usuario_logado:
        setor_nome = (usuario_logado.setor.nome.upper() if usuario_logado.setor else "")
        cargo_upper = str(usuario_logado.cargo).upper()
        if (
            "GERENTE" in cargo_upper
            or "DIRETOR" in cargo_upper
            or HierarquiaSetor.objects.filter(Q(gerente=usuario_logado) | Q(diretor=usuario_logado)).exists()
            or any(k in setor_nome for k in ["RH", "DP"])
        ):
            can_see_salary = True

    can_see_cpf = can_see_salary or _has_ver_cpf_perm(request.user)

    # Permissão: todos podem visualizar ocorrências
    can_register_occ = can_user_register_ocorrencia(request.user, alvo)
    can_edit_colaborador = _has_nav_view_access(request.user, 'editar_colaborador')
    can_register_ferias = can_user_manage_ferias_for(request.user, alvo)
    can_view_occ = _has_nav_view_access(request.user, 'listar_ocorrencias')
    can_edit_occ = _has_nav_view_access(request.user, 'editar_ocorrencia')
    can_delete_occ = _has_nav_view_access(request.user, 'deletar_ocorrencia')
    ocorrencias = alvo.ocorrencias.all().order_by("-data_ocorrencia") if can_view_occ else []
    
    # Organizar treinamentos em cascata: Perfil > Grupo > Subgrupo > Procedimento
    matriz_treinamentos = {}
    total_pendentes = 0
    total_treinamentos = 0
    procedimentos_contabilizados = set()  # Rastrear procedimentos já contados globalmente

    # Mapa de último treinamento por procedimento (evita N+1 e garante consistência)
    EPOCH_DATE = date(1970, 1, 1)
    ultimo_treinamento_por_procedimento = {}
    treinamentos_qs = alvo.treinamentos.filter(
        procedimento__isnull=False
    ).select_related('procedimento').order_by('-data_treinamento', '-id')

    # 1) Preferir registros com data válida (não nula e não 1970-01-01)
    for t in treinamentos_qs:
        proc_id = t.procedimento_id
        if proc_id in ultimo_treinamento_por_procedimento:
            continue
        if not t.data_treinamento:
            continue
        if t.data_treinamento == EPOCH_DATE:
            continue
        ultimo_treinamento_por_procedimento[proc_id] = t

    # 2) Se não houver data válida, cair para o registro mais recente sem data
    for t in treinamentos_qs:
        proc_id = t.procedimento_id
        if proc_id in ultimo_treinamento_por_procedimento:
            continue
        if t.data_treinamento:
            continue
        ultimo_treinamento_por_procedimento[proc_id] = t
    
    # Buscar perfis atribuídos ao colaborador
    perfis_colab = ColaboradorPerfil.objects.filter(
        colaborador=alvo, ativo=True
    ).select_related('perfil').prefetch_related(
        # ordenado no próprio Prefetch: `.order_by()` sobre o prefetch descartava o cache e refazia a consulta
        # a cada grupo/subgrupo (centenas de consultas por abertura).
        Prefetch('perfil__grupos', queryset=GrupoTreinamento.objects.order_by('ordem', 'nome')),
        Prefetch('perfil__grupos__subgrupos', queryset=SubGrupoTreinamento.objects.order_by('ordem', 'nome')),
        Prefetch('perfil__grupos__subgrupos__procedimentos', queryset=Procedimento.objects.order_by('codigo')),
    )
    
    for cp in perfis_colab:
        perfil = cp.perfil
        grupos_selecionados_ids = cp.grupos_selecionados.get('grupos', []) if cp.grupos_selecionados else []
        subgrupos_selecionados_ids = cp.grupos_selecionados.get('subgrupos', []) if cp.grupos_selecionados else []
        
        if perfil.codigo not in matriz_treinamentos:
            matriz_treinamentos[perfil.codigo] = {
                'perfil': perfil,
                'grupos': {},
                'pendentes': 0,
                'total': 0
            }
        
        for grupo in perfil.grupos.all():
            # Filtrar grupos selecionados se houver filtro
            if grupos_selecionados_ids and grupo.id not in grupos_selecionados_ids:
                continue
                
            if grupo.id not in matriz_treinamentos[perfil.codigo]['grupos']:
                matriz_treinamentos[perfil.codigo]['grupos'][grupo.id] = {
                    'grupo': grupo,
                    'subgrupos': {},
                    'pendentes': 0,
                    'total': 0
                }
            
            for subgrupo in grupo.subgrupos.all():
                # Filtrar subgrupos selecionados se houver filtro
                if subgrupos_selecionados_ids and subgrupo.id not in subgrupos_selecionados_ids:
                    continue
                    
                if subgrupo.id not in matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['subgrupos']:
                    matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['subgrupos'][subgrupo.id] = {
                        'subgrupo': subgrupo,
                        'procedimentos': [],
                        'pendentes': 0,
                        'total': 0
                    }
                
                # Para cada procedimento do subgrupo, buscar o registro de treinamento
                for proc in subgrupo.procedimentos.all():
                    treinamento = ultimo_treinamento_por_procedimento.get(proc.id)
                    
                    # Verificar se este procedimento já foi contabilizado (em outro perfil)
                    eh_duplicada = proc.id in procedimentos_contabilizados
                    
                    # Contabilizar apenas na primeira vez que aparecer
                    if not eh_duplicada:
                        total_treinamentos += 1
                        procedimentos_contabilizados.add(proc.id)
                        matriz_treinamentos[perfil.codigo]['total'] += 1
                        matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['total'] += 1
                        matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['subgrupos'][subgrupo.id]['total'] += 1
                        
                        # Verificar se está pendente
                        if not treinamento or treinamento.status_treinamento not in ('OK', 'VIGENTE'):
                            total_pendentes += 1
                            matriz_treinamentos[perfil.codigo]['pendentes'] += 1
                            matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['pendentes'] += 1
                            matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['subgrupos'][subgrupo.id]['pendentes'] += 1
                    
                    matriz_treinamentos[perfil.codigo]['grupos'][grupo.id]['subgrupos'][subgrupo.id]['procedimentos'].append({
                        'procedimento': proc,
                        'treinamento': treinamento
                    })
    
    documentos = alvo.documentos.all().order_by("-arquivo")
    
    # Perfis disponíveis para associação (que ainda não estão associados)
    from procedures.models import PerfilTreinamento
    perfis_ja_associados = ColaboradorPerfil.objects.filter(
        colaborador=alvo, ativo=True
    ).values_list('perfil_id', flat=True)
    
    perfis_disponiveis = PerfilTreinamento.objects.filter(ativo=True).exclude(
        id__in=perfis_ja_associados
    ).prefetch_related(
        Prefetch('grupos', queryset=GrupoTreinamento.objects.order_by('ordem', 'nome')),
        Prefetch('grupos__subgrupos', queryset=SubGrupoTreinamento.objects.order_by('ordem', 'nome')),
    ).order_by('codigo')
    
    # Estruturar dados dos perfis para JavaScript (grupos e subgrupos)
    perfis_data = {}
    for perfil in perfis_disponiveis:
        perfis_data[perfil.id] = {
            'codigo': perfil.codigo,
            'nome': perfil.nome,
            'grupos': []
        }
        for grupo in perfil.grupos.all():
            grupo_data = {
                'id': grupo.id,
                'nome': grupo.nome,
                'subgrupos': []
            }
            for subgrupo in grupo.subgrupos.all():
                grupo_data['subgrupos'].append({
                    'id': subgrupo.id,
                    'nome': subgrupo.nome
                })
            perfis_data[perfil.id]['grupos'].append(grupo_data)

    # Férias
    try:
        ferias_qs = alvo.ferias_set.all().order_by("-data_fim")
    except AttributeError:
        ferias_qs = []

    try:
        vencimentos_qs = alvo.vencimentos_ferias.all().order_by("-data_limite_gozo")
    except AttributeError:
        vencimentos_qs = []

    ferias_vencidas = 0
    ferias_programadas = 0
    hoje = date.today()

    for f in ferias_qs:
        dt_vencimento = getattr(f, 'vencimento', None)
        # Só conta como vencida se não for GOZADAS
        if dt_vencimento and dt_vencimento < hoje and f.status != 'GOZADAS':
            ferias_vencidas += 1
        if f.data_inicio and f.data_inicio > hoje:
            ferias_programadas += 1

    # Nova lógica para contagem de vencimentos
    for v in vencimentos_qs:
        if v.data_limite_gozo and v.data_limite_gozo < hoje:
            ferias_vencidas += 1

    ctx = {
        "colaborador": usuario_logado,
        "alvo": alvo,
        "colaborador_form": ColaboradorForm(instance=alvo, pode_ver_cpf=can_see_cpf),
        "can_see_salary": can_see_salary,
        "can_see_cpf": can_see_cpf,
        "can_register_occ": can_register_occ,
        "can_edit_colaborador": can_edit_colaborador,
        "can_register_ferias": can_register_ferias,
        "can_view_occ": can_view_occ,
        "can_edit_occ": can_edit_occ,
        "can_delete_occ": can_delete_occ,
        "ocorrencias": ocorrencias,
        "matriz_treinamentos": matriz_treinamentos,
        "total_treinamentos": total_treinamentos,
        "total_pendentes": total_pendentes,
        "documentos": documentos,
        "ferias": ferias_qs,
        "vencimentos_ferias": vencimentos_qs,
        "vencimento_ferias_form": VencimentoFeriasForm(),
        "kpi_ferias_vencidas": ferias_vencidas,
        "kpi_ferias_programadas": ferias_programadas,
        "can_edit": True,
        "supervisor_rh": supervisor_rh,
        "gerente_rh": gerente_rh,
        "perfis_disponiveis": perfis_disponiveis,
        "perfis_data": json.dumps(perfis_data),
    }
    return render(request, "rh/colaborador_detalhe.html", ctx)


@login_required
@login_required
def editar_colaborador_view(request, colab_id):
    """Edita dados de um colaborador com permissões de RH."""
    alvo = get_object_or_404(Colaborador, id=colab_id)

    # Permissão de navegação (Pessoas -> Equipe -> Editar Colaborador)
    if not _has_nav_view_access(request.user, 'editar_colaborador'):
        messages.error(request, "Acesso Negado. Você não tem permissão para editar colaboradores.")
        return redirect("modulo_rh")

    # Verificação de acesso usando função auxiliar
    if not can_user_access_colaborador(request.user, alvo):
        messages.error(request, "Acesso Negado. Você não tem permissão para editar este colaborador.")
        return redirect("modulo_rh")
    
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass

    if request.method == "POST":
        form = ColaboradorForm(request.POST, request.FILES, instance=alvo, pode_ver_cpf=can_user_see_cpf(request.user))
        if form.is_valid():
            form.save()
            messages.success(request, "Colaborador atualizado com sucesso!")
            return redirect("detalhe_colaborador", colab_id=alvo.id)
        else:
            messages.error(request, "Erro ao salvar.")
    else:
        form = ColaboradorForm(instance=alvo, pode_ver_cpf=can_user_see_cpf(request.user))
    
    return render(
        request,
        "rh/editar_colaborador_novo.html",
        {"form": form, "alvo": alvo, "colaborador": usuario_logado},
    )


@login_required
def criar_colaborador_view(request):
    """Cria um novo colaborador com permissões de RH."""
    # Verificar se usuário tem permissão para criar
    if not _has_nav_view_access(request.user, "rh:criar_colaborador"):
        messages.error(request, "Acesso Negado. Você não tem permissão para criar colaboradores.")
        return redirect("modulo_rh")
    
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass

    if request.method == "POST":
        form = ColaboradorForm(request.POST, request.FILES)
        if form.is_valid():
            novo_colaborador = form.save()
            messages.success(request, f"Colaborador {novo_colaborador.nome_completo} criado com sucesso!")
            return redirect("detalhe_colaborador", colab_id=novo_colaborador.id)
        else:
            messages.error(request, "Erro ao salvar. Verifique os dados informados.")
    else:
        form = ColaboradorForm()
    
    return render(
        request,
        "rh/colaborador_criar.html",
        {"form": form, "colaborador": usuario_logado},
    )


@login_required
def registrar_ocorrencia_view(request):
    """Registra nova ocorrência de RH para um colaborador."""
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass
    
    # Verificar permissão geral para registrar ocorrências
    permitido = can_user_register_ocorrencia(request.user)
    
    if not permitido:
        messages.error(request, "Você não tem permissão para registrar ocorrências.")
        return redirect("modulo_rh")

    preselect_id = request.GET.get("colab_id")
    
    # Se há um colaborador pré-selecionado, verificar acesso
    if preselect_id:
        try:
            colab_pré = Colaborador.objects.get(id=preselect_id)
            if not can_user_access_colaborador(request.user, colab_pré):
                messages.error(request, "Acesso Negado. Você não tem permissão para registrar ocorrências para este colaborador.")
                return redirect("modulo_rh")
        except Colaborador.DoesNotExist:
            pass
    
    if request.method == "POST":
        form = OcorrenciaForm(request.POST, request.FILES)

        # Restringir choices de colaborador para não expor lista completa
        try:
            qs_colabs = get_colaboradores_acessiveis(request.user).order_by('nome_completo')
            if usuario_logado and not (request.user.is_superuser or request.user.is_staff or _is_admin_setor(usuario_logado) or _has_perfil_rh_perm(request.user) or request.user.has_perm('rh.add_ocorrencia')):
                qs_colabs = qs_colabs.exclude(id=usuario_logado.id)
            form.fields['colaborador'].queryset = qs_colabs
        except Exception:
            pass

        if form.is_valid():
            oc = form.save(commit=False)
            
            # Verificar acesso ao colaborador selecionado no formulário
            if oc.colaborador and not can_user_access_colaborador(request.user, oc.colaborador):
                messages.error(request, "Acesso Negado. Você não tem permissão para registrar ocorrências para este colaborador.")
                return redirect("modulo_rh")
            
            if not oc.condutor:
                oc.condutor = request.user
            oc.save()
            messages.success(request, "Ocorrência registrada com sucesso!")
            if oc.colaborador_id:
                return redirect("detalhe_colaborador", colab_id=oc.colaborador_id)
            return redirect("modulo_rh")
        else:
            messages.error(request, "Verifique os dados da ocorrência.")
    else:
        initial = {}
        if preselect_id:
            initial["colaborador"] = preselect_id
        initial["condutor"] = request.user.id
        form = OcorrenciaForm(initial=initial)

        # Restringir choices de colaborador para não expor lista completa
        try:
            qs_colabs = get_colaboradores_acessiveis(request.user).order_by('nome_completo')
            if usuario_logado and not (request.user.is_superuser or request.user.is_staff or _is_admin_setor(usuario_logado) or _has_perfil_rh_perm(request.user) or request.user.has_perm('rh.add_ocorrencia')):
                qs_colabs = qs_colabs.exclude(id=usuario_logado.id)
            form.fields['colaborador'].queryset = qs_colabs
        except Exception:
            pass
    
    return render(
        request,
        "rh/ocorrencia_form.html",
        {"form": form},
    )


@login_required
@require_http_methods(["GET", "POST"])
def editar_ocorrencia_view(request, occ_id):
    """Edita uma ocorrência existente."""
    from django.shortcuts import get_object_or_404

    if not _has_nav_view_access(request.user, 'editar_ocorrencia'):
        messages.error(request, "Acesso Negado. Você não tem permissão para editar ocorrências.")
        return redirect("modulo_rh")
    
    ocorrencia = get_object_or_404(Ocorrencia, id=occ_id)
    
    # Verificar permissão ao colaborador da ocorrência
    if not can_user_access_colaborador(request.user, ocorrencia.colaborador):
        messages.error(request, "Acesso Negado. Você não tem permissão para editar ocorrências deste colaborador.")
        return redirect("modulo_rh")
    
    # Verificar permissão geral para editar ocorrências (superuser, staff, RH ou permissão Django)
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass
    
    permitido = False
    if request.user.is_superuser or request.user.is_staff:
        permitido = True
    elif request.user.has_perm('rh.change_ocorrencia') or _has_perfil_rh_perm(request.user):
        # Permissão Django para editar ocorrências ou Perfil RH/DP
        permitido = True
    elif usuario_logado:
        if usuario_logado.setor and "RH" in usuario_logado.setor.nome.upper():
            permitido = True
    
    if not permitido:
        messages.error(request, "Você não tem permissão para editar ocorrências.")
        return redirect("modulo_rh")
    
    if request.method == "POST":
        form = OcorrenciaForm(request.POST, request.FILES, instance=ocorrencia)
        if form.is_valid():
            form.save()
            messages.success(request, "Ocorrência atualizada com sucesso!")
            return redirect("detalhe_colaborador", colab_id=ocorrencia.colaborador_id)
        else:
            messages.error(request, "Verifique os dados da ocorrência.")
    else:
        form = OcorrenciaForm(instance=ocorrencia)
    
    return render(
        request,
        "rh/ocorrencia_form.html",
        {
            "form": form,
            "edicao": True,
            "ocorrencia": ocorrencia,
        },
    )


@login_required
@require_http_methods(["POST"])
def deletar_ocorrencia_view(request, occ_id):
    """Exclui uma ocorrência."""
    if not _has_nav_view_access(request.user, 'deletar_ocorrencia'):
        messages.error(request, "Acesso Negado. Você não tem permissão para excluir ocorrências.")
        return redirect("modulo_rh")

    ocorrencia = get_object_or_404(Ocorrencia, id=occ_id)
    
    # Verificar permissão ao colaborador da ocorrência
    if not can_user_access_colaborador(request.user, ocorrencia.colaborador):
        messages.error(request, "Acesso Negado. Você não tem permissão para deletar ocorrências deste colaborador.")
        return redirect("modulo_rh")
    
    # Verificar permissão geral para deletar ocorrências (superuser, staff, RH ou permissão Django)
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass
    
    permitido = False
    if request.user.is_superuser or request.user.is_staff:
        permitido = True
    elif request.user.has_perm('rh.delete_ocorrencia') or _has_perfil_rh_perm(request.user):
        # Permissão Django para deletar ocorrências ou Perfil RH/DP
        permitido = True
    elif usuario_logado:
        if usuario_logado.setor and "RH" in usuario_logado.setor.nome.upper():
            permitido = True
    
    if not permitido:
        messages.error(request, "Você não tem permissão para excluir ocorrências.")
        return redirect("modulo_rh")
    
    colaborador_id = ocorrencia.colaborador_id
    ocorrencia.delete()
    messages.success(request, "Ocorrência excluída com sucesso!")
    return redirect("detalhe_colaborador", colab_id=colaborador_id)


@login_required
def listar_ocorrencias_view(request):
    """Lista todas as ocorrências registradas, ordenadas por mais recentes primeiro."""
    if not _has_nav_view_access(request.user, 'listar_ocorrencias'):
        messages.error(request, "Acesso Negado. Você não tem permissão para visualizar ocorrências.")
        return redirect("modulo_rh")

    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass
    
    # Verificar permissão geral de acesso ao módulo
    # Permitir se tem permissão Django de visualizar ocorrências
    permitido = False
    if request.user.is_superuser or request.user.is_staff:
        permitido = True
    elif request.user.has_perm('rh.view_ocorrencia') or _has_perfil_rh_perm(request.user):
        # Permissão Django para ver ocorrências ou Perfil RH/DP
        permitido = True
    elif usuario_logado:
        if usuario_logado.setor and "RH" in usuario_logado.setor.nome.upper():
            permitido = True
        if HierarquiaSetor.objects.filter(gerente=usuario_logado).exists() or \
           HierarquiaSetor.objects.filter(supervisor=usuario_logado).exists():
            permitido = True
    
    if not permitido:
        messages.error(request, "Você não tem permissão para acessar a listagem de ocorrências.")
        return redirect("modulo_rh")
    
    # Obter todas as ocorrências ou filtradas por acesso
    if request.user.is_superuser or request.user.is_staff:
        ocorrencias = Ocorrencia.objects.all().select_related('colaborador', 'condutor').order_by('-data_ocorrencia')
    else:
        # Filtrar apenas colaboradores que o usuário tem acesso
        colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
        ocorrencias = Ocorrencia.objects.filter(colaborador__in=colaboradores_acessiveis).select_related('colaborador', 'condutor').order_by('-data_ocorrencia')
    
    # Filtros opcionais
    colaborador_id = request.GET.get('colaborador_id')
    tipo = request.GET.get('tipo')
    natureza = request.GET.get('natureza')
    
    if colaborador_id:
        ocorrencias = ocorrencias.filter(colaborador_id=colaborador_id)
    
    if tipo:
        ocorrencias = ocorrencias.filter(tipo=tipo)
    
    if natureza:
        ocorrencias = ocorrencias.filter(natureza=natureza)

    # Indicadores (sempre baseados no queryset filtrado, antes da paginação)
    natureza_counts_qs = ocorrencias.values('natureza').annotate(total=Count('id'))
    natureza_counts = {row['natureza']: row['total'] for row in natureza_counts_qs}
    indicadores = {
        'total': ocorrencias.count(),
        'positivas': natureza_counts.get('POSITIVA', 0),
        'negativas': natureza_counts.get('NEGATIVA', 0),
        'neutras': natureza_counts.get('NEUTRA', 0),
    }

    tipo_counts_qs = ocorrencias.values('tipo').annotate(total=Count('id')).order_by('-total', 'tipo')
    tipo_choices_dict = dict(Ocorrencia.TIPO_CHOICES)
    indicadores_tipos = [
        {
            'tipo': row['tipo'],
            'label': tipo_choices_dict.get(row['tipo'], row['tipo']),
            'total': row['total'],
        }
        for row in tipo_counts_qs
    ]
    
    # Paginação
    paginator = Paginator(ocorrencias, 20)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Dados para modal de visualização (apenas itens da página atual)
    ocorrencias_modal_data = {}
    for occ in page_obj.object_list:
        ocorrencias_modal_data[str(occ.id)] = {
            'id': occ.id,
            'colaborador': getattr(occ.colaborador, 'nome_completo', '-') or '-',
            'tipo': occ.get_tipo_display() if hasattr(occ, 'get_tipo_display') else (occ.tipo or '-'),
            'tipo_value': occ.tipo or '',
            'natureza': occ.get_natureza_display() if hasattr(occ, 'get_natureza_display') else (occ.natureza or '-'),
            'natureza_value': occ.natureza or '',
            'data_ocorrencia': occ.data_ocorrencia.isoformat() if occ.data_ocorrencia else '',
            'descricao': occ.descricao or '',
            'motivo': occ.motivo or '',
            'responsavel': (occ.condutor.get_full_name() or getattr(occ.condutor, 'username', '-')) if occ.condutor else '-',
            'evidencia_url': occ.arquivo_evidencia.url if getattr(occ, 'arquivo_evidencia', None) else '',
        }

    # Querystring para paginação mantendo filtros
    query_params = request.GET.copy()
    if 'page' in query_params:
        query_params.pop('page')
    querystring = query_params.urlencode()
    
    context = {
        'page_obj': page_obj,
        'ocorrencias': page_obj.object_list,
        'tipos': Ocorrencia.TIPO_CHOICES,
        'naturezas': Ocorrencia.NATUREZA_CHOICES,
        'colaboradores': Colaborador.objects.all().order_by('nome_completo') if (request.user.is_superuser or request.user.is_staff) else None,
        'total_ocorrencias': paginator.count,
        'indicadores': indicadores,
        'indicadores_tipos': indicadores_tipos,
        'ocorrencias_modal_data': ocorrencias_modal_data,
        'querystring': querystring,
    }
    
    return render(request, 'rh/ocorrencias_lista.html', context)


# ==============================================================================
# VIEWS DE FÉRIAS
# ==============================================================================

@login_required
@require_http_methods(["GET", "POST"])
def registrar_ferias_view(request, colab_id):
    """Registra novo período de férias para um colaborador."""
    colaborador = get_object_or_404(Colaborador, id=colab_id)
    
    # Verificar permissão de acesso ao colaborador
    if not can_user_manage_ferias_for(request.user, colaborador):
        messages.error(request, "Acesso Negado. Você não tem permissão para registrar férias para este colaborador.")
        return redirect("modulo_rh")
    
    if request.method == "POST":
        form = FeriasForm(request.POST)
        if form.is_valid():
            ferias = form.save(commit=False)
            ferias.colaborador = colaborador
            ferias.save()
            messages.success(request, "Férias registradas com sucesso!")
            return redirect('detalhe_colaborador', colab_id=colaborador.id)
        else:
            messages.error(request, "Verifique os dados do formulário.")
    else:
        form = FeriasForm()
    
    return render(request, 'rh/ferias_form.html', {
        "form": form, 
        "colaborador": colaborador,
        "titulo": "Registrar Férias"
    })


@login_required
@require_http_methods(["GET", "POST"])
def editar_ferias_view(request, colab_id, ferias_id):
    """Edita um período de férias existente."""
    ferias = get_object_or_404(Ferias, id=ferias_id, colaborador_id=colab_id)
    colaborador = ferias.colaborador
    
    # Verificar permissão de acesso ao colaborador
    if not can_user_manage_ferias_for(request.user, colaborador):
        messages.error(request, "Acesso Negado. Você não tem permissão para editar férias deste colaborador.")
        return redirect("modulo_rh")
    
    if request.method == "POST":
        form = FeriasForm(request.POST, instance=ferias)
        if form.is_valid():
            form.save()
            messages.success(request, "Registro de férias atualizado com sucesso!")
            return redirect('detalhe_colaborador', colab_id=colaborador.id)
        else:
            messages.error(request, "Verifique os dados do formulário.")
    else:
        form = FeriasForm(instance=ferias)
    
    return render(request, 'rh/ferias_form.html', {
        "form": form, 
        "colaborador": colaborador,
        "edicao": True,
        "titulo": "Editar Férias"
    })


@login_required
@require_http_methods(["POST"])
def excluir_ferias_view(request, colab_id, ferias_id):
    """Exclui um período de férias."""
    ferias = get_object_or_404(Ferias, id=ferias_id, colaborador_id=colab_id)
    colaborador = ferias.colaborador
    
    # Verificar permissão de acesso ao colaborador
    if not can_user_manage_ferias_for(request.user, colaborador):
        messages.error(request, "Acesso Negado. Você não tem permissão para excluir férias deste colaborador.")
        return redirect("modulo_rh")
    
    ferias.delete()
    
    # Atualiza o campo em_ferias do colaborador após exclusão
    hoje = date.today()
    ferias_ativas = Ferias.objects.filter(
        colaborador=colaborador,
        aprovada=True,
        data_inicio__lte=hoje,
        data_fim__gte=hoje
    ).exists()
    colaborador.em_ferias = ferias_ativas
    colaborador.save(update_fields=["em_ferias"])
    
    messages.success(request, "Registro de férias excluído com sucesso!")
    return redirect('detalhe_colaborador', colab_id=colaborador.id)


@login_required
def gestao_ferias_view(request):
    """Dashboard de gestão de férias com listagem completa."""
    usuario_logado = None
    try:
        usuario_logado = get_colaborador_for_user(request.user)
    except Exception:
        pass
    
    # Verificar permissão de acesso ao módulo
    permitido = False
    if (
        request.user.is_superuser or
        request.user.is_staff or
        request.user.has_perm("rh.view_ferias") or
        _has_perfil_rh_perm(request.user)
    ):
        permitido = True
    elif usuario_logado:
        setor_nome = (usuario_logado.setor.nome.upper() if usuario_logado.setor else "")
        if any(k in setor_nome for k in ["RH", "DP", "QUALIDADE"]):
            permitido = True
        if HierarquiaSetor.objects.filter(gerente=usuario_logado).exists() or \
           HierarquiaSetor.objects.filter(diretor=usuario_logado).exists():
            permitido = True

    if not permitido:
        messages.error(request, "Você não tem permissão para acessar a gestão de férias.")
        return redirect("modulo_rh")
    
    try:
        # Obter todas as férias ou apenas das que o usuário pode acessar
        if request.user.is_superuser or request.user.is_staff:
            ferias_qs = Ferias.objects.all().select_related('colaborador').order_by('-data_inicio')
        else:
            try:
                colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
                ferias_qs = Ferias.objects.filter(
                    colaborador__in=colaboradores_acessiveis
                ).select_related('colaborador').order_by('-data_inicio')
            except Exception as e:
                logger.error(f"Erro ao obter colaboradores acessíveis: {e}")
                ferias_qs = Ferias.objects.none()
        
        # Filtros
        status = request.GET.get('status', '').strip()
        aprovada = request.GET.get('aprovada', '').strip()
        colaborador_id = request.GET.get('colaborador_id', '').strip()
        
        if status:
            ferias_qs = ferias_qs.filter(status=status)
        
        if aprovada:
            if aprovada == '1':
                ferias_qs = ferias_qs.filter(aprovada=True)
            elif aprovada == '0':
                ferias_qs = ferias_qs.filter(aprovada=False)
        
        if colaborador_id:
            try:
                ferias_qs = ferias_qs.filter(colaborador_id=int(colaborador_id))
            except (ValueError, TypeError):
                pass
        
        # Paginação
        paginator = Paginator(ferias_qs, 25)
        page = request.GET.get('page', '1').strip()
        try:
            page_num = int(page) if page else 1
            ferias_page = paginator.page(page_num)
        except Exception as e:
            logger.error(f"Erro ao paginar férias: {e}")
            ferias_page = paginator.page(1)
        
        # Estatísticas
        hoje = date.today()
        total_ferias = paginator.count
        
        # KPIs
        ferias_em_andamento = Ferias.objects.filter(
            aprovada=True,
            data_inicio__lte=hoje,
            data_fim__gte=hoje
        ).count()
        
        ferias_vencidas = Ferias.objects.filter(
            aprovada=True,
            data_fim__lt=hoje,
            status__in=['PLANEJADO', 'EM_ANDAMENTO']
        ).count()
        
        ferias_pendentes_aprovacao = Ferias.objects.filter(
            aprovada=False
        ).count()
        
        # Colaboradores para filtro
        if request.user.is_superuser or request.user.is_staff or _has_special_registrar_ferias_todos_perm(request.user):
            colaboradores = Colaborador.objects.all().order_by('nome_completo')
        else:
            try:
                colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
                colaboradores = colaboradores_acessiveis.order_by('nome_completo')
            except Exception:
                colaboradores = Colaborador.objects.none()
        
        ctx = {
            "ferias_page": ferias_page,
            "ferias": ferias_page.object_list,
            "status_choices": Ferias.STATUS_CHOICES,
            "colaboradores": colaboradores,
            "total_ferias": total_ferias,
            "ferias_em_andamento": ferias_em_andamento,
            "ferias_vencidas": ferias_vencidas,
            "ferias_pendentes_aprovacao": ferias_pendentes_aprovacao,
            "colaborador_logado": usuario_logado,
            "status_filtro": status,
            "aprovada_filtro": aprovada,
            "colaborador_filtro": colaborador_id,
            "config_ferias": ConfiguracaoFerias.get_config(),
        }
        
        return render(request, "rh/gestao_ferias.html", ctx)
        
    except Exception as e:
        logger.error(f"Erro fatal na gestão de férias: {e}", exc_info=True)
        messages.error(request, f"Erro ao carregar gestão de férias: {str(e)}")
        return redirect("modulo_rh")


@login_required
def exportar_ferias_view(request):
    """
    Exporta registros de férias para Excel no mesmo formato do template de importação.
    Colunas: Matrícula | Data Início | Data Fim | Dias Solicitados | Aprovada | Descrição | Status | Colaborador
    """
    import io
    from django.http import HttpResponse

    # Verificar permissão
    permitido = False
    if request.user.is_superuser or request.user.is_staff or _has_perfil_rh_perm(request.user):
        permitido = True
    else:
        try:
            usuario_logado = get_colaborador_for_user(request.user)
            if usuario_logado:
                setor_nome = (usuario_logado.setor.nome.upper() if usuario_logado.setor else "")
                if any(k in setor_nome for k in ["RH", "DP", "QUALIDADE"]):
                    permitido = True
        except Exception:
            pass
    
    if not permitido:
        messages.error(request, "Você não tem permissão para exportar férias.")
        return redirect("rh:gestao_ferias")
    
    try:
        from shared import planilha as pd
        
        # Buscar todas as férias
        ferias_qs = Ferias.objects.select_related('colaborador').order_by(
            'colaborador__nome_completo', '-data_inicio'
        )
        
        # Aplicar filtros se existirem (mesmos filtros da tela)
        status = request.GET.get('status', '')
        aprovada = request.GET.get('aprovada', '')
        colaborador_id = request.GET.get('colaborador', '')
        
        if status:
            ferias_qs = ferias_qs.filter(status=status)
        if aprovada:
            if aprovada == '1':
                ferias_qs = ferias_qs.filter(aprovada=True)
            elif aprovada == '0':
                ferias_qs = ferias_qs.filter(aprovada=False)
        if colaborador_id:
            ferias_qs = ferias_qs.filter(colaborador_id=colaborador_id)
        
        # Preparar dados para o DataFrame
        dados = []
        for f in ferias_qs:
            dados.append({
                'Matrícula': f.colaborador.matricula or '',
                'Data Início': f.data_inicio.strftime('%d/%m/%Y') if f.data_inicio else '',
                'Data Fim': f.data_fim.strftime('%d/%m/%Y') if f.data_fim else '',
                'Dias Solicitados': f.dias_solicitados,
                'Aprovada': 'SIM' if f.aprovada else 'NÃO',
                'Descrição': f.descricao or '',
                'Status': f.get_status_display(),
                'Colaborador': f.colaborador.nome_completo
            })
        
        # Criar DataFrame
        df = pd.DataFrame(dados)
        
        # Se não houver dados, criar DataFrame vazio com cabeçalhos
        if df.empty:
            df = pd.DataFrame(columns=[
                'Matrícula', 'Data Início', 'Data Fim', 'Dias Solicitados', 
                'Aprovada', 'Descrição', 'Status', 'Colaborador'
            ])
        
        # Criar arquivo Excel em memória
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Férias')
            
            # Ajustar largura das colunas
            worksheet = writer.sheets['Férias']
            for col in worksheet.columns:
                max_len = max(len(str(cell.value or '')) for cell in col)
                col_letter = col[0].column_letter
                worksheet.column_dimensions[col_letter].width = max(max_len + 3, 12)
        
        output.seek(0)
        
        # Criar response
        response = HttpResponse(
            output.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        
        from datetime import datetime
        filename = f"ferias_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        
        logger.info(f"📊 Exportação de férias realizada por {request.user.username}: {len(dados)} registros")
        
        return response
        
    except Exception as e:
        logger.error(f"❌ Erro ao exportar férias: {str(e)}", exc_info=True)
        messages.error(request, f"Erro ao exportar férias: {str(e)}")
        return redirect("rh:gestao_ferias")
@require_POST
@login_required
def criar_vencimento_ferias_view(request, colab_id):
    """Cria um novo registro de Vencimento de Férias (Período Aquisitivo)"""
    alvo = get_object_or_404(Colaborador, id=colab_id)
    
    if not can_user_manage_ferias_for(request.user, alvo):
        messages.error(request, "Acesso Negado.")
        return redirect("rh:detalhe_colaborador", colab_id=alvo.id)
        
    form = VencimentoFeriasForm(request.POST)
    if form.is_valid():
        vencimento = form.save(commit=False)
        vencimento.colaborador = alvo
        vencimento.save()
        messages.success(request, "Período Aquisitivo cadastrado com sucesso!")
    else:
        messages.error(request, "Erro ao cadastrar Período Aquisitivo. Verifique os dados fornecidos.")
        
    return redirect("rh:detalhe_colaborador", colab_id=alvo.id)

@login_required
def excluir_vencimento_ferias_view(request, colab_id, venc_id):
    alvo = get_object_or_404(Colaborador, id=colab_id)
    if not can_user_manage_ferias_for(request.user, alvo):
        messages.error(request, "Acesso Negado.")
        return redirect("rh:detalhe_colaborador", colab_id=alvo.id)
        
    venc = get_object_or_404(VencimentoFerias, id=venc_id, colaborador=alvo)
    venc.delete()
    messages.success(request, "Vencimento de Férias removido com sucesso!")
    return redirect("rh:detalhe_colaborador", colab_id=alvo.id)
@login_required
def grid_ferias_view(request):
    """Visualização em formato de grid por setor para as férias"""
    from datetime import date
    from django.db.models import Q
    from collections import defaultdict
    
    # Obtém o ano atual ou o ano selecionado
    ano_atual = date.today().year
    try:
        ano = int(request.GET.get('ano', ano_atual))
    except ValueError:
        ano = ano_atual
        
    meses = [
        (1, 'Janeiro'), (2, 'Fevereiro'), (3, 'Março'),
        (4, 'Abril'), (5, 'Maio'), (6, 'Junho'),
        (7, 'Julho'), (8, 'Agosto'), (9, 'Setembro'),
        (10, 'Outubro'), (11, 'Novembro'), (12, 'Dezembro')
    ]
    
    # Filtros e Agrupamentos
    setor_id = request.GET.get('setor_id', '')
    turno = request.GET.get('turno', '')
    lider_id = request.GET.get('lider_id', '')
    ordem_agrupamento = request.GET.get('ordem_agrupamento', '')
    agrupamentos_ativos = [x for x in ordem_agrupamento.split(',') if x in ('lideranca', 'turno')]

    
    # Base query for ferias that intersect the selected year
    base_query = Q(data_inicio__year=ano) | Q(data_fim__year=ano)
    ferias_do_ano = Ferias.objects.filter(base_query).select_related('colaborador__setor')
    
    if setor_id:
        ferias_do_ano = ferias_do_ano.filter(colaborador__setor_id=setor_id)
    if turno:
        ferias_do_ano = ferias_do_ano.filter(colaborador__turno=turno)
    if lider_id:
        ferias_do_ano = ferias_do_ano.filter(colaborador__lider_id=lider_id)
        
    # Popular opções dos filtros (semelhante ao gestao_ferias)
    from organization.models import Setor
    from core.models import TURNOS_CHOICES
    
    setores_filtro = Setor.objects.all().order_by('nome')
    turnos_filtro = TURNOS_CHOICES
    # Pegar apenas colaboradores que são líderes de alguém
    lideres_filtro = Colaborador.objects.filter(liderados__isnull=False).distinct().order_by('nome_completo')
    
    from datetime import date as date_cls
    import calendar
    from collections import defaultdict

    def get_global_predominancia(d_inicio, d_fim):
        """Retorna (ano, mes) de maior predominancia, calculando em todo o periodo das ferias."""
        dias_por_mes_ano = defaultdict(int)
        y, m = d_inicio.year, d_inicio.month
        while (y, m) <= (d_fim.year, d_fim.month):
            inicio_mes = date_cls(y, m, 1)
            ultimo_dia = calendar.monthrange(y, m)[1]
            fim_mes = date_cls(y, m, ultimo_dia)
            
            inicio_periodo = max(d_inicio, inicio_mes)
            fim_periodo = min(d_fim, fim_mes)
            dias = (fim_periodo - inicio_periodo).days + 1
            if dias > 0:
                dias_por_mes_ano[(y, m)] = dias
                
            m += 1
            if m > 12:
                m = 1
                y += 1
                
        if not dias_por_mes_ano:
            return (d_inicio.year, d_inicio.month)
            
        return max(dias_por_mes_ano.keys(), key=lambda k: (dias_por_mes_ano[k], -k[0], -k[1]))

    # Mapeamento do grid (linhas e colunas de meses)
    matrix = {mes_num: defaultdict(list) for mes_num, _ in meses}
    paths_com_ferias = set()
    
    for f in ferias_do_ano:
        setor_nome = f.colaborador.setor.nome if f.colaborador.setor else 'OUTROS'
        lider_nome = f.colaborador.lider.nome_abreviado if f.colaborador.lider else 'Sem Líder'
        turno_nome = dict(turnos_filtro).get(f.colaborador.turno, 'Sem Turno')
        
        path = [setor_nome]
        for agrupar in agrupamentos_ativos:
            if agrupar == 'lideranca':
                path.append(lider_nome)
            elif agrupar == 'turno':
                path.append(turno_nome)
                
        path_tuple = tuple(path)
        paths_com_ferias.add(path_tuple)
        
        # Calcular qual mês e ano tem a predominância global
        pred_ano, pred_mes = get_global_predominancia(f.data_inicio, f.data_fim)
        
        # Se a predominância global não for neste ano, ignorar a exibição
        if pred_ano != ano:
            continue
        
        mes_predominante = pred_mes
        
        matrix[mes_predominante][path_tuple].append({
                'colaborador': f.colaborador.nome_abreviado,
                'inicio': f.data_inicio.strftime('%d/%m'),
                'fim': f.data_fim.strftime('%d/%m')
            })
            
    # Função de ordenação
    def sort_key(p):
        return tuple(('Z', 'OUTROS') if x in ('OUTROS', 'Sem Líder', 'Sem Turno') else ('A', x) for x in p)
    
    ordered_paths = sorted(list(paths_com_ferias), key=sort_key)
    
    # Construir headers dinâmicos
    depth = len(agrupamentos_ativos) + 1
    headers_rows = []
    
    if ordered_paths:
        for level in range(depth):
            row = []
            current_val = None
            colspan = 0
            
            for path in ordered_paths:
                group_key = path[:level+1]
                if current_val is None:
                    current_val = group_key
                    colspan = 1
                elif current_val == group_key:
                    colspan += 1
                else:
                    row.append({'nome': current_val[-1], 'colspan': colspan})
                    current_val = group_key
                    colspan = 1
                    
            if current_val is not None:
                row.append({'nome': current_val[-1], 'colspan': colspan})
                
            headers_rows.append(row)
    else:
        # Tabela vazia
        headers_rows = [[{'nome': 'Nenhum registro', 'colspan': 1}]]
        ordered_paths = [('Nenhum registro',)]
    
    # Pre-calcular grid lines para o template
    grid_lines = []
    for mes_num, mes_nome in meses:
        cells = []
        for path in ordered_paths:
            cells.append(matrix[mes_num][path])
        grid_lines.append({
            'mes_nome': mes_nome,
            'setores': cells
        })
    
    ctx = {
        'ano': ano,
        'headers_rows': headers_rows,
        'grid_lines': grid_lines,
        'anos_disponiveis': range(ano_atual - 2, ano_atual + 3),
        
        # Filtros options
        'setores_filtro': setores_filtro,
        'turnos_filtro': turnos_filtro,
        'lideres_filtro': lideres_filtro,
        
        # Filtros selecionados
        'setor_id': setor_id,
        'turno': turno,
        'lider_id': lider_id,
        'ordem_agrupamento': ordem_agrupamento,
        'agrupamentos_ativos': agrupamentos_ativos,
        
        # Para o modal de registro de férias
        'colaboradores': Colaborador.objects.filter(is_active=True).select_related('setor').order_by('nome_completo'),
    }
    
    return render(request, 'rh/grid_ferias.html', ctx)


@login_required
def projecao_mensal_ferias_view(request):
    """Visualização de Projeção Mensal de férias — cards por mês com todas as pessoas independente de setor."""
    from datetime import date
    import calendar
    from django.db.models import Q

    ano_atual = date.today().year
    try:
        ano = int(request.GET.get('ano', ano_atual))
    except ValueError:
        ano = ano_atual

    meses = [
        (1, 'Janeiro'), (2, 'Fevereiro'), (3, 'Março'),
        (4, 'Abril'), (5, 'Maio'), (6, 'Junho'),
        (7, 'Julho'), (8, 'Agosto'), (9, 'Setembro'),
        (10, 'Outubro'), (11, 'Novembro'), (12, 'Dezembro')
    ]

    # Filtros opcionais
    from organization.models import Setor
    from core.models import TURNOS_CHOICES

    setor_id = request.GET.get('setor_id', '')
    turno = request.GET.get('turno', '')
    lider_id = request.GET.get('lider_id', '')

    setores_filtro = Setor.objects.all().order_by('nome')
    turnos_filtro = TURNOS_CHOICES
    lideres_filtro = Colaborador.objects.filter(liderados__isnull=False).distinct().order_by('nome_completo')

    base_q = Q(data_inicio__year=ano) | Q(data_fim__year=ano)
    ferias_qs = Ferias.objects.filter(base_q).select_related('colaborador__setor', 'colaborador__lider')

    if setor_id:
        ferias_qs = ferias_qs.filter(colaborador__setor_id=setor_id)
    if turno:
        ferias_qs = ferias_qs.filter(colaborador__turno=turno)
    if lider_id:
        ferias_qs = ferias_qs.filter(colaborador__lider_id=lider_id)

    # Distribuir férias por mês predominante globalmente
    from collections import defaultdict
    from datetime import date as date_cls
    import calendar
    
    def get_global_predominancia(d_inicio, d_fim):
        dias_por_mes_ano = defaultdict(int)
        y, m = d_inicio.year, d_inicio.month
        while (y, m) <= (d_fim.year, d_fim.month):
            inicio_mes = date_cls(y, m, 1)
            ultimo_dia = calendar.monthrange(y, m)[1]
            fim_mes = date_cls(y, m, ultimo_dia)
            
            inicio_periodo = max(d_inicio, inicio_mes)
            fim_periodo = min(d_fim, fim_mes)
            dias = (fim_periodo - inicio_periodo).days + 1
            if dias > 0:
                dias_por_mes_ano[(y, m)] = dias
                
            m += 1
            if m > 12:
                m = 1
                y += 1
                
        if not dias_por_mes_ano:
            return (d_inicio.year, d_inicio.month)
            
        return max(dias_por_mes_ano.keys(), key=lambda k: (dias_por_mes_ano[k], -k[0], -k[1]))

    mes_map = {m: [] for m, _ in meses}

    for f in ferias_qs:
        pred_ano, pred_mes = get_global_predominancia(f.data_inicio, f.data_fim)
        
        if pred_ano != ano:
            continue
            
        mes_predominante = pred_mes

        setor_nome = f.colaborador.setor.nome if f.colaborador.setor else 'Sem Setor'
        turno_display = dict(TURNOS_CHOICES).get(f.colaborador.turno, f.colaborador.turno or '—')
        lider_nome = f.colaborador.lider.nome_abreviado if f.colaborador.lider else None

        mes_map[mes_predominante].append({
            'ferias_id': f.id,
            'colab_id': f.colaborador.id,
            'colaborador': f.colaborador.nome_completo,
            'colaborador_abrev': f.colaborador.nome_abreviado,
            'setor': setor_nome,
            'turno': turno_display,
            'lider': lider_nome,
            'inicio': f.data_inicio.strftime('%d/%m'),
            'fim': f.data_fim.strftime('%d/%m'),
            'data_inicio_iso': f.data_inicio.strftime('%Y-%m-%d'),
            'data_fim_iso': f.data_fim.strftime('%Y-%m-%d'),
            'dias': f.dias_solicitados,
            'status': f.status,
            'aprovada': f.aprovada,
            'descricao': f.descricao or '',
        })

    # Agrupamentos opcionais dentro de cada card
    ordem_agrupamento = request.GET.get('ordem_agrupamento', '')
    agrupamentos_ativos = [x for x in ordem_agrupamento.split(',') if x in ('lider', 'setor', 'turno')]
    
    # Mapa de chave de agrupamento para campo do dict de pessoa
    AGRUPAR_KEY = {'lider': 'lider_grupo', 'setor': 'setor', 'turno': 'turno'}

    # Lider para agrupamento (usa "Sem Líder" se None)
    for m in mes_map:
        for p in mes_map[m]:
            p['lider_grupo'] = p['lider'] if p['lider'] else 'Sem Líder'

    # Ordenar cada mês por nome
    for m in mes_map:
        mes_map[m].sort(key=lambda x: x['colaborador'])

    # Função que agrupa recursivamente até 3 níveis
    def build_groups(pessoas, keys):
        if not keys:
            return None
        key_field = AGRUPAR_KEY.get(keys[0], keys[0])
        groups = {}
        order = []
        for p in pessoas:
            k = p.get(key_field) or '—'
            if k not in groups:
                groups[k] = []
                order.append(k)
            groups[k].append(p)
        result = []
        for k in sorted(order):
            result.append({
                'label': k,
                'pessoas': groups[k],
                'subgrupos': build_groups(groups[k], keys[1:]),
            })
        return result

    cards = []
    for mes_num, mes_nome in meses:
        pessoas = mes_map[mes_num]
        grupos = build_groups(pessoas, agrupamentos_ativos) if agrupamentos_ativos else None
        cards.append({
            'mes_num': mes_num,
            'mes_nome': mes_nome,
            'pessoas': pessoas,
            'grupos': grupos,
            'total': len(pessoas),
        })

    ctx = {
        'ano': ano,
        'anos_disponiveis': range(ano_atual - 2, ano_atual + 3),
        'cards': cards,
        'total_ano': sum(c['total'] for c in cards),
        'setores_filtro': setores_filtro,
        'turnos_filtro': turnos_filtro,
        'lideres_filtro': lideres_filtro,
        'setor_id': setor_id,
        'turno': turno,
        'lider_id': lider_id,
        'ordem_agrupamento': ordem_agrupamento,
        'agrupamentos_ativos': agrupamentos_ativos,
        'colaboradores': Colaborador.objects.filter(is_active=True).select_related('setor').order_by('nome_completo'),
        'config_ferias': ConfiguracaoFerias.get_config(),
    }
    return render(request, 'rh/projecao_mensal.html', ctx)


# ==================== API ENDPOINTS ====================

from django.http import JsonResponse


@login_required
def api_ferias_detail(request, ferias_id):
    """GET: retorna dados da férias como JSON. POST: atualiza os campos editáveis."""
    import json
    from datetime import datetime as dt_parse

    ferias = get_object_or_404(Ferias, id=ferias_id)

    if request.method in ['DELETE', 'POST'] and (request.method == 'DELETE' or request.POST.get('action') == 'delete'):
        try:
            if not can_user_manage_ferias_for(request.user, ferias.colaborador):
                return JsonResponse({'ok': False, 'message': 'Acesso Negado. Você não tem permissão para excluir férias deste colaborador.'}, status=403)
            
            colaborador = ferias.colaborador
            ferias.delete()

            hoje = date.today()
            ferias_ativas = Ferias.objects.filter(
                colaborador=colaborador,
                aprovada=True,
                data_inicio__lte=hoje,
                data_fim__gte=hoje
            ).exists()
            colaborador.em_ferias = ferias_ativas
            colaborador.save(update_fields=["em_ferias"])

            return JsonResponse({'ok': True, 'message': 'Férias excluídas com sucesso!'})
        except Exception as e:
            logger.error(f"Erro ao excluir férias API: {e}", exc_info=True)
            return JsonResponse({'ok': False, 'message': str(e)}, status=400)

    if request.method == 'POST':
        try:
            is_json = (request.content_type and 'application/json' in request.content_type.lower())
            if is_json:
                data = json.loads(request.body.decode('utf-8') if isinstance(request.body, bytes) else request.body)
            else:
                data = request.POST

            if not can_user_manage_ferias_for(request.user, ferias.colaborador):
                return JsonResponse({'ok': False, 'message': 'Acesso Negado. Você não tem permissão para editar férias deste colaborador.'}, status=403)

            if data.get('data_inicio'):
                d_ini_val = data.get('data_inicio')
                if isinstance(d_ini_val, str):
                    ferias.data_inicio = dt_parse.strptime(d_ini_val, '%Y-%m-%d').date()
                else:
                    ferias.data_inicio = d_ini_val

            if data.get('data_fim'):
                d_fim_val = data.get('data_fim')
                if isinstance(d_fim_val, str):
                    ferias.data_fim = dt_parse.strptime(d_fim_val, '%Y-%m-%d').date()
                else:
                    ferias.data_fim = d_fim_val

            if data.get('dias_solicitados'):
                ferias.dias_solicitados = int(data.get('dias_solicitados'))

            if 'status' in data and data.get('status'):
                ferias.status = data.get('status')

            if 'aprovada' in data:
                val = data.get('aprovada')
                ferias.aprovada = val in [True, 'true', 'on', '1', 1]
            else:
                ferias.aprovada = False

            # Validação de regras de mês para abono e 13º
            config = ConfiguracaoFerias.get_config()
            mes = ferias.data_inicio.month if ferias.data_inicio else 1

            if 'abono_salarial' in data:
                val = data.get('abono_salarial')
                quer_abono = val in [True, 'true', 'on', '1', 1]
                if quer_abono and not config.permite_abono(mes):
                    return JsonResponse({'ok': False, 'message': f'Abono Salarial não é permitido para o mês {mes}.'}, status=400)
                ferias.abono_salarial = quer_abono
            else:
                ferias.abono_salarial = False

            if 'adiantamento_13' in data:
                val = data.get('adiantamento_13')
                quer_adiantamento = val in [True, 'true', 'on', '1', 1]
                if quer_adiantamento and not config.permite_adiantamento_13(mes):
                    return JsonResponse({'ok': False, 'message': f'Adiantamento de 13º Salário não é permitido para o mês {mes}.'}, status=400)
                ferias.adiantamento_13 = quer_adiantamento
            else:
                ferias.adiantamento_13 = False

            if 'descricao' in data:
                ferias.descricao = data.get('descricao')

            ferias.save()

            hoje = date.today()
            ferias_ativas = Ferias.objects.filter(
                colaborador=ferias.colaborador,
                aprovada=True,
                data_inicio__lte=hoje,
                data_fim__gte=hoje
            ).exists()
            ferias.colaborador.em_ferias = ferias_ativas
            ferias.colaborador.save(update_fields=["em_ferias"])

            return JsonResponse({'ok': True, 'message': 'Férias atualizadas com sucesso!'})
        except Exception as e:
            logger.error(f"Erro ao salvar férias API: {e}", exc_info=True)
            return JsonResponse({'ok': False, 'message': str(e)}, status=400)

    # GET
    return JsonResponse({
        'id': ferias.id,
        'colaborador': ferias.colaborador.nome_completo,
        'colab_id': ferias.colaborador.id,
        'matricula_global': ferias.colaborador.matricula_global or '',
        'cpf': (ferias.colaborador.cpf_formatado or '') if can_user_see_cpf(request.user) else '',
        'setor': ferias.colaborador.setor.nome if ferias.colaborador.setor else '—',
        'turno': ferias.colaborador.turno or '—',
        'lider': ferias.colaborador.lider.nome_abreviado if ferias.colaborador.lider else None,
        'data_inicio': ferias.data_inicio.strftime('%Y-%m-%d'),
        'data_fim': ferias.data_fim.strftime('%Y-%m-%d'),
        'dias_solicitados': ferias.dias_solicitados,
        'status': ferias.status,
        'status_display': ferias.get_status_display(),
        'aprovada': ferias.aprovada,
        'abono_salarial': ferias.abono_salarial,
        'adiantamento_13': ferias.adiantamento_13,
        'descricao': ferias.descricao or '',
    })


@login_required
def api_configuracao_ferias(request):
    """GET: Retorna os meses permitidos. POST: Atualiza os meses permitidos para Abono e 13º."""
    import json
    config = ConfiguracaoFerias.get_config()

    if request.method == 'POST':
        if not (
            request.user.is_superuser
            or request.user.is_staff
            or request.user.has_perm('rh.change_ferias')
            or request.user.has_perm(SPECIAL_FERIAS_CONFIGURACAO_PERM)
        ):
            return JsonResponse({'ok': False, 'message': 'Sem permissão para alterar configurações.'}, status=403)
        try:
            is_json = (request.content_type and 'application/json' in request.content_type.lower())
            if is_json:
                data = json.loads(request.body.decode('utf-8') if isinstance(request.body, bytes) else request.body)
                meses_abono = data.get('meses_abono_salarial', [])
                meses_13 = data.get('meses_adiantamento_13', [])
            else:
                meses_abono = request.POST.getlist('meses_abono_salarial')
                meses_13 = request.POST.getlist('meses_adiantamento_13')

            config.meses_abono_salarial = [int(m) for m in meses_abono if str(m).isdigit()]
            config.meses_adiantamento_13 = [int(m) for m in meses_13 if str(m).isdigit()]
            config.save()
            return JsonResponse({'ok': True, 'message': 'Configurações de férias atualizadas!'})
        except Exception as e:
            return JsonResponse({'ok': False, 'message': str(e)}, status=400)

    return JsonResponse({
        'meses_abono_salarial': config.meses_abono_salarial or [],
        'meses_adiantamento_13': config.meses_adiantamento_13 or [],
    })


@login_required
def api_colaboradores(request):
    """API para buscar colaboradores com filtros"""
    colaboradores = Colaborador.objects.select_related('setor', 'lider', 'supervisor').all()
    
    # Aplicar filtros
    q = request.GET.get('q', '').strip()
    if q:
        colaboradores = colaboradores.filter(
            Q(nome_completo__icontains=q) |
            Q(matricula__icontains=q)
        )
    
    setor_id = request.GET.get('setor', '').strip()
    if setor_id:
        colaboradores = colaboradores.filter(setor_id=setor_id)
    
    cargo = request.GET.get('cargo', '').strip()
    if cargo:
        colaboradores = colaboradores.filter(cargo__icontains=cargo)
    
    grupo = request.GET.get('grupo', '').strip()
    if grupo:
        colaboradores = colaboradores.filter(grupo__icontains=grupo)
    
    turno = request.GET.get('turno', '').strip()
    if turno:
        colaboradores = colaboradores.filter(turno=turno)
    
    lider_id = request.GET.get('lider', '').strip()
    if lider_id:
        colaboradores = colaboradores.filter(lider_id=lider_id)
    
    supervisor_id = request.GET.get('supervisor', '').strip()
    if supervisor_id:
        colaboradores = colaboradores.filter(supervisor_id=supervisor_id)
    
    # Limitar resultado
    colaboradores = colaboradores.order_by('nome_completo')[:200]
    
    # Formatar resposta
    data = {
        'colaboradores': [
            {
                'id': c.id,
                'nome': c.nome_completo,
                'matricula': c.matricula,
                'cargo': c.cargo or '',
                'setor': c.setor.nome if c.setor else '',
                'grupo': c.grupo or '',
                'turno': c.get_turno_display() if c.turno else '',
            }
            for c in colaboradores
        ]
    }
    
    return JsonResponse(data)


@login_required
def api_setores(request):
    """API para listar setores"""
    setores = Setor.objects.all().order_by('nome')
    
    data = {
        'setores': [
            {
                'id': s.id,
                'nome': s.nome
            }
            for s in setores
        ]
    }
    
    return JsonResponse(data)


@login_required
def api_cargos(request):
    """API para listar cargos únicos"""
    cargos = Colaborador.objects.exclude(
        cargo__isnull=True
    ).exclude(
        cargo=''
    ).values_list('cargo', flat=True).distinct().order_by('cargo')
    
    data = {
        'cargos': list(cargos)
    }
    
    return JsonResponse(data)


@login_required
def api_grupos(request):
    """API para listar grupos únicos"""
    grupos = Colaborador.objects.exclude(
        grupo__isnull=True
    ).exclude(
        grupo=''
    ).values_list('grupo', flat=True).distinct().order_by('grupo')
    
    data = {
        'grupos': list(grupos)
    }
    
    return JsonResponse(data)


@login_required
def api_lideres(request):
    """API para listar líderes (colaboradores que são líderes de alguém)"""
    lideres = Colaborador.objects.filter(
        liderados__isnull=False
    ).distinct().order_by('nome_completo')
    
    data = {
        'lideres': [
            {
                'id': l.id,
                'nome': l.nome_completo
            }
            for l in lideres
        ]
    }
    
    return JsonResponse(data)


@login_required
def api_supervisores(request):
    """API para listar supervisores (colaboradores que são supervisores de alguém)"""
    supervisores = Colaborador.objects.filter(
        supervisionados__isnull=False
    ).distinct().order_by('nome_completo')
    
    data = {
        'supervisores': [
            {
                'id': s.id,
                'nome': s.nome_completo
            }
            for s in supervisores
        ]
    }
    
    return JsonResponse(data)


@login_required
def criar_ferias_view(request, colab_id=None):
    """Criar um novo período de férias para um colaborador."""
    # Se colab_id foi fornecido, usar esse colaborador
    if colab_id:
        colaborador = get_object_or_404(Colaborador, id=colab_id)
        
        # Verificar permissão de acesso ao colaborador
        if not can_user_manage_ferias_for(request.user, colaborador):
            messages.error(request, "Acesso Negado. Você não tem permissão para registrar férias deste colaborador.")
            return redirect("modulo_rh")
    else:
        # Se não fornecido, usar o colaborador logado (se houver)
        try:
            colaborador = get_colaborador_for_user(request.user)
            if not colaborador:
                messages.error(request, "Você não está associado a um colaborador.")
                return redirect("modulo_rh")
        except Exception:
            messages.error(request, "Erro ao obter seu perfil.")
            return redirect("modulo_rh")
    
    if request.method == "POST":
        form = FeriasForm(request.POST)
        if form.is_valid():
            ferias = form.save(commit=False)
            ferias.colaborador = colaborador
            ferias.save()
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                from django.http import JsonResponse
                return JsonResponse({'ok': True, 'message': 'Férias registradas com sucesso!'})
            messages.success(request, "Registro de férias criado com sucesso!")
            return redirect('rh:gestao_ferias')
        else:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                from django.http import JsonResponse
                return JsonResponse({'ok': False, 'message': 'Verifique os dados do formulário.', 'errors': form.errors}, status=400)
            messages.error(request, "Verifique os dados do formulário.")
    else:
        form = FeriasForm()
    
    return render(request, 'rh/ferias_form.html', {
        "form": form,
        "colaborador": colaborador,
        "edicao": False,
        "titulo": "Registrar Novas Férias"
    })


@login_required
def atualizar_status_ferias_view(request):
    """View para atualizar status de férias em massa."""
    # Verificar permissão - staff/superuser, setor RH ou permissões de navegação
    permitido = False
    if (
        request.user.is_superuser
        or request.user.is_staff
        or request.user.has_perm(FERIAS_STATUS_PERM)
        or _has_perfil_rh_perm(request.user)
    ):
        permitido = True
    else:
        try:
            usuario_logado = get_colaborador_for_user(request.user)
            if usuario_logado:
                setor_nome = (usuario_logado.setor.nome.upper() if usuario_logado.setor else "")
                if any(k in setor_nome for k in ["RH", "DP", "QUALIDADE"]):
                    permitido = True
        except Exception:
            pass
    
    if not permitido:
        messages.error(request, "Você não tem permissão para executar essa ação.")
        return redirect("rh:gestao_ferias")
    
    try:
        # Importar a lógica da task do módulo correto e executar de forma síncrona
        from rh.tasks.ferias_tasks import atualizar_status_ferias_logic
        
        logger.info("🔄 Iniciando atualização de status de férias...")
        result = atualizar_status_ferias_logic()
        logger.info(f"📊 Resultado da atualização: {result}")
        
        if result.get("success"):
            em_andamento = result.get("em_andamento", 0)
            concluidas = result.get("concluidas", 0)
            desatualizar = result.get("desatualizar", 0)
            total = result.get("total", 0)
            
            message = "✅ Atualização concluída!"
            details = []
            if em_andamento > 0:
                details.append(f"{em_andamento} para EM_ANDAMENTO")
            if concluidas > 0:
                details.append(f"{concluidas} para CONCLUIDO")
            if desatualizar > 0:
                details.append(f"{desatualizar} colaboradores desatualizados")
            
            if details:
                message += " " + ", ".join(details)
            else:
                message += " (Nenhum registro necessitava de atualização)"
            
            messages.success(request, message)
            logger.info(f"✅ Mensagem enviada ao usuário: {message}")
        else:
            error = result.get("error", "Erro desconhecido na atualização")
            logger.error(f"❌ Erro na atualização: {error}")
            messages.error(request, f"Erro ao atualizar: {error}")
            
    except Exception as e:
        logger.error(f"❌ Exceção ao atualizar status de férias: {e}", exc_info=True)
        messages.error(request, f"Erro ao executar atualização: {str(e)}")
    
    return redirect("rh:gestao_ferias")


def importar_ferias_view(request):
    """
    View para importação em massa de férias via arquivo CSV/Excel
    """
    if not request.user.is_authenticated:
        messages.error(request, "Você deve estar autenticado para acessar esta página.")
        return redirect("login")

    # Verificar permissão
    permitido = False
    if request.user.is_superuser or request.user.is_staff or _has_perfil_rh_perm(request.user):
        permitido = True
    else:
        try:
            usuario_logado = get_colaborador_for_user(request.user)
            if usuario_logado:
                setor_nome = (usuario_logado.setor.nome.upper() if usuario_logado.setor else "")
                if any(k in setor_nome for k in ["RH", "DP", "QUALIDADE"]):
                    permitido = True
        except Exception:
            pass
    
    if not permitido:
        messages.error(request, "Você não tem permissão para executar essa ação.")
        return redirect("rh:gestao_ferias")
    
    if request.method == "POST":
        arquivo = request.FILES.get("arquivo_importacao")
        
        if not arquivo:
            messages.error(request, "Nenhum arquivo foi enviado.")
            return redirect("rh:importar_ferias")
        
        try:
            import os
            from io import StringIO
            from shared import planilha as pd
            from rh.models import Ferias, Colaborador
            from datetime import datetime
            
            logger.info(f"🔄 Iniciando importação de férias do arquivo: {arquivo.name}")
            
            # Detectar tipo de arquivo
            arquivo_nome = arquivo.name.lower()
            registros_criados = 0
            registros_atualizados = 0
            registros_erro = 0
            erros_detalhes = []
            
            def _read_tabular_upload(uploaded_file, filename_lower: str) -> pd.DataFrame:
                # Garantir leitura sempre do início
                try:
                    uploaded_file.seek(0)
                except Exception:
                    pass

                size = getattr(uploaded_file, 'size', None)
                if size == 0:
                    raise ValueError('Arquivo vazio.')

                ext = os.path.splitext(filename_lower)[1]
                if ext in {'.csv', '.txt'}:
                    raw = uploaded_file.read()
                    text = None
                    for enc in ('utf-8-sig', 'utf-8', 'latin1'):
                        try:
                            text = raw.decode(enc)
                            break
                        except UnicodeDecodeError:
                            continue
                    if text is None:
                        raise ValueError('Não foi possível ler o CSV (encoding inválido).')
                    return pd.read_csv(StringIO(text), sep=None, engine='python')

                # Excel (xlsx/xlsm) com engine explícito
                try:
                    uploaded_file.seek(0)
                except Exception:
                    pass

                if ext in {'.xlsx', '.xlsm'}:
                    return pd.read_excel(uploaded_file, engine='openpyxl')

                if ext == '.xls':
                    try:
                        return pd.read_excel(uploaded_file, engine='xlrd')
                    except ImportError:
                        raise ValueError('Arquivo .xls não suportado no servidor. Salve como .xlsx e tente novamente.')

                # Extensão desconhecida: tentar Excel primeiro, depois CSV
                try:
                    uploaded_file.seek(0)
                except Exception:
                    pass
                try:
                    return pd.read_excel(uploaded_file, engine='openpyxl')
                except Exception:
                    try:
                        uploaded_file.seek(0)
                    except Exception:
                        pass
                    raw = uploaded_file.read()
                    for enc in ('utf-8-sig', 'utf-8', 'latin1'):
                        try:
                            return pd.read_csv(StringIO(raw.decode(enc)), sep=None, engine='python')
                        except Exception:
                            continue
                    raise

            try:
                df = _read_tabular_upload(arquivo, arquivo_nome)
                
                # Remover espaços em branco das colunas
                df.columns = df.columns.str.strip()
                
                logger.info(f"📊 Arquivo contém {len(df)} linhas")
                
                # Processar cada linha
                for idx, row in df.iterrows():
                    try:
                        # Obter dados obrigatórios
                        matricula = str(row.get("Matrícula", "") or row.get("matricula", "") or "").strip()
                        data_inicio = row.get("Data Início", "") or row.get("data_inicio", "")
                        data_fim = row.get("Data Fim", "") or row.get("data_fim", "")
                        dias_solicitados = row.get("Dias Solicitados", "") or row.get("dias_solicitados", "")
                        
                        if not matricula or not data_inicio or not data_fim:
                            registros_erro += 1
                            erros_detalhes.append(f"Linha {idx + 2}: Matrícula, Data Início e Data Fim são obrigatórios")
                            continue
                        
                        # Buscar colaborador
                        try:
                            colaborador = Colaborador.objects.get(matricula=matricula)
                        except Colaborador.DoesNotExist:
                            registros_erro += 1
                            erros_detalhes.append(f"Linha {idx + 2}: Colaborador com matrícula '{matricula}' não encontrado")
                            continue
                        
                        # Converter datas
                        try:
                            if isinstance(data_inicio, str):
                                data_inicio = datetime.strptime(data_inicio, "%d/%m/%Y").date()
                            elif hasattr(data_inicio, 'date'):
                                data_inicio = data_inicio.date()
                            
                            if isinstance(data_fim, str):
                                data_fim = datetime.strptime(data_fim, "%d/%m/%Y").date()
                            elif hasattr(data_fim, 'date'):
                                data_fim = data_fim.date()
                        except ValueError as e:
                            registros_erro += 1
                            erros_detalhes.append(f"Linha {idx + 2}: Erro ao converter datas - {str(e)}")
                            continue
                        
                        # Converter dias solicitados
                        try:
                            dias_solicitados = int(dias_solicitados) if dias_solicitados else (data_fim - data_inicio).days + 1
                        except (ValueError, TypeError):
                            dias_solicitados = (data_fim - data_inicio).days + 1
                        
                        # Dados opcionais
                        aprovada = row.get("Aprovada", "") or row.get("aprovada", "")
                        if isinstance(aprovada, str):
                            aprovada = aprovada.lower() in ["sim", "yes", "true", "1", "s"]
                        else:
                            aprovada = bool(aprovada)
                        
                        descricao = row.get("Descrição", "") or row.get("descricao", "")
                        descricao = str(descricao) if descricao else ""
                        
                        # Buscar ou criar registro de férias
                        ferias, criado = Ferias.objects.get_or_create(
                            colaborador=colaborador,
                            data_inicio=data_inicio,
                            data_fim=data_fim,
                            defaults={
                                "dias_solicitados": dias_solicitados,
                                "aprovada": aprovada,
                                "descricao": descricao,
                                "status": "PLANEJADO"
                            }
                        )
                        
                        if criado:
                            registros_criados += 1
                            logger.info(f"✅ Férias criadas: {colaborador.nome_completo} ({data_inicio} a {data_fim})")
                        else:
                            # Atualizar registro existente
                            ferias.dias_solicitados = dias_solicitados
                            ferias.aprovada = aprovada
                            ferias.descricao = descricao
                            ferias.save()
                            registros_atualizados += 1
                            logger.info(f"🔄 Férias atualizadas: {colaborador.nome_completo} ({data_inicio} a {data_fim})")
                        
                    except Exception as e:
                        registros_erro += 1
                        erros_detalhes.append(f"Linha {idx + 2}: {str(e)}")
                        logger.error(f"❌ Erro ao processar linha {idx + 2}: {str(e)}", exc_info=True)
                
                # Exibir resultado
                mensagem = f"✅ Importação concluída! {registros_criados} criados, {registros_atualizados} atualizados"
                if registros_erro > 0:
                    mensagem += f", {registros_erro} erros"
                    messages.warning(request, mensagem)
                    for erro in erros_detalhes[:5]:  # Mostrar apenas os 5 primeiros erros
                        messages.info(request, erro)
                    if len(erros_detalhes) > 5:
                        messages.info(request, f"... e mais {len(erros_detalhes) - 5} erros")
                else:
                    messages.success(request, mensagem)
                
                logger.info(f"📊 Importação finalizada: {registros_criados} criados, {registros_atualizados} atualizados, {registros_erro} erros")
                
            except Exception as e:
                logger.error(f"❌ Erro ao processar arquivo: {str(e)}", exc_info=True)
                messages.error(request, f"Erro ao processar arquivo: {str(e)}")
        
        except Exception as e:
            logger.error(f"❌ Erro geral na importação: {str(e)}", exc_info=True)
            messages.error(request, f"Erro na importação: {str(e)}")
        
        return redirect("rh:gestao_ferias")
    
    # GET - Mostrar formulário de importação
    context = {
        "titulo": "Importar Férias em Massa",
        "descricao": "Importe férias dos colaboradores a partir de um arquivo CSV ou Excel"
    }
    return render(request, "rh/importar_ferias.html", context)


@login_required
@require_http_methods(["GET"])
def api_colaboradores_filtrados(request):
    """
    API para retornar colaboradores com filtros em tempo real (AJAX).
    Suporta filtros: status, lider, supervisor, gerente, setor, turno, busca
    """
    # 1. VISIBILIDADE - reutilizar regra centralizada (superuser/staff/permissão especial)
    ids_permitidos = set(
        get_colaboradores_acessiveis(request.user).values_list("id", flat=True)
    )

    # 2. Aplicar filtros
    # Só as colunas que a resposta usa. A foto (base64) NÃO é lida aqui: ela é a maior
    # coluna da tabela e relê-la para todos os colaboradores a cada filtro gerava a maior
    # parte do egress. Só se calcula `foto_tam` (no banco) e a imagem vem de
    # `api_foto_colaborador`, que o navegador mantém em cache.
    funcionarios = Colaborador.objects.filter(
        id__in=list(ids_permitidos)
    ).select_related(
        'setor', 'centro_custo', 'lider', 'supervisor', 'gerente'
    ).only(
        'id', 'nome_completo', 'matricula', 'cargo', 'turno',
        'is_active', 'afastado', 'em_ferias',
        'setor__nome', 'centro_custo__codigo',
        'lider__nome_completo', 'supervisor__nome_completo', 'gerente__nome_completo',
    ).annotate(
        foto_tam=Length('foto')
    ).order_by("nome_completo")

    # Busca por nome/matrícula/ID
    busca = request.GET.get('q', '').strip()
    if busca:
        q_filter = Q(nome_completo__icontains=busca) | Q(matricula__icontains=busca)
        if busca.isdigit():
            q_filter |= Q(id=int(busca))
        funcionarios = funcionarios.filter(q_filter)

    # Filtro por Status
    status_filtros = request.GET.getlist('status')
    if status_filtros:
        status_query = Q()
        for status in status_filtros:
            if status == 'ATIVO':
                status_query |= Q(is_active=True, afastado=False, em_ferias=False)
            elif status == 'FERIAS':
                status_query |= Q(em_ferias=True)
            elif status == 'AFASTADO':
                status_query |= Q(afastado=True)
            elif status == 'INATIVO':
                status_query |= Q(is_active=False)
        if status_query:
            funcionarios = funcionarios.filter(status_query)

    # Filtro por Lider - Incluir o próprio líder nos resultados
    lider_ids = request.GET.getlist('lider')
    if lider_ids:
        # Mostrar colaboradores com esse líder E o próprio líder
        funcionarios = funcionarios.filter(
            Q(lider_id__in=lider_ids) | Q(id__in=lider_ids)
        )

    # Filtro por Supervisor - Incluir o próprio supervisor nos resultados
    supervisor_ids = request.GET.getlist('supervisor')
    if supervisor_ids:
        # Mostrar colaboradores com esse supervisor E o próprio supervisor
        funcionarios = funcionarios.filter(
            Q(supervisor_id__in=supervisor_ids) | Q(id__in=supervisor_ids)
        )

    # Filtro por Gerente - Incluir o próprio gerente nos resultados
    gerente_ids = request.GET.getlist('gerente')
    if gerente_ids:
        # Mostrar colaboradores com esse gerente E o próprio gerente
        funcionarios = funcionarios.filter(
            Q(gerente_id__in=gerente_ids) | Q(id__in=gerente_ids)
        )

    # Filtro por Setor
    setor_ids = request.GET.getlist('setor')
    if setor_ids:
        funcionarios = funcionarios.filter(setor_id__in=setor_ids)

    # Filtro por Turno
    turnos = request.GET.getlist('turno')
    if turnos:
        funcionarios = funcionarios.filter(turno__in=turnos)

    # Filtro por Treinamentos (PENDENTE ou EM_DIA)
    # Este filtro será aplicado após calcular as estatísticas de treinamento
    treino_filtros = request.GET.getlist('treino')

    funcionarios_list = list(funcionarios)
    stats_map = _compute_treinamento_stats_por_colaborador_ids([c.id for c in funcionarios_list])

    # Construir resposta JSON
    dados = []
    for colab in funcionarios_list:
        stats = stats_map.get(colab.id, {'vigentes': 0, 'pendentes': 0, 'ultima_data': None})
        vigentes = stats['vigentes']
        pendentes = stats['pendentes']

        # Aplicar filtro de treinamentos se selecionado
        if treino_filtros:
            tem_pendentes = pendentes > 0
            em_dia = pendentes == 0

            passa_filtro = False
            if 'PENDENTE' in treino_filtros and tem_pendentes:
                passa_filtro = True
            if 'EM_DIA' in treino_filtros and em_dia:
                passa_filtro = True

            if not passa_filtro:
                continue

        dados.append({
            'id': colab.id,
            'nome': colab.nome_completo,
            'matricula': colab.matricula or '',
            'foto': (
                reverse('rh:api_foto_colaborador', args=[colab.id]) + f'?v={colab.foto_tam}'
                if colab.foto_tam else ''
            ),
            'cargo': str(colab.cargo) if colab.cargo else '',
            'setor': colab.setor.nome if colab.setor else '',
            'centro_custo': colab.centro_custo.codigo if colab.centro_custo else '',
            'turno': colab.turno or '',
            'lider': colab.lider.nome_completo if colab.lider else '',
            'supervisor': colab.supervisor.nome_completo if colab.supervisor else '',
            'gerente': colab.gerente.nome_completo if colab.gerente else '',
            'vigentes': vigentes,
            'pendentes': pendentes,
            'status': _get_status_colaborador(colab),
        })

    return JsonResponse({
        'total': len(dados),
        'colaboradores': dados
    })


@login_required
@require_http_methods(["GET"])
def api_foto_colaborador(request, colab_id):
    """Devolve a foto do colaborador como imagem, com cache no navegador.

    A listagem passa `?v=<tamanho da foto>`, então uma foto nova muda a URL e o navegador
    busca de novo; sem mudança, não volta ao banco. Respeita a mesma visibilidade da listagem.
    """
    foto = (
        get_colaboradores_acessiveis(request.user)
        .filter(pk=colab_id)
        .values_list("foto", flat=True)
        .first()
    )
    if not foto:
        return HttpResponse(status=404)

    mime = "image/jpeg"
    dados = foto
    if foto.startswith("data:"):
        cabecalho, _, dados = foto.partition(",")
        mime = cabecalho[5:].split(";")[0] or mime
    try:
        conteudo = base64.b64decode(dados, validate=False)
    except (ValueError, binascii.Error):
        return HttpResponse(status=404)

    resposta = HttpResponse(conteudo, content_type=mime)
    resposta["Cache-Control"] = "private, max-age=86400"
    return resposta


@login_required
@require_http_methods(["POST"])
def api_upload_foto_colaborador(request, colab_id):
    alvo = get_object_or_404(Colaborador, id=colab_id)
    if not request.user.has_perm('rh.pode_alterar_foto_colaborador'):
        return JsonResponse({"error": "Acesso negado: você não tem permissão para alterar a foto."}, status=403)
    if not can_user_access_colaborador(request.user, alvo):
        return JsonResponse({"error": "Acesso negado ao colaborador"}, status=403)
    
    foto_b64 = request.POST.get('foto_b64')
    if foto_b64:
        alvo.foto = foto_b64
        alvo.save()
        return JsonResponse({"success": True})
    return JsonResponse({"error": "Nenhuma foto enviada"}, status=400)


@login_required
@require_http_methods(["POST"])
def api_delete_colaborador(request, colab_id):
    """
    API para deletar um colaborador específico
    """
    if not (request.user.is_superuser or request.user.has_perm("core.nav_pessoas_api_delete_colaborador")):
        return JsonResponse({'success': False, 'error': 'Sem permissão para deletar colaboradores.'}, status=403)
    try:
        colaborador = get_object_or_404(Colaborador, id=colab_id)
        nome = colaborador.nome_completo
        
        # Deletar usuário Django associado
        if colaborador.user_django:
            colaborador.user_django.delete()
        
        # Deletar colaborador
        colaborador.delete()
        
        return JsonResponse({
            'success': True,
            'message': f'Colaborador {nome} deletado com sucesso.'
        })
    except Exception as e:
        logger.error(f'Erro ao deletar colaborador {colab_id}: {str(e)}')
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=400)


@login_required
@require_http_methods(["POST"])
@csrf_exempt
def api_delete_colaboradores_multiple(request):
    """
    API para deletar múltiplos colaboradores
    """
    try:
        if not request.user.is_superuser:
            return JsonResponse({
                'success': False,
                'error': 'Sem permissão para deletar colaboradores em massa.'
            }, status=403)

        data = json.loads(request.body)
        ids = data.get('ids', [])
        
        if not ids:
            return JsonResponse({
                'success': False,
                'error': 'Nenhum ID fornecido'
            }, status=400)
        
        deleted_count = 0
        for colab_id in ids:
            try:
                colaborador = Colaborador.objects.get(id=colab_id)
                
                # Deletar usuário Django associado
                if colaborador.user_django:
                    colaborador.user_django.delete()
                
                # Deletar colaborador
                colaborador.delete()
                deleted_count += 1
            except Colaborador.DoesNotExist:
                continue
            except Exception as e:
                logger.error(f'Erro ao deletar colaborador {colab_id}: {str(e)}')
                continue
        
        return JsonResponse({
            'success': True,
            'deleted': deleted_count,
            'message': f'{deleted_count} colaborador(es) deletado(s) com sucesso.'
        })
    except json.JSONDecodeError:
        return JsonResponse({
            'success': False,
            'error': 'JSON inválido'
        }, status=400)
    except Exception as e:
        logger.error(f'Erro ao deletar colaboradores: {str(e)}')
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=400)


# ==============================================================================
# GERENCIAMENTO DE PERMISSÕES
# ==============================================================================

from django.contrib.auth.models import User, Permission
from django.contrib.contenttypes.models import ContentType


@login_required
def gerenciar_permissoes_view(request):
    """
    View para gerenciar permissões de usuários via interface customizada.
    Apenas superusuários ou staff podem acessar.
    """
    if not request.user.is_superuser and not request.user.is_staff:
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('modulo_rh')
    
    # Buscar todos os usuários ativos (exceto o próprio superusuário se não for admin)
    usuarios = User.objects.filter(is_active=True).select_related().order_by('username')
    
    # Definir as permissões do módulo RH que queremos gerenciar
    # Formato: (codename, nome_amigavel, model_name)
    permissoes_rh = [
        # Colaborador
        ('view_colaborador', 'Visualizar Colaborador', 'colaborador'),
        ('add_colaborador', 'Adicionar Colaborador', 'colaborador'),
        ('change_colaborador', 'Editar Colaborador', 'colaborador'),
        ('delete_colaborador', 'Excluir Colaborador', 'colaborador'),
        # Documento Pessoal
        ('view_documentopessoal', 'Visualizar Documento Pessoal', 'documentopessoal'),
        ('add_documentopessoal', 'Adicionar Documento Pessoal', 'documentopessoal'),
        ('change_documentopessoal', 'Editar Documento Pessoal', 'documentopessoal'),
        ('delete_documentopessoal', 'Excluir Documento Pessoal', 'documentopessoal'),
        # Férias
        ('view_ferias', 'Visualizar Férias', 'ferias'),
        ('add_ferias', 'Adicionar Férias', 'ferias'),
        ('change_ferias', 'Editar Férias', 'ferias'),
        ('delete_ferias', 'Excluir Férias', 'ferias'),
        # Ocorrência
        ('view_ocorrencia', 'Visualizar Ocorrência', 'ocorrencia'),
        ('add_ocorrencia', 'Adicionar Ocorrência', 'ocorrencia'),
        ('change_ocorrencia', 'Editar Ocorrência', 'ocorrencia'),
        ('delete_ocorrencia', 'Excluir Ocorrência', 'ocorrencia'),
    ]
    
    # Buscar as permissões do banco de dados
    permissoes_db = {}
    for codename, nome, model in permissoes_rh:
        try:
            perm = Permission.objects.get(codename=codename, content_type__app_label='rh')
            permissoes_db[codename] = perm
        except Permission.DoesNotExist:
            logger.warning(f'Permissão {codename} não encontrada no banco.')
    
    # Montar dados dos usuários com suas permissões
    usuarios_data = []
    for user in usuarios:
        user_perms = user.user_permissions.filter(content_type__app_label='rh').values_list('codename', flat=True)
        user_perms_set = set(user_perms)
        
        # Verificar se tem o colaborador vinculado
        try:
            colaborador = Colaborador.objects.get(user_django=user)
            colaborador_nome = colaborador.nome_completo
            colaborador_setor = colaborador.setor.nome if colaborador.setor else '-'
        except Colaborador.DoesNotExist:
            colaborador_nome = None
            colaborador_setor = '-'
        
        usuarios_data.append({
            'user': user,
            'colaborador_nome': colaborador_nome,
            'colaborador_setor': colaborador_setor,
            'permissoes': user_perms_set,
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff,
        })
    
    context = {
        'usuarios': usuarios_data,
        'permissoes_rh': permissoes_rh,
        'total_usuarios': len(usuarios_data),
    }
    
    return render(request, 'rh/gerenciar_permissoes.html', context)


@login_required
@require_http_methods(["POST"])
def api_atualizar_permissao(request):
    """
    API para atualizar uma permissão específica de um usuário.
    Recebe: user_id, codename, acao ('add' ou 'remove'), app_label (opcional, padrão 'rh')
    Apenas superusuários podem modificar permissões.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem modificar permissões'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        codename = data.get('codename')
        acao = data.get('acao')  # 'add' ou 'remove'
        app_label = data.get('app_label', 'rh')  # Suporte a múltiplos apps
        
        logger.info(f'API atualizar_permissao - user_id: {user_id}, codename: {codename}, acao: {acao}, app_label: {app_label}')
        
        if not all([user_id, codename, acao]):
            return JsonResponse({'success': False, 'error': 'Dados incompletos'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Buscar a permissão
        try:
            permission = Permission.objects.get(codename=codename, content_type__app_label=app_label)
        except Permission.DoesNotExist:
            logger.error(f'Permissão não encontrada: codename={codename}, app_label={app_label}')
            return JsonResponse({
                'success': False, 
                'error': f'Permissão "{codename}" não encontrada no app "{app_label}"'
            }, status=404)
        
        if acao == 'add':
            user.user_permissions.add(permission)
            msg = f'Permissão "{permission.name}" adicionada'
            logger.info(f'{request.user.username} adicionou permissão {codename} para {user.username}')
        elif acao == 'remove':
            user.user_permissions.remove(permission)
            msg = f'Permissão "{permission.name}" removida'
            logger.info(f'{request.user.username} removeu permissão {codename} de {user.username}')
        else:
            return JsonResponse({'success': False, 'error': 'Ação inválida'}, status=400)
        
        # Limpar cache de permissões do usuário
        user.refresh_from_db()
        
        return JsonResponse({'success': True, 'message': msg})
    
    except User.DoesNotExist:
        logger.error(f'Usuário não encontrado: id={user_id}')
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except json.JSONDecodeError as e:
        logger.error(f'Erro ao decodificar JSON: {str(e)}')
        return JsonResponse({'success': False, 'error': 'JSON inválido'}, status=400)
    except Exception as e:
        logger.error(f'Erro ao atualizar permissão: {str(e)}', exc_info=True)
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_http_methods(["POST"])
def api_atualizar_permissoes_lote(request):
    """
    API para atualizar múltiplas permissões de um usuário de uma vez.
    Recebe: user_id, permissoes (dict com app_label como chave e lista de codenames como valor)
    Exemplo: {"user_id": 5, "permissoes": {"rh": ["view_colaborador"], "qms": ["view_instrumento"]}}
    Apenas superusuários podem modificar permissões.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem modificar permissões'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        permissoes_dict = data.get('permissoes', {})  # Dict: {app_label: [codenames]}
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Segurança: somente apps conhecidos
        allowed_apps = {
            'core',
            'rh',
            'qms',
            'metrologia',
            'procedures',
            'fornecedores',
            'auditoria',
            'acoes',
        }

        total_adicionadas = 0

        # Regras de hierarquia para permissões core.nav_* (módulo -> bloco -> função)
        # O flag do MÓDULO (nav_mod_*) é a chave mestra ("No menu").
        # Se o módulo estiver desmarcado, ignorar/remover quaisquer nav_* de blocos/funções
        # desse módulo no payload (evita estado inconsistente: bloco/função ativa sem módulo).
        from shared.permissions import filter_codenames_by_groups, get_nav_structure

        nav_structure = get_nav_structure()
        module_codenames: set[str] = set()
        block_codenames: set[str] = set()
        codename_to_module: dict[str, str] = {}
        codename_to_block: dict[str, str] = {}

        def _core_codename(full_perm: str | None) -> str | None:
            if not full_perm or "." not in str(full_perm):
                return None
            app_label, codename = str(full_perm).split(".", 1)
            if app_label != "core":
                return None
            return codename

        for module in nav_structure:
            module_codename = _core_codename(module.get("module_perm"))
            if not module_codename:
                continue

            module_codenames.add(module_codename)
            # O módulo é o mestre; blocos/funções devem apontar para ele

            for bloco in module.get("blocos") or []:
                block_codename = _core_codename(bloco.get("perm"))
                if block_codename:
                    codename_to_module[block_codename] = module_codename
                    block_codenames.add(block_codename)

                for func in bloco.get("funcoes") or []:
                    func_codename = _core_codename(func.get("perm"))
                    if func_codename:
                        codename_to_module[func_codename] = module_codename
                        if block_codename:
                            codename_to_block[func_codename] = block_codename

        # Atualizar permissões por app presente no payload (não apagar o restante)
        for app_label, codenames in (permissoes_dict or {}).items():
            if app_label not in allowed_apps:
                continue

            # Remoção controlada por app
            if app_label == 'core':
                # Não remover permissões core que não são de navegação
                perms_to_remove = Permission.objects.filter(
                    content_type__app_label='core',
                    codename__startswith='nav_'
                )
            else:
                perms_to_remove = Permission.objects.filter(content_type__app_label=app_label)

            user.user_permissions.remove(*perms_to_remove)

            # Adição
            if codenames:
                if app_label == 'core':
                    # Somente permissões de navegação
                    codenames_set = {
                        str(c)
                        for c in codenames
                        if str(c).startswith('nav_')
                    }
                    # Seção do menu (grupo) desligada: descarta tudo o que está dentro dela
                    codenames_set = filter_codenames_by_groups(codenames_set)

                    # Módulo (nav_mod_*) como mestre: se o módulo não estiver selecionado,
                    # descartar permissões de bloco/função do módulo.
                    selected_modules = {c for c in codenames_set if c in module_codenames}
                    selected_blocks = {
                        c
                        for c in codenames_set
                        if (c in block_codenames) and (codename_to_module.get(c) in selected_modules)
                    }
                    filtered: set[str] = set()
                    for codename in codenames_set:
                        if codename in module_codenames:
                            filtered.add(codename)
                            continue

                        module_owner = codename_to_module.get(codename)
                        if module_owner is not None and module_owner not in selected_modules:
                            continue

                        # Se for um bloco, precisa do módulo ligado
                        if codename in block_codenames:
                            filtered.add(codename)
                            continue

                        # Se for função: precisa do bloco ligado (se mapeado)
                        block_owner = codename_to_block.get(codename)
                        if block_owner is not None and block_owner not in selected_blocks:
                            continue

                        filtered.add(codename)
                    codenames = sorted(filtered)

                perms_to_add = Permission.objects.filter(
                    content_type__app_label=app_label,
                    codename__in=codenames
                )
                user.user_permissions.add(*perms_to_add)
                total_adicionadas += perms_to_add.count()
        
        # Refresh do usuário
        user.refresh_from_db()
        
        logger.info(f'{request.user.username} atualizou {total_adicionadas} permissões de {user.username}')
        return JsonResponse({
            'success': True,
            'total': total_adicionadas,
            'message': f'{total_adicionadas} permissões salvas com sucesso!'
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao atualizar permissões em lote: {str(e)}', exc_info=True)
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def api_listar_usuarios_permissoes(request):
    """Lista usuários (ativos) para seleção no modal de cópia de permissões.

    Query params:
    - exclude_user_id: id do usuário em análise (para não listar ele mesmo)
    - search: termo para filtrar por username/nome/email

    Apenas superusuários podem acessar.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem listar usuários'}, status=403)

    exclude_user_id = request.GET.get('exclude_user_id')
    search = (request.GET.get('search') or '').strip()

    usuarios_qs = User.objects.filter(is_active=True).order_by('username')
    if exclude_user_id:
        try:
            usuarios_qs = usuarios_qs.exclude(id=int(exclude_user_id))
        except (TypeError, ValueError):
            pass

    if search:
        usuarios_qs = usuarios_qs.filter(
            Q(username__icontains=search)
            | Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
        )

    usuarios = list(usuarios_qs[:200])

    colabs = (
        Colaborador.objects.filter(user_django__in=usuarios)
        .select_related('setor')
        .only('id', 'user_django_id', 'nome_completo', 'cargo', 'setor__nome')
    )
    colab_by_user_id = {c.user_django_id: c for c in colabs}

    def _display_name(u: User, colab: Colaborador | None) -> str:
        if colab and getattr(colab, 'nome_completo', None):
            return colab.nome_completo
        full = f"{u.first_name or ''} {u.last_name or ''}".strip()
        return full or u.username

    usuarios_data = []
    for u in usuarios:
        c = colab_by_user_id.get(u.id)
        usuarios_data.append(
            {
                'id': u.id,
                'username': u.username,
                'nome': _display_name(u, c),
                'email': u.email or '',
                'setor': (c.setor.nome if c and c.setor else '-') if c else '-',
                'cargo': (c.cargo or '-') if c else '-',
                'is_superuser': bool(u.is_superuser),
                'is_staff': bool(u.is_staff),
            }
        )

    return JsonResponse({'success': True, 'usuarios': usuarios_data})


@login_required
@require_http_methods(["POST"])
def api_copiar_permissoes(request):
    """Copia permissões de navegação do CORE (módulos, blocos e funções: core.nav_*).

    Espera JSON:
    - target_user_id: usuário em análise (destino)
    - source_user_id: usuário selecionado no pop-up (origem)

    Apenas superusuários podem executar.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem copiar permissões'}, status=403)

    try:
        data = json.loads(request.body)
        target_user_id = data.get('target_user_id')
        source_user_id = data.get('source_user_id')

        if not target_user_id or not source_user_id:
            return JsonResponse(
                {'success': False, 'error': 'target_user_id e source_user_id são obrigatórios'},
                status=400,
            )

        target = User.objects.get(id=int(target_user_id))
        source = User.objects.get(id=int(source_user_id))

        if target.is_superuser:
            return JsonResponse(
                {'success': False, 'error': 'Não é necessário copiar permissões para um superusuário'},
                status=400,
            )

        # Estrutura de navegação para mapear permissões CORE (nav_*), respeitando hierarquia
        from shared.permissions import NAV_GROUP_PERMS, filter_codenames_by_groups, get_nav_structure

        nav_structure = get_nav_structure()

        def _core_codename(full_perm: str | None) -> str | None:
            if not full_perm or "." not in str(full_perm):
                return None
            app_label, codename = str(full_perm).split(".", 1)
            if app_label != "core":
                return None
            return codename

        module_codenames: set[str] = set()
        block_codenames: set[str] = set()
        codename_to_module: dict[str, str] = {}
        codename_to_block: dict[str, str] = {}

        for module in nav_structure:
            module_codename = _core_codename(module.get("module_perm"))
            if not module_codename:
                continue

            module_codenames.add(module_codename)

            for bloco in module.get("blocos") or []:
                block_codename = _core_codename(bloco.get("perm"))
                if block_codename:
                    codename_to_module[block_codename] = module_codename
                    block_codenames.add(block_codename)
                for func in bloco.get("funcoes") or []:
                    func_codename = _core_codename(func.get("perm"))
                    if func_codename:
                        codename_to_module[func_codename] = module_codename
                        if block_codename:
                            codename_to_block[func_codename] = block_codename

        # Determinar permissões core.nav_* de origem
        if source.is_superuser:
            source_core_nav = {_core_codename(p) for p in NAV_GROUP_PERMS.values()}
            for module in nav_structure:
                mc = _core_codename(module.get('module_perm'))
                if mc:
                    source_core_nav.add(mc)
                for bloco in module.get('blocos') or []:
                    bc = _core_codename(bloco.get('perm'))
                    if bc:
                        source_core_nav.add(bc)
                    for func in bloco.get('funcoes') or []:
                        fc = _core_codename(func.get('perm'))
                        if fc:
                            source_core_nav.add(fc)
        else:
            source_core_nav = set(
                source.user_permissions.filter(
                    content_type__app_label='core',
                    codename__startswith='nav_'
                ).values_list('codename', flat=True)
            )

        # Copiar todas as permissões de navegação (incluindo edições e exclusões)
        source_core_nav = filter_codenames_by_groups({c for c in source_core_nav})

        # Mestre: módulos (nav_mod_*) controlam blocos/funções
        selected_modules = {c for c in source_core_nav if c in module_codenames}
        selected_blocks = {
            c
            for c in source_core_nav
            if (c in block_codenames) and (codename_to_module.get(c) in selected_modules)
        }

        filtered_nav: set[str] = set()
        for codename in source_core_nav:
            if codename in module_codenames:
                filtered_nav.add(codename)
                continue

            module_owner = codename_to_module.get(codename)
            if module_owner is not None and module_owner not in selected_modules:
                continue

            if codename in block_codenames:
                filtered_nav.add(codename)
                continue

            block_owner = codename_to_block.get(codename)
            if block_owner is not None and block_owner not in selected_blocks:
                continue

            filtered_nav.add(codename)

        # Aplicar no destino: substituir TODAS as permissões core.nav_*
        core_nav_remove = Permission.objects.filter(content_type__app_label='core', codename__startswith='nav_')
        target.user_permissions.remove(*core_nav_remove)

        perms_to_add = Permission.objects.filter(
            content_type__app_label='core',
            codename__in=sorted(filtered_nav),
        )
        target.user_permissions.add(*perms_to_add)
        total_adicionadas = perms_to_add.count()

        target.refresh_from_db()

        logger.info(
            f"{request.user.username} copiou permissões de módulos de {source.username} para {target.username} ({total_adicionadas} módulos)"
        )
        return JsonResponse(
            {
                'success': True,
                'total': total_adicionadas,
                'modules': sorted(selected_modules),
                'core_nav': sorted(filtered_nav),
                'message': f'Permissões copiadas com sucesso ({total_adicionadas}).',
            }
        )

    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'JSON inválido'}, status=400)
    except Exception as e:
        logger.error(f'Erro ao copiar permissões: {str(e)}', exc_info=True)
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_http_methods(["POST"])
def api_toggle_staff(request):
    """
    API para alternar o status de staff de um usuário.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem alterar status de staff'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Não permitir alterar o próprio status
        if user.id == request.user.id:
            return JsonResponse({'success': False, 'error': 'Você não pode alterar seu próprio status'}, status=400)
        
        user.is_staff = not user.is_staff
        user.save()
        
        status_str = 'Staff' if user.is_staff else 'Usuário comum'
        logger.info(f'{request.user.username} alterou {user.username} para {status_str}')
        
        return JsonResponse({
            'success': True,
            'is_staff': user.is_staff,
            'message': f'{user.username} agora é {status_str}'
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao alternar staff: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def api_toggle_superuser(request):
    """
    API para alternar o status de superusuário de um usuário.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem alterar status de superusuário'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Não permitir alterar o próprio status
        if user.id == request.user.id:
            return JsonResponse({'success': False, 'error': 'Você não pode alterar seu próprio status de superusuário'}, status=400)
        
        user.is_superuser = not user.is_superuser
        user.save()
        
        status_str = 'Superusuário' if user.is_superuser else 'Usuário comum'
        logger.info(f'{request.user.username} alterou {user.username} para {status_str}')
        
        return JsonResponse({
            'success': True,
            'is_superuser': user.is_superuser,
            'message': f'{user.username} agora é {status_str}'
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao alternar superusuário: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# ==============================================================================
# SEÇÃO USUÁRIOS - GESTÃO DE USUÁRIOS E PERMISSÕES
# ==============================================================================

@login_required
def listar_usuarios_view(request):
    """
    View para listar todos os usuários do sistema.
    Acessível apenas por superusuários ou staff.
    """
    if not request.user.is_superuser and not request.user.is_staff:
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('home')
    
    # Buscar todos os usuários ativos
    usuarios = User.objects.filter(is_active=True).select_related().order_by('username')
    
    # Montar dados dos usuários
    usuarios_data = []
    for user in usuarios:
        # Verificar se tem o colaborador vinculado
        try:
            colaborador = Colaborador.objects.get(user_django=user)
            colaborador_nome = colaborador.nome_completo
            colaborador_setor = colaborador.setor.nome if colaborador.setor else '-'
            colaborador_cargo = colaborador.cargo or '-'
        except Colaborador.DoesNotExist:
            colaborador_nome = None
            colaborador_setor = '-'
            colaborador_cargo = '-'
        
        # Contar permissões
        perms_count = user.user_permissions.filter(content_type__app_label='rh').count()
        
        usuarios_data.append({
            'user': user,
            'colaborador_nome': colaborador_nome,
            'colaborador_setor': colaborador_setor,
            'colaborador_cargo': colaborador_cargo,
            'perms_count': perms_count,
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff,
        })
    
    context = {
        'usuarios': usuarios_data,
        'total_usuarios': len(usuarios_data),
    }
    
    return render(request, 'rh/usuarios_lista.html', context)


@login_required
def detalhe_usuario_view(request, user_id):
    """
    View para exibir detalhes e permissões de um usuário específico.
    """
    if not request.user.is_superuser and not request.user.is_staff:
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('home')
    
    user = get_object_or_404(User, id=user_id)
    
    # Buscar colaborador vinculado
    try:
        colaborador = Colaborador.objects.get(user_django=user)
    except Colaborador.DoesNotExist:
        colaborador = None
    
    # Permissões do usuário - separar por app
    user_perms_core = set(user.user_permissions.filter(content_type__app_label='core').values_list('codename', flat=True))

    # Nova estrutura de permissões (Módulo -> Blocos -> Funções) baseada em core.nav_*
    from shared.permissions import (
        GESTAO_GROUP,
        GESTAO_MODULES,
        GESTAO_MODULOS_COM_SECAO,
        GESTAO_SECOES,
        NAV_GROUP_PERMS,
        get_nav_structure,
    )

    def _perm_parts(full_perm: str | None):
        if not full_perm or "." not in str(full_perm):
            return {"app_label": "core", "codename": "", "full": ""}
        app_label, codename = str(full_perm).split(".", 1)
        return {"app_label": app_label, "codename": codename, "full": f"{app_label}.{codename}"}

    import unicodedata
    import zlib

    def _chave_ordem(m):
        nome = unicodedata.normalize("NFKD", str(m.get("nome") or "")).encode("ascii", "ignore").decode().lower()
        return (m.get("key") == "global", nome)  # Permissões Globais sempre por último

    def _bloco_data(bloco):
        return {
            "key": bloco.get("key"),
            "nome": bloco.get("nome"),
            "especial": bool(bloco.get("especial")),
            "is_grupo": False,
            "perm": _perm_parts(bloco.get("perm")),
            "funcoes": [
                {
                    "nome": func.get("nome"),
                    "view_name": func.get("view_name"),
                    "descricao": func.get("descricao", ""),
                    "perm": _perm_parts(func.get("perm")),
                }
                for func in (bloco.get("funcoes") or [])
            ],
        }

    def _inserir(itens_modulo, grupos_dict, uid_base, bloco_data, grupo_nome, grupo_perms=None):
        # "A > B > C" cria grupos aninhados (espelha as seções/subseções da navbar).
        # grupo_perms: {nome_do_grupo: perm "No menu"} para grupos com chave mestra própria.
        grupo_perms = grupo_perms or {}
        destino = itens_modulo
        caminho = []
        for parte in [p.strip() for p in (grupo_nome or "").split(">") if p.strip()]:
            caminho.append(parte)
            chave = " > ".join(caminho)
            if chave not in grupos_dict:
                grupos_dict[chave] = {
                    "is_grupo": True,
                    "nome": parte,
                    "nivel": len(caminho),
                    "uid": f"{uid_base}_" + "_".join(str(zlib.crc32(p.encode())) for p in caminho),
                    "perm": _perm_parts(grupo_perms[chave]) if grupo_perms.get(chave) else None,
                    "itens": [],
                    "total": 0,
                }
                destino.append(grupos_dict[chave])
            grupos_dict[chave]["total"] += 1
            destino = grupos_dict[chave]["itens"]
        destino.append(bloco_data)

    # Módulo de exibição "Gestão": reúne Ferramentas Auxiliares (TMS, que pertence ao Laboratório; Quadros; Diagramas).
    # Só a exibição muda; as permissões e a lógica de acesso continuam nos módulos originais.
    MODULOS_GESTAO = tuple(GESTAO_MODULES)
    GRUPOS_GESTAO = GESTAO_SECOES
    # Todo grupo (card) tem a sua flag "No menu"; Quadros/Diagramas usam a flag do próprio módulo.
    gestao_itens, gestao_grupos, gestao_perms = [], {}, dict(NAV_GROUP_PERMS)

    raw_modulos = sorted(get_nav_structure(), key=_chave_ordem)
    modulos = []
    for modulo in raw_modulos:
        # O acesso a Usuários é só superusuário/staff (nenhuma nav_* do módulo é lida): não exibir toggles sem efeito
        if modulo.get("key") == "usuarios":
            continue
        if modulo.get("key") in MODULOS_GESTAO:
            nome_secao = "Ferramentas Auxiliares > " + modulo.get("nome")
            gestao_perms[nome_secao] = modulo.get("module_perm")
            for bloco in (modulo.get("blocos") or []):
                _inserir(gestao_itens, gestao_grupos, "gestao", _bloco_data(bloco), nome_secao, gestao_perms)
            continue
        itens_modulo = []
        grupos_dict = {}
        for bloco in (modulo.get("blocos") or []):
            bloco_data = _bloco_data(bloco)
            grupo_nome = bloco.get("grupo")
            if modulo.get("key") in GESTAO_MODULOS_COM_SECAO and (grupo_nome or "").split(">")[0].strip() in GRUPOS_GESTAO:
                _inserir(gestao_itens, gestao_grupos, "gestao", bloco_data, grupo_nome, gestao_perms)
            elif grupo_nome:
                _inserir(itens_modulo, grupos_dict, modulo.get("key"), bloco_data, grupo_nome, NAV_GROUP_PERMS)
            else:
                itens_modulo.append(bloco_data)

        if not itens_modulo and modulo.get("key") in GESTAO_MODULOS_COM_SECAO:
            continue  # todos os blocos (KPI, PCP, Motivos de Perdas) ficam em seções de Gestão
        modulos.append(
            {
                "key": modulo.get("key"),
                "nome": modulo.get("nome"),
                "cor": modulo.get("cor"),
                "icone": modulo.get("icone"),
                "module_perm": _perm_parts(modulo.get("module_perm")),
                "itens": itens_modulo,
            }
        )

    if gestao_itens:
        # Ordem das subseções de Ferramentas Auxiliares: TMS, Quadros, Diagramas
        ordem = {"Tempos e Movimentos (TMS)": 0, "Quadros": 1, "Diagramas": 2}
        ordem_secoes = {"Ferramentas Auxiliares": 0, "KPI": 1, "Processos": 2, "Qualidade": 3}
        gestao_itens.sort(key=lambda g: ordem_secoes.get(g.get("nome"), 9))
        for grupo in gestao_itens:
            grupo["itens"].sort(key=lambda g: ordem.get(g.get("nome"), 9))
        modulos.append(
            {
                "key": "gestao",
                "nome": "Gestão",
                "cor": "danger",
                "icone": "bi bi-kanban",
                "module_perm": _perm_parts(NAV_GROUP_PERMS[GESTAO_GROUP]),
                "composto": True,
                "itens": gestao_itens,
            }
        )
        modulos.sort(key=_chave_ordem)

    # Combinar permissões do usuário para checar checkboxes no template
    all_user_perms = {f"core.{codename}" for codename in user_perms_core}
    # Permissões não-core exibidas na tela (ex.: rh.pode_alterar_foto_colaborador)
    all_user_perms |= {
        f"rh.{codename}"
        for codename in user.user_permissions.filter(content_type__app_label="rh").values_list("codename", flat=True)
    }
    
    # Contexto para Autenticadores TOTP
    try:
        from django_otp.plugins.otp_totp.models import TOTPDevice
        totp_devices = TOTPDevice.objects.filter(user=user)
    except (ImportError, RuntimeError):  # RuntimeError: django_otp fora do INSTALLED_APPS (ex.: testes)
        totp_devices = []
        
    is_isento_totp = user.groups.filter(name='Isentos 2FA').exists()
    
    context = {
        'usuario': user,
        'colaborador': colaborador,
        'user_perms': all_user_perms,
        'modulos': modulos,
        'totp_devices': totp_devices,
        'is_isento_totp': is_isento_totp,
    }
    
    return render(request, 'rh/usuario_detalhe.html', context)


@login_required
@require_http_methods(["POST"])
def api_toggle_user_active(request):
    """
    API para alternar status ativo/bloqueado de um usuário.
    Apenas superusuários podem modificar.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem modificar status de usuários'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Não permitir desativar o próprio usuário
        if user.id == request.user.id:
            return JsonResponse({'success': False, 'error': 'Você não pode desativar sua própria conta'}, status=400)
        
        user.is_active = not user.is_active
        user.save()
        
        status_str = 'ativado' if user.is_active else 'bloqueado'
        logger.info(f'{request.user.username} {status_str} o usuário {user.username}')
        
        return JsonResponse({
            'success': True,
            'is_active': user.is_active,
            'message': f'Usuário {user.username} foi {status_str}'
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao alternar status de usuário: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_http_methods(["POST"])
def api_reset_password(request):
    """
    API para resetar senha de um usuário.
    Apenas superusuários podem resetar senhas.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem resetar senhas'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Gerar senha temporária
        import secrets
        import string
        alphabet = string.ascii_letters + string.digits
        temp_password = ''.join(secrets.choice(alphabet) for _ in range(12))
        
        user.set_password(temp_password)
        user.save()
        
        logger.info(f'{request.user.username} resetou a senha do usuário {user.username}')
        
        return JsonResponse({
            'success': True,
            'temp_password': temp_password,
            'message': f'Senha de {user.username} foi resetada'
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao resetar senha: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_http_methods(["POST"])
def api_vincular_colaborador(request):
    """
    API para vincular/desvincular colaborador de um usuário.
    Apenas superusuários podem modificar vínculos.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem modificar vínculos de colaboradores'}, status=403)
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        colaborador_id = data.get('colaborador_id')
        
        if not user_id:
            return JsonResponse({'success': False, 'error': 'user_id é obrigatório'}, status=400)
        
        user = User.objects.get(id=user_id)
        
        # Se colaborador_id é null/None, desvincular
        if not colaborador_id:
            # Desvincular colaborador atual se existir
            Colaborador.objects.filter(user_django=user).update(user_django=None)
            logger.info(f'{request.user.username} desvinculou colaborador do usuário {user.username}')
            return JsonResponse({
                'success': True,
                'message': f'Colaborador desvinculado de {user.username}'
            })
        
        colaborador = Colaborador.objects.get(id=colaborador_id)
        
        # Guardar usuário anterior para log (se houver)
        usuario_anterior = colaborador.user_django.username if colaborador.user_django else None
        
        # Desvincular colaborador anterior do usuário (se houver)
        Colaborador.objects.filter(user_django=user).update(user_django=None)
        
        # Vincular novo colaborador (transferindo de outro usuário se necessário)
        colaborador.user_django = user
        colaborador.save()
        
        if usuario_anterior and usuario_anterior != user.username:
            logger.info(f'{request.user.username} transferiu {colaborador.nome_completo} de {usuario_anterior} para {user.username}')
            message = f'{colaborador.nome_completo} transferido de {usuario_anterior} para {user.username}'
        else:
            logger.info(f'{request.user.username} vinculou {colaborador.nome_completo} ao usuário {user.username}')
            message = f'{colaborador.nome_completo} vinculado a {user.username}'
        
        return JsonResponse({
            'success': True,
            'colaborador_nome': colaborador.nome_completo,
            'colaborador_setor': colaborador.setor.nome if colaborador.setor else '-',
            'message': message
        })
    
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Usuário não encontrado'}, status=404)
    except Colaborador.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Colaborador não encontrado'}, status=404)
    except Exception as e:
        logger.error(f'Erro ao vincular colaborador: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def api_colaboradores_sem_vinculo(request):
    """
    API para listar colaboradores para vinculação.
    Retorna todos colaboradores ativos, marcando os que já têm vínculo.
    """
    if not request.user.is_superuser and not request.user.is_staff:
        return JsonResponse({'success': False, 'error': 'Permissão negada'}, status=403)
    
    try:
        user_id = request.GET.get('user_id')
        search = request.GET.get('search', '').strip()
        
        # Buscar TODOS os colaboradores ativos
        colaboradores = Colaborador.objects.filter(
            is_active=True
        ).select_related('setor', 'user_django').order_by('nome_completo')
        
        # Filtrar por busca se fornecido
        if search:
            colaboradores = colaboradores.filter(nome_completo__icontains=search)
        
        data = []
        for colab in colaboradores:
            # Verificar se está vinculado ao usuário atual
            is_vinculado_usuario_atual = colab.user_django_id == int(user_id) if user_id and colab.user_django_id else False
            # Verificar se está vinculado a outro usuário
            vinculado_outro = colab.user_django_id and not is_vinculado_usuario_atual
            
            data.append({
                'id': colab.id,
                'nome': colab.nome_completo,
                'setor': colab.setor.nome if colab.setor else '-',
                'cargo': colab.cargo or '-',
                'vinculado': is_vinculado_usuario_atual,
                'vinculado_outro': vinculado_outro,
                'usuario_vinculado': colab.user_django.username if colab.user_django else None
            })
        
        return JsonResponse({'success': True, 'colaboradores': data})
    
    except Exception as e:
        logger.error(f'Erro ao listar colaboradores: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def api_criar_usuario(request):
    """
    API para criar novo usuário.
    Apenas superusuários podem criar usuários.
    """
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem criar usuários'}, status=403)
    """
    API para criar um novo usuário no sistema.
    Gera uma senha temporária aleatória.
    """
    if not request.user.is_superuser and not request.user.is_staff:
        return JsonResponse({'success': False, 'error': 'Permissão negada'}, status=403)
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido'}, status=405)
    
    try:
        data = json.loads(request.body)
        username = data.get('username', '').strip().lower()
        email = data.get('email', '').strip()
        first_name = data.get('first_name', '').strip()
        last_name = data.get('last_name', '').strip()
        is_staff = data.get('is_staff', False)
        colaborador_id = data.get('colaborador_id')
        
        # Validações
        if not username:
            return JsonResponse({'success': False, 'error': 'Nome de usuário é obrigatório'})
        
        if len(username) < 3:
            return JsonResponse({'success': False, 'error': 'Nome de usuário deve ter pelo menos 3 caracteres'})
        
        # Verificar se usuário já existe
        if User.objects.filter(username__iexact=username).exists():
            return JsonResponse({'success': False, 'error': 'Este nome de usuário já está em uso'})
        
        # Verificar email duplicado (se fornecido)
        if email and User.objects.filter(email__iexact=email).exists():
            return JsonResponse({'success': False, 'error': 'Este e-mail já está em uso'})
        
        # Gerar senha temporária segura
        temp_password = secrets.token_urlsafe(12)
        
        # Criar o usuário
        user = User.objects.create_user(
            username=username,
            email=email or None,
            password=temp_password,
            first_name=first_name,
            last_name=last_name,
            is_staff=is_staff,
            is_active=True
        )
        
        # Vincular colaborador se fornecido
        colaborador_nome = None
        if colaborador_id:
            try:
                colaborador = Colaborador.objects.get(id=colaborador_id, user_django__isnull=True)
                colaborador.user_django = user
                colaborador.save()
                colaborador_nome = colaborador.nome_completo
            except Colaborador.DoesNotExist:
                pass  # Ignorar se colaborador não existe ou já está vinculado
        
        logger.info(f'Novo usuário criado: {username} por {request.user.username}')
        
        return JsonResponse({
            'success': True,
            'message': f'Usuário {username} criado com sucesso!',
            'user_id': user.id,
            'temp_password': temp_password,
            'colaborador_nome': colaborador_nome
        })
    
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Dados inválidos'}, status=400)
    except Exception as e:
        logger.error(f'Erro ao criar usuário: {str(e)}')
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def criar_usuario_view(request):
    """
    View para criar novo usuário com formulário dedicado.
    O admin define username e senha.
    Apenas superusuários podem criar usuários.
    """
    if not request.user.is_superuser:
        messages.error(request, 'Apenas superusuários podem criar usuários.')
        return redirect('rh:listar_usuarios')
    
    if request.method == 'POST':
        username = request.POST.get('username', '').strip().lower()
        password = request.POST.get('password', '').strip()
        password_confirm = request.POST.get('password_confirm', '').strip()
        email = request.POST.get('email', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        is_staff = request.POST.get('is_staff') == 'on'
        colaborador_id = request.POST.get('colaborador_id')
        
        errors = []
        
        # Validações
        if not username:
            errors.append('Nome de usuário é obrigatório.')
        elif len(username) < 3:
            errors.append('Nome de usuário deve ter pelo menos 3 caracteres.')
        elif ' ' in username:
            errors.append('Nome de usuário não pode conter espaços.')
        elif User.objects.filter(username__iexact=username).exists():
            errors.append('Este nome de usuário já está em uso.')
        
        if not password:
            errors.append('Senha é obrigatória.')
        elif len(password) < 6:
            errors.append('Senha deve ter pelo menos 6 caracteres.')
        elif password != password_confirm:
            errors.append('As senhas não conferem.')
        
        if email and User.objects.filter(email__iexact=email).exists():
            errors.append('Este e-mail já está em uso.')
        
        if errors:
            for error in errors:
                messages.error(request, error)
            return render(request, 'rh/usuario_criar.html', {
                'form_data': {
                    'username': username,
                    'email': email,
                    'first_name': first_name,
                    'last_name': last_name,
                    'is_staff': is_staff,
                    'colaborador_id': colaborador_id,
                },
                'colaboradores': Colaborador.objects.filter(user_django__isnull=True, is_active=True).select_related('setor').order_by('nome_completo')
            })
        
        # Criar o usuário
        user = User.objects.create_user(
            username=username,
            email=email or None,
            password=password,
            first_name=first_name,
            last_name=last_name,
            is_staff=is_staff,
            is_active=True
        )
        
        # Vincular colaborador se fornecido
        if colaborador_id:
            try:
                colaborador = Colaborador.objects.get(id=colaborador_id, user_django__isnull=True)
                colaborador.user_django = user
                colaborador.save()
            except Colaborador.DoesNotExist:
                pass
        
        logger.info(f'Novo usuário criado: {username} por {request.user.username}')
        messages.success(request, f'Usuário "{username}" criado com sucesso!')
        return redirect('rh:detalhe_usuario', user_id=user.id)
    
    # GET - exibir formulário
    colaboradores = Colaborador.objects.filter(
        user_django__isnull=True, 
        is_active=True
    ).select_related('setor').order_by('nome_completo')
    
    return render(request, 'rh/usuario_criar.html', {
        'colaboradores': colaboradores
    })


@login_required
def atualizar_liderancas_em_massa(request):
    """View para atualizar líder, supervisor e gerente em massa por setor e turno"""
    from django.shortcuts import render
    from organization.models import Setor
    from core.models import TURNOS_CHOICES
    from django.db.models import Q
    
    setor_id = request.POST.get('setor_id', '')
    turno = request.POST.get('turno', '')
    lider_id = request.POST.get('lider_id', '')
    vice_lider_id = request.POST.get('vice_lider_id', '')
    supervisor_id = request.POST.get('supervisor_id', '')
    gerente_id = request.POST.get('gerente_id', '')

    # Obter dados para o formulário
    setores = Setor.objects.all().order_by('nome')
    turnos = TURNOS_CHOICES
    
    # Listar colaboradores que podem ser líderes, supervisores ou gerentes
    lideres = Colaborador.objects.filter(posto_lideranca__in=["LIDER", "VICE_LIDER", "SUPERVISOR", "GERENTE", "QUALIDADE", "PROCESSOS", "MANUTENCAO", "EHS"], is_active=True).order_by('nome_completo')
    vice_lideres = lideres
    supervisores = Colaborador.objects.filter(posto_lideranca__in=["SUPERVISOR", "GERENTE"], is_active=True).order_by('nome_completo')
    gerentes = Colaborador.objects.filter(posto_lideranca="GERENTE", is_active=True).order_by('nome_completo')

    # Colaboradores que serão atualizados (inclui ativos, em férias, afastados e desligados)
    colaboradores_afetados = Colaborador.objects.all()
    
    # Aplicar filtros
    if setor_id:
        try:
            colaboradores_afetados = colaboradores_afetados.filter(setor_id=int(setor_id))
        except:
            pass
    
    if turno:
        colaboradores_afetados = colaboradores_afetados.filter(turno=turno)
    
    # Contar colaboradores que serão atualizados
    total_atualizacoes = colaboradores_afetados.count()
    
    # Se é POST e tem confirmação, atualizar
    if request.method == 'POST' and setor_id and turno:
        confirmar = request.POST.get('confirmar', '')
        
        if confirmar == 'sim':
            updates = {}
            if lider_id:
                try:
                    updates['lider_id'] = int(lider_id)
                except:
                    pass
            if vice_lider_id:
                try:
                    updates['vice_lider_id'] = int(vice_lider_id)
                except:
                    pass
            if supervisor_id:
                try:
                    updates['supervisor_id'] = int(supervisor_id)
                except:
                    pass
            if gerente_id:
                try:
                    updates['gerente_id'] = int(gerente_id)
                except:
                    pass
            
            if updates:
                updated_count = colaboradores_afetados.update(**updates)
                
                return render(request, 'rh/atualizar_liderancas_em_massa.html', {
                    'setores': setores,
                    'turnos': turnos,
                    'lideres': lideres,
                    'vice_lideres': vice_lideres,
                    'supervisores': supervisores,
                    'gerentes': gerentes,
                    'sucesso': True,
                    'atualizado_count': updated_count,
                    'setor_nome': Setor.objects.get(id=setor_id).nome if setor_id else '',
                    'turno_label': dict(turnos).get(turno, ''),
                })
    
    # Mostrar preview se há filtros
    preview_colaboradores = []
    if setor_id and turno:
        preview_colaboradores = colaboradores_afetados[:20]  # Mostrar até 20 na preview
    
    context = {
        'setores': setores,
        'turnos': turnos,
        'lideres': lideres,
        'vice_lideres': vice_lideres,
        'supervisores': supervisores,
        'gerentes': gerentes,
        'setor_id': setor_id,
        'turno': turno,
        'lider_id': lider_id,
        'vice_lider_id': vice_lider_id,
        'supervisor_id': supervisor_id,
        'gerente_id': gerente_id,
        'preview_colaboradores': preview_colaboradores,
        'total_total': total_atualizacoes,  # wait, total_atualizacoes count name in context
        'total_atualizacoes': total_atualizacoes,
    }
    
    return render(request, 'rh/atualizar_liderancas_em_massa.html', context)


@login_required
def planejamento_hora_extra_list_view(request):
    colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
    
    # Restringe a visualização aos planejamentos que contêm pelo menos um colaborador acessível
    queryset = PlanejamentoHoraExtra.objects.filter(colaboradores__in=colaboradores_acessiveis).distinct()
    
    # Filtros
    busca = request.GET.get('busca', '').strip()
    if busca:
        queryset = queryset.filter(motivo__icontains=busca)
        
    data_inicio = request.GET.get('data_inicio')
    if data_inicio:
        queryset = queryset.filter(data__gte=data_inicio)
        
    data_fim = request.GET.get('data_fim')
    if data_fim:
        queryset = queryset.filter(data__lte=data_fim)
        
    colaborador_id = request.GET.get('colaborador_id')
    if colaborador_id:
        queryset = queryset.filter(colaboradores__id=colaborador_id)

    tipo = request.GET.get('tipo', '').strip()
    if tipo:
        queryset = queryset.filter(tipo=tipo)
        
    semana = request.GET.get('semana', '').strip()
    if semana:
        today = date.today()
        start_of_current_week = today - timedelta(days=today.weekday())
        if semana == 'passada':
            start_date = start_of_current_week - timedelta(weeks=1)
            end_date = start_date + timedelta(days=6)
        elif semana == 'atual':
            start_date = start_of_current_week
            end_date = start_date + timedelta(days=6)
        elif semana == 'proxima':
            start_date = start_of_current_week + timedelta(weeks=1)
            end_date = start_date + timedelta(days=6)
        queryset = queryset.filter(data__range=[start_date, end_date])

    # Ordenação
    queryset = queryset.order_by('-data', '-id')
    
    # Paginação
    paginator = Paginator(queryset, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    # Calcular totais de horas de forma robusta
    total_horas_extras_plan = timedelta()
    total_horas_extras_hh = timedelta()
    total_folgas_plan = timedelta()
    total_folgas_hh = timedelta()
    
    for plan in queryset.prefetch_related('colaboradores'):
        dura = plan.horas_extras or timedelta()
        count = plan.colaboradores.count()
        if plan.tipo == 'HORA_EXTRA':
            total_horas_extras_plan += dura
            total_horas_extras_hh += dura * count
        elif plan.tipo == 'FOLGA':
            total_folgas_plan += dura
            total_folgas_hh += dura * count
        
    def format_td(td):
        total_seconds = int(td.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        
    total_he_planejadas = format_td(total_horas_extras_plan)
    total_he_hh = format_td(total_horas_extras_hh)
    total_folgas_planejadas = format_td(total_folgas_plan)
    total_folgas_hh = format_td(total_folgas_hh)
    
    # Se houver querystring com filtros, mantemos na paginação
    params = request.GET.copy()
    if 'page' in params:
        del params['page']
    querystring = params.urlencode()
    
    context = {
        'page_obj': page_obj,
        'colaboradores': colaboradores_acessiveis.order_by('nome_completo'),
        'total_he_planejadas': total_he_planejadas,
        'total_he_hh': total_he_hh,
        'total_folgas_planejadas': total_folgas_planejadas,
        'total_folgas_hh': total_folgas_hh,
        'total_planejamentos': queryset.count(),
        'busca': busca,
        'data_inicio': data_inicio,
        'data_fim': data_fim,
        'colaborador_id': colaborador_id,
        'tipo': tipo,
        'semana': semana,
        'querystring': querystring,
    }
    return render(request, 'rh/planejamento_hora_extra_list.html', context)


@login_required
def planejamento_hora_extra_create_view(request):
    colabs_queryset = get_colaboradores_acessiveis(request.user)
    selected_ids = []
    selected_motivos_ids = []
    if request.method == 'POST':
        form = PlanejamentoHoraExtraForm(request.POST, usuario_logado=request.user)
        if form.is_valid():
            planejamento = form.save(commit=False)
            planejamento.criado_por = request.user
            planejamento.save()
            form.save_m2m()
            messages.success(request, "Planejamento registrado com sucesso!")
            return redirect('rh:planejamento_hora_extra_list')
        selected_ids = [int(x) for x in request.POST.getlist('colaboradores') if x.isdigit()]
        selected_motivos_ids = [int(x) for x in request.POST.getlist('motivos') if x.isdigit()]
    else:
        form = PlanejamentoHoraExtraForm(usuario_logado=request.user)
        
    setores_ids = colabs_queryset.values_list('setor_id', flat=True).distinct()
    setores = Setor.objects.filter(id__in=setores_ids).order_by('nome')
    lideres_ids = colabs_queryset.values_list('lider_id', flat=True).distinct()
    lideres = Colaborador.objects.filter(id__in=lideres_ids).order_by('nome_completo')
    turnos = list(filter(None, set(colabs_queryset.values_list('turno', flat=True))))
        
    return render(request, 'rh/planejamento_hora_extra_form.html', {
        'form': form,
        'titulo': 'Novo Planejamento',
        'selected_ids': selected_ids,
        'selected_motivos_ids': selected_motivos_ids,
        'setores': setores,
        'lideres': lideres,
        'turnos': turnos,
    })


@login_required
def planejamento_hora_extra_update_view(request, plan_id):
    colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
    planejamento = get_object_or_404(
        PlanejamentoHoraExtra.objects.filter(colaboradores__in=colaboradores_acessiveis).distinct(),
        id=plan_id
    )
    
    selected_ids = list(planejamento.colaboradores.values_list('id', flat=True))
    selected_motivos_ids = list(planejamento.motivos.values_list('id', flat=True))
    if request.method == 'POST':
        form = PlanejamentoHoraExtraForm(request.POST, instance=planejamento, usuario_logado=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Planejamento atualizado com sucesso!")
            return redirect('rh:planejamento_hora_extra_list')
        selected_ids = [int(x) for x in request.POST.getlist('colaboradores') if x.isdigit()]
        selected_motivos_ids = [int(x) for x in request.POST.getlist('motivos') if x.isdigit()]
    else:
        form = PlanejamentoHoraExtraForm(instance=planejamento, usuario_logado=request.user)
        
    setores_ids = colaboradores_acessiveis.values_list('setor_id', flat=True).distinct()
    setores = Setor.objects.filter(id__in=setores_ids).order_by('nome')
    lideres_ids = colaboradores_acessiveis.values_list('lider_id', flat=True).distinct()
    lideres = Colaborador.objects.filter(id__in=lideres_ids).order_by('nome_completo')
    turnos = list(filter(None, set(colaboradores_acessiveis.values_list('turno', flat=True))))
        
    return render(request, 'rh/planejamento_hora_extra_form.html', {
        'form': form,
        'titulo': f'Editar Planejamento #{planejamento.id}',
        'planejamento': planejamento,
        'selected_ids': selected_ids,
        'selected_motivos_ids': selected_motivos_ids,
        'setores': setores,
        'lideres': lideres,
        'turnos': turnos,
    })


@require_POST
@login_required
def planejamento_hora_extra_delete_view(request, plan_id):
    colaboradores_acessiveis = get_colaboradores_acessiveis(request.user)
    planejamento = get_object_or_404(
        PlanejamentoHoraExtra.objects.filter(colaboradores__in=colaboradores_acessiveis).distinct(),
        id=plan_id
    )
    planejamento.delete()
    messages.success(request, "Planejamento excluído com sucesso!")
    return redirect('rh:planejamento_hora_extra_list')


@login_required
def motivo_planejamento_list_view(request):
    from rh.models import MotivoPlanejamento
    motivos = MotivoPlanejamento.objects.all().order_by('nome')
    return render(request, 'rh/motivo_planejamento_list.html', {'motivos': motivos})


@login_required
def motivo_planejamento_create_view(request):
    from rh.forms.forms import MotivoPlanejamentoForm
    if request.method == 'POST':
        form = MotivoPlanejamentoForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Motivo cadastrado com sucesso!")
            return redirect('rh:motivo_planejamento_list')
    else:
        form = MotivoPlanejamentoForm()
    return render(request, 'rh/motivo_planejamento_form.html', {
        'form': form,
        'titulo': 'Novo Motivo'
    })


@login_required
def motivo_planejamento_update_view(request, pk):
    from rh.models import MotivoPlanejamento
    from rh.forms.forms import MotivoPlanejamentoForm
    motivo = get_object_or_404(MotivoPlanejamento, pk=pk)
    if request.method == 'POST':
        form = MotivoPlanejamentoForm(request.POST, instance=motivo)
        if form.is_valid():
            form.save()
            messages.success(request, "Motivo atualizado com sucesso!")
            return redirect('rh:motivo_planejamento_list')
    else:
        form = MotivoPlanejamentoForm(instance=motivo)
    return render(request, 'rh/motivo_planejamento_form.html', {
        'form': form,
        'titulo': 'Editar Motivo'
    })


@require_POST
@login_required
def motivo_planejamento_delete_view(request, pk):
    from rh.models import MotivoPlanejamento
    motivo = get_object_or_404(MotivoPlanejamento, pk=pk)
    motivo.delete()
    messages.success(request, "Motivo excluído com sucesso!")
    return redirect('rh:motivo_planejamento_list')


@require_POST
@login_required
def api_create_motivo(request):
    import json
    from django.http import JsonResponse
    from rh.models import MotivoPlanejamento
    try:
        data = json.loads(request.body)
        nome = data.get('nome', '').strip()
        tipo = data.get('tipo', 'AMBOS').strip()
        
        if not nome:
            return JsonResponse({'success': False, 'error': 'Nome do motivo é obrigatório.'}, status=400)
            
        if MotivoPlanejamento.objects.filter(nome__iexact=nome).exists():
            return JsonResponse({'success': False, 'error': 'Já existe um motivo cadastrado com este nome.'}, status=400)
            
        motivo = MotivoPlanejamento.objects.create(nome=nome, tipo=tipo)
        return JsonResponse({
            'success': True,
            'id': motivo.id,
            'nome': motivo.nome,
            'tipo': motivo.tipo,
            'tipo_display': motivo.get_tipo_display()
        })
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'JSON inválido.'}, status=400)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_http_methods(["POST"])
def api_totp_gerar(request):
    """
    Gera um novo TOTPDevice (não confirmado) para o usuário especificado.
    """
    import json
    from django.contrib.auth.models import User
    from django_otp.plugins.otp_totp.models import TOTPDevice
    
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        nome_dispositivo = data.get('nome', 'Meu Autenticador')
        
        target_user = get_object_or_404(User, id=user_id)
        
        # Apenas superusuários ou o próprio usuário podem adicionar
        if not request.user.is_superuser and request.user.id != target_user.id:
            return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
            
        # Limpar devices não confirmados anteriores do mesmo usuário
        TOTPDevice.objects.filter(user=target_user, confirmed=False).delete()
        
        # Criar novo device não confirmado
        device = TOTPDevice.objects.create(user=target_user, name=nome_dispositivo, confirmed=False)
        
        url = device.config_url
        
        return JsonResponse({'success': True, 'url': url, 'device_id': device.id})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@require_http_methods(["POST"])
def api_totp_confirmar(request):
    """
    Confirma um TOTPDevice recém criado se o token fornecido for válido.
    """
    import json
    from django_otp.plugins.otp_totp.models import TOTPDevice
    
    try:
        data = json.loads(request.body)
        device_id = data.get('device_id')
        token = data.get('token', '').strip()
        
        device = get_object_or_404(TOTPDevice, id=device_id)
        
        # Apenas superusuários ou o próprio usuário podem confirmar
        if not request.user.is_superuser and request.user.id != device.user.id:
            return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
            
        if device.verify_token(token):
            device.confirmed = True
            device.save()
            return JsonResponse({'success': True, 'message': 'Autenticador confirmado com sucesso!'})
        else:
            return JsonResponse({'success': False, 'error': 'Código inválido. Tente novamente.'})
            
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@require_http_methods(["POST"])
def api_totp_remover(request):
    """
    Remove um TOTPDevice existente.
    """
    import json
    from django_otp.plugins.otp_totp.models import TOTPDevice
    
    try:
        data = json.loads(request.body)
        device_id = data.get('device_id')
        
        device = get_object_or_404(TOTPDevice, id=device_id)
        
        # Apenas superusuários ou o próprio usuário podem remover
        if not request.user.is_superuser and request.user.id != device.user.id:
            return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
            
        device.delete()
        return JsonResponse({'success': True, 'message': 'Autenticador removido.'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@require_http_methods(["POST"])
def api_totp_toggle_isencao(request):
    """
    Ativa ou desativa a isenção de TOTP para um usuário.
    Apenas superusuários podem fazer isso.
    """
    import json
    from django.contrib.auth.models import User, Group
    
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Apenas superusuários podem alterar a isenção'}, status=403)
        
    try:
        data = json.loads(request.body)
        user_id = data.get('user_id')
        is_isento = data.get('is_isento', False)
        
        target_user = get_object_or_404(User, id=user_id)
        
        group, created = Group.objects.get_or_create(name='Isentos 2FA')
        
        if is_isento:
            target_user.groups.add(group)
        else:
            target_user.groups.remove(group)
            
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)
