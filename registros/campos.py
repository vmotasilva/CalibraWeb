"""Descrição dos campos de formulário e marcações "( ) opção", comuns a todos os formulários."""
import re
from typing import NamedTuple


class Campo(NamedTuple):
    chave: str
    rotulos: tuple
    titulo: str
    tipo: str = "area"  # texto, area, data, marca
    vez: int = 0  # qual ocorrência do rótulo
    onde: str = "lado"  # lado, abaixo, linha (tabela de responsáveis: nome ao lado, data na coluna G)
    opcoes: tuple = ()
    grupo: str = ""  # seção da tela


_MARCA = re.compile(r"\(([^()]*)\)(\s*)([^()]*)")


def marcados(texto):
    return [m[2].strip() for m in _MARCA.findall(texto or "") if "x" in m[0].lower()]


def marcar(texto, rotulos, norm):
    alvo = {norm(r) for r in rotulos}

    def troca(m):
        meio = len(m.group(1)) // 2
        vazio = " " * max(len(m.group(1)), 1)
        novo = vazio[:meio] + "X" + vazio[meio + 1:] if norm(m.group(3)) in alvo else vazio
        return f"({novo}){m.group(2)}{m.group(3)}"

    return _MARCA.sub(troca, texto or "")
