Tasks
E1 - Fundação e arquitetura: primeiras tasks a fazer. Setup do projeto, multi-page, bootstrap e o schema do catálogo  de dashboards;
E2 - Layout base e navegação: navbar, estilo global e container base. Define o "visual language" que todos os outros componentes vão seguir; 
E3 - Home: a página principal com KPIs globais, cards de operação e status;
E4 - Catálogo e busca: listagem completa, busca em tempo real, filtro por área e favoritos;
E5 - Página de dashboards: template individual, gráficos reutilizáveis, tabelas e filtros de período;
E6 - Camada de dados: leitura de CSV/excel, transformes, interface genérica e dados mockados para dev local;
E7 - Exportação: CSV e PNG, baixa prioridade pois não bloquea nada;
E8 - Deploy no render: configurações específicas de server, port, binding e validação de staging.


E1 - Fundação e Arquiterura 
T - 01: Setup do projeto Dash com estrutura modular (Alta)
# Criar scaffolding: app.py, pages/, components/, data/, assets/

T - 02: Configurar multi-page com dash.register_page (Alta)
# Habilitar use_pages=True e definir roteamento base

T - 03: Configurar dash-bootstrap-components como base de layout (Alta)
# Instalar dbc, definir tema e grid system padrão

T - 04: Criar requirements.txt e configurar gunicorn para Render (Alta)
# Incluir server = app.server e binding de port via ENV

T - 05: Definir estrutura de dados dos dashboards(catálogos) (Alta)
# Schema: id, título, descrição, categoria, kpis, status, url

E2 - Layout base e Navegação
T - 06: Criar componentes Navbar com logo e título do hub (Alta)
# Navbar fixo com logo, título principal e subtítulo

T - 07: Criar componente de rodapé padrão (Baixa)
# Rodapé reutilizável entre páginas

T - 08: Definir paleta de cores e tokens de estilo (assets/style.css) (Média)
# Padronizar cores, fontes e espaçamentos do hub

T - 09: Criar layout base da página com sidebar ou topnav (Alta)
# Container principal reutilizável para todas as páginas

E3 - Página Inicial - Home
T - 10: Criar página home (pages/home.py) (Alta)
# Hero com título, subtítulo e KPIs globais no topo

T - 11: Criar componentes KPI Card (Alta)
# Card com métrica, label, variação e ícone. Reutilizável.

T - 12: Criar seção de operações monitoras com cards (Alta)
# Grid de cards por operação: título, descrição, KPIs resumidos, status, botão de acesso

T - 13: Criar componentes de card de dashboard (Alta)
# Componente reutilizável para exibição em catálogo e home

T - 14: Implementar status visual nos cards (ativo, inativo, em manutenção) (Média)
# Badge colorido de status em cada card de operação

E4 - Catálogo e Busca
T - 15: Criar páginaa de catálogo de dashboards (Alta)
# Cards completa com todos os dashboards cadastrados

T - 16: Implementar busca por nome/descrição de dashboards (Alta)
# Input de busca com callback filtrando a lista em tempo real

T - 17: Implementar filtros por área/categoria (Alta)
# Dropdown ou chips de filtro para segmentar por categoria

T - 18: Criar funcionalidade de favoritos (Média)
# Marcar/desmarcar dashboards favoritos, persistência em dcc.Store

T - 19: Criar seção "Meus favoritos" na home ou catálogo (Média)
# Exibir atalhos para dashboards favoritados

E5 - Páginas de Dashboard
T - 20: Criar template de página de dashboard individual (Alta)
# Layout padrão: header, filtros, área de gráficos, tabela

T - 21: Criar componente de gráfico de linha/barra com Plotly (Alta)
# Componente reutilizável com props de dados e config

T - 22: Criar componente de tabela de dados (dash_table) (Alta)
# Tabela paginada, ordenável, com filtro por coluna

T - 23: Implementar filtros por período/data nas páginas de dashboard (Média)
# DatePickerRange ou Dropdown de período padrão

T - 24: Implementar botão de acesso a link oficial externo (Média)
# Botão que abre o link oficial do sistema de origem - dados brutos

E6 - Camada de dados
T - 25: Criar camada de leitura de dados via CSV/Excel(pandas) (Alta)
# Funções de leitura isoladas em data/readers.py

T - 26: Criar transformers de dados para cada tipo de gráfico (Alta)
# Funções puras de transformação em data/transformers.py

T - 27: Abstrair fonte de dados com interface genérica (Média)
# Preparar para troca futura para API ou banco de dados

T - 28: Criar dados mockados para desenvolvimento local (Alta)
# DataFrames de exemplo para cada dashboard sem depender de arquivo externo

E7 - Exportação e utilitários
T - 29: Implementação exportação de tabela para CSV
# Botão de download que gera CSV do DataFrame exibido

T - 30: Implementar exportação de gráfico para imagem (PNG) (Baixa)
# Usar config do dcc.Graph com botão de download nativo do Plotly

E8 - Deploy - Render
T - 31: Configurar server = app.server para expor Flask (Alta)
# Linha obrigatória para que o gunicorn consiga servir a app

T - 32: Ajustar binding de host e port via variável de ambiente (Alta)
# host='0.0.0.0', port=int(os.environ.get('PORT', 8050))

T - 33: Criar repositório GitHub e conectar ao Render
# Configurar Web Service: build command e start command

T - 34: Validar deploy em ambiente de staging no Render
# Verificar carregamento de assets, callbacks e dados mockados