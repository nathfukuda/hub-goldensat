"""Gera PNGs antes/depois do template Plotly global (protótipo).

ANTES  = uma figura no estilo "página de código" (jamef/rastreadores):
         go.Figure default do Plotly + um update_layout mínimo ad-hoc, como
         costuma sair quando cada página estiliza por conta própria.
DEPOIS = exatamente os mesmos dados, com o template 'hub' registrado como
         default (nenhum update_layout de estilo na chamada).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import plotly.graph_objects as go
import plotly.io as pio

from components import plotly_template

OUT = Path(__file__).resolve().parent.parent / "data" / "raw"
OUT.mkdir(parents=True, exist_ok=True)

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun"]
VALORES = [1280, 1610, 1490, 1875, 1720, 2040]


def _barras():
    return go.Bar(x=MESES, y=VALORES, text=VALORES, textposition="outside")


# ---- ANTES: default do Plotly + ajuste ad-hoc típico de página de código ----
pio.templates.default = "plotly"  # garante o default de fábrica
fig_antes = go.Figure(_barras())
fig_antes.update_layout(
    title="Eventos por mês",
    height=360,
    # O tipo de "tempero" que cada página acaba colocando, sem padrão comum:
    margin=dict(l=50, r=30, t=50, b=40),
)
fig_antes.write_image(str(OUT / "demo_antes.png"), width=720, height=360, scale=2)

# ---- DEPOIS: template 'hub' como default; chamada limpa, zero estilo inline --
plotly_template.registrar()  # pio.templates.default = "hub"
fig_depois = go.Figure(_barras())
fig_depois.update_layout(title="Eventos por mês", height=360)
fig_depois.write_image(str(OUT / "demo_depois.png"), width=720, height=360, scale=2)

print("Gerados:")
print(" ", OUT / "demo_antes.png")
print(" ", OUT / "demo_depois.png")
