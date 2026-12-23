# Plano do módulo Controle de Registros da Qualidade

Situação: fases 1 a 4 implementadas.

Ficaram para depois da fase 2: abrir um registro a partir de ocorrências existentes; aprovação formal da RNC
por perfil. O envio direto ao Supabase não foi preciso: o navegador retira as fotos (não importadas) antes do envio.

O percentual de "Pessoas" do FOR.137 é calculado pelas fórmulas do próprio template, sem alteração.

Limites da fase 4:

- **A3:** gráficos, Pareto, check list, fluxograma e fotos (inclusive as coladas nos quadros "Definir" e "Medir") não são
  importados nem saem no arquivo gerado. O original continua no SharePoint. O plano tem 15 linhas.
- **MOC:** o plano de execução tem 18 linhas. Os nomes nas aprovações são texto, sem assinatura eletrônica.

## 1. Objetivo

O FOR.164 (Controle Anual dos Registros) é o índice de RNC, Plano de Ação, Gestão de Mudança, MOC e
Revisão Gerencial. O Calibra passa a controlar esses registros e a:

- gerar o FOR.164 e os formulários atualizados, a partir de templates;
- importar os formulários preenchidos fora do sistema, com revisão antes de gravar;
- guardar o link de cada registro no SharePoint (sem integração com o SharePoint nesta versão).

Referência normativa: ABNT NBR ISO 13485:2016, itens 8.5.2 (ação corretiva) e 8.5.3 (ação preventiva).

## 2. Entregas

| Fase | Conteúdo | Pronto quando |
|---|---|---|
| 1. FOR.164 | Cadastro, numeração, lista com filtros, carga inicial, geração do FOR.164 | Os 73 registros da planilha de 2025 estão no Calibra e o FOR.164 gerado confere linha a linha |
| 2. RNC e Plano de Ação | FOR.071 r05 e FOR.134 r02: telas, causa raiz, plano de ação, eficácia, importação e exportação | Exportar e reimportar um registro não muda nenhum dado |
| 3. Gestão de Mudança e Revisão Gerencial | FOR.137 r05 (com os 10 checklists de EHS) e FOR.135 r03 | Idem |
| 4. A3 e MOC | FOR.114 r02 e LATAM-FR-QMS-19 (aprovações por área, plano de execução e eficácia) | Exportar e reimportar um registro não muda nenhum dado |

Cada fase é utilizável sozinha.

## 3. Modelo de dados (app novo `registros`)

**Registro** (uma linha do FOR.164): número, tipo, unidade, data de abertura, origem, descrição, causa raiz,
responsáveis, observação, link, data prevista, data de fechamento, situação.

- Número: `TIPO-UNIDADE-NNN/AAAA`, sequência por tipo, unidade e ano. A importação aceita as grafias já
  usadas (`RNC-TEC-008/2026`, `RNC-TEC-002-2026`, `TEC - 11.2026`).
- Situação gravada: Em andamento, Concluído, Cancelado. **Atrasado é calculado** pela data prevista.
- Responsáveis ligados a `rh.Colaborador`, guardando também o texto original importado.

**Detalhe da RNC**: classificação, requisito, evidência, frequência, risco, contenção, disposição,
eficácia, evidência da implementação. As quatro ferramentas de causa raiz ficam em um campo estruturado,
com aviso quando houver menos de duas.

Campos adicionais para a norma, fora do layout atual do FOR.071: avaliação de que a ação não afeta
requisitos regulatórios, segurança e desempenho; critério, data e responsável pela verificação de eficácia.

**Plano de ação**: reaproveita `shared.AcaoOcorrencia` (responsáveis, prazo, comentários, menções e alertas)
com um complemento para as colunas dos formulários: número, origem, problema, laboratório, KPI,
classificação (Preventiva/Corretiva), prioridade, primeiro prazo e eficácia.

| Status no formulário | No Calibra |
|---|---|
| Planeada/Planejada, En Curso/Andamento | Aberta (o complemento guarda qual das duas) |
| Retardo/Atrasada | Aberta e vencida (calculado) |
| Completa/Concluído | Concluída |
| Cancelada | Cancelada |

**MOC**: tipo de registro próprio, que convive com a Gestão de Mudança (FOR.137) e não a substitui. Tem
protocolo, avaliação por área, plano de execução no formato 5W2H (diferente do plano de ação comum),
aprovação para início e para encerramento por área, e avaliação de eficácia.

**Central de Ocorrências**: o registro entra como uma nova origem, e um registro pode ser aberto a partir de
uma ou mais ocorrências existentes.

## 4. Templates, exportação e importação

**Template**: tipo de registro, código, revisão, arquivo `.xlsx` e mapeamento (célula de cada campo, marcações,
cabeçalho do plano de ação). Segue o padrão já usado no FOR.092 e no FOR.139. Uma revisão nova do formulário
é um template novo, sem mudança de código enquanto os rótulos forem reconhecidos.

**Exportação**: preenche o arquivo original preservando formatação, imagens, listas e fórmulas. Cada ação
exportada leva um identificador em coluna oculta.

**Importação**:

1. Envio do arquivo e reconhecimento do formulário e da revisão.
2. Identificação do registro, cruzando o número dentro do arquivo, o nome do arquivo e o FOR.164.
3. Prévia campo a campo, com alertas.
4. Gravação somente após confirmação, com histórico de quem enviou, quando e o que mudou.

Regras:

- Célula vazia não apaga dado existente.
- Campo alterado no Calibra e no arquivo desde a última troca aparece como conflito para escolha.
- Ação sem identificador é casada por número e descrição; na dúvida, a prévia pergunta.
- Divergência entre o número interno e o nome do arquivo bloqueia a gravação até ser resolvida.

## 5. O que os arquivos reais mostraram

- 43 RNCs preenchidas casam com os 43 registros de RNC do FOR.164 pelo número do nome do arquivo.
- Há 265 ações nas abas de plano das RNCs. A pasta de planos (FOR.134) tem cerca de 830 linhas de ação,
  incluindo cópias anuais e planos sem número, que a carga precisa deduplicar.
- Os planos 001 a 004 de 2026 trazem dentro o número de 2025.
- 6 RNCs têm data de abertura diferente da do FOR.164, e 6 têm data de fechamento diferente.
- 4 RNCs marcadas "Não eficaz" constam como "Concluído".
- 5 RNCs usam só uma ferramenta de causa raiz.
- O mesmo responsável aparece com grafias diferentes, o que exige uma tela de correspondência de nomes.
- Há 4 gestões de mudança em FOR.137 r04, com outro layout.
- No FOR.164: 8 concluídos sem data de fechamento, uma data digitada como texto e o quadro por origem do
  Dashboard lendo só até a linha 36 ou 37.

## 6. Restrições técnicas

- **Tamanho do envio**: a Vercel recusa requisições acima de 4,5 MB, e há arquivo de 5,8 MB. A importação
  precisa enviar o arquivo direto para o Supabase Storage. Isso deve ser resolvido na fase 2.
- **Leitura do banco**: listas e painéis não carregam os arquivos em base64 (mesmo cuidado já adotado no
  restante do sistema).
- **Permissões**: novas permissões `core.nav_registros_*` em `shared/permissions.py`, por tela e por ação.
- **Testes**: usar arquivos sintéticos com o mesmo layout. Os arquivos reais têm nomes de pessoas e dados
  internos e não devem entrar no repositório.

## 7. Fora do escopo

Integração com o SharePoint. O FOR.145 (KPIs) fica de fora por enquanto.

## 8. Pontos a confirmar

| Ponto | Proposta adotada se não houver resposta | Afeta |
|---|---|---|
| "Atrasado" automático | Sim | Fase 1 |
| Unidades | Várias, carga inicial só com Tecnolens | Fase 1 |
| Corrigir as fórmulas do Dashboard do FOR.164 | Sim, como nova revisão do template, por ser documento controlado | Fase 1 |
| Quem aprova a RNC e verifica a eficácia | Perfil da Qualidade, diferente de quem executou | Fase 2 |
| Campos extras da norma na RNC | Incluir, opcionais | Fase 2 |
| Percentual de "Pessoas" no FOR.137 | Manter como está até a confirmação | Fase 3 |

Também falta o procedimento interno de ação corretiva e preventiva, que pode mudar etapas e aprovações.
