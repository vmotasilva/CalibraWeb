"""Importação do FOR.164: lê a aba "Controle Anual", monta a prévia e grava só o que for confirmado.

Regras (docs/PLANO_CONTROLE_REGISTROS.md):
- célula vazia não apaga dado existente;
- campo que só mudou no Calibra desde a última troca é mantido;
- campo que mudou nos dois lados é conflito: fica o do Calibra, salvo escolha do usuário.
"""
import io
import re
import unicodedata
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from organization.models import Unidade
from registros import numeracao
from registros.models import ImportacaoRegistro, NomeResponsavel, RegistroQualidade as R, ResponsavelExterno
from rh.models import Colaborador

ABA = "Controle Anual"
COLUNAS = {  # campo -> textos aceitos no cabeçalho
    "data_abertura": ("data de abertura",),
    "unidade": ("unidade",),
    "numero": ("n do registro", "no do registro", "numero do registro"),
    "tipo": ("tipo de solucao",),
    "origem": ("origem do problema",),
    "descricao": ("descricao da nc e ou melhoria",),
    "causa_raiz": ("causa raiz",),
    "responsaveis_texto": ("responsavel",),
    "observacao": ("observacao se necessario", "observacao"),
    "link": ("link do registro",),
    "data_prevista": ("data de fechamento programada",),
    "data_fechamento": ("data fechamento", "data de fechamento"),
    "situacao": ("status",),
}
CAMPOS = [
    "tipo", "unidade", "data_abertura", "origem", "descricao", "causa_raiz", "responsaveis_texto",
    "observacao", "link", "link_rotulo", "data_prevista", "data_fechamento", "situacao",
]
ROTULOS = {
    "tipo": "Tipo de solução", "unidade": "Unidade", "data_abertura": "Data de abertura", "origem": "Origem",
    "descricao": "Descrição", "causa_raiz": "Causa raiz", "responsaveis_texto": "Responsável",
    "observacao": "Observação", "link": "Link", "link_rotulo": "Nome do arquivo",
    "data_prevista": "Fechamento programado", "data_fechamento": "Data de fechamento", "situacao": "Status",
}
DATAS = ("data_abertura", "data_prevista", "data_fechamento")


class ErroImportacao(Exception):
    pass


def norm(texto):
    texto = unicodedata.normalize("NFKD", str(texto or "").replace("º", "o"))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def _texto(v):
    if v is None:
        return ""
    return str(v).replace("\r\n", "\n").strip()


def _data(v):
    """(data ISO ou "", aviso)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return "", ""
    if isinstance(v, datetime):
        return v.date().isoformat(), ""
    if isinstance(v, date):
        return v.isoformat(), ""
    bruto = str(v).strip()
    try:
        return datetime.strptime(bruto, "%d/%m/%Y").date().isoformat(), f"Data digitada como texto ({bruto})."
    except ValueError:
        return "", f"Data não reconhecida: {bruto!r}."


def _cabecalho(ws):
    for linha in range(1, 16):
        achados = {}
        for cel in ws[linha]:
            titulo = norm(cel.value)
            for campo, aceitos in COLUNAS.items():
                if titulo in aceitos:
                    achados.setdefault(campo, cel.column)
        if {"numero", "data_abertura", "descricao", "situacao"} <= set(achados):
            faltando = [c for c in COLUNAS if c not in achados]
            if faltando:
                raise ErroImportacao("Colunas não encontradas: " + ", ".join(ROTULOS.get(c, c) for c in faltando) + ".")
            return linha, achados
    raise ErroImportacao('Cabeçalho do controle não encontrado na aba "Controle Anual".')


def _tipo(texto, prefixo):
    if prefixo in ("MOC",):
        return "MOC"
    por_nome = {norm(rotulo): valor for valor, rotulo in R.TIPOS}
    return por_nome.get(norm(texto)) or numeracao.PREFIXOS.get(prefixo, "")


def ler(dados: bytes):
    """Lê o arquivo e devolve [{linha, numero, valores, avisos, erro}]."""
    try:
        wb = load_workbook(io.BytesIO(dados), data_only=True)
    except Exception:
        raise ErroImportacao("O arquivo enviado não é uma planilha .xlsx válida.")
    if ABA not in wb.sheetnames:
        raise ErroImportacao(f'A aba "{ABA}" não existe no arquivo.')
    ws = wb[ABA]
    linha_cab, cols = _cabecalho(ws)
    hoje = timezone.localdate().isoformat()
    linhas, vistos = [], {}
    for n in range(linha_cab + 1, ws.max_row + 1):
        bruto = {campo: ws.cell(n, col).value for campo, col in cols.items()}
        if not _texto(bruto["numero"]) and not _texto(bruto["descricao"]):
            continue
        avisos, erro = [], ""
        numero = numeracao.normalizar(bruto["numero"])
        partes = numeracao.interpretar(numero)
        valores = {c: _texto(bruto[c]) for c in ("unidade", "origem", "descricao", "causa_raiz", "responsaveis_texto", "observacao")}
        for campo in DATAS:
            valores[campo], aviso = _data(bruto[campo])
            if aviso:
                avisos.append(f"{ROTULOS[campo]}: {aviso}")
        valores["tipo"] = _tipo(bruto["tipo"], partes[0] if partes else "")

        celula_link = ws.cell(n, cols["link"])
        alvo = celula_link.hyperlink.target if celula_link.hyperlink else ""
        rotulo = _texto(bruto["link"])
        if not alvo and rotulo.lower().startswith(("http://", "https://")):
            alvo = rotulo
        valores["link"] = alvo if str(alvo).lower().startswith(("http://", "https://")) and len(alvo) <= 2000 else ""
        valores["link_rotulo"] = "" if rotulo == valores["link"] else rotulo[:300]

        status = norm(bruto["situacao"])
        valores["situacao"] = {
            "concluido": R.CONCLUIDO, "cancelado": R.CANCELADO, "em andamento": R.EM_ANDAMENTO, "atrasado": R.EM_ANDAMENTO,
        }.get(status, "")
        if not valores["situacao"]:
            avisos.append(f"Status não reconhecido ({_texto(bruto['situacao']) or 'vazio'}).")

        vencido = valores["data_prevista"] and valores["data_prevista"] < hoje
        if status == "em andamento" and vencido:
            avisos.append("Prazo vencido: aparecerá como Atrasado.")
        if status == "atrasado" and not vencido:
            avisos.append('Marcado "Atrasado", mas o prazo não venceu: ficará Em andamento.')
        if valores["situacao"] == R.CONCLUIDO and not valores["data_fechamento"]:
            avisos.append("Concluído sem data de fechamento.")
        if valores["data_prevista"] and valores["data_abertura"] and valores["data_prevista"] < valores["data_abertura"]:
            avisos.append("Fechamento programado anterior à abertura.")
        if not partes:
            avisos.append("Número fora do padrão TIPO-UNIDADE-NNN/AAAA.")
        elif valores["data_abertura"] and str(partes[3]) != valores["data_abertura"][:4]:
            avisos.append(f"Ano do número ({partes[3]}) diferente do ano de abertura.")

        if not numero:
            erro = "Linha sem número de registro."
        elif len(numero) > 40:
            erro = "Número de registro muito longo."
        elif numero in vistos:
            erro = f"Número repetido no arquivo (linha {vistos[numero]})."
        elif not valores["tipo"]:
            erro = "Tipo de solução não reconhecido."
        elif not valores["unidade"]:
            erro = "Unidade não informada."
        elif len(valores["unidade"]) > 150:
            erro = "Nome da unidade muito longo."
        valores["origem"] = valores["origem"][:60]
        valores["responsaveis_texto"] = valores["responsaveis_texto"][:300]
        vistos.setdefault(numero, n)
        linhas.append({"linha": n, "numero": numero, "valores": valores, "avisos": avisos, "erro": erro})
    if not linhas:
        raise ErroImportacao("Nenhum registro encontrado na planilha.")
    return linhas


def valores_do_registro(reg):
    """Valores do registro no mesmo formato (texto) usado na planilha."""
    out = {}
    for campo in CAMPOS:
        if campo == "unidade":
            out[campo] = reg.unidade.nome
        elif campo in DATAS:
            d = getattr(reg, campo)
            out[campo] = d.isoformat() if d else ""
        else:
            out[campo] = _texto(getattr(reg, campo))
    return out


def comparar(linhas):
    """Completa cada linha com a ação (novo/alterar/igual/erro) e as mudanças campo a campo."""
    existentes = {
        r.numero: r for r in R.objects.filter(numero__in=[l["numero"] for l in linhas]).select_related("unidade")
    }
    for item in linhas:
        item["mudancas"] = []
        if item["erro"]:
            item["acao"] = "erro"
            continue
        reg = existentes.get(item["numero"])
        if reg is None:
            item["acao"] = "novo"
            continue
        atual, base = valores_do_registro(reg), reg.sincronia or {}
        for campo in CAMPOS:
            novo = item["valores"].get(campo, "")
            antigo = atual[campo]
            if novo == "" or novo == antigo or (campo == "unidade" and norm(novo) == norm(antigo)):
                continue
            if campo == "tipo" and antigo == "MOC" and novo == "GESTAO_MUDANCA":
                continue  # o FOR.164 não tem o tipo MOC: sai como Gestão de Mudança
            ultimo = base.get(campo)
            if ultimo is not None and novo == ultimo:
                continue  # só o Calibra mudou desde a última troca
            conflito = ultimo is not None and antigo != ultimo
            item["mudancas"].append({"campo": campo, "rotulo": ROTULOS[campo], "de": antigo, "para": novo, "conflito": conflito})
        item["acao"] = "alterar" if item["mudancas"] else "igual"
    return linhas


def criar_previa(dados: bytes, nome_arquivo: str, user) -> ImportacaoRegistro:
    linhas = comparar(ler(dados))
    return ImportacaoRegistro.objects.create(nome_arquivo=nome_arquivo[:255], dados={"linhas": linhas}, enviado_por=user)


def nomes_de(texto):
    """Os nomes de um campo "Quem" ou "Responsáveis" ("Ana/Bia", "Ana e Bia")."""
    return [n.strip() for n in re.split(r"[/;,+&\n]| e ", texto or "") if norm(n)]


def mapa_colaboradores():
    """nome normalizado -> ids. Nome completo ou primeiro + último (sem ambiguidade) e os vínculos feitos na tela."""
    mapa, repetidos = {}, set()
    for pk, nome in Colaborador.objects.values_list("pk", "nome_completo"):
        partes = norm(nome).split()
        if not partes:
            continue
        for chave in {" ".join(partes), f"{partes[0]} {partes[-1]}"}:
            if chave in mapa and mapa[chave] != (pk,):
                repetidos.add(chave)
            mapa[chave] = (pk,)
    mapa = {k: v for k, v in mapa.items() if k not in repetidos}
    vinculos = {}
    for chave, pk in NomeResponsavel.objects.values_list("chave", "colaboradores"):
        vinculos.setdefault(chave, []).extend([pk] if pk else [])
    mapa.update({chave: tuple(ids) for chave, ids in vinculos.items()})  # vazio: não é um colaborador
    for chave in ResponsavelExterno.objects.values_list("chave", flat=True):
        mapa.setdefault(chave, ())
    return mapa


def mapa_externos():
    """nome normalizado -> nomes das pessoas externas e empresas a que ele se refere."""
    mapa = {}
    for chave, nome in NomeResponsavel.objects.exclude(externos=None).values_list("chave", "externos__nome"):
        mapa.setdefault(chave, []).append(nome)
    for chave, nome in ResponsavelExterno.objects.values_list("chave", "nome"):
        mapa.setdefault(chave, [nome])
    return mapa


def ids_dos_nomes(texto, mapa):
    return {pk for nome in nomes_de(texto) for pk in mapa.get(norm(nome), ())}


def vincular_responsaveis(reg, texto, mapa):
    reg.responsaveis.set(ids_dos_nomes(texto, mapa))


def _unidade(nome, cache):
    chave = norm(nome)
    if chave not in cache:
        cache[chave] = Unidade.objects.create(nome=nome)
    return cache[chave]


def _preencher_sigla(reg):
    """Sem sigla na unidade não há numeração automática: usa a que veio no número do registro."""
    partes = numeracao.interpretar(reg.numero)
    if partes and not reg.unidade.codigo.strip():
        reg.unidade.codigo = partes[1]
        reg.unidade.save(update_fields=["codigo"])


def unidades_novas(linhas):
    conhecidas = {norm(n) for n in Unidade.objects.values_list("nome", flat=True)}
    return sorted({l["valores"]["unidade"] for l in linhas if not l["erro"] and norm(l["valores"]["unidade"]) not in conhecidas})


def _atribuir(reg, campo, valor, unidades):
    if campo == "unidade":
        reg.unidade = _unidade(valor, unidades)
    elif campo in DATAS:
        setattr(reg, campo, date.fromisoformat(valor) if valor else None)
    else:
        setattr(reg, campo, valor)


@transaction.atomic
def aplicar(importacao: ImportacaoRegistro, conflitos_aceitos, user) -> dict:
    """Grava a prévia. `conflitos_aceitos`: {"<numero>|<campo>"} para usar o valor do arquivo."""
    importacao = ImportacaoRegistro.objects.select_for_update().get(pk=importacao.pk)
    if importacao.situacao != ImportacaoRegistro.PREVIA:
        raise ErroImportacao("Esta importação já foi aplicada.")
    # Recompara na hora de gravar: o Calibra pode ter mudado desde a prévia.
    linhas = comparar(importacao.dados["linhas"])
    unidades = {norm(u.nome): u for u in Unidade.objects.all()}
    colaboradores = mapa_colaboradores()
    res = {"criados": 0, "alterados": 0, "iguais": 0, "ignorados": 0, "conflitos_mantidos": 0}
    for item in linhas:
        valores = item["valores"]
        if item["acao"] == "erro":
            res["ignorados"] += 1
            continue
        if item["acao"] == "novo":
            reg = R(numero=item["numero"], criado_por=user)
            for campo in CAMPOS:
                if campo == "data_abertura" and not valores[campo]:
                    continue
                _atribuir(reg, campo, valores[campo] or ("" if campo not in ("situacao",) else R.EM_ANDAMENTO), unidades)
            _preencher_sigla(reg)
            reg.sincronia = valores
            reg.ordem = item["linha"]
            reg.save()
            vincular_responsaveis(reg, reg.responsaveis_texto, colaboradores)
            res["criados"] += 1
            continue
        reg = R.objects.select_related("unidade").get(numero=item["numero"])
        mudou = []
        for m in item["mudancas"]:
            if m["conflito"] and f"{item['numero']}|{m['campo']}" not in conflitos_aceitos:
                res["conflitos_mantidos"] += 1
                continue
            _atribuir(reg, m["campo"], m["para"], unidades)
            mudou.append(m["campo"])
        base = dict(reg.sincronia or {})
        base.update({c: v for c, v in valores.items() if v != ""})
        reg.sincronia = base
        reg.ordem = item["linha"]
        reg.save()
        if "responsaveis_texto" in mudou:
            vincular_responsaveis(reg, reg.responsaveis_texto, colaboradores)
        res["alterados" if mudou else "iguais"] += 1
    importacao.situacao, importacao.aplicado_em = ImportacaoRegistro.APLICADA, timezone.now()
    importacao.resultado = res
    importacao.save(update_fields=["situacao", "aplicado_em", "resultado"])
    return res
