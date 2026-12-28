"""Extração em lote: os formulários dos registros marcados, preenchidos nos templates vigentes, num ZIP."""
import io
import zipfile

from procedures.services.controle_treinamento_service import ErroPlanilha
from registros import formularios, importacao_formularios, plano
from registros.importacao import ErroImportacao

FORMULARIO_DO_TIPO = {"RNC": "FOR071", "GESTAO_MUDANCA": "FOR137", "REVISAO_GERENCIAL": "FOR135",
                      "A3": "FOR114", "MOC": "MOC"}
# A hospedagem recusa respostas acima de 4,5 MB e interrompe pedidos demorados.
LIMITE_BYTES = 4 * 1024 * 1024
LIMITE_REGISTROS = 40


class LoteGrande(Exception):
    pass


def _nome_de_arquivo(texto):
    return "".join(c for c in texto.replace("/", "-") if c.isalnum() or c in " .-_()").strip()


def gerar_zip(registros, templates, do_tipo=True, plano_de_acao=True):
    """(bytes do ZIP ou None, avisos). `templates`: {formulario: template vigente}."""
    saida, avisos, gerados = io.BytesIO(), [], []
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as zf:
        for reg in registros:
            pedidos = []
            if do_tipo and (formulario := FORMULARIO_DO_TIPO.get(reg.tipo)):
                pedidos.append(formulario)
            if plano_de_acao and plano.acoes_do_registro(reg):
                pedidos.append("FOR134")
            if not pedidos:
                avisos.append(f"{reg.numero}: não há formulário a gerar (sem formulário do tipo nem plano de ação marcado).")
            for formulario in pedidos:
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
