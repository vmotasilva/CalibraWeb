from django.urls import path
from . import views
from .views import categorias, unidades
from qms import views as qms_views
from shared.views import metrologia_hub_view

app_name = 'metrologia'

urlpatterns = [
    path('hub/', metrologia_hub_view, name='hub'),
    # Metrologia URLs
    # path('', views.modulo_metrologia_view, name='dashboard'),

    # ==============================================================================
    # GERENCIAMENTO DE INSTRUMENTOS
    # ==============================================================================
    path('instrumentos/novo/', qms_views.novo_instrumento_view, name='novo_instrumento'),

    # ==============================================================================
    # GERENCIAMENTO DE UNIDADES DE MEDIDA
    # ==============================================================================
    path('unidades/', unidades.unidades_list_view, name='unidades_list'),
    path('unidades/nova/', unidades.unidade_create_view, name='unidade_create'),
    path('unidades/<int:unidade_id>/', unidades.unidade_detail_view, name='unidade_detail'),
    path('unidades/<int:unidade_id>/editar/', unidades.unidade_update_view, name='unidade_update'),
    path('unidades/<int:unidade_id>/deletar/', unidades.unidade_delete_view, name='unidade_delete'),

    # ==============================================================================
    # GERENCIAMENTO DE CATEGORIAS
    # ==============================================================================
    path('categorias/', categorias.categorias_list_view, name='categorias_list'),
    path('categorias/nova/', categorias.categoria_create_view, name='categoria_create'),
    path('categorias/<int:categoria_id>/', categorias.categoria_detail_view, name='categoria_detail'),
    path('categorias/<int:categoria_id>/editar/', categorias.categoria_update_view, name='categoria_update'),
    path('categorias/<int:categoria_id>/deletar/', categorias.categoria_delete_view, name='categoria_delete'),
    path('categorias/<int:categoria_id>/link-pasta-certificados/', categorias.categoria_link_pasta_view, name='categoria_link_pasta'),
    path('categorias/<int:categoria_id>/atualizar-sigla-em-massa/', categorias.categoria_bulk_update_sigla_view, name='categoria_bulk_update_sigla'),
    path('categorias/<int:categoria_id>/atualizar-tratativa-em-massa/', categorias.categoria_bulk_update_tratativa_view, name='categoria_bulk_update_tratativa'),
    path('categorias/<int:categoria_id>/atualizar-local-em-massa/', categorias.categoria_bulk_update_local_view, name='categoria_bulk_update_local'),
    path('categorias/<int:categoria_id>/atualizar-frequencia-em-massa/', categorias.categoria_bulk_update_frequencia_view, name='categoria_bulk_update_frequencia'),
    path('categorias/<int:categoria_id>/atualizar-acao-em-massa/', categorias.categoria_bulk_update_acao_view, name='categoria_bulk_update_acao'),
    path('api/categorias/', categorias.categorias_api_view, name='categorias_api'),
    
    # Faixas padrão de categorias
    path('categorias/<int:categoria_id>/faixa/nova/', categorias.faixa_categoria_create_view, name='faixa_categoria_create'),
    path('categorias/<int:categoria_id>/faixa/adicionar-instrumento/', categorias.faixa_categoria_add_to_instrument_view, name='faixa_categoria_add_to_instrument'),
    path('categorias/<int:categoria_id>/faixa-instrumento/<int:faixa_id>/remover/', categorias.faixa_instrumento_delete_view, name='faixa_instrumento_delete'),
    path('categorias/<int:categoria_id>/faixa-instrumento/<int:faixa_id>/substituir/', categorias.faixa_instrumento_replace_view, name='faixa_instrumento_replace'),
    path('categorias/<int:categoria_id>/faixa-instrumento/remover-em-massa/', categorias.faixa_instrumento_bulk_delete_view, name='faixa_instrumento_bulk_delete'),
    path('categorias/<int:categoria_id>/faixa-instrumento/substituir-em-massa/', categorias.faixa_instrumento_bulk_replace_view, name='faixa_instrumento_bulk_replace'),
    path('categorias/<int:categoria_id>/instrumento/alterar-categoria-em-massa/', categorias.instrumento_bulk_change_category_view, name='instrumento_bulk_change_category'),
    path('faixa/<int:faixa_id>/editar/', categorias.faixa_categoria_update_view, name='faixa_categoria_update'),
    path('faixa/<int:faixa_id>/deletar/', categorias.faixa_categoria_delete_view, name='faixa_categoria_delete'),
    path('api/categorias/<int:categoria_id>/faixas/', categorias.faixas_categoria_api_view, name='faixas_categoria_api'),

    # ==============================================================================
    # NOVO FLUXO DE COTAÇÕES - ETAPAS 1-4
    # ==============================================================================
    
    # ETAPA 1: SOLICITAÇÃO DE COTAÇÃO
    path('solicitacoes/', views.solicitacao_list, name='solicitacao_list'),
    path('solicitacoes/nova/', views.solicitacao_create, name='solicitacao_create'),
    path('solicitacoes/reparo/nova/', views.solicitacao_reparo_create, name='solicitacao_reparo_create'),
    path('solicitacoes/<int:pk>/', views.solicitacao_detail, name='solicitacao_detail'),
    path('solicitacoes/<int:pk>/itens/', views.solicitacao_itens, name='solicitacao_itens'),
    path('solicitacoes/<int:pk>/editar/', views.solicitacao_update, name='solicitacao_update'),
    path('solicitacoes/<int:pk>/deletar/', views.solicitacao_delete, name='solicitacao_delete'),
    path('itens-solicitacao/<int:pk>/editar/', views.item_solicitacao_edit, name='item_solicitacao_edit'),
    path('itens-solicitacao/<int:pk>/deletar/', views.item_solicitacao_delete, name='item_solicitacao_delete'),
    path('itens-solicitacao/<int:pk>/trocar-instrumento/', views.item_solicitacao_trocar_instrumento, name='item_solicitacao_trocar_instrumento'),
    path('solicitacoes/<int:pk>/concluir/', views.solicitacao_marcar_concluida, name='solicitacao_concluir'),
    path('solicitacoes/<int:pk>/cancelar/', views.solicitacao_marcar_cancelada, name='solicitacao_cancelar'),
    path('solicitacoes/<int:pk>/compras/', views.solicitacao_compras, name='solicitacao_compras'),
    path('solicitacoes/<int:pk>/compras/links/', views.solicitacao_compras_link, name='solicitacao_compras_link'),
    path('solicitacoes/<int:pk>/comentar/', views.solicitacao_comentar, name='solicitacao_comentar'),
    path('solicitacoes/<int:pk>/reativar/', views.solicitacao_reativar, name='solicitacao_reativar'),
    path('solicitacoes/<int:pk>/reabrir/', views.solicitacao_reabrir, name='solicitacao_reabrir'),
    path('solicitacoes/<int:pk>/mover-etapa/', views.solicitacao_mover_etapa, name='solicitacao_mover_etapa'),

    # ETAPA 2: COTAÇÕES DE FORNECEDORES
    path('solicitacoes/<int:solicitacao_pk>/cotacao-fornecedor/nova/', views.cotacao_fornecedor_create, name='cotacao_fornecedor_create'),
    path('cotacao-fornecedor/<int:pk>/', views.cotacao_fornecedor_detail, name='cotacao_fornecedor_detail'),
    path('cotacao-fornecedor/<int:pk>/editar/', views.cotacao_fornecedor_update, name='cotacao_fornecedor_update'),
    path('solicitacoes/<int:solicitacao_pk>/aprovar-cotacoes/', views.cotacoes_aprovar_conjunto, name='cotacoes_aprovar_conjunto'),
    path('cotacao-fornecedor/<int:pk>/ativacao/', views.cotacao_fornecedor_ativacao, name='cotacao_fornecedor_ativacao'),
    path('cotacao-fornecedor/<int:pk>/servico/agendar/', views.cotacao_servico_agendar, name='cotacao_servico_agendar'),
    path('cotacao-fornecedor/<int:pk>/servico/executar/', views.cotacao_servico_executar, name='cotacao_servico_executar'),
    path('cotacao-fornecedor/<int:pk>/servico/concluir/', views.cotacao_servico_concluir, name='cotacao_servico_concluir'),

    # ETAPA 3: ATENDIMENTOS
    path('solicitacoes/<int:solicitacao_pk>/itens/<int:item_pk>/atendimento/novo/', views.atendimento_create, name='atendimento_create'),
    path('cotacao-fornecedor/<int:cotacao_id>/atendimento/criar/', views.atendimento_create_from_cotacao, name='atendimento_create_from_cotacao'),
    path('atendimentos/<int:pk>/', views.atendimento_detail, name='atendimento_detail'),
    path('atendimentos/<int:pk>/confirmar/', views.atendimento_confirmar, name='atendimento_confirmar'),
    path('api/atendimento/atualizar-dados/', views.atendimento_atualizar_dados, name='atendimento_atualizar_dados'),
    path('pendencias-cotacao/', views.pendencias_cotacao, name='pendencias_cotacao'),
    path('pendencias-cotacao/<int:pk>/tratar/', views.pendencia_tratar, name='pendencia_tratar'),
    path('atendimentos/<int:pk>/desconsiderar/', views.atendimento_desconsiderar, name='atendimento_desconsiderar'),
    path('atendimentos/<int:pk>/certificado-form/', views.atendimento_certificado_form, name='atendimento_certificado_form'),
    path('atendimentos/<int:pk>/editar-certificado/', views.atendimento_editar_certificado, name='atendimento_editar_certificado'),
    path('historicos/padroes-importaveis/', views.padroes_importaveis_view, name='padroes_importaveis'),
    path('historicos/padroes-buscar/', views.padroes_buscar_view, name='padroes_buscar'),
    path('atendimentos/<int:pk>/associar-certificado/', views.atendimento_associar_certificado, name='atendimento_associar_certificado'),
    path('certificados/receber-massa/', views.certificados_receber_massa, name='certificados_receber_massa'),
    path('api/atendimento/atualizar-cotacao/', views.atendimento_atualizar_cotacao, name='atendimento_atualizar_cotacao'),
    
    # NEW: Atualizar dados de atendimento (Calibração, Rastreio, Substituição)
    path('atendimento/<int:pk>/atualizar-data/', views.atendimento_atualizar_data_calibracao, name='atendimento_atualizar_data_calibracao'),
    path('atendimento/<int:pk>/atualizar-chegada/', views.atendimento_atualizar_chegada, name='atendimento_atualizar_chegada'),
    path('atendimento/<int:pk>/atualizar-rastreio/', views.atendimento_atualizar_rastreio, name='atendimento_atualizar_rastreio'),
    path('atendimento/<int:atendimento_id>/registrar-historico/', views.atendimento_registrar_historico, name='atendimento_registrar_historico'),
    path('atendimento/<int:atendimento_id>/iniciar-substituicao/', views.atendimento_iniciar_substituicao, name='atendimento_iniciar_substituicao'),
    path('registrar-historico-massa/', views.registrar_historico_massa, name='registrar_historico_massa'),
    path('registrar-ocorrencia/', views.registrar_ocorrencia, name='registrar_ocorrencia'),
    path('atribuir-responsavel-ocorrencia/<int:ocorrencia_id>/', views.atribuir_responsavel_ocorrencia, name='atribuir_responsavel_ocorrencia'),
    path('mensagem-ocorrencia/<int:ocorrencia_id>/', views.adicionar_mensagem_ocorrencia, name='adicionar_mensagem_ocorrencia'),
    path('encerrar-ocorrencia/<int:ocorrencia_id>/', views.encerrar_ocorrencia, name='encerrar_ocorrencia'),
    path('reabrir-ocorrencia/<int:ocorrencia_id>/', views.reabrir_ocorrencia, name='reabrir_ocorrencia'),
    path('editar-ocorrencia/<int:ocorrencia_id>/', views.editar_ocorrencia, name='editar_ocorrencia'),
    path('deletar-ocorrencia/<int:ocorrencia_id>/', views.deletar_ocorrencia, name='deletar_ocorrencia'),
    path('relatorio-ocorrencias/', views.relatorio_ocorrencias_view, name='relatorio_ocorrencias'),

    # API ENDPOINTS
    path('api/dashboard-overview/', views.api_dashboard_overview, name='api_dashboard_overview'),
    path('api/instrumentos-vencendo/', views.api_instrumentos_vencendo, name='api_instrumentos_vencendo'),
    path('api/atualizar-todas-datas/', qms_views.atualizar_todas_datas_calibracao_view, name='atualizar_todas_datas_calibracao'),
    path('export/etiquetas/', views.export_etiquetas_view, name='export_etiquetas'),
    path('export/etiquetas-excel/', views.export_etiquetas_excel_view, name='export_etiquetas_excel'),

    # TEMPLATES DE ETIQUETAS
    path('templates-etiquetas/', views.templates_etiquetas_list_view, name='templates_etiquetas_list'),
    path('templates-etiquetas/upload/', views.template_etiqueta_upload_view, name='template_etiqueta_upload'),
    path('templates-etiquetas/<int:template_id>/download/', views.template_etiqueta_download_view, name='template_etiqueta_download'),
    path('templates-etiquetas/<int:template_id>/toggle/', views.template_etiqueta_toggle_view, name='template_etiqueta_toggle'),
    path('templates-etiquetas/<int:template_id>/delete/', views.template_etiqueta_delete_view, name='template_etiqueta_delete'),

    # TEMPLATES DA PLANILHA DE CONTROLE (FOR.139) — uma aba por categoria de equipamento
    path('templates-planilha/', views.templates_planilha_list_view, name='templates_planilha_list'),
    path('pendencias-preenchimento/', views.pendencias_preenchimento_view, name='pendencias_preenchimento'),
    path('pendencias-preenchimento/historico/<int:historico_id>/detalhe/', views.historico_detalhe_popup_view, name='historico_detalhe_popup'),
    path('pendencias-preenchimento/importar/', views.pendencias_preenchimento_importar_view, name='pendencias_preenchimento_importar'),
    path('templates-planilha/upload/', views.template_planilha_upload_view, name='template_planilha_upload'),
    path('templates-planilha/importar-aplicacao-documento/', views.importar_aplicacao_documento_view, name='importar_aplicacao_documento'),
    path('templates-planilha/extrair/', views.extrair_planilha_controle_view, name='extrair_planilha_controle'),
    path('templates-planilha/<int:template_id>/download/', views.template_planilha_download_view, name='template_planilha_download'),
    path('templates-planilha/<int:template_id>/mapeamento/', views.template_planilha_mapeamento_view, name='template_planilha_mapeamento'),
    path('templates-planilha/<int:template_id>/toggle/', views.template_planilha_toggle_view, name='template_planilha_toggle'),
    path('templates-planilha/<int:template_id>/delete/', views.template_planilha_delete_view, name='template_planilha_delete'),
]