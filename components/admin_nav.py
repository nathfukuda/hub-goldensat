from dash import html
import dash_bootstrap_components as dbc


def _nav_item(icone: str, label: str, href: str):
    return dbc.NavLink(
        html.Div(
            [
                html.Div(
                    html.I(className=f"bi {icone}"),
                    className="admin-nav-link-icone",
                ),
                html.Span(label, className="admin-nav-link-label"),
            ],
            className="admin-nav-link-inner",
        ),
        href=href,
        active="exact",
        className="admin-nav-link",
    )


def AdminNav():
    return html.Nav(
        dbc.Container(
            dbc.Row(
                [
                    # Brand: shield + texto + indicador de status
                    dbc.Col(
                        html.Div(
                            [
                                html.Div(
                                    html.I(className="bi bi-shield-lock-fill"),
                                    className="admin-nav-badge",
                                ),
                                html.Div(
                                    [
                                        html.Div(
                                            "PAINEL ADMINISTRATIVO",
                                            className="admin-nav-eyebrow",
                                        ),
                                        html.Div(
                                            [
                                                html.Span(
                                                    "Goldensat Hub",
                                                    className="admin-nav-titulo",
                                                ),
                                                html.Span(
                                                    [
                                                        html.Span(
                                                            className="admin-nav-status-dot"
                                                        ),
                                                        "Online",
                                                    ],
                                                    className="admin-nav-status",
                                                ),
                                            ],
                                            className="admin-nav-titulo-row",
                                        ),
                                    ],
                                    className="admin-nav-label-textos",
                                ),
                            ],
                            className="admin-nav-label",
                        ),
                        width="auto",
                    ),
                    # Separador vertical
                    dbc.Col(
                        html.Div(className="admin-nav-divisor"),
                        width="auto",
                        className="d-none d-md-block",
                    ),
                    # Nav links (toma o espaço do meio)
                    dbc.Col(
                        dbc.Nav(
                            [
                                _nav_item(
                                    "bi-database-fill",
                                    "Fontes de Dados",
                                    "/admin/dados",
                                ),
                                _nav_item(
                                    "bi-pencil-square",
                                    "Editar Operações",
                                    "/admin/operacoes",
                                ),
                            ],
                            navbar=True,
                            className="admin-nav-links",
                        ),
                        md=True,
                    ),
                    # Separador vertical
                    dbc.Col(
                        html.Div(className="admin-nav-divisor"),
                        width="auto",
                        className="d-none d-md-block",
                    ),
                    # CTA
                    dbc.Col(
                        dbc.Button(
                            [
                                html.I(className="bi bi-plus-lg me-2"),
                                "Nova Operação",
                            ],
                            id="nova-op-abrir",
                            color="primary",
                            size="sm",
                            n_clicks=0,
                            className="admin-nav-cta",
                        ),
                        width="auto",
                    ),
                ],
                align="center",
                className="g-3 flex-nowrap",
            ),
            fluid=True,
        ),
        className="admin-nav",
    )
