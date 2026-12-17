# -*- coding: utf-8 -*-
"""
Controle de Treinamento (FOR.092) - template com campos definidos.

Fluxo:
  1. Marcar os campos do Calibra que devem constar na planilha (antes do upload);
  2. Enviar o arquivo base (e substituí-lo a cada revisão do formulário);
  3. Conferir a posição de cada campo (aba/coluna/célula) - detectada pelo cabeçalho;
  4. Extrair um período: todo treinamento cadastrado no Calibra entra na planilha.
"""

import base64
import json
import os
import re
from datetime import date, datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from procedures.models import TemplateDocumentoTreinamento
from procedures.template_cache import conteudo_base64
from procedures.services import controle_treinamento_service as svc

FUNCAO = 'CONTROLE_TREINAMENTO'
XLSX_CT = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


# ------------------------------------------------------------------ helpers --

def _template_atual():
    return (TemplateDocumentoTreinamento.objects.defer('arquivo_base64')
            .filter(funcao=FUNCAO, tipo_arquivo='xlsx')
            .order_by('-ativo', '-atualizado_em').first())


def _bytes_template(t):
    conteudo_b64 = conteudo_base64(t)
    if t and conteudo_b64:
        try:
            return base64.b64decode(conteudo_b64)
        except Exception:
            pass
    if t and t.arquivo:
        try:
            t.arquivo.open('rb')
            return t.arquivo.read()
        except Exception:
            return None
    return None


def _mapa(t, planilha=None):
    """Mapeamento do template. Enquanto ninguém personalizar a marcação, valem TODOS os campos do Calibra."""
    base = svc.mapeamento_vazio()
    if t and t.mapeamento_campos:
        base.update({k: v for k, v in t.mapeamento_campos.items() if k in base})
        base['opcoes'] = {**svc.OPCOES_PADRAO, **(base.get('opcoes') or {})}
    base['fixos'] = {**svc.FIXOS_PADRAO, **(base.get('fixos') or {})}   # padrões adotados; o que foi salvo na tela prevalece
    if not base.get('personalizado'):
        base['campos_marcados'] = svc.todos_os_campos()
    for b in svc.CATALOGO:
        base['campos_marcados'].setdefault(b, [])
    if planilha:  # completa, em memória, o que ainda não tem posição (cabeçalho -> coluna)
        svc.sugerir_mapeamento(planilha, base)
    return base


def _garantir_template(request):
    t = _template_atual()
    if not t:
        t = TemplateDocumentoTreinamento.objects.create(
            funcao=FUNCAO, codigo='FOR.092', nome='Controle de Treinamento', tipo_arquivo='xlsx',
            ativo=True, criado_por=request.user, mapeamento_campos=svc.mapeamento_vazio(),
            descricao='Template com campos definidos: extração de treinamentos por período.')
    return t


def _data(txt, padrao=None):
    try:
        return datetime.strptime((txt or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        return padrao


def _planilha(t):
    dados = _bytes_template(t)
    if not dados:
        return None
    try:
        return svc.Planilha(dados)
    except svc.ErroPlanilha:
        return None


def _colunas(planilha, aba, linha):
    if not planilha or not planilha.aba(aba or ''):
        return []
    return [{'col': c, 'texto': re.sub(r'\s+', ' ', t)}
            for c, t in sorted(planilha.linha(aba, int(linha)).items(), key=lambda kv: svc.col_para_num(kv[0]))]


# -------------------------------------------------------------------- páginas --

@login_required
def controle_config_view(request):
    t = _template_atual()

    if request.method == 'POST':
        acao = request.POST.get('acao')
        t = _garantir_template(request)
        planilha = _planilha(t)
        mapa = _mapa(t)

        if acao == 'salvar_campos':
            novos = {}
            for b, d in svc.CATALOGO.items():
                escolhidos = set(request.POST.getlist(f'campo__{b}'))
                novos[b] = [c['key'] for c in d['campos'] if c['key'] in escolhidos]
            mapa['campos_marcados'] = novos
            mapa['personalizado'] = True
            fmt = request.POST.get('cpf_formato', 'auto')
            mapa['opcoes']['cpf_formato'] = fmt if fmt in ('auto', 'numero', 'texto') else 'auto'
            for b in svc.CATALOGO:  # descarta posição de campo desmarcado
                cfg = mapa['blocos'].get(b, {})
                for grp in ('colunas', 'celulas'):
                    for k in list(cfg.get(grp, {})):
                        if k not in novos[b]:
                            cfg[grp].pop(k)
            if planilha:
                svc.sugerir_mapeamento(planilha, mapa)
            t.mapeamento_campos = mapa
            t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
            messages.success(request, 'Campos definidos salvos.' + (
                '' if planilha else ' Envie o arquivo base para definir a posição de cada campo.'))

        elif acao == 'salvar_fixos':
            for k in svc.FIXOS:
                mapa['fixos'][k] = request.POST.get(f'fixo__{k}', '').strip()
            mapa['opcoes']['completar_lacunas'] = request.POST.get('completar_lacunas') == 'on'
            modo = request.POST.get('banco_modo', 'mesclar')
            mapa['opcoes']['banco_modo'] = modo if modo in ('mesclar', 'substituir') else 'mesclar'
            t.mapeamento_campos = mapa
            t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
            messages.success(request, 'Valores fixos salvos.')

        elif acao == 'restaurar_fixos':
            mapa['fixos'] = dict(svc.FIXOS_PADRAO)
            t.mapeamento_campos = mapa
            t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
            messages.success(request, 'Valores fixos e padrões restaurados.')

        elif acao == 'marcar_todos':
            mapa['campos_marcados'] = svc.todos_os_campos()
            mapa['personalizado'] = True
            if planilha:
                svc.sugerir_mapeamento(planilha, mapa)
            t.mapeamento_campos = mapa
            t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
            messages.success(request, 'Todos os campos do Calibra foram marcados.')

        elif acao == 'salvar_posicoes':
            if not planilha:
                messages.error(request, 'Envie o arquivo base antes de definir as posições.')
            else:
                for b, d in svc.CATALOGO.items():
                    marcados = mapa['campos_marcados'].get(b, [])
                    cfg = mapa['blocos'].setdefault(b, {})
                    if d['tipo'] == 'celula':
                        cfg['celulas'] = {}
                        for k in marcados:
                            aba = request.POST.get(f'cel_aba__{k}', '').strip()
                            ref = request.POST.get(f'cel_ref__{k}', '').strip().upper()
                            if aba and re.match(r'^[A-Z]{1,3}\d{1,7}$', ref):
                                cfg['celulas'][k] = {'aba': aba, 'ref': ref}
                        continue
                    aba = request.POST.get(f'aba__{b}', '').strip()
                    if not planilha.aba(aba):
                        continue
                    cfg['aba'] = aba
                    cfg['linha_cabecalho'] = max(1, int(request.POST.get(f'linha_cab__{b}') or d['linha_cabecalho']))
                    cfg['linha_inicial'] = max(1, int(request.POST.get(f'linha_ini__{b}') or d['linha_inicial']))
                    cab = planilha.linha(aba, cfg['linha_cabecalho'])
                    cfg['colunas'] = {}
                    for k in marcados:
                        ref = request.POST.get(f'col__{b}__{k}', '').strip().upper()
                        if ref:
                            cfg['colunas'][k] = {'ref': ref, 'cabecalho': cab.get(ref, '')}
                t.mapeamento_campos = mapa
                t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
                probs = svc.validar_mapeamento(planilha, mapa)
                if any(p['nivel'] == 'erro' for p in probs):
                    messages.warning(request, 'Posições salvas, mas ainda há campos com pendência.')
                else:
                    messages.success(request, 'Posições dos campos salvas e validadas.')

        elif acao == 'detectar' and planilha:
            n = svc.realinhar(planilha, mapa)
            svc.sugerir_mapeamento(planilha, mapa)
            t.mapeamento_campos = mapa
            t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
            messages.success(request, f'Detecção automática aplicada ({n} ajuste(s) de coluna).')
        return redirect('procedures:controle_treinamento_config')

    planilha = _planilha(t)
    mapa = _mapa(t, planilha)
    problemas = svc.validar_mapeamento(planilha, mapa) if planilha else []
    por_campo = {(p['bloco'], p['campo']): p for p in problemas}

    blocos = []
    for b, d in svc.CATALOGO.items():
        cfg = mapa['blocos'].get(b, {})
        marcados = mapa['campos_marcados'].get(b, [])
        aba = cfg.get('aba')
        campos = []
        for c in d['campos']:
            pos = (cfg.get('celulas', {}) if d['tipo'] == 'celula' else cfg.get('colunas', {})).get(c['key'], {})
            campos.append({**c, 'marcado': c['key'] in marcados, 'pos': pos, 'problema': por_campo.get((b, c['key']))})
        blocos.append({
            'bloco': b, **{k: v for k, v in d.items() if k != 'campos'}, 'cfg': cfg, 'campos': campos,
            'colunas': _colunas(planilha, aba, cfg.get('linha_cabecalho') or d.get('linha_cabecalho', 1)) if d['tipo'] == 'coluna' else [],
            'linha_cabecalho': cfg.get('linha_cabecalho') or d.get('linha_cabecalho'),
            'linha_inicial': cfg.get('linha_inicial') or d.get('linha_inicial'),
        })

    hoje = date.today()
    inicio = _data(request.GET.get('inicio'), hoje.replace(day=1))
    fim = _data(request.GET.get('fim'), hoje)
    pronto = bool(planilha) and not any(p['nivel'] == 'erro' for p in problemas) and any(
        mapa['campos_marcados'].values())
    return render(request, 'procedures/controle_treinamento_config.html', {
        'template': t, 'mapa': mapa, 'blocos': blocos, 'abas': planilha.nomes_abas() if planilha else [],
        'tem_arquivo': bool(planilha), 'problemas': problemas, 'pronto': pronto,
        'inicio': inicio.isoformat(), 'fim': fim.isoformat(),
        'tags_documento': svc.TAGS_DOCUMENTO, 'padroes': svc.FIXOS_PADRAO,
        'qtd_erros': sum(p['nivel'] == 'erro' for p in problemas),
        'qtd_avisos': sum(p['nivel'] == 'aviso' for p in problemas),
    })


@login_required
@require_POST
def controle_upload_view(request):
    """Envia o arquivo base (primeira vez) ou substitui por uma nova revisão, revalidando os campos."""
    arq = request.FILES.get('arquivo')
    if not arq or os.path.splitext(arq.name)[1].lower() != '.xlsx':
        messages.error(request, 'Selecione um arquivo .xlsx.')
        return redirect('procedures:controle_treinamento_config')
    dados = arq.read()
    try:
        planilha = svc.Planilha(dados)
    except svc.ErroPlanilha as e:
        messages.error(request, str(e))
        return redirect('procedures:controle_treinamento_config')

    t = _garantir_template(request)
    substituicao = bool(_bytes_template(t))
    m = re.search(r'(FOR\.\d+)\.?[rR](\d+)', arq.name)
    if m:
        t.codigo = f'{m.group(1)}.r{int(m.group(2)):02d}'
    t.nome_arquivo_original = arq.name
    t.arquivo_base64 = base64.b64encode(dados).decode('ascii')
    try:
        if t.arquivo:
            t.arquivo.delete(save=False)
        t.arquivo.save(arq.name, ContentFile(dados), save=False)
    except Exception:
        pass  # storage somente leitura (serverless): o Base64 no banco é a fonte da verdade

    mapa = _mapa(t)
    ajustes = svc.realinhar(planilha, mapa) if substituicao else 0
    svc.sugerir_mapeamento(planilha, mapa)
    t.mapeamento_campos = mapa
    t.ativo = True
    t.save()
    probs = svc.validar_mapeamento(planilha, mapa)
    erros = [p for p in probs if p['nivel'] == 'erro']
    if erros:
        messages.warning(request, f'Arquivo {"substituído" if substituicao else "enviado"}, mas {len(erros)} campo(s) '
                                  f'precisam de ajuste de posição (veja abaixo).')
    else:
        messages.success(request, f'Arquivo {"substituído" if substituicao else "enviado"} e todos os campos '
                                  f'marcados foram localizados' + (f' ({ajustes} realinhado(s) pelo cabeçalho).' if ajustes else '.'))
    return redirect('procedures:controle_treinamento_config')


@login_required
def controle_estrutura_api(request):
    """Cabeçalhos (coluna + texto) de uma aba/linha, para os seletores de posição."""
    pl = _planilha(_template_atual())
    try:
        linha = int(request.GET.get('linha') or 1)
    except ValueError:
        linha = 1
    return JsonResponse({'colunas': _colunas(pl, request.GET.get('aba'), linha)})


@login_required
def controle_previa_api(request):
    """Quantos registros entram no período e avisos (ex.: participantes sem CPF)."""
    t = _template_atual()
    ini, fim = _data(request.GET.get('inicio')), _data(request.GET.get('fim'))
    if not ini or not fim or fim < ini:
        return JsonResponse({'erro': 'Período inválido.'}, status=400)
    pl = _planilha(t)
    if not pl:
        return JsonResponse({'erro': 'Envie o arquivo base do Controle de Treinamento.'}, status=400)
    mapa = _mapa(t, pl)
    try:
        d = svc.resumo_previa(pl, mapa, ini, fim)
    except svc.ErroPlanilha as e:
        return JsonResponse({'erro': str(e)}, status=400)
    if not _pode_gravar_cpf(request.user):  # CPF é dado sensível: só quem pode alterar e ver CPF recebe as propostas
        d['propostas_cpf'] = []
    d['total_avisos'] = len(d['avisos'])
    d['avisos'] = d['avisos'][:30]
    return JsonResponse(d)


@login_required
def controle_gerar_view(request):
    t = _template_atual()
    ini, fim = _data(request.GET.get('inicio')), _data(request.GET.get('fim'))
    if not ini or not fim or fim < ini:
        messages.error(request, 'Informe um período válido (data inicial menor ou igual à final).')
        return redirect('procedures:controle_treinamento_config')
    dados = _bytes_template(t)
    if not dados:
        messages.error(request, 'Envie o arquivo base do Controle de Treinamento antes de extrair.')
        return redirect('procedures:controle_treinamento_config')
    try:
        saida, resumo = svc.gerar_controle(dados, _mapa(t, svc.Planilha(dados)), ini, fim,
                                        request.user.get_full_name() or request.user.get_username())
    except svc.ErroPlanilha as e:
        messages.error(request, str(e))
        return redirect('procedures:controle_treinamento_config')
    codigo = re.sub(r'[^A-Za-z0-9._-]+', '_', t.codigo or 'FOR.092')
    resp = HttpResponse(saida, content_type=XLSX_CT)
    resp['Content-Disposition'] = (
        f'attachment; filename="{codigo}_Controle_de_Treinamento_{ini:%Y%m%d}_{fim:%Y%m%d}.xlsx"')
    return resp


def _pode_gravar_cpf(user):
    """Gravar CPF no cadastro de Pessoas exige poder alterar colaboradores e ver CPF."""
    from rh.views.views import can_user_see_cpf
    return bool(user.is_authenticated and user.has_perm('rh.change_colaborador') and can_user_see_cpf(user))


def _gravar_cpf_colaborador(user, cid, digitos, origem, em_uso):
    """Preenche o CPF (vazio) de um colaborador do cadastro de Pessoas. Retorna (ok, motivo, nome)."""
    from rh.models import Colaborador, HistoricoColaborador
    d = svc._digitos(digitos).zfill(11)
    if not svc.cpf_valido(d):
        return False, 'CPF inválido (dígitos verificadores)', None
    dono = em_uso.get(d)
    if dono and dono != cid:
        return False, 'esse CPF já pertence a outro colaborador', None
    with transaction.atomic():
        colab = Colaborador.objects.select_for_update().get(pk=cid)
        if (colab.cpf or '').strip():
            return False, 'já possui CPF no cadastro (não é sobrescrito)', colab.nome_completo
        colab.cpf = svc.cpf_formatado(d)
        colab.save(update_fields=['cpf'])
        HistoricoColaborador.objects.create(
            colaborador=colab, tipo_mudanca='OUTRO', registrado_por=user, data_efetiva=date.today(),
            descricao=f'CPF preenchido a partir do Controle de Treinamento ({origem}).',
            dados_anteriores={'cpf': None}, dados_novos={'cpf_preenchido': True, 'origem': origem})
    em_uso[d] = cid
    return True, '', colab.nome_completo


def _cpfs_em_uso():
    from rh.models import Colaborador
    em_uso = {}
    for cid, cpf in Colaborador.objects.exclude(cpf__isnull=True).exclude(cpf='').values_list('id', 'cpf'):
        em_uso.setdefault(svc._digitos(cpf), cid)
    return em_uso


@login_required
@require_POST
def controle_gravar_cpfs_view(request):
    """
    Grava no cadastro de Pessoas os CPFs que a extração completou (documento pessoal / cadastro do arquivo).
    Regras: só preenche CPF VAZIO (nunca sobrescreve), valida os dígitos, recusa CPF que já pertence a outro
    colaborador, recalcula a proposta no servidor (não confia no navegador) e registra no histórico.
    """
    if not _pode_gravar_cpf(request.user):
        return JsonResponse({'erro': 'Você não tem permissão para alterar o CPF de colaboradores.'}, status=403)
    try:
        corpo = json.loads(request.body or '{}')
        ids = {int(i) for i in corpo.get('ids', [])}
    except (ValueError, TypeError):
        return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
    ini, fim = _data(corpo.get('inicio')), _data(corpo.get('fim'))
    t = _template_atual()
    pl = _planilha(t)
    if not ids or not ini or not fim or fim < ini or not pl:
        return JsonResponse({'erro': 'Selecione as pessoas e um período válido.'}, status=400)
    prep = svc.preparar(pl, _mapa(t, pl), ini, fim)
    propostas = {p['colaborador_id']: p for p in prep['propostas_cpf']}
    em_uso = _cpfs_em_uso()
    gravados, ignorados = 0, []
    for cid in sorted(ids):
        prop = propostas.get(cid)
        if not prop:
            ignorados.append({'nome': f'#{cid}', 'motivo': 'sem proposta de CPF (já possui CPF no cadastro ou não há CPF novo neste período)'})
            continue
        ok, motivo, _ = _gravar_cpf_colaborador(request.user, cid, prop['cpf'], prop['origem'], em_uso)
        if ok:
            gravados += 1
        else:
            ignorados.append({'nome': prop['nome'], 'motivo': motivo})
    return JsonResponse({'gravados': gravados, 'ignorados': ignorados})


# ------------------------------------------------------------------ resolver pendências (correção definitiva)

_CAMPOS_REGISTRO_MODELO = {'carga_horaria': 'carga_horaria', 'metodologia': 'metodologia_treinamento',
                           'area_conhecimento': 'area_conhecimento', 'facilitador': 'facilitador_fornecedor'}
_COMPLEMENTOS_PERMITIDOS = ('genero', 'empresa', 'vinculo', 'matricula', 'cargo', 'centro_custo', 'status')


def _opcoes_do_modelo(t, campo):
    """Opções que o arquivo-modelo oferece para o campo (validação de dados / aba Listas)."""
    pl = _planilha(t)
    if not pl:
        return []
    mapa = _mapa(t, pl)
    cfg, cols = svc._colunas_marcadas(mapa, svc.BLOCO_TREINAMENTO)
    if campo not in cols or not cfg.get('aba') or not pl.aba(cfg['aba']):
        return []
    return svc._opcoes_do_campo(pl, cfg, cols, campo)


def _persistir_na_lista_do_modelo(t, campo, valor):
    """
    "Aceitar como válido": o valor passa a fazer parte da lista do PRÓPRIO modelo (aba Listas do arquivo guardado,
    com a validação de dados ampliada), valendo para todas as próximas extrações. Retorna True se incluiu.
    """
    if campo not in svc.REFERENCIAS_LISTAS or campo == 'facilitador':
        return False
    dados = _bytes_template(t)
    if not dados:
        return False
    pl = svc.Planilha(dados)
    if not svc.anexar_na_lista(pl, campo, [valor]):
        return False
    novo = pl.salvar()
    svc.verificar_pacote(dados, novo)
    t.arquivo_base64 = base64.b64encode(novo).decode('ascii')
    try:
        if t.arquivo:
            t.arquivo.delete(save=False)
        t.arquivo.save(t.nome_arquivo_original or 'controle.xlsx', ContentFile(novo), save=False)
    except Exception:
        pass  # armazenamento somente leitura: o Base64 no banco é a fonte da verdade
    t.save()
    return True


def _aceitar_se_novo(t, mapa, campo, valor):
    """Valor novo (digitado livremente ou aceito): entra na lista do modelo; onde a lista é fixa, fica como aceito."""
    opcoes = _opcoes_do_modelo(t, campo)
    if opcoes and svc._norm(valor) not in {svc._norm(o) for o in opcoes}:
        if not _persistir_na_lista_do_modelo(t, campo, valor):
            lista = mapa['aceitos'].setdefault(campo, [])
            if valor not in lista:
                lista.append(valor)


def _valor_registro(campo, valor):
    """Valida/normaliza o valor digitado para um campo de registro. Retorna (valor|None, erro|None)."""
    v = re.sub(r'\s+', ' ', str(valor or '')).strip()
    if not v:
        return None, 'Informe um valor.'
    if campo == 'carga_horaria':
        m = re.match(r'^(\d{1,2}):?(\d{2})$', v) or re.match(r'^(\d{1,2})$', v)
        if not m:
            return None, 'Use o formato hh:mm (ex.: 01:30).'
        h, mi = int(m.group(1)), int(m.group(2)) if m.lastindex == 2 else 0
        if mi > 59 or h > 99:
            return None, 'Carga horária inválida.'
        return f'{h:02d}:{mi:02d}', None
    return v[:200], None


@login_required
@require_POST
def controle_resolver_view(request):
    """
    Corrige pendências da extração DE FORMA DEFINITIVA, na origem:
      fixos        -> valores fixos/padrão do template (UF, metodologia padrão...)
      registros    -> campos em branco dos registros de treinamento do Calibra (por procedimento/reunião)
      cpf          -> CPF no cadastro de Pessoas (com validação, permissão e histórico)
      complemento  -> dados do Banco de Dados que o Calibra não tem (gênero etc.), por colaborador
      tipo         -> Administrativo/Produtivo da coluna "Tipo", por centro de custo ou por pessoa
      lista        -> grafia fora da lista: de-para ou "aceitar" (passa a constar na aba Listas)
    """
    try:
        c = json.loads(request.body or '{}')
    except ValueError:
        return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
    acao = c.get('acao')
    t = _template_atual()
    if not t:
        return JsonResponse({'erro': 'Configure o template primeiro.'}, status=400)
    mapa = _mapa(t)
    salvar = True

    if acao == 'fixos':
        for k, v in (c.get('valores') or {}).items():
            if k in svc.FIXOS and str(v).strip():
                mapa['fixos'][k] = str(v).strip()[:100]
        resp = {'ok': True}

    elif acao == 'registros':
        if not request.user.has_perm('procedures.change_registrotreinamento'):
            return JsonResponse({'erro': 'Você não tem permissão para alterar registros de treinamento.'}, status=403)
        campo = c.get('campo')
        ini, fim = _data(c.get('inicio')), _data(c.get('fim'))
        if campo not in _CAMPOS_REGISTRO_MODELO or not ini or not fim or fim < ini:
            return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
        valor, erro = _valor_registro(campo, c.get('valor'))
        if erro:
            return JsonResponse({'erro': erro}, status=400)
        from django.db.models import Q
        from procedures.models import RegistroTreinamento
        modelo = _CAMPOS_REGISTRO_MODELO[campo]
        grupo = c.get('grupo')
        qs = RegistroTreinamento.objects.filter(data_treinamento__gte=ini, data_treinamento__lte=fim)
        if grupo != '*':
            qs = qs.filter(Q(procedimento__codigo=grupo) | Q(procedimento__isnull=True, titulo_treinamento=grupo))
        qs = qs.filter(Q(**{f'{modelo}__isnull': True}) | Q(**{modelo: ''}))   # só o que está em branco
        procs_ids = list(qs.exclude(procedimento__isnull=True).values_list('procedimento_id', flat=True).distinct()) \
            if campo == 'area_conhecimento' else []
        n = qs.update(**{modelo: valor})
        procs_atualizados, procs_sem_permissao = 0, False
        if procs_ids:                       # a área aplicada fica referenciada no próprio procedimento (referência futura)
            if request.user.has_perm('procedures.change_procedimento'):
                from procedures.models import Procedimento
                procs_atualizados = Procedimento.objects.filter(id__in=procs_ids).filter(
                    Q(area_conhecimento__isnull=True) | Q(area_conhecimento='')).update(area_conhecimento=valor)
            else:
                procs_sem_permissao = True
        if campo in ('area_conhecimento', 'metodologia'):
            _aceitar_se_novo(t, mapa, campo, valor)       # preenchimento livre: o valor novo passa a ser aceito
            salvar = True
        if c.get('lembrar') and grupo != '*':          # vale também para os próximos registros do mesmo procedimento
            mapa['padroes'].setdefault(grupo, {})[campo] = valor
        resp = {'ok': True, 'atualizados': n, 'procedimentos': procs_atualizados,
                'procedimentos_sem_permissao': procs_sem_permissao}

    elif acao == 'cpf':
        if not _pode_gravar_cpf(request.user):
            return JsonResponse({'erro': 'Você não tem permissão para alterar o CPF de colaboradores.'}, status=403)
        try:
            cid = int(c.get('colaborador_id'))
        except (TypeError, ValueError):
            return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
        ok, motivo, _nome = _gravar_cpf_colaborador(request.user, cid, c.get('cpf'), 'informado manualmente na extração', _cpfs_em_uso())
        if not ok:
            return JsonResponse({'erro': motivo.capitalize()}, status=400)
        salvar, resp = False, {'ok': True}

    elif acao == 'complemento':
        chave = str(c.get('chave') or '')
        if not re.match(r'^[ce]:\d+$', chave):
            return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
        limpos = {}
        for campo, v in (c.get('campos') or {}).items():
            v = re.sub(r'\s+', ' ', str(v or '')).strip()
            if campo not in _COMPLEMENTOS_PERMITIDOS or not v:
                continue
            if campo == 'genero' and v not in ('Masculino', 'Feminino'):
                return JsonResponse({'erro': 'Gênero deve ser Masculino ou Feminino.'}, status=400)
            limpos[campo] = int(v) if campo == 'matricula' and v.isdigit() else v[:100]
        if not limpos:
            return JsonResponse({'erro': 'Informe ao menos um valor.'}, status=400)
        mapa['complementos'].setdefault(chave, {}).update(limpos)
        resp = {'ok': True}

    elif acao == 'tipo':
        # Tipo do colaborador (Administrativo/Produtivo): por centro de custo (regra) ou por pessoa (exceção)
        valor = str(c.get('valor') or '').strip()
        if valor and valor not in svc.TIPOS_COLABORADOR:
            return JsonResponse({'erro': 'O tipo deve ser ' + ' ou '.join(svc.TIPOS_COLABORADOR) + '.'}, status=400)
        tipos = mapa.setdefault('tipos', {})
        tipos.setdefault('pessoas', {})
        tipos.setdefault('centros', {})
        if c.get('alvo') == 'centro':
            centro = svc._norm(c.get('centro'))
            if not centro:
                return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
            destino, chave = tipos['centros'], centro
        elif c.get('alvo') == 'pessoa':
            chave = str(c.get('chave') or '')
            if not re.match(r'^[cen]:.{1,150}$', chave):
                return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
            destino = tipos['pessoas']
        else:
            return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
        if valor:
            destino[chave] = valor
        else:
            destino.pop(chave, None)          # volta a valer a regra do centro de custo / cadastro
        resp = {'ok': True}

    elif acao == 'regra_area':
        pref = str(c.get('prefixo') or '').strip().upper()
        valor = re.sub(r'\s+', ' ', str(c.get('valor') or '')).strip()
        if not re.match(r'^[A-Z0-9][A-Z0-9._-]{1,29}$', pref) or not valor:
            return JsonResponse({'erro': 'Informe o tipo de código (ex.: PSQ ou DOC.EHS) e a área.'}, status=400)
        mapa['regras_area'] = [r for r in mapa['regras_area'] if r['prefixo'] != pref] + [{'prefixo': pref, 'valor': valor[:200]}]
        _aceitar_se_novo(t, mapa, 'area_conhecimento', valor)
        atualizados, sem_permissao = 0, False
        if c.get('aplicar', True):                      # grava a área no cadastro dos procedimentos (vale para todos os registros)
            if request.user.has_perm('procedures.change_procedimento'):
                from django.db.models import Q
                from procedures.models import Procedimento
                cand = Procedimento.objects.filter(codigo__istartswith=pref).filter(
                    Q(area_conhecimento__isnull=True) | Q(area_conhecimento=''))
                ids = [p.id for p in cand if svc.codigo_casa(p.codigo, pref)]
                atualizados = Procedimento.objects.filter(id__in=ids).update(area_conhecimento=valor)
            else:
                sem_permissao = True
        resp = {'ok': True, 'atualizados': atualizados, 'sem_permissao': sem_permissao}

    elif acao == 'regra_area_remover':
        pref = str(c.get('prefixo') or '').strip().upper()
        mapa['regras_area'] = [r for r in mapa['regras_area'] if r['prefixo'] != pref]
        resp = {'ok': True}

    elif acao == 'lista':
        campo, valor = c.get('campo'), str(c.get('valor') or '').strip()
        if campo not in ('categoria', 'metodologia', 'area_conhecimento', 'estado_unidade', 'necessita_eficacia') or not valor:
            return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
        destino = str(c.get('destino') or '').strip()
        if destino:
            mapa['de_para'].setdefault(campo, {})[valor] = destino
            _aceitar_se_novo(t, mapa, campo, destino)         # destino digitado livremente também é aceito
        elif c.get('aceitar'):
            if not _persistir_na_lista_do_modelo(t, campo, valor):   # área/estado: passa a fazer parte da lista do modelo
                lista = mapa['aceitos'].setdefault(campo, [])
                if valor not in lista:
                    lista.append(valor)
        else:
            return JsonResponse({'erro': 'Escolha um valor da lista ou aceite o valor atual.'}, status=400)
        resp = {'ok': True}
    else:
        return JsonResponse({'erro': 'Ação desconhecida.'}, status=400)

    if salvar:
        t.mapeamento_campos = mapa
        t.save(update_fields=['mapeamento_campos', 'atualizado_em'])
    return JsonResponse(resp)


# ------------------------------------------------------------------ contexto para decidir uma pendência

def _valor_campo(r, campo):
    """Valor do campo no registro, com as mesmas fontes alternativas usadas na extração."""
    lp, proc = r.lista_presenca, r.procedimento
    if campo == 'facilitador':
        return (r.facilitador_fornecedor or (lp.instrutor_nome if lp else None)
                or (lp.instrutor.nome_completo if lp and lp.instrutor else None)
                or (proc.instrutor_fixo.nome_completo if proc and proc.instrutor_fixo else None))
    if campo == 'carga_horaria':
        return r.carga_horaria or (f'{lp.carga_horaria:g}h' if lp and lp.carga_horaria else None)
    if campo == 'metodologia':
        return r.metodologia_treinamento
    return r.area_conhecimento or (proc.area_conhecimento if proc else None)


def _nome_participante(r):
    return (r.colaborador.nome_completo if r.colaborador else
            r.participante_externo.nome_completo if r.participante_externo else (r.colaborador_nome or '(sem nome)'))


@login_required
def controle_contexto_api(request):
    """
    Contexto para resolver uma pendência de registros: datas e participantes dos registros pendentes, o que
    aconteceu no mesmo dia (e quem ministrou), histórico do mesmo procedimento e líder dos participantes,
    com sugestões de preenchimento.
    """
    from collections import Counter, OrderedDict
    from django.db.models import Q
    from procedures.models import RegistroTreinamento
    campo, grupo = request.GET.get('campo'), request.GET.get('grupo', '')
    ini, fim = _data(request.GET.get('inicio')), _data(request.GET.get('fim'))
    if campo not in _CAMPOS_REGISTRO_MODELO or not grupo or not ini or not fim or fim < ini:
        return JsonResponse({'erro': 'Pedido inválido.'}, status=400)
    t = _template_atual()
    padrao = ((_mapa(t).get('padroes') or {}).get(grupo, {}) if t else {}).get(campo)
    base = RegistroTreinamento.objects.select_related(
        'colaborador', 'colaborador__lider', 'participante_externo', 'procedimento', 'procedimento__instrutor_fixo',
        'lista_presenca', 'lista_presenca__instrutor').only(
        # só as colunas lidas por _valor_campo/_nome_participante e pelo restante desta view
        'id', 'colaborador_id', 'participante_externo_id', 'procedimento_id', 'lista_presenca_id',
        'titulo_treinamento', 'colaborador_nome', 'data_treinamento', 'facilitador_fornecedor',
        'carga_horaria', 'metodologia_treinamento', 'area_conhecimento',
        'colaborador__id', 'colaborador__nome_completo', 'colaborador__lider_id', 'colaborador__lider__id',
        'colaborador__lider__nome_completo', 'participante_externo__id', 'participante_externo__nome_completo',
        'procedimento__id', 'procedimento__codigo', 'procedimento__nome', 'procedimento__area_conhecimento',
        'procedimento__instrutor_fixo_id', 'procedimento__instrutor_fixo__id', 'procedimento__instrutor_fixo__nome_completo',
        'lista_presenca__id', 'lista_presenca__instrutor_nome', 'lista_presenca__instrutor_id',
        'lista_presenca__carga_horaria', 'lista_presenca__instrutor__id', 'lista_presenca__instrutor__nome_completo')
    do_grupo = base.filter(Q(procedimento__codigo=grupo) | Q(procedimento__isnull=True, titulo_treinamento=grupo))
    no_periodo = do_grupo.filter(data_treinamento__gte=ini, data_treinamento__lte=fim)
    pendentes = [r for r in no_periodo.order_by('data_treinamento', 'id') if not _valor_campo(r, campo) and not padrao]

    por_data = OrderedDict()
    for r in pendentes:
        por_data.setdefault(r.data_treinamento, []).append(_nome_participante(r))
    datas = list(por_data)[:12]
    registros = [{'data': d.strftime('%d/%m/%Y'), 'qtd': len(por_data[d]), 'participantes': sorted(set(por_data[d]))[:15]} for d in datas]

    ids_pend = {r.id for r in pendentes}
    mesmo_dia = OrderedDict()
    for r in base.filter(data_treinamento__in=datas).order_by('data_treinamento', 'id'):
        if r.id in ids_pend:
            continue
        rotulo = f'{r.procedimento.codigo} - {r.procedimento.nome}' if r.procedimento else (r.titulo_treinamento or '(sem título)')
        e = mesmo_dia.setdefault((r.data_treinamento, rotulo), {'data': r.data_treinamento.strftime('%d/%m/%Y'), 'rotulo': rotulo,
                                                              'valor': None, 'carga': None, 'qtd': 0})
        e['qtd'] += 1
        e['valor'] = e['valor'] or _valor_campo(r, campo)
        e['carga'] = e['carga'] or r.carga_horaria
    mesmo_dia = list(mesmo_dia.values())[:40]

    historico = Counter(v for v in (_valor_campo(r, campo) for r in do_grupo) if v)
    sug = OrderedDict()

    def add(nome, origem, qtd):
        if nome:
            e = sug.setdefault(svc._norm(nome), {'valor': nome, 'origens': [], 'qtd': 0})
            e['origens'].append(origem)
            e['qtd'] += qtd
    for v, q in historico.most_common(4):
        add(v, 'já usado neste procedimento/reunião', q)
    if campo == 'facilitador':
        for v, q in Counter(e['valor'] for e in mesmo_dia if e['valor']).most_common(4):
            add(v, 'ministrou outro treinamento no mesmo dia', q)
        lideres = Counter(r.colaborador.lider.nome_completo for r in pendentes if r.colaborador and r.colaborador.lider)
        for v, q in lideres.most_common(3):
            add(v, 'líder dos participantes', q)
    return JsonResponse({'registros': registros, 'total_pendentes': len(pendentes), 'mesmo_dia': mesmo_dia,
                         'historico': [{'valor': v, 'qtd': q} for v, q in historico.most_common(6)],
                         'sugestoes': sorted(sug.values(), key=lambda e: -len(e['origens']))[:8]})
