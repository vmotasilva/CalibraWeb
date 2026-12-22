from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from qms.admin import admin_site
from django.contrib.auth import views as auth_views
from django.shortcuts import render, redirect
from django.urls import path, include
from django.http import JsonResponse, FileResponse
from django.views.static import serve
from django.views.generic import RedirectView
from django.views.decorators.csrf import csrf_exempt
import os
from shared.egress_views import acessos_view, egress_metricas_view

# Conditionally import 2FA URLs if two_factor is installed
try:
    from two_factor.urls import urlpatterns as tf_urls
    from shared.two_factor_login import LoginViewIsentos2FA
except RuntimeError:
    # two_factor app not in INSTALLED_APPS (e.g., during testing)
    tf_urls = []
    LoginViewIsentos2FA = None
# from procedures.views import nova_solicitacao  # TODO: Implementar se necessário
from rh.views import modulo_rh_view, detalhe_colaborador_view, editar_colaborador_view, registrar_ocorrencia_view, editar_ocorrencia_view, deletar_ocorrencia_view, listar_ocorrencias_view, registrar_ferias_view, editar_ferias_view, excluir_ferias_view
from metrologia.views import export_metrologia_view, export_etiquetas_view, detalhe_instrumento_view, inativar_instrumento_view, reativar_instrumento_view, modulo_metrologia_view, remover_historico_view, visualizar_historico_calibracao_view, salvar_edicao_historico_modal_view, visualizar_certificado_view
from metrologia.views.views import historico_certificado_form_view, descartar_rascunho_historico_view
from qms.views import (
    editar_instrumento_view, gerenciar_faixas_instrumento_view, editar_faixa_view,
    registrar_historico_calibracao_view, preview_certificado_view, download_certificado_view,
    get_certificado_bytes_view, certificado_publico_view, debug_certificado_view, atualizar_datas_calibracao_view,
    editar_historico_calibracao_view,
    anexar_certificado_historico_view, remover_certificado_historico_view, aplicar_carimbo_certificado_view,
    carimbo_temporario_gerar_view, carimbo_temporario_salvar_link_view, apagar_pdf_certificado_view, erros_incertezas_certificado_view, erros_incertezas_popup_view,
    remover_carimbo_certificado_view, marcar_carimbo_fisico_certificado_view, rotacionar_certificado_view, remover_arquivo_padrao_view, download_arquivo_padrao_view,
    imp_colab_view, imp_hierarquia_view, imp_ferias_view, novo_instrumento_view, substituir_instrumento_view,
    listar_substitucoes_view
)
from shared.views import (
    home_view,
    dl_template_instr,
    dl_template_colab,
    dl_template_hierarquia,
    dl_template_historico,
    dl_template_ferias,
    dl_template_categorias,
    dl_template_procedimentos,
    dl_template_colab_dados
)

# Health check view for platform probes
def health_check(request):
    """Ultra-simple health check endpoint for infrastructure probes."""
    try:
        return JsonResponse({"status": "ok"}, status=200)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
def trigger_migrate_view(request):
    """Executa as migrações sob demanda em ambiente serverless.

    Protegido por token: exige POST com `Authorization: Bearer <MIGRATE_SECRET>`
    (ou CRON_SECRET, se MIGRATE_SECRET não estiver definido). Sem token configurado, nega sempre.
    """
    import hmac
    import io
    from django.core.management import call_command

    expected_secret = os.getenv("MIGRATE_SECRET") or os.getenv("CRON_SECRET")
    auth_header = request.headers.get("authorization", "")
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Método não permitido"}, status=405)
    if not expected_secret or not hmac.compare_digest(auth_header, f"Bearer {expected_secret}"):
        return JsonResponse({"status": "error", "message": "Não autorizado"}, status=403)

    out = io.StringIO()
    try:
        call_command('migrate', interactive=False, stdout=out)
        return JsonResponse({"status": "success", "output": out.getvalue()})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


# Favicon view
def favicon_view(request):
    """Serve favicon.ico"""
    favicon_path = os.path.join(settings.BASE_DIR, 'static', 'favicon.ico')
    if os.path.exists(favicon_path):
        return FileResponse(open(favicon_path, 'rb'), content_type='image/x-icon')
    return JsonResponse({'error': 'favicon not found'}, status=404)


# Root view - show dashboard if authenticated, otherwise redirect to login
def root_view(request):
    """Root view that handles authentication and shows dashboard de metrologia refatorado"""
    if request.user.is_authenticated:
        try:
            from metrologia.views.views import get_metrologia_dashboard_data
            data = get_metrologia_dashboard_data()
            context = {
                "nome_display": request.user.username,
                "data": data,
                "kpis": data["kpis"],
                "instrumentos": data["instrumentos"],
                "solicitacoes_cotacao": data["solicitacoes_cotacao"],
                "qtd_pendentes": data["qtd_solicitacoes_qms"],
                "today": data["hoje"],
                "hoje_display": data["hoje_display"],
                "cotacoes_abertas": data.get("cotacoes_abertas", []),
                "sem_cotacao_total": data.get("sem_cotacao_total", 0),
                "sem_acompanhamento_total": data.get("sem_acompanhamento_total", 0),
                "categorias": data.get("categorias", []),
                "setores": data.get("setores", []),
                "categorias_filtro": data.get("categorias_filtro", []),
                "setores_filtro": data.get("setores_filtro", []),
                "periodos_filtro": data.get("periodos_filtro", []),
                "fornecedores": data.get("fornecedores", []),
            }
        except Exception as e:
            from datetime import date
            context = {
                "nome_display": request.user.username,
                "data": {"kpis": {"todos": {}, "externo": {}, "interno": {}}, "instrumentos": []},
                "kpis": {"todos": {}, "externo": {}, "interno": {}},
                "instrumentos": [],
                "solicitacoes_cotacao": [],
                "qtd_pendentes": 0,
                "today": date.today().strftime('%Y-%m-%d'),
                "hoje_display": date.today().strftime('%d/%m/%Y'),
                "categorias": [],
                "setores": [],
                "categorias_filtro": [],
                "setores_filtro": [],
                "periodos_filtro": [],
                "fornecedores": [],
                "error": str(e),
            }
        
        return render(request, 'shared/dashboard.html', context)
    else:
        return redirect('login')


# Alias for training/procedures
def treinamentos_lista_redirect(request):
    """Redirect to procedures list with 'treinamentos_lista' URL name"""
    from django.views.decorators.http import require_http_methods
    from qms.views import procedimentos_list_view
    return procedimentos_list_view(request)

# Minimal URL configuration
urlpatterns = [
    # 0. Favicon
    path("favicon.ico", favicon_view, name="favicon"),

    # Health check (infra)
    path("healthz/", health_check, name="health_check"),
    path("api/migrate/", trigger_migrate_view, name="trigger_migrate"),
    
    # Página inicial personalizada (agora padrão)
    path("", home_view, name="home"),
    path("home/", home_view, name="home_page"),

    # 2. Dashboard principal
    path("dashboard/", root_view, name="dashboard"),  # alternative name
    
    # 3. Admin
    path("metricas/egress/", egress_metricas_view, name="egress_metricas"),
    path("metricas/acessos/", acessos_view, name="acessos_metricas"),
    path("admin/", admin.site.urls),
    
    # 4. Autenticação com 2FA
    *([path("account/login/", LoginViewIsentos2FA.as_view())] if LoginViewIsentos2FA else []),  # login sem token p/ grupo Isentos 2FA
    path("", include(tf_urls)),  # Inclui todas as URLs do two-factor (login, setup, etc.)
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    
    # 5. Metrologia export routes
    path("api/export-metrologia/", export_metrologia_view, name="export_metrologia"),
    path("api/export-metrologia/", export_metrologia_view, name="exportar_instrumentos"),  # Alias
    path("api/export-etiquetas/", export_etiquetas_view, name="export_etiquetas"),
    
    # 5a. Template download routes
    path("api/dl-template-instr/", dl_template_instr, name="dl_template_instr"),
    path("api/dl-template-colab/", dl_template_colab, name="dl_template_colab"),
    path("api/dl-template-hierarquia/", dl_template_hierarquia, name="dl_template_hierarquia"),
    path("api/dl-template-historico/", dl_template_historico, name="dl_template_historico"),
    path("api/dl-template-ferias/", dl_template_ferias, name="dl_template_ferias"),
    path("api/dl-template-categorias/", dl_template_categorias, name="dl_template_categorias"),
    path("api/dl-template-colab-dados/", dl_template_colab_dados, name="dl_template_colab_dados"),
    
    # 5b. Shared URLs (imports, jobs, etc)
    path("", include("shared.urls")),
    path("api/dl-template-procedimentos/", dl_template_procedimentos, name="dl_template_procedimentos"),
    path("api/dl-template-colab-dados/", dl_template_colab_dados, name="dl_template_colab_dados"),
    
    # 6a. Metrologia app URLs
    path("metrologia/", modulo_metrologia_view, name="modulo_metrologia"),
    path("metrologia/instrumento/<int:instrumento_id>/", detalhe_instrumento_view, name="detalhe_instrumento"),
    path("instrumento/<int:instrumento_id>/", detalhe_instrumento_view, name="visualizar_instrumento"),  # Alias for detalhe_instrumento
    path("instrumento/novo/", novo_instrumento_view, name="novo_instrumento"),
    path("instrumento/<int:instrumento_id>/substituir/", substituir_instrumento_view, name="substituir_instrumento"),
    path("instrumento/<int:instrumento_id>/editar/", editar_instrumento_view, name="editar_instrumento_custom"),
    path("instrumento/<int:instrumento_id>/inativar/", inativar_instrumento_view, name="inativar_instrumento"),
    path("instrumento/<int:instrumento_id>/reativar/", reativar_instrumento_view, name="reativar_instrumento"),
    path("instrumento/<int:instrumento_id>/atualizar-datas/", atualizar_datas_calibracao_view, name="atualizar_datas_calibracao"),
    path("instrumento/<int:instrumento_id>/faixas/", gerenciar_faixas_instrumento_view, name="gerenciar_faixas_instrumento"),
    path("faixa/<int:faixa_id>/editar/", editar_faixa_view, name="editar_faixa"),
    path("instrumento/<int:instrumento_id>/historico-certificado-form/", historico_certificado_form_view, name="historico_certificado_form"),
    path("metrologia/historico/<int:historico_id>/descartar-rascunho/", descartar_rascunho_historico_view, name="descartar_rascunho_historico"),
    path("instrumento/<int:instrumento_id>/registrar-historico/", registrar_historico_calibracao_view, name="registrar_historico_calibracao"),
    path("metrologia/historico/<int:historico_id>/preview/", preview_certificado_view, name="preview_certificado"),
    path("metrologia/historico/<int:historico_id>/certificado/", visualizar_certificado_view, name="visualizar_certificado"),
    path("metrologia/historico/<int:historico_id>/download/", download_certificado_view, name="download_certificado"),
    path("metrologia/historico/<int:historico_id>/certificado-bytes/", get_certificado_bytes_view, name="get_certificado_bytes"),
    path("metrologia/certificado/ver/<str:token>/", certificado_publico_view, name="certificado_publico"),
    path("metrologia/historico/<int:historico_id>/visualizar/", visualizar_historico_calibracao_view, name="visualizar_historico_calibracao"),
    path("metrologia/historico/<int:historico_id>/editar/", editar_historico_calibracao_view, name="editar_historico_calibracao"),
    path("metrologia/historico/<int:historico_id>/salvar-modal/", salvar_edicao_historico_modal_view, name="salvar_edicao_historico_modal"),
    path("metrologia/historico/<int:historico_id>/remover/", remover_historico_view, name="remover_historico"),
    path("metrologia/historico/<int:historico_id>/anexar-certificado/", anexar_certificado_historico_view, name="anexar_certificado_historico"),
    path("metrologia/historico/<int:historico_id>/remover-certificado/", remover_certificado_historico_view, name="remover_certificado_historico"),
    path("metrologia/historico/<int:historico_id>/aplicar-carimbo/", aplicar_carimbo_certificado_view, name="aplicar_carimbo_certificado"),
    path("metrologia/historico/<int:historico_id>/carimbo-temporario/gerar/", carimbo_temporario_gerar_view, name="carimbo_temporario_gerar"),
    path("metrologia/historico/<int:historico_id>/carimbo-temporario/salvar-link/", carimbo_temporario_salvar_link_view, name="carimbo_temporario_salvar_link"),
    path("metrologia/historico/<int:historico_id>/erros-incertezas/", erros_incertezas_certificado_view, name="erros_incertezas_certificado"),
    path("metrologia/historico/<int:historico_id>/erros-incertezas/popup/", erros_incertezas_popup_view, name="erros_incertezas_popup"),
    path("metrologia/historico/<int:historico_id>/apagar-pdf/", apagar_pdf_certificado_view, name="apagar_pdf_certificado"),
    path("metrologia/historico/<int:historico_id>/remover-carimbo/", remover_carimbo_certificado_view, name="remover_carimbo_certificado"),
    path("metrologia/historico/<int:historico_id>/rotacionar-certificado/", rotacionar_certificado_view, name="rotacionar_certificado"),
    path("metrologia/historico/<int:historico_id>/carimbo-fisico/", marcar_carimbo_fisico_certificado_view, name="marcar_carimbo_fisico_certificado"),
    path("metrologia/arquivo-padrao/<int:arquivo_id>/remover/", remover_arquivo_padrao_view, name="remover_arquivo_padrao"),
    path("metrologia/arquivo-padrao/<int:arquivo_id>/download/", download_arquivo_padrao_view, name="download_arquivo_padrao"),
    path("referencia/<str:codigo_referencia>/substitucoes/", listar_substitucoes_view, name="listar_substitucoes"),
    
    # 6. Application modules URLs - include all qms URLs with prefix to avoid conflicts
    path("api/", include(("qms.urls", "qms"))),
    # Fornecedores
    path("fornecedores/", include("fornecedores.urls")),
    # Metrologia - Cotação module URLs
    path("metrologia/", include("metrologia.urls")),
    
    # 7. RH app URLs
    path("rh/", include("rh.urls")),  # API endpoints
    path("rh/", modulo_rh_view, name="modulo_rh"),
    path("rh/colaborador/<int:colab_id>/", detalhe_colaborador_view, name="detalhe_colaborador"),
    path("rh/colaborador/<int:colab_id>/editar/", editar_colaborador_view, name="editar_colaborador"),
    path("rh/colaborador/<int:colab_id>/ferias/registrar/", registrar_ferias_view, name="registrar_ferias"),
    path("rh/colaborador/<int:colab_id>/ferias/<int:ferias_id>/editar/", editar_ferias_view, name="editar_ferias"),
    path("rh/colaborador/<int:colab_id>/ferias/<int:ferias_id>/excluir/", excluir_ferias_view, name="excluir_ferias"),
    path("rh/ocorrencia/", registrar_ocorrencia_view, name="registrar_ocorrencia"),
    path("rh/ocorrencia/listar/", listar_ocorrencias_view, name="listar_ocorrencias"),
    path("rh/ocorrencia/<int:occ_id>/editar/", editar_ocorrencia_view, name="editar_ocorrencia"),
    path("rh/ocorrencia/<int:occ_id>/deletar/", deletar_ocorrencia_view, name="deletar_ocorrencia"),
    
    # 8. Training app URLs (Dashboard)
    path("training/", include("training.urls")),

    # 8a. Auditoria app URLs
    path("auditoria/", include("auditoria.urls")),

    # 8d. Laboratorio app URLs
    path("laboratorio/maquinas/", include(("maquinas.urls", "maquinas"), namespace="maquinas")),
    path("laboratorio/", include("laboratorio.urls")),
    
    # 7. Procedures app URLs (Procedimentos, Treinamentos, Fornecedores, Cotações)
    path("procedures/", include("procedures.urls")),
    
    # 9. Documents app URLs
    path("documents/", include("documents.urls")),
    
    # 10. Boards app URLs
    path("boards/", include("boards.urls")),

    # 10b. Agenda (ferramenta auxiliar)
    path("agenda/", include("agenda.urls")),

    # 10c. Compressor de PDF e imagens (ferramenta auxiliar)
    path("compressor/", include("compressor.urls")),

    # 11. KPI (indicadores)
    path("kpi/", include("kpi.urls")),
    path("pcp/", include("pcp.urls")),
    path("registros/", include("registros.urls")),
]

# Arquivos enviados guardados no banco (storage de banco): servidos só a usuários logados
if getattr(settings, "DEFAULT_FILE_STORAGE", "").endswith(("DatabaseStorage", "SupabaseStorage")):
    from django.urls import re_path as _re_path
    from shared.media_views import servir_media as _servir_media

    urlpatterns += [_re_path(r"^media/(?P<path>.+)$", _servir_media)]

# Configuração para servir arquivos de mídia/estáticos em modo Debug
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
