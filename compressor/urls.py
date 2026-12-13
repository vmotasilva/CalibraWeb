from django.urls import path

from compressor import views

app_name = "compressor"

urlpatterns = [
    path("", views.pagina, name="pagina"),
    path("api/pdf/", views.api_pdf, name="api_pdf"),
]
