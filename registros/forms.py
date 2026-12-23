from django import forms

from registros import numeracao
from registros.models import RegistroQualidade as R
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
    codigo = forms.CharField(label="Código e revisão", max_length=50, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "FOR.164.R0"}))
    arquivo = forms.FileField(label="Arquivo (.xlsx)", widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".xlsx"}))
    corrigir_faixas = forms.BooleanField(
        label="Estender as fórmulas do Dashboard até o último registro", required=False, initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
