"""Storage de arquivos no banco de dados (para ambientes serverless sem disco persistente)."""
import os
from io import BytesIO

from django.core.files.base import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    """Guarda cada arquivo como um registro de ``ArquivoBinario``. Serve para PDFs pequenos."""

    def _model(self):
        from shared.models import ArquivoBinario
        return ArquivoBinario

    def _open(self, name, mode='rb'):
        try:
            obj = self._model().objects.get(nome=name)
        except self._model().DoesNotExist:
            raise FileNotFoundError(name)
        return File(BytesIO(bytes(obj.conteudo)), name=os.path.basename(name))

    def _save(self, name, content):
        content.seek(0)
        dados = content.read()
        self._model().objects.update_or_create(nome=name, defaults={'conteudo': dados, 'tamanho': len(dados)})
        return name

    def exists(self, name):
        return self._model().objects.filter(nome=name).exists()

    def delete(self, name):
        self._model().objects.filter(nome=name).delete()

    def size(self, name):
        try:
            return self._model().objects.values_list('tamanho', flat=True).get(nome=name)
        except self._model().DoesNotExist:
            raise FileNotFoundError(name)

    def url(self, name):
        return '/media/' + name.lstrip('/')

    def listdir(self, path):
        prefixo = path.rstrip('/') + '/' if path else ''
        nomes = self._model().objects.filter(nome__startswith=prefixo).values_list('nome', flat=True)
        arquivos = [n[len(prefixo):] for n in nomes if '/' not in n[len(prefixo):]]
        pastas = sorted({n[len(prefixo):].split('/')[0] for n in nomes if '/' in n[len(prefixo):]})
        return pastas, arquivos
