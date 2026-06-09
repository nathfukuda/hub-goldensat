import math
from typing import Any

from dash import dcc
import plotly.graph_objects as go


CORES_PADRAO = {
    "primary": "#F5C518",
    "secondary": "#1A1A1A",
    "grid": "#F1F3F5",
    "axis": "#DEE2E6",
    "text": "#212529",
}

# Mesma fonte do app (Inter, carregada via Google Fonts em app.py) pros
# gráficos não destoarem dos títulos/labels ao redor. O theme.js reaplica
# cor de texto/eixos por tema; a família é igual nos dois temas.
FONT_FAMILY = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)


def _extrair_serie(dados: Any, coluna: str):
    """Aceita pandas.DataFrame ou dict com listas."""
    if hasattr(dados, "columns"):
        return dados[coluna].tolist()
    return list(dados[coluna])


def _quantil(vals: list, p: float) -> float:
    """Quantil simples (interpolado) de uma lista de números."""
    s = sorted(vals)
    if not s:
        return 0.0
    k = (len(s) - 1) * p
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def _centro_zoom(lats: list, lons: list) -> tuple:
    """Centro e zoom do mapa focados no NÚCLEO dos pontos: centro = mediana e
    zoom ajustado ao span do IQR (25–75 percentil). Usar o miolo (50% central)
    em vez de 5–95 ignora não só outliers, mas a cauda dispersa/lixo de
    coordenada (ex.: eventos espalhados pelo país, ou lon inválida) que senão
    forçaria um zoom-out e desfocaria onde está o grosso das operações.
    Fallback em São Paulo se vazio."""
    if not lats or not lons:
        return -23.55, -46.63, 10.0
    clat = _quantil(lats, 0.5)
    clon = _quantil(lons, 0.5)
    lat_span = max(_quantil(lats, 0.75) - _quantil(lats, 0.25), 0.01)
    lon_span = max(_quantil(lons, 0.75) - _quantil(lons, 0.25), 0.01)
    zoom = max(3.0, min(
        15.0,
        min(math.log2(360 / lon_span), math.log2(170 / lat_span)) - 0.3,
    ))
    return clat, clon, zoom


def build_figure(
    tipo: str,
    dados: Any,
    x: str,
    y: str,
    titulo: str | None = None,
    cor: str | None = None,
) -> go.Figure:
    x_vals = _extrair_serie(dados, x)
    y_vals = _extrair_serie(dados, y)
    cor_final = cor or CORES_PADRAO["primary"]

    if tipo == "mapa":
        # Mapa de pontos (go.Scattermap = maplibre, sem token de mapbox). x =
        # longitude, y = latitude. Coluna opcional "_hover" vira o tooltip.
        # Estilo open-street-map: tiles públicos, carregados no browser.
        texto = (
            _extrair_serie(dados, "_hover")
            if (hasattr(dados, "columns") and "_hover" in dados.columns)
            else None
        )
        trace = go.Scattermap(
            lat=y_vals,
            lon=x_vals,
            mode="markers",
            marker=dict(size=8, color=cor_final),
            text=texto,
            hoverinfo="text" if texto is not None else "none",
        )
        fig = go.Figure(trace)
        # Centro/zoom focados no grosso dos pontos (mediana + 5–95 percentil),
        # pra o mapa enquadrar onde estão as operações sem desfocar por outliers.
        clat, clon, zoom = _centro_zoom(y_vals, x_vals)
        fig.update_layout(
            map=dict(
                style="open-street-map",
                center=dict(lat=clat, lon=clon),
                zoom=zoom,
            ),
            margin=dict(l=0, r=0, t=40 if titulo else 10, b=0),
            title=dict(text=titulo, x=0, font=dict(size=14)) if titulo else None,
            paper_bgcolor="rgba(0,0,0,0)",
            font=dict(family=FONT_FAMILY, size=12, color=CORES_PADRAO["text"]),
            showlegend=False,
        )
        return fig

    if tipo == "line":
        trace = go.Scatter(
            x=x_vals,
            y=y_vals,
            mode="lines+markers",
            line=dict(color=cor_final, width=2.5),
            marker=dict(size=6, color=cor_final),
        )
    elif tipo == "bar":
        trace = go.Bar(
            x=x_vals,
            y=y_vals,
            marker_color=cor_final,
            text=y_vals,
            textposition="outside",
            textfont=dict(size=11, color=CORES_PADRAO["text"]),
            cliponaxis=False,
        )
    else:
        raise ValueError(f"Tipo '{tipo}' não suportado. Use 'line' ou 'bar'.")

    fig = go.Figure(trace)
    fig.update_layout(
        title=dict(text=titulo, x=0, font=dict(size=14)) if titulo else None,
        margin=dict(l=40, r=20, t=40 if titulo else 20, b=40),
        # Fundo transparente: o card por trás define a cor (claro/escuro).
        # As cores de texto/grid/eixo são reaplicadas no client via
        # assets/theme.js (Plotly.relayout em cada troca de tema).
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(
            family=FONT_FAMILY,
            size=12,
            color=CORES_PADRAO["text"],
        ),
        xaxis=dict(
            showgrid=False,
            showline=True,
            linecolor=CORES_PADRAO["axis"],
            ticks="outside",
            tickcolor=CORES_PADRAO["axis"],
        ),
        yaxis=dict(
            showgrid=True,
            gridcolor=CORES_PADRAO["grid"],
            zeroline=False,
        ),
        showlegend=False,
        hoverlabel=dict(bordercolor=CORES_PADRAO["axis"]),
    )
    return fig


def Chart(
    tipo: str,
    dados: Any,
    x: str,
    y: str,
    titulo: str | None = None,
    cor: str | None = None,
    altura: int = 350,
    id: str | None = None,
    filename: str | None = None,
) -> dcc.Graph:
    fig = build_figure(tipo, dados, x, y, titulo=titulo, cor=cor)
    fig.update_layout(height=altura)

    props: dict[str, Any] = {
        "figure": fig,
        # Altura explícita no wrapper <div> do dcc.Graph: necessária pois com
        # responsive=True o Plotly mede o container (não o layout.height) ao
        # disparar resize, e se o wrapper não tiver altura ele achata.
        "style": {"height": f"{altura}px"},
        "config": {
            "displayModeBar": "hover",
            "displaylogo": False,
            "modeBarButtonsToRemove": [
                "zoom2d", "pan2d", "select2d", "lasso2d",
                "zoomIn2d", "zoomOut2d",
                "autoScale2d", "resetScale2d",
            ],
            "toImageButtonOptions": {
                "format": "png",
                "filename": filename or (titulo or "grafico").lower().replace(" ", "-"),
                "scale": 2,
            },
            "responsive": True,
        },
    }
    if id:
        props["id"] = id

    return dcc.Graph(**props)
