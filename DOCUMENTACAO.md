# Hub Goldensat — Documentação do Sistema

> Plataforma web de dashboards operacionais do Grupo Goldensat. Centraliza, num
> único "hub", os painéis de várias operações (JSL, Tags, Rastreadores, Waker,
> Jamef, …), cada uma com seus KPIs, gráficos, filtros, modo TV e exportação —
> com acesso interno (admin/funcionário) e acesso externo por **token** para o
> cliente de cada operação.

---

## 1. Visão geral

O Hub é uma aplicação **Dash (Plotly) sobre Flask**. Cada "operação" é um
dashboard. Há dois públicos:

- **Interno** (Goldensat): admin e funcionários entram por `/login`, veem todas
  as operações, a área administrativa e a aba "Dados" (tabela crua).
- **Cliente externo**: entra por um link `/acesso/<token>` exclusivo da operação
  dele, vê só o(s) dashboard(s) da sua operação — sem catálogo, sem dados crus.

Cada operação reúne: **KPIs** (cartões de número no topo), **gráficos**,
**filtros** (período, dia da semana, recortes), um **modo Visualização/TV** para
telão, e **exportação** em Excel e PDF respeitando o filtro ativo.


---

## 2. Stack tecnológica

| Camada | Tecnologia |
|---|---|
| UI / framework web | **Dash 4** + **dash-bootstrap-components**, sobre **Flask 3** |
| Sessão / auth | **Flask-Session** (sessão em arquivo), **bcrypt** (hash de senha) |
| Dados | **pandas**, **numpy** |
| Gráficos | **Plotly** (+ **kaleido** para virar imagem no PDF) |
| PDF | **reportlab** |
| Excel | **openpyxl** (leitura de upload e exportação `.xlsx`) |
| Bancos de dados | **SQLAlchemy** + **psycopg2** (Postgres), **pymysql** (MySQL), **pyodbc** (SQL Server/ODBC) |
| Ingestão agendada | **Celery** + **Redis** (e um scheduler em processo como base) |
| APIs externas | **requests** |
| Servidor de produção | **gunicorn** (Docker) |

---

## 3. Arquitetura e estrutura de pastas

```
Hub/
├── app.py                  # Monta o app Dash, layout global (navbar+páginas+footer),
│                           # rotas Flask (/sair, /healthz), sessão, scheduler.
├── auth.py                 # Helpers de autenticação (is_admin, cliente_autenticado, hash).
├── celery_app.py           # App Celery (ingestão agendada).
├── pages/                  # Páginas Dash (cada arquivo = uma ou mais rotas).
├── components/             # Componentes de UI reutilizáveis.
├── data/                   # Camada de dados: fontes, ingestão, métricas, export, saúde.
├── assets/                 # CSS, JS estáticos, logos (servidos pelo Dash).
├── data/operacoes.json     # Registro declarativo das operações (config + acesso).
├── Dockerfile / docker-compose*.yml / Caddyfile   # Deploy.
└── requirements.txt
```

### Camada `pages/`

| Arquivo | Papel |
|---|---|
| `home.py` | Home: hub completo (admin) ou home reduzida do cliente (1 card por operação do grupo). |
| `base_operacao.py` | **Factory** — gera a página de uma operação (layout + todos os callbacks). Coração do sistema. |
| `dashboard.py` | Rota dinâmica `/dashboards/<id>` — atende operações **declarativas** (sem página própria). |
| `jsl.py`, `tags.py`, `rastreadores.py`, `jamef.py` | Operações de **código** (página dedicada). |
| `waker_individual.py` | Shim de rota da "Waker · Análise Individual". |
| `parada_segura.py` | Operação **declarativa custom** (`custom=True`) — KPIs/gráficos no `operacoes.json`; fonte API (ingestão). |
| `infinity.py` | Operação genérica (placeholder, inativa). |
| `acesso.py` | Tela de acesso do cliente — `/acesso/<token>` (senha + expiração). |
| `login.py` | Login interno (admin + funcionário) — `/login`. |
| `admin_dados.py` | Cadastro de **fontes de dados** (upload de planilha / conexão de banco / API). |
| `admin_operacoes.py` | Criar / editar / excluir operações e o acesso do cliente. |
| `admin_diagnostico.py` | `/admin/diagnostico` — visão única do estado do sistema. |
| `not_found_404.py` | Página 404 customizada. |

### Camada `components/`

`navbar`, `footer`, `page_layout` (cromo da página) · `dashboard_template`
(template da operação: abas, modo TV, cabeçalho) · `dashboard_card` (card da
Home) · `kpi_card` / `kpis_globais` (KPIs) · `chart` (gráfico declarativo
`go.Figure`) · `table` · `periodo_filter` (presets + intervalo de datas) ·
`exportar_excel` / `exportar_pdf` / `atualizar_btn` (botões de ação) ·
`skeleton` (loading) · `nova_operacao_modal` / `permissoes_modal` (modais admin)
· `tela_erro` (erro padronizado).

### Camada `data/`

| Módulo | Papel |
|---|---|
| `schema.py` | Dataclasses `Dashboard` e `KPI`. |
| `dashboards.py` | Lista `DASHBOARDS` carregada das operações; `reload_dashboards()`. |
| `operacoes_custom.py` | Persistência das operações em `operacoes.json` (criar/editar/token/senha). |
| `page_data.py` | Funções compartilhadas: `carregar_dados`, `aplicar_filtros`, constantes (`COLUNAS_TECNICAS`, `DIAS_SEMANA_PT`). |
| `source.py` / `db_source.py` / `readers.py` / `loaders.py` | Leitura das fontes (arquivo / banco). |
| `db_config.py` / `api_config.py` | Persistência das configs de conexão (banco / API). |
| `metricas.py` | **Motor declarativo** de KPIs e gráficos das operações custom. |
| `kpis.py` | Computa os KPIs do card da Home. |
| `cache.py` | Cache com TTL (3h) thread-safe. |
| `saude.py` | Estado de saúde por operação (ok / atrasado / erro / sem_dado). |
| `atualizacao.py` | Momento da última carga real de cada fonte. |
| `ingest_api.py`, `ingest_waker.py`, `scheduler.py`, `tasks.py`, `api_auth.py`, `ingestao_historico.py`, `ingestao_saude.py` | Subsistema de **ingestão** de APIs externas. |
| `pdf_export.py` | Geração do PDF do dashboard. |
| `excel_export.py` | Exportação padrão em `.xlsx` (todas as operações). |
| `permissions.py` / `introspect.py` | Permissões de visibilidade de colunas. |
| `usuarios.py` | Funcionários internos (`usuarios.json`). |
| `upload_validation.py` / `logo_processor.py` | Validação de upload e processamento de logo. |
| `mocks.py` | Dados mock (fallback quando não há fonte). |
| `rate_limit.py` | Rate limit da tela de acesso por token. |

---

## 4. Modelo de operação — declarativa vs. código

Existem **dois jeitos** de uma operação existir:

### a) Operação declarativa (sem código)
Criada pelo admin pela UI. Vive só como um registro em `data/operacoes.json`
(KPIs, gráficos, cores, acesso). É renderizada pela rota dinâmica
`/dashboards/<id>` (`pages/dashboard.py`), que chama a **factory**
(`make_operacao_page(..., custom=True)`). Os KPIs e gráficos são montados em
runtime pelo **motor declarativo** (`data/metricas.py`) a partir da config:

- **métricas** → cartões de KPI (tipos: contagem, soma, média, únicos, máximo,
  contagem condicional, texto).
- **gráficos** → catálogo de visualizações (tipos: distribuição, série temporal,
  dias da semana, horários, ranking, colunas, mapa…).

Quem usa: operações simples baseadas em planilha. Não precisa programar.

### b) Operação de código (página dedicada)
Quando a operação precisa de lógica que o declarativo não cobre (drill-down,
cálculos derivados, mapas customizados, coluna de data específica). Cada uma é
um arquivo em `pages/` com rota estática (`order=10`, que tem prioridade sobre a
dinâmica `order=100`). Exemplos: **JSL**, **Tags**, **Rastreadores**, **Jamef**.
Operações novas de código são desenhadas do zero e reaproveitam os **componentes**
compartilhados (template, filtros, export), mas têm seus próprios gráficos e
callbacks.

> O scanner de páginas do Dash só importa um arquivo de `pages/` se a string
> **`register_page`** aparecer no texto dele.

---

## 5. Fontes de dados

Cada operação resolve seus dados numa **cadeia de fallback** (em `data/page_data.py`):

```
Banco de dados  →  Arquivo (Excel/CSV)  →  Mock
```

- **Banco**: configurado em `/admin/dados` (Postgres / MySQL / SQL Server),
  com uma query SQL. Ex.: a **Tags** lê da tabela `devices_device` num
  PostgreSQL na AWS RDS.
- **Arquivo**: planilha Excel/CSV enviada pelo admin. Suporta **Excel
  multi-aba** (a operação fixa a aba; capas/índices são puladas).
- **Mock**: dados de exemplo, quando nenhuma fonte está configurada/acessível.

Se o banco falha (ex.: sem rede), cai pro arquivo; se não há arquivo, cai pro
mock — e a falha é registrada na **saúde** da operação.

**Colunas técnicas** (ex.: `stm_ms`, `etm_ms`, e qualquer coluna com prefixo `_`
como `_ingerido_em`/`_snapshot_data`) são escondidas da tabela e do export.

---

## 6. Autenticação e acesso

### Interno (Goldensat)
- `/login` valida admin e funcionários (`data/usuarios.json`) com **bcrypt**.
- A senha do admin vem do env **`ADMIN_SENHA_HASH`** (gerada por
  `auth.gerar_hash_senha`). Sem ela, o login de admin fica desabilitado.
- Admin vê tudo: catálogo completo, área `/admin`, e a aba "Dados".

### Cliente externo (por token)
- Cada operação tem um **token** (URL `/acesso/<token>`), uma **senha** (hash
  bcrypt) e um flag **acesso_ativo**.
- O cliente entra com a senha; a sessão dura **8h** e é protegida por **rate
  limit**. Depois do login, cai numa **home reduzida** (logo + card da operação).
- Operações de um mesmo **grupo** (ex.: os painéis do Waker) compartilham um
  ponto de acesso: o cliente entra uma vez e navega entre os painéis-irmãos.
- O botão **"Sair"** do cliente fica só na navbar (canto superior direito).

---

## 7. Anatomia de uma operação

Toda operação usa o `DashboardTemplate`, com **três abas**:

1. **Dashboards** — KPIs no topo + os gráficos.
2. **Visualização** — o **modo TV** (ver abaixo).
3. **Dados** — a tabela crua da fonte (**só admin**), com seletor de planilha
   (Excel multi-aba) e busca por coluna/valor.

**Filtros** (ficam fora das abas, valem para todas):
- **Período** — presets (7d, 30d, …) + intervalo de datas personalizado.
- **Dias da semana** — recorte multi-seleção.
- **Recortes específicos** da operação (ex.: placa no Rastreadores; estado na
  Jamef, que também é o "foco" do drill-down).

**Ações** (cabeçalho): Atualizar agora (limpa cache e recarrega), Exportar
Excel, Exportar PDF.

### Modo Visualização (TV / mural)
A aba "Visualização" entra em **tela cheia** (esconde a navbar, fundo escuro,
relógio) para exibir num telão. Quando há mais gráficos do que cabem numa tela,
eles são quebrados em **páginas que giram sozinhas** (rotação automática), com
navegação por **setas/bolinhas/teclado** (←/→/espaço). Tudo isso é feito por JS
estático (`assets/tv_paginacao.js`) + CSS, sem callback do Dash. Operações de um
**grupo** podem virar um "mural" que percorre todos os painéis do grupo.

---

## 8. Exportação

Padronizada num único ponto (`data/excel_export.py` + `components/exportar_excel.py`):

- **Excel (`.xlsx` real)** — abre certo no Excel em qualquer máquina/idioma (sem
  problema de separador ou acento). Nome padrão `<operação>_<início>_a_<fim>.xlsx`.
  Sempre **respeita o filtro ativo** e remove colunas técnicas.
- **PDF** (`data/pdf_export.py`) — cabeçalho com logo/saúde, KPIs, gráficos
  (renderizados via kaleido) e a seção de "filtros aplicados". Mapas
  (`Scattermap`) ficam de fora do PDF (não viram imagem estática).

---

## 9. Home e saúde

A **Home** (`pages/home.py`):
- **Admin**: um card por operação (com KPIs computados em runtime + bolinha de
  saúde), uma linha de **KPIs globais** agregados e **busca**.
- **Cliente**: home reduzida com só o(s) card(s) da operação dele.

A **saúde** (`data/saude.py`) classifica cada operação em **ok / atrasado / erro
/ sem_dado** e isso aparece na bolinha do card, no "eyebrow" da operação e no KPI
global de saúde. (O estado é mantido em memória do processo.)

---

## 10. Ingestão de dados (APIs externas)

Para operações alimentadas por API (não por planilha):

- `data/scheduler.py` roda em background um ciclo periódico (a cada ~3h); e há
  **Celery + Redis** (`celery_app.py`, `data/tasks.py`) para o agendamento mais
  robusto.
- `data/ingest_api.py` puxa da API e grava em SQLite, **preenchendo o vão**
  (backfill) desde a última ingestão OK — não só "hoje" — com retry/backoff.
- `data/ingest_waker.py` ingere o **GS Waker** (Supabase/PostgREST) no modelo
  **snapshot** (estado atual; daí as colunas `_snapshot_data`/`_ingerido_em`).
- `data/api_auth.py` **renova o token** de cada API automaticamente.
- `data/ingestao_historico.py` guarda o histórico de cada ciclo (quando, status,
  inseridos/ignorados) — base do `/admin/diagnostico`.

---

## 11. Área administrativa

- **`/admin/dados`** — cadastrar/editar a **fonte** de cada operação: upload de
  planilha, conexão de banco (com a query) ou API. Valida o arquivo no upload.
- **`/admin/operacoes`** — **criar** operação (modal), **editar** (título,
  descrição, cor, logo, métricas/gráficos, layout TV) e gerenciar o **acesso do
  cliente** (definir senha, ligar/desligar acesso, regenerar token).
- **`/admin/diagnostico`** — visão única do estado: saúde das fontes, últimos
  ciclos de ingestão, etc.
- **Permissões de visibilidade** — modal stepper para escolher quais colunas
  ficam visíveis (`data/permissions.py`).

---

## 12. Operações cadastradas (hoje)

| Operação | Tipo | Fonte | Observação |
|---|---|---|---|
| **JSL** | declarativa (registro) | API (ingestão) | Acompanhamento de alarmes/operações logísticas. |
| **Tags** | código | **banco Postgres (RDS)** | Inventário de dispositivos (`devices_device`). |
| **Rastreadores** | código | Excel multi-aba | Temperatura/posição/bateria da frota; alertas de frio/calor. |
| **Waker** (+ Motoristas, Horários, Análise Individual, Eventos) | declarativa, **grupo** | API Waker (snapshot PostgREST) | Telemetria/comportamento de motoristas. |
| **Jamef** | código | Excel | Missões logísticas; drill-down estado→zona, mapa por estado. |
| **Parada Segura** | declarativa custom | API (ingestão) | Paradas/check-lists de viagem; KPIs/gráficos declarativos. |
| **Infinity** | genérica | — | Inativa (placeholder). |

---

## 13. Execução e deploy

**Local (dev):**
```bash
python app.py        # sobe em http://0.0.0.0:8050  (use_reloader=False)
```
Variáveis úteis: `PORT`, `HOST`, `ADMIN_SENHA_HASH`, `DASH_DEBUG`.

**Produção:** **AWS EC2 + Docker** (decidido). Há `Dockerfile`,
`docker-compose.prod.yml` e `Caddyfile`; o servidor WSGI é o **gunicorn**.

> O app roda com `use_reloader=False` — se ao reiniciar "os dados não aparecem",
> em geral é um **processo antigo ainda segurando a porta 8050**. Mate o processo
> velho antes de subir o novo. (`liberar_porta_8050.bat` é só pra liberar a porta
> no firewall, não mata processo.)

---

## 14. Convenções e "pegadinhas" (gotchas)

Pontos não óbvios que já custaram tempo — bom conhecer antes de mexer:

- **Scanner de páginas**: um arquivo em `pages/` só é importado se contiver a
  string `register_page`.
- **Rota estática vence a dinâmica**: páginas de código usam `order=10`; a
  dinâmica `/dashboards/<id>` usa `order=100` (avaliada depois).
- **Filtro de período declarativo** só funciona se a coluna de data se chamar
  `"Hora de início"`. Operação com outra coluna de data precisa ser de **código**
  (a Jamef filtra na coluna `data`, por isso é código).
- **Modo TV — gráfico que "cresce e não volta"**: as figuras Plotly **não podem
  fixar `layout.height`** quando atualizam no modo TV (`Plotly.react` redesenha o
  SVG na altura fixa e estoura o card). Use `autosize=True` e deixe a altura vir
  do container (CSS). O PDF não é afetado (força width/height na hora de exportar).
- **Modo TV — grade**: o CSS de `.tv-page-grade` suporta até 3 colunas (md=4);
  usar md=3 (4 colunas) quebra o layout. Para "tela cheia" de um gráfico (ex.:
  mapa), use md=12.
- **Datas pt-BR**: o parser usa `dayfirst=True` (dd/mm/yyyy).
- **Excel handle leak**: ler `.xlsx` sem `with pd.ExcelFile(...)` deixa o arquivo
  preso (WinError 32 ao excluir). Sempre fechar o handle.
- **Saúde é em memória**: o estado de saúde vive no processo; reiniciar zera.
- **Datas/horários em código de workflow**: evite assumir o "agora" dentro de
  lógica que precisa ser determinística.

---

## 15. Referência rápida de rotas

| Rota | O quê |
|---|---|
| `/` | Home (hub admin ou home reduzida do cliente) |
| `/login` | Login interno (admin/funcionário) |
| `/acesso/<token>` | Acesso do cliente por token |
| `/sair` | Logout (limpa sessão) |
| `/dashboards/<id>` | Dashboard da operação (estático se de código, dinâmico se declarativa) |
| `/admin/dados` | Fontes de dados |
| `/admin/operacoes` | Gestão de operações e acesso |
| `/admin/diagnostico` | Estado do sistema / ingestão |
| `/healthz` | Healthcheck (Docker/ALB) |

---

*Documento gerado a partir da leitura do código em junho/2026. Para detalhes de
implementação, os módulos têm docstrings explicando o "porquê" de cada decisão.*
