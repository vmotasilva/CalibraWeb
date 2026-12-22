from django.conf import settings
from django.db import models
from django.utils import timezone

from shared.campos import ArquivoBase64Field


class RegistroQualidade(models.Model):
    """Uma linha do FOR.164 (Controle Anual dos Registros)."""

    TIPOS = [
        ("RNC", "RNC"),
        ("PLANO_ACAO", "Plano de Ação"),
        ("GESTAO_MUDANCA", "Gestão de Mudança"),
        ("MOC", "MOC"),
        ("REVISAO_GERENCIAL", "Revisão Gerencial"),
        ("A3", "A3"),
        ("8D", "8D"),
    ]
    EM_ANDAMENTO, CONCLUIDO, CANCELADO = "EM_ANDAMENTO", "CONCLUIDO", "CANCELADO"
    SITUACOES = [(EM_ANDAMENTO, "Em andamento"), (CONCLUIDO, "Concluído"), (CANCELADO, "Cancelado")]
    ATRASADO = "Atrasado"  # calculado; nunca gravado

    ORIGENS = [
        "Insumo", "Produto", "Indicador", "Auditoria", "Equipamento de Medição", "Processo", "Fornecedor",
        "Qualidade", "Manutenção", "Pesq. Satis. Cliente", "Rx Referential", "Outros",
    ]

    numero = models.CharField("Nº do registro", max_length=40, unique=True)
    tipo = models.CharField("Tipo de solução", max_length=20, choices=TIPOS)
    unidade = models.ForeignKey(
        "organization.Unidade", on_delete=models.PROTECT, related_name="registros_qualidade", verbose_name="Unidade",
    )
    data_abertura = models.DateField("Data de abertura", default=timezone.localdate)
    origem = models.CharField("Origem do problema", max_length=60, blank=True)
    descricao = models.TextField("Descrição da NC e/ou melhoria")
    causa_raiz = models.TextField("Causa raiz", blank=True)
    responsaveis = models.ManyToManyField(
        "rh.Colaborador", blank=True, related_name="registros_qualidade", verbose_name="Responsáveis",
    )
    responsaveis_texto = models.CharField("Responsável (texto)", max_length=300, blank=True)
    observacao = models.TextField("Observação", blank=True)
    link = models.URLField("Link do registro", max_length=2000, blank=True)
    link_rotulo = models.CharField("Nome do arquivo", max_length=300, blank=True)
    data_prevista = models.DateField("Data de fechamento programada", null=True, blank=True)
    data_fechamento = models.DateField("Data de fechamento", null=True, blank=True)
    situacao = models.CharField("Status", max_length=14, choices=SITUACOES, default=EM_ANDAMENTO)
    ordem = models.PositiveIntegerField("Linha no FOR.164", null=True, blank=True)
    # Valores na última troca com planilha (importação ou exportação): base para detectar conflitos.
    sincronia = models.JSONField(default=dict, blank=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-data_abertura", "-numero"]
        indexes = [models.Index(fields=["unidade", "data_abertura"])]
        verbose_name = "Registro da qualidade"
        verbose_name_plural = "Registros da qualidade"

    def __str__(self):
        return self.numero

    @property
    def atrasado(self) -> bool:
        return bool(
            self.situacao == self.EM_ANDAMENTO and self.data_prevista and self.data_prevista < timezone.localdate()
        )

    @property
    def status_rotulo(self) -> str:
        return self.ATRASADO if self.atrasado else self.get_situacao_display()


class TemplateControle(models.Model):
    """Arquivo do FOR.164 usado como base para gerar o controle atualizado."""

    codigo = models.CharField("Código e revisão", max_length=50, help_text="Ex.: FOR.164.R0")
    nome_arquivo = models.CharField(max_length=255, blank=True)
    arquivo_base64 = ArquivoBase64Field(blank=True, default="", verbose_name="Arquivo (.xlsx)")
    corrigir_faixas = models.BooleanField(
        "Corrigir faixas das fórmulas", default=True,
        help_text="Estende as fórmulas do Dashboard que param antes da última linha de registros.",
    )
    ativo = models.BooleanField(default=True)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-enviado_em", "-id"]
        verbose_name = "Template do controle de registros"
        verbose_name_plural = "Templates do controle de registros"

    def __str__(self):
        return self.codigo


class ImportacaoRegistro(models.Model):
    """Histórico de importações: a prévia fica guardada até a confirmação."""

    PREVIA, APLICADA = "PREVIA", "APLICADA"

    nome_arquivo = models.CharField(max_length=255)
    situacao = models.CharField(max_length=10, default=PREVIA, choices=[(PREVIA, "Prévia"), (APLICADA, "Aplicada")])
    dados = models.JSONField(default=dict)
    resultado = models.JSONField(default=dict, blank=True)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    enviado_em = models.DateTimeField(auto_now_add=True)
    aplicado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-enviado_em", "-id"]
        verbose_name = "Importação de registros"
        verbose_name_plural = "Importações de registros"
