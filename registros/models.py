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
    sincronia_formulario = models.JSONField(default=dict, blank=True)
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


FORMULARIOS = [
    ("FOR164", "FOR.164 - Controle Anual dos Registros"),
    ("FOR071", "FOR.071 - Relatório de Não Conformidade (RNC)"),
    ("FOR134", "FOR.134 - Plano de Ação"),
    ("FOR137", "FOR.137 - Relatório de Gestão de Mudança"),
    ("FOR135", "FOR.135 - Relatório de Revisão Gerencial"),
    ("FOR106", "FOR.106 - 8D (Método para Solução de Problemas)"),
    ("FOR114", "FOR.114 - A3 (Método para Solução de Problemas)"),
    ("MOC", "LATAM-FR-QMS-19 - MOC (Gestão de Mudança)"),
]


class DetalheRNC(models.Model):
    """Campos do FOR.071 que não existem no controle anual."""

    CLASSIFICACOES = [("CRITICO", "Crítico"), ("MAIOR", "Maior"), ("MENOR", "Menor"), ("MELHORIA", "Oportunidade de Melhoria")]
    FREQUENCIAS = [("RARA", "Rara"), ("OCASIONAL", "Ocasional"), ("FREQUENTE", "Frequente")]
    RISCOS = [("BAIXO", "Baixo"), ("MEDIO", "Médio"), ("ALTO", "Alto")]
    DISPOSICOES = [("CONCESSAO", "Aprovar sob concessão"), ("REJEITAR", "Rejeitar"), ("CORRIGIR", "Corrigir")]
    EFICACIAS = [("EFICAZ", "Eficaz"), ("NAO_EFICAZ", "Não eficaz")]

    registro = models.OneToOneField(RegistroQualidade, on_delete=models.CASCADE, related_name="rnc")
    classificacao = models.CharField("Classificação", max_length=10, blank=True, choices=CLASSIFICACOES)
    requisito = models.TextField("Requerimento / requisito", blank=True)
    evidencia = models.TextField("Evidência da não conformidade", blank=True)
    frequencia = models.CharField("Frequência", max_length=10, blank=True, choices=FREQUENCIAS)
    risco = models.CharField("Risco", max_length=10, blank=True, choices=RISCOS)
    contencao = models.TextField("Ação de contenção", blank=True)
    disposicao = models.CharField("Ação sobre a não conformidade", max_length=10, blank=True, choices=DISPOSICOES)
    eficacia = models.CharField("Análise crítica da eficácia", max_length=10, blank=True, choices=EFICACIAS)
    evidencia_implementacao = models.TextField("Evidência da implementação", blank=True)
    ishikawa = models.JSONField(default=dict, blank=True)
    porques = models.JSONField(default=list, blank=True)
    brainstorming = models.JSONField(default=dict, blank=True)
    pareto = models.JSONField(default=list, blank=True)  # [[causa, ocorrências], ...]
    # Exigências da ISO 13485 (8.5.2/8.5.3) que o FOR.071 não tem.
    avaliacao_regulatoria = models.TextField("A ação não afeta requisitos regulatórios, segurança e desempenho?", blank=True)
    eficacia_criterio = models.TextField("Critério de verificação da eficácia", blank=True)
    eficacia_data = models.DateField("Data da verificação da eficácia", null=True, blank=True)
    eficacia_responsavel = models.ForeignKey(
        "rh.Colaborador", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name="Quem verificou a eficácia",
    )

    class Meta:
        verbose_name = "Detalhe da RNC"
        verbose_name_plural = "Detalhes de RNC"


class DetalheFormulario(models.Model):
    """Campos do FOR.137, FOR.135, FOR.114 (A3), MOC ou FOR.106 (8D), pelas chaves de registros.outros."""

    registro = models.OneToOneField(RegistroQualidade, on_delete=models.CASCADE, related_name="ficha")
    dados = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Ficha de formulário"
        verbose_name_plural = "Fichas de formulários"


class ComplementoAcao(models.Model):
    """Colunas do plano de ação dos formulários que a ação de ocorrência não tem."""

    SITUACOES = [("PLANEJADA", "Planeada/Planejada"), ("ANDAMENTO", "En Curso/Andamento"), ("ATRASADA", "Retardo/Atrasada")]
    CLASSIFICACOES = [("Preventiva", "Preventiva"), ("Corretiva", "Corretiva")]
    EFICACIAS = [("Eficaz", "Eficaz"), ("Não Eficaz", "Não Eficaz"), ("Parcialmente Eficaz", "Parcialmente Eficaz")]
    MOMENTOS = [("Antes da Mudança", "Antes da Mudança"), ("Depois da Mudança", "Depois da Mudança")]

    acao = models.OneToOneField("shared.AcaoOcorrencia", on_delete=models.CASCADE, related_name="complemento")
    numero = models.PositiveIntegerField("Nº da ação", default=1)
    entrada = models.CharField("Input", max_length=60, blank=True)
    referencia = models.CharField("Referência no checklist", max_length=60, blank=True)
    momento = models.CharField("Situação da mudança", max_length=20, blank=True, choices=MOMENTOS)
    problema = models.TextField("Problema", blank=True)
    como = models.TextField("Como", blank=True)
    recursos = models.CharField("Recursos necessários", max_length=300, blank=True)
    lab = models.CharField("Lab", max_length=60, blank=True)
    kpi = models.CharField("KPI", max_length=100, blank=True)
    classificacao = models.CharField("Classificação", max_length=12, blank=True, choices=CLASSIFICACOES)
    situacao = models.CharField("Andamento", max_length=10, default="PLANEJADA", choices=SITUACOES)
    prioridade = models.CharField("Prioridade", max_length=1, blank=True, choices=[("S", "Sim"), ("N", "Não")])
    quem = models.CharField("Quem", max_length=300, blank=True)
    prazo_inicial = models.DateField("Primeiro prazo", null=True, blank=True)
    comentarios = models.TextField("Comentários do plano", blank=True)
    eficaz = models.CharField("Ação eficaz?", max_length=20, blank=True, choices=EFICACIAS)
    sincronia = models.JSONField(default=dict, blank=True)


class ResponsavelExterno(models.Model):
    """Responsável que não está no quadro de colaboradores: uma pessoa externa ou uma empresa."""

    PESSOA, EMPRESA = "PESSOA", "EMPRESA"
    TIPOS = [(PESSOA, "Pessoa externa"), (EMPRESA, "Empresa")]

    nome = models.CharField("Nome", max_length=200)
    chave = models.CharField("Nome normalizado", max_length=200, unique=True)
    tipo = models.CharField("Tipo", max_length=10, choices=TIPOS, default=PESSOA)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class NomeResponsavel(models.Model):
    """Como um nome escrito nos formulários se liga ao cadastro: a colaboradores e/ou externos.

    Sem nenhum dos dois: não é uma pessoa (área, setor) e o nome fica como está escrito.
    """

    chave = models.CharField("Nome normalizado", max_length=200, unique=True)
    nome = models.CharField("Nome no formulário", max_length=200)
    colaboradores = models.ManyToManyField("rh.Colaborador", blank=True, related_name="vinculos_de_nome")
    externos = models.ManyToManyField(ResponsavelExterno, blank=True, related_name="vinculos_de_nome")

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class TemplateControle(models.Model):
    """Arquivo de formulário usado como base para gerar o controle, a RNC ou o plano de ação."""

    formulario = models.CharField("Formulário", max_length=8, choices=FORMULARIOS, default="FOR164")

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
        verbose_name = "Template de formulário"
        verbose_name_plural = "Templates de formulários"

    def __str__(self):
        return self.codigo


class ImportacaoRegistro(models.Model):
    """Histórico de importações: a prévia fica guardada até a confirmação."""

    PREVIA, APLICADA = "PREVIA", "APLICADA"

    nome_arquivo = models.CharField(max_length=255)
    formulario = models.CharField(max_length=8, choices=FORMULARIOS, default="FOR164")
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
