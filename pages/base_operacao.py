"""Factory das páginas de operação.

`make_operacao_page(...)` registra a página (via `dash.register_page`),
gera o `layout` e registra TODOS os callbacks (server + clientside) de
uma operação. Substitui o esqueleto que era copiado em jsl.py, tags.py,
infinity.py, parada_segura.py e dashboard.py.

Independência de runtime preservada: cada operação recebe um `prefix`
próprio; todos os IDs de componentes/callbacks, as flags JS
(`window._tv_<prefix>_installed`) e os seletores (`#<prefix>-tabs`) são
prefixados por operação — nenhuma flag global nem seletor genérico é
compartilhado entre páginas. Só o CÓDIGO-FONTE é consolidado; os
artefatos de runtime continuam isolados por operação.

O específico de cada operação (gráficos, KPIs coloridos, layout TV,
filtro de placas) entra por parâmetro — a factory não conhece nenhuma
operação em particular.
"""

import logging
import traceback
from datetime import date

logger = logging.getLogger(__name__)

import dash
from dash import Input, Output, State, callback, clientside_callback, ctx, dcc, html
import dash_bootstrap_components as dbc

from components.dashboard_template import DashboardTemplate
from components.periodo_filter import PRESETS, get_date_range
from components.table import Table
from components.exportar_excel import BotaoExportarExcel
from components.exportar_pdf import BotaoExportarPDF, running_pdf
from components.atualizar_btn import BotaoAtualizar
from data.excel_export import to_xlsx_bytes, nome_arquivo
from components.kpi_card import KPICard
from components.chart import Chart, build_figure
from components.skeleton import GraficosSkeleton
from data import cache, page_data
from data import metricas as metricas_engine
from data.kpis import compute_kpis
from data.pdf_export import gerar_pdf_dashboard
from data.operacoes_custom import definir_graficos_visiveis
from data.dashboards import reload_dashboards
from auth import cliente_autenticado, is_admin


# ============================================
# Helpers de render (compartilhados web + PDF + TV)
# ============================================

def _spec_unpack(spec):
    titulo, chart_id, prep, descricao = spec[:4]
    tipo = spec[4] if len(spec) >= 5 else "bar"
    return titulo, chart_id, prep, descricao, tipo


def render_kpis(kpis):
    return dbc.Row(
        [dbc.Col(KPICard(k), md=3, sm=6, xs=12) for k in kpis],
        className="g-3",
    )


def _tabela_dados(df, prefix):
    """Conteúdo do container da aba Dados: a tabela (50 primeiras linhas,
    sem colunas técnicas) ou um aviso quando a aba/fonte não traz dados.
    Compartilhado pelo layout inicial e pelo callback de troca de aba."""
    if df is None:
        return html.Div(
            [
                html.I(className="bi bi-table me-2"),
                "Esta planilha está vazia ou ainda não foi carregada.",
            ],
            className="dashboard-secao-placeholder",
        )
    df_visivel = df.drop(
        columns=[c for c in page_data.COLUNAS_TECNICAS if c in df.columns],
        errors="ignore",
    )
    return Table(df_visivel.head(50), page_size=10, id=f"{prefix}-tabela")


def tv_chart_card(titulo, chart, descricao=None):
    body = [
        html.H5(titulo, className="grafico-titulo dashboard-tv-grafico-titulo"),
    ]
    if descricao:
        body.append(
            html.P(descricao, className="grafico-legenda dashboard-tv-grafico-legenda")
        )
    body.append(chart)
    return dbc.Card(
        dbc.CardBody(body),
        className="grafico-card dashboard-tv-grafico-card h-100",
    )


def render_graficos(specs, df, cor=None):
    cards = []
    for spec in specs:
        titulo, chart_id, prep, descricao, tipo = _spec_unpack(spec)
        result = prep(df)
        if result is None:
            continue
        dados, x, y = result
        chart = Chart(tipo, dados, x=x, y=y, altura=320, cor=cor, id=chart_id)
        cards.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(
                        [
                            html.H5(titulo, className="grafico-titulo"),
                            html.P(descricao, className="grafico-legenda"),
                            chart,
                        ]
                    ),
                    className="mb-3 grafico-card",
                ),
                lg=6, xs=12,
            )
        )
    return dbc.Row(cards, className="g-3") if cards else None


def render_figuras(specs, df, cor=None):
    figs = []
    for spec in specs:
        titulo, _id, prep, _descricao, tipo = _spec_unpack(spec)
        result = prep(df)
        if result is None:
            continue
        dados, x, y = result
        figs.append((titulo, build_figure(tipo, dados, x=x, y=y, cor=cor)))
    return figs


# Modo TV: quantos gráficos por "tela" e de quanto em quanto tempo a tela
# troca sozinha. Operação com até _TV_POR_PAGINA gráficos vira tela única
# (sem navegação, comportamento de antes); acima disso, quebra em páginas
# que o usuário navega (setas/bolinhas) e que giram sozinhas no modo TV.
# Tudo clientside em assets/tv_paginacao.js — o Python só monta a estrutura.
_TV_POR_PAGINA = 6
_TV_ROTACAO_SEGUNDOS = 15


def _tv_nav(n_paginas):
    """Barra de navegação entre as telas do modo TV: anterior, indicadores
    (uma bolinha por tela), próxima e play/pause da rotação automática. O
    comportamento vive em assets/tv_paginacao.js; aqui é só a marcação +
    os data-attrs que o JS lê."""
    dots = [
        html.Button(
            className="tv-nav-dot" + (" tv-nav-dot-active" if i == 0 else ""),
            **{"data-tv-goto": str(i), "aria-label": f"Ir para a tela {i + 1}"},
        )
        for i in range(n_paginas)
    ]
    return html.Div(
        [
            html.Button(
                html.I(className="bi bi-chevron-left"),
                className="tv-nav-btn tv-nav-prev",
                title="Tela anterior",
                **{"aria-label": "Tela anterior"},
            ),
            html.Div(dots, className="tv-nav-dots"),
            html.Button(
                html.I(className="bi bi-chevron-right"),
                className="tv-nav-btn tv-nav-next",
                title="Próxima tela",
                **{"aria-label": "Próxima tela"},
            ),
            html.Button(
                html.I(className="bi bi-pause-fill"),
                className="tv-nav-btn tv-nav-play",
                title="Pausar rotação automática",
                **{"aria-label": "Pausar ou retomar a rotação automática"},
            ),
            # Barra fina de progresso da rotação — o JS anima a largura de
            # 0→100% no intervalo de cada tela e reinicia a cada troca.
            html.Div(
                html.Div(className="tv-rotate-fill"),
                className="tv-rotate-bar",
            ),
        ],
        className="dashboard-tv-nav",
    )


def default_tv_renderer(specs):
    """Modo TV padrão: grid de gráficos (md=4). Usado por TODAS as operações
    que passam `specs` (Tags, JSL, custom etc.) — quem fornecer um
    `tv_renderer` próprio não passa por aqui.

    Quando a operação tem mais gráficos que cabem numa tela, eles são
    quebrados em páginas navegáveis/rotativas (ver _TV_POR_PAGINA e
    assets/tv_paginacao.js). Os KPIs ficam fixos no topo, fora das páginas."""

    def _render(df, dashboard, kpis):
        # Largura adaptativa: o CSS do modo TV dimensiona a altura dos
        # gráficos assumindo UMA linha de KPIs (calc((100vh - 380px)/2)). Com
        # width fixo=3 (4 por linha), 5+ KPIs caíam pra uma segunda linha,
        # empurravam os gráficos pra fora do viewport e "quebravam" a tela.
        # 12 // n mantém todos numa linha só (6→2, 4→3, 3→4); piso de 2 evita
        # cards finos demais e teto de 4 evita KPI gigante quando há 1–2.
        n_kpis = max(1, len(kpis))
        col_w = max(2, min(4, 12 // n_kpis))
        kpis_row = dbc.Row(
            [dbc.Col(KPICard(k), width=col_w) for k in kpis],
            className="g-3 dashboard-tv-kpis mb-4",
        )
        cards = []
        for spec in specs:
            titulo, chart_id, prep, descricao, tipo = _spec_unpack(spec)
            result = prep(df) if df is not None else None
            if result is None:
                continue
            dados, x, y = result
            chart = Chart(
                tipo, dados, x=x, y=y, altura=200,
                cor=dashboard.cor if dashboard else None,
                id=f"{chart_id}-tv",
            )
            cards.append(dbc.Col(tv_chart_card(titulo, chart, descricao=descricao), md=4))

        # Config por operação (operacoes.json) com fallback nos defaults.
        por_pagina = getattr(dashboard, "tv_por_pagina", None) or _TV_POR_PAGINA
        rotacao = getattr(dashboard, "tv_rotacao_segundos", None) or _TV_ROTACAO_SEGUNDOS

        # Cabe numa tela: grid simples, sem navegação (comportamento anterior).
        if len(cards) <= por_pagina:
            grid = dbc.Row(cards, className="g-3 dashboard-tv-row")
            return html.Div([kpis_row, grid], className="dashboard-tv-mode")

        # Muitos gráficos: uma .tv-page por fatia de `por_pagina`. Só a
        # .tv-page-active fica visível (CSS); o JS alterna e rotaciona lendo
        # data-tv-rotate-secs. A barra _tv_nav é irmã do .dashboard-tv-pages.
        #
        # .tv-page-grade + --tv-grade-rows: a altura de cada gráfico vira
        # (viewport / nº de linhas DA PÁGINA), então uma página com 3 cards
        # (1 linha) usa gráficos altos e cheios, e uma com 6 (2 linhas) divide
        # — sem buraco nem corte. Mesmo CSS que o rastreadores usa.
        paginas = []
        for i in range(0, len(cards), por_pagina):
            fatia = cards[i:i + por_pagina]
            n_linhas = max(1, -(-len(fatia) // 3))  # teto(cards / 3 colunas md=4)
            paginas.append(
                html.Div(
                    dbc.Row(fatia, className="g-3 dashboard-tv-row"),
                    className="tv-page tv-page-grade" + (" tv-page-active" if i == 0 else ""),
                    style={"--tv-grade-rows": str(n_linhas)},
                )
            )
        miolo = html.Div(
            paginas,
            className="dashboard-tv-pages",
            **{"data-tv-rotate-secs": str(rotacao)},
        )
        nav = _tv_nav(len(paginas))
        return html.Div([kpis_row, miolo, nav], className="dashboard-tv-mode")

    return _render


def _grupo_tv_view(dashboard):
    """Modo TV 'mural do grupo': quando a operação PRINCIPAL de um grupo entra
    na Visualização, monta uma sequência de telas que percorre TODOS os
    painéis do grupo (Waker → Motoristas → Horários → Análise Individual →
    Eventos), cada tela com o nome do painel + seus KPIs + gráficos, girando
    sozinha. Retorna None quando a operação NÃO é a principal de um grupo com
    2+ painéis — aí o chamador cai no renderer normal (só essa operação).

    Cada painel lê a SUA fonte (carregar_dados por id) e computa KPIs/gráficos
    declarativos; os gráficos do painel são fatiados por `tv_por_pagina` dele.
    """
    from data.operacoes_custom import membros_do_grupo

    grupo = (getattr(dashboard, "grupo", None) or "").strip()
    if not grupo:
        return None
    membros = membros_do_grupo(grupo)
    if len(membros) < 2 or membros[0].id != dashboard.id:
        return None  # só a principal monta o mural

    rotacao = getattr(dashboard, "tv_rotacao_segundos", None) or _TV_ROTACAO_SEGUNDOS
    paginas = []
    for m in membros:
        df = page_data.carregar_dados(m.id)
        kpis = metricas_engine.computar_metricas(df, m.metricas or [])
        specs = metricas_engine.specs_de_operacao(m, None)

        n_kpis = max(1, len(kpis))
        col_w = max(2, min(4, 12 // n_kpis))
        kpis_row = (
            dbc.Row(
                [dbc.Col(KPICard(k), width=col_w) for k in kpis],
                className="g-2 dashboard-tv-kpis mb-2",
            )
            if kpis else None
        )

        cards = []
        for spec in specs:
            titulo, chart_id, prep, descricao, tipo = _spec_unpack(spec)
            result = prep(df) if df is not None else None
            if result is None:
                continue
            dados, x, y = result
            chart = Chart(
                tipo, dados, x=x, y=y, altura=200,
                cor=m.cor, id=f"grptv-{m.id}-{chart_id}",
            )
            cards.append(dbc.Col(tv_chart_card(titulo, chart, descricao=descricao), md=4))

        por_pagina = getattr(m, "tv_por_pagina", None) or _TV_POR_PAGINA
        fatias = [cards[i:i + por_pagina] for i in range(0, len(cards), por_pagina)] or [[]]
        for fatia in fatias:
            n_linhas = max(1, -(-len(fatia) // 3)) if fatia else 1
            conteudo = []
            if kpis_row is not None:
                conteudo.append(kpis_row)
            if fatia:
                conteudo.append(dbc.Row(fatia, className="g-2 dashboard-tv-row"))
            paginas.append(
                html.Div(
                    conteudo,
                    className="tv-page tv-page-grupo" + (" tv-page-active" if not paginas else ""),
                    style={"--tv-grade-rows": str(n_linhas)},
                    # O JS de rotação (tv_paginacao.js) lê isto e atualiza o
                    # título no topo (dashboard-tv-op-nome) conforme a tela —
                    # assim dá pra saber QUAL painel está na tela.
                    **{"data-tv-titulo": m.titulo},
                )
            )

    miolo = html.Div(
        paginas,
        className="dashboard-tv-pages",
        **{"data-tv-rotate-secs": str(rotacao)},
    )
    return html.Div([miolo, _tv_nav(len(paginas))], className="dashboard-tv-mode")


# ============================================
# Gate de acesso do cliente
# ============================================
#
# O redirect é decidido no servidor (layout) e executado no browser por
# este clientside, registrado UMA vez no import do módulo. Os componentes
# só existem quando há redirect — com suppress_callback_exceptions o
# callback fica inerte em todas as outras páginas.

_AUTH_REDIRECT_STORE = "auth-gate-redirect"
_AUTH_REDIRECT_SINK = "auth-gate-redirect-sink"

clientside_callback(
    """
    function(href) {
        if (href) { window.location.replace(href); }
        return "";
    }
    """,
    Output(_AUTH_REDIRECT_SINK, "children"),
    Input(_AUTH_REDIRECT_STORE, "data"),
)


def _redirect_para(href):
    """Devolve só o par store+sink — o clientside acima faz o
    window.location.replace assim que isto monta."""
    return html.Div(
        [
            dcc.Store(id=_AUTH_REDIRECT_STORE, data=href),
            html.Div(id=_AUTH_REDIRECT_SINK, style={"display": "none"}),
        ]
    )


def _acesso_indisponivel():
    """Erro genérico quando não dá pra mandar o cliente ao /acesso/<token>
    (operação sem token/senha ou com acesso desligado). Não revela nada
    sobre a operação nem sobre o token."""
    return dbc.Container(
        [
            html.H1("Acesso indisponível", className="mb-3"),
            html.P(
                "Este dashboard não está disponível no momento. "
                "Procure quem é responsável pela operação pra "
                "reabilitar o link.",
                className="text-muted",
            ),
        ],
        className="py-5",
    )


# ============================================
# Layout
# ============================================

def _grupo_nav(dashboard):
    """Barra de navegação entre os painéis do mesmo grupo (ex.: Waker →
    Empresa / Motoristas / Horários). None quando a operação não pertence a
    um grupo com 2+ painéis. O painel atual fica destacado (sólido); os
    demais são links pros respectivos /dashboards/<id>."""
    grupo = (getattr(dashboard, "grupo", None) or "").strip()
    if not grupo:
        return None
    from data.operacoes_custom import membros_do_grupo
    membros = membros_do_grupo(grupo)
    if len(membros) < 2:
        return None
    pills = []
    for m in membros:
        ativo = m.id == dashboard.id
        rotulo = m.titulo.split("·")[-1].strip() if "·" in m.titulo else m.titulo
        pills.append(
            dbc.Button(
                rotulo,
                href=m.url,
                color="primary",
                outline=not ativo,
                size="sm",
                className="grupo-nav-pill",
            )
        )
    return html.Div(
        [
            html.Span(
                [html.I(className="bi bi-grid-3x3-gap me-2"), "Painéis:"],
                className="grupo-nav-rotulo",
            ),
            *pills,
        ],
        className="grupo-nav",
    )


def _nao_encontrado(name, dashboard_id, dynamic):
    if dynamic:
        return dbc.Container(
            [
                html.H1("Dashboard não encontrado", className="mb-3"),
                html.P(
                    f"Nenhum dashboard com id '{dashboard_id}' está cadastrado.",
                    className="text-muted",
                ),
                dbc.Button(
                    [html.I(className="bi bi-arrow-left me-1"), "Voltar à Home"],
                    href="/",
                    color="primary",
                ),
            ],
            className="py-5",
        )
    return dbc.Container(
        [
            html.H1(f"Operação {name} não encontrada", className="mb-3"),
            dbc.Button(
                [html.I(className="bi bi-arrow-left me-1"), "Voltar à Home"],
                href="/",
                color="primary",
            ),
        ],
        className="py-5",
    )


def _aviso_dados(df, erro_carga):
    if df is not None:
        return None
    if erro_carga:
        return dbc.Alert(
            [
                html.I(className="bi bi-exclamation-triangle-fill me-2"),
                html.Strong("Falha ao carregar dados desta operação. "),
                html.Span(erro_carga),
                html.Div(
                    [
                        "Edite a conexão em ",
                        html.A("/admin/dados", href="/admin/dados"),
                        ".",
                    ],
                    className="mt-2 small",
                ),
            ],
            color="warning",
            className="mb-3",
        )
    return dbc.Alert(
        [
            html.I(className="bi bi-info-circle me-2"),
            "Nenhuma fonte de dados configurada para esta operação. ",
            html.A("Cadastre em /admin/dados.", href="/admin/dados"),
        ],
        color="info",
        className="mb-3",
    )


def _filtros(prefix, periodo_default, periodo_label, tem_filtro, ent_label, ent_opcoes,
             tem_aux=False, aux_label="", aux_opcoes=None):
    preset_col = dbc.Col(
        [
            dbc.Label(periodo_label, className="fw-semibold mb-1"),
            dcc.Dropdown(
                id=f"{prefix}-periodo-preset",
                options=[{"label": l, "value": v} for v, l in PRESETS.items()],
                value=periodo_default,
                clearable=False,
            ),
        ],
        md=2 if tem_filtro else 3, xs=12,
    )
    datas_col = dbc.Col(
        [
            dbc.Label("Datas", className="fw-semibold mb-1"),
            dcc.DatePickerRange(
                id=f"{prefix}-periodo-datas",
                display_format="DD/MM/YYYY",
                clearable=True,
                with_portal=True,
                # Evita selecionar datas futuras (resumo passa a citar
                # meses sem dado e o cliente acha que o sistema está
                # quebrado). `_filtros` é chamado por `layout()` a cada
                # navegação, então `date.today()` aqui está sempre fresco.
                max_date_allowed=date.today(),
            ),
        ],
        md=4 if tem_filtro else 5, xs=12,
    )
    dia_col = dbc.Col(
        [
            dbc.Label("Dias da semana", className="fw-semibold mb-1"),
            dcc.Dropdown(
                id=f"{prefix}-dia-semana",
                options=[
                    {"label": dia, "value": i}
                    for i, dia in page_data.DIAS_SEMANA_PT.items()
                ],
                value=[],
                multi=True,
                placeholder="Todos os dias",
            ),
        ],
        md=3 if tem_filtro else 4, xs=12,
    )
    colunas = [preset_col, datas_col, dia_col]
    # Filtro auxiliar (UI): NÃO filtra os dados — só dá ao usuário um recorte
    # de nível mais alto (ex.: Cliente) que, via callback da página dedicada,
    # restringe as opções do filtro de entidade (ex.: Motorista). Vem ANTES
    # do filtro de entidade pra leitura natural (Cliente → Motorista).
    if tem_aux:
        colunas.append(
            dbc.Col(
                [
                    dbc.Label(aux_label, className="fw-semibold mb-1"),
                    dcc.Dropdown(
                        id=f"{prefix}-filtro-aux",
                        options=[{"label": p, "value": p} for p in (aux_opcoes or [])],
                        value=[],
                        multi=True,
                        placeholder=f"Todos: {aux_label.lower()}",
                    ),
                ],
                md=3, xs=12,
            )
        )
    if tem_filtro:
        colunas.append(
            dbc.Col(
                [
                    dbc.Label(ent_label, className="fw-semibold mb-1"),
                    dcc.Dropdown(
                        id=f"{prefix}-placas",
                        options=[{"label": p, "value": p} for p in ent_opcoes],
                        value=[],
                        multi=True,
                        placeholder=f"Todos: {ent_label.lower()}",
                    ),
                ],
                md=3, xs=12,
            )
        )
    return html.Div(
        [
            dbc.Row(colunas, className="g-3 align-items-end"),
            html.Div(id=f"{prefix}-periodo-resumo", className="periodo-resumo mt-3"),
        ]
    )


def _seletor_graficos(prefix, dashboard, admin, oculto=False):
    """Campo 'Gráficos exibidos' dentro da operação custom.

    Sempre renderizado (para os callbacks terem alvo estável); escondido
    via style quando a operação não tem catálogo de gráficos OU quando
    `oculto=True` (operação que prefere gráficos fixos, ex.: JSL). Mesmo
    escondido, o dropdown mantém `value` = seleção padrão, então os
    callbacks renderizam todos os gráficos do padrão normalmente. O botão
    'Salvar como padrão' só aparece para admin — visitante muda só a
    própria sessão (o valor vive no componente enquanto a página está
    aberta) e a persistência tem guarda server-side em is_admin().
    """
    opcoes = metricas_engine.opcoes_graficos(dashboard)
    valor = metricas_engine.selecao_padrao(dashboard)
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Gráficos exibidos", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{prefix}-graf-seletor",
                                options=opcoes,
                                value=valor,
                                multi=True,
                                placeholder="Selecione os gráficos",
                            ),
                        ],
                        md=8, xs=12,
                    ),
                    dbc.Col(
                        dbc.Button(
                            [html.I(className="bi bi-save me-1"), "Salvar como padrão"],
                            id=f"{prefix}-graf-salvar",
                            color="secondary",
                            outline=True,
                            size="sm",
                        ),
                        md="auto",
                        className="d-flex align-items-end",
                        style={} if admin else {"display": "none"},
                    ),
                ],
                className="g-2 align-items-end",
            ),
            html.Div(id=f"{prefix}-graf-feedback", className="small mt-1"),
        ],
        className="mb-3 op-graf-seletor",
        style={"display": "none"} if (oculto or not opcoes) else {},
    )


# ============================================
# Clientside (JS) — prefixados por operação via __PREFIX__
# ============================================

_JS_VOLTAR = """
function(n_clicks) {
    if (!n_clicks) return window.dash_clientside.no_update;
    var primeiraAba = document.querySelector('#__PREFIX__-tabs .nav-link');
    if (primeiraAba) primeiraAba.click();
    return '';
}
"""

_JS_FULLSCREEN = """
function(n_clicks) {
    if (!n_clicks) return window.dash_clientside.no_update;
    if (document.fullscreenElement) {
        if (document.exitFullscreen) document.exitFullscreen().catch(function(){});
    } else {
        var elem = document.documentElement;
        if (elem.requestFullscreen) elem.requestFullscreen().catch(function(){});
    }
    return '';
}
"""

_JS_TV_MODE = """
function(active_tab) {
    var body = document.body;
    if (!body) {
        return window.dash_clientside.no_update;
    }

    if (!window["_tv___PREFIX___installed"]) {
        window["_tv___PREFIX___installed"] = true;
        document.addEventListener('keydown', function(e) {
            if (e.key !== 'Escape') return;
            if (!document.body.classList.contains('tv-mode-active')) return;
            var primeiraAba = document.querySelector('#__PREFIX__-tabs .nav-link');
            if (primeiraAba) {
                primeiraAba.click();
            }
        });
        document.addEventListener('fullscreenchange', function() {
            [50, 250, 600].forEach(function(d) {
                setTimeout(function() {
                    window.dispatchEvent(new Event('resize'));
                }, d);
            });
        });
        function _tickRelogio() {
            var el = document.getElementById('__PREFIX__-tv-relogio');
            if (!el) return;
            var agora = new Date();
            var h = String(agora.getHours()).padStart(2, '0');
            var m = String(agora.getMinutes()).padStart(2, '0');
            el.textContent = h + ':' + m;
        }
        _tickRelogio();
        setInterval(_tickRelogio, 30000);
    }

    if (active_tab === 'aba-visualizacao') {
        body.classList.add('tv-mode-active');
        if (!document.fullscreenElement) {
            var elem = document.documentElement;
            if (elem.requestFullscreen) {
                elem.requestFullscreen().catch(function(){});
            }
        }
        [100, 400, 800].forEach(function(d) {
            setTimeout(function() {
                window.dispatchEvent(new Event('resize'));
            }, d);
        });
    } else {
        body.classList.remove('tv-mode-active');
        if (document.fullscreenElement && document.exitFullscreen) {
            document.exitFullscreen().catch(function(){});
        }
    }
    return active_tab || '';
}
"""


def _registrar_clientside(prefix):
    clientside_callback(
        _JS_VOLTAR.replace("__PREFIX__", prefix),
        Output(f"{prefix}-current-id", "data-voltar-state"),
        Input(f"{prefix}-tv-voltar-btn", "n_clicks"),
        prevent_initial_call=True,
    )
    clientside_callback(
        _JS_FULLSCREEN.replace("__PREFIX__", prefix),
        Output(f"{prefix}-current-id", "data-fs-state"),
        Input(f"{prefix}-fullscreen-btn", "n_clicks"),
        prevent_initial_call=True,
    )
    clientside_callback(
        _JS_TV_MODE.replace("__PREFIX__", prefix),
        Output(f"{prefix}-current-id", "data-tv-state"),
        Input(f"{prefix}-tabs", "active_tab"),
    )
    # Reload do browser quando o token de refresh é incrementado pelo
    # callback server-side _atualizar_dados. Mantém o JS curto (sem
    # depender de window._dash_*) pra evitar quebra com bundle defasado.
    clientside_callback(
        "function(token) { if (token) { window.location.reload(); } return ''; }",
        Output(f"{prefix}-refresh-sink", "children"),
        Input(f"{prefix}-refresh-trigger", "data"),
        prevent_initial_call=True,
    )


# ============================================
# Factory
# ============================================

def make_operacao_page(
    module,
    *,
    dashboard_id=None,
    prefix,
    path=None,
    path_template=None,
    name,
    order=10,
    date_col="Hora de início",
    utc=False,
    periodo_default="30d",
    periodo_label="Período",
    resumo_template="Período: {inicio} a {fim}",
    filtro_placas=False,
    filtro_entidade_coluna=None,
    filtro_entidade_label=None,
    filtro_aux_coluna=None,
    filtro_aux_label=None,
    specs=None,
    kpi_builder=None,
    tv_renderer=None,
    dynamic=False,
    custom=False,
    ocultar_seletor_graficos=False,
):
    """Registra uma página de operação e devolve sua função `layout`.

    - `module`: `__name__` do arquivo chamador (chave no PAGE_REGISTRY).
    - `dashboard_id`/`prefix`: id da operação e prefixo de todos os IDs.
    - `path` ou `path_template`: rota. `order` controla a precedência no
      roteador do Dash (estática < genérica).
    - `dynamic=True`: fallback genérico — `dashboard_id` vem da URL em
      runtime, não é fixo.
    - `specs`/`kpi_builder`/`tv_renderer`: conteúdo específico da operação
      de código (JSL/Tags). Sem `specs`, a página só mostra a tabela.
    - `custom=True`: operação criada pelo admin — KPIs e gráficos são
      resolvidos em runtime a partir da config declarativa persistida
      (data/metricas.py), e a página ganha o seletor 'Gráficos exibidos'.
      Mutuamente exclusivo com `specs` (páginas de código não são custom).
    """
    if specs and tv_renderer is None:
        tv_renderer = default_tv_renderer(specs)

    # Filtro de entidade unificado: o filtro de placas da JSL é só um caso
    # particular (coluna fixa "Número da placa", rótulo "Placas"). Operações
    # podem filtrar por OUTRA coluna (ex.: motorista_nome) via
    # filtro_entidade_coluna — mesma engrenagem (dropdown {prefix}-placas +
    # aplicar_filtros(placa_col=...)), rótulo configurável.
    _ent_coluna = filtro_entidade_coluna or ("Número da placa" if filtro_placas else None)
    _ent_label = filtro_entidade_label or ("Placas" if filtro_placas else "")
    _tem_filtro_ent = _ent_coluna is not None

    # Filtro auxiliar (UI-only): um recorte de nível mais alto (ex.: Cliente)
    # que NÃO filtra os dados direto — uma callback da página dedicada usa o
    # valor dele pra restringir as opções/seleção do filtro de entidade. A
    # página dedicada que liga isso (ex.: pages/waker_individual.py).
    _aux_coluna = filtro_aux_coluna or None
    _aux_label = filtro_aux_label or ""
    _tem_filtro_aux = _aux_coluna is not None

    reg_kwargs = {"name": name, "order": order}
    if path_template is not None:
        reg_kwargs["path_template"] = path_template
    if path is not None:
        reg_kwargs["path"] = path
    dash.register_page(module, **reg_kwargs)

    def _resolver_dashboard(layout_dashboard_id):
        did = layout_dashboard_id if dynamic else dashboard_id
        dash_obj = page_data.dashboard_por_id(did)
        # Resiliência: uma operação pode ter sido adicionada ao operacoes.json
        # DEPOIS do boot (por script ou por outra rota) — a barra de grupo lê
        # fresco (carregar_custom), então mostraria um painel que a lista
        # cacheada (DASHBOARDS) ainda não tem, dando "não encontrado". Recarrega
        # e tenta de novo antes de desistir. Só na página dinâmica e só no miss.
        if dash_obj is None and dynamic:
            reload_dashboards()
            dash_obj = page_data.dashboard_por_id(did)
        return did, dash_obj

    # ---------- layout ----------

    def layout(dashboard_id=None, **_kwargs):
        did, dashboard = _resolver_dashboard(dashboard_id)
        if dashboard is None:
            return _nao_encontrado(name, did, dynamic)

        # Gate de acesso: admin (is_admin) entra direto em qualquer
        # operação. Cliente precisa de sessão autenticada para ESTA
        # operação; sem ela, volta para a tela de login da própria
        # operação (não uma página genérica) para cair na operação certa.
        cliente_ok = cliente_autenticado(dashboard.id)
        if not is_admin() and not cliente_ok:
            # Manda pro login do ponto de acesso do GRUPO: se esta operação é
            # uma filha sem token próprio (acesso vive na principal), o
            # cliente cai no token certo do grupo em vez de "indisponível".
            from data.operacoes_custom import op_de_acesso_do_grupo
            acesso_op = op_de_acesso_do_grupo(dashboard.id)
            if acesso_op is not None:
                return _redirect_para(f"/acesso/{acesso_op.token}")
            return _acesso_indisponivel()

        df, erro_carga = page_data.carregar_dados_com_erro(dashboard.id)

        ent_opcoes = []
        if _tem_filtro_ent and df is not None and _ent_coluna in df.columns:
            ent_opcoes = sorted(
                df[_ent_coluna].dropna().astype(str).unique()
            )
        aux_opcoes = []
        if _tem_filtro_aux and df is not None and _aux_coluna in df.columns:
            aux_opcoes = sorted(
                df[_aux_coluna].dropna().astype(str).unique()
            )

        filtros = _filtros(
            prefix, periodo_default, periodo_label, _tem_filtro_ent, _ent_label, ent_opcoes,
            tem_aux=_tem_filtro_aux, aux_label=_aux_label, aux_opcoes=aux_opcoes,
        )

        # Seletor de planilha (aba do Excel) DENTRO da aba Dados. Só as
        # abas com dados são oferecidas (capas/índices fora). `df` já foi
        # lido com a aba configurada (ou a auto-escolhida), que é sempre a
        # primeira tabular — bate com abas_disp[0] —, então o valor default
        # do dropdown reflete o que está na tela sem reler o arquivo. O
        # componente é SEMPRE renderizado (escondido quando < 2 abas) para
        # o callback ter alvo estável em toda operação — mesmo padrão do
        # seletor de gráficos.
        abas_disp = page_data.FILE_SOURCE.abas_tabulares(dashboard.id)
        multi_abas = len(abas_disp) >= 2
        aba_atual = (
            dashboard.aba
            if (dashboard.aba and dashboard.aba in abas_disp)
            else (abas_disp[0] if abas_disp else None)
        )
        seletor_aba = html.Div(
            dbc.Row(
                dbc.Col(
                    [
                        dbc.Label("Planilha", className="fw-semibold mb-1"),
                        dcc.Dropdown(
                            id=f"{prefix}-aba-seletor",
                            options=[{"label": a, "value": a} for a in abas_disp],
                            value=aba_atual,
                            clearable=False,
                            style={"maxWidth": "360px"},
                        ),
                    ],
                    md="auto",
                ),
                className="g-2",
            ),
            className="mb-3 op-aba-seletor",
            style={} if multi_abas else {"display": "none"},
        )
        # Filtro tipo lista suspensa pra busca por valor — substitui digitar
        # GUID/qualquer chave no filtro nativo da tabela. As opções do
        # dropdown "Valor" são populadas em callback quando a coluna muda
        # (cap a 1000 únicos pra não estourar a UI em colunas livres).
        df_cols_visiveis = (
            [c for c in df.columns if c not in page_data.COLUNAS_TECNICAS]
            if df is not None else []
        )
        filtro_dados = html.Div(
            [
                html.Div(
                    [
                        html.I(className="bi bi-search me-2"),
                        html.Strong("Buscar na tabela"),
                        html.Span(
                            " — escolha uma coluna e selecione o valor (substitui digitar no filtro da tabela).",
                            className="text-muted small ms-2",
                        ),
                    ],
                    className="mb-2",
                ),
                dbc.Row(
                    [
                        dbc.Col(
                            [
                                dbc.Label("Coluna", className="fw-semibold mb-1"),
                                dcc.Dropdown(
                                    id=f"{prefix}-dados-filtro-coluna",
                                    options=[{"label": c, "value": c} for c in df_cols_visiveis],
                                    placeholder="Escolha uma coluna...",
                                    clearable=True,
                                ),
                            ],
                            md=4, xs=12,
                        ),
                        dbc.Col(
                            [
                                dbc.Label("Valor", className="fw-semibold mb-1"),
                                dcc.Dropdown(
                                    id=f"{prefix}-dados-filtro-valor",
                                    options=[],
                                    placeholder="(escolha uma coluna primeiro)",
                                    clearable=True,
                                ),
                            ],
                            md=8, xs=12,
                        ),
                    ],
                    className="g-3 align-items-end",
                ),
            ],
            className="op-dados-filtro p-3 mb-3",
            style={
                "backgroundColor": "#F8F9FA",
                "border": "1px solid #DEE2E6",
                "borderRadius": "0.375rem",
            },
        )

        # Spinner durante recompute dos callbacks de filtro. delay_show=200ms
        # evita flash em updates instantâneos (cache hit, filtro idêntico).
        # Cor segue o tema da operação — visualmente "isto pertence à JSL".
        spinner_cor = dashboard.cor or "var(--color-primary)"

        def _loading(content, custom_spinner=None):
            kwargs = dict(
                type="circle",
                color=spinner_cor,
                delay_show=200,
                parent_className="op-loading",
            )
            # custom_spinner (Dash 2.5+): troca o spinner circular por uma
            # silhueta shimmer dos gráficos — usado nos containers de gráfico
            # e TV, onde o recompute demora mais e o skeleton lê melhor.
            if custom_spinner is not None:
                kwargs["custom_spinner"] = custom_spinner
            return dcc.Loading(content, **kwargs)

        tabela = html.Div(
            [
                seletor_aba,
                filtro_dados,
                _loading(
                    html.Div(
                        _tabela_dados(df, prefix),
                        id=f"{prefix}-tabela-container",
                    )
                ),
            ]
        )

        aviso = _aviso_dados(df, erro_carga)
        container = _loading(
            html.Div(id=f"{prefix}-graficos-container"),
            custom_spinner=GraficosSkeleton(),
        )
        if custom:
            bloco = [
                x
                for x in (
                    aviso,
                    _seletor_graficos(
                        prefix, dashboard, is_admin(),
                        oculto=ocultar_seletor_graficos,
                    ),
                )
                if x is not None
            ]
            graficos = html.Div(bloco + [container])
        else:
            graficos = html.Div([aviso, container] if aviso else container)
        kpis = _loading(html.Div(id=f"{prefix}-kpis-container"))
        visualizacao = _loading(
            html.Div(id=f"{prefix}-tv-container"),
            custom_spinner=GraficosSkeleton(n=3),
        )

        actions_children = [
            BotaoAtualizar(f"{prefix}-refresh", label="Atualizar agora"),
            BotaoExportarExcel(f"{prefix}-export"),
            BotaoExportarPDF(f"{prefix}-pdf"),
        ]
        # O "Sair" do cliente vive só na navbar (canto superior direito) —
        # não duplicamos aqui no header da operação.
        actions = html.Div(actions_children, className="d-flex gap-2 align-items-center")

        # Barra de navegação do grupo (None quando a operação é isolada).
        grupo_nav = _grupo_nav(dashboard)

        return html.Div(
            [
                dcc.Store(id=f"{prefix}-current-id", data=dashboard.id),
                *( [grupo_nav] if grupo_nav is not None else [] ),
                DashboardTemplate(
                    dashboard,
                    kpis=kpis,
                    filtros=filtros,
                    graficos=graficos,
                    tabela=tabela,
                    actions=actions,
                    visualizacao=visualizacao,
                    id_prefix=prefix,
                    # Cliente não vê o dataset bruto — só admin acessa a
                    # aba "Dados" com a tabela completa.
                    mostrar_dados=is_admin(),
                ),
            ]
        )

    # ---------- callbacks comuns ----------

    # Sincroniza preset ↔ calendário. Sem isto, escolher datas no calendário
    # não tem efeito quando o preset está em qualquer coisa ≠ "custom" —
    # `get_date_range` só lê start/end no ramo "custom". Promovemos pra
    # "Personalizado" automaticamente assim que o cliente toca no calendário.
    #
    # Inputs são as datas (e NÃO o preset), evitando o quirk do Dash 4 com
    # mesma prop como Input+Output do mesmo callback — que se manifestava
    # como "Callback function not found" no browser.
    @callback(
        Output(f"{prefix}-periodo-preset", "value"),
        Input(f"{prefix}-periodo-datas", "start_date"),
        Input(f"{prefix}-periodo-datas", "end_date"),
        State(f"{prefix}-periodo-preset", "value"),
        prevent_initial_call=True,
    )
    def _datas_promovem_custom(start_iso, end_iso, preset_atual):
        # Calendário preenchido em preset não-custom → promove pra
        # "Personalizado" (senão `get_date_range` ignora as datas).
        if start_iso and end_iso and preset_atual != "custom":
            return "custom"
        # X do calendário clicado em "Personalizado" → volta pro preset
        # default da operação (sem isto o dashboard fica em "custom" com
        # datas vazias e cai no fallback de 30d silenciosamente).
        if not start_iso and not end_iso and preset_atual == "custom":
            return periodo_default
        return dash.no_update

    @callback(
        Output(f"{prefix}-periodo-resumo", "children"),
        Input(f"{prefix}-periodo-preset", "value"),
        Input(f"{prefix}-periodo-datas", "start_date"),
        Input(f"{prefix}-periodo-datas", "end_date"),
    )
    def _resumo_periodo(preset, start_iso, end_iso):
        inicio, fim = get_date_range(preset, start_iso, end_iso)
        return [
            html.I(className="bi bi-calendar3 me-2"),
            resumo_template.format(
                inicio=inicio.strftime("%d/%m/%Y"),
                fim=fim.strftime("%d/%m/%Y"),
            ),
        ]

    # Botão "Atualizar agora": limpa o cache (banco + parser + arquivos) e
    # devolve um token novo. O clientside_callback irmão recarrega o
    # browser, fazendo a próxima leitura ir buscar dados frescos da fonte.
    @callback(
        Output(f"{prefix}-refresh-trigger", "data"),
        Input(f"{prefix}-refresh-btn", "n_clicks"),
        State(f"{prefix}-refresh-trigger", "data"),
        prevent_initial_call=True,
    )
    def _atualizar_dados(_n_clicks, token):
        # Invalidação ampla: file cache se reidrata em uma leitura e db cache
        # idem. O escopo por prefixo seria ideal, mas a chave do parsed_dt
        # não tem o dashboard_id (é `id(df)`), então o clear global é o mais
        # seguro contra orphan readings. Clique manual é raro — sem impacto.
        cache.invalidar()
        return (token or 0) + 1

    csv_states = [
        State(f"{prefix}-current-id", "data"),
        State(f"{prefix}-periodo-preset", "value"),
        State(f"{prefix}-periodo-datas", "start_date"),
        State(f"{prefix}-periodo-datas", "end_date"),
        State(f"{prefix}-dia-semana", "value"),
    ]
    if _tem_filtro_ent:
        csv_states.append(State(f"{prefix}-placas", "value"))

    @callback(
        Output(f"{prefix}-export-download", "data"),
        Input(f"{prefix}-export-btn", "n_clicks"),
        *csv_states,
        prevent_initial_call=True,
    )
    def _exportar_excel(_n_clicks, store_id, preset, start_iso, end_iso, dias_semana, *rest):
        df = page_data.carregar_dados(store_id)
        if df is None:
            return None
        placas = rest[0] if _tem_filtro_ent else None
        df_filtrado = page_data.aplicar_filtros(
            df, preset, start_iso, end_iso, dias_semana,
            date_col=date_col, utc=utc, placas=placas, placa_col=_ent_coluna,
        )
        # .xlsx padrão (data/excel_export): abre certo no Excel sem depender
        # de separador/locale; o helper já tira as colunas técnicas.
        inicio, fim = get_date_range(preset, start_iso, end_iso)
        return dcc.send_bytes(
            to_xlsx_bytes(df_filtrado),
            filename=nome_arquivo(store_id, inicio, fim),
        )

    pdf_states = [
        State(f"{prefix}-current-id", "data"),
        State(f"{prefix}-periodo-preset", "value"),
        State(f"{prefix}-periodo-datas", "start_date"),
        State(f"{prefix}-periodo-datas", "end_date"),
        State(f"{prefix}-dia-semana", "value"),
    ]
    if _tem_filtro_ent:
        pdf_states.append(State(f"{prefix}-placas", "value"))
    if _tem_filtro_aux:
        pdf_states.append(State(f"{prefix}-filtro-aux", "value"))
    # Operação custom (declarativa): manda também a seleção atual de
    # gráficos, pra o PDF sair com os MESMOS gráficos da tela.
    if custom:
        pdf_states.append(State(f"{prefix}-graf-seletor", "value"))

    @callback(
        Output(f"{prefix}-pdf-download", "data"),
        Input(f"{prefix}-pdf-btn", "n_clicks"),
        *pdf_states,
        # Desabilita o botão e mostra "Gerando..." enquanto o PDF é gerado.
        running=running_pdf(f"{prefix}-pdf"),
        prevent_initial_call=True,
    )
    def _exportar_pdf(_n_clicks, store_id, preset, start_iso, end_iso, dias_semana, *rest):
        dashboard = page_data.dashboard_por_id(store_id)
        if dashboard is None:
            return None
        df = page_data.carregar_dados(store_id)
        if df is None:
            return None
        # rest segue a ordem de pdf_states: [placas?] [aux?] [graf-seletor?].
        idx = 0
        placas = None
        if _tem_filtro_ent:
            placas = rest[idx]; idx += 1
        aux = None
        if _tem_filtro_aux:
            aux = rest[idx]; idx += 1
        selecionados = rest[idx] if custom else None

        df_filtrado = page_data.aplicar_filtros(
            df, preset, start_iso, end_iso, dias_semana,
            date_col=date_col, utc=utc, placas=placas, placa_col=_ent_coluna,
        )
        inicio, fim = get_date_range(preset, start_iso, end_iso)
        if specs:
            figuras = render_figuras(specs, df_filtrado, cor=dashboard.cor)
        elif custom:
            # Mesmos gráficos da tela: catálogo declarativo + seleção
            # visível (ou padrão, quando o seletor está oculto, ex.: JSL).
            specs_cfg = metricas_engine.specs_de_operacao(dashboard, selecionados)
            figuras = render_figuras(specs_cfg, df_filtrado, cor=dashboard.cor)
        else:
            figuras = []
        # KPIs do PDF batem com a TELA: páginas de código usam o builder; custom
        # RECOMPUTA as métricas sobre o df JÁ FILTRADO (antes usava compute_kpis,
        # que lê o dado NÃO-filtrado → o PDF mostrava o agregado errado quando
        # havia filtro).
        if kpi_builder:
            kpis = kpi_builder(df_filtrado)
        elif custom:
            kpis = metricas_engine.computar_metricas(df_filtrado, dashboard.metricas or [])
        else:
            kpis = compute_kpis(store_id) or dashboard.kpis

        # Filtros aplicados → a seção SÓ entra no PDF quando há filtro ATIVO
        # (não-default). Sem filtro, o bloco "FILTROS APLICADOS" some inteiro.
        # Período/dias contam só quando a coluna de data existe na fonte (senão
        # são no-op, ex.: waker). Cliente (aux) e Motorista/Placas (entidade)
        # sempre contam quando selecionados.
        def _join(v):
            return ", ".join(str(x) for x in (v if isinstance(v, (list, tuple)) else [v]))
        periodo_aplica = df is not None and date_col in df.columns
        periodo_custom = periodo_aplica and preset != periodo_default
        dias_ativo = periodo_aplica and bool(dias_semana)
        tem_filtro = bool(aux) or bool(placas) or periodo_custom or dias_ativo

        filtros = []
        if tem_filtro:
            if periodo_aplica:
                filtros.append(("Período", f"{inicio.strftime('%d/%m/%Y')} a {fim.strftime('%d/%m/%Y')}"))
                if dias_semana:
                    filtros.append(("Dias da semana", _join(
                        [page_data.DIAS_SEMANA_PT.get(d, str(d)) for d in dias_semana]
                    )))
            if aux:
                filtros.append((_aux_label or "Filtro", _join(aux)))
            if placas:
                filtros.append((_ent_label or "Filtro", _join(placas)))

        pdf_bytes = gerar_pdf_dashboard(
            dashboard=dashboard,
            df=df_filtrado,
            figuras=figuras,
            kpis=kpis,
            periodo=(inicio, fim),
            filtros=filtros or None,
            n_registros=len(df_filtrado) if tem_filtro else None,
        )
        return dcc.send_bytes(pdf_bytes, filename=f"{store_id}.pdf")

    # Re-renderiza a tabela da aba Dados em 3 situações: troca de planilha
    # (Excel multi-aba), seleção de coluna no filtro suspenso, ou escolha
    # de valor. Quando coluna+valor estão preenchidos, filtra; senão mostra
    # tudo. prevent_initial_call mantém a tabela montada no layout intacta
    # até qualquer um dos triggers disparar.
    @callback(
        Output(f"{prefix}-tabela-container", "children"),
        Input(f"{prefix}-aba-seletor", "value"),
        Input(f"{prefix}-dados-filtro-coluna", "value"),
        Input(f"{prefix}-dados-filtro-valor", "value"),
        State(f"{prefix}-current-id", "data"),
        prevent_initial_call=True,
    )
    def _renderizar_tabela(aba, coluna_filtro, valor_filtro, store_id):
        if not store_id:
            return dash.no_update
        df_sel, _erro = page_data.carregar_dados_com_erro(store_id, sheet=aba)
        if df_sel is None:
            return _tabela_dados(None, prefix)
        if coluna_filtro and valor_filtro and coluna_filtro in df_sel.columns:
            df_sel = df_sel[df_sel[coluna_filtro].astype(str) == str(valor_filtro)]
        return _tabela_dados(df_sel, prefix)

    # Popula o dropdown "Valor" com os únicos da coluna escolhida. Reset do
    # value quando coluna muda evita filtro fantasma (valor antigo aplicado
    # a coluna nova). Cap em 1000 únicos pra GUIDs/colunas livres não
    # estourarem o dropdown — quem tem mais que isso busca pelo filtro
    # nativo da tabela.
    @callback(
        Output(f"{prefix}-dados-filtro-valor", "options"),
        Output(f"{prefix}-dados-filtro-valor", "value"),
        Input(f"{prefix}-dados-filtro-coluna", "value"),
        State(f"{prefix}-current-id", "data"),
        State(f"{prefix}-aba-seletor", "value"),
        prevent_initial_call=True,
    )
    def _opcoes_filtro_valor(coluna, store_id, aba):
        if not coluna or not store_id:
            return [], None
        df_src, _ = page_data.carregar_dados_com_erro(store_id, sheet=aba)
        if df_src is None or coluna not in df_src.columns:
            return [], None
        valores = sorted(df_src[coluna].dropna().astype(str).unique())[:1000]
        return [{"label": v, "value": v} for v in valores], None

    # ---------- callbacks de conteúdo (só quando há specs) ----------

    if specs:
        conteudo_inputs = [
            Input(f"{prefix}-periodo-preset", "value"),
            Input(f"{prefix}-periodo-datas", "start_date"),
            Input(f"{prefix}-periodo-datas", "end_date"),
            Input(f"{prefix}-dia-semana", "value"),
        ]
        if _tem_filtro_ent:
            conteudo_inputs.append(Input(f"{prefix}-placas", "value"))
        conteudo_state = State(f"{prefix}-current-id", "data")

        def _filtrar(store_id, preset, start_iso, end_iso, dias_semana, placas):
            df = page_data.carregar_dados(store_id)
            if df is None:
                return None
            return page_data.aplicar_filtros(
                df, preset, start_iso, end_iso, dias_semana,
                date_col=date_col, utc=utc, placas=placas, placa_col=_ent_coluna,
            )

        @callback(
            Output(f"{prefix}-graficos-container", "children"),
            *conteudo_inputs,
            conteudo_state,
        )
        def _atualizar_graficos(preset, start_iso, end_iso, dias_semana, *rest):
            placas = rest[0] if _tem_filtro_ent else None
            store_id = rest[-1]
            dashboard = page_data.dashboard_por_id(store_id)
            df = _filtrar(store_id, preset, start_iso, end_iso, dias_semana, placas)
            if df is None:
                return None
            return render_graficos(
                specs, df, cor=dashboard.cor if dashboard else None
            )

        @callback(
            Output(f"{prefix}-kpis-container", "children"),
            *conteudo_inputs,
            conteudo_state,
        )
        def _atualizar_kpis(preset, start_iso, end_iso, dias_semana, *rest):
            placas = rest[0] if _tem_filtro_ent else None
            store_id = rest[-1]
            df = _filtrar(store_id, preset, start_iso, end_iso, dias_semana, placas)
            if df is None:
                return render_kpis(kpi_builder(None))
            return render_kpis(kpi_builder(df))

        @callback(
            Output(f"{prefix}-tv-container", "children"),
            Input(f"{prefix}-tabs", "active_tab"),
            *conteudo_inputs,
            conteudo_state,
        )
        def _atualizar_tv_view(active_tab, preset, start_iso, end_iso, dias_semana, *rest):
            # Só renderiza com a aba TV ativa — evita o Plotly medir um
            # container display:none e devolver gráfico de largura 0.
            if active_tab != "aba-visualizacao":
                return None
            placas = rest[0] if _tem_filtro_ent else None
            store_id = rest[-1]
            dashboard = page_data.dashboard_por_id(store_id)
            df = _filtrar(store_id, preset, start_iso, end_iso, dias_semana, placas)
            if df is None:
                return tv_renderer(None, dashboard, kpi_builder(None))
            return tv_renderer(df, dashboard, kpi_builder(df))

    # ---------- callbacks de conteúdo custom (config declarativa) ----------

    if custom:
        base_inputs = [
            Input(f"{prefix}-periodo-preset", "value"),
            Input(f"{prefix}-periodo-datas", "start_date"),
            Input(f"{prefix}-periodo-datas", "end_date"),
            Input(f"{prefix}-dia-semana", "value"),
        ]
        # Filtro de entidade (placas na JSL, motorista_nome no painel
        # individual): o Input só entra quando há filtro — nesse caso o
        # dropdown existe no layout (ver _filtros). Espelha o caminho de `specs`.
        placas_inputs = (
            [Input(f"{prefix}-placas", "value")] if _tem_filtro_ent else []
        )
        sel_input = Input(f"{prefix}-graf-seletor", "value")
        cur_state = State(f"{prefix}-current-id", "data")

        def _df_filtrado(store_id, preset, start_iso, end_iso, dias_semana, placas=None):
            df = page_data.carregar_dados(store_id)
            if df is None:
                return None
            return page_data.aplicar_filtros(
                df, preset, start_iso, end_iso, dias_semana,
                date_col=date_col, utc=utc, placas=placas, placa_col=_ent_coluna,
            )

        @callback(
            Output(f"{prefix}-kpis-container", "children"),
            *base_inputs,
            *placas_inputs,
            cur_state,
        )
        def _custom_kpis(preset, start_iso, end_iso, dias_semana, *rest):
            placas = rest[0] if _tem_filtro_ent else None
            store_id = rest[-1]
            dashboard = page_data.dashboard_por_id(store_id)
            metricas_cfg = dashboard.metricas if dashboard else []
            df = _df_filtrado(store_id, preset, start_iso, end_iso, dias_semana, placas)
            return render_kpis(metricas_engine.computar_metricas(df, metricas_cfg))

        @callback(
            Output(f"{prefix}-graficos-container", "children"),
            *base_inputs,
            *placas_inputs,
            sel_input,
            cur_state,
        )
        def _custom_graficos(preset, start_iso, end_iso, dias_semana, *rest):
            placas = rest[0] if _tem_filtro_ent else None
            selecionados = rest[-2]
            store_id = rest[-1]
            dashboard = page_data.dashboard_por_id(store_id)
            df = _df_filtrado(store_id, preset, start_iso, end_iso, dias_semana, placas)
            if df is None:
                return None
            specs_cfg = (
                metricas_engine.specs_de_operacao(dashboard, selecionados)
                if dashboard
                else []
            )
            if not specs_cfg:
                return html.Div(
                    "Nenhum gráfico configurado. Configure em /admin/operacoes.",
                    className="text-muted",
                )
            return render_graficos(
                specs_cfg, df, cor=dashboard.cor if dashboard else None
            )

        @callback(
            Output(f"{prefix}-tv-container", "children"),
            Input(f"{prefix}-tabs", "active_tab"),
            *base_inputs,
            *placas_inputs,
            sel_input,
            cur_state,
        )
        def _custom_tv(active_tab, preset, start_iso, end_iso, dias_semana, *rest):
            if active_tab != "aba-visualizacao":
                return None
            placas = rest[0] if _tem_filtro_ent else None
            selecionados = rest[-2]
            store_id = rest[-1]
            dashboard = page_data.dashboard_por_id(store_id)
            # Operação principal de um grupo → mural que percorre TODOS os
            # painéis do grupo (Waker → Motoristas → …). Demais operações caem
            # no renderer normal abaixo (só os próprios gráficos).
            mural = _grupo_tv_view(dashboard)
            if mural is not None:
                return mural
            df = _df_filtrado(store_id, preset, start_iso, end_iso, dias_semana, placas)
            kpis_list = metricas_engine.computar_metricas(
                df, dashboard.metricas if dashboard else []
            )
            specs_cfg = (
                metricas_engine.specs_de_operacao(dashboard, selecionados)
                if dashboard
                else []
            )
            return default_tv_renderer(specs_cfg)(df, dashboard, kpis_list)

        @callback(
            Output(f"{prefix}-graf-feedback", "children"),
            Input(f"{prefix}-graf-salvar", "n_clicks"),
            State(f"{prefix}-current-id", "data"),
            State(f"{prefix}-graf-seletor", "value"),
            prevent_initial_call=True,
        )
        def _custom_salvar_padrao(_n, store_id, selecionados):
            # Guarda server-side: só admin persiste o padrão (o botão já
            # fica escondido para visitante, mas não confiamos só no CSS).
            if not is_admin():
                return dbc.Alert(
                    "Apenas administradores podem salvar o padrão.",
                    color="warning",
                    className="py-1 px-2 mb-0",
                )
            ok = definir_graficos_visiveis(store_id, selecionados or [])
            if ok:
                reload_dashboards()
                return dbc.Alert(
                    "Padrão salvo — este passa a ser o conjunto exibido para todos.",
                    color="success",
                    className="py-1 px-2 mb-0",
                )
            return dbc.Alert(
                "Não foi possível salvar (operação não é custom?).",
                color="danger",
                className="py-1 px-2 mb-0",
            )

    # ---------- clientside (TV / fullscreen / relógio) ----------

    _registrar_clientside(prefix)

    return layout


# ============================================
# Isolamento de boot — uma operação que falha não derruba o app
# ============================================
#
# O scanner de páginas do Dash importa cada `pages/<op>.py` sem capturar
# exceção (ver dash/_pages.py:_import_layouts_from_pages). Qualquer erro
# no setup de UMA operação — `kpi_builder` mal-formado, `specs` inválido,
# argumento errado a `make_operacao_page` — derrubaria o app inteiro.
#
# `fallback_operacao` é chamado pelo shim no `except` em volta de
# `make_operacao_page`: ele registra uma página-stub na mesma URL com um
# layout de erro, imprime o traceback no stdout (para o log do Render) e
# devolve a função layout que o shim atribui a `layout`. As demais
# operações continuam subindo normalmente — isolamento por página.

def _erro_layout(name, exc, tb):
    """Layout exibido para uma operação cujo setup falhou no boot.

    Mostra mensagem genérica para qualquer visitante; traceback completo
    só para admin (não vaza detalhes internos para o cliente).
    """
    def layout(**_kwargs):
        children = [
            html.H1(f"Operação {name} indisponível", className="mb-3"),
            html.P(
                "Esta operação não pôde ser carregada. As demais "
                "continuam funcionando — o erro está isolado a esta página.",
                className="text-muted",
            ),
        ]
        if is_admin():
            children += [
                html.Hr(className="my-4"),
                html.H5("Detalhes (visível só para admin)"),
                html.Pre(
                    f"{type(exc).__name__}: {exc}\n\n{tb}",
                    className="small",
                    style={
                        "whiteSpace": "pre-wrap",
                        "background": "#FFF5F5",
                        "color": "#9C2626",
                        "padding": "1rem",
                        "borderRadius": "4px",
                    },
                ),
            ]
        children.append(
            dbc.Button(
                [html.I(className="bi bi-arrow-left me-1"), "Voltar à Home"],
                href="/",
                color="primary",
                className="mt-3",
            )
        )
        return dbc.Container(children, className="py-5")
    return layout


def fallback_operacao(module, *, name, path=None, path_template=None, order=10, exc):
    """Registra página-stub para uma operação que quebrou no setup.

    Usado pelo shim `pages/<op>.py` no `except` que envolve
    `make_operacao_page(...)`. Se `register_page` já tinha sido chamado
    antes de a exceção subir, a segunda tentativa é silenciada (a página
    continua registrada — só ganha o layout de erro).
    """
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    logger.error(
        "Falha ao registrar operação %s (%s): %s: %s\n%s",
        name, module, type(exc).__name__, exc, tb,
    )
    reg_kwargs = {"name": name, "order": order}
    if path_template is not None:
        reg_kwargs["path_template"] = path_template
    if path is not None:
        reg_kwargs["path"] = path
    try:
        dash.register_page(module, **reg_kwargs)
    except Exception:
        # Já registrada antes do erro — segue normalmente.
        pass
    return _erro_layout(name, exc, tb)
