from django.urls import path
from rh.views.views import (
    detalhe_colaborador_view,
    criar_colaborador_view,
    gestao_ferias_view,
    atualizar_status_ferias_view,
    importar_ferias_view,
    criar_ferias_view,
    editar_ferias_view,
    excluir_ferias_view,
    grid_ferias_view,
    projecao_mensal_ferias_view,
    api_ferias_detail,
    api_configuracao_ferias,
    criar_vencimento_ferias_view,
    excluir_vencimento_ferias_view,
    api_colaboradores,
    api_colaboradores_filtrados,
    api_upload_foto_colaborador,
    api_foto_colaborador,
    api_delete_colaborador,
    api_delete_colaboradores_multiple,
    api_setores,
    api_cargos,
    api_grupos,
    api_lideres,
    api_supervisores,
    exportar_ferias_view,
    listar_usuarios_view,
    criar_usuario_view,
    detalhe_usuario_view,
    api_atualizar_permissao,
    api_atualizar_permissoes_lote,
    api_toggle_staff,
    api_toggle_superuser,
    api_toggle_user_active,
    api_reset_password,
    api_vincular_colaborador,
    api_colaboradores_sem_vinculo,
    api_criar_usuario,
    api_listar_usuarios_permissoes,
    api_copiar_permissoes,
    atualizar_liderancas_em_massa,
    planejamento_hora_extra_list_view,
    planejamento_hora_extra_create_view,
    planejamento_hora_extra_update_view,
    planejamento_hora_extra_delete_view,
    motivo_planejamento_list_view,
    motivo_planejamento_create_view,
    motivo_planejamento_update_view,
    motivo_planejamento_delete_view,
    api_create_motivo,
    api_totp_gerar,
    api_totp_confirmar,
    api_totp_remover,
    api_totp_toggle_isencao,
)
from rh.views_ponto import (
    demandas_falhas_ponto_view,
    tratativa_falhas_ponto_view,
    importar_falhas_ponto_view,
    api_confirmar_depara,
    api_tratar_jornada,
    api_alternar_status_demanda,
    api_excluir_demanda,
)

from rh.views.estrutura_equipes import (
    estrutura_equipes_view,
    api_estrutura_equipes_dados,
    api_estrutura_equipes_membros,
    api_estrutura_equipes_salvar,
    api_estrutura_equipes_excluir,
    api_estrutura_equipes_setor_criar,
    api_estrutura_equipes_setor_excluir,
    api_estrutura_equipes_alocacoes_criar,
    api_estrutura_equipes_alocacoes_atualizar,
    api_estrutura_equipes_alocacoes_excluir,
)

from rh.views.estrutura_equipes_exportar import exportar_estrutura_equipes
from rh.views.estrutura_equipes_importar import (
    estrutura_equipes_importar_view,
    api_estrutura_equipes_importar_previa,
    api_estrutura_equipes_importar_confirmar,
)

from shared.views import rh_hub_view

app_name = 'rh'


urlpatterns = [
    path('hub/', rh_hub_view, name='hub'),
    # Detalhe do colaborador
    path('colaborador/<int:colab_id>/', detalhe_colaborador_view, name='detalhe_colaborador'),
    path('colaborador/criar/', criar_colaborador_view, name='criar_colaborador'),
    
    # Dashboard e gestão
    path('gestao-ferias/', gestao_ferias_view, name='gestao_ferias'),
    path('gestao-ferias/grid/', grid_ferias_view, name='grid_ferias'),
    path('gestao-ferias/projecao-mensal/', projecao_mensal_ferias_view, name='projecao_mensal_ferias'),
    path('api/ferias/<int:ferias_id>/', api_ferias_detail, name='api_ferias_detail'),
    path('api/ferias/configuracao/', api_configuracao_ferias, name='api_configuracao_ferias'),
    path('gestao-ferias/atualizar-status/', atualizar_status_ferias_view, name='atualizar_status_ferias'),
    path('gestao-ferias/importar/', importar_ferias_view, name='importar_ferias'),
    path('gestao-ferias/criar/', criar_ferias_view, name='criar_ferias'),
    path('gestao-ferias/criar/<int:colab_id>/', criar_ferias_view, name='criar_ferias_colab'),
    path('colaborador/<int:colab_id>/vencimento/criar/', criar_vencimento_ferias_view, name='criar_vencimento_ferias'),
    path('colaborador/<int:colab_id>/vencimento/<int:venc_id>/excluir/', excluir_vencimento_ferias_view, name='excluir_vencimento_ferias'),
    path('<int:colab_id>/ferias/<int:ferias_id>/editar/', editar_ferias_view, name='editar_ferias'),
    path('<int:colab_id>/ferias/<int:ferias_id>/excluir/', excluir_ferias_view, name='excluir_ferias'),
    
    # API Endpoints
    path('api/colaboradores/', api_colaboradores, name='api_colaboradores'),
    path('api/colaboradores-filtrados/', api_colaboradores_filtrados, name='api_colaboradores_filtrados'),
    path('api/colaborador/<int:colab_id>/foto/', api_upload_foto_colaborador, name='api_upload_foto_colaborador'),
    path('api/colaborador/<int:colab_id>/foto-img/', api_foto_colaborador, name='api_foto_colaborador'),
    path('api/colaborador/<int:colab_id>/delete/', api_delete_colaborador, name='api_delete_colaborador'),
    path('api/colaboradores/delete-multiple/', api_delete_colaboradores_multiple, name='api_delete_colaboradores_multiple'),
    path('api/setores/', api_setores, name='api_setores'),
    path('api/cargos/', api_cargos, name='api_cargos'),
    path('api/grupos/', api_grupos, name='api_grupos'),
    path('api/lideres/', api_lideres, name='api_lideres'),
    path('api/supervisores/', api_supervisores, name='api_supervisores'),
    
    # Estrutura de Equipes e Turnos
    path('estrutura-equipes/', estrutura_equipes_view, name='estrutura_equipes'),
    path('api/estrutura-equipes/dados/', api_estrutura_equipes_dados, name='api_estrutura_equipes_dados'),
    path('api/estrutura-equipes/membros/', api_estrutura_equipes_membros, name='api_estrutura_equipes_membros'),
    path('api/estrutura-equipes/salvar/', api_estrutura_equipes_salvar, name='api_estrutura_equipes_salvar'),
    path('api/estrutura-equipes/excluir/', api_estrutura_equipes_excluir, name='api_estrutura_equipes_excluir'),
    path('api/estrutura-equipes/setor/criar/', api_estrutura_equipes_setor_criar, name='api_estrutura_equipes_setor_criar'),
    path('api/estrutura-equipes/setor/excluir/', api_estrutura_equipes_setor_excluir, name='api_estrutura_equipes_setor_excluir'),
    path('api/estrutura-equipes/alocacoes/criar/', api_estrutura_equipes_alocacoes_criar, name='api_estrutura_equipes_alocacoes_criar'),
    path('api/estrutura-equipes/alocacoes/atualizar/', api_estrutura_equipes_alocacoes_atualizar, name='api_estrutura_equipes_alocacoes_atualizar'),
    path('api/estrutura-equipes/alocacoes/excluir/', api_estrutura_equipes_alocacoes_excluir, name='api_estrutura_equipes_alocacoes_excluir'),

    path('estrutura-equipes/exportar/', exportar_estrutura_equipes, name='exportar_estrutura_equipes'),
    path('estrutura-equipes/importar/', estrutura_equipes_importar_view, name='importar_estrutura_equipes'),
    path('api/estrutura-equipes/importar/previa/', api_estrutura_equipes_importar_previa, name='api_importar_estrutura_equipes_previa'),
    path('api/estrutura-equipes/importar/confirmar/', api_estrutura_equipes_importar_confirmar, name='api_importar_estrutura_equipes_confirmar'),

    # Atualização em massa
    path('atualizar-liderancas/', atualizar_liderancas_em_massa, name='atualizar_liderancas_em_massa'),
    
    # Exportação de Férias
    path('gestao-ferias/exportar/', exportar_ferias_view, name='exportar_ferias'),
    
    # Seção Usuários - Gerenciamento de Usuários e Permissões
    path('usuarios/', listar_usuarios_view, name='listar_usuarios'),
    path('usuarios/criar/', criar_usuario_view, name='criar_usuario'),
    path('usuarios/<int:user_id>/', detalhe_usuario_view, name='detalhe_usuario'),
    path('api/permissoes/atualizar/', api_atualizar_permissao, name='api_atualizar_permissao'),
    path('api/permissoes/atualizar-lote/', api_atualizar_permissoes_lote, name='api_atualizar_permissoes_lote'),
    path('api/usuarios/listar/', api_listar_usuarios_permissoes, name='api_listar_usuarios_permissoes'),
    path('api/permissoes/copiar/', api_copiar_permissoes, name='api_copiar_permissoes'),
    path('api/permissoes/toggle-staff/', api_toggle_staff, name='api_toggle_staff'),
    path('api/permissoes/toggle-superuser/', api_toggle_superuser, name='api_toggle_superuser'),
    path('api/usuarios/toggle-active/', api_toggle_user_active, name='api_toggle_user_active'),
    path('api/usuarios/reset-password/', api_reset_password, name='api_reset_password'),
    path('api/usuarios/vincular-colaborador/', api_vincular_colaborador, name='api_vincular_colaborador'),
    path('api/colaboradores-sem-vinculo/', api_colaboradores_sem_vinculo, name='api_colaboradores_sem_vinculo'),
    path('api/usuarios/criar/', api_criar_usuario, name='api_criar_usuario'),
    path('api/totp/gerar/', api_totp_gerar, name='api_totp_gerar'),
    path('api/totp/confirmar/', api_totp_confirmar, name='api_totp_confirmar'),
    path('api/totp/remover/', api_totp_remover, name='api_totp_remover'),
    path('api/totp/isencao/', api_totp_toggle_isencao, name='api_totp_toggle_isencao'),
    # Planejamento de Horas Extras
    path('horas-extras/', planejamento_hora_extra_list_view, name='planejamento_hora_extra_list'),
    path('horas-extras/criar/', planejamento_hora_extra_create_view, name='planejamento_hora_extra_create'),
    path('horas-extras/<int:plan_id>/editar/', planejamento_hora_extra_update_view, name='planejamento_hora_extra_edit'),
    path('horas-extras/<int:plan_id>/excluir/', planejamento_hora_extra_delete_view, name='planejamento_hora_extra_delete'),
    path('horas-extras/motivos/', motivo_planejamento_list_view, name='motivo_planejamento_list'),
    path('horas-extras/motivos/criar/', motivo_planejamento_create_view, name='motivo_planejamento_create'),
    path('horas-extras/motivos/<int:pk>/editar/', motivo_planejamento_update_view, name='motivo_planejamento_edit'),
    path('horas-extras/motivos/<int:pk>/excluir/', motivo_planejamento_delete_view, name='motivo_planejamento_delete'),
    path('api/horas-extras/motivos/criar/', api_create_motivo, name='api_create_motivo'),
    
    # Demandas e Falhas de Batida de Ponto
    path('ponto/demandas/', demandas_falhas_ponto_view, name='demandas_falhas_ponto'),
    path('ponto/demanda/<int:demanda_id>/tratativa/', tratativa_falhas_ponto_view, name='tratativa_falhas_ponto_demanda'),
    path('ponto/tratativa/', tratativa_falhas_ponto_view, name='tratativa_falhas_ponto'),
    path('ponto/importar/', importar_falhas_ponto_view, name='importar_falhas_ponto'),
    path('api/ponto/confirmar-depara/', api_confirmar_depara, name='api_confirmar_depara'),
    path('api/ponto/jornada/<int:jornada_id>/tratar/', api_tratar_jornada, name='api_tratar_jornada'),
    path('api/ponto/demanda/<int:demanda_id>/status/', api_alternar_status_demanda, name='api_alternar_status_demanda'),
    path('api/ponto/demanda/<int:demanda_id>/excluir/', api_excluir_demanda, name='api_excluir_demanda'),
]


