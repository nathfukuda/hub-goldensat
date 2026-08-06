# Hub Carrefour — Guia dos Dashboards

Documento de referência dos indicadores e gráficos da operação **Carrefour** no Hub Golden Sat.
Explica, para cada elemento: **o que mostra**, **de onde vem o dado**, **como é calculado**, **como ler** e as **ressalvas**.

> Página no Hub: `/dashboards/carrefour` · Código: [pages/carrefour.py](../pages/carrefour.py) · ETL: [scripts/etl_carrefour.py](../scripts/etl_carrefour.py)
> Versão em PDF (para apresentar): [carrefour_dashboards.pdf](carrefour_dashboards.pdf) — gerada por [scripts/gerar_pdf_carrefour_dashboards.py](../scripts/gerar_pdf_carrefour_dashboards.py).

---

## 1. Origem dos dados

Duas bases, geradas pelo ETL a partir dos Excel crus (pasta `Desktop\Carrefour`):

| Base | Arquivo gerado | Conteúdo | Linhas |
|---|---|---|---|
| **Acionamentos** | `data/raw/carrefour.csv` | 1 linha = 1 acionamento (RJ 2025/2026 + SP): origem/destino, horários, SLA e km | 1.147 |
| **Rastreadores** | `data/raw/carrefour_iscas.csv` | 1 linha = 1 rastreador da frota (fonte RASTREADOR), com GPS real | 25 |

- **Período dos acionamentos:** 01/10/2025 a 18/07/2026.
- **Reprocessar** (quando os Excel mudarem): `python scripts/etl_carrefour.py`.
- **SLA:** diferença entre o horário de solicitação e o de início do acompanhamento, em minutos — é o *tempo de resposta*.
- **Coordenadas dos rastreadores:** vieram sem a vírgula decimal; o ETL normaliza para a faixa do Brasil.
- Todos os gráficos respeitam os filtros do topo (**operação SP/RJ** e **período/datas/dias**) — ao trocar, tudo recalcula.

> Obs.: a base de dispositivos também tem um lote de **iscas** (Carrefour Novo), hoje **fora da visão do cliente** — o código existe em `pages/carrefour.py` (`_tab_iscas`), mas a aba foi removida.

---

## 2. Seletor de operação (SP / RJ)

No topo há um seletor **Todos / Rio de Janeiro (RJ) / São Paulo (SP)** que recorta **tudo de uma vez** — acionamentos e rastreadores, em todas as abas.

- **Acionamentos** filtram pela coluna `uf`; **rastreadores**, pela UF extraída do endereço do GPS (sigla ou nome do estado por extenso).
- Distribuição: **RJ 1.127 acionamentos** · **SP 20**. Em SP o volume é pequeno (os gráficos ficam esparsos).
- Em **Todos** nada é perdido; em RJ/SP você vê só a fatia daquele estado.

---

## 3. KPIs (cartões no topo)

### Aba Acionamentos — Operação
| KPI | Como é calculado |
|---|---|
| **Acionamentos** | Contagem de linhas |
| **Rotas distintas** | Nº de pares (origem, destino) únicos |
| **Regiões (destinos)** | Destinos únicos |
| **Motoristas** | Motoristas únicos |
| **Km total** | Soma de `km_total` |
| **Dias operados** | Datas únicas |

### Aba Acionamentos — SLA
| KPI | Como é calculado |
|---|---|
| **SLA médio (solic.→início)** | Média do SLA. Cor: verde ≤ 45 min, âmbar ≤ 90, vermelho acima |
| **Acionamentos rápidos (≤ 30 min)** | % com SLA ≤ 30 min |

### Aba Rastreadores
| KPI | Como é calculado |
|---|---|
| **Rastreadores no GRID** | Contagem de dispositivos (fonte RASTREADOR) |
| **Reportando (≤ 7 dias)** | Último GPS há 7 dias ou menos |
| **Paradas (> 30 dias)** | Último GPS há mais de 30 dias |
| **Acionamentos com rastreador** | Acionamentos cujo veículo tem rastreador (cruzamento por placa) |

---

## 4. Dashboard acionamentos

### 4.1 Acionamentos por mês
Volume por mês (cada barra = um mês). A soma das barras = total. **Atenção:** o último mês pode estar em aberto — uma queda no mês corrente não é necessariamente redução real.

### 4.2 SLA de acionamento (solic. → início)
Distribuição do tempo de resposta em faixas (≤ 30 / 31–60 / 61–120 / > 120 min). Semáforo — verde é rápido, vermelho é lento. Quanto mais massa à esquerda, melhor.

### 4.3 Rotas mais perigosas (origem → destino)
Rotas com mais acionamentos (top 12). Barras horizontais; quanto mais vermelha, mais acionamentos (mais risco). A origem é quase sempre "CD CARREFOUR", então a rota ≈ destino.

### 4.4 Regiões mais acionadas (destino)
Destinos com mais acionamentos (top 12). Mesmo dado do 4.3, focado no destino (rótulo mais limpo).

### 4.5 SLA médio por mês (tempo de resposta)
Evolução do tempo médio de resposta. Linha pontilhada verde = alvo de 45 min. Serve pra ver tendência.

### 4.6 Duração do acompanhamento (início → fim)
Distribuição de quanto tempo a operação fica em campo (Até 1h / 1–2h / 2–3h / > 3h). A maioria dura de 1 a 3 horas (~77%). Sem semáforo (mais longo não é necessariamente pior).

### 4.7 Acionamentos por horário do dia
Distribuição pela hora da solicitação. Pico forte às 6h; a manhã concentra ~77%. Útil pra dimensionar turno.

### 4.8 Agentes com mais acionamentos
Agentes que mais atenderam (top 12). Distribuição de carga entre agentes.

---

## 5. Dashboard rastreadores (frota)

### 5.1 Rotas que mais rodam com rastreador
Rotas cujo veículo tem rastreador (cruzamento por placa). Cobertura: ~711 dos 1.147 acionamentos.

### 5.2 Cobertura de rastreador por mês
% de acionamentos com veículo rastreado a cada mês. Começou em ~78%, caiu em fev/mar (~38%) e recuperou até ~79% em julho.

### 5.3 Rastreadores mais acionados
Cada barra é um veículo (placa); o número é quantos acionamentos ele acompanhou. FED-3840 (82), TTW1D09 (79) lideram — os veículos-chave da operação.

### 5.4 Mapa de calor — concentração geográfica da frota
Densidade sobre o GPS real dos rastreadores. Manchas vermelhas = maior concentração (o Rio se destaca). Fica no fim da aba e também é uma tela da Visualização.

---

## 6. Abas da página

| Aba | Para quê |
|---|---|
| **Dashboards acionamentos** | KPIs de volume/SLA + os gráficos de acionamentos (seção 4). |
| **Dashboard rastreadores** | KPIs da frota + rotas/cobertura/mais acionados + mapa (seção 5). |
| **Visualização** | Modo TV/telão: telas rotativas em tela cheia (acionamentos + rastreadores + mapa), cada uma rotulada. Setas ←/→ trocam a tela, espaço pausa, Esc sai. |
| **Dados** | Tabela dos acionamentos (ordenável e filtrável). |

---

## 7. Recursos da página

- **Filtros (topo):** operação SP/RJ + período/datas/dias — recortam tudo.
- **Foco ao clicar (cross-filter):** na aba Acionamentos, clicar numa barra (mês, faixa de SLA, rota, destino, hora, agente) recorta o painel inteiro para aquele valor; um chip **"Foco: … ✕"** aparece no topo — clique nele (ou na mesma barra) para limpar.
- **Exportar Excel:** o botão na barra de filtros baixa os acionamentos **já filtrados** em `.xlsx`.

---

## 8. Ressalvas e pendências

- **Origem = CD:** 1.114 dos 1.147 acionamentos partem do "CD CARREFOUR", então rota ≈ destino.
- **Mapa via GPS da frota:** a concentração geográfica vem do GPS dos rastreadores, não das coordenadas dos acionamentos.
- **De-para de local pendente:** para levar as regiões dos acionamentos ao mapa, é preciso mapear os códigos de destino (CAL, VVS, HMC…) para cidade/bairro. Esqueleto em `data/carrefour_locais.csv`.
- **SP com pouco dado:** só 20 acionamentos — no filtro SP os gráficos ficam esparsos.
- **Iscas fora:** o lote de iscas (Carrefour Novo) foi tirado da visão do cliente; o código segue no arquivo.
- **Banco:** hoje lê CSVs; o star schema (`models.py`) já prevê a migração para banco sem mudar os dashboards.
