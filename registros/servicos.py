from django.db import IntegrityError, transaction

from registros import numeracao
from registros.models import RegistroQualidade as R


def proximo_numero(tipo, unidade, ano):
    prefixo, sigla = numeracao.PREFIXO_DO_TIPO[tipo], unidade.codigo.strip().upper()
    maior = 0
    for numero in R.objects.filter(numero__startswith=f"{prefixo}-{sigla}-", numero__endswith=f"/{ano}").values_list("numero", flat=True):
        partes = numeracao.interpretar(numero)
        if partes:
            maior = max(maior, partes[2])
    return numeracao.formatar(prefixo, sigla, maior + 1, ano)


def salvar_registro(form, user):
    """Grava o registro do formulário, gerando o número quando vier vazio."""
    reg = form.save(commit=False)
    if reg.pk is None:
        reg.criado_por = user
    gerar = not form.cleaned_data["numero"]
    for tentativa in range(5):
        if gerar:
            reg.numero = proximo_numero(reg.tipo, reg.unidade, reg.data_abertura.year)
        try:
            with transaction.atomic():
                reg.save()
            break
        except IntegrityError:
            if not gerar or tentativa == 4:
                raise
    form.save_m2m()
    if "responsaveis" in form.changed_data:
        reg.responsaveis_texto = " / ".join(sorted(c.nome_completo for c in reg.responsaveis.all()))[:300]
        reg.save(update_fields=["responsaveis_texto", "atualizado_em"])
    return reg
