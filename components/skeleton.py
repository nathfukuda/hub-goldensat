"""Placeholders shimmer ("skeleton") pro carregamento dos gráficos.

Usado como `custom_spinner` do dcc.Loading nas páginas de operação — em vez
do spinner circular, mostra a silhueta dos cards de gráfico enquanto o
callback computa. Dá a sensação de "tá vindo" e evita o salto de layout
quando o conteúdo real entra. O brilho é puro CSS (.skeleton em style.css),
e respeita prefers-reduced-motion.
"""

from dash import html
import dash_bootstrap_components as dbc


def _bloco_grafico():
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(className="skeleton skeleton-titulo"),
                    html.Div(className="skeleton skeleton-legenda"),
                    html.Div(className="skeleton skeleton-grafico"),
                ]
            ),
            className="grafico-card",
        ),
        lg=6,
        xs=12,
    )


def GraficosSkeleton(n: int = 2):
    """Linha de `n` cards-fantasma no formato dos gráficos (2 por linha)."""
    return dbc.Row([_bloco_grafico() for _ in range(n)], className="g-3")
