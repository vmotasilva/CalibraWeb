from django.urls import path

from registros import views

app_name = "registros"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("novo/", views.novo, name="novo"),
    path("<int:pk>/", views.editar, name="editar"),
    path("exportar/", views.exportar, name="exportar"),
    path("importar/", views.importar, name="importar"),
    path("importar/<int:pk>/", views.previa, name="previa"),
    path("templates/", views.templates, name="templates"),
]
