"""Número do registro: TIPO-UNIDADE-NNN/AAAA (ex.: RNC-TEC-008/2026)."""
import re

PREFIXOS = {
    "RNC": "RNC",
    "PA": "PLANO_ACAO",
    "GM": "GESTAO_MUDANCA",
    "MOC": "MOC",
    "RG": "REVISAO_GERENCIAL",
    "A3": "A3",
    "8D": "8D",
}
PREFIXO_DO_TIPO = {tipo: prefixo for prefixo, tipo in PREFIXOS.items()}

_NUMERO = re.compile(r"^\s*([A-Z0-9]+?)[\s\-_]+([A-Z]+)[\s\-_.]+0*(\d+)[\s\-_./]+((?:19|20)\d\d)\s*$", re.I)


def interpretar(numero):
    """(prefixo, sigla, sequencial, ano) ou None quando o texto foge do padrão."""
    m = _NUMERO.match(str(numero or ""))
    if not m:
        return None
    return m.group(1).upper(), m.group(2).upper(), int(m.group(3)), int(m.group(4))


def formatar(prefixo, sigla, sequencial, ano):
    return f"{prefixo}-{sigla}-{sequencial:03d}/{ano}"


def normalizar(numero):
    partes = interpretar(numero)
    return formatar(*partes) if partes else " ".join(str(numero or "").split()).upper()
