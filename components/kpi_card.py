from dash import html
import dash_bootstrap_components as dbc

from data.schema import KPI


def KPICard(kpi: KPI):
    header_cols = [
        dbc.Col(html.Div(kpi.label, className="kpi-label"), md=True),
    ]
    if kpi.icone:
        icone_style = {"backgroundColor": kpi.cor} if kpi.cor else {}
        header_cols.append(
            dbc.Col(
                html.Div(
                    html.I(className=f"bi {kpi.icone} kpi-icone"),
                    className="kpi-icone-circulo",
                    style=icone_style,
                ),
                md="auto",
            )
        )

    if kpi.marker_cor:
        marker_classes = "kpi-marker me-2"
        if kpi.marker_alarm:
            marker_classes += " saude-pulse"
        valor_node = html.Div(
            [
                html.Span(
                    html.I(className="bi bi-circle-fill"),
                    style={"color": kpi.marker_cor},
                    className=marker_classes,
                ),
                html.Span(kpi.valor),
            ],
            className="kpi-valor",
        )
    else:
        valor_node = html.Div(kpi.valor, className="kpi-valor")

    body = [
        dbc.Row(header_cols, align="center", className="g-2"),
        valor_node,
    ]

    if kpi.variacao is not None:
        positivo = kpi.variacao >= 0
        seta = "bi-arrow-up-short" if positivo else "bi-arrow-down-short"
        classe = "kpi-variacao-positiva" if positivo else "kpi-variacao-negativa"
        body.append(
            html.Div(
                [
                    html.I(className=f"bi {seta}"),
                    html.Span(f"{kpi.variacao:+.1f}%"),
                ],
                className=f"kpi-variacao {classe}",
            )
        )

    # Card sempre neutro. A cor (kpi.cor) entra só no círculo do ícone acima
    # (icone_style); quando None, o CSS cai no amarelo Goldensat. A antiga
    # variante .kpi-card-colorido foi removida — número escuro legível e
    # superfície limpa pra todos os KPIs (Home e páginas de operação).
    return dbc.Card(
        dbc.CardBody(body),
        className="kpi-card h-100",
    )
