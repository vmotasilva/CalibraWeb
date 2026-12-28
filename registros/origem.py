"""Os registros da qualidade como origem da Central de Ocorrências."""
from django.db.models import Q
from django.urls import reverse

from registros.importacao import mapa_colaboradores, mapa_externos, nomes_de, norm
from registros.models import RegistroQualidade as R
from shared.ocorrencias import OcorrenciaItem, ResultadoAcao, STATUS_ABERTA, STATUS_ENCERRADA, _Origem
from shared.permissions import has_view_access


def _pessoas(reg, mapa, externos):
    """Os responsáveis um a um: colaboradores, externos e os nomes do texto que não ligam a ninguém.

    O texto vem do formulário importado ("Ana Reis / Bia"), por isso não vale como um nome só.
    """
    nomes = [c.nome_completo for c in reg.responsaveis.all()]
    ligados = [set(norm(n).split()) for n in nomes]
    for nome in nomes_de(reg.responsaveis_texto):
        chave = norm(nome)
        de_fora = externos.get(chave[:200], [])
        nomes += [n for n in de_fora if n not in nomes]
        if de_fora or mapa.get(chave[:200]) or any(set(chave.split()) <= partes for partes in ligados):
            continue  # já está na lista pelo nome do cadastro
        if all(norm(n) != chave for n in nomes):
            nomes.append(nome)
    return nomes


class OrigemRegistro(_Origem):
    key, nome, icon = "registro", "Ações Corretivas e Preventivas", "bi-journal-check"
    FILTROS = (("tipo", "Tipo"),)

    def base_qs(self, user):
        from shared.models import AcaoOcorrencia

        qs = (R.objects.select_related("unidade").prefetch_related("responsaveis")
              .defer("sincronia", "sincronia_formulario"))
        if has_view_access(user, "registros:lista"):
            return qs
        # Sem acesso ao módulo, a pessoa vê só os registros em que tem ação.
        ids = AcaoOcorrencia.objects.filter(origem=self.key, responsaveis__user_django=user).values("ocorrencia_id")
        return qs.filter(pk__in=ids)

    def aberta_q(self):
        return Q(situacao=R.EM_ANDAMENTO)

    def mine_q(self, user):
        return Q(responsaveis__user_django=user)

    def facetas_lote(self, objs):
        mapa, externos = mapa_colaboradores(), mapa_externos()
        for reg in objs:
            reg.pessoas = _pessoas(reg, mapa, externos)
        return {}

    def to_item(self, reg, user, mine_ids):
        pessoas = reg.pessoas if hasattr(reg, "pessoas") else _pessoas(reg, mapa_colaboradores(), mapa_externos())
        url = reverse("registros:detalhe", args=[reg.pk]) if has_view_access(user, "registros:detalhe") else ""
        return OcorrenciaItem(
            uid=f"{self.key}:{reg.pk}", origem=self.key, origem_nome=self.nome, icon=self.icon,
            titulo=f"{reg.numero} — {reg.descricao[:90]}", descricao=reg.descricao.strip(),
            status=STATUS_ABERTA if reg.situacao == R.EM_ANDAMENTO else STATUS_ENCERRADA,
            data=reg.data_abertura, responsaveis=list(pessoas),
            prazo=reg.data_prevista, vencida=reg.atrasado,
            detalhes=[("Unidade", reg.unidade.nome)], url_origem=url,
            facetas={"tipo": (reg.get_tipo_display(), reg.get_tipo_display().casefold())},
        )

    def executar(self, user, reg, acao, dados):
        return ResultadoAcao(False, "Altere o status do registro na tela de Controle de Registros.")
