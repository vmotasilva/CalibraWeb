from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import models
from django.utils import timezone

from organization.models import Setor
from shared.campos import ArquivoBase64Field

class Turno(models.Model):
    nome = models.CharField(max_length=60, unique=True)
    sigla = models.CharField(max_length=10, unique=True, help_text='Ex.: T1')
    inicio = models.TimeField(null=True, blank=True, help_text='Horário de início. Com início e fim, a cobrança no sino só considera os turnos já iniciados.')
    fim = models.TimeField(null=True, blank=True, help_text='Horário de término. Se for menor que o início, o turno atravessa a meia-noite.')
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('ordem', 'sigla')

    def __str__(self):
        return f'{self.sigla} - {self.nome}'

    def horario(self):
        return f'{self.inicio:%H:%M} – {self.fim:%H:%M}' if self.inicio and self.fim else '—'


class Frequencia(models.Model):
    """Cadastro das frequências de verificação (ex.: Turno, Diário, Semanal, Cada troca de lâmina)."""
    PERIODICIDADES = [
        ('turno', 'A cada turno'),
        ('diaria', 'Diária'),
        ('semanal', 'Semanal'),
        ('quinzenal', 'Quinzenal'),
        ('mensal', 'Mensal'),
        ('trimestral', 'Trimestral'),
        ('semestral', 'Semestral'),
        ('anual', 'Anual'),
        ('evento', 'Sob demanda / por evento'),
    ]
    nome = models.CharField(max_length=120, unique=True)
    periodicidade = models.CharField(max_length=12, choices=PERIODICIDADES, default='evento')
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('ordem', 'nome')
        verbose_name_plural = 'frequências'

    def __str__(self):
        return self.nome


class ListaOpcoes(models.Model):
    """Lista suspensa reutilizável pelos campos (ex.: Realizado / Não realizado / Máq. parada)."""
    nome = models.CharField(max_length=80, unique=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('nome',)
        verbose_name = 'lista de opções'
        verbose_name_plural = 'listas de opções'

    def __str__(self):
        return self.nome

    def opcoes_resumo(self):
        return ' · '.join(o.valor if o.conforme else f'{o.valor} (desvio)' for o in self.opcoes.all())


class OpcaoLista(models.Model):
    lista = models.ForeignKey(ListaOpcoes, on_delete=models.CASCADE, related_name='opcoes')
    valor = models.CharField(max_length=60)
    conforme = models.BooleanField(default=True, help_text='Desmarque para opções que indicam desvio (ex.: Nok, Não realizado).')
    ordem = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ('ordem', 'id')
        unique_together = ('lista', 'valor')
        verbose_name = 'opção'
        verbose_name_plural = 'opções'

    def __str__(self):
        return self.valor


SEM_GRUPO = 'Sem grupo'


class GrupoPagina(models.Model):
    """Grupo de páginas de um formulário (ex.: Blocagem, Corte). Vale para todas as revisões; a página liga-se pelo nome."""
    formulario = models.ForeignKey('Formulario', on_delete=models.CASCADE, related_name='grupos')
    nome = models.CharField(max_length=80)
    ordem = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ('ordem', 'nome')
        unique_together = ('formulario', 'nome')
        verbose_name = 'grupo de páginas'
        verbose_name_plural = 'grupos de páginas'

    def __str__(self):
        return self.nome


class ValorEquivalente(models.Model):
    """Vínculo de um texto lançado (ex.: 'falta', 'ND') a uma opção cadastrada da lista; vale nas próximas importações de registros."""
    lista = models.ForeignKey(ListaOpcoes, on_delete=models.CASCADE, related_name='equivalentes')
    texto = models.CharField(max_length=120)
    chave = models.CharField(max_length=120, help_text='Texto normalizado (minúsculas, sem acento, só letras e dígitos).')
    opcao = models.ForeignKey(OpcaoLista, on_delete=models.CASCADE, related_name='equivalentes')

    class Meta:
        unique_together = ('lista', 'chave')
        verbose_name = 'valor equivalente'
        verbose_name_plural = 'valores equivalentes'

    def __str__(self):
        return f'{self.texto} -> {self.opcao.valor}'


class Formulario(models.Model):
    """Formulário de PCP de um setor (ex.: FOR.080 Surfaçagem). A estrutura fica nas revisões."""
    setor = models.ForeignKey(Setor, on_delete=models.PROTECT, related_name='formularios_pcp')
    codigo = models.CharField(max_length=30, unique=True, help_text='Ex.: FOR.080')
    titulo = models.CharField(max_length=150)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('codigo',)

    def __str__(self):
        return f'{self.codigo} - {self.titulo}'

    @property
    def versao_vigente(self):
        return self.versoes.filter(status=FormularioVersao.VIGENTE).order_by('-criado_em').first()

    def garantir_grupo(self, nome):
        """Cadastra o grupo (no fim da ordem) se ainda não existir e devolve o registro."""
        grupo = self.grupos.filter(nome=nome).first()
        if grupo is None:
            ultimo = self.grupos.order_by('-ordem').values_list('ordem', flat=True).first()
            grupo = GrupoPagina.objects.create(formulario=self, nome=nome, ordem=(ultimo + 1) if ultimo is not None else 0)
        return grupo

    def atribuir_grupo(self, nomes_paginas, grupo):
        """Move as páginas de mesmo nome, em todas as revisões, para o grupo ('' = remover do grupo)."""
        if grupo:
            self.garantir_grupo(grupo)
        n = Pagina.objects.filter(versao__formulario=self, nome__in=list(nomes_paginas)).update(grupo=grupo)
        for versao in self.versoes.all():
            self.renumerar_paginas(versao)
        return n

    def paginas_equivalentes(self, nomes):
        """Páginas de mesmo nome nas revisões vigente e em rascunho (as obsoletas ficam como histórico)."""
        return Pagina.objects.filter(versao__formulario=self, versao__status__in=[FormularioVersao.VIGENTE, FormularioVersao.RASCUNHO],
                                     nome__in=list(nomes))

    def definir_ordem_paginas(self, versao, nomes):
        """Grava a ordem de exibição (posição na lista) nas páginas de mesmo nome, nas revisões vigente e em rascunho
        e na revisão informada, para a ordem escolhida valer em todas as telas e nas próximas revisões."""
        for posicao, nome in enumerate(nomes, 1):
            Pagina.objects.filter(versao=versao, nome=nome).update(ordem=posicao)
            self.paginas_equivalentes([nome]).update(ordem=posicao)

    def renumerar_paginas(self, versao):
        """Numera as páginas de cada grupo da revisão de 1 a n, mantendo a ordem atual."""
        for grupo in set(versao.paginas.values_list('grupo', flat=True)):
            for numero, pagina in enumerate(versao.paginas.filter(grupo=grupo).order_by('ordem', 'pk'), 1):
                if pagina.ordem != numero:
                    Pagina.objects.filter(pk=pagina.pk).update(ordem=numero)

    def posicionar_pagina(self, pagina, posicao):
        """Move a página para a posição `posicao` (1 = primeira) dentro do grupo, renumerando as demais e as páginas de mesmo nome
        nas outras revisões. Posição fora do intervalo vai para o início ou o fim."""
        irmas = [p for p in pagina.versao.paginas.filter(grupo=pagina.grupo).order_by('ordem', 'pk') if p.pk != pagina.pk]
        posicao = max(1, min(int(posicao or 0) or len(irmas) + 1, len(irmas) + 1))
        irmas.insert(posicao - 1, pagina)
        self.definir_ordem_paginas(pagina.versao, [p.nome for p in irmas])

    def aplicar_ordem_campos(self, nome_pagina, chaves):
        """Aplica a ordem dos itens (lista de (item, etapa, descrição)) às páginas de mesmo nome nas revisões vigente e em rascunho."""
        indice = {c: i for i, c in enumerate(chaves)}
        for pagina in self.paginas_equivalentes([nome_pagina]):
            campos = sorted(pagina.campos.all(), key=lambda c: (indice.get((c.item, c.etapa, c.descricao), 10 ** 6), c.ordem, c.pk))
            for numero, c in enumerate(campos, 1):
                if c.ordem != numero:
                    Campo.objects.filter(pk=c.pk).update(ordem=numero)

    def ordenar_grupos(self, grupos):
        """Reordena um dict {nome_do_grupo: valor} pela ordem cadastrada; 'Sem grupo' sempre por último."""
        ordem = {g.nome: g.ordem for g in self.grupos.all()}
        chaves = sorted(grupos, key=lambda n: (n == SEM_GRUPO, ordem.get(n, 10 ** 6), n.lower()))
        return {k: grupos[k] for k in chaves}


class FormularioVersao(models.Model):
    """Revisão do formulário. Só rascunhos são editáveis; a vigente é travada e uma mudança vira nova revisão."""
    RASCUNHO, VIGENTE, OBSOLETA = 'rascunho', 'vigente', 'obsoleta'
    STATUS = [(RASCUNHO, 'Rascunho'), (VIGENTE, 'Vigente'), (OBSOLETA, 'Obsoleta')]

    formulario = models.ForeignKey(Formulario, on_delete=models.CASCADE, related_name='versoes')
    revisao = models.CharField(max_length=10, help_text='Ex.: R15')
    status = models.CharField(max_length=10, choices=STATUS, default=RASCUNHO)
    vigencia = models.DateField(null=True, blank=True, help_text='Data em que a revisão passou a valer.')
    motivo = models.TextField(blank=True, help_text='O que mudou nesta revisão.')
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ('-criado_em', '-id')
        unique_together = ('formulario', 'revisao')

    def __str__(self):
        return f'{self.formulario.codigo}.{self.revisao}'

    @property
    def editavel(self):
        return self.status == self.RASCUNHO

    def publicar(self):
        """Torna esta revisão a vigente e marca a anterior como obsoleta."""
        FormularioVersao.objects.filter(formulario=self.formulario, status=self.VIGENTE).exclude(pk=self.pk).update(status=self.OBSOLETA)
        self.status = self.VIGENTE
        self.vigencia = self.vigencia or timezone.localdate()
        self.save(update_fields=['status', 'vigencia'])

    def proxima_revisao(self):
        """Sugere o rótulo da próxima revisão (R15 -> R16), preservando o padding."""
        digitos = ''.join(c for c in self.revisao if c.isdigit())
        if not digitos:
            return f'{self.revisao}.1'
        prefixo = self.revisao[:self.revisao.index(digitos)]
        return f'{prefixo}{int(digitos) + 1:0{len(digitos)}d}'

    def clonar(self, revisao, usuario=None, motivo=''):
        """Cria um rascunho com a mesma estrutura (páginas e campos) para a nova revisão."""
        nova = FormularioVersao.objects.create(
            formulario=self.formulario, revisao=revisao, status=self.RASCUNHO, motivo=motivo, criado_por=usuario)
        for pagina in self.paginas.prefetch_related('campos'):
            campos = list(pagina.campos.all())
            pagina.pk = None
            pagina.versao = nova
            pagina.save()
            for campo in campos:
                campo.pk = None
                campo.pagina = pagina
                campo.save()
        return nova


class Pagina(models.Model):
    """Página do formulário: um equipamento/processo com a sua lista de verificações."""
    versao = models.ForeignKey(FormularioVersao, on_delete=models.CASCADE, related_name='paginas')
    nome = models.CharField(max_length=120)
    codigo_sistema = models.CharField(max_length=60, blank=True, help_text='Código da página no sistema (aba da planilha).')
    grupo = models.CharField(max_length=80, blank=True, help_text='Agrupador no índice (ex.: Blocagem, Corte, Polimento).')
    maquina = models.ForeignKey('maquinas.Maquina', null=True, blank=True, on_delete=models.SET_NULL, related_name='paginas_pcp')
    ordem = models.PositiveSmallIntegerField('Ordem no grupo', default=0, help_text='Nº da página dentro do grupo (1, 2, 3…).')
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('grupo', 'ordem', 'nome')

    def __str__(self):
        return self.nome

    def renumerar_campos(self):
        """Numera os itens do bloco de 1 a n, mantendo a ordem atual (o Nº identifica o item dentro do bloco)."""
        for numero, campo in enumerate(self.campos.order_by('ordem', 'pk'), 1):
            if campo.ordem != numero:
                Campo.objects.filter(pk=campo.pk).update(ordem=numero)

    def mover_campo(self, campo, posicao):
        """Move o item para o Nº `posicao` (1 = primeiro), renumerando os demais. Devolve as chaves (item, etapa, descrição) na nova ordem."""
        outros = [c for c in self.campos.order_by('ordem', 'pk') if c.pk != campo.pk]
        posicao = max(1, min(int(posicao or 0) or len(outros) + 1, len(outros) + 1))
        outros.insert(posicao - 1, campo)
        for numero, c in enumerate(outros, 1):
            if c.ordem != numero:
                Campo.objects.filter(pk=c.pk).update(ordem=numero)
        return [(c.item, c.etapa, c.descricao) for c in outros]


class Campo(models.Model):
    """Item verificado numa página (linha do formulário)."""
    LISTA, NUMERO, TEXTO = 'lista', 'numero', 'texto'
    TIPOS = [(LISTA, 'Lista suspensa'), (NUMERO, 'Número'), (TEXTO, 'Texto')]

    pagina = models.ForeignKey(Pagina, on_delete=models.CASCADE, related_name='campos')
    item = models.CharField(max_length=20, blank=True, help_text='Código do item no formulário (ex.: B-12).')
    etapa = models.CharField('Etapa / contexto', max_length=250, blank=True,
                             help_text='Etapa do processo, receita ou máquina a que o item pertence (agrupa itens na tela).')
    descricao = models.CharField('O que verificar', max_length=300)
    especificacao = models.TextField('Especificação / tolerância', blank=True)
    metodo = models.CharField('Método de verificação', max_length=300, blank=True)
    plano_reacao = models.TextField('Plano de reação', blank=True)
    responsavel = models.CharField('Responsável', max_length=60, blank=True)
    frequencia = models.ForeignKey(Frequencia, null=True, blank=True, on_delete=models.SET_NULL, related_name='campos')
    frequencia_detalhe = models.CharField('Detalhe da frequência', max_length=400, blank=True,
                                          help_text='Texto original da frequência quando ela é mais específica que o cadastro (ex.: "A cada troca de lâmina").')
    tipo = models.CharField(max_length=10, choices=TIPOS, default=LISTA)
    lista = models.ForeignKey(ListaOpcoes, null=True, blank=True, on_delete=models.PROTECT, related_name='campos')
    minimo = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    maximo = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    unidade = models.CharField(max_length=20, blank=True)
    critico = models.BooleanField('Crítico (nível 3)', default=False)
    ordem = models.PositiveSmallIntegerField('Nº no bloco', default=0, help_text='Nº do item dentro do bloco (1, 2, 3…): identifica e ordena. Alterar reposiciona os demais.')
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ('ordem', 'id')

    def __str__(self):
        return f'{self.item} {self.descricao}'.strip()

    def avaliar(self, valor):
        """Conformidade do valor lançado: True/False, ou None quando não há critério (texto livre / sem limites)."""
        valor = (valor or '').strip()
        if not valor:
            return None
        if self.tipo == self.LISTA and self.lista_id:
            op = self.lista.opcoes.filter(valor=valor).first()
            return op.conforme if op else None
        if self.tipo == self.NUMERO and (self.minimo is not None or self.maximo is not None):
            try:
                n = Decimal(valor.replace(',', '.'))
            except InvalidOperation:
                return None
            if self.minimo is not None and n < self.minimo:
                return False
            if self.maximo is not None and n > self.maximo:
                return False
            return True
        return None


class AjusteCampo(models.Model):
    """Histórico dos ajustes automáticos/assistidos em itens (tipo, texto livre, limites), com o estado de antes e depois, para desfazer."""
    ORIGENS = [('tipo', 'Tipo ajustado pelos registros'), ('texto', 'Marcado como texto livre'), ('limites', 'Limites mínimo e máximo')]

    formulario = models.ForeignKey('Formulario', on_delete=models.CASCADE, related_name='ajustes')
    campo = models.ForeignKey(Campo, on_delete=models.CASCADE, related_name='ajustes')
    origem = models.CharField(max_length=10, choices=ORIGENS)
    lote = models.CharField(max_length=32, db_index=True, help_text='Identifica os itens alterados na mesma ação.')
    antes = models.JSONField()
    depois = models.JSONField()
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    desfeito_em = models.DateTimeField(null=True, blank=True)
    desfeito_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ('-criado_em', '-id')

    @property
    def desfeito(self):
        return self.desfeito_em is not None


class AjusteVinculo(models.Model):
    """Histórico dos vínculos de valores a opções (ou criação de opção), com o estado anterior dos lançamentos alterados, para desfazer."""
    VINCULO, OPCAO = 'vinculo', 'opcao'
    ACOES = [(VINCULO, 'Valor vinculado a uma opção'), (OPCAO, 'Valor criado como opção')]

    formulario = models.ForeignKey('Formulario', null=True, blank=True, on_delete=models.SET_NULL, related_name='ajustes_vinculo')
    lista = models.ForeignKey(ListaOpcoes, on_delete=models.CASCADE, related_name='ajustes_vinculo')
    valor = models.CharField(max_length=255, help_text='Texto original lançado.')
    acao = models.CharField(max_length=10, choices=ACOES)
    opcao = models.ForeignKey(OpcaoLista, null=True, on_delete=models.SET_NULL, related_name='+')
    opcao_criada = models.BooleanField(default=False, help_text='A ação criou a opção (e ela pode ser removida ao desfazer).')
    alias_anterior = models.ForeignKey(OpcaoLista, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                       help_text='Opção a que o valor estava vinculado antes (se havia).')
    respostas = models.JSONField(help_text="Lançamentos alterados por conformidade anterior: {'null': faixas, 'true': faixas, 'false': faixas}.")
    total = models.PositiveIntegerField(default=0)
    lote = models.CharField(max_length=32, db_index=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    desfeito_em = models.DateTimeField(null=True, blank=True)
    desfeito_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ('-criado_em', '-id')

    @property
    def desfeito(self):
        return self.desfeito_em is not None


class TemplatePagina(models.Model):
    """Template de página (.xlsx com variáveis {{TAG}}) usado para extrair o PCP preenchido no layout do usuário.
    O arquivo fica no banco (Base64), como nos templates de Treinamentos, para funcionar em nuvem/serverless."""
    formulario = models.ForeignKey('Formulario', on_delete=models.CASCADE, related_name='templates')
    nome = models.CharField(max_length=150)
    descricao = models.TextField(blank=True)
    pagina_nome = models.CharField('Página', max_length=120, blank=True,
                                   help_text='Em branco: o template serve para qualquer página do formulário.')
    nome_arquivo_original = models.CharField(max_length=255, blank=True)
    arquivo_base64 = ArquivoBase64Field(blank=True, default='')
    analise = models.JSONField(default=dict, blank=True, help_text='Tags reconhecidas/desconhecidas, modo e avisos detectados no upload.')
    ativo = models.BooleanField(default=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('formulario__codigo', 'nome')
        verbose_name = 'template de página'
        verbose_name_plural = 'templates de página'

    def __str__(self):
        return f'{self.formulario.codigo} - {self.nome}'

    def serve_para(self, pagina):
        return self.ativo and (not self.pagina_nome or self.pagina_nome == pagina.nome)


class Verificacao(models.Model):
    """Preenchimento de uma página numa data e turno."""
    NORMAL, MANUTENCAO, PARADA = '', 'manutencao', 'parada'
    STATUS_MAQUINA = [(NORMAL, 'Em operação'), (MANUTENCAO, 'Em Manutenção'), (PARADA, 'Parada')]

    pagina = models.ForeignKey(Pagina, on_delete=models.PROTECT, related_name='verificacoes')
    data = models.DateField()
    turno = models.ForeignKey(Turno, on_delete=models.PROTECT, related_name='verificacoes')
    status = models.CharField('Situação da máquina', max_length=12, choices=STATUS_MAQUINA, blank=True, default=NORMAL,
                              help_text='Em manutenção ou parada, os itens do turno deixam de ser obrigatórios.')
    motivo = models.CharField(max_length=200, blank=True)
    responsavel = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-data', 'turno__ordem')
        unique_together = ('pagina', 'data', 'turno')

    def __str__(self):
        return f'{self.pagina} - {self.data:%d/%m/%Y} {self.turno.sigla}'


class Resposta(models.Model):
    verificacao = models.ForeignKey(Verificacao, on_delete=models.CASCADE, related_name='respostas')
    campo = models.ForeignKey(Campo, on_delete=models.PROTECT, related_name='respostas')
    valor = models.CharField(max_length=255, blank=True)
    conforme = models.BooleanField(null=True, blank=True)

    class Meta:
        unique_together = ('verificacao', 'campo')


class Ocorrencia(models.Model):
    """Registro feito durante uma verificação: simples observação ou registro que requer tratativa."""
    OBSERVACAO, TRATATIVA = 'observacao', 'tratativa'
    TIPOS = [(OBSERVACAO, 'Observação'), (TRATATIVA, 'Registro que requer tratativa')]
    ABERTA, TRATADA = 'aberta', 'tratada'

    verificacao = models.ForeignKey(Verificacao, on_delete=models.CASCADE, related_name='ocorrencias')
    campo = models.ForeignKey(Campo, null=True, blank=True, on_delete=models.SET_NULL, related_name='ocorrencias')
    tipo = models.CharField(max_length=10, choices=TIPOS, default=OBSERVACAO)
    descricao = models.TextField()
    status = models.CharField(max_length=10, default=ABERTA)
    tratativa = models.TextField(blank=True)
    tratada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    tratada_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-criado_em',)

    @property
    def pendente(self):
        return self.tipo == self.TRATATIVA and self.status == self.ABERTA
