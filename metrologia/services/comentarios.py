"""Comentários com citação (@) na solicitação de cotação."""
import re

from django.db.models import Prefetch
from django.utils import timezone

from metrologia.models import ComentarioSolicitacao, MencaoSolicitacao
from shared.inbox import invalidar_cache_inbox
from shared.ocorrencias import _nome_user
from shared.permissions import has_module_access, has_view_access

TAMANHO_MAXIMO = 4000


def pode_ver_solicitacao(user) -> bool:
    return has_module_access(user, "metrologia") and has_view_access(user, "metrologia:solicitacao_detail")


def comentar(solicitacao, autor, texto, ids):
    """Grava o comentário e as citações. Devolve (comentario, citados, sem_acesso).

    Só é avisado quem pode abrir a solicitação e cujo "@Nome" continua no texto.
    """
    from django.contrib.auth.models import User

    comentario = ComentarioSolicitacao.objects.create(solicitacao=solicitacao, autor=autor, texto=texto)
    ids = [int(i) for i in dict.fromkeys(ids) if str(i).isdigit()]
    citados, sem_acesso = [], []
    for u in User.objects.filter(pk__in=ids, is_active=True).exclude(pk=autor.pk):
        if f"@{_nome_user(u)}".casefold() not in texto.casefold():
            continue
        if not pode_ver_solicitacao(u):
            sem_acesso.append(_nome_user(u))
            continue
        MencaoSolicitacao.objects.create(comentario=comentario, usuario=u)
        invalidar_cache_inbox(u)
        citados.append(_nome_user(u))
    return comentario, citados, sem_acesso


def _trechos(texto, nomes):
    """Divide o texto em [(trecho, é_citação)] para destacar os @Nome na tela."""
    if not nomes:
        return [(texto, False)]
    # o nome mais longo primeiro: "@Ana Souza Lima" não pode parar em "@Ana Souza"
    padrao = "|".join(re.escape("@" + n) for n in sorted(nomes, key=len, reverse=True))
    partes = re.split(f"({padrao})", texto, flags=re.IGNORECASE)
    return [(p, i % 2 == 1) for i, p in enumerate(partes) if p]


def listar(solicitacao) -> list:
    comentarios = list(solicitacao.comentarios.select_related("autor__colaborador")
                       .defer("autor__colaborador__foto")
                       .prefetch_related(Prefetch(
                           "mencoes",
                           queryset=MencaoSolicitacao.objects.select_related("usuario__colaborador")
                           .defer("usuario__colaborador__foto"),
                       )))
    for c in comentarios:
        c.autor_nome = _nome_user(c.autor) or "Usuário removido"
        c.trechos = _trechos(c.texto, [_nome_user(m.usuario) for m in c.mencoes.all()])
    return comentarios


def marcar_lidas(solicitacao, user) -> None:
    n = MencaoSolicitacao.objects.filter(
        usuario=user, lida_em__isnull=True, comentario__solicitacao=solicitacao
    ).update(lida_em=timezone.now())
    if n:
        invalidar_cache_inbox(user)
