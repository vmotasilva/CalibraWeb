"""Expansão de recorrência e consulta de ocorrências da Agenda."""
import calendar
from datetime import date, datetime, timedelta

from django.utils import timezone

from django.db.models import Q

from agenda import regras
from agenda.models import (
    Checklist,
    ChecklistCompartilhamento,
    ChecklistDiarioConclusao,
    Evento,
    EventoConclusao,
    ItemConclusao,
)

LIMITE_OCORRENCIAS = 1000  # proteção contra intervalos gigantes


def _add_months(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    ano, mes = d.year + m // 12, m % 12 + 1
    return d.replace(year=ano, month=mes, day=min(d.day, calendar.monthrange(ano, mes)[1]))


def datas_do_evento(evento: Evento, de: date, ate: date):
    """Datas (no fuso local) em que o evento ocorre dentro de [de, ate]."""
    inicio = timezone.localtime(evento.inicio).date()
    limite = min(ate, evento.recorrencia_ate) if evento.recorrencia_ate else ate
    if evento.recorrencia == Evento.REC_NENHUMA:
        fim = timezone.localtime(evento.fim).date() if evento.fim else inicio
        # evento de vários dias aparece em cada dia do intervalo
        d, saida = max(inicio, de), []
        while d <= min(fim, ate) and len(saida) < LIMITE_OCORRENCIAS:
            saida.append((d, inicio))
            d += timedelta(days=1)
        return saida
    saida, n = [], 0
    while len(saida) < LIMITE_OCORRENCIAS:
        if evento.recorrencia == Evento.REC_DIARIA:
            d = inicio + timedelta(days=n)
        elif evento.recorrencia == Evento.REC_SEMANAL:
            d = inicio + timedelta(weeks=n)
        else:
            d = _add_months(inicio, n)
        if d > limite:
            break
        if d >= de:
            saida.append((d, d))
        n += 1
    return saida


def agrupar(itens, condicoes=None):
    """Itens (dicts com "grupo" e "feito") agrupados pelo nome, na ordem da primeira aparição de cada agrupamento:
    [{nome, itens, feitos, total, condicao}]. Itens avulsos entram no agrupamento de mesmo nome.

    `condicoes` {nome do agrupamento: texto da condição especial} (opcional).
    """
    condicoes = condicoes or {}
    grupos, por_nome = [], {}
    for it in itens:
        g = por_nome.get(it["grupo"])
        if g is None:
            g = por_nome[it["grupo"]] = {"nome": it["grupo"], "itens": [], "condicao": condicoes.get(it["grupo"], "")}
            grupos.append(g)
        g["itens"].append(it)
    for g in grupos:
        g["total"] = len(g["itens"])
        g["feitos"] = sum(1 for i in g["itens"] if i["feito"])
    return grupos


def referencia_do_checklist(c):
    """Data de partida do checklist (referência de intervalos e meses): `diario_desde` ou a de criação."""
    return c.diario_desde or timezone.localtime(c.criado_em).date()


def itens_do_dia(c, itens, dia):
    """Itens do checklist que valem em `dia`: os de agrupamentos sem condição e os cuja condição especial se cumpre.

    Devolve (itens, {nome do agrupamento: texto da condição}).
    """
    itens = [i for i in itens if i.vale_em(dia)]  # inserções e remoções valem a partir da data da mudança
    grupos = list(c.grupos.all())
    if not grupos:
        return itens, {}
    ref = referencia_do_checklist(c)
    por_nome = {g.nome: g.regra for g in grupos}
    visiveis = [i for i in itens if regras.aplica(por_nome.get(i.grupo), dia, ref)]
    return visiveis, {g.nome: regras.descrever(g.regra) for g in grupos}


def ocorrencias(user, de: date, ate: date, so_checklist=False, editor=None):
    """Lista de dicts (um por dia/ocorrência) visíveis para o usuário no intervalo.

    `editor` é quem está olhando (a chefia, ao vistoriar um liderado): define o campo "editavel".
    """
    editor = editor or user
    qs = Evento.visiveis_para(user).select_related("criado_por", "checklist_modelo").prefetch_related("checklist_modelo__itens", "checklist_modelo__grupos")
    if so_checklist:
        qs = qs.filter(Q(checklist=True) | Q(checklist_modelo__isnull=False))
    # só eventos que podem tocar o intervalo: sem recorrência até o fim, ou recorrentes ainda vigentes
    fim_dt = timezone.make_aware(datetime.combine(ate, datetime.min.time())) + timedelta(days=1)
    qs = qs.filter(inicio__lt=fim_dt)
    eventos = list(qs)
    feitos = set(
        EventoConclusao.objects.filter(usuario=user, data__gte=de, data__lte=ate, evento__in=eventos).values_list(
            "evento_id", "data"
        )
    )
    itens_feitos = {}
    for ev_id, item_id, dia in ItemConclusao.objects.filter(
        usuario=user, data__gte=de, data__lte=ate, evento__in=eventos
    ).values_list("evento_id", "item_id", "data"):
        itens_feitos.setdefault((ev_id, dia), set()).add(item_id)
    saida = []
    hoje_local = timezone.localdate()
    for ev in eventos:
        modelo = ev.checklist_modelo
        itens_modelo = list(modelo.itens.all()) if modelo else []
        inicio_local = timezone.localtime(ev.inicio)
        duracao = (ev.fim - ev.inicio) if ev.fim else None
        for dia, base in datas_do_evento(ev, de, ate):
            marcados = itens_feitos.get((ev.id, dia), set())
            visiveis, condicoes = itens_do_dia(modelo, itens_modelo, dia) if modelo else ([], {})
            if so_checklist and modelo and itens_modelo and not visiveis:
                continue  # nenhum agrupamento do checklist vale neste dia
            itens = [
                {"id": i.id, "texto": i.texto, "grupo": i.grupo, "feito": i.id in marcados, "avulso": i.avulso, "ate": i.valido_ate if i.avulso else None, "vigente": i.avulso or i.vale_em(hoje_local)}
                for i in visiveis
            ]
            # com modelo associado, a ocorrência só está "feita" quando todos os itens estão marcados
            feito = (bool(itens) and all(i["feito"] for i in itens)) if modelo else (ev.id, dia) in feitos
            saida.append(
                {
                    "tipo": "evento",
                    "origem": "",
                    "checklist_id": None,
                    "id": ev.id,
                    "titulo": ev.titulo,
                    "descricao": ev.descricao,
                    "local": ev.local,
                    "escopo": ev.escopo,
                    "cor": ev.cor,
                    "dia": dia,
                    "hora_inicio": None if ev.dia_inteiro else inicio_local.time(),
                    "hora_fim": (
                        None
                        if ev.dia_inteiro or not duracao or ev.recorrencia == Evento.REC_NENHUMA and dia != base
                        else (inicio_local + duracao).time()
                    ),
                    "dia_inteiro": ev.dia_inteiro,
                    "checklist": ev.checklist or modelo is not None,
                    "checklist_titulo": modelo.titulo if modelo else "",
                    "itens": itens,
                    "grupos": agrupar(itens, condicoes),
                    "feito": feito,
                    "recorrente": ev.recorrencia != Evento.REC_NENHUMA,
                    "editavel": ev.pode_editar(editor),
                }
            )
    saida.sort(key=lambda o: (o["dia"], o["hora_inicio"] or datetime.min.time(), o["titulo"]))
    return saida


def datas_do_checklist(c: Checklist, inicio: date, ate: date):
    """Datas em [inicio, ate] em que o checklist recorrente vale, conforme a periodicidade.

    A referência (semana ou mês de partida) é `diario_desde`.
    """
    ref = referencia_do_checklist(c)
    if c.periodicidade == Checklist.PER_CADA_DIAS:  # a cada N dias, a partir da referência
        passo = max(1, c.intervalo)
        d = ref if inicio <= ref else ref + timedelta(days=-(-(inicio - ref).days // passo) * passo)
        saida = []
        while d <= ate and len(saida) < LIMITE_OCORRENCIAS:
            saida.append(d)
            d += timedelta(days=passo)
        return saida
    passo_meses = c.passo_meses
    if passo_meses:
        dia_mes = c.dia_mes or ref.day
        m_ref = ref.year * 12 + ref.month - 1
        m = inicio.year * 12 + inicio.month - 1
        saida = []
        while m <= ate.year * 12 + ate.month - 1 and len(saida) < LIMITE_OCORRENCIAS:
            if (m - m_ref) % passo_meses == 0:
                ano, mes = divmod(m, 12)
                d = date(ano, mes + 1, min(dia_mes, calendar.monthrange(ano, mes + 1)[1]))
                if inicio <= d <= ate:
                    saida.append(d)
            m += 1
        return saida
    dias = c.dias_set
    semana_ref = ref - timedelta(days=ref.weekday())
    passo_semanas = {Checklist.PER_QUINZENAL: 2, Checklist.PER_CADA_SEMANAS: max(1, c.intervalo)}.get(c.periodicidade, 1)
    saida, d = [], inicio
    while d <= ate and len(saida) < LIMITE_OCORRENCIAS:
        if d.weekday() in dias and ((d - timedelta(days=d.weekday()) - semana_ref).days // 7) % passo_semanas == 0:
            saida.append(d)
        d += timedelta(days=1)
    return saida


def checklists_diarios(user, de: date, ate: date, so_agenda=False):
    """Ocorrências dos checklists diários do usuário (um por dia válido), no mesmo formato de `ocorrencias`.

    so_agenda=True devolve só os que o usuário quis mostrar no calendário como atividade fixa.
    """
    recebidos = dict(ChecklistCompartilhamento.objects.filter(usuario=user).values_list("checklist_id", "desde"))
    qs = (
        Checklist.objects.filter(diario=True)
        .filter(Q(criado_por=user, incluir_dono=True) | Q(pk__in=recebidos.keys()))
        .select_related("criado_por")
        .prefetch_related("itens", "grupos")
    )
    if so_agenda:
        qs = qs.filter(na_agenda=True)
    checklists = list(qs)
    if not checklists:
        return []
    marcados = {}
    for item_id, dia, ck_id in ChecklistDiarioConclusao.objects.filter(
        usuario=user, data__gte=de, data__lte=ate, item__checklist__in=checklists
    ).values_list("item_id", "data", "item__checklist_id"):
        marcados.setdefault((ck_id, dia), set()).add(item_id)
    saida = []
    hoje_local = timezone.localdate()
    for c in checklists:
        itens_modelo = list(c.itens.all())
        inicio = max(x for x in (de, c.diario_desde, recebidos.get(c.id)) if x)  # recebido: vale da data do envio
        recebido = c.criado_por_id != user.pk
        for dia in datas_do_checklist(c, inicio, ate):
            feitos = marcados.get((c.id, dia), set())
            visiveis, condicoes = itens_do_dia(c, itens_modelo, dia)
            if itens_modelo and not visiveis:
                continue  # todos os agrupamentos têm condição e nenhuma vale neste dia
            itens = [
                {"id": i.id, "texto": i.texto, "grupo": i.grupo, "feito": i.id in feitos, "avulso": i.avulso, "ate": i.valido_ate if i.avulso else None, "vigente": i.avulso or i.vale_em(hoje_local)}
                for i in visiveis
            ]
            saida.append(
                {
                    "tipo": "checklist_diario",
                    "checklist_id": c.id,
                    "id": c.id,
                    "titulo": c.titulo,
                    "origem": (c.criado_por.get_full_name() or c.criado_por.username) if recebido else "",
                    "descricao": c.descricao,
                    "local": "",
                    "escopo": Evento.ESCOPO_PESSOAL,
                    "cor": c.cor,
                    "dia": dia,
                    "hora_inicio": c.hora,
                    "hora_fim": None,
                    "dia_inteiro": c.hora is None,
                    "checklist": True,
                    "checklist_titulo": c.titulo,
                    "itens": itens,
                    "grupos": agrupar(itens, condicoes),
                    "feito": bool(itens) and all(i["feito"] for i in itens),
                    "recorrente": True,
                    "editavel": not recebido,
                }
            )
    saida.sort(key=lambda o: (o["dia"], o["hora_inicio"] or datetime.min.time(), o["titulo"]))
    return saida


def agenda_do_periodo(user, de: date, ate: date, editor=None):
    """Eventos + checklists diários marcados para aparecer na agenda (atividades fixas)."""
    todos = ocorrencias(user, de, ate, editor=editor) + checklists_diarios(user, de, ate, so_agenda=True)
    todos.sort(key=lambda o: (o["dia"], o["hora_inicio"] or datetime.min.time(), o["titulo"]))
    return todos


def compartilhados_do_periodo(user, de: date, ate: date):
    """Checklists de preenchimento em grupo com tarefas vencendo no intervalo: um chip por lista e dia de prazo."""
    from agenda.models import ChecklistCompartilhado

    listas = ChecklistCompartilhado.visiveis_para(user).filter(arquivado=False).prefetch_related("tarefas")
    saida = []
    for lista in listas:
        por_dia = {}
        for t in lista.tarefas.all():
            if t.prazo and de <= t.prazo <= ate:
                por_dia.setdefault(t.prazo, []).append(t)
        for dia, tarefas in por_dia.items():
            itens = [{"id": t.id, "texto": t.texto, "grupo": t.grupo, "feito": t.concluida, "avulso": False, "ate": None, "vigente": True} for t in tarefas]
            saida.append(
                {
                    "tipo": "checklist_grupo",
                    "origem": "",
                    "checklist_id": lista.id,
                    "id": lista.id,
                    "titulo": lista.titulo,
                    "descricao": lista.descricao,
                    "local": "",
                    "escopo": Evento.ESCOPO_PESSOAL,
                    "cor": lista.cor,
                    "dia": dia,
                    "hora_inicio": None,
                    "hora_fim": None,
                    "dia_inteiro": True,
                    "checklist": True,
                    "checklist_titulo": lista.titulo,
                    "itens": itens,
                    "grupos": [],
                    "feito": all(i["feito"] for i in itens),
                    "recorrente": False,
                    "editavel": False,
                }
            )
    return saida


# status do planejamento de treinamento -> (rótulo, cor)
_TREINO_STATUS = {
    "PLANEJADO": ("Planejado", "#6c757d"),
    "CONFIRMADO": ("Confirmado", "#0d6efd"),
    "REALIZADO": ("Realizado", "#198754"),
    "CANCELADO": ("Cancelado", "#343a40"),
    "ATRASADO": ("Atrasado", "#dc3545"),
}


def _chave_treino(titulo, dia):
    return (" ".join((titulo or "").split()).casefold(), dia)


def treinamentos_do_periodo(de: date, ate: date, colaborador=None):
    """Treinamentos do módulo de Procedimentos no intervalo: planejados (data prevista) e registrados (listas de presença).

    Mesmos dados do calendário de treinamentos, no formato das ocorrências da agenda, com duas diferenças:
    o planejamento que já virou lista de presença (mesmo título e dia) não aparece duas vezes, e cada item
    traz `envolvido`: se o `colaborador` é instrutor ou participante.
    """
    from django.urls import reverse

    from procedures.models import ListaPresenca, PlanejamentoTreinamento

    def so_hora(valor):
        """Hora do dia (time) de um time ou datetime; vazio se não houver."""
        if not valor:
            return None
        if isinstance(valor, datetime):
            return (timezone.localtime(valor) if timezone.is_aware(valor) else valor).time()
        return valor

    def ocorrencia(titulo, dia, hora, status, cor, url, id_, envolvido):
        hora = so_hora(hora)
        return {
            "tipo": "treinamento", "origem": "", "checklist_id": None, "id": id_, "titulo": titulo, "descricao": "", "local": "",
            "escopo": Evento.ESCOPO_COMUM, "cor": cor, "dia": dia, "hora_inicio": hora, "hora_fim": None, "dia_inteiro": hora is None,
            "checklist": False, "checklist_titulo": "", "itens": [], "grupos": [], "feito": False, "recorrente": False,
            "editavel": False, "href": url, "status": status, "envolvido": envolvido,
        }

    planejamentos = list(PlanejamentoTreinamento.objects.filter(data_prevista__range=(de, ate)))
    listas = list(ListaPresenca.objects.filter(data_sessao__range=(de, ate)))
    meus_planejamentos, minhas_listas = set(), set()
    if colaborador is not None:
        meus_planejamentos = set(
            PlanejamentoTreinamento.objects.filter(data_prevista__range=(de, ate))
            .filter(Q(instrutor=colaborador) | Q(colaboradores=colaborador))
            .values_list("pk", flat=True)
        )
        filtro = Q(instrutor=colaborador) | Q(registros__colaborador=colaborador)
        if (colaborador.nome_completo or "").strip():
            filtro |= Q(instrutor_nome__iexact=colaborador.nome_completo.strip())  # instrutor digitado como texto livre
        minhas_listas = set(
            ListaPresenca.objects.filter(data_sessao__range=(de, ate)).filter(filtro).values_list("pk", flat=True)
        )
    saida, vistos = [], set()
    for l in listas:
        chave = (_chave_treino(l.titulo, l.data_sessao), l.hora_inicio)
        if chave in vistos:
            continue  # a mesma sessão cadastrada duas vezes
        vistos.add(chave)
        saida.append(ocorrencia(l.titulo, l.data_sessao, l.hora_inicio, "Registrado", "#0aa2c0",
                                reverse("procedures:lista_presenca_detail", kwargs={"pk": l.pk}), l.pk, l.pk in minhas_listas))
    registrados = {_chave_treino(l.titulo, l.data_sessao) for l in listas}
    for p in planejamentos:
        if p.status != "CANCELADO" and _chave_treino(p.titulo, p.data_prevista) in registrados:
            continue  # o planejamento já virou lista de presença: o registro é o que vale
        rotulo, cor = _TREINO_STATUS.get(p.status, (p.status, "#6c757d"))
        saida.append(ocorrencia(p.titulo, p.data_prevista, p.horario_previsto, rotulo, cor,
                                reverse("procedures:detalhe_planejamento", kwargs={"planejamento_id": p.id}), p.id, p.pk in meus_planejamentos))
    return saida


def _treinamentos_seguro(user, de: date, ate: date):
    """Os treinamentos são um extra: qualquer falha deles não pode derrubar o calendário da agenda."""
    try:
        from agenda.hierarquia import colaborador_do_usuario

        return treinamentos_do_periodo(de, ate, colaborador=colaborador_do_usuario(user))
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Falha ao carregar treinamentos para o calendário da agenda")
        return []


def calendario_do_periodo(user, de: date, ate: date, editor=None):
    """Tudo o que o calendário pode mostrar: eventos, checklists recorrentes (próprios e recebidos), prazos dos de grupo e treinamentos."""
    todos = (
        ocorrencias(user, de, ate, editor=editor)
        + checklists_diarios(user, de, ate)
        + compartilhados_do_periodo(user, de, ate)
        + _treinamentos_seguro(user, de, ate)
    )
    todos.sort(key=lambda o: (o["dia"], o["hora_inicio"] or datetime.min.time(), o["titulo"]))
    return todos


def checklist_do_dia(user, dia: date):
    """Checklists recorrentes e de eventos de um dia: eventos com checklist + checklists recorrentes (com ou sem agenda)."""
    todos = ocorrencias(user, dia, dia, so_checklist=True) + checklists_diarios(user, dia, dia)
    todos.sort(key=lambda o: (o["hora_inicio"] or datetime.min.time(), o["titulo"]))
    return todos


# ----------------------------------------------------------------------------------------------
# Meu checklist: acompanhamento único de todos os checklists ativos do usuário
# ----------------------------------------------------------------------------------------------
JANELA_PENDENCIAS = 7  # dias para trás em que o que ficou sem marcar vira "pendência anterior"


def _contagem(ocorrencia):
    """(total, feitos) de uma ocorrência: itens do checklist ou, sem itens, o próprio evento como um item."""
    if ocorrencia["itens"]:
        return len(ocorrencia["itens"]), sum(1 for i in ocorrencia["itens"] if i["feito"])
    return 1, int(ocorrencia["feito"])


def itens_compartilhados_do_usuario(user, dia: date, hoje: date):
    """Itens de checklists compartilhados cujo responsável é o usuário.

    Pendentes aparecem no dia de hoje (não pertencem a um dia específico); os concluídos, no dia em que foram concluídos.
    """
    from agenda.models import CompartilhadoTarefa

    saida = []
    qs = CompartilhadoTarefa.objects.filter(responsavel=user, lista__arquivado=False).select_related(
        "lista", "concluida_por"
    )
    for t in qs:
        if t.concluida:
            if not (t.concluida_em and timezone.localtime(t.concluida_em).date() == dia):
                continue
        elif dia != hoje:
            continue
        saida.append(
            {
                "id": t.id,
                "texto": t.texto,
                "grupo": t.grupo,
                "lista_id": t.lista_id,
                "dia": dia,
                "lista_titulo": t.lista.titulo,
                "cor": t.lista.cor,
                "prazo": t.prazo,
                "atrasada": t.atrasada(hoje),
                "feito": t.concluida,
                "concluida_por": (t.concluida_por.get_full_name() or t.concluida_por.username) if t.concluida_por_id else "",
            }
        )
    saida.sort(key=lambda x: (x["feito"], x["prazo"] or date.max, x["lista_titulo"], x["texto"]))
    return saida


def pendencias_anteriores(user, hoje: date, janela: int = JANELA_PENDENCIAS):
    """O que ficou sem marcar nos últimos `janela` dias, do mais recente ao mais antigo — só itens AVULSOS.

    Itens fixos dos checklists recorrentes/de eventos não geram pendência: cada dia é uma folha nova e o histórico fica no dia.

    Cada entrada é uma ocorrência com os itens que faltam: {dia, titulo, tipo, id, origem, cor, faltam: [item...], total}.
    """
    de, ate = hoje - timedelta(days=janela), hoje - timedelta(days=1)
    todos = ocorrencias(user, de, ate, so_checklist=True) + checklists_diarios(user, de, ate)
    saida = []
    for o in todos:
        total, feitos = _contagem(o)
        if feitos >= total:
            continue
        faltam = [i for i in o["itens"] if i.get("avulso") and not i["feito"]]
        if not faltam:
            continue
        saida.append(
            {
                "dia": o["dia"],
                "titulo": o["titulo"],
                "tipo": o["tipo"],
                "id": o["id"],
                "origem": o["origem"],
                "cor": o["cor"],
                "faltam": faltam,
                "total": total,
            }
        )
    saida.sort(key=lambda p: (p["dia"], p["titulo"]), reverse=True)
    return saida


def acompanhamento(user, dia: date):
    """Meu checklist: tudo o que está ativo para o usuário, num acompanhamento só.

    - `itens`: checklists recorrentes (próprios e recebidos) e de eventos do dia (com agrupamentos);
    - `compartilhados`: itens de checklists compartilhados atribuídos ao usuário;
    - `pendencias`: o que ficou sem marcar nos últimos dias (só na visão de hoje);
    - `total`/`feitos`: progresso único (itens do dia + compartilhados), sem contar as pendências anteriores.
    """
    hoje = timezone.localdate()
    itens = checklist_do_dia(user, dia)
    compartilhados = itens_compartilhados_do_usuario(user, dia, hoje)
    pendencias = pendencias_anteriores(user, hoje) if dia == hoje else []
    from agenda.notas import anotar_contagens

    anotar_contagens(user, itens, compartilhados, pendencias)  # n_coment/n_ocorr de cada item, para os ícones
    total_dia = sum(_contagem(o)[0] for o in itens)
    feitos_dia = sum(_contagem(o)[1] for o in itens)
    return {
        "itens": itens,
        "compartilhados": compartilhados,
        "pendencias": pendencias,
        "total_dia": total_dia,
        "feitos_dia": feitos_dia,
        "total_compartilhados": len(compartilhados),
        "feitos_compartilhados": sum(1 for t in compartilhados if t["feito"]),
        "total": total_dia + len(compartilhados),
        "feitos": feitos_dia + sum(1 for t in compartilhados if t["feito"]),
        "pendencias_total": sum(len(p["faltam"]) for p in pendencias),
    }
