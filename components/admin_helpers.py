from dash import html
import dash_bootstrap_components as dbc


def voltar_home():
    """Botão de voltar pra Home, mesmo estilo do 'Catálogo' dos dashboards
    (link com seta, classe dashboard-voltar). Renderizar no topo da página.
    """
    return dbc.Button(
        [html.I(className="bi bi-arrow-left me-1"), "Home"],
        href="/",
        color="link",
        className="dashboard-voltar",
    )


def acesso_negado():
    return dbc.Container(
        [
            html.H1("Acesso negado", className="mb-3"),
            html.P(
                "Esta página requer acesso de administrador. "
                "Inicie o app com IS_ADMIN=true.",
                className="text-muted",
            ),
            dbc.Button(
                [html.I(className="bi bi-arrow-left me-1"), "Voltar para a Home"],
                href="/",
                color="primary",
            ),
        ],
        className="py-5",
    )
