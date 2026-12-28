"""Prévia e gravação dos formulários FOR.071, FOR.134, FOR.135, FOR.137, A3, MOC e 8D.

Mesmas regras do FOR.164: célula vazia não apaga; o que já está no Calibra e difere do arquivo (sem ter vindo
da última troca) é conflito e só muda se escolhido; ações do Calibra ausentes no arquivo são mantidas.
"""
import json
from datetime import date

from django.db import transaction
from django.utils import timezone

from organization.models import Unidade
from registros import formularios, numeracao, outros, plano
from registros.importacao import ErroImportacao, mapa_colaboradores, norm, vincular_responsaveis
from registros.models import DetalheRNC, ImportacaoRegistro, RegistroQualidade as R
from shared.ocorrencias import invalidar_counts

JSONS = ("ishikawa", "porques", "brainstorming", "pareto")


def _texto(valor):
    """Forma comparável de um valor (os das ferramentas de causa raiz são estruturas)."""
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, sort_keys=True, ensure_ascii=False) if valor else ""
    return (valor or "").replace("\r\n", "\n").strip()


def legivel(valor):
    if isinstance(valor, dict) and any(isinstance(v, dict) for v in valor.values()):
        return f"{len(valor)} resposta(s)"
    if isinstance(valor, dict):
        return "; ".join(f"{v}" for v in valor.values() if v)
    if isinstance(valor, list) and valor and isinstance(valor[0], list):  # Pareto
        return "; ".join(f"{causa} ({total})" for causa, total in valor)
    if isinstance(valor, list):
        return "; ".join(b.get("causa") or b.get("problema") or "análise" for b in valor)
    return valor or ""


def valores_atuais(registro, formulario="FOR071"):
    if formulario in outros.FICHAS:
        dados = outros.ficha_do(registro).dados
        out = {c.chave: dados.get(c.chave, "") for c in outros.campos_da_ficha(formulario)}
        out.update(unidade=registro.unidade.nome, data_abertura=registro.data_abertura.isoformat())
        for campo in outros.DO_REGISTRO_COMPARADOS.get(formulario, ()):
            valor = getattr(registro, campo)
            out[campo] = (valor.isoformat() if valor else "") if campo.startswith("data_") else valor
        if formulario == "FOR106":
            out["d1_declaracao"] = out["d1_declaracao"] or registro.descricao  # é o que sai no formulário
        if formulario == "FOR114":
            detalhe = getattr(registro, "rnc", None) or DetalheRNC()
            out.update({campo: getattr(detalhe, campo) for campo in JSONS})
        if formulario in outros.COM_CHECKLIST:
            out["checklist"] = dados.get("checklist", {})
        return out
    detalhe = getattr(registro, "rnc", None) or DetalheRNC()
    out = {}
    for campo in formularios.CAMPOS_REGISTRO:
        if campo == "unidade":
            out[campo] = registro.unidade.nome
        elif campo.startswith("data_"):
            d = getattr(registro, campo)
            out[campo] = d.isoformat() if d else ""
        else:
            out[campo] = getattr(registro, campo)
    for campo in [*formularios.CAMPOS_DETALHE, *JSONS]:
        out[campo] = getattr(detalhe, campo)
    return out


def numero_sugerido(lido):
    """Número quando o arquivo não se contradiz; senão "" (o usuário decide)."""
    interno, arquivo = lido["numero_interno"], lido["numero_arquivo"]
    if interno and arquivo and interno.split("-", 1)[1] != arquivo.split("-", 1)[1]:
        return ""
    return interno or arquivo


def _casar(lidas, existentes):
    """Liga cada ação do arquivo a uma do Calibra: identificador, depois número + descrição, depois descrição."""
    por_id = {a.pk: (a, c) for a, c in existentes}
    livres = dict(por_id)
    pares = [None] * len(lidas)
    for i, item in enumerate(lidas):
        if item["id"] in livres:
            pares[i] = (livres.pop(item["id"]), False)
    for exigir_numero in (True, False):
        for i, item in enumerate(lidas):
            if pares[i]:
                continue
            for pk, (a, c) in livres.items():
                if norm(a.descricao) == norm(item["descricao"]) and (not exigir_numero or str(c.numero) == item["numero"]):
                    pares[i] = (livres.pop(pk), False)
                    break
    for i, item in enumerate(lidas):  # mesmo número, texto diferente: a prévia pergunta
        if pares[i]:
            continue
        for pk, (a, c) in livres.items():
            if str(c.numero) == (item["numero"] or item.get("posicao")):
                pares[i] = (livres.pop(pk), True)
                break
    return pares


class Contexto:
    """Dados do banco para comparar vários arquivos de uma vez (a fila): em vez de consultar por arquivo."""

    def __init__(self, registros, acoes, codigos_unidade):
        self.registros, self.acoes, self.codigos_unidade = registros, acoes, codigos_unidade


def carregar_contexto(importacoes):
    """Registros (com unidade, RNC e ficha), ações e códigos de unidade dos arquivos pendentes, em poucas consultas."""
    numeros = {numero_sugerido(i.dados) for i in importacoes} - {""}
    registros = {r.numero: r for r in R.objects.filter(numero__in=numeros).select_related("unidade", "rnc", "ficha")}
    acoes = plano.acoes_brutas([r.pk for r in registros.values()])
    codigos = {c.casefold() for c in Unidade.objects.values_list("codigo", flat=True)}
    return Contexto(registros, acoes, codigos)


def comparar(lido, numero, contexto=None):
    """Prévia: {registro, novo, mudancas, acoes, erro}. Com `contexto` (carregar_contexto) não consulta por arquivo."""
    res = {"numero": numero, "novo": False, "erro": "", "mudancas": [], "acoes": []}
    partes = numeracao.interpretar(numero)
    if not partes:
        res["erro"] = "Informe o número do registro no padrão TIPO-UNIDADE-NNN/AAAA."
        return res
    tipo = numeracao.PREFIXOS.get(partes[0])
    if not tipo:
        res["erro"] = "Prefixo do número não reconhecido."
        return res
    esperado = formularios.TIPO_DO_FORM.get(lido["formulario"])
    if esperado and tipo != esperado:
        codigo = lido["formulario"].replace("FOR", "FOR.")
        res["erro"] = f"O {codigo} só pode ser importado em um registro de {dict(R.TIPOS)[esperado]}."
        return res
    if contexto is not None:
        reg = contexto.registros.get(numero)
    else:
        reg = R.objects.filter(numero=numero).select_related("unidade").first()
    campos = lido["campos"]
    if reg is None:
        res["novo"] = True
        existe_unidade = (partes[1].casefold() in contexto.codigos_unidade if contexto is not None
                          else Unidade.objects.filter(codigo__iexact=partes[1]).exists())
        if not (campos.get("unidade") or existe_unidade):
            res["erro"] = "O registro não existe e o arquivo não identifica a unidade. Cadastre-o antes."
            return res
    atual = valores_atuais(reg, lido["formulario"]) if reg else {}
    base = (reg.sincronia_formulario if reg else None) or {}
    for campo, novo in campos.items():
        antigo = atual.get(campo, "")
        if campo == "checklist" and novo:
            novo = {**(antigo or {}), **novo}  # resposta ausente no arquivo não apaga a do Calibra
        if not _texto(novo) or _texto(novo) == _texto(antigo):
            continue
        if campo == "unidade" and (norm(novo) == norm(antigo) or reg):
            continue  # a unidade do registro existente vem do FOR.164
        if campo == "origem" and "Outros" in novo and antigo and antigo not in ("Outros",):
            if antigo in ("Manutenção", "Pesq. Satis. Cliente", "Rx Referential"):
                continue  # origens que o FOR.071 não tem saem como "Outros"
        ultimo = base.get(campo)
        if ultimo is not None and _texto(novo) == _texto(ultimo):
            continue
        conflito = bool(_texto(antigo)) and (ultimo is None or _texto(antigo) != _texto(ultimo))
        res["mudancas"].append({
            "campo": campo, "rotulo": formularios.rotulo(campo), "de": legivel(antigo), "para": legivel(novo),
            "conflito": conflito,
        })
    if not reg:
        existentes = []
    elif contexto is not None:
        existentes = plano.acoes_do_registro(reg, contexto.acoes.get(reg.pk, []))
    else:
        existentes = plano.acoes_do_registro(reg)
    for i, (item, par) in enumerate(zip(lido["acoes"], _casar(lido["acoes"], existentes))):
        linha = {"indice": i, "numero": item["numero"] or item.get("posicao", ""), "descricao": item["descricao"], "mudancas": []}
        if par is None:
            linha.update(acao="nova", id=0, duvida=False)
        else:
            (a, c), duvida = par
            v = plano.valores(a, c)
            sinc = c.sincronia or {}
            for campo in plano.CAMPOS:
                novo, antigo = item[campo], v[campo]
                if not novo or _texto(novo) == _texto(antigo):
                    continue
                if campo == "status" and antigo == plano.SITUACAO_ROTULO["ATRASADA"] and novo == plano.SITUACAO_ROTULO.get(c.situacao):
                    continue  # "Atrasada" é calculado
                if campo == "prazo_inicial" and lido["formulario"] == "MOC" and novo == v["prazo"]:
                    continue  # o MOC tem um só "Quando": sai o prazo atual
                if campo == "classificacao" and lido["formulario"] == "FOR106" and not antigo and novo == "Corretiva":
                    continue  # ação sem classificação sai no D5; não é uma mudança feita no arquivo
                ultimo = sinc.get(campo)
                if ultimo is not None and _texto(novo) == _texto(ultimo):
                    continue
                conflito = ultimo is not None and _texto(antigo) != _texto(ultimo)
                linha["mudancas"].append({
                    "campo": campo, "rotulo": plano.ROTULOS[campo], "de": antigo, "para": novo, "conflito": conflito,
                })
            linha.update(acao="alterar" if linha["mudancas"] else "igual", id=a.pk, duvida=duvida)
        res["acoes"].append(linha)
    return res


def precisa_revisar(lido, previa):
    """Há algo que exige decisão do usuário?"""
    return bool(
        previa["erro"]
        or previa["novo"]  # pode ser um número escrito errado: só entra depois de visto
        or any(m["conflito"] for m in previa["mudancas"])
        or any(a["duvida"] or any(m["conflito"] for m in a["mudancas"]) for a in previa["acoes"])
        or (lido["numero_interno"] and lido["numero_arquivo"] and not numero_sugerido(lido))
    )


def decisao_estrutural(lido, previa):
    """Dúvida que não dá para resolver sozinho (número ou ação); conflito de campo não conta."""
    return bool(previa["erro"] or previa["novo"] or any(a["duvida"] for a in previa["acoes"]))


def criar_previa(dados: bytes, nome_arquivo: str, user) -> ImportacaoRegistro:
    lido = formularios.ler(dados, nome_arquivo)
    return ImportacaoRegistro.objects.create(
        nome_arquivo=nome_arquivo[:255], formulario=lido["formulario"], dados=lido, enviado_por=user,
    )


def _unidade_do_registro(numero, nome):
    sigla = numeracao.interpretar(numero)[1]
    for u in Unidade.objects.all():
        if (nome and norm(u.nome) == norm(nome)) or u.codigo.strip().upper() == sigla:
            return u
    return Unidade.objects.create(nome=nome, codigo=sigla)


@transaction.atomic
def aplicar(importacao, numero, user, conflitos=(), todos_do_arquivo=False, como_novas=()) -> str:
    """Grava a prévia no registro `numero`. `conflitos`: "campo" ou "<índice da ação>|campo" a usar do arquivo."""
    importacao = ImportacaoRegistro.objects.select_for_update().get(pk=importacao.pk)
    if importacao.situacao != ImportacaoRegistro.PREVIA:
        raise ErroImportacao("Esta importação já foi aplicada.")
    lido = importacao.dados
    numero = numeracao.normalizar(numero)
    previa = comparar(lido, numero)
    if previa["erro"]:
        raise ErroImportacao(previa["erro"])
    campos = lido["campos"]
    reg = R.objects.filter(numero=numero).select_related("unidade").first()
    colaboradores = mapa_colaboradores()
    if reg is None:
        revisao = lido["formulario"] == "FOR135"  # a descrição não é o problema da primeira ação do plano
        titulo = " - ".join(filter(None, ["Revisão Gerencial", campos.get("periodo")])) if revisao else ""
        reg = R(
            numero=numero, tipo=numeracao.PREFIXOS[numeracao.interpretar(numero)[0]], criado_por=user,
            unidade=_unidade_do_registro(numero, campos.get("unidade", "")),
            descricao=titulo or campos.get("descricao") or campos.get("d1_declaracao") or campos.get("situacao_projetada") or campos.get("justificativa") or (lido["acoes"][0]["problema"] if lido["acoes"] else "") or lido["area"] or numero,
        )
        if campos.get("data_abertura"):
            reg.data_abertura = date.fromisoformat(campos["data_abertura"])
        reg.save()
    detalhe = getattr(reg, "rnc", None) or DetalheRNC(registro=reg)
    ficha = outros.ficha_do(reg) if lido["formulario"] in outros.FICHAS else None
    mudou_responsavel = mudou_ferramenta = False
    if previa["novo"] and ficha is not None:
        reg.responsaveis_texto = (campos.get("a3_lider") or campos.get("moc_responsavel")
                                   or campos.get("representante") or campos.get("d2_lider") or "")[:300]
        mudou_responsavel = bool(reg.responsaveis_texto)
    for m in previa["mudancas"]:
        campo = m["campo"]
        if m["conflito"] and not (todos_do_arquivo or campo in conflitos):
            continue
        valor = campos[campo]
        if campo == "unidade":
            continue
        if ficha is not None:
            if campo == "data_abertura":
                reg.data_abertura = date.fromisoformat(valor)
            elif campo in outros.DO_REGISTRO_COMPARADOS.get(lido["formulario"], ()):
                setattr(reg, campo, date.fromisoformat(valor) if campo.startswith("data_") else valor)
            elif campo in JSONS:
                setattr(detalhe, campo, valor)
                mudou_ferramenta = True
            elif campo == "checklist":
                ficha.dados["checklist"] = {**ficha.dados.get("checklist", {}), **valor}
            else:
                ficha.dados[campo] = valor
        elif campo in formularios.CAMPOS_REGISTRO:
            setattr(reg, campo, date.fromisoformat(valor) if campo.startswith("data_") else valor)
            mudou_responsavel = mudou_responsavel or campo == "responsaveis_texto"
        else:
            setattr(detalhe, campo, valor)
    if lido["formulario"] == "FOR071" or mudou_ferramenta:
        detalhe.save()
    if ficha is not None:
        ficha.save()
    if lido["formulario"] != "FOR134":
        reg.sincronia_formulario = {**(reg.sincronia_formulario or {}), **{k: v for k, v in campos.items() if v}}
    reg.save()
    if mudou_responsavel:
        reg.responsaveis_texto = reg.responsaveis_texto[:300]
        vincular_responsaveis(reg, reg.responsaveis_texto, colaboradores)

    atuais = {a.pk: (a, c) for a, c in plano.acoes_do_registro(reg)}
    novas = alteradas = 0
    for linha in previa["acoes"]:
        item = lido["acoes"][linha["indice"]]
        como_nova = linha["acao"] == "nova" or str(linha["indice"]) in como_novas
        if como_nova:
            a, c = plano.gravar(reg, None, None, {k: item[k] for k in plano.CAMPOS if item[k]}, user, colaboradores)
            novas += 1
        else:
            a, c = atuais[linha["id"]]
            mudar = {
                m["campo"]: item[m["campo"]] for m in linha["mudancas"]
                if not m["conflito"] or todos_do_arquivo or f"{linha['indice']}|{m['campo']}" in conflitos
            }
            if lido["formulario"] == "MOC" and "prazo_inicial" in mudar:
                mudar["prazo"] = mudar.pop("prazo_inicial")
            if mudar:
                a, c = plano.gravar(reg, a, c, mudar, user, colaboradores)
                alteradas += 1
            elif c.pk is None:
                c.acao = a
        c.sincronia = {**(c.sincronia or {}), **{k: item[k] for k in plano.CAMPOS if item[k]}}
        c.save()
    importacao.situacao, importacao.aplicado_em = ImportacaoRegistro.APLICADA, timezone.now()
    importacao.resultado = {"numero": reg.numero, "criados": int(previa["novo"]), "alterados": len(previa["mudancas"]),
                            "acoes_novas": novas, "acoes_alteradas": alteradas}
    importacao.save(update_fields=["situacao", "aplicado_em", "resultado"])
    invalidar_counts(user)
    return reg.numero


def marcar_troca(registro, formulario):
    """Depois de gerar um formulário: o que saiu passa a ser a base para detectar conflitos."""
    if formulario != "FOR134":
        registro.sincronia_formulario = {k: v for k, v in valores_atuais(registro, formulario).items() if v}
        registro.save(update_fields=["sincronia_formulario"])
    for a, c in plano.acoes_do_registro(registro):
        c.acao = a
        c.sincronia = {k: v for k, v in plano.valores(a, c).items() if v}
        c.save()


__all__ = ["criar_previa", "comparar", "aplicar", "precisa_revisar", "numero_sugerido", "marcar_troca"]
