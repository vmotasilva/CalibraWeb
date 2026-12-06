# -*- coding: utf-8 -*-
"""
Pendências de preenchimento da planilha FOR.139: campos que a planilha controla e que o
Calibra ainda não tem, listados por tipo para serem preenchidos (um por um, na tela).

Tipos (chave -> o que falta):
  aplicacao, documento_referencia   instrumento
  nominal, tolerancia               faixa de medição
  link_certificado, criterio_resultado   calibração
  erro, incerteza                   resultado de faixa (ou a calibração, quando não há faixas)
"""

from decimal import Decimal, InvalidOperation

from django.db.models import OuterRef, Q, Subquery

from metrologia.models import FaixaMedicao, HistoricoCalibracao, Instrumento, ResultadoFaixaCalibracao

# chave -> (rótulo, nível, tipo de campo)
TIPOS = {
    'aplicacao': ('Aplicação (texto)', 'instrumento', 'texto'),
    'documento_referencia': ("Documento de referência (PCP's controlados no Qualiex)", 'instrumento', 'texto'),
    'nominal': ('Nominal', 'faixa', 'numero'),
    'tolerancia': ('Tolerância (+/-)', 'faixa', 'numero'),
    'link_certificado': ('Link do certificado (Drive)', 'calibracao', 'url'),
    'erro': ('Erro (absoluto) do certificado', 'resultado', 'numero'),
    'incerteza': ('Incerteza (absoluta) do certificado', 'resultado', 'numero'),
    'criterio_resultado': ('Resultado escolhido para análise do certificado', 'calibracao', 'escolha'),
}


class ErroPreenchimento(ValueError):
    pass


def _instrumentos(incluir_inativos):
    qs = Instrumento.objects.all()
    return qs if incluir_inativos else qs.filter(ativo=True)


def _calibracoes(incluir_inativos, so_ultima):
    qs = HistoricoCalibracao.objects.filter(instrumento__in=_instrumentos(incluir_inativos))
    if so_ultima:
        ultima = (HistoricoCalibracao.objects.filter(instrumento=OuterRef('instrumento'))
                  .order_by('-data_calibracao').values('data_calibracao')[:1])
        qs = qs.filter(data_calibracao=Subquery(ultima))
    return qs.select_related('instrumento')


def queryset(tipo, incluir_inativos=False, so_ultima=True):
    """Registros com o campo vazio, mais recentes primeiro nas calibrações."""
    if tipo not in TIPOS:
        raise ErroPreenchimento('Campo desconhecido.')
    if tipo in ('aplicacao', 'documento_referencia'):
        campo = 'aplicacao' if tipo == 'aplicacao' else 'documento_referencia'
        return _instrumentos(incluir_inativos).filter(
            Q(**{f'{campo}__isnull': True}) | Q(**{campo: ''})).order_by('tag')
    if tipo in ('nominal', 'tolerancia'):
        campo = 'nominal' if tipo == 'nominal' else 'tolerancia_mais_menos'
        return (FaixaMedicao.objects.filter(instrumento__in=_instrumentos(incluir_inativos),
                                            **{f'{campo}__isnull': True})
                .select_related('instrumento', 'unidade').order_by('instrumento__tag', 'valor_minimo'))
    cal = _calibracoes(incluir_inativos, so_ultima)
    if tipo == 'link_certificado':
        return cal.filter(Q(link_certificado__isnull=True) | Q(link_certificado='')).order_by(
            'instrumento__tag', '-data_calibracao')
    if tipo == 'criterio_resultado':
        return cal.filter(criterio_resultado='').order_by('instrumento__tag', '-data_calibracao')
    campo = 'erro' if tipo == 'erro' else 'incerteza'
    return (ResultadoFaixaCalibracao.objects
            .filter(historico__in=cal, **{f'{campo}__isnull': True})
            .select_related('historico__instrumento', 'faixa__unidade')
            .order_by('historico__instrumento__tag', '-historico__data_calibracao', 'valor_minimo'))


def contagens(incluir_inativos=False, so_ultima=True):
    return {t: queryset(t, incluir_inativos, so_ultima).count() for t in TIPOS}


def descrever(tipo, obj):
    """(código, descrição, valor atual) para exibir a linha."""
    nivel = TIPOS[tipo][1]
    if nivel == 'instrumento':
        return obj.tag, obj.descricao, ''
    if nivel == 'faixa':
        return (obj.instrumento.tag, f'Faixa {obj.valor_minimo.normalize():f} a {obj.valor_maximo.normalize():f} '
                f'{obj.unidade.nome}', '')
    if nivel == 'calibracao':
        return (obj.instrumento.tag,
                f'Certificado {obj.numero_certificado} — {obj.data_calibracao:%d/%m/%Y}', '')
    h = obj.historico
    return (h.instrumento.tag, f'Cert. {h.numero_certificado} ({h.data_calibracao:%d/%m/%Y}) — faixa '
            f'{obj.valor_minimo.normalize():f} a {obj.valor_maximo.normalize():f}', '')


def _decimal(txt):
    try:
        return Decimal(txt.strip().replace(',', '.'))
    except (InvalidOperation, AttributeError):
        raise ErroPreenchimento(f"'{txt}' não é um número válido.")


def salvar(tipo, pk, valor):
    """Grava um valor. Vazio = ignora (devolve False). Lança ErroPreenchimento se inválido."""
    valor = (valor or '').strip()
    if not valor:
        return False
    nivel = TIPOS[tipo][1]
    if nivel == 'instrumento':
        obj = Instrumento.objects.get(pk=pk)
        if tipo == 'documento_referencia':
            limite = Instrumento._meta.get_field('documento_referencia').max_length
            if len(valor) > limite:
                raise ErroPreenchimento(f'{obj.tag}: documento passa de {limite} caracteres.')
        setattr(obj, tipo, valor)
        obj.save(update_fields=[tipo])
    elif nivel == 'faixa':
        obj = FaixaMedicao.objects.get(pk=pk)
        campo = 'nominal' if tipo == 'nominal' else 'tolerancia_mais_menos'
        setattr(obj, campo, _decimal(valor))
        obj.save(update_fields=[campo])
    elif nivel == 'calibracao':
        obj = HistoricoCalibracao.objects.get(pk=pk)
        if tipo == 'link_certificado':
            if not valor.lower().startswith(('http://', 'https://')) or len(valor) > 500:
                raise ErroPreenchimento('O link deve começar com http:// ou https://.')
            obj.link_certificado = valor
        else:
            validos = {c for c, _ in HistoricoCalibracao.CRITERIO_RESULTADO_CHOICES}
            if valor not in validos:
                raise ErroPreenchimento('Escolha uma das opções.')
            obj.criterio_resultado = valor
        obj.save(update_fields=[tipo])
    else:
        obj = ResultadoFaixaCalibracao.objects.get(pk=pk)
        setattr(obj, tipo, _decimal(valor))
        obj.save()  # recalcula EME e resultado da faixa
    return True
