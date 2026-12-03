from django.contrib import admin

from agenda.models import Checklist, ChecklistItem, Evento, EventoConclusao, EventoParticipante, ModeloChecklist, ModeloChecklistItem, SolicitacaoVisao, VisaoCompartilhada


class ParticipanteInline(admin.TabularInline):
    model = EventoParticipante
    extra = 0


@admin.register(Evento)
class EventoAdmin(admin.ModelAdmin):
    list_display = ("titulo", "escopo", "inicio", "recorrencia", "checklist", "criado_por")
    list_filter = ("escopo", "recorrencia", "checklist")
    search_fields = ("titulo", "descricao")
    inlines = [ParticipanteInline]


admin.site.register(EventoConclusao)


class ChecklistItemInline(admin.TabularInline):
    model = ChecklistItem
    extra = 0


@admin.register(Checklist)
class ChecklistAdmin(admin.ModelAdmin):
    list_display = ("titulo", "criado_por", "atualizado_em")
    search_fields = ("titulo",)
    inlines = [ChecklistItemInline]


@admin.register(VisaoCompartilhada)
class VisaoCompartilhadaAdmin(admin.ModelAdmin):
    list_display = ("dono", "usuario", "criado_em")
    search_fields = ("dono__username", "usuario__username")


@admin.register(SolicitacaoVisao)
class SolicitacaoVisaoAdmin(admin.ModelAdmin):
    list_display = ("solicitante", "dono", "status", "criado_em")
    list_filter = ("status",)


class ModeloChecklistItemInline(admin.TabularInline):
    model = ModeloChecklistItem
    extra = 1


@admin.register(ModeloChecklist)
class ModeloChecklistAdmin(admin.ModelAdmin):
    list_display = ("titulo", "ativo", "ordem")
    list_editable = ("ativo", "ordem")
    inlines = [ModeloChecklistItemInline]
