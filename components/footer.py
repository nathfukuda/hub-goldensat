from datetime import datetime
from dash import html
import dash_bootstrap_components as dbc


def Footer(texto: str = "Hub Golden Sat"):
    ano = datetime.now().year
    return html.Footer(
        dbc.Container(
            html.Div(
                f"© {ano} {texto}",
                className="footer-texto",
            ),
            fluid=True,
            className="py-3",
        ),
        className="footer mt-5 border-top",
    )
