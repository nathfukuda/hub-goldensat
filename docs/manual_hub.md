# Manual do Hub

O Hub é o painel de inteligência da Golden Sat que reúne as operações de monitoramento de carga e frota de vários clientes. Cada operação tem seus próprios indicadores (KPIs) e gráficos. Este documento explica, operação por operação, o que cada painel mostra e a informação contida em cada gráfico.

## GS Acionamento — Visão Admin
**O que é:** Panorama geral e financeiro de toda a operação (todos os clientes, agentes e comerciais), destinado ao administrador/gestor da GS com o token de serviço. Fonte ao vivo (API do sistema gsacionamento).
**Indicadores (KPIs):** Acionamentos, Concluídos, Faturamento bruto, Pago a agentes, Lucro total, Cancelados
**Gráficos:**
- **Lucro mensal** — Barras agrupadas, mês a mês, com três séries lado a lado: Faturamento (dourado), Custo com agentes (bronze) e Lucro (verde). Os valores são monetários (hover e rótulos em R$) e o eixo X é categórico, com rótulo curto de mês do tipo "Mai/26" para evitar a interpolação de datas do Plotly em pontos mensais esparsos. Serve para ler a rentabilidade da operação e comparar quanto entrou, quanto foi pago aos agentes e o que sobrou de lucro em cada mês.
- **Acionamentos por dia** — Barras verticais com o volume diário de acionamentos, mostrando o valor real de cada dia (não agrega). Tem filtros próprios de Mês e Dia embutidos no cabeçalho do card: ao escolher um mês recorta a série àquele mês, e ao escolher um dia foca só naquele dia. O eixo é categórico para preservar a ordem dos dias. Serve para acompanhar a evolução diária e mergulhar num mês ou dia específico sem perder a granularidade.
- **Acionamentos por comercial** — Barras horizontais distribuindo os acionamentos entre os comerciais, limitado ao Top N selecionado (padrão 10). Mostra a participação de cada comercial no volume total.
- **Clientes — mais acionamentos** — Barras horizontais com os clientes que mais acionaram no período, maior no topo, respeitando o Top N. Ranking de clientes por volume de chamados.
- **Clientes — que mais pagam** — Barras horizontais monetárias rankeando os clientes pelo valor total faturado (R$), maior no topo, com Top N. Identifica os clientes de maior receita.
- **Agentes — mais acionamentos** — Barras horizontais com os agentes que mais atenderam acionamentos, ordenados desc, Top N. Aponta os agentes mais demandados.
- **Agentes — mais bem pagos** — Barras horizontais monetárias com os agentes por valor total recebido (R$), Top N. Mostra quais agentes concentram os maiores pagamentos.
- **Comerciais — faturamento × lucro** — Barras agrupadas por comercial com Faturamento e Lucro lado a lado, sobre o ranking por lucro (Top N). Permite comparar, por comercial, quanto ele fatura versus quanto de lucro gera.
- **Clientes por comercial — faturamento × lucro** — Barras agrupadas por cliente com Faturamento e Lucro lado a lado, a partir do ranking de clientes por lucro (Top N). Cruza os principais clientes mostrando receita e lucro juntos.

## GS Acionamento — Visão Comercial
**O que é:** Carteira de um comercial específico (seus clientes, agentes e evolução), acessada pelo redirect do gsacionamento com o token daquele comercial.
**Indicadores (KPIs):** Clientes, Acionamentos, Concluídos, Faturamento bruto, Pago a agentes, Lucro total
**Gráficos:**
- **Evolução mensal** — Linhas multi-série, mês a mês, com Acionamentos (contagem), Faturamento (R$) e Lucro (R$); hover unificado por mês. Serve para acompanhar a trajetória da carteira do comercial ao longo do tempo, cruzando volume operacional e resultado financeiro.
- **Acionamentos por cliente** — Barras verticais com o volume de acionamentos por cliente da carteira, Top N. Mostra quais clientes puxam mais chamados.
- **Acionamentos por agente** — Barras verticais com o volume de acionamentos atendidos por cada agente, Top N. Indica os agentes mais acionados dentro da carteira.
- **Clientes — pagamento** — Barras horizontais monetárias com os clientes ordenados pelo valor total pago (R$), Top N. Aponta os clientes de maior receita do comercial.
- **Agentes — pagamento** — Barras horizontais monetárias com os agentes por valor total recebido (R$), Top N. Mostra a quem foram os maiores pagamentos.

## GS Acionamento — Visão Coordenador
**O que é:** Visão operacional (sem KPIs financeiros) do coordenador sobre missões, pernoites, agentes, clientes e responsáveis.
**Indicadores (KPIs):** Acionamentos, Missões iniciadas, Agendadas, Pernoites, Canceladas
**Gráficos:**
- **Missões — situação** — Barras verticais com o funil/status das missões em seis buckets: Pendentes, Agendadas, Missão aceita (total de aceitas), Em andamento, Finalizada e Canceladas. "Em andamento" = iniciadas menos concluídas; a legenda esclarece que "Missão aceita" contém as em andamento mais as finalizadas. Serve para ler de relance a distribuição do estado das missões.
- **Pernoites** — Barras verticais com quatro categorias: Total, Aprovados, Recusados e Aguardando cliente. Mostra o volume de pernoites e como se dividem entre aprovação, recusa e pendência do cliente.
- **Agentes — mais acionados** — Barras horizontais com os agentes que mais atenderam acionamentos, Top N. Ranking de demanda por agente.
- **Agentes — mais pagos** — Barras horizontais monetárias com os agentes por valor total recebido (R$), Top N. (Exibe R$ apesar de os KPIs desta visão ocultarem valores.)
- **Clientes — mais acionam** — Barras horizontais com os clientes que mais acionaram no período, Top N. Ranking de clientes por volume.
- **Clientes — mais pagam** — Barras horizontais monetárias com os clientes por valor total faturado (R$), Top N.
- **Responsáveis pelos agentes** — Barras horizontais com os acionamentos por responsável, Top N; o hover traz os agentes distintos. Mostra a carga de acionamentos concentrada em cada responsável.

## GS Acionamento — Visão Gerente
**O que é:** Visão do gerente com tudo do coordenador mais um bloco de responsáveis com dados financeiros (custo, faturamento e lucro).
**Indicadores (KPIs):** Acionamentos, Missões iniciadas, Pernoites, Faturamento bruto, Pago a agentes, Lucro total
**Gráficos:**
- **Missões — situação** — Igual ao do coordenador: barras verticais com Pendentes, Agendadas, Missão aceita, Em andamento (iniciadas − concluídas), Finalizada e Canceladas.
- **Pernoites** — Igual ao do coordenador: barras com Total, Aprovados, Recusados e Aguardando cliente.
- **Agentes — mais acionados** — Barras horizontais com os agentes com mais acionamentos atendidos, Top N.
- **Agentes — mais pagos** — Barras horizontais monetárias com os agentes por valor total recebido (R$), Top N.
- **Clientes — mais acionam** — Barras horizontais com os clientes que mais acionaram, Top N.
- **Clientes — mais pagam** — Barras horizontais monetárias com os clientes por valor total faturado (R$), Top N.
- **Responsáveis pelos agentes** — Barras horizontais com acionamentos por responsável, agentes distintos no hover, Top N.
- **Acionamentos por responsável** — Barras horizontais com o volume de acionamentos por responsável, Top N. Complementa o bloco de responsáveis exclusivo do gerente.
- **Custo por responsável** — Barras horizontais monetárias com o custo com agentes atribuído a cada responsável (R$), Top N. Mostra onde se concentra o gasto com agentes.
- **Responsável — faturamento × lucro** — Barras agrupadas por responsável com Faturamento e Lucro lado a lado, Top N. Cruza receita e lucro gerados por responsável.

## GS Acionamento — Visão Cliente
**O que é:** Visão da frota de um cliente específico (veículos, serviços, atrasos, rotas e regiões), acessada pelo token do cliente e SEM nenhum valor monetário (regra da operação).
**Indicadores (KPIs):** Acionamentos, Concluídos, Validados, KM rodado, Média de atraso
**Gráficos:**
- **Veículos mais acionados** — Barras horizontais distribuindo os acionamentos por placa de veículo, maior no topo, Top N. Mostra quais veículos da frota mais demandaram acionamentos.
- **Serviços mais solicitados** — Barras horizontais com a distribuição dos acionamentos por tipo de serviço (rótulo "código · nome da variação"), Top N. Identifica os serviços mais requisitados.
- **Início no horário × com atraso** — Barras verticais com dois grupos: missões que começaram No horário e Com atraso. Considera só missões avaliadas (com foto de início e horário agendado). Mede a pontualidade de início.
- **Tempo médio de atraso** — Barras horizontais em minutos com Atraso médio (foco) e Maior atraso (pior caso), das missões iniciadas com atraso. Rótulos amigáveis em h/min (ex.: "2h 14min"). Quantifica a gravidade dos atrasos.
- **Acionamentos por estado** — Barras horizontais com os acionamentos por UF, Top N; acionamentos sem estado registrado aparecem como "Não informado". A região é a de atuação do agente acionado, não a do trajeto.
- **Cancelamentos por mês** — Barras verticais com o total de acionamentos cancelados mês a mês. Acompanha a evolução dos cancelamentos.
- **Pernoites aprovados por mês** — Barras verticais com os pernoites aprovados pelo cliente, mês a mês. Mostra a tendência de pernoites autorizados.
- **Rotas mais solicitadas** — Tabela (só na grade web) listando os trajetos origem → destino com mais acionamentos, numerados e com a contagem por rota, Top N. Revela os pares de origem/destino mais frequentes da frota.

## Nestlé — GS Controller
**O que é:** Operação que acompanha o parque de rastreadores e a logística de containers de café da Nestlé, usando exclusivamente a plataforma nova GS Controller (API v2), espelhada a cada ~1h30. Organiza-se em quatro abas: Viagens, Equipamentos, Grid e Alertas.
**Indicadores (KPIs) — Viagens:** Viagens (total) · Finalizadas · Em viagem · Duração média (dias) · Fazendas de origem · Destinos.
**Indicadores (KPIs) — Equipamentos:** Equipamentos (total) · Em estoque na Golden Sat · No destino · Em viagem · Estoque cliente · Extraviados.
**Indicadores (KPIs) — Grid:** Grid (total) · Em estoque na Golden Sat · No destino · Em viagem · Estoque cliente · Tempo médio até destino (dias) · Em quarentena.
**Gráficos:**
- **Viagens iniciadas × finalizadas por mês** — Barras agrupadas (duas por mês) comparando quantas viagens começaram e quantas foram encerradas. A leitura direta é o "gap": quando iniciadas superam finalizadas, o backlog de viagens em aberto cresce. Finalizações com data no futuro (erro de cadastro) são ignoradas; meses sem movimento aparecem como zero.
- **Viagens por mês (data de início)** — Barras verticais contando viagens pela data de início, cobrindo do primeiro ao último mês com dados (vazios em zero). Serve para ver a sazonalidade e o volume de embarques ao longo do tempo.
- **Viagens por destino final** — Barra horizontal com a contagem por destino (portos/terminais no exterior), até 15, maior no topo. Nomes normalizados (variações de grafia somam numa barra só). Mostra para onde escoa o volume marítimo; focável por clique.
- **Viagens por fazenda de origem** — Barra horizontal com a contagem por fazenda produtora, maior no topo. Revela quais fazendas concentram os embarques; focável por clique.
- **Duração das viagens (início → chegada)** — Distribuição das viagens concluídas em três faixas: menos de 30 dias, 30 a 60, e mais de 60. Cor única (não semáforo): duração maior é o tempo natural da rota marítima, não um problema. A leitura é "onde se concentra".
- **Viagens finalizadas por mês** — Barras contando viagens pela data de finalização. Mostra o ritmo de encerramento das viagens, complementando o volume de início.
- **Equipamentos por modelo** — Barra horizontal com a contagem por modelo (Guardian, Tetis, Sensor de Porta etc.), maior no topo. Dá o tamanho relativo de cada modelo no parque; focável.
- **Equipamentos por status de estoque** — Barra horizontal por status, com cores fixas (base = dourado, destino = marrom, viagem = âmbar, cliente = verde, extraviado = vermelho). Composição do parque por situação física; focável.
- **Equipamentos por fazenda de destino** — Barra horizontal contando equipamentos por fazenda de destino, maior no topo. Onde os equipamentos estão alocados; focável.
- **Equipamentos por cliente** — Barra horizontal por cliente contratante, maior no topo. Segmenta o parque por cliente; focável.
- **Status de estoque por modelo** — Barras horizontais empilhadas em 100%: dentro de cada modelo, a proporção de cada status de estoque. A normalização torna modelos de tamanhos diferentes comparáveis (o total absoluto vem entre parênteses no eixo; o número por status no hover).
- **Equipamentos em campo (GPS real)** — Mapa que plota os equipamentos pela coordenada real, coloridos por status. Só mostra posições confiáveis ("Em Viagem" e "No Destino"), omitindo os "na Base" com GPS congelado. Agrega por célula de ~11 km (um porto vira uma bolha só); enquadramento robusto a pontos isolados.
- **Grid por status da operação** — Barra horizontal por status do grid, cores fixas, maior no topo. Visão geral de em que etapa está cada item do grid internacional; focável.
- **Grid por destino (exterior)** — Barra horizontal por destino (normalizado, sem vazios), maior no topo. Concentração de itens por destino internacional; focável.
- **Grid por local de entrega (fazenda)** — Barra horizontal por local de entrega (sem vazios), maior no topo. Quais fazendas/locais concentram os itens do grid; focável.
- **Faixa de SLA — tempo por etapa (mediana, dias)** — Barra horizontal com o tempo mediano de cada etapa da cadeia: inserção→porto, porto→embarque, viagem marítima, desembarque→destino e o total inserção→destino. Preserva a ordem da cadeia (não ordena por valor); usa mediana para resistir a outliers.
- **Chegada no destino em dias** — Distribuição em faixas de semáforo do tempo entre inserção e chegada: até 2 semanas (verde), 2 a 4 (âmbar), mais de 4 (vermelho). Indica quão rápido os itens chegam.
- **Tempo até o destino por destino (mediana, dias)** — Barra horizontal com o tempo mediano (inserção→chegada) por destino, só destinos com ≥ 5 itens, do mais lento (topo) ao mais rápido. Identifica rotas-gargalo; o hover mostra a quantidade que sustenta o número.
- **Situação da chegada** — Rosca dividindo o grid entre "Chegou ao destino" (verde) e "Em aberto" (âmbar), com o total no centro. Dá em um relance a fração da operação ainda pendente.
- **Itens em aberto por tempo parado** — Distribuição da idade dos itens ainda sem chegada, até hoje, em faixas: até 30, 30–60, 60–90 e mais de 90 dias (verde→vermelho). Quanto mais velho sem chegar, mais crítico.
- **Container por porto/local** — Barra horizontal contando containers por porto/local (normalizado, sem vazios), maior no topo. Onde os containers estão passando na cadeia portuária.
- **Grid por fornecedor** — Barra horizontal por fornecedor/cliente do equipamento. Segmenta o grid por fornecedor; focável.
- **Inserções por mês (data de inserção)** — Barras contando itens do grid pela data de inserção (timeline contínua). O ritmo de entrada de novos itens no grid.
- **Dados do grid (tabela)** — Tabela com ID, Cliente, Modelo, Destino, Status, Container e BL, com ordenação, filtro e busca. Detalhamento linha a linha da aba Grid.
- **Alertas** — Aba dedicada que computa pontos de atenção do próprio dado, rotulada com a contagem total (ex.: "Alertas (71)"). São três: itens do grid parados há mais de 90 dias sem chegar (crítico); equipamentos extraviados (crítico); chegadas com data no futuro, sinalizando erro de cadastro (atenção). Cada um lista os itens afetados.

## Nestlé — Legado
**O que é:** Card com as informações antigas do sistema legado da Nestlé (grid internacional / INT). Fonte: tabela espelhada do INT (uma linha por equipamento), com abas Dashboards, Visualização (telão) e Dados, e filtro por período pela data de cadastro.
**Indicadores (KPIs) — Operação:** Quantidade em contrato · Em estoque na Golden Sat · Em estoque nas fazendas · Em trânsito · Aguardando logística reversa.
**Indicadores (KPIs) — Alertas:** Alertas (quarentena) · Fora da operação (danificado + extraviado) · Perdido (extraviado) · Equipamento danificado.
**Gráficos:**
- **Equipamentos em estoque por fazenda** — Barra horizontal com equipamentos em "Estoque Cliente" por fazenda (até 15, maior no topo), só fazendas de verdade (exclui não-produtores). Onde está o estoque instalado no cliente.
- **Equipamentos em trânsito (em viagem) por cliente** — Barra horizontal contando equipamentos "Em viagem" por fazenda/cliente. De quais origens saem os equipamentos que estão viajando.
- **Chegaram no destino (no destino) por cliente** — Barra horizontal com equipamentos "No destino" por fazenda/cliente. A origem dos equipamentos que já chegaram.
- **Chegada no destino em dias (tempo de viagem)** — Distribuição em faixas de semáforo do tempo de viagem dos "No destino": menos de 2 semanas (verde), 2 a 4 (âmbar), mais de 4 (vermelho). Reproduz o "ARRIVED AT DESTINATION / DAYS" do sistema antigo.
- **Aguardando logística reversa por destino** — Barra horizontal com equipamentos "Retirado, Ag. Envio" por destino (variações de nome fundidas), maior no topo. Onde há equipamentos parados esperando iniciar o retorno.
- **Logística reversa (aguardando embarque internacional) por destino** — Barra horizontal com equipamentos "Aguardando Embarque Internacional" (já voltando) por destino. Distingue o "já voltando" do "aguardando iniciar".
- **Container Status (por porto)** — Barra horizontal com containers por porto (campo local), só os que já têm data em Porto Brasil. O casamento de portos é por palavra-chave (o campo tem grafia caótica); não-portos ficam de fora.
- **Mapa — equipamentos ativos por destino** — Mapa geográfico com bolhas por destino internacional (tamanho ∝ quantidade) e linhas de fluxo saindo da origem (Minas, em dourado) até cada destino. Só equipamentos ativos; traz ao lado a lista dos maiores destinos.
- **Faixa de SLA — tempos médios por etapa (dias, mediana)** — Painel de tiles, um por etapa do fluxo (inserção, tráfego nacional, viagem marítima, terminal internacional, transporte internacional, remoção no destino, envio Brasil, chegada Brasil, SLA internacional) mais o "Tempo médio de retorno" (ciclo completo). Cada tile mostra a mediana em dias (mediana por causa de outliers de cadastro).
- **Inserções por ano** — Painel de tiles com a contagem de inserções por ano, mais o total. Evolução histórica do volume cadastrado no grid legado.
- **Dados (tabela)** — Tabela com ID, Fazenda, Destino, BL, Container e Status, com ordenação e filtro; detalhamento linha a linha do grid legado.

## Sompo Seguros
**O que é:** Operação de preservação de carga da Sompo Seguros, com duas áreas — Acionamentos (lidos da planilha Excel: DATA, CLIENTE, LAT/LONG, CIDADE/UF, VEÍCULO, TIPO) e Iscas (inventário de rastreadores lido das planilhas GRID, posições por transportadora e cadastro de clientes). A aba Acionamentos responde aos filtros de período/cliente/UF; a aba Iscas é independente desses filtros.
**Indicadores (KPIs) — Acionamentos:** Acionamentos · Clientes · Estados · Cidades · Período
**Indicadores (KPIs) — Iscas:** Iscas · Em uso · Não utilizadas · Transportadoras · Clientes
**Gráficos:**
- **Acionamentos mensais** — Série temporal em barras que conta os acionamentos mês a mês. A timeline é contínua: meses sem acionamento aparecem como zero, então dá pra ver vazios e sazonalidade sem saltos de eixo. Gráfico principal de volume no tempo; respeita os filtros de período, cliente e UF.
- **Acionamentos por ano** — Barras verticais com a contagem por ano, ordenadas cronologicamente, valor acima de cada barra. O eixo trata os anos como categorias. Recorte anual rápido para tendência de longo prazo.
- **Acionamentos por estado (UF)** — Barras horizontais com a contagem por UF (extraída do sufixo "/UF" da Cidade), até 15 estados, maior no topo. Mostra onde a operação se concentra geograficamente.
- **Top cidades** — Barras horizontais com as cidades de maior volume (top 12). Complementa o gráfico por UF descendo ao nível municipal.
- **Localização dos acionamentos (GPS)** — Mapa (carto-positron, Brasil) que plota os acionamentos por GPS válido, agregando em bolhas por local; o tamanho cresce com a quantidade. O hover mostra quantos acionamentos há em cada bolha. Leitura espacial fina da operação.
- **Iscas por status** — Barras horizontais que contam as iscas do inventário (GRID) por status (Em uso / Não utilizada). Mostra a composição do parque entre em uso e ocioso. Independe dos filtros de acionamento.
- **Iscas por transportadora** — Barras horizontais com a quantidade de iscas por transportadora (EMPRESA). Revela como o parque está distribuído entre as transportadoras. Independe dos filtros.
- **Localização das iscas (GPS)** — Mapa de bolhas com a última posição de cada isca (dedup por id, leitura mais recente), das planilhas "Man Sompo-<transportadora>". Mostra a dispersão física da frota rastreada.
- **Clientes por gerenciadora** — Barras horizontais com a contagem de clientes por gerenciadora (top 10), do cadastro CLIENTES SOMPO. Mostra sob quais gerenciadoras a carteira está distribuída.
- **Clientes por tipo de contrato** — Barras horizontais com a contagem de clientes por tipo de contrato (top 10). Perfil comercial da carteira segundo a modalidade de contrato.

## Carrefour
**O que é:** Operação que combina acionamentos de preservação de carga e a frota rastreada (iscas/rastreadores) do Carrefour, com mapa de calor geográfico e SLA calculado dos horários. Lê dois CSVs (ETL próprio): acionamentos (origem/destino, horários, SLA, km) e dispositivos (lat/long reais), divididos em iscas (lote "NOVO") e rastreadores (frota). Tem filtro por operação SP/RJ, período, dias da semana e cross-filter.
**Indicadores (KPIs) — Acionamentos:** Acionamentos · Rotas distintas · Regiões (destinos) · Motoristas · Km total · Dias operados · SLA médio (solic.→início) · Acionamentos rápidos (≤30 min)
**Indicadores (KPIs) — Rastreadores/Iscas:** Rastreadores/Iscas no GRID · Reportando (≤7 dias) · Paradas (>30 dias) · Acionamentos com rastreador/isca
**Gráficos:**
- **Acionamentos por mês** — Barras verticais com os acionamentos por mês, valor acima de cada barra. Volume operacional mês a mês. Clicável no cross-filter (recorta a aba por aquele mês).
- **SLA de acionamento (solic. → início)** — Barras verticais em faixas de semáforo do tempo entre solicitação e início: ≤30, 31–60, 61–120 e >120 min (verde→vermelho). Distribuição do tempo de resposta; focável por faixa.
- **Rotas mais acionadas (origem → destino)** — Barras horizontais com as rotas (par origem→destino) de maior volume, top 12. A cor intensifica com o volume (não é risco por viagem). Aponta os trechos mais movimentados; clicável por rota.
- **Regiões mais acionadas (destino)** — Barras horizontais com os destinos de maior número de acionamentos (top 12). Mostra as regiões de entrega que mais demandam acionamento; focável por destino.
- **SLA médio por mês (tempo de resposta)** — Linha do SLA médio (solic.→início) em minutos por mês, com linha de referência no alvo de 45 min. Tendência do tempo de resposta versus meta.
- **Duração do acompanhamento (início → fim)** — Barras verticais com a duração em campo em faixas (Até 1h, 1–2h, 2–3h, >3h). Sem semáforo de propósito (mais longo não é pior). Focável por faixa.
- **Acionamentos por horário do dia** — Barras verticais com a distribuição intradiária pela hora da solicitação (00h–23h). Mostra os picos de demanda ao longo do dia; clicável por hora.
- **Agentes com mais acionamentos** — Barras horizontais com o ranking de agentes que mais atenderam (top 12). Identifica quem mais opera; focável por agente.
- **Rotas que mais rodam com rastreador** — (Rastreadores) Barras horizontais com as rotas cujo veículo tem rastreador, cruzando placa do motorista com placa dos dispositivos (top 12). Cobertura parcial; mostra onde o rastreamento acompanha a operação.
- **Cobertura de rastreador por mês** — (Rastreadores) Linha com o % de acionamentos com veículo rastreado por mês. Indica a adoção do rastreamento ao longo do tempo.
- **Rastreadores mais acionados** — (Rastreadores) Barras horizontais em que cada barra é um veículo (placa) e o número é quantos acionamentos ele acompanhou (top 12). Aponta os veículos mais usados.
- **Iscas por estado** — (Iscas) Barras horizontais com a distribuição das iscas do lote "Novo" por UF (extraída do endereço do último GPS). Usado porque esse lote não cruza com os acionamentos.
- **Última comunicação por isca** — (Iscas) Barras horizontais com os dias desde o último GPS por dispositivo (pior no topo, top 15), semáforo verde ≤7 / âmbar ≤30 / vermelho acima. Expõe iscas paradas ou possivelmente perdidas.
- **Mês do último sinal** — (Iscas) Barras verticais que contam as iscas pelo mês do último sinal (timeline contínua). À esquerda as paradas há mais tempo; à direita as que reportaram mais recentemente.
- **Mapa de calor — concentração geográfica da frota** — Mapa com camada de densidade sobre o GPS real dos dispositivos (azul→âmbar→vermelho = maior concentração), mais marcadores individuais com nome e placa no hover. Zoom/centro automáticos. Presente nas abas Rastreadores e Iscas, cada uma sobre seu parque.

## Jamef
**O que é:** Operação que acompanha as missões de transporte da Jamef, com drill-down estado→zona. Fonte: planilha Excel (id_missao, data, estado, zona, km, horas, horas_extras, km_extras).
**Indicadores (KPIs):** Total de Missões · Total de KM · Total de Horas · Horas Extras · KM Extras
**Gráficos:**
- **Missões no período** — Linha (área preenchida) com o volume de missões ao longo do tempo, agrupado por dia, semana ou mês conforme o filtro "Agrupar por" (padrão mês). Reflete só o estado selecionado quando há drill-down ativo. Serve para ler sazonalidade e picos.
- **Missões por estado** — Barras verticais com o total de missões por estado, ordenadas por volume. É a entrada do drill-down: clicar numa barra foca aquele estado (KPIs, zonas e "missões no período" passam a refleti-lo); clicar de novo limpa.
- **Missões por zona** — Barras horizontais das zonas com mais missões. Sem estado em foco mostra o top 15 com rótulo "Zona — Estado" (a mesma zona existe em vários estados); ao focar um estado, só as zonas dele.
- **Missões por dia da semana** — Barras verticais com a quantidade de missões por dia (seg a dom). Identifica os dias de maior movimento. Acompanha o estado em foco.
- **KM por estado** — Barras verticais com a soma da quilometragem por estado, ordenadas do maior para o menor. Destaca o estado em foco no drill-down.
- **Horas por estado** — Barras verticais com a soma das horas de missão por estado. Permite comparar carga de horas entre estados.
- **KM Extras por estado** — Barras verticais com a soma da quilometragem extra por estado (cor grafite, métrica "extra"). Acha onde há mais quilometragem além do previsto.
- **Horas Extras por estado** — Barras verticais com a soma das horas extras por estado. Indica os estados com maior excedente de horas.
- **Mapa de missões por estado** — Mapa (OpenStreetMap) com uma bolha por estado na capital, tamanho proporcional à raiz do nº de missões. Cobre BA, MG, PR, RJ, SP. (Fica de fora do PDF de exportação, pois não vira imagem estática.)

## Grupo Mateus — Rastreadores
**O que é:** Operação que monitora rastreadores de temperatura/posição da frota do Grupo Mateus. Fonte: aba "Temperatura e Posições" do Excel (ID, Hora, Coordenadas, Localização, TEMPERATURA, BATERIA); a placa vem do prefixo do ID e a cidade da Localização.
**Indicadores (KPIs):** Total de registros · Temperatura média · Temperatura mínima · Temperatura máxima · Leituras de frio (< 0 °C) · Leituras de calor (> 30 °C) · Menor bateria
**Gráficos:**
- **Temperatura diária — mínima, média e máxima** — Linha com três séries (média, mínima, máxima) por dia, com referência tracejada em 0 °C. Permite acompanhar a variação térmica diária e detectar dias fora da faixa.
- **Volume de registros por dia** — Barras verticais com a quantidade de leituras por dia. Serve para checar a cobertura/continuidade da telemetria e achar dias com falha ou pico.
- **Nível de bateria dos dispositivos** — Barras horizontais com a distribuição por faixa: Crítico (<30%), Baixo (30–49%), Normal (50–79%) e Cheio (≥80%). Valores 0 são tratados como "sem leitura". Cores do vermelho ao verde.
- **Cidades mais frequentes** — Barras horizontais com o top 10 de cidades por número de registros. Clicável (cross-filter) por cidade. Mostra onde os veículos mais transmitem.
- **Registros por hora do dia** — Barras verticais com o volume de leituras por hora (0h–23h). Padrão de transmissão ao longo do dia; clicável por horário.
- **Registros por dia da semana** — Barras verticais com o volume de leituras por dia (seg a dom). Dias de maior/menor atividade; clicável por dia da semana.
- **Distribuição de temperatura** — Barras verticais com a contagem por faixa de temperatura (<0, 0–10, 10–20, 20–30, ≥30 °C), do azul (frio) ao vermelho (calor). Em que intervalos as leituras se concentram.
- **Comparativo por placa** — Subplots (mini-barras), um por métrica, comparando as placas: Total, Temp. média/mín/máx, Frio, Calor e Menor bateria. Resolve a diferença de escala entre métricas; placa identificada por cor.
- **Mapa de registros por cidade** — Mapa (OpenStreetMap) agregado por cidade, bolha no centro médio das leituras; tamanho/cor pela quantidade; hover com cidade, nº de registros e temperatura média.

## Parada Segura
**O que é:** Operação que acompanha as paradas e check-lists de viagem, conectada à API gsparadaweb. KPIs e gráficos são configurados por dados (declarativa); a coluna de data é "Data/Hora".
**Indicadores (KPIs):** Dias de operação · Veículos assegurados · Transportadores assegurados · Motoristas atendidos · Taxa de conformidade (% Inconformidade = "NÃO") · Pontualidade na saída (% "No prazo") · Aderência ao projeto (% "Ciente do projeto = SIM") · Iscas inseridas
**Gráficos:**
- **Controle mensal** — Barras com a evolução mensal do número de paradas/check-lists (agrega Data/Hora por mês). Tendência de volume ao longo dos meses.
- **Controle semanal** — Barras com a distribuição das paradas por dia da semana. Em quais dias a operação concentra mais paradas.
- **Fluxo de parada por horário** — Linha com a distribuição das paradas por hora do dia (24h). Padrão horário do fluxo de paradas; ajuda a identificar picos.
- **Transportadores** — Barras horizontais (top 12) com a contagem de paradas por transportadora. Quais transportadores mais aparecem.
- **Tipo de parada** — Barras horizontais (top 10) com a contagem por tipo de parada. Composição das paradas por categoria.
- **Período de parada** — Barras com a contagem por período do dia (manhã/tarde/noite). Em qual turno a operação se concentra.
- **Divisão de parada por postos** — Barras horizontais (top 12) com a contagem por posto (exclui "Outro/Não informado"). Os postos mais usados.
- **Inconformidades por tipo** — Barras horizontais (top 10) com a contagem por tipo de inconformidade, excluindo "NÃO" (conformes), para destacar só as ocorrências reais. Complementa o KPI de Taxa de conformidade.

## Waker
**O que é:** Painel de acompanhamento do app Waker, agregando o desempenho de segurança de direção por empresa monitorada. Fonte: base agregada da Waker (totais por empresa).
**Indicadores (KPIs):** Empresas monitoradas · Total de viagens · Motoristas · KM rodados · Score médio · Eventos de risco
**Gráficos:**
- **Top empresas por viagens** — Ranking horizontal das 10 empresas com maior volume de viagens. Identifica quais clientes concentram a maior operação.
- **Top empresas por KM rodados** — Ranking horizontal das 10 empresas por quilometragem total. Complementa o de viagens mostrando esforço em distância (distingue muitas viagens curtas de poucas longas).
- **Distribuição de comportamentos** — Colunas somando os eventos por estado comportamental: Atenção, Distração, Fadiga e Sonolência. Qual risco comportamental é mais frequente na operação.
- **Distribuição de emoções** — Colunas somando eventos por emoção: Estresse, Neutro, Felicidade e Tristeza. Caracteriza o estado emocional predominante dos motoristas.
- **Atenção por dia da semana** — Colunas com um valor por dia (Seg a Dom) somando os eventos de atenção. Em quais dias há mais registros de atenção.
- **Telemetria — direção agressiva** — Colunas somando Frenagens bruscas e Acelerações bruscas. Termômetro de direção agressiva na frota.

## Waker · Motoristas
**O que é:** Sub-painel focado em ranking e desempenho por motorista (base agregada por motorista).
**Indicadores (KPIs):** Motoristas · Score médio · Total de viagens · KM rodados · Eventos de risco
**Gráficos:**
- **Top motoristas por eventos de risco** — Ranking horizontal dos 10 motoristas com mais eventos de risco. Principal lente para priorizar coaching/segurança.
- **Top motoristas por viagens** — Ranking horizontal dos 10 mais ativos por viagens. Contextualiza os números de risco (quem roda mais tende a ter mais eventos absolutos).
- **Top motoristas por KM rodados** — Ranking horizontal dos 10 por quilometragem total. Útil para normalizar eventos de risco por exposição em KM.
- **Distribuição de comportamentos** — Colunas somando Atenção, Distração, Fadiga e Sonolência de todos os motoristas. Mix de riscos comportamentais da equipe.

## Waker · Horários
**O que é:** Sub-painel dedicado a horários críticos: nível médio de atenção por hora do dia (base agregada por hora).
**Indicadores (KPIs):** Atenção média (%) · Atenção mínima (%) · Hora mais crítica
**Gráficos:**
- **Atenção média por hora do dia** — Série que plota o nível médio de atenção por hora (00h–23h). Os vales indicam as janelas mais críticas (menor atenção). Serve para planejar pausas/escala.

## Waker · Análise Individual
**O que é:** Sub-painel que monta o perfil de risco de um único motorista escolhido no filtro (comportamentos, emoções e atenção por dia).
**Indicadores (KPIs):** Score médio · Viagens · KM rodados · Eventos de risco
**Gráficos:**
- **Comportamentos** — Colunas com os eventos por comportamento (Atenção, Distração, Fadiga, Sonolência) do motorista selecionado. Qual risco predomina no perfil individual.
- **Emoções** — Colunas com os eventos por emoção (Estresse, Neutro, Felicidade, Tristeza) do motorista selecionado. Estado emocional predominante daquele condutor.
- **Atenção por dia da semana** — Colunas com um valor por dia (Seg a Dom) somando os eventos de atenção do motorista selecionado. Padrões individuais ao longo da semana.

## Waker · Eventos
**O que é:** Sub-painel com o mapa e o compliance dos eventos mais recentes (últimos 3000 registros) da Waker, com geolocalização e tipo de comportamento por evento.
**Indicadores (KPIs):** Eventos (recentes) · Obstruções de câmera · Sonolência · Distração
**Gráficos:**
- **Mapa de eventos** — Mapa que plota cada evento recente por coordenada, com o comportamento no hover. Onde os eventos estão ocorrendo; identifica concentrações regionais/rotas.
- **Eventos por comportamento** — Distribuição (top 10) que conta os eventos recentes por tipo de comportamento. Evidencia compliance e uso indevido (ex.: obstrução de câmera).

## JSL
**O que é:** Painel de acompanhamento das operações logísticas da JSL, baseado em alarmes/eventos por placa (Número da placa, Tipo de alarme, Hora de início).
**Indicadores (KPIs):** Total de alarmes · Placas afetadas · Tipos de alarme · Último alarme
**Gráficos:**
- **Dias da semana** — Distribui os alarmes pelos dias da semana (a partir de "Hora de início"). Em quais dias os alarmes se concentram.
- **Horários** — Distribui os alarmes por horário do dia. Faixas de horário com mais ocorrências; identifica janelas críticas.
- **Eventos** — Distribuição (top 10) que conta os alarmes por Tipo de alarme. Quais tipos são mais comuns.
- **Ranking (Top 10 placas)** — Distribuição (top 10) que conta os alarmes por Número da placa. Os veículos que mais acionaram alarmes.

## Tags
**O que é:** Operação de inventário dos dispositivos (tags) da tabela de devices; o filtro de período opera sobre "Criado em" (data de cadastro).
**Indicadores (KPIs):** Total de tags · Com rótulo · Operadores distintos · Idade média (dias)
**Gráficos:**
- **Cadastros por mês** — Barras com quantas tags foram cadastradas em cada mês (por "Criado em"), eixo "mar/2026". Volume de novos cadastros; clicar num mês aplica cross-filter.
- **Crescimento da frota** — Linha com o total acumulado de tags ao longo do tempo (eixo "dd/mm", soma cumulativa). A inclinação indica a velocidade de crescimento.
- **Top 10 rótulos** — Barras com os 10 rótulos mais frequentes (quem concentra mais tags). Clicar num rótulo aplica foco naquele operador/cliente.
- **Idade dos cadastros** — Barras com a distribuição por tempo desde o cadastro em cinco faixas (Até 1 mês, 1–3, 3–6, 6–12 meses, Mais de 1 ano). Avalia a maturidade/renovação do parque.
