"""Campo de arquivo que comprime PDFs automaticamente ao salvar (qualquer caminho de upload)."""
from django.core.files.base import ContentFile
from django.db import models
from django.db.models.fields.files import FieldFile

from shared.utils.pdf_compress import comprimir_pdf


class _PDFCompactadoFieldFile(FieldFile):
    def save(self, name, content, save=True):
        if str(name).lower().endswith('.pdf'):
            try:
                content.seek(0)
                content = ContentFile(comprimir_pdf(content.read()))
            except Exception:  # nunca impede o upload
                pass
        super().save(name, content, save)


class PDFCompactadoField(models.FileField):
    """FileField que reduz o tamanho dos PDFs (imagens a 150 dpi/JPEG) antes de gravar."""
    attr_class = _PDFCompactadoFieldFile
