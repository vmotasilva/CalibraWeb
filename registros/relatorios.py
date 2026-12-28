"""Extração em lote: os formulários dos registros marcados, preenchidos nos templates vigentes, num ZIP."""
import io
import zipfile

from procedures.services.controle_treinamento_service import ErroPlanilha
from registros import formularios, importacao_formularios
from registros.importacao import ErroImportacao

FORMULARIO_DO_TIPO = {"RNC": "FOR071", "GESTAO_MUDANCA": "FOR137", "REVISAO_GERENCIAL": "FOR135",
                      "A3": "FOR114", "MOC": "MOC", "8D": "FOR106"}
# A hospedagem recusa respostas acima de 4,5 MB e interrompe pedidos demorados.
LIMITE_BYTES = 4 * 1024 * 1024
LIMITE_REGISTROS = 40


def formulario_do_registro(registro):
    """O formulário do tipo já traz o plano de ação dentro; o FOR.134 é só para o que não tem formulário próprio."""
    return FORMULARIO_DO_TIPO.get(registro.tipo, "FOR134")


class LoteGrande(Exception):
    pass


def _nome_de_arquivo(texto):
    return "".join(c for c in texto.replace("/", "-") if c.isalnum() or c in " .-_()").strip()


def gerar_zip(registros, templates):
    """(bytes do ZIP ou None, avisos). `templates`: {formulario: template vigente}."""
    saida, avisos, gerados = io.BytesIO(), [], []
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as zf:
        for reg in registros:
            formulario = formulario_do_registro(reg)
            template = templates.get(formulario)
            if template is None:
                avisos.append(f"{reg.numero}: falta enviar o template {formulario}.")
                continue
            try:
                dados = formularios.gerar(template, reg)
            except (ErroPlanilha, ErroImportacao) as e:
                avisos.append(f"{reg.numero} ({formulario}): {e}")
                continue
            codigo = _nome_de_arquivo(template.codigo) or formulario
            zf.writestr(f"{codigo} - {_nome_de_arquivo(reg.numero)}.xlsx", dados)
            gerados.append((reg, formulario))
            if saida.tell() > LIMITE_BYTES:
                raise LoteGrande
        if avisos and gerados:
            zf.writestr("avisos.txt", "\n".join(avisos))
    if not gerados:
        return None, avisos
    if saida.tell() > LIMITE_BYTES:
        raise LoteGrande
    for reg, formulario in gerados:  # só depois do arquivo pronto: é a base para detectar conflitos
        importacao_formularios.marcar_troca(reg, formulario)
    return saida.getvalue(), avisos
