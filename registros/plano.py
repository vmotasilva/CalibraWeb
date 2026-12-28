"""Plano de ação dos registros: ações em shared.AcaoOcorrencia + colunas dos formulários."""
from datetime import date

from django.utils import timezone

from registros.importacao import ids_dos_nomes
from registros.models import ComplementoAcao
from shared.models import AcaoOcorrencia as A
from shared.ocorrencias import _invalidar_usuarios

ORIGEM = "registro"
CAMPOS = [
    "numero", "entrada", "referencia", "momento", "problema", "lab", "kpi", "descricao", "como", "recursos", "classificacao", "status",
    "prioridade", "quem",
    "prazo_inicial", "prazo", "comentarios", "eficaz",
]
ROTULOS = {
    "numero": "Nº da ação", "entrada": "Input", "referencia": "Referência", "momento": "Situação da mudança",
    "problema": "Problema", "lab": "Lab", "kpi": "KPI",
    "descricao": "Descrição", "como": "Como", "recursos": "Recursos necessários", "classificacao": "Classificação", "status": "Status", "prioridade": "Prioridade",
    "quem": "Quem", "prazo_inicial": "1º prazo", "prazo": "Prazo", "comentarios": "Comentários", "eficaz": "Ação eficaz?",
}
COMPLETA, CANCELADA = "Completa/Concluído", "Cancelada"
SITUACAO_ROTULO = dict(ComplementoAcao.SITUACOES)


def acoes_brutas(registro_ids):
    """Todas as ações (com complemento e responsáveis) dos registros, de uma vez: {registro_id: [ação, ...]}."""
    por_registro = {}
    for a in (A.objects.filter(origem=ORIGEM, ocorrencia_id__in=list(registro_ids))
              .select_related("complemento").prefetch_related("responsaveis")):
        por_registro.setdefault(a.ocorrencia_id, []).append(a)
    return por_registro


def acoes_do_registro(registro, acoes=None):
    """Ações vigentes (sem as redirecionadas), na ordem do plano: [(acao, complemento)].

    `acoes`: as ações brutas do registro já carregadas (acoes_brutas); sem elas a consulta é feita aqui."""
    qs = list(acoes) if acoes is not None else list(
        A.objects.filter(origem=ORIGEM, ocorrencia_id=registro.pk)
        .select_related("complemento").prefetch_related("responsaveis")
    )
    por_id = {a.pk: a for a in qs}
    saida, proximo = [], max([getattr(a, "complemento", None).numero for a in qs if getattr(a, "complemento", None)] or [0])
    for a in qs:
        if a.status == A.REDIRECIONADA:
            continue
        origem, comp = a, getattr(a, "complemento", None)
        while comp is None and origem.origem_acao_id in por_id:  # redirecionada herda as colunas
            origem = por_id[origem.origem_acao_id]
            comp = getattr(origem, "complemento", None)
        if comp is None:  # criada pela Central de Ocorrências
            proximo += 1
            comp = ComplementoAcao(numero=proximo, prazo_inicial=a.prazo)
        saida.append((a, comp))
    saida.sort(key=lambda par: (par[1].numero, par[0].pk))
    return saida


def status_rotulo(acao, comp):
    if acao.status == A.CONCLUIDA:
        return COMPLETA
    if acao.status == A.CANCELADA:
        return CANCELADA
    if acao.prazo and acao.prazo < timezone.localdate():
        return SITUACAO_ROTULO["ATRASADA"]
    return SITUACAO_ROTULO[comp.situacao]


def valores(acao, comp):
    """A ação no formato (texto) das colunas do formulário."""
    iso = lambda d: d.isoformat() if d else ""
    quem = comp.quem or " / ".join(c.nome_completo for c in acao.responsaveis.all())
    return {
        "numero": str(comp.numero), "entrada": comp.entrada, "referencia": comp.referencia,
        "momento": comp.momento, "problema": comp.problema, "lab": comp.lab,
        "kpi": comp.kpi, "descricao": acao.descricao.strip(), "como": comp.como, "recursos": comp.recursos, "classificacao": comp.classificacao,
        "status": status_rotulo(acao, comp), "prioridade": comp.prioridade, "quem": quem,
        "prazo_inicial": iso(comp.prazo_inicial or acao.prazo),
        "prazo": iso(acao.prazo) if acao.prazo != (comp.prazo_inicial or acao.prazo) else "",
        "comentarios": comp.comentarios, "eficaz": comp.eficaz,
    }


def proximo_numero(registro):
    return max([c.numero for _, c in acoes_do_registro(registro)] or [0]) + 1


def gravar(registro, acao, comp, novos, user, colaboradores):
    """Aplica `novos` (colunas do formulário) na ação. `acao` None cria."""
    if acao is None:
        acao = A(origem=ORIGEM, ocorrencia_id=registro.pk, criado_por=user)
        comp = comp or ComplementoAcao(numero=proximo_numero(registro))
    antes = set(acao.responsaveis.all()) if acao.pk else set()
    for campo in ("como", "recursos", "entrada", "referencia", "momento", "problema", "lab", "kpi", "classificacao", "prioridade", "comentarios", "eficaz", "quem"):
        if campo in novos:
            limite = ComplementoAcao._meta.get_field(campo).max_length
            setattr(comp, campo, novos[campo][:limite] if limite else novos[campo])
    if novos.get("numero", "").isdigit():
        comp.numero = int(novos["numero"])
    if "descricao" in novos:
        acao.descricao = novos["descricao"]
    if novos.get("prazo_inicial"):
        if acao.prazo == comp.prazo_inicial:
            acao.prazo = date.fromisoformat(novos["prazo_inicial"])
        comp.prazo_inicial = date.fromisoformat(novos["prazo_inicial"])
        acao.prazo = acao.prazo or comp.prazo_inicial
    if novos.get("prazo"):
        acao.prazo = date.fromisoformat(novos["prazo"])
    status = novos.get("status")
    if status:
        final = {COMPLETA: A.CONCLUIDA, CANCELADA: A.CANCELADA}.get(status)
        if final:
            if acao.status != final:
                acao.status, acao.encerrada_em, acao.encerrada_por = final, timezone.now(), user
        else:
            acao.status, acao.encerrada_em, acao.encerrada_por = A.ABERTA, None, None
            comp.situacao = {v: k for k, v in SITUACAO_ROTULO.items()}[status]
    acao.save()
    if "quem" in novos:
        acao.responsaveis.set(ids_dos_nomes(novos["quem"], colaboradores))
    comp.acao = acao
    comp.save()
    pessoas = antes | set(acao.responsaveis.select_related("user_django"))
    _invalidar_usuarios(user, *[c.user_django for c in pessoas if c.user_django_id])
    return acao, comp


__all__ = ["ORIGEM", "CAMPOS", "ROTULOS", "acoes_do_registro", "valores", "gravar", "proximo_numero"]
