from django.urls import path
from . import views
from .telao import editor as telao_editor
from .telao import views as telao_views

urlpatterns = [
    # Account / Password APIs
    path('api/account/change-password/', views.api_change_password, name='api_change_password'),
    path('api/account/reset-password-totp/', views.api_reset_password_totp, name='api_reset_password_totp'),

    # Import Jobs
    path('imports/jobs/', views.import_jobs_view, name='import_jobs'),
    path('imports/jobs/json/', views.import_jobs_json_view, name='import_jobs_json'),
    
    # Access Control (temporariamente comentado - será re-ativado após rebuild do Docker)
    # path('acesso-negado/<str:module>/', views.access_denied_view, name='access_denied'),
    # path('acesso-negado/', views.access_denied_view, name='access_denied'),
    
    # Shared URLs
    path('hub/', views.hub_view, name='hub'),
    path('hub/<slug:module_slug>/', views.module_hub_view, name='module_hub'),
    path('inbox/', views.inbox_view, name='inbox'),
    path('ocorrencias/', views.ocorrencias_central_view, name='ocorrencias_central'),
    path('ocorrencias/acao/', views.ocorrencias_acao_view, name='ocorrencias_acao'),
    path('ocorrencias/unificar/', views.ocorrencias_unificar_view, name='ocorrencias_unificar'),
    path('ocorrencias/separar/', views.ocorrencias_separar_view, name='ocorrencias_separar'),
    path('ocorrencias/api/usuarios/', views.api_usuarios_view, name='ocorrencias_api_usuarios'),
    path('ocorrencias/api/plano/acao/', views.api_plano_acao_view, name='ocorrencias_api_plano_acao'),
    path('ocorrencias/api/plano/<str:origem>/<int:pk>/', views.api_plano_view, name='ocorrencias_api_plano'),
    path('telao/', telao_views.telao_view, name='telao'),
    path('telao/api/', telao_views.telao_api, name='telao_api'),
    path('telao/modelos/', telao_views.modelos_lista, name='telao_modelos'),
    path('telao/modelos/novo/', telao_views.modelo_form, name='telao_modelo_novo'),
    path('telao/modelos/<int:pk>/', telao_views.modelo_form, name='telao_modelo_editar'),
    path('telao/modelos/<int:pk>/excluir/', telao_views.modelo_excluir, name='telao_modelo_excluir'),
    path('telao/modelos/<int:pk>/favoritar/', telao_views.modelo_favoritar, name='telao_modelo_favoritar'),
    path('telao/editor/novo/', telao_editor.editor, name='telao_editor_novo'),
    path('telao/editor/<int:pk>/', telao_editor.editor, name='telao_editor'),
    path('telao/editor/salvar/', telao_editor.editor_salvar, name='telao_editor_salvar'),
    path('telao/editor/previa/', telao_editor.editor_previa, name='telao_editor_previa'),
    path('telao/editor/instancias/', telao_editor.editor_instancias, name='telao_editor_instancias'),
    path('telao/editor/personalizar/', telao_editor.editor_personalizar, name='telao_editor_personalizar'),
    path('changelog/', views.changelog_view, name='changelog'),
    # path('', views.dashboard_view, name='dashboard'),
    # path('health/', views.health_check, name='health_check'),
    path('api/hub/search/', views.api_hub_search, name='api_hub_search'),
    path('api/cron/run-tasks/', views.run_cron_tasks, name='run_cron_tasks'),
]

