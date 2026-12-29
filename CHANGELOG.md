# CHANGELOG - CalibraWeb

Todas as alterações importantes do CalibraWeb são documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.0.0/) e usa [Semantic Versioning](https://semver.org/lang/pt-BR/).

---

## [Unreleased]

### Adicionado (Controle de Registros: ordenação em Ações por colaborador)

- Clique no cabeçalho para ordenar por qualquer coluna (e de novo para inverter). A escolha fica guardada no navegador; vale também para a lista de ações do colaborador.
- Clicar num colaborador abre uma tela só com as ações dele, de todos os registros, com resumo e pop-up para ver e atualizar cada ação.

### Adicionado (Controle de Registros: ferramentas da qualidade do A3)

- A importação e a geração do FOR.114 passam a incluir Pareto, Check List, Gráfico Geral, Carta de Tendência e Antes x Depois. Fotos e o desenho do fluxograma continuam fora.

### Adicionado (Controle de Registros: formulário 8D)

- **FOR.106 (8D)**: envio como template, ficha do 8D no registro, geração do formulário preenchido (também em Relatórios) e importação do 8D preenchido.
- O plano de ação sai no D3 (ações com etapa "D3"), no D5/D6 (corretivas) e no D7 (preventivas). Registros 8D deixam de gerar o FOR.134.

### Alterado (Controle de Registros: FOR.134 só para plano de ação)

- RNC, Gestão de Mudança, Revisão Gerencial, A3 e MOC geram apenas o próprio formulário, que já traz o plano de ação; o FOR.134 sai para registros de Plano de Ação (e 8D, sem formulário próprio).
- "Marcar todos" em Relatórios marca até o limite de um download.

### Adicionado (Controle de Registros: Relatórios)

- Tela **Relatórios**: templates carregados por tipo, filtros (tipo, unidade, ano, status e responsável) e download em um ZIP dos formulários preenchidos dos registros marcados, além do FOR.164.

### 🔄 Em Desenvolvimento
Alterações que ainda não foram lançadas em uma versão oficial.

### ✨ Adicionado (Controle de Registros: plano de ação)
- Clicar numa ação abre um pop-up para **ver**, **atualizar** (status, prazo, eficácia e comentário) e **editar**, sem sair do registro.
- Filtro por **responsável** no plano de ação do registro.
- Na lista de registros, o filtro de **status** aceita mais de uma opção.
- **Vincular responsáveis** aceita colaboradores **inativos**, identificados na lista.

### Adicionado (Controle de Registros: vínculo de responsáveis)

- Cada nome dos formulários pode ser ligado a um ou mais responsáveis.
- Cadastro de **pessoas externas e empresas**, na tela de vínculo, para quem não está no quadro de colaboradores.

### Corrigido (Central de Ocorrências: responsáveis dos registros)

- O filtro e os cartões listam cada responsável em separado, pelo nome do cadastro, e não o texto do formulário importado.

### Alterado (Central de Ocorrências)

- A origem "Registros da Qualidade" passa a se chamar **Ações Corretivas e Preventivas**.

### Alterado (Caixa de Entrada: ações corretivas e preventivas)

- As ações dos planos de ação aparecem na aba **Ações corretivas/preventivas**, com o número do registro; a aba **Ocorrências** segue com as demais.

### Alterado (Controle de Registros: pop-up da ação)

- O pop-up da ação é uma tela só, sem abas, com um botão **Salvar**; os campos menos usados ficam em "Mais detalhes".

### Corrigido (Controle de Registros: Revisão Gerencial)

- Registro criado pela importação do FOR.135 recebe o período na descrição e o Representante da Direção como responsável.

### Adicionado (Controle de Registros: ferramentas da qualidade)

- **Gráfico de Pareto** na tratativa da RNC, gravado e lido na aba do FOR.071.
- Ideias do **Brainstorming** podem ser levadas ao **Ishikawa**, ao **Pareto** e aos **5 Porquês**.

### ✨ Adicionado (Controle de Registros: responsáveis das ações)
- Tela **Vincular responsáveis**: liga os nomes escritos no "Quem" ao cadastro de colaboradores, com sugestão. O vínculo vale também para as próximas importações, e as ações em aberto aparecem na caixa de entrada da pessoa.
- Ação em aberto passa a exigir um colaborador responsável, ou a marcação de que o responsável é externo.
- Tela **Ações por colaborador**: total, em aberto, atrasadas, concluídas e eficazes.
- As telas dos formulários e do registro passam a ser divididas em seções.
- Ao importar ou vincular a partir de um registro, a tela mostra o código dele e o botão Voltar retorna ao detalhamento.

### ✨ Adicionado (Controle de Registros - fase 4: A3 e MOC)
- Telas para preencher o **A3 (FOR.114)** e o **MOC (LATAM-FR-QMS-19)**, com as avaliações por área, as aprovações para início e encerramento e a avaliação de eficácia.
- **Importação** e **geração** dos dois formulários a partir dos templates.
- O plano de execução do MOC (5W2H) usa as mesmas ações do restante do sistema, com os campos **Como** e **Recursos necessários**.
- Gráficos, Pareto, check list e fotos do A3 não são importados: continuam no arquivo guardado no SharePoint.

### ✨ Adicionado (Controle de Registros - fase 3: Gestão de Mudança e Revisão Gerencial)
- Telas para preencher o **FOR.137** (com os 10 checklists de EHS) e o **FOR.135**, com geração dos formulários a partir dos templates.
- **Importação** do FOR.137 (r05 e as planilhas antigas r04) e do FOR.135, com a mesma prévia dos demais.
- O plano de ação passa a ter **Referência no checklist** e **Situação da mudança** (colunas do FOR.137).
- Na importação, as fotos de arquivos grandes são retiradas no navegador antes do envio (elas não são importadas), o que resolve o limite de tamanho da hospedagem.

### ✨ Adicionado (Comentários na solicitação de cotação)
- Nova seção **Comentários** no fim da tela da solicitação.
- Digite **@** para citar um usuário: ele recebe um alerta no sino, que some quando abre a solicitação. Quem não tem acesso à solicitação não é avisado, e o autor é informado disso.

### ✨ Adicionado (Controle de Registros - fase 2: RNC e Plano de Ação)
- Tela do registro com a **tratativa da RNC** (classificação, risco, contenção, disposição, Ishikawa, 5 Porquês, Brainstorming, eficácia) e o **plano de ação**; aviso quando há menos de duas ferramentas de causa raiz. Quem verifica a eficácia não pode ser responsável por uma ação.
- **Geração do FOR.071 e do FOR.134** a partir dos templates enviados.
- **Importação do FOR.071 e do FOR.134**, vários arquivos de uma vez, com prévia: conflitos e número divergente são decididos pelo usuário; ações do Calibra nunca são apagadas. Fotos, imagens e o Gráfico de Pareto não são importados.
- Os registros e suas ações aparecem na **Central de Ocorrências** (origem "Registros da Qualidade") e nos alertas dos responsáveis.


### ✨ Adicionado (Controle de Registros da Qualidade - FOR.164)
- Nova tela em **Gestão → Qualidade → Controle de Registros** (`/registros/`): lista com filtros (tipo, status, unidade, ano, busca), cadastro e edição, numeração `TIPO-UNIDADE-NNN/AAAA` e link para o arquivo na nuvem.
- Status **Atrasado** calculado pelo prazo programado.
- **Importação do FOR.164** com prévia: avisa inconsistências, não grava nada antes da confirmação, célula vazia não apaga dado e conflitos são decididos pelo usuário.
- **Geração do FOR.164** a partir do template enviado, preservando Dashboard, Resumo, gráfico e formatação; opção de estender as fórmulas do Dashboard que param antes do último registro.
- Novas permissões `nav_mod_registros` e `nav_registros_*` (liberar no painel de permissões; exigem também Gestão → Qualidade).

### ✨ Adicionado (Aprovar cotações em conjunto)
- Na solicitação, marque as cotações que serão contratadas juntas e use **Aprovar em conjunto**: uma tela mostra o pacote (instrumentos, local, data prevista e total) e, ao confirmar, todas são aprovadas e vão direto para o **Planejamento**.
- O grupo não aceita duas propostas para o mesmo atendimento do mesmo instrumento (são alternativas).

### ✨ Adicionado (Várias propostas do mesmo fornecedor, por atendimento)
- A solicitação aceita **mais de uma proposta ativa do mesmo fornecedor**.
- Novo campo **Atendimento** na cotação (Calibração, Reparo ou conforme a solicitação): permite propostas separadas de reparo e calibração para o mesmo instrumento.
- O comparativo passa a ser feito **por tipo de atendimento**, para reparo não competir com calibração.
- Dá para **aprovar mais de uma proposta** (reparo e calibração) e planejar as duas; o sistema avisa se o mesmo atendimento do mesmo instrumento for aprovado duas vezes.

### ✨ Adicionado (Nº da Proposta na cotação do fornecedor)
- Novo campo **Nº da Proposta** na cotação, para registrar o código que o fornecedor usa para acompanhar a proposta. Aparece no formulário, no detalhe da cotação e, na solicitação, na lista de cotações, nas obsoletas e no comparativo.

### ✨ Adicionado (Compressor de PDF e imagens)
- Nova ferramenta em **Ferramentas Auxiliares → Compressor** (`/compressor/`) para reduzir o tamanho de PDFs e imagens (JPEG, PNG, WebP), com três níveis (leve, equilibrado e forte) e opção de converter imagens para JPEG/WebP.
- **Nada é armazenado**: imagens são comprimidas no próprio navegador (não vão ao servidor); PDFs são processados só na memória do servidor e devolvidos na hora, sem gravar em disco nem no banco. Nunca devolve um arquivo maior que o original.
- Limite de PDF por envio de 4 MB (compatível com a Vercel); ajustável com `COMPRESSOR_MAX_PDF_MB`.
- Novas permissões `nav_mod_compressor`, `nav_compressor_*`, concedidas por migration a quem já tem "Módulo Quadros"; ajustáveis no painel de permissões.
- **Compressão melhor**: PDFs com imagens de perfil de cor ICC ou de paleta (Indexed 8/4 bits), que antes eram ignorados e voltavam idênticos, agora encolhem (ex.: 4 MB → 0,15–0,5 MB); scans em preto e branco salvos como coloridos passam a usar um só canal de cor.
- **Tamanho máximo opcional** (PDF e imagem): aumenta a compressão aos poucos até caber no limite informado, útil para portais com limite de upload.
- Imagens: novo formato **Automático**, que testa o formato original, WebP e JPEG (sem transparência) e fica com o menor.

### ⚡ Melhorado (Certificados em PDF muito menores)
- Todo PDF anexado como certificado (original, carimbado e arquivos de padrões) passa a ser **comprimido automaticamente ao salvar**: imagens reduzidas a 150 dpi e recomprimidas em JPEG; texto e vetores preservados. Se não ficar menor, o original é mantido.
- Novo comando `python manage.py comprimir_certificados` (simulação) e `--aplicar` para recomprimir os certificados já existentes, sem precisar apagá-los.

### 🐛 Corrigido (Ocorrências unificadas contam como uma só)
- Ocorrências unificadas deixam de ser contadas individualmente: o selo "N RNC" dos instrumentos, o dashboard da Metrologia, o Relatório de Ocorrências, o detalhe do instrumento e os alertas da caixa de entrada passam a considerar **o grupo como 1 ocorrência** (a principal).
- O grupo ganha um **código** (ex.: `UNI-MET-0007`), exibido na Central e nas telas da Metrologia, e a principal mostra as **informações de todas as unificadas** (instrumento, tipo, data e descrição).

### ✨ Adicionado (Central de Ocorrências — Ctrl+Enter)
- Nos formulários do plano de ação (comentário, nova ação, concluir...), **Ctrl+Enter** na caixa de texto aciona o botão de envio.

### ✨ Adicionado (Central de Ocorrências — citações com @)
- Nos **comentários do plano de ação**, digitar `@` abre a busca de pessoas; a pessoa citada aparece em destaque no comentário e recebe um **alerta no sino** ("Fulano citou você em uma ocorrência"). O alerta some quando ela abre a ocorrência. Só é avisado quem tem acesso à ocorrência (os demais são informados ao autor). Migração `shared 0012`.

### ✨ Adicionado (Central de Ocorrências — unificar ocorrências)
- **Unificar ocorrências** da mesma origem (ex.: várias de Metrologia sobre a mesma solicitação): marque as ocorrências em aberto nos cards, clique em *Unificar* na barra inferior e escolha a **principal**. As demais saem da lista e são atendidas pelo plano de ação da principal.
- As ações em aberto das unificadas são movidas para a principal; uma nova ação passa a valer para todas, e **encerrar/resolver/reabrir a principal acompanha as unificadas**. A principal mostra o selo "Atende a N ocorrências" e a lista das unificadas no detalhe, com botão **Separar** para desfazer. Nada é apagado.

### ✨ Adicionado (Treinamentos — revisão antes de importar)
- A importação de treinamentos (Excel) agora valida a planilha **antes de gravar**. Havendo problemas, abre a tela *Revisar importação* (`listas-presenca/importar/revisar/`), onde o usuário corrige matrícula, tipo, código do procedimento, título e data, ignora linhas, aplica sugestões (ex.: tratar como `OUTRO` as linhas sem procedimento) e só então confirma. Também é possível importar apenas as linhas válidas ou cancelar sem gravar nada.
- Mensagens de erro passam a citar a linha original do Excel mesmo após correções/descartes.
- Procedimento passa a ser **opcional**: treinamento/reunião sem `codigo_documento` é importado como treinamento avulso (tipo `OUTRO`), exigindo apenas o título. Valores desconhecidos na coluna `tipo` (ex.: a área INDUSTRIAL/EHS) deixam de forçar `PROCEDIMENTO`.
- Códigos de procedimento não cadastrados são **agrupados e o sistema propõe o cadastro** (nome e revisão extraídos da planilha), ou importar as linhas sem procedimento.
- **Participantes externos**: na revisão, cada linha sem colaborador correspondente pode ser marcada como participante externo (individualmente ou em massa). A importação reaproveita o mesmo externo (por CPF ou nome) em vez de criar um por linha e ignora `0` em nome/empresa.
- **CPF no mapeamento**: o CPF (inclusive numérico, que perde o zero à esquerda no Excel) é a chave mais forte para propor a matrícula, e confirma ou contesta a matrícula informada.
- **Matrícula confrontada com o nome**: matrícula `0`/inexistente recebe a proposta do colaborador do sistema com nome equivalente; matrícula que pertence a outra pessoa é questionada (corrigir pela sugestão ou confirmar "manter").

### ✨ Adicionado (Metrologia — pendências de preenchimento da planilha FOR.139)
- **Camadas de agrupamento** na visão por categoria: o usuário escolhe Tag, Nº de certificado e/ou Tipo de pendência, na ordem em que clicar (1º = degrau mais externo); clicar de novo tira a camada e "Limpar" volta à lista simples. A escolha vai na URL e é mantida ao salvar.
- **Aplicação por unidade de medida** (`AplicacaoUnidade`): equipamento com mais de uma unidade (ex.: termohigrômetro °C e %, luxímetro lux/dB/m·s⁻¹) passa a ter uma aplicação para cada unidade. A planilha FOR.139 usa a da unidade de cada linha, a importação da Tecnolens grava uma por unidade (em vez de só a última) e a tela de pendências pede uma por unidade. Instrumento de uma unidade continua com a aplicação geral.
- **Restrição/Reprovação por unidade** na planilha: reprovar todas as faixas de °C é "Reprovado" para °C mesmo que as de % tenham passado (antes a conta misturava as unidades).
- **Visão por categoria** na tela de pendências: escolhe-se a categoria do instrumento e todas as pendências dos instrumentos dela aparecem agrupadas por instrumento, para preencher na mesma tela.
- **Preenchimento em massa por Excel**: baixa-se a planilha de pendências (todas, de um campo ou de uma categoria), preenche-se a coluna "Valor a preencher" e importa-se de volta. Simula por padrão, valida cada linha (número, link, opção) e reporta erros por linha sem barrar as demais.
- **Tela "Pendências de preenchimento"** (Metrologia): lista, por campo, o que a planilha controla e o Calibra ainda não tem — Aplicação, Documento de referência, Nominal, Tolerância (+/-), Link do certificado, Erro, Incerteza e Resultado escolhido — com contagem, filtros (inativos / todas as calibrações), preenchimento direto e exportação .xlsx.
- Novo campo **Resultado escolhido para análise do certificado** (`HistoricoCalibracao.criterio_resultado`: Maior Erro e Incerteza / Faixa de Trabalho), extraído na coluna AB e importável da planilha.

- Correção: a coluna de análise (AC) da planilha FOR.139 mostrava `#VALUE!` quando faltava Erro ou Tolerância (ex.: só Incerteza preenchida); agora mostra "-" até EME e critério serem números.

### ✨ Adicionado (Metrologia — equipamentos que herdam o código)
- **Identidade do equipamento por calibração** (`equip_fabricante/modelo/serie/status` em `HistoricoCalibracao`): a planilha FOR.139 passa a mostrar, em cada linha, o equipamento que foi calibrado, mesmo quando o código (TAG) foi herdado por outro. Novas calibrações guardam a identidade automaticamente e a substituição de instrumento carimba o equipamento anterior nas calibrações antigas antes de trocar os dados.
- **Importação do histórico da planilha** (`importar_historico_planilha` / opção na tela da planilha de controle): grava equipamento, status e link do certificado por calibração, casando por código + certificado + data (aceita dia↔mês invertido, sem alterar datas). Simula por padrão.
- **Correção de datas invertidas** (`corrigir_datas_invertidas` / opção na tela): usa a planilha como referência e só age quando código + certificado conferem e a data é exatamente a inversa dia↔mês; ajusta calibração, avaliação (se invertida) e próxima data (se derivada). Simula por padrão.
- Correção: fórmulas `_xludf.ifs(` (gravadas por Google Sheets/LibreOffice) agora viram `_xlfn.IFS(` e não dão mais `#NAME?` na coluna de análise.

### ✨ Adicionado (Laboratório)
- **Links públicos de visualização (HC e CF)**: em **Laboratório › Links públicos** é possível criar links fixos, sem login, de *somente leitura* para o dashboard de Rendimento HC e de Retrabalho CF. Quem abre o link usa os filtros, mas não vê menu nem botões de edição, e as abas com nome de colaborador ficam de fora. A tela se atualiza sozinha (padrão 5 min, configurável por link). Cada link pode ser revogado, reativado ou excluído, e registra acessos.

### ✨ Adicionado (Metrologia)
- **Templates da planilha de controle de calibração e verificação (FOR.139)**: novo conceito de *template de metrologia* em **Metrologia › Gestão › Planilha de Controle (FOR.139)**. Cada revisão do formulário (ex.: `FOR.139.r01`) é enviada uma vez; o sistema detecta o cabeçalho e **mapeia as 33 colunas** (Código, Equipamento, Faixa, Tolerância, Certificado, Erro/Incerteza, Responsável...), com ajuste manual das letras. A **extração** gera o `.xlsx` com **uma aba por categoria de equipamento** (`Equipamento <categoria>`), clonando a aba-modelo com cabeçalho mesclado, larguras, listas suspensas, formatação condicional e fórmulas de EMA/EME/análise — **em branco** (planilha-padrão) ou **preenchida** (uma linha por instrumento × calibração × faixa; instrumentos sem calibração entram só com a identificação; próxima data como `=EDATE(última; frequência)`). Listas e formatação são esticadas quando há mais linhas que o modelo; só as abas geradas saem e dados antigos da aba-modelo são limpos; `ifs(` sem prefixo no modelo em branco é corrigido para `_xlfn.IFS(` (evitava `#NAME?` na análise do resultado). **Aplicação** e **Documento de referência** passam a ser cadastrados no instrumento (formulário, edição, detalhe e substituição); Resultado escolhido, Faixa de restrição e Verificação ficam em branco. Migrações aditivas `metrologia.0048` (`TemplatePlanilhaMetrologia`) e `0049` (campos do instrumento); acesso pela mesma permissão de *Modelos de Etiquetas*.

- **Metrologia — próxima data automática pela periodicidade da categoria**: a *Frequência (meses)* do instrumento passa a ser **opcional**; vazia, o instrumento **herda a periodicidade da categoria** (instrumento → categoria → 12), e a próxima data de calibração, a coluna *Frequência* e a fórmula `EDATE` da planilha FOR.139 seguem a categoria. Alterar a periodicidade da categoria com *aplicar aos instrumentos* agora faz os instrumentos herdarem (e recalcula as próximas datas) em vez de copiar o valor. Telas de cadastro/edição mostram "Vazio = periodicidade da categoria (N meses)"; propriedade `Instrumento.frequencia_efetiva_meses` usada nos cálculos, na importação e nas etiquetas. Migrações `metrologia.0050` (campo opcional) e `0051` (instrumentos com frequência igual à da categoria passam a herdar; os com valor diferente mantêm o próprio — reversível).
- **Metrologia — planilha FOR.139: lacunas fechadas**: *Status de restrição* (`Reprovado` quando todas as faixas da calibração foram reprovadas; `Restrição` quando só algumas) e *Faixa de restrição* (a faixa reprovada) saem preenchidos a partir dos resultados por faixa; instrumentos **sem categoria** vão para a aba `Equipamento Sem categoria` (entra sozinha ao extrair todas; opção ao escolher categorias); a *próxima data* usa a data cadastrada no histórico quando difere de última + frequência (senão segue a fórmula `EDATE`).
- **Metrologia — importação em lote de Aplicação e Documento de referência**: em *Planilha de Controle (FOR.139)* (ou `manage.py importar_aplicacao_documento arquivo.xlsx [--aplicar] [--sobrescrever]`) lê todas as abas de uma planilha preenchida (ex.: a da Tecnolens) e grava os dois campos nos instrumentos pelo **Código = TAG**. Por padrão **simula** (mostra o que seria gravado), só preenche campos vazios, mantém e lista os conflitos, usa o texto mais recente quando a TAG tem textos diferentes entre linhas (e as sinaliza), lista TAGs inexistentes no Calibra, ignora `-`/`N/A`, grava tudo-ou-nada e é idempotente.

- **Metrologia — planilha FOR.139: EME com valor absoluto**: a extração passa a gravar a fórmula do *Erro Máximo do Equipamento* como `ABS(erro) + ABS(incerteza)` (inclusive nas linhas além do modelo). A fórmula original (`erro + incerteza`) deixava erro e incerteza de sinais opostos se cancelarem (ex.: `-0,001 + 0,001 = 0`), podendo aprovar o que deveria ser avaliado. O arquivo original do template não é alterado; a correção vale para toda extração, inclusive de revisões futuras.

### ✨ Adicionado (Treinamentos)
- **Controle de Treinamento (FOR.092) — sem preenchimento automático nos campos**: todos os campos de texto da tela (estáticos e os criados na central de pendências e no painel de contexto) passam a ignorar o autofill do navegador e de gerenciadores de senha (Chrome, Bitwarden, 1Password, LastPass, Proton): atributos de ignorar, nome neutro e `readonly` removido no foco, mesmo padrão da Estrutura de Equipes.
- **Controle de Treinamento (FOR.092) — contexto para resolver pendências**: cada pendência de registros ganha o botão **Contexto**, que mostra as datas e os participantes dos registros pendentes, os **outros treinamentos nos mesmos dias** (com quem ministrou, carga e participantes), o histórico do mesmo procedimento e o **líder dos participantes**, com **atalhos de um clique** para preencher o campo (facilitador, carga horária, metodologia ou área). Novo endpoint `contexto/` (somente leitura).
- **Controle de Treinamento (FOR.092) — área por tipo de código, lista do modelo e facilitadores**: *regras por tipo de código* (ex.: `PSQ` → Qualidade; `DOC.EHS` → EHS; vence o tipo mais específico) com os tipos detectados nos registros sem área; a regra grava a área no **cadastro de cada procedimento** (vale para todos os registros) e fica guardada para códigos novos. Toda área aplicada a registros de um procedimento também fica **gravada nesse procedimento** como referência futura (nunca sobrescreve área já definida; exige permissão de alterar procedimentos). **Aceitar como válido** (e valor novo digitado) passa a **fazer parte da lista do próprio modelo** (aba Listas do arquivo guardado, com a validação de dados ampliada). **Facilitador** sugere colaboradores do módulo de Pessoas, facilitadores já usados e a aba Listas, com digitação livre.
- **Controle de Treinamento (FOR.092) — pendências com preenchimento livre e listas do modelo**: os campos da central de pendências deixam de ser listas fechadas: **sugerem os valores da aba Listas** do modelo (área, estado, **facilitadores** e metodologia, pelas validações de dados) e aceitam **digitação livre**. Valor novo digitado passa a ser aceito e entra na aba Listas do arquivo gerado; o destino digitado num de-para também.
- **Controle de Treinamento (FOR.092) — central de pendências (correção definitiva antes de gerar)**: tudo que ficaria em branco ou fora do padrão aparece em *Resolver antes de gerar*, com a correção na própria tela e gravada na origem: **valores fixos** (UF, metodologia padrão); **dados ausentes nos registros** (carga horária, metodologia, área, facilitador) por procedimento/reunião ou para todos, gravados nos registros do Calibra (só onde está vazio) e lembrados como padrão do procedimento; **CPF ausente** digitado e gravado no cadastro de Pessoas (validação, conflito, permissão e histórico); **cadastro do arquivo em branco** (gênero etc.) com sugestão pré-preenchida e *aceitar todas*, guardado por colaborador e aplicado em toda extração; **valores fora da lista** com de-para ou *aceitar como válido* (passa a constar na aba Listas do arquivo gerado). Gerar com pendências pede confirmação.
- **Controle de Treinamento (FOR.092) — gravar CPFs no cadastro de Pessoas**: os CPFs completados na extração (documento pessoal ou cadastro do arquivo) podem ser **gravados no cadastro do colaborador** direto da prévia, com confirmação pessoa a pessoa. Só preenche CPF **vazio** (nunca sobrescreve), valida os dígitos verificadores, recusa CPF que já pertence a outro colaborador, recalcula a proposta no servidor, exige permissão de alterar colaboradores e ver CPF e registra a mudança no histórico do colaborador (sem repetir o CPF no log).
- **Controle de Treinamento (FOR.092) — completar lacunas**: a extração tenta completar o que falta usando o módulo de Pessoas e o cadastro do arquivo, sempre listado na prévia como *Completado automaticamente*: **CPF ausente** pelo documento pessoal (RH), depois pelo Banco de Dados do arquivo por matrícula (inclui a global e o de-para) e por nome, só quando o candidato é único; **gênero** pelo mesmo primeiro nome já cadastrado no arquivo; **empresa/vínculo** pelo padrão predominante do arquivo. Quando só há regra pelo primeiro nome, o gênero é apenas **sugerido** (não gravado). Opção *Completar lacunas automaticamente* (ligada por padrão) em Valores fixos e padrões.
- **Controle de Treinamento (FOR.092) — planilha real como referência**: o **Banco de Dados do arquivo passa a ser o cadastro mestre** (modo *Preservar*, padrão): nada é apagado, campos vazios são completados com dados do Calibra, quem falta é incluído e o gênero (que o Calibra não guarda) é mantido, com **pendências apontadas** na prévia. **Tipo (colaborador)** segue o centro de custo do cadastro. **Facilitador** e **carga horária** usam fontes alternativas (lista de presença e instrutor fixo do procedimento); **metodologia padrão** configurável; reuniões repetem o título em *Nome do Procedimento*. **Grafia alinhada às validações e à aba Listas** do arquivo (valores fora da lista são avisados, não perdidos). **Resultado** com fórmula só é sobrescrito quando a avaliação de eficácia está concluída. **Filtros antigos** da aba são limpos (linhas novas não ficam ocultas) e a tabela do Banco é ampliada se necessário. CPF acompanha o formato do arquivo.
- **Templates de Documentos › Tags Dinâmicas**: os grupos por tipo de documento agora são **recolhíveis** (com contagem e botões *Expandir/Recolher todos*); o grupo do filtro ativo abre primeiro. O filtro "Controle de Treinamento" sem template leva direto para a tela própria de configuração.
- **Controle de Treinamento (FOR.092) — correções da extração**: caracteres inválidos em XML (controle, U+FFFE) em nomes/observações deixavam a aba corrompida e o Excel "reparava" apagando dados — agora são removidos; template que já traz dados (extração anterior ou exemplo) pode ser reutilizado sem erro; avisos de CPF ausente agrupados por pessoa.
- **Controle de Treinamento (FOR.092) — tela simplificada**: a tela abre com o essencial (**Extrair período** com atalhos *Este mês / Mês anterior / Este ano*, **arquivo do formulário** com selo de status, **valores fixos** de UF/empresa/vínculo); campos, posições no arquivo e tags ficam recolhidos em **Avançado** (abre sozinho se houver pendência).
- **Controle de Treinamento (FOR.092) — completude e tags**: por padrão passam a valer **todos** os campos do Calibra (antes só os obrigatórios, o que deixava colunas e o período do Dashboard em branco); botão **Marcar todos**; **tags dinâmicas** (`{{PERIODO}}`, `{{TOTAL_TREINAMENTOS}}`, `{{TOTAL_HORAS}}`, `{{DATA_EMISSAO}}` etc.) em células, cabeçalho e rodapé; a prévia do período mostra o **preenchimento de cada campo** no Calibra; verificação de integridade do arquivo gerado (não perde gráficos, tabela dinâmica, comentários).
- **Controle de Treinamento (FOR.092) com campos definidos**: nova tela em *Templates de Documentos › Controle de Treinamento*. Antes do upload, marcam-se os campos do Calibra que alimentam a planilha (parâmetros do período, treinamentos e Banco de Dados dos participantes); ao enviar o arquivo, a aba/coluna de cada campo é detectada pelo cabeçalho e pode ser ajustada. **Extrai qualquer período**: todo treinamento cadastrado (colaboradores e participantes externos) cuja data cai no intervalo entra na planilha, com a formatação, fórmulas, validações, gráficos e tabela dinâmica do arquivo original preservados (preenchimento direto no XML; recálculo ao abrir no Excel). **Nova revisão do formulário**: basta substituir o arquivo — os campos marcados são realinhados pelo texto do cabeçalho e o que não for encontrado fica sinalizado. Migração aditiva `procedures.0053` (`TemplateDocumentoTreinamento.mapeamento_campos`).

### ✨ Adicionado (Agenda)
- **Meu checklist mais fluido**: marcar um item atualiza a tela na hora (barra, contadores e agrupamentos), sem esperar o servidor; se falhar, o item volta ao estado anterior com um aviso. Adicionar/remover item avulso, comentar e abrir ocorrência não recarregam mais a página (só os blocos são atualizados, mantendo rolagem e foco). As marcações enviam o estado desejado (idempotente), então cliques rápidos não se invertem.
- **Pendências só de itens avulsos**: a seção de pendências dos últimos 7 dias passa a listar apenas itens avulsos não marcados; itens fixos de checklists recorrentes e de eventos não geram pendência (cada dia é uma folha nova).
- **Comentários e ocorrências no Meu checklist**: cada item (de checklist recorrente, de evento, compartilhado ou pendência anterior) tem um ícone de comentário com contadores. Na janela do item é possível **comentar**, **abrir uma ocorrência** e **converter um comentário em ocorrência** (o comentário fica marcado como convertido). As ocorrências entram na **Central de Ocorrências** como nova origem "Checklist", com encerrar/reabrir e plano de ação; a chefia vê e trata as dos liderados e lê comentários e ocorrências na vistoria. Permissões `nav_agenda_comentarios` e `nav_agenda_ocorrencia` (concedidas por migração a quem já tem a Agenda); migração aditiva `agenda.0010`.
- **Histórico dos itens do checklist**: inserir ou remover um item vale **a partir da data da mudança**. O item novo não aparece nos dias anteriores; o removido deixa de valer a partir de hoje, mas continua nos dias anteriores com as marcações já feitas (antes, remover apagava o item e todo o histórico dele). Item removido deixa de cobrar nas pendências anteriores. Migração aditiva `agenda.0009` (`valido_desde`, `valido_ate`).
- **Itens avulsos no Meu checklist**: adicione um item não fixo para o dia (ou **repetir até** uma data) em um dos seus checklists, com agrupamento opcional, ou na lista própria "Itens avulsos". Depois do período o checklist volta ao padrão; item avulso não marcado continua nas pendências anteriores. Nova permissão `nav_agenda_item_avulso` (concedida por migração a quem já tem a Agenda).
- **Meu checklist** (antigo "Checklist do dia"): acompanhamento único de todos os checklists ativos do usuário, com um só progresso. Reúne os checklists recorrentes (próprios e recebidos da chefia), os itens de eventos da agenda, os **itens de checklists compartilhados atribuídos ao usuário** (com prazo e atraso) e as **pendências dos últimos 7 dias** (para regularizar na própria tela). A chefia vistoria o mesmo acompanhamento do liderado (somente leitura) e a tela Equipe passa a usar os mesmos números, com a coluna de pendências anteriores.
- **Intervalo livre na periodicidade dos checklists**: além das periodicidades fixas, agora **a cada N dias** (1–365), **a cada N semanas** (nos dias marcados), **a cada N meses** (no dia do mês) e **a cada N anos**, com campo **Começa em** (referência dos intervalos; vazio = hoje). Migração aditiva `agenda.0008` (`Checklist.intervalo`).
- **Condições especiais por agrupamento**: cada agrupamento de itens pode ter uma condição própria — *no dia X do mês* (a cada N meses), *no último dia do mês*, *numa semana do mês* (ex.: 1ª segunda, última sexta), *em dias da semana* ou *a cada N dias* — e só aparece nos dias em que a condição vale (combinada com a periodicidade do checklist). Itens fora da condição não entram no progresso nem podem ser marcados; um dia em que nenhum agrupamento vale não gera ocorrência. Vale também para checklists associados a eventos. Novo modelo `ChecklistGrupo` (migração `agenda.0008`).
- **Periodicidade dos checklists recorrentes**: além da diária (dias da semana), agora semanal, quinzenal (a cada 2 semanas nos dias marcados), mensal, bimestral, trimestral, semestral e anual (dia do mês; meses curtos usam o último dia). A contagem parte da data em que o checklist é salvo ou tem a periodicidade alterada. Migração aditiva `agenda.0007` (checklists existentes continuam diários).

### 🐛 Corrigido (Módulo de Pessoas)
- **Estrutura de Equipes › busca**: auto-preenchimento do navegador/extensões (ex.: usuário salvo) deixa de entrar no campo de busca e filtrar a tela; só vale o que é digitado, colado ou apagado. Atributos contra gerenciadores de senha (Bitwarden, 1Password, LastPass, Proton) e mensagem "Nenhum resultado para a busca".
- **Exportação para Excel**: caracteres de controle em nomes/observações não derrubam mais o arquivo; falhas geram erro tratado (registrado em log) em vez de página 500.

### ✨ Adicionado (Módulo de Pessoas)
- **Estrutura de Equipes › exportação para Excel**: botão **Exportar** na barra gera um `.xlsx` com **uma aba por setor** (linhas = postos agrupados por bloco; colunas = turnos do setor; colaboradores, VAGO e Reserva com observação; cores para vaga/reserva e totais por turno). Com um setor filtrado, exporta só ele. Mesma permissão de visualização da tela.
- **Estrutura de Equipes › edição inline nos cards do Quadro por turno**: renomear setor, bloco e posto direto no card (lápis ou duplo clique; Enter salva, Esc cancela) e editar a observação (e VAGO ⇄ Reserva) dos cards de alocação, que agora exibem a observação.
- **Busca sem auto-preenchimento**: o campo de busca da Estrutura de Equipes (e a busca do pop-up de alocação) deixa de ser preenchido pelo navegador com o usuário salvo (`autocomplete="off"` e descarte de valores que não vieram de digitação). Sem resultados, mostra "Nenhum resultado para a busca".
- **Estrutura de Equipes › topo compacto e fixo**: sem título; abas, busca escrita (setor, bloco, posto ou colaborador), botão de filtros (setor e turno, com contador), ícone de ajuda e ações (Importar, Novo setor, Voltar, Remover selecionados) numa única barra que fica congelada sob a barra de navegação.
- **Estrutura de Equipes › Quadro por turno em cards** (Setor › Bloco › Posto › turnos › colaboradores): cards de colaborador/VAGO/Reserva arrastáveis entre turnos, postos, blocos e setores (arrastar um card marcado leva todos os marcados), caixa de marcação e botão **Remover selecionados** para tirar o nome do posto.
- **Pop-up de alocação**: filtros por setor, turno, líder e cargo, opção "somente sem posto", paginação (10/25/50) e seleção mantida entre páginas; API de membros com `lider_id`, `cargo`, `pagina`, `por_pagina` e `opcoes`.
- **Estrutura de Equipes e Turnos** (menu Pessoas › Equipe): estrutura de trabalho em Setor › Bloco › Posto de trabalho, com titular e situação por turno e associação das pessoas aos postos
- Posto sem pessoa associada é marcado como **VAGO** (necessário contratar) ou **RESERVA** (equipamento reserva instalado); aba "Quadro por turno" com resumo de vagas e reservas
- Movimentação em lote de pessoas entre postos, com ajuste opcional de turno; efetivo planejado x atual por turno
- Novas permissões de navegação: visualizar e editar a estrutura
- **Construção livre da estrutura**: criar Setor, Bloco e Posto de trabalho direto na tela (botões "+" em cada nível) e, em cada posto, alocar por turno **Colaborador**, **VAGO** (necessário contratar) ou **Reserva** (equipamento reserva instalado), em qualquer quantidade; o mesmo colaborador pode atuar em vários postos. Uma VAGO vira colaborador ao editar a alocação (contratação)
- Estrutura de Equipes: **turnos próprios de cada setor**, definidos pelo usuário ao criar ou editar o setor (adicionar, renomear e remover; só é possível remover turnos sem alocações), independentes dos turnos de outros módulos. Filtro, painéis, Quadro por turno (uma tabela por setor) e formulários de alocação passam a usar os turnos do setor correspondente. Os setores existentes receberam os turnos Administrativo e Turno 01/02/03 e as alocações foram mantidas; a importação de planilha cria no setor escolhido os turnos da planilha que ainda não existirem
- Estrutura de Equipes: **setores próprios da tela**, independentes do cadastro de setores da empresa (criar, renomear e excluir setor aqui não altera nada fora da estrutura); a árvore deixa de listar os setores do cadastro. Os setores que já tinham blocos foram migrados. A aba Colaboradores ganhou um filtro separado pelo setor do cadastro do colaborador
- Estrutura de Equipes: **alocar em um ou mais turnos de uma vez** (caixas de seleção de turnos) no formulário de alocação e na aba Colaboradores; a quantidade de vagas/reservas vale para cada turno marcado
- Estrutura de Equipes: **botão de edição (lápis) em cada linha da árvore** (setor, bloco e posto); editar setor renomeia o setor
- Estrutura de Equipes: **ordenação automática** por nome (sem diferenciar acento/maiúsculas e com números em ordem natural: DLP 2 antes de DLP 10); o campo "Ordem" saiu do formulário
- Estrutura de Equipes: turnos limitados a Administrativo, Turno 01, 02 e 03 (12x36 removido desta tela; o cadastro de colaboradores não muda)
- Estrutura de Equipes: **filtro por setor** (vale para a árvore, o Quadro por turno e a lista de colaboradores) e aba **Colaboradores** para filtrar, selecionar vários e alocá-los em um posto/turno; o Quadro por turno ganhou "+ alocar" em cada célula e edição direta dos itens
- Build: build de **preview** não migra nem altera o banco (migrações, permissões e superusuário) a menos que `PREVIEW_DB_PROPRIO=1`, para não mexer no banco da produção; diagnóstico `[db-guard]` sem segredos no log
- Correção: a tela ficava vazia para quem pode editar (modais do Bootstrap eram criados antes do script ser carregado)
- **Importação por planilha (.xlsx)** da estrutura (bloco, posto e titular por turno), em duas etapas: prévia editável com revisão de nomes e escolha da pessoa em casos ambíguos, e gravação só após confirmar (tudo ou nada)

### 🐛 Corrigido (Módulo de Fornecedores)
- Botões protegidos por permissão (Editar, Novo Documento, Remover, Matriz, Responder...) nunca apareciam: as tags `can_nav_view` estavam fora do `{% block %}` dos templates
- Erro 500 ao enviar formulário de monitoramento inválido e ao editar/remover registros de seleção/reavaliação pela tela de monitoramento
- Reavaliação: regra de "uma por ano" não era aplicada; modal de nova reavaliação enviava para uma view incompatível
- Monitoramento: tipo da nota agora é obrigatório; atualização no mesmo dia mantém nota fiscal/observação; pontuação unificada (ano corrente, nunca negativa) entre lista e detalhe; matriz de seleção não polui mais os registros de monitoramento
- Excluir pergunta já respondida passa a desativá-la (antes apagava o histórico de respostas em cascata)
- Segurança: XSS armazenado nas perguntas/observações do monitoramento, remoção de avaliações sem checar permissão, upload de documentos sem validação de tipo/tamanho, nome de arquivo do Excel sem sanitização
- Campos vazios exibiam "None"; arquivos de documentos removidos ficavam órfãos

### ✨ Adicionado (Módulo de Fornecedores)
- Validação/normalização de CNPJ (dígitos verificadores e duplicidade) e UF; paginação e consultas otimizadas na lista
- Alertas de documentos vencidos/a vencer (detalhe e hub); exibição da última matriz de seleção no detalhe
- Testes automatizados do módulo

---

## [1.1.0] - 2026-08-27

### ✨ Adicionado
- Sistema automático de sincronização do changelog no processo de build
- Preenchimento de tabela de Principais Itens com NCs/OMs na aba Resultados do checklist

### 🐛 Corrigido
- Correção de duplicação triplicada de perguntas na avaliação de auditoria
- Correção na detecção completa de NCs no checklist e preservação de grafia do auditor

---

## [1.0.0] - 2026-08-19

### ✨ Adicionado
- Sistema integrado de gestão metrológica (CalibraWeb)
- Módulo de Calibração e Instrumentos (metrologia)
- Módulo de Recursos Humanos (rh)
- Módulo de Procedimentos, Treinamentos e Cotações (procedures)
- Dashboard principal com estatísticas
- Autenticação de usuários com roles e permissões
- Integração com AWS S3 para armazenamento de arquivos
- Sistema de cache com Redis
- Processamento assíncrono com Celery
- Deploy automático na Vercel
- Banco de dados PostgreSQL (Neon)

### 🎨 Interface
- Design responsivo com Bootstrap 5
- Templates reutilizáveis
- Sistema de navegação intuitivo

### 🔧 Infraestrutura
- Configuração para Vercel + Neon + Redis
- Variáveis de ambiente seguras
- Arquivo vercel.json para CI/CD automático

### 🧪 Qualidade
- Testes iniciais com pytest
- Linting com flake8 e black
- Checklist pré-deploy

---

## Guia de Uso

### Para Desenvolvedores

Ao fazer alterações no projeto, siga estes passos:

1. **Edite este arquivo** antes de fazer o commit
2. **Adicione sua mudança** na seção correspondente:
   - `✨ Adicionado` - para novas funcionalidades
   - `🔄 Alterado` - para mudanças em funcionalidades existentes
   - `🐛 Corrigido` - para bugs corrigidos
   - `🗑️ Removido` - para funcionalidades removidas
   - `⚠️ Descontinuado` - para funcionalidades que serão removidas
   - `🔒 Segurança` - para correções de segurança

3. **Use versionamento semântico**:
   - **MAJOR** (ex: 2.0.0) - mudanças incompatíveis
   - **MINOR** (ex: 1.1.0) - novas funcionalidades compatíveis
   - **PATCH** (ex: 1.0.1) - correções de bugs

4. **Exemplo de entrada**:
   ```markdown
   ### ✨ Adicionado
   - Nova funcionalidade X que faz Y
   - Integração com serviço Z
   
   ### 🐛 Corrigido
   - Erro ao salvar dados em procedimentos
   - Validação de formulário em treinamentos
   ```

### Para Usuários Finais

Verifique o CHANGELOG para ver:
- Quando novas funcionalidades estarão disponíveis
- O que foi corrigido na última versão
- O que mudou que possa afetar seu uso do sistema

---

## Versão Atual
- **Última Atualização**: 19 de Agosto de 2026
- **Versão**: 1.0.0
- **Status**: ✅ Em Produção

---

## Links Relacionados
- 🌐 [CalibraWeb Online](https://calibra-web.vercel.app)
- 📚 [Documentação](docs/README.md)
- 🐛 [Issues & Bugs](https://github.com/vmotasilva/CalibraWeb/issues)
- 🔀 [Pull Requests](https://github.com/vmotasilva/CalibraWeb/pulls)
