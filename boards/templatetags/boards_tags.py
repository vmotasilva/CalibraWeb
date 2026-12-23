from django import template

register = template.Library()

@register.filter
def filter_concluido(queryset):
    """Filtra os itens de checklist que estão concluídos"""
    # Queryset já carregado (prefetch_related): filtra em memória, sem nova consulta por cartão
    if hasattr(queryset, 'filter') and getattr(queryset, '_result_cache', None) is None:
        return queryset.filter(concluido=True)
    return [item for item in queryset if getattr(item, 'concluido', False)]

@register.filter
def percent(value, total):
    """Calcula a porcentagem concluída de subtarefas"""
    try:
        val = int(value)
        tot = int(total)
        if tot > 0:
            return int((val / tot) * 100)
    except (ValueError, TypeError, ZeroDivisionError):
        pass
    return 0
