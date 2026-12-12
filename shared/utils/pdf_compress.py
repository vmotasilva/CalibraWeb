"""Redução do tamanho de PDFs (certificados escaneados/fotografados).

Estratégia conservadora, sem depender de binários externos (funciona na Vercel):
  * imagens são reduzidas para ``dpi_max`` (150 dpi é legível e suficiente p/ certificado) e
    recomprimidas em JPEG (qualidade ``qualidade``);
  * streams de conteúdo são comprimidos e objetos idênticos são unificados;
  * o texto/vetores do PDF permanecem intactos (continua selecionável/carimbável);
  * se o resultado não ficar menor, devolve o original. Qualquer erro devolve o original.
"""
import logging
from io import BytesIO

try:  # desenvolvimento usa pypdf; produção, PyPDF2
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import NameObject, NumberObject
except ImportError:  # pragma: no cover
    from PyPDF2 import PdfReader, PdfWriter
    from PyPDF2.generic import NameObject, NumberObject

from PIL import Image

logger = logging.getLogger(__name__)

TAMANHO_MINIMO = 100 * 1024  # abaixo disso não vale o esforço


def _get(obj, chave):
    valor = obj.get(chave)
    return valor.get_object() if hasattr(valor, 'get_object') else valor


def _imagens_da_pagina(recursos, vistos, largura_pt, saida):
    """Coleta (stream, largura_pt_da_pagina) de imagens, descendo em formulários."""
    if not recursos:
        return
    xobjs = _get(recursos, '/XObject')
    if not xobjs:
        return
    for nome in list(xobjs.keys()):
        ref = xobjs[nome]
        obj = ref.get_object()
        chave = getattr(ref, 'idnum', None) or id(obj)
        if chave in vistos:
            continue
        vistos.add(chave)
        subtipo = obj.get('/Subtype')
        if subtipo == '/Image':
            saida.append((obj, largura_pt))
        elif subtipo == '/Form':
            _imagens_da_pagina(_get(obj, '/Resources'), vistos, largura_pt, saida)


def _abrir_imagem(obj):
    """Devolve a imagem PIL (modo L ou RGB) ou None se o formato não for suportado com segurança."""
    if obj.get('/ImageMask') or '/SMask' in obj or '/Mask' in obj or '/Decode' in obj:
        return None
    filtro = _get(obj, '/Filter')
    if isinstance(filtro, list):  # ex.: [/ASCII85Decode /DCTDecode] (reportlab): get_data resolve a cadeia
        filtro = filtro[-1] if filtro and filtro[-1] == '/DCTDecode' else (filtro[0] if len(filtro) == 1 else None)
    cs = _get(obj, '/ColorSpace')
    if filtro == '/DCTDecode':
        img = Image.open(BytesIO(obj.get_data()))
        if img.mode == 'CMYK':
            return None
        return img.convert('L' if img.mode == 'L' else 'RGB')
    if filtro in (None, '/FlateDecode') and int(obj.get('/BitsPerComponent', 0)) == 8:
        modo = {'/DeviceGray': 'L', '/DeviceRGB': 'RGB'}.get(cs)
        if not modo:
            return None
        w, h = int(obj['/Width']), int(obj['/Height'])
        dados = obj.get_data()
        if len(dados) != w * h * (1 if modo == 'L' else 3):
            return None
        return Image.frombytes(modo, (w, h), dados)
    return None


def _recomprimir_imagem(obj, largura_pt, dpi_max, qualidade):
    img = _abrir_imagem(obj)
    if img is None:
        return False
    original = len(obj._data)  # tamanho gravado (já codificado)
    alvo_px = largura_pt / 72.0 * dpi_max
    if img.width > alvo_px * 1.1:  # assume a imagem ocupando a largura da página (estimativa conservadora)
        fator = alvo_px / img.width
        img = img.resize((max(1, round(img.width * fator)), max(1, round(img.height * fator))), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, 'JPEG', quality=qualidade, optimize=True)
    novo = buf.getvalue()
    if len(novo) > original * 0.85:
        return False
    obj._data = novo
    obj[NameObject('/Filter')] = NameObject('/DCTDecode')
    obj.pop('/DecodeParms', None)
    obj[NameObject('/ColorSpace')] = NameObject('/DeviceGray' if img.mode == 'L' else '/DeviceRGB')
    obj[NameObject('/BitsPerComponent')] = NumberObject(8)
    obj[NameObject('/Width')] = NumberObject(img.width)
    obj[NameObject('/Height')] = NumberObject(img.height)
    obj[NameObject('/Length')] = NumberObject(len(novo))
    return True


def comprimir_pdf(dados, dpi_max=150, qualidade=60):
    """Recebe bytes de um PDF e devolve bytes (o menor entre original e comprimido)."""
    if len(dados) < TAMANHO_MINIMO:
        return dados
    try:
        reader = PdfReader(BytesIO(dados))
        if reader.is_encrypted:
            return dados
        writer = PdfWriter()
        for pagina in reader.pages:
            writer.add_page(pagina)
        vistos, imagens = set(), []
        for pagina in writer.pages:
            largura = float(pagina.mediabox.width)
            _imagens_da_pagina(_get(pagina, '/Resources'), vistos, largura, imagens)
        alteradas = 0
        for obj, largura in imagens:
            try:
                alteradas += _recomprimir_imagem(obj, largura, dpi_max, qualidade)
            except Exception:
                logger.debug('Imagem ignorada na compressão', exc_info=True)
        for pagina in writer.pages:
            try:
                pagina.compress_content_streams()
            except Exception:
                pass
        if hasattr(writer, 'compress_identical_objects'):
            writer.compress_identical_objects()
        saida = BytesIO()
        writer.write(saida)
        novo = saida.getvalue()
        if len(novo) < len(dados):
            logger.info('PDF comprimido: %d -> %d bytes (%d imagens)', len(dados), len(novo), alteradas)
            return novo
    except Exception:
        logger.warning('Falha ao comprimir PDF; mantendo original', exc_info=True)
    return dados
