from django.urls import path

from registros import views

app_name = "registros"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("novo/", views.novo, name="novo"),
    path("<int:pk>/", views.editar, name="editar"),
    path("exportar/", views.exportar, name="exportar"),
    path("relatorios/", views.relatorios, name="relatorios"),
    path("relatorios/gerar/", views.gerar_lote, name="gerar_lote"),
    path("importar/", views.importar, name="importar"),
    path("importar/<int:pk>/", views.previa, name="previa"),
    path("templates/", views.templates, name="templates"),
    path("<int:pk>/ver/", views.detalhe, name="detalhe"),
    path("<int:pk>/ficha/", views.ficha, name="ficha"),
    path("<int:pk>/tratativa/", views.tratativa, name="tratativa"),
    path("<int:pk>/acao/", views.acao, name="acao"),
    path("<int:pk>/acao/<int:acao_id>/", views.acao, name="acao_editar"),
    path("<int:pk>/acao/<int:acao_id>/ver/", views.acao_ver, name="acao_ver"),
    path("<int:pk>/gerar/<str:formulario>/", views.gerar_formulario, name="gerar"),
    path("responsaveis/", views.responsaveis, name="vincular"),
    path("colaboradores/", views.colaboradores, name="metricas"),
    path("formularios/", views.importar_formularios, name="formularios"),
    path("formularios/<int:pk>/", views.previa_formulario, name="previa_formulario"),
]
