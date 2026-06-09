from dash import dcc, html
import dash_bootstrap_components as dbc


def BotaoExportarCSV(id_prefix: str, label: str = "Exportar CSV"):
    """Renderiza botão de download + dcc.Download. A página plugadora wire-a o callback.

    IDs gerados:
        f"{id_prefix}-btn"      → botão clicável (Input n_clicks)
        f"{id_prefix}-download" → dcc.Download (Output data)
    """
    return html.Span(
        [
            dbc.Button(
                [html.I(className="bi bi-download me-1"), label],
                id=f"{id_prefix}-btn",
                color="secondary",
                outline=True,
                size="sm",
            ),
            dcc.Download(id=f"{id_prefix}-download"),
        ]
    )
