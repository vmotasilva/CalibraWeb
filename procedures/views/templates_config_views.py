# -*- coding: utf-8 -*-
"""
Views para Gerenciamento e Upload de Templates de Treinamento
Permite upload, download, ativação e organização de modelos de documentos (.xlsx, .docx, .pdf)
"""

import os
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, Http404, JsonResponse
from django.db import transaction
from procedures.models import TemplateDocumentoTreinamento
from procedures.template_cache import conteudo_base64
from procedures.services.controle_treinamento_service import TAGS_DOCUMENTO as TAGS_CONTROLE_TREINAMENTO


# Guia de Tags de Referência para Orientação do Usuário
TAGS_REFERENCIA = {
    'LISTA_PRESENCA': [
        {'tag': '{{TITULO}}', 'descricao': 'Título do Treinamento ou Sessão'},
        {'tag': '{{INSTRUTOR}}', 'descricao': 'Nome Completo do Instrutor / Facilitador'},
        {'tag': '{{DATA_HORA}}', 'descricao': 'Data e Horário Previsto (ex: DD/MM/YYYY HH:MM)'},
        {'tag': '{{CARGA_HORARIA}}', 'descricao': 'Carga Horária (ex: 60 Minutos)'},
        # Tags de Bloco Único (Recomendadas - 1 tag por célula):
        {'tag': '{{CATEGORIA_TREINAMENTO}}', 'descricao': '⭐ Linha Completa: ○ Treinamento ● Reunião ○ Reciclagem'},
        {'tag': '{{METODOLOGIA}}', 'descricao': '⭐ Linha Completa: ○ LOFT ● Tradicional'},
        {'tag': '{{AREA_CONHECIMENTO}}', 'descricao': '⭐ Linha Completa: ○ Adm ○ Qualidade ○ EHS ○ Estoque ● Produção ○ Outros'},
        {'tag': '{{NECESSITA_AVALIACAO}}', 'descricao': '⭐ Linha Completa: ○ Sim ● Não'},
        # Tags de Linha de Participantes:
        {'tag': '{{NOME_PARTICIPANTE}}', 'descricao': 'Âncora para o Nome do Colaborador (Linha do loop)'},
        {'tag': '{{CPF_PARTICIPANTE}}', 'descricao': 'CPF / Matrícula do Colaborador (Linha do loop)'},
        {'tag': '{{MATRICULA_PARTICIPANTE}}', 'descricao': 'Matrícula do Colaborador (Linha do loop)'},
        {'tag': '{{CARGO_PARTICIPANTE}}', 'descricao': 'Cargo do Colaborador (Linha do loop)'},
        {'tag': '{{SETOR_PARTICIPANTE}}', 'descricao': 'Departamento / Setor do Colaborador (Linha do loop)'},
        {'tag': '{{PROCEDIMENTOS}}', 'descricao': 'Âncora para Lista de Procedimentos no Verso (Código - Nome)'},
        # Tags Individuais por Opção (Opcional):
        {'tag': '{{CHK_TREIN}}', 'descricao': 'Marcação (●/○) individual para Treinamento'},
        {'tag': '{{CHK_REUN}}', 'descricao': 'Marcação (●/○) individual para Reunião'},
        {'tag': '{{CHK_RECIC}}', 'descricao': 'Marcação (●/○) individual para Reciclagem'},
        {'tag': '{{CHK_LOFT}}', 'descricao': 'Marcação (●/○) individual para Metodologia LOFT'},
        {'tag': '{{CHK_TRAD}}', 'descricao': 'Marcação (●/○) individual para Metodologia Tradicional'},
        {'tag': '{{CHK_AVAL_SIM}}', 'descricao': 'Marcação (●/○) individual para Necessita Avaliação: SIM'},
        {'tag': '{{CHK_AVAL_NAO}}', 'descricao': 'Marcação (●/○) individual para Necessita Avaliação: NÃO'},
        {'tag': '{{CHK_ADM}}', 'descricao': 'Marcação (●/○) individual para Administrativo'},
        {'tag': '{{CHK_QUALIDADE}}', 'descricao': 'Marcação (●/○) individual para Qualidade'},
        {'tag': '{{CHK_EHS}}', 'descricao': 'Marcação (●/○) individual para EHS'},
        {'tag': '{{CHK_ESTOQUE}}', 'descricao': 'Marcação (●/○) individual para Estoque'},
        {'tag': '{{CHK_PRODUCAO}}', 'descricao': 'Marcação (●/○) individual para Produção'},
        {'tag': '{{CHK_OUTROS}}', 'descricao': 'Marcação (●/○) individual para Outros'},
    ],
    'AUTO_AVALIACAO': [
        {'tag': '{{COLABORADOR}}', 'descricao': 'Nome do Colaborador Avaliado'},
        {'tag': '{{MATRICULA}}', 'descricao': 'Matrícula do Colaborador Avaliado'},
        {'tag': '{{CARGO}}', 'descricao': 'Cargo / Função do Colaborador Avaliado'},
        {'tag': '{{SETOR}}', 'descricao': 'Setor / Departamento do Colaborador Avaliado'},
        {'tag': '{{GESTOR}}', 'descricao': 'Gestor / Líder Direto do Colaborador Avaliado'},
        {'tag': '{{LIDER}}', 'descricao': 'Líder / Superior Imediato do Colaborador'},
        {'tag': '{{PROCEDIMENTO}}', 'descricao': 'Código e Nome do Procedimento Crítico'},
        {'tag': '{{INSTRUTOR}}', 'descricao': 'Nome do Facilitador / Instrutor'},
        {'tag': '{{DATA}}', 'descricao': 'Data da Sessão do Treinamento'},
        {'tag': '{{PER_1}}', 'descricao': 'Enunciado da Pergunta 1 (Vértice 1 do Gráfico Radar)'},
        {'tag': '{{PER_2}}', 'descricao': 'Enunciado da Pergunta 2 (Vértice 2 do Gráfico Radar)'},
        {'tag': '{{PER_3}}', 'descricao': 'Enunciado da Pergunta 3 (Vértice 3 do Gráfico Radar)'},
        {'tag': '{{PER_4}}', 'descricao': 'Enunciado da Pergunta 4 (Vértice 4 do Gráfico Radar)'},
        {'tag': '{{PER_5}}', 'descricao': 'Enunciado da Pergunta 5 (Vértice 5 do Gráfico Radar)'},
    ],
    'AVALIACAO_EFICACIA': [
        {'tag': '{{COLABORADOR}}', 'descricao': 'Nome do Colaborador Avaliado'},
        {'tag': '{{MATRICULA}}', 'descricao': 'Matrícula do Colaborador Avaliado'},
        {'tag': '{{CARGO}}', 'descricao': 'Cargo do Colaborador Avaliado'},
        {'tag': '{{SETOR}}', 'descricao': 'Setor / Departamento do Colaborador Avaliado'},
        {'tag': '{{GESTOR}}', 'descricao': 'Gestor / Superior Direto do Colaborador Avaliado'},
        {'tag': '{{AVALIADOR}}', 'descricao': 'Nome do Avaliador / Responsável pela Eficácia'},
        {'tag': '{{PROCEDIMENTO}}', 'descricao': 'Procedimento Crítico Vinculado'},
        {'tag': '{{DATA_TREINAMENTO}}', 'descricao': 'Data da Realização do Treinamento'},
        {'tag': '{{DATA_EFICACIA_CALCULADA}}', 'descricao': 'Data Prevista de Eficácia (+30 Dias de Carência)'},
        {'tag': '{{DATA_AVALIACAO}}', 'descricao': 'Data Efetiva da Avaliação de Eficácia'},
        {'tag': '{{STATUS_EFICACIA}}', 'descricao': 'Resultado da Eficácia (Eficaz / Ineficaz / Não se Aplica)'},
        {'tag': '{{OBSERVACOES}}', 'descricao': 'Parecer técnico / Evidências / Justificativa'},
    ],
    'PLANEJAMENTO_MATRIZ': [
        {'tag': '{{ANO}}', 'descricao': 'Ano de Referência do Cronograma Anual'},
        {'tag': '{{TOTAL_TREINAMENTOS}}', 'descricao': 'Total de Treinamentos Contidos no Cronograma'},
        {'tag': '{{SETOR}}', 'descricao': 'Setor do Treinamento'},
        {'tag': '{{GESTOR}}', 'descricao': 'Gestor Responsável'},
        {'tag': '{{DATA_EMISSAO}}', 'descricao': 'Data de Emissão do Relatório'},
    ],
    'CERTIFICADO': [
        {'tag': '{{NOME_ALUNO}}', 'descricao': 'Nome Completo do Aluno/Colaborador'},
        {'tag': '{{CURSO_NOME}}', 'descricao': 'Nome / Título do Treinamento'},
        {'tag': '{{CARGA_HORARIA}}', 'descricao': 'Carga Horária Total'},
        {'tag': '{{DATA_CONCLUSAO}}', 'descricao': 'Data de Conclusão do Treinamento'},
        {'tag': '{{INSTRUTOR_NOME}}', 'descricao': 'Nome e Assinatura do Instrutor'},
        {'tag': '{{CODIGO_VALIDACAO}}', 'descricao': 'Código Único de Rastreabilidade / Autenticidade'},
    ],
    'INTEGRACAO': [
        {'tag': '{{NOME_COLABORADOR}}', 'descricao': 'Nome do Novo Colaborador'},
        {'tag': '{{SETOR}}', 'descricao': 'Setor / Departamento de Lotação'},
        {'tag': '{{CARGO}}', 'descricao': 'Cargo do Colaborador'},
        {'tag': '{{DATA_ADMISSAO}}', 'descricao': 'Data de Início da Integração'},
        {'tag': '{{ITENS_INTEGRACAO}}', 'descricao': 'Lista de Módulos e Procedimentos de Integração'},
    ],
    'CONTROLE_TREINAMENTO': [{'tag': t, 'descricao': d} for t, d in TAGS_CONTROLE_TREINAMENTO],
    'OUTROS': [
        {'tag': '{{TITULO}}', 'descricao': 'Título Genérico do Documento'},
        {'tag': '{{DATA}}', 'descricao': 'Data Atual'},
        {'tag': '{{RESPONSAVEL}}', 'descricao': 'Nome do Usuário Emissor'},
    ]
}


@login_required
def templates_config_list_view(request):
    """Página principal de gerenciamento de templates de treinamentos."""
    templates = TemplateDocumentoTreinamento.objects.select_related('criado_por').defer('arquivo_base64')
    
    # Filtro por função
    funcao_filtro = request.GET.get('funcao', '')
    if funcao_filtro:
        templates = templates.filter(funcao=funcao_filtro)

    # Estatísticas
    total_templates = TemplateDocumentoTreinamento.objects.count()
    total_ativos = TemplateDocumentoTreinamento.objects.filter(ativo=True).count()
    funcoes_choices = TemplateDocumentoTreinamento.FUNCAO_CHOICES
    tipos_choices = TemplateDocumentoTreinamento.TIPO_ARQUIVO_CHOICES

    # Grupos de tags (um por tipo de documento), recolhíveis; abre o do filtro ativo
    rotulos = dict(funcoes_choices)
    tags_grupos = [
        {'funcao': f, 'label': rotulos.get(f, f.replace('_', ' ').title()), 'tags': tags,
         'aberto': bool(funcao_filtro) and f == funcao_filtro}
        for f, tags in TAGS_REFERENCIA.items()
    ]
    tags_grupos.sort(key=lambda g: not g['aberto'])  # o grupo do filtro ativo vem primeiro (sort é estável)

    context = {
        'tags_grupos': tags_grupos,
        'templates': templates,
        'total_templates': total_templates,
        'total_ativos': total_ativos,
        'funcoes_choices': funcoes_choices,
        'tipos_choices': tipos_choices,
        'funcao_filtro': funcao_filtro,
        'tags_referencia': TAGS_REFERENCIA,
    }
    return render(request, 'procedures/templates_config.html', context)


@login_required
def template_config_upload_view(request):
    """Processa o upload de um novo template de documento com persistência em Base64 no BD."""
    import base64

    if request.method != 'POST':
        return redirect('procedures:templates_config')

    codigo = request.POST.get('codigo', '').strip()
    nome = request.POST.get('nome', '').strip()
    funcao = request.POST.get('funcao', 'LISTA_PRESENCA')
    tipo_arquivo = request.POST.get('tipo_arquivo', 'xlsx')
    descricao = request.POST.get('descricao', '').strip()
    definir_ativo = request.POST.get('ativo') == 'on'
    arquivo = request.FILES.get('arquivo')

    if not codigo or not nome or not arquivo:
        messages.error(request, '⚠️ Código, Nome e Arquivo são obrigatórios para cadastrar um template.')
        return redirect('procedures:templates_config')

    # Validação da extensão do arquivo
    ext = os.path.splitext(arquivo.name)[1].lower().replace('.', '')
    if ext not in ['xlsx', 'docx', 'pdf']:
        messages.error(request, f'⚠️ Formato de arquivo .{ext} não é suportado. Envie arquivos .xlsx, .docx ou .pdf.')
        return redirect('procedures:templates_config')

    # Ler os bytes e converter para base64 para persistência total em banco de dados
    try:
        file_bytes = arquivo.read()
        file_b64 = base64.b64encode(file_bytes).decode('utf-8')
    except Exception as e:
        file_b64 = ""

    with transaction.atomic():
        # Se este template for definido como ativo, desativa os outros da mesma função e mesmo tipo de arquivo
        if definir_ativo:
            TemplateDocumentoTreinamento.objects.filter(funcao=funcao, tipo_arquivo=tipo_arquivo).update(ativo=False)

        template = TemplateDocumentoTreinamento.objects.create(
            codigo=codigo,
            nome=nome,
            funcao=funcao,
            tipo_arquivo=tipo_arquivo,
            descricao=descricao,
            arquivo=arquivo,
            arquivo_base64=file_b64,
            nome_arquivo_original=arquivo.name,
            ativo=definir_ativo,
            criado_por=request.user
        )

    messages.success(request, f'✅ Template "{template.codigo} - {template.nome}" cadastrado com sucesso!')
    return redirect('procedures:templates_config')


@login_required
def template_config_toggle_active_view(request, template_id):
    """Alterna o status ativo/padrão do template."""
    template = get_object_or_404(TemplateDocumentoTreinamento, id=template_id)
    
    with transaction.atomic():
        if not template.ativo:
            # Desativa outros da mesma função e mesmo tipo de arquivo, e ativa este
            TemplateDocumentoTreinamento.objects.filter(
                funcao=template.funcao,
                tipo_arquivo=template.tipo_arquivo
            ).update(ativo=False)
            template.ativo = True
            template.save(update_fields=['ativo', 'atualizado_em'])
            messages.success(request, f'🌟 Template "{template.codigo}" ({template.get_tipo_arquivo_display()}) agora é o padrão ativo para {template.get_funcao_display()}.')
        else:
            template.ativo = False
            template.save(update_fields=['ativo', 'atualizado_em'])
            messages.info(request, f'Template "{template.codigo}" ({template.get_tipo_arquivo_display()}) desativado.')

    return redirect('procedures:templates_config')


@login_required
def template_config_download_view(request, template_id):
    """Permite fazer o download do arquivo do template armazenado (via Base64 ou FileField)."""
    import base64
    from django.http import FileResponse

    template = get_object_or_404(TemplateDocumentoTreinamento.objects.defer('arquivo_base64'), id=template_id)
    
    content_types = {
        'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'pdf': 'application/pdf',
    }
    content_type = content_types.get(template.tipo_arquivo, 'application/octet-stream')
    filename = template.nome_arquivo_original or (os.path.basename(template.arquivo.name) if template.arquivo else f"{template.codigo}.{template.tipo_arquivo}")

    # 1. Prioridade: Servir diretamente do Base64 gravado no banco de dados
    conteudo_b64 = conteudo_base64(template)
    if conteudo_b64:
        try:
            data = base64.b64decode(conteudo_b64)
            response = HttpResponse(data, content_type=content_type)
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response
        except Exception:
            pass

    # 2. Fallback: Abrir via FileField
    if template.arquivo:
        try:
            return FileResponse(template.arquivo.open('rb'), as_attachment=True, filename=filename)
        except Exception as e:
            messages.error(request, f'⚠️ Não foi possível abrir o arquivo do template: {str(e)}')
            return redirect('procedures:templates_config')

    messages.error(request, '⚠️ Este template não possui arquivo anexado.')
    return redirect('procedures:templates_config')


@login_required
def template_config_replace_file_view(request, template_id):
    """Substitui o arquivo de um template existente com persistência em Base64."""
    import base64

    if request.method != 'POST':
        return redirect('procedures:templates_config')

    template = get_object_or_404(TemplateDocumentoTreinamento, id=template_id)
    novo_arquivo = request.FILES.get('arquivo')

    if not novo_arquivo:
        messages.error(request, '⚠️ Selecione um arquivo para substituir.')
        return redirect('procedures:templates_config')

    # Validação da extensão
    ext = os.path.splitext(novo_arquivo.name)[1].lower().replace('.', '')
    if ext not in ['xlsx', 'docx', 'pdf']:
        messages.error(request, f'⚠️ Formato de arquivo .{ext} não é suportado. Envie .xlsx, .docx ou .pdf.')
        return redirect('procedures:templates_config')

    try:
        file_bytes = novo_arquivo.read()
        file_b64 = base64.b64encode(file_bytes).decode('utf-8')
    except Exception as e:
        messages.error(request, f'⚠️ Erro ao processar o arquivo: {str(e)}')
        return redirect('procedures:templates_config')

    template.arquivo = novo_arquivo
    template.arquivo_base64 = file_b64
    template.nome_arquivo_original = novo_arquivo.name
    template.tipo_arquivo = ext
    template.save()

    messages.success(request, f'🔄 Arquivo do template "{template.codigo} - {template.nome}" substituído com sucesso!')
    return redirect('procedures:templates_config')


@login_required
def template_config_delete_view(request, template_id):
    """Exclui um template do sistema."""
    template = get_object_or_404(TemplateDocumentoTreinamento, id=template_id)
    
    if request.method == 'POST':
        nome_template = str(template)
        if template.arquivo and hasattr(template.arquivo, 'path') and os.path.exists(template.arquivo.path):
            try:
                os.remove(template.arquivo.path)
            except Exception:
                pass
        template.delete()
        messages.success(request, f'🗑️ Template "{nome_template}" removido com sucesso.')
    
    return redirect('procedures:templates_config')
