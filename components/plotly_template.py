"""Template Plotly global do Hub — PROTÓTIPO.

Centraliza num `plotly.io.template` o estilo que hoje vive solto dentro de
`components/chart.py` (fonte Inter, fundos transparentes, x sem grid/com
linha, y com grid discreta, hover sóbrio). Registrando como default, QUALQUER
figura — inclusive as montadas à mão em jamef/rastreadores/tags — herda o
mesmo visual sem reescrever cada `update_layout`.

Valores no modo CLARO. O assets/theme.js já reaplica font/grid/eixo/hover por
tema (claro↔escuro) em cima de qualquer figura no DOM, então o template só
precisa definir o estado claro — o dark continua sendo responsabilidade dele.

Uso (no app.py, uma vez):
    from components import plotly_template
    plotly_template.registrar()           # vira o default de todo go.Figure
"""

import plotly.graph_objects as go
import plotly.io as pio

# Mesmos tokens de style.css / chart.py (fonte de verdade dos valores).
_FONT_FAMILY = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"
_TEXT = "#212529"

NOME = "hub"


def construir() -> go.layout.Template:
    """Monta o template 'hub' a partir dos tokens. Sem efeitos colaterais."""
    return go.layout.Template(
        layout=dict(
            font=dict(family=_FONT_FAMILY, size=12, color=_TEXT),
            # Card por trás define o fundo (claro/escuro) — figura transparente.
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            margin=dict(l=40, r=20, t=40, b=40),
            title=dict(x=0, font=dict(size=14)),
            colorway=["#F5C518", "#2563EB", "#198754", "#FD7E14", "#DC3545", "#0DCAF0"],
            xaxis=dict(
                showgrid=False,
                showline=True,
                linecolor=_AXIS,
                ticks="outside",
                tickcolor=_AXIS,
                zeroline=False,
            ),
            yaxis=dict(
                showgrid=True,
                gridcolor=_GRID,
                zeroline=False,
            ),
            hoverlabel=dict(bordercolor=_AXIS),
            showlegend=False,
        )
    )


def registrar(tornar_default: bool = True) -> None:
    """Registra o template em pio.templates['hub'] e o torna default."""
    pio.templates[NOME] = construir()
    if tornar_default:
        pio.templates.default = NOME
