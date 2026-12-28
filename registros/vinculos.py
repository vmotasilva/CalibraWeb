"""Ligação dos nomes escritos no campo "Quem" com o cadastro de colaboradores, e as métricas por pessoa."""
from django.db import transaction
from django.utils import timezone

from registros import plano
from registros.importacao import ids_dos_nomes, mapa_colaboradores, nomes_de, norm
from registros.models import NomeResponsavel, RegistroQualidade as R, ResponsavelExterno
from rh.models import Colaborador
from shared.models import AcaoOcorrencia as A
from shared.ocorrencias import _invalidar_usuarios


def _acoes(filtro=None):
    """Ações vigentes dos registros, com o texto "Quem" de cada uma."""
    qs = (A.objects.filter(origem=plano.ORIGEM).exclude(status=A.REDIRECIONADA)
          .select_related("complemento").prefetch_related("responsaveis"))
    if filtro is not None:
        qs = qs.filter(ocorrencia_id__in=filtro.values("pk"))
    for a in qs:
        comp = getattr(a, "complemento", None)
        yield a, comp


def rotulo(colaborador):
    inativo = "" if colaborador.is_active else " - inativo"
    return f"{colaborador.nome_completo} ({colaborador.matricula}){inativo}"


_COLUNAS_PESSOA = ("id", "nome_completo", "matricula", "is_active", "user_django")


def pessoas_para_vincular():
    """{rótulo: colaborador}. Inclui os inativos: os registros antigos citam quem já saiu."""
    # só o que o rótulo e o vínculo usam: a tabela de colaboradores tem dezenas de colunas (CPF, salário...)
    return {rotulo(c): c for c in Colaborador.objects.only(*_COLUNAS_PESSOA).order_by("-is_active", "nome_completo")}


def pendentes():
    """Nomes que não ligam a ninguém do cadastro: [{chave, nome, acoes, abertas, sugestao}]."""
    mapa, saida = mapa_colaboradores(), {}

    def somar(texto, aberta, eh_acao):
        for nome in nomes_de(texto):
            chave = norm(nome)[:200]
            if chave in mapa:
                continue
            item = saida.setdefault(chave, {"chave": chave, "nome": nome[:200], "acoes": 0, "abertas": 0, "registros": 0})
            item["acoes" if eh_acao else "registros"] += 1
            item["abertas"] += bool(eh_acao and aberta)

    # só o "Quem" e a situação de cada ação (antes lia a ação inteira, o complemento e os responsáveis de todas)
    acoes_quem = (A.objects.filter(origem=plano.ORIGEM, complemento__isnull=False).exclude(status=A.REDIRECIONADA)
                  .values_list("complemento__quem", "status"))
    for quem, status in acoes_quem:
        somar(quem, status == A.ABERTA, True)
    for texto in R.objects.exclude(responsaveis_texto="").values_list("responsaveis_texto", flat=True):
        somar(texto, False, False)

    cadastro = [(c, set(norm(f"{c.nome_completo} {c.nome_abreviado_manual}").split()))
                for c in Colaborador.objects.only("id", "nome_completo", "nome_abreviado_manual", "matricula", "is_active")]
    for item in saida.values():
        palavras = set(item["chave"].split())
        candidatos = [c for c, partes in cadastro if palavras <= partes]
        candidatos = [c for c in candidatos if c.is_active] or candidatos  # havendo ativo, ele vale mais
        item["sugestao"] = rotulo(candidatos[0]) if len(candidatos) == 1 else ""
    return sorted(saida.values(), key=lambda i: (-i["abertas"], -i["acoes"], i["chave"]))


def _com_o_nome(chave):
    """(ações, registros) em que o nome aparece."""
    tem = lambda texto: any(norm(n)[:200] == chave for n in nomes_de(texto))
    acoes = [a for a, comp in _acoes() if comp is not None and tem(comp.quem)]
    registros = [r for r in R.objects.exclude(responsaveis_texto="").only("pk", "responsaveis_texto")
                 if tem(r.responsaveis_texto)]
    return acoes, registros


def rotulo_externo(externo):
    return f"{externo.nome} ({'empresa' if externo.tipo == externo.EMPRESA else 'externo'})"


def externos_para_vincular():
    return {rotulo_externo(e): e for e in ResponsavelExterno.objects.all()}


def cadastrar_externo(nome, tipo):
    """A pessoa externa ou empresa com esse nome, criada se ainda não existe. None: nome ou tipo inválido."""
    nome = " ".join(str(nome or "").split())[:200]
    chave = norm(nome)[:200]
    if not chave or tipo not in dict(ResponsavelExterno.TIPOS):
        return None
    return ResponsavelExterno.objects.get_or_create(chave=chave, defaults={"nome": nome, "tipo": tipo})[0]


@transaction.atomic
def excluir_externo(externo, user):
    """O nome que só apontava para ele volta a ficar pendente."""
    so_dele = [v.pk for v in externo.vinculos_de_nome.all()
               if not v.colaboradores.exists() and v.externos.count() == 1]
    NomeResponsavel.objects.filter(pk__in=so_dele).delete()
    externo.delete()
    _invalidar_usuarios(user)


@transaction.atomic
def vincular(chave, nome, colaboradores, user, externos=()):
    """Grava o vínculo e o aplica em tudo o que já tem o nome. Sem ninguém: não é uma pessoa cadastrada."""
    colaboradores = list(colaboradores or ())
    vinculo, _ = NomeResponsavel.objects.update_or_create(chave=chave, defaults={"nome": nome})
    vinculo.colaboradores.set(colaboradores)
    vinculo.externos.set(externos)
    if not colaboradores:
        return 0
    acoes, registros = _com_o_nome(chave)
    for objeto in [*acoes, *registros]:
        objeto.responsaveis.add(*colaboradores)
    users = [c.user_django for c in colaboradores if c.user_django_id]
    if users:
        _invalidar_usuarios(user, *users)
    return len(acoes)


@transaction.atomic
def desfazer(vinculo, user):
    pessoas = list(vinculo.colaboradores.all())
    chave = vinculo.chave
    vinculo.delete()
    if not pessoas:
        return
    mapa = mapa_colaboradores()
    acoes, registros = _com_o_nome(chave)
    for objeto in [*acoes, *registros]:
        comp = getattr(objeto, "complemento", None) if isinstance(objeto, A) else None
        texto = comp.quem if comp is not None else objeto.responsaveis_texto
        ainda = ids_dos_nomes(texto, mapa)  # outro nome do mesmo texto ainda pode ligar à pessoa
        objeto.responsaveis.remove(*[p for p in pessoas if p.pk not in ainda])
    users = [p.user_django for p in pessoas if p.user_django_id]
    if users:
        _invalidar_usuarios(user, *users)


def por_colaborador(registros):
    """Métricas das ações (sem as canceladas) dos `registros`: (linhas por pessoa, linha sem vínculo)."""
    hoje = timezone.localdate()
    novo = lambda pessoa: {"pessoa": pessoa, "total": 0, "abertas": 0, "atrasadas": 0, "concluidas": 0, "eficazes": 0}
    linhas, sem = {}, novo(None)
    for a, comp in _acoes(registros):
        if a.status == A.CANCELADA:
            continue
        for linha in [linhas.setdefault(c.pk, novo(c)) for c in a.responsaveis.all()] or [sem]:
            linha["total"] += 1
            linha["abertas"] += a.status == A.ABERTA
            linha["atrasadas"] += bool(a.status == A.ABERTA and a.prazo and a.prazo < hoje)
            linha["concluidas"] += a.status == A.CONCLUIDA
            linha["eficazes"] += bool(comp and comp.eficaz == "Eficaz")
    for linha in [*linhas.values(), sem]:
        linha["percentual"] = round(100 * linha["concluidas"] / linha["total"]) if linha["total"] else 0
    ordenadas = sorted(linhas.values(), key=lambda l: (-l["atrasadas"], -l["abertas"], -l["total"], l["pessoa"].nome_completo))
    return ordenadas, sem


def acoes_da_pessoa(registros, colaborador_id):
    """Ações (sem as canceladas) de uma pessoa, ou sem vínculo (`colaborador_id` 0): as abertas primeiro."""
    saida = []
    for a, comp in _acoes(registros):
        ids = {c.pk for c in a.responsaveis.all()}
        if a.status != A.CANCELADA and (colaborador_id in ids if colaborador_id else not ids):
            saida.append((a, comp))
    saida.sort(key=lambda par: (par[0].status != A.ABERTA, par[0].prazo is None, par[0].prazo or timezone.localdate(), par[0].pk))
    numeros = dict(R.objects.filter(pk__in={a.ocorrencia_id for a, _ in saida}).values_list("pk", "numero"))
    hoje = timezone.localdate()
    return [{
        "acao": a, "registro": numeros.get(a.ocorrencia_id, ""), "quem": comp.quem if comp else "",
        "atrasada": bool(a.status == A.ABERTA and a.prazo and a.prazo < hoje),
    } for a, comp in saida]
