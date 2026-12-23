"""Geração do FOR.164 a partir do template enviado.

O preenchimento é feito direto no XML (mesma base do FOR.092), preservando Dashboard, Resumo, gráfico,
listas e formatação.
"""
import base64
import io
import re
from datetime import date
from xml.sax.saxutils import quoteattr

from openpyxl import load_workbook
from openpyxl.styles.numbers import is_date_format

from procedures.services.controle_treinamento_service import ErroPlanilha, Planilha, num_para_col, serial_data
from registros.importacao import ABA, _cabecalho, ErroImportacao, valores_do_registro
from registros.models import RegistroQualidade as R

PRIMEIRA_LINHA = 5
# MOC não existe na lista "Tipo de Solução" do FOR.164: entra como Gestão de Mudança, como já é feito hoje.
ROTULO_TIPO = dict(R.TIPOS, MOC="Gestão de Mudança")
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_HIPERLINK = _NS_REL + "/hyperlink"


CAMPOS_DATA = ("data_abertura", "data_prevista", "data_fechamento")


def _abrir(dados):
    try:
        return load_workbook(io.BytesIO(dados))
    except Exception:
        raise ErroImportacao("O arquivo enviado não é uma planilha .xlsx válida.")


def _colunas(wb):
    """Colunas de cada campo, pelo texto do cabeçalho do próprio template."""
    if ABA not in wb.sheetnames:
        raise ErroImportacao(f'O template não tem a aba "{ABA}".')
    linha, cols = _cabecalho(wb[ABA])
    ano = next((c.column for c in wb[ABA][linha] if str(c.value or "").strip().lower() == "ano"), None)
    return linha + 1, {k: num_para_col(v) for k, v in cols.items()}, num_para_col(ano) if ano else None


def validar_template(dados: bytes):
    Planilha(dados)
    _colunas(_abrir(dados))


def _caminho_rels(parte):
    pasta, nome = parte.rsplit("/", 1)
    return f"{pasta}/_rels/{nome}.rels"


def _trocar_hiperlinks(pl, links):
    """Substitui todos os hiperlinks da aba de registros por `links` ({célula: url})."""
    parte = pl.aba(ABA)["parte"]
    xml = pl.xml_aba(ABA)
    xml = re.sub(r"<hyperlinks>.*?</hyperlinks>|<hyperlinks\s*/>", "", xml, flags=re.S)
    caminho = _caminho_rels(parte)
    rels = pl.partes.get(caminho, b"").decode("utf-8") or (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'
    )
    rels = re.sub(r'<Relationship\b[^>]*?Type="%s"[^>]*?/>' % re.escape(_REL_HIPERLINK), "", rels)
    novos_rels, itens = [], []
    for i, (ref, url) in enumerate(links.items(), 1):
        rid = f"rIdReg{i}"
        novos_rels.append(f'<Relationship Id="{rid}" Type="{_REL_HIPERLINK}" Target={quoteattr(url)} TargetMode="External"/>')
        itens.append(f'<hyperlink ref="{ref}" r:id="{rid}"/>')
    pl.partes[caminho] = rels.replace("</Relationships>", "".join(novos_rels) + "</Relationships>").encode("utf-8")
    if itens:
        # <hyperlinks> vem antes destes elementos na ordem do esquema da planilha.
        posterior = re.search(
            r"<(printOptions|pageMargins|pageSetup|headerFooter|rowBreaks|colBreaks|customProperties|cellWatches|"
            r"ignoredErrors|smartTags|drawing|legacyDrawing|picture|oleObjects|controls|webPublishItems|tableParts|extLst)\b",
            xml[xml.index("</sheetData>"):],
        )
        pos = xml.index("</sheetData>") + posterior.start() if posterior else xml.rindex("</worksheet>")
        xml = xml[:pos] + "<hyperlinks>" + "".join(itens) + "</hyperlinks>" + xml[pos:]
        raiz = re.search(r"<worksheet\b[^>]*>", xml)
        if "xmlns:r=" not in raiz.group(0):
            xml = xml[:raiz.end() - 1] + f' xmlns:r="{_NS_REL}"' + xml[raiz.end() - 1:]
    pl._txt[parte] = xml


def _remover_formulas(pl, colunas, inicio):
    """Tira fórmulas digitadas nas colunas de dados (ex.: =EOMONTH): a linha passa a ser de outro registro."""
    xml = pl.xml_aba(ABA)

    def limpa(m):
        col, linha, attrs, inner = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        if col not in colunas or linha < inicio or not re.search(r"<f\b", inner):
            return m.group(0)
        attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
        return f'<c r="{col}{linha}"{attrs}/>'

    pl._txt[pl.aba(ABA)["parte"]] = re.sub(r'<c r="([A-Z]+)(\d+)"([^>]*?)(?<!/)>(.*?)</c>', limpa, xml, flags=re.S)


def _formatar_datas(pl, ws, colunas_data, celulas, inicio):
    """Garante formato de data nas células preenchidas cujo estilo no template não era de data."""
    padrao = None
    for col in colunas_data:
        for n in range(inicio, ws.max_row + 1):
            if is_date_format(ws[f"{col}{n}"].number_format):
                padrao = pl.celula_info(ABA, n, col)[0]
                break
        if padrao:
            break
    if not padrao:
        return
    alvo = {ref for ref in celulas if not is_date_format(ws[ref].number_format)}
    if alvo:
        xml = re.sub(
            r'<c r="([A-Z]+\d+)"(?: s="\d+")?',
            lambda m: f'<c r="{m.group(1)}" s="{padrao}"' if m.group(1) in alvo else m.group(0),
            pl.xml_aba(ABA),
        )
        pl._txt[pl.aba(ABA)["parte"]] = xml


def _corrigir_faixas(pl, ultima_linha):
    """Estende referências limitadas à aba de registros (ex.: $G$5:$G36) até a última linha usada."""
    padrao = re.compile(r"((?:'|&apos;)%s(?:'|&apos;)!\$?[A-Z]+\$?5:\$?[A-Z]+\$?)(\d+)" % re.escape(ABA))
    for aba in pl.abas:
        if aba["nome"] == ABA:
            continue
        xml = pl.xml_aba(aba["nome"])
        novo = padrao.sub(lambda m: m.group(1) + str(max(int(m.group(2)), ultima_linha)), xml)
        if novo != xml:
            pl._txt[aba["parte"]] = novo


def linhas_da_planilha(registros):
    """Valores de cada registro, na ordem do controle (data de abertura)."""
    for reg in registros:
        valores = valores_do_registro(reg)
        valores["numero"] = reg.numero
        valores["tipo"] = ROTULO_TIPO[reg.tipo]
        valores["situacao"] = reg.status_rotulo
        if not valores["responsaveis_texto"]:
            valores["responsaveis_texto"] = " / ".join(c.nome_completo for c in reg.responsaveis.all())
        yield reg, valores


def gerar(template, registros) -> bytes:
    dados = base64.b64decode(template.arquivo_base64 or "")
    if not dados:
        raise ErroPlanilha("O template não tem arquivo.")
    pl = Planilha(dados)
    wb = _abrir(dados)
    inicio, cols, col_ano = _colunas(wb)
    valores_linhas, links, datas = {}, {}, []
    for n, (reg, v) in enumerate(linhas_da_planilha(registros), inicio):
        linha = {}
        for campo, col in cols.items():
            if campo == "link":
                texto = v["link_rotulo"] or v["link"]
                if texto:
                    linha[col] = texto
                if v["link"]:
                    links[f"{col}{n}"] = v["link"]
            elif campo in CAMPOS_DATA:
                if v[campo]:
                    linha[col] = serial_data(date.fromisoformat(v[campo]))
                    datas.append(f"{col}{n}")
            elif v[campo]:
                linha[col] = v[campo]
        if col_ano and v["data_abertura"]:
            linha[col_ano] = int(v["data_abertura"][:4])
        valores_linhas[n] = linha

    estilos = {col: pl.celula_info(ABA, inicio, col)[0] for col in cols.values()}
    _remover_formulas(pl, set(cols.values()), inicio)
    # A coluna "Ano" mantém a fórmula do template; o valor só entra onde não houver fórmula.
    pl.escrever_aba(ABA, inicio, cols.values(), valores_linhas, estilos)
    _formatar_datas(pl, wb[ABA], [cols[c] for c in CAMPOS_DATA], datas, inicio)
    pl.limpar_filtros(ABA)
    _trocar_hiperlinks(pl, links)
    if template.corrigir_faixas:
        _corrigir_faixas(pl, max(valores_linhas, default=inicio))
    return pl.salvar()
