"""Os registros da qualidade como origem da Central de Ocorrências."""
from django.db.models import Q
from django.urls import reverse

from registros.models import RegistroQualidade as R
from shared.ocorrencias import OcorrenciaItem, ResultadoAcao, STATUS_ABERTA, STATUS_ENCERRADA, _Origem
from shared.permissions import has_view_access


class OrigemRegistro(_Origem):
    key, nome, icon = "registro", "Ações Corretivas e Preventivas", "bi-journal-check"
    FILTROS = (("tipo", "Tipo"),)

    def base_qs(self, user):
        from shared.models import AcaoOcorrencia

        qs = R.objects.select_related("unidade").defer("sincronia", "sincronia_formulario")
        if has_view_access(user, "registros:lista"):
            return qs
        # Sem acesso ao módulo, a pessoa vê só os registros em que tem ação.
        ids = AcaoOcorrencia.objects.filter(origem=self.key, responsaveis__user_django=user).values("ocorrencia_id")
        return qs.filter(pk__in=ids)

    def aberta_q(self):
        return Q(situacao=R.EM_ANDAMENTO)

    def mine_q(self, user):
        return Q(responsaveis__user_django=user)

    def to_item(self, reg, user, mine_ids):
        url = reverse("registros:detalhe", args=[reg.pk]) if has_view_access(user, "registros:detalhe") else ""
        return OcorrenciaItem(
            uid=f"{self.key}:{reg.pk}", origem=self.key, origem_nome=self.nome, icon=self.icon,
            titulo=f"{reg.numero} — {reg.descricao[:90]}", descricao=reg.descricao.strip(),
            status=STATUS_ABERTA if reg.situacao == R.EM_ANDAMENTO else STATUS_ENCERRADA,
            data=reg.data_abertura, responsaveis=[reg.responsaveis_texto] if reg.responsaveis_texto else [],
            prazo=reg.data_prevista, vencida=reg.atrasado,
            detalhes=[("Unidade", reg.unidade.nome)], url_origem=url,
            facetas={"tipo": (reg.get_tipo_display(), reg.get_tipo_display().casefold())},
        )

    def executar(self, user, reg, acao, dados):
        return ResultadoAcao(False, "Altere o status do registro na tela de Controle de Registros.")
