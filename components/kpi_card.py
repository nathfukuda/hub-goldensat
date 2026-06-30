import urllib.parse

from dash import html
import dash_bootstrap_components as dbc

from data.schema import KPI


def _sparkline_datauri(vals: list[float], cor: str | None) -> str:
    """SVG (área + linha) da tendência como data-URI — leve (vira background do
    div, sem Plotly), re-renderiza barato. viewBox 100x30 esticado pelo CSS;
    stroke não-escalável pra a linha não distorcer."""
    cor = cor or "#F5C518"
    n = len(vals)
    mn, mx = min(vals), max(vals)
    rng = (mx - mn) or 1
    pts = [(i / (n - 1) * 100, 27 - ((v - mn) / rng) * 24) for i, v in enumerate(vals)]
    linha = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"0,30 {linha} 100,30"
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 30' "
        "preserveAspectRatio='none'>"
        f"<polygon points='{area}' fill='{cor}' fill-opacity='0.12'/>"
        f"<polyline points='{linha}' fill='none' stroke='{cor}' stroke-width='2' "
        "vector-effect='non-scaling-stroke' stroke-linejoin='round' "
        "stroke-linecap='round'/>"
        "</svg>"
    )
    return "data:image/svg+xml," + urllib.parse.quote(svg)


def KPICard(kpi: KPI):
    header_cols = [
        dbc.Col(html.Div(kpi.label, className="kpi-label"), md=True),
    ]
    if kpi.icone:
        # "Chip" suave: fundo na cor da op em ~15% (hex de 8 dígitos = +alpha)
        # e ícone na cor cheia — em vez do círculo sólido com ícone branco, que
        # ficava pesado/berrante nas cores fortes. Fallback no amarelo da marca.
        cor = kpi.cor or "#F5C518"
        header_cols.append(
            dbc.Col(
                html.Div(
                    html.I(
                        className=f"bi {kpi.icone} kpi-icone",
                        style={"color": cor},
                    ),
                    className="kpi-icone-circulo",
                    style={"backgroundColor": f"{cor}26"},
                ),
                md="auto",
            )
        )

    # title = valor exato quando o display é compacto (ex.: "12,3 mil" → hover
    # mostra "12.300"). None quando já é exato (Dash omite o atributo).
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
            title=kpi.valor_titulo,
        )
    else:
        valor_node = html.Div(
            kpi.valor, className="kpi-valor", title=kpi.valor_titulo
        )

    body = [
        dbc.Row(header_cols, align="center", className="g-2"),
        valor_node,
    ]

    # Variação vs o período anterior (seta ↑/↓ + % + "vs anterior"). Vem logo
    # abaixo do valor; o sparkline (tendência) fica por baixo.
    if kpi.variacao is not None:
        positivo = kpi.variacao >= 0
        seta = "bi-arrow-up-short" if positivo else "bi-arrow-down-short"
        classe = "kpi-variacao-positiva" if positivo else "kpi-variacao-negativa"
        body.append(
            html.Div(
                [
                    html.I(className=f"bi {seta}"),
                    html.Span(f"{kpi.variacao:+.1f}%"),
                    html.Span("vs anterior", className="kpi-variacao-ref"),
                ],
                className=f"kpi-variacao {classe}",
                title="Variação vs o período anterior",
            )
        )

    # Mini-sparkline de tendência (linha + área na cor do KPI).
    if kpi.sparkline and len(kpi.sparkline) >= 2:
        body.append(
            html.Div(
                className="kpi-spark",
                style={
                    "backgroundImage":
                        f"url(\"{_sparkline_datauri(kpi.sparkline, kpi.cor)}\")",
                },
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
