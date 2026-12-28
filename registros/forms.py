from django import forms
from django.db.models import Q

from registros import numeracao
from registros import formularios, outros, plano
from registros.models import FORMULARIOS, ComplementoAcao, DetalheRNC, RegistroQualidade as R
from rh.models import Colaborador


class RegistroForm(forms.ModelForm):
    numero = forms.CharField(
        label="Nº do registro", required=False, max_length=40,
        help_text="Deixe vazio para gerar o próximo número do tipo, unidade e ano.",
    )
    data_abertura = forms.DateField(label="Data de abertura", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    data_prevista = forms.DateField(label="Fechamento programado", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    data_fechamento = forms.DateField(label="Data de fechamento", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    class Meta:
        model = R
        fields = [
            "tipo", "unidade", "numero", "data_abertura", "origem", "descricao", "causa_raiz", "responsaveis",
            "observacao", "link", "data_prevista", "data_fechamento", "situacao",
        ]
        widgets = {
            "origem": forms.TextInput(attrs={"list": "origens"}),
            "descricao": forms.Textarea(attrs={"rows": 3}),
            "causa_raiz": forms.Textarea(attrs={"rows": 3}),
            "observacao": forms.Textarea(attrs={"rows": 2}),
            "responsaveis": forms.SelectMultiple(attrs={"size": 8}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["responsaveis"].queryset = (
            Colaborador.objects.filter(is_active=True).only("pk", "nome_completo", "matricula").order_by("nome_completo")
        )
        self.fields["responsaveis"].label_from_instance = lambda c: c.nome_completo
        for campo in self.fields.values():
            classe = "form-select" if isinstance(campo.widget, forms.Select) else "form-control"
            campo.widget.attrs.setdefault("class", classe)

    def clean_numero(self):
        numero = numeracao.normalizar(self.cleaned_data.get("numero"))
        if numero and R.objects.filter(numero=numero).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe um registro com este número.")
        return numero

    def clean(self):
        dados = super().clean()
        if dados.get("situacao") == R.CONCLUIDO and not dados.get("data_fechamento"):
            self.add_error("data_fechamento", "Informe a data de fechamento do registro concluído.")
        if not dados.get("numero") and dados.get("unidade") and not dados["unidade"].codigo.strip():
            self.add_error("numero", "A unidade não tem sigla cadastrada: informe o número.")
        return dados


class TemplateForm(forms.Form):
    formulario = forms.ChoiceField(label="Formulário", choices=FORMULARIOS, widget=forms.Select(attrs={"class": "form-select"}))
    codigo = forms.CharField(label="Código e revisão", max_length=50, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "FOR.164.R0"}))
    arquivo = forms.FileField(label="Arquivo (.xlsx)", widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".xlsx"}))
    corrigir_faixas = forms.BooleanField(
        label="FOR.164: estender as fórmulas do Dashboard até o último registro", required=False, initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )


def _estilizar(form):
    for campo in form.fields.values():
        classe = "form-select" if isinstance(campo.widget, forms.Select) else "form-control"
        campo.widget.attrs.setdefault("class", classe)


def _area(linhas=2):
    return forms.Textarea(attrs={"rows": linhas})


def _colaboradores():
    return Colaborador.objects.filter(is_active=True).only("pk", "nome_completo", "matricula").order_by("nome_completo")


class TratativaForm(forms.ModelForm):
    """Campos da RNC e as quatro ferramentas da qualidade do FOR.071."""

    LINHAS_PARETO = 15

    causa_raiz = forms.CharField(label="Causa raiz", required=False, widget=_area(3))

    class Meta:
        model = DetalheRNC
        fields = [
            "classificacao", "frequencia", "risco", "requisito", "evidencia", "contencao", "disposicao",
            "eficacia", "evidencia_implementacao", "avaliacao_regulatoria", "eficacia_criterio", "eficacia_data",
            "eficacia_responsavel",
        ]
        widgets = {
            **{c: _area() for c in ("requisito", "evidencia", "contencao", "evidencia_implementacao",
                                    "avaliacao_regulatoria", "eficacia_criterio")},
            "eficacia_data": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        d = self.instance
        self.fields["eficacia_responsavel"].queryset = _colaboradores()
        self.fields["eficacia_responsavel"].label_from_instance = lambda c: c.nome_completo
        self.initial["causa_raiz"] = d.registro.causa_raiz
        if d.registro.tipo == "A3":  # o A3 usa só as ferramentas de causa raiz
            for nome in self._meta.fields:
                del self.fields[nome]
        for chave, titulo in formularios.ISHIKAWA:
            self.fields[f"ish_{chave}"] = forms.CharField(
                label=titulo, required=False, widget=_area(), initial=d.ishikawa.get(chave, ""))
        porques = list(d.porques) + [{}] * 3
        for b in range(3):
            bloco = porques[b]
            itens = list(bloco.get("itens", [])) + [["", ""]] * 5
            if b == 0:
                self.fields["pq0_problema"] = forms.CharField(
                    label="Problema", required=False, initial=bloco.get("problema", ""))
            for i in range(5):
                self.fields[f"pq{b}_p{i}"] = forms.CharField(
                    label=f"{i + 1}º porquê: pergunta", required=False, initial=itens[i][0])
                self.fields[f"pq{b}_r{i}"] = forms.CharField(
                    label="Resposta", required=False, initial=itens[i][1])
            self.fields[f"pq{b}_causa"] = forms.CharField(
                label="Causa raiz identificada", required=False, initial=bloco.get("causa", ""))
        for chave, titulo in (("participantes", "Participantes (um por linha)"), ("problema", "Problema"),
                              ("ideias", "Ideias (uma por linha)")):
            self.fields[f"bs_{chave}"] = forms.CharField(
                label=titulo, required=False, widget=_area(), initial=d.brainstorming.get(chave, ""))
        for i in range(max(self.LINHAS_PARETO, len(d.pareto))):
            causa, total = d.pareto[i] if i < len(d.pareto) else ("", None)
            self.fields[f"par_d{i}"] = forms.CharField(label="Causa", required=False, max_length=200, initial=causa)
            self.fields[f"par_n{i}"] = forms.IntegerField(label="Ocorrências", required=False, min_value=0, initial=total)
        _estilizar(self)

    def linhas_pareto(self):
        return [(self[f"par_d{i}"], self[f"par_n{i}"]) for i in range(sum(n.startswith("par_d") for n in self.fields))]

    def clean(self):
        dados = super().clean()
        quem = dados.get("eficacia_responsavel")
        if quem and self.instance.registro.pk:
            executou = any(quem in a.responsaveis.all() for a, _ in plano.acoes_do_registro(self.instance.registro))
            if executou:
                self.add_error("eficacia_responsavel", "Quem verifica a eficácia não pode ser responsável por ação do plano.")
        return dados

    def save(self):
        d = super().save(commit=False)
        v = lambda nome: self.cleaned_data.get(nome, "").replace("\r\n", "\n").strip()
        d.ishikawa = {k: v(f"ish_{k}") for k, _ in formularios.ISHIKAWA if v(f"ish_{k}")}
        porques = []
        for b in range(3):
            bloco = {"problema": v("pq0_problema") if b == 0 else "",
                     "itens": [[v(f"pq{b}_p{i}"), v(f"pq{b}_r{i}")] for i in range(5)], "causa": v(f"pq{b}_causa")}
            if bloco["problema"] or bloco["causa"] or any(p or r for p, r in bloco["itens"]):
                porques.append(bloco)
        d.porques = porques
        d.brainstorming = {k: v(f"bs_{k}") for k in ("participantes", "problema", "ideias") if v(f"bs_{k}")}
        d.pareto = [[v(f"par_d{i}"), self.cleaned_data.get(f"par_n{i}") or 0]
                    for i in range(len(self.linhas_pareto())) if v(f"par_d{i}")]
        d.save()
        d.registro.causa_raiz = v("causa_raiz")
        d.registro.save(update_fields=["causa_raiz", "atualizado_em"])
        return d


class AcaoForm(forms.Form):
    numero = forms.IntegerField(label="Nº da ação", min_value=1)
    descricao = forms.CharField(label="Descrição", widget=_area(3))
    problema = forms.CharField(label="Problema", required=False, widget=_area())
    como = forms.CharField(label="Como (MOC)", required=False, widget=_area())
    recursos = forms.CharField(label="Recursos necessários (MOC)", required=False, max_length=300)
    entrada = forms.CharField(label="Input", required=False, max_length=60)
    referencia = forms.CharField(label="Referência no checklist", required=False, max_length=60)
    momento = forms.ChoiceField(label="Situação da mudança", required=False, choices=[("", "---"), *ComplementoAcao.MOMENTOS])
    lab = forms.CharField(label="Lab", required=False, max_length=60)
    kpi = forms.CharField(label="KPI", required=False, max_length=100)
    classificacao = forms.ChoiceField(label="Classificação", required=False, choices=[("", "---"), *ComplementoAcao.CLASSIFICACOES])
    status = forms.ChoiceField(label="Status")
    prioridade = forms.ChoiceField(label="Prioridade", required=False, choices=[("", "---"), ("S", "Sim"), ("N", "Não")])
    responsaveis = forms.ModelMultipleChoiceField(label="Responsáveis", queryset=Colaborador.objects.none(), required=False,
                                                  widget=forms.SelectMultiple(attrs={"size": 6}))
    sem_colaborador = forms.BooleanField(label="O responsável não é um colaborador cadastrado (externo, área)",
                                         required=False)
    quem = forms.CharField(label="Quem (texto do formulário)", required=False, max_length=300,
                           help_text="Deixe vazio para usar os nomes dos responsáveis.")
    prazo_inicial = forms.DateField(label="1º prazo", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    prazo = forms.DateField(label="Prazo atual", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    comentarios = forms.CharField(label="Comentários", required=False, widget=_area())
    eficaz = forms.ChoiceField(label="Ação eficaz?", required=False, choices=[("", "---"), *ComplementoAcao.EFICACIAS])

    def __init__(self, *args, vinculados=(), **kwargs):
        super().__init__(*args, **kwargs)
        rotulos = [*plano.SITUACAO_ROTULO.values(), plano.COMPLETA, plano.CANCELADA]
        self.fields["status"].choices = [(r, r) for r in rotulos]
        # Os ativos e quem já está na ação: um inativo vinculado continua ao salvar.
        self.fields["responsaveis"].queryset = Colaborador.objects.filter(
            Q(is_active=True) | Q(pk__in=[c.pk for c in vinculados])
        ).only("pk", "nome_completo", "matricula", "is_active").order_by("nome_completo")
        self.fields["responsaveis"].label_from_instance = lambda c: c.nome_completo + ("" if c.is_active else " (inativo)")
        _estilizar(self)
        self.fields["sem_colaborador"].widget.attrs["class"] = "form-check-input"

    def clean(self):
        d = super().clean()
        aberta = d.get("status") not in (plano.COMPLETA, plano.CANCELADA)
        if aberta and not d.get("responsaveis"):
            if not d.get("sem_colaborador"):
                self.add_error("responsaveis", "Selecione o colaborador responsável, ou marque que não é um colaborador.")
            elif not d.get("quem"):
                self.add_error("quem", "Informe quem é o responsável.")
        return d


class AtualizacaoForm(forms.Form):
    """Andamento de uma ação, sem abrir o formulário inteiro."""

    status = forms.ChoiceField(label="Status")
    prazo = forms.DateField(label="Prazo atual", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    eficaz = forms.ChoiceField(label="Ação eficaz?", required=False, choices=[("", "---"), *ComplementoAcao.EFICACIAS])
    comentario = forms.CharField(label="Novo comentário", required=False, widget=_area(3),
                                 help_text="É acrescentado aos comentários do plano, com a data e o seu nome.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        rotulos = [*plano.SITUACAO_ROTULO.values(), plano.COMPLETA, plano.CANCELADA]
        self.fields["status"].choices = [(r, r) for r in rotulos]
        _estilizar(self)


class FichaForm(forms.Form):
    """Tela do FOR.137, FOR.135, A3 e MOC: campos do formulário e, no FOR.137 e no MOC, os checklists."""

    def __init__(self, *args, formulario, ficha, checklist=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.ficha, dados = ficha, ficha.dados
        for c in outros.campos_da_ficha(formulario):
            valor = dados.get(c.chave, "")
            if c.tipo == "data":
                campo = forms.DateField(label=c.titulo, required=False, initial=valor,
                                        widget=forms.DateInput(attrs={"type": "date"}))
            elif c.tipo == "marca":
                atuais = [v for v in valor.split(" / ") if v]
                opcoes = [*c.opcoes, *[v for v in atuais if v not in c.opcoes]]
                campo = forms.MultipleChoiceField(
                    label=c.titulo, required=False, initial=atuais, choices=[(o, o.rstrip(":")) for o in opcoes],
                    widget=forms.CheckboxSelectMultiple)
            else:
                campo = forms.CharField(label=c.titulo, required=False, initial=valor,
                                        widget=_area() if c.tipo == "area" else None)
            self.fields[c.chave] = campo
        self._grupos = {}
        for c in outros.campos_da_ficha(formulario):
            self._grupos.setdefault(c.grupo or "Dados", []).append((c.chave, c.tipo))
        respostas = dados.get("checklist", {})
        self.perguntas, abas = [], []
        for aba, itens in checklist:
            linhas = []
            for item in itens:
                i = len(self.perguntas)
                self.perguntas.append(item["chave"])
                atual = respostas.get(item["chave"], {})
                self.fields[f"ck{i}_r"] = forms.ChoiceField(
                    required=False, initial=atual.get("r", ""),
                    choices=[("", "—"), *[(r, rotulo) for r, _, rotulo in outros.RESPOSTAS]])
                self.fields[f"ck{i}_obs"] = forms.CharField(required=False, initial=atual.get("obs", ""))
                self.fields[f"ck{i}_obs"].widget.attrs["placeholder"] = "Observação"
                linhas.append((item, f"ck{i}_r", f"ck{i}_obs"))
            abas.append((aba, linhas))
        for campo in self.fields.values():
            if not isinstance(campo.widget, forms.CheckboxSelectMultiple):
                classe = "form-select" if isinstance(campo.widget, forms.Select) else "form-control"
                campo.widget.attrs.setdefault("class", f"{classe} {classe}-sm")
        self.abas = [(aba, [{**item, "resposta": self[r], "obs": self[o]} for item, r, o in linhas])
                     for aba, linhas in abas]

    def grupos(self):
        """[(título da seção, [{campo, tipo}])], na ordem do formulário."""
        return [(titulo, [{"campo": self[nome], "tipo": tipo} for nome, tipo in itens])
                for titulo, itens in self._grupos.items()]

    def save(self):
        dados = dict(self.ficha.dados)
        for nome, valor in self.cleaned_data.items():
            if nome.startswith("ck") and nome[2:3].isdigit():
                continue
            if isinstance(valor, list):
                valor = " / ".join(valor)
            elif hasattr(valor, "isoformat"):
                valor = valor.isoformat()
            dados[nome] = (valor or "").replace("\r\n", "\n").strip()
        respostas = dict(dados.get("checklist", {}))
        for i, chave in enumerate(self.perguntas):
            item = {"r": self.cleaned_data[f"ck{i}_r"], "obs": self.cleaned_data[f"ck{i}_obs"].strip()}
            if item["r"] or item["obs"]:
                respostas[chave] = item
            else:
                respostas.pop(chave, None)
        if respostas:
            dados["checklist"] = respostas
        else:
            dados.pop("checklist", None)
        self.ficha.dados = {k: v for k, v in dados.items() if v}
        self.ficha.save()
        return self.ficha
