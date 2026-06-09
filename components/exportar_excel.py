from dash import dcc, html
import dash_bootstrap_components as dbc


def BotaoExportarExcel(id_prefix: str, label: str = "Exportar Excel"):
    """Botão de download .xlsx + dcc.Download. A página plugadora wire-a o
    callback (Input no `-btn`, Output em `-download`).

    Mesmos IDs do antigo BotaoExportarCSV pra ser troca direta:
        f"{id_prefix}-btn"      → botão clicável (Input n_clicks)
        f"{id_prefix}-download" → dcc.Download (Output data)
    """
    return html.Span(
        [
            dbc.Button(
                [html.I(className="bi bi-file-earmark-excel me-1"), label],
                id=f"{id_prefix}-btn",
                color="secondary",
                outline=True,
                size="sm",
            ),
            dcc.Download(id=f"{id_prefix}-download"),
        ]
    )
