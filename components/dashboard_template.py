from dash import html
import dash_bootstrap_components as dbc

from components.page_layout import PageLayout
from data import saude
from data.schema import Dashboard, DashboardStatus


_STATUS_BADGE = {
    DashboardStatus.ATIVO: ("Ativo", "success"),
    DashboardStatus.MANUTENCAO: ("Manutenção", "warning"),
    DashboardStatus.INATIVO: ("Inativo", "secondary"),
}

_SAUDE_CORES = {
    "ok":       ("#16A34A", "Fonte OK"),
    "atrasado": ("#D97706", "Sem dado novo há mais de 24h"),
    "erro":     ("#DC2626", "Erro na última leitura"),
    # var(--color-text-muted): flipa em dark mode pra manter contraste.
    "sem_dado": ("var(--color-text-muted)", "Sem dado ainda"),
}


def _eyebrow_operacao(dashboard: Dashboard):
    """Linha curta acima do título da operação: status configurado +
    bolinha de saúde + última leitura. Espelha o sinal que a Home dá no
    card — quem entra na página vê de cara se a fonte tá viva."""
    label_st, cor_st = _STATUS_BADGE[dashboard.status]
    estado = saude.estado(dashboard.id)
    cor_dot, texto_dot = _SAUDE_CORES[estado["status"]]
    sufixo = ""
    if estado["ultima_ok"]:
        sufixo = f" · última leitura {saude.humanizar_tempo(estado['ultima_ok'])}"
    elif estado["mensagem"]:
        sufixo = f": {estado['mensagem']}"
    dot_classes = "me-1 align-middle"
    if estado["status"] in ("erro", "atrasado"):
        dot_classes += " saude-pulse"
    return [
        dbc.Badge(label_st, color=cor_st, pill=True, className="me-2"),
        html.Span(
            html.I(className="bi bi-circle-fill"),
            style={"color": cor_dot, "fontSize": "0.55rem"},
            className=dot_classes,
        ),
        html.Span(f"{texto_dot}{sufixo}", className="page-eyebrow-saude"),
    ]


def _placeholder():
    return html.Div(
        [
            html.I(className="bi bi-hourglass-split me-2"),
            "Esta seção vai ganhar conteúdo em breve.",
        ],
        className="dashboard-secao-placeholder",
    )


def _secao(titulo: str, conteudo, icone: str):
    return html.Section(
        [
            html.Div(
                [
                    html.I(className=f"bi {icone} me-2"),
                    html.Span(titulo),
                ],
                className="dashboard-secao-titulo",
            ),
            html.Div(
                conteudo if conteudo is not None else _placeholder(),
                className="dashboard-secao-conteudo",
            ),
        ],
        className="dashboard-secao mb-4",
    )


def DashboardTemplate(
    dashboard: Dashboard,
    filtros=None,
    graficos=None,
    tabela=None,
    actions=None,
    kpis=None,
    visualizacao=None,
    id_prefix: str = "dashboard",
    mostrar_dados: bool = True,
):
    """`id_prefix` prefixa os IDs internos (abas, botões do modo TV, relógio)
    para que cada página de operação tenha componentes/callbacks únicos e o
    Dash não acuse callback duplicado. Default "dashboard" mantém a rota
    dinâmica /dashboards/<id> funcionando sem alteração.

    O botão "Home" é sempre exibido — leva o admin pro hub completo e o
    cliente pra sua home reduzida (logo + card + Sair).

    `mostrar_dados=False` esconde a aba "Dados" (tabela crua). Usado para o
    cliente, que não deve ver o dataset bruto — só os gráficos e a visualização.
    """
    voltar = dbc.Button(
        [html.I(className="bi bi-arrow-left me-1"), "Home"],
        href="/",
        color="link",
        className="dashboard-voltar",
    )

    blocos_aba = []
    if kpis is not None:
        blocos_aba.append(html.Div(kpis, className="mb-4"))
    blocos_aba.append(
        html.Div(
            graficos if graficos is not None else _placeholder(),
            className="mt-3",
        )
    )

    aba_dashboards = html.Div(blocos_aba, className="pt-4")

    # Filtros ficam FORA das abas pra serem visíveis em Dashboards, Visualização
    # e Dados sem duplicação de IDs. Em TV mode o CSS mantém esta seção visível.
    filtros_global = html.Div(
        _secao("Filtros", filtros, "bi-funnel"),
        className="dashboard-filtros-global",
    )

    # Nome da operação: overlay absolutamente centralizado sobre a barra
    # toda (ver CSS). Fica fora do fluxo flex pra ancorar no centro REAL da
    # tela — senão era empurrado pra esquerda, já que o lado direito (logo
    # cliente + relógio + botões) é bem mais largo que a logo da esquerda.
    op_nome = html.Div(
        [
            html.Div("Operação", className="dashboard-tv-op-eyebrow"),
            html.Div(dashboard.titulo, className="dashboard-tv-op-nome"),
        ],
        className="dashboard-tv-op-bloco",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )

    # Barra com as logos Goldensat (esq) + cliente (dir) + botão de tela cheia
    # ao lado da logo do cliente. Visível apenas no modo TV (CSS).
    tv_logos = html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        html.Img(src="/assets/logo.png", className="dashboard-tv-logo"),
                        width="auto",
                    ),
                    # Espaçador: empurra as logos pras pontas. O nome é o
                    # overlay op_nome, centralizado sobre a barra inteira.
                    dbc.Col(width=True),
                    dbc.Col(
                        # Logo do cliente só quando a operação tem uma. Sem
                        # logo, nada é exibido (não cai mais num fallback fixo
                        # da JSL, que aparecia em operações sem logo própria).
                        html.Img(
                            src=dashboard.logo,
                            className="dashboard-tv-logo",
                        ) if dashboard.logo else html.Span(),
                        width="auto",
                    ),
                    dbc.Col(
                        html.Div(
                            [
                                html.I(className="bi bi-clock me-1"),
                                html.Span("atualizado ", className="dashboard-tv-relogio-label"),
                                html.Span("--:--", id=f"{id_prefix}-tv-relogio"),
                            ],
                            className="dashboard-tv-relogio-wrapper",
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            html.I(className="bi bi-arrows-fullscreen"),
                            id=f"{id_prefix}-fullscreen-btn",
                            color="link",
                            size="sm",
                            className="dashboard-fullscreen-btn",
                            title="Expandir para tela cheia (ESC para sair)",
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            [html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                            id=f"{id_prefix}-tv-voltar-btn",
                            color="link",
                            size="sm",
                            className="dashboard-tv-voltar-btn",
                            title="Voltar para Dashboards",
                        ),
                        width="auto",
                    ),
                ],
                align="center",
                className="dashboard-tv-header g-2",
            ),
            op_nome,
        ],
        className="dashboard-tv-logos-bar",
    )

    aba_visualizacao = html.Div(
        visualizacao if visualizacao is not None else _placeholder(),
        className="pt-4",
    )

    tabs = [
        dbc.Tab(
            aba_dashboards,
            label="Dashboards",
            tab_id="aba-dashboards",
            active_label_class_name="dashboard-tab-active",
        ),
        dbc.Tab(
            aba_visualizacao,
            label="Visualização",
            tab_id="aba-visualizacao",
            active_label_class_name="dashboard-tab-active",
        ),
    ]
    if mostrar_dados:
        aba_dados = html.Div(
            html.Div(
                tabela if tabela is not None else _placeholder(),
                className="dashboard-secao",
            ),
            className="pt-4",
        )
        tabs.append(
            dbc.Tab(
                aba_dados,
                label="Dados",
                tab_id="aba-dados",
                active_label_class_name="dashboard-tab-active",
            )
        )

    return html.Div(
        [
            voltar,
            PageLayout(
                titulo=dashboard.titulo,
                subtitulo=dashboard.descricao,
                actions=actions,
                logo=dashboard.logo,
                eyebrow=_eyebrow_operacao(dashboard),
                ocultar_admin_nav=True,
                children=[
                    tv_logos,
                    filtros_global,
                    dbc.Tabs(
                        tabs,
                        id=f"{id_prefix}-tabs",
                        active_tab="aba-dashboards",
                        className="dashboard-tabs",
                    ),
                ],
            ),
        ],
        className="dashboard-operacao-page",
        # --op-cor disponível pra TODA a página: acentos (aba ativa, títulos de
        # seção, topo dos cards de gráfico) usam a cor da operação.
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )
