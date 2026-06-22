"""GS Acionamento — dashboard AO VIVO.

Página em `/dashboard` que mostra o painel já agregado do GS Acionamento,
buscado AO VIVO na API (data/gs_acionamento.py). Dois fluxos de acesso
(ver `_resolver_acesso`):

    • redirect do gsacionamento com ?token=&tipo= (cliente/comercial/admin);
    • card do Hub / redirect admin (sem token) → painel ADMIN com o token de
      serviço GS_ADMIN_TOKEN do .env, sem login do Hub.

Por tipo:
    admin     → resumo geral + lucro mensal, ranking de clientes/agentes/comerciais
    comercial → carteira do comercial (clientes/agentes/evolução)
    cliente   → frota do cliente (veículos/km/serviços/rotas)

Reaproveita o DashboardTemplate (abas Dashboards/Visualização + barra de TV)
e a infra de paginação de TV compartilhada (assets/tv_paginacao.js via
_tv_nav), no mesmo padrão das demais operações de código (ex.: pages/jamef.py).
A aba Visualização quebra os gráficos em telas navegáveis/rotativas pro modo TV.

A string "register_page" precisa aparecer no arquivo para o scanner de
páginas do Dash importá-lo; `dash.register_page` abaixo já satisfaz isso.
"""

import logging
from datetime import date, timedelta
from io import BytesIO

import dash
from dash import Input, Output, State, callback, clientside_callback, dcc, html
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from components.kpi_card import KPICard
from components.dashboard_template import DashboardTemplate
from components.exportar_excel import BotaoExportarExcel
from components.exportar_pdf import BotaoExportarPDF, running_pdf
from data.schema import KPI
from data import gs_acionamento as gs, page_data
from data.excel_export import nome_arquivo
from data.pdf_export import gerar_pdf_dashboard
from pages.base_operacao import _TV_ROTACAO_SEGUNDOS, _TV_POR_PAGINA, _tv_nav

logger = logging.getLogger(__name__)

# path="/dashboard" casa com o DASHBOARD_EXTERNO_URL + /dashboard/ que o
# gsacionamento monta no redirect (o Dash normaliza a barra final).
dash.register_page(
    __name__,
    path="/dashboard",
    name="GS Acionamento",
    order=5,
)

PREFIX = "gsa"
DASHBOARD_ID = "gs-acionamento"

# Paleta = cores da LOGO do GS Acionamento: dourado do brasão + verdes do
# fundo/acentos. Sem azul/vermelho/roxo (fora da marca) — os nomes antigos
# viram apelidos mapeados pra ouro/verde, então o resto do código segue sem
# mexer. Charts ficam coesos com a logo (verde-escuro #003010 da operação).
COR_OURO = "#E7B800"          # dourado do brasão (águia/escudo)
COR_OURO_CLARO = "#F0C75E"
COR_OURO_ESCURO = "#9A7B0A"   # bronze
COR_VERDE = "#2FAE4F"         # verde vivo (texto "ACOMPANHAMENTO" / ondas)
COR_VERDE_ESCURO = "#0B5E2A"  # verde do fundo
COR_VERDE_CLARO = "#7FD199"
COR_VERDE_MEDIO = "#1B7A38"
COR_CINZA = "#ADB5BD"
# Apelidos mantidos pra compatibilidade — todos remapeados pra ouro/verde:
COR_PRIMARY = COR_OURO
COR_AZUL = COR_VERDE_ESCURO
COR_VERMELHO = COR_OURO_ESCURO
COR_ROXO = COR_VERDE_MEDIO
COR_LARANJA = COR_OURO_CLARO
COR_TEAL = COR_VERDE
# Paleta categórica (donuts): alterna ouro e verdes.
_PALETA = [COR_OURO, COR_VERDE, COR_VERDE_ESCURO, COR_OURO_CLARO,
           COR_VERDE_CLARO, COR_OURO_ESCURO, COR_VERDE_MEDIO, "#C9A227", "#3FBF6A"]
_FONT = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"


def _rgba(hex_cor: str, alpha: float) -> str:
    """rgba(...) de um hex — pro preenchimento translúcido sob as linhas."""
    h = (hex_cor or COR_PRIMARY).lstrip("#")
    if len(h) != 6:
        h = COR_PRIMARY.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"

# Quantos gráficos por tela no modo TV (override do default global; o
# operacoes.json pode sobrepor por tv_por_pagina). 4 = grade 2×2 confortável
# (mesmo padrão da Jamef). No modo TV os cards são SEMPRE meia-largura (md=6)
# pra a grade ficar uniforme — misturar md=12 e md=6 quebra o cálculo de
# altura das linhas (--tv-grade-rows assume 2 colunas).
TV_POR_PAGINA = 4


# ============================================
# Formatação
# ============================================

def _f(v) -> float:
    """Valor monetário/numérico da API (vem como string) → float. Dinheiro é
    string pra não perder precisão; aqui convertemos só para plotar/formatar."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _fmt_int(v) -> str:
    try:
        return f"{int(round(_f(v))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt_money(v) -> str:
    n = _f(v)
    # pt-BR: milhar com ponto, decimal com vírgula.
    s = f"{n:,.2f}"  # 1,234,567.89
    s = s.replace(",", "@").replace(".", ",").replace("@", ".")
    return f"R$ {s}"


def _fmt_km(v) -> str:
    return f"{_fmt_int(v)} km"


def _fmt_kpi(v) -> str:
    """Contador COMPACTO pros KPIs: 12.300 → '12,3 mil', 1.234.567 → '1,2 mi'.
    Abaixo de 1000 fica exato. Barras/tabela seguem com _fmt_int (exato)."""
    try:
        n = float(_f(v))
    except (TypeError, ValueError):
        return "—"
    a = abs(n)
    if a < 1000:
        return _fmt_int(v)
    for limite, sufixo in ((1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if a >= limite:
            q = n / limite
            s = f"{q:.1f}".rstrip("0").rstrip(".").replace(".", ",")
            return f"{s} {sufixo}"
    return _fmt_int(v)


# ============================================
# Filtros: Top N (rankings) + períodos rápidos
# ============================================

_TOPN_PADRAO = 10


def _topn_val(v) -> "int | None":
    """Valor do seletor Top N → int (None = 'todos', mostra tudo)."""
    if v == "todos":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return _TOPN_PADRAO


def _topn(itens, n):
    """Corta a lista nos N primeiros (a API já vem ordenada desc). N None =
    todos. Listas de série temporal NÃO passam por aqui — só rankings."""
    if not itens or n is None:
        return itens
    return itens[:n]


def _preset_datas(preset):
    """Período rápido → (inicio, fim) em YYYY-MM-DD. 'tudo' = sem datas
    (histórico completo). Datas calculadas relativas a hoje."""
    hoje = date.today()
    if preset == "7":
        return (hoje - timedelta(days=6)).isoformat(), hoje.isoformat()
    if preset == "30":
        return (hoje - timedelta(days=29)).isoformat(), hoje.isoformat()
    if preset == "mes":
        return hoje.replace(day=1).isoformat(), hoje.isoformat()
    if preset == "ano":
        return date(hoje.year, 1, 1).isoformat(), hoje.isoformat()
    return None, None


# ============================================
# Figuras (Plotly, tema claro)
# ============================================

def _layout_fig(fig: go.Figure, *, horizontal: bool = False,
                legenda: bool = False) -> go.Figure:
    fig.update_layout(
        autosize=True,
        margin=dict(l=48, r=24, t=16, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        # Tooltip com a cara da marca (fundo branco + borda no dourado do GS).
        hoverlabel=dict(
            bgcolor="white",
            bordercolor=COR_PRIMARY,
            font=dict(family=_FONT, size=12, color="#212529"),
        ),
        showlegend=legenda,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
    )
    # Barras arredondadas + rótulo de valor em cinza suave (só barras, mantém
    # a cor) — mesmo polimento das operações da factory.
    fig.update_traces(
        marker_cornerradius=5,
        textfont_color="#868E96",
        selector=dict(type="bar"),
    )
    if horizontal:
        fig.update_yaxes(showgrid=False, automargin=True)
        fig.update_xaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    else:
        fig.update_xaxes(showgrid=False, showline=True, linecolor=_AXIS,
                         ticks="outside", tickcolor=_AXIS)
        fig.update_yaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    return fig


def _fig_vazia(msg: str = "Sem dados no período.") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False,
                       font=dict(family=_FONT, size=13, color=COR_CINZA))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _layout_fig(fig)


def _fig_linha(itens, campo_x, series) -> go.Figure:
    """Linha multi-série. `series` = [(label, campo, cor, money)]."""
    if not itens:
        return _fig_vazia()
    x = [str(i.get(campo_x, "")) for i in itens]
    fig = go.Figure()
    # Área translúcida só quando há UMA série — com várias, o preenchimento
    # sobreposto polui. Dá profundidade nas séries únicas.
    unica = len(series) == 1
    for label, campo, cor, _money in series:
        fig.add_trace(go.Scatter(
            x=x, y=[_f(i.get(campo)) for i in itens],
            mode="lines+markers" if len(x) <= 60 else "lines",
            name=label, line=dict(color=cor, width=2.5),
            marker=dict(size=6, color=cor),
            fill="tozeroy" if unica else None,
            fillcolor=_rgba(cor, 0.10) if unica else None,
        ))
    fig.update_layout(hovermode="x unified")
    return _layout_fig(fig, legenda=True)


def _fig_barras_v(itens, campo_label, campo_valor, cor, *, money=False) -> go.Figure:
    if not itens:
        return _fig_vazia()
    x = [str(i.get(campo_label, "")) for i in itens]
    y = [_f(i.get(campo_valor)) for i in itens]
    fmt = _fmt_money if money else _fmt_int
    fig = go.Figure(go.Bar(
        x=x, y=y, marker_color=cor,
        text=[fmt(v) for v in y], textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    return _layout_fig(fig)


def _fig_barras_h(itens, campo_label, campo_valor, cor, *, money=False) -> go.Figure:
    if not itens:
        return _fig_vazia()
    # Maior no topo: a API já vem ordenada desc; invertemos pro barh.
    labels = [str(i.get(campo_label, "")) for i in itens][::-1]
    valores = [_f(i.get(campo_valor)) for i in itens][::-1]
    fmt = _fmt_money if money else _fmt_int
    fig = go.Figure(go.Bar(
        y=labels, x=valores, orientation="h", marker_color=cor,
        text=[fmt(v) for v in valores], textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    return _layout_fig(fig, horizontal=True)


def _fig_donut(itens, campo_label, campo_valor) -> go.Figure:
    # Antes era um donut (pizza). Agora renderiza BARRA HORIZONTAL — coeso com o
    # resto do hub (sem gráficos de pizza), na cor dourada da marca. Mantém o
    # nome/assinatura pra não mexer nas chamadas.
    return _fig_barras_h(itens, campo_label, campo_valor, COR_PRIMARY)


def _fig_agrupada(itens, campo_label, series) -> go.Figure:
    """Barras agrupadas. `series` = [(label, campo, cor)]."""
    if not itens:
        return _fig_vazia()
    x = [str(i.get(campo_label, "")) for i in itens]
    fig = go.Figure()
    for label, campo, cor in series:
        fig.add_trace(go.Bar(
            x=x, y=[_f(i.get(campo)) for i in itens], name=label,
            marker_color=cor,
        ))
    fig.update_layout(barmode="group")
    return _layout_fig(fig, legenda=True)


# ============================================
# KPIs
# ============================================

def _render_kpis(kpis: list[KPI], *, tv: bool = False):
    classe = ("g-2 dashboard-tv-kpis flex-nowrap" if tv
              else "g-3 op-kpis-web")
    return dbc.Row([dbc.Col(KPICard(k)) for k in kpis], className=classe)


def _kpis_admin(r: dict) -> list[KPI]:
    return [
        KPI("Acionamentos", _fmt_kpi(r.get("total_acionamentos")),
            icone="bi-flag", cor=COR_PRIMARY),
        KPI("Concluídos", _fmt_kpi(r.get("total_concluidos")),
            icone="bi-check2-circle", cor=COR_VERDE),
        KPI("Faturamento bruto", _fmt_money(r.get("faturamento_bruto")),
            icone="bi-cash-stack", cor=COR_AZUL),
        KPI("Pago a agentes", _fmt_money(r.get("valor_pago_agentes")),
            icone="bi-people", cor=COR_LARANJA),
        KPI("Lucro total", _fmt_money(r.get("lucro_total")),
            icone="bi-graph-up-arrow", cor=COR_ROXO),
        KPI("Cancelados", _fmt_kpi(r.get("total_cancelados")),
            icone="bi-x-circle", cor=COR_VERMELHO),
    ]


def _kpis_comercial(r: dict) -> list[KPI]:
    return [
        KPI("Clientes", _fmt_kpi(r.get("total_clientes")),
            icone="bi-building", cor=COR_PRIMARY),
        KPI("Acionamentos", _fmt_kpi(r.get("total_acionamentos")),
            icone="bi-flag", cor=COR_AZUL),
        KPI("Concluídos", _fmt_kpi(r.get("total_concluidos")),
            icone="bi-check2-circle", cor=COR_VERDE),
        KPI("Faturamento bruto", _fmt_money(r.get("faturamento_bruto")),
            icone="bi-cash-stack", cor=COR_LARANJA),
        KPI("Pago a agentes", _fmt_money(r.get("valor_pago_agentes")),
            icone="bi-people", cor=COR_TEAL),
        KPI("Lucro total", _fmt_money(r.get("lucro_total")),
            icone="bi-graph-up-arrow", cor=COR_ROXO),
    ]


def _kpis_cliente(r: dict) -> list[KPI]:
    return [
        KPI("Acionamentos", _fmt_kpi(r.get("total_acionamentos")),
            icone="bi-flag", cor=COR_PRIMARY),
        KPI("Concluídos", _fmt_kpi(r.get("total_concluidos")),
            icone="bi-check2-circle", cor=COR_VERDE),
        KPI("Aprovados", _fmt_kpi(r.get("total_aprovados")),
            icone="bi-hand-thumbs-up", cor=COR_AZUL),
        KPI("Faturamento", _fmt_money(r.get("faturamento_total")),
            icone="bi-cash-stack", cor=COR_LARANJA),
        KPI("KM rodado", _fmt_km(r.get("km_total_rodado")),
            icone="bi-speedometer2", cor=COR_TEAL),
        KPI("KM excedente", _fmt_km(r.get("km_total_excedente")),
            icone="bi-plus-circle", cor=COR_ROXO),
    ]


def _kpis_tipo(tipo: str, resumo: dict) -> list[KPI]:
    if tipo == "admin":
        return _kpis_admin(resumo)
    if tipo == "comercial":
        return _kpis_comercial(resumo)
    return _kpis_cliente(resumo)


# ============================================
# Specs dos gráficos por tipo
#   (gid, titulo, legenda, figura, wide) — fonte única usada tanto pela aba
#   Dashboards (grade web) quanto pela Visualização (modo TV). `wide` = ocupa
#   a largura toda (linha temporal / barras agrupadas grandes).
# ============================================

def _specs_admin(d: dict, top_n) -> list:
    g = d.get("graficos", {}) or {}
    cli = d.get("clientes", {}) or {}
    agt = d.get("agentes", {}) or {}
    com = d.get("comerciais", {}) or {}
    return [
        ("g1", "Lucro mensal",
         "Faturamento, custo com agentes e lucro mês a mês.",
         _fig_linha(g.get("lucro_mensal"), "mes", [
             ("Faturamento", "faturamento", COR_PRIMARY, True),
             ("Custo agentes", "custo_agentes", COR_VERMELHO, True),
             ("Lucro", "lucro", COR_VERDE, True),
         ]), True),
        ("g2", "Acionamentos por dia",
         "Volume diário de acionamentos no período.",
         _fig_barras_v(g.get("acionamentos_por_dia"), "dia", "total",
                       COR_PRIMARY), True),
        ("g3", "Acionamentos por comercial",
         "Distribuição dos acionamentos entre os comerciais.",
         _fig_donut(_topn(g.get("comerciais_acionamentos"), top_n),
                    "comercial_nome", "acionamentos"), False),
        ("g4", "Clientes — mais acionamentos",
         "Clientes que mais acionaram no período.",
         _fig_barras_h(_topn(cli.get("mais_acionamentos"), top_n),
                       "cliente_nome", "acionamentos", COR_AZUL), False),
        ("g5", "Clientes — que mais pagam",
         "Clientes por valor total faturado.",
         _fig_barras_h(_topn(cli.get("mais_pagam"), top_n),
                       "cliente_nome", "valor_total", COR_PRIMARY, money=True), False),
        ("g6", "Agentes — mais acionamentos",
         "Agentes com mais acionamentos atendidos.",
         _fig_barras_h(_topn(agt.get("mais_acionamentos"), top_n),
                       "agente_nome", "acionamentos", COR_TEAL), False),
        ("g7", "Agentes — mais bem pagos",
         "Agentes por valor total recebido.",
         _fig_barras_h(_topn(agt.get("mais_bem_pagos"), top_n),
                       "agente_nome", "valor_total", COR_VERDE, money=True), False),
        ("g8", "Comerciais — faturamento × lucro",
         "Faturamento e lucro gerados por cada comercial.",
         _fig_agrupada(_topn(com.get("ranking_por_lucro"), top_n), "comercial_nome", [
             ("Faturamento", "faturamento", COR_OURO),
             ("Lucro", "lucro", COR_VERDE),
         ]), False),
        ("g9", "Clientes por comercial — faturamento × lucro",
         "Top clientes com faturamento e lucro lado a lado.",
         _fig_agrupada(_topn(com.get("ranking_clientes_lucro"), top_n), "cliente_nome", [
             ("Faturamento", "faturamento", COR_PRIMARY),
             ("Lucro", "lucro", COR_VERDE),
         ]), True),
    ]


def _specs_comercial(d: dict, top_n) -> list:
    return [
        ("g1", "Evolução mensal",
         "Acionamentos, faturamento e lucro mês a mês.",
         _fig_linha(d.get("evolucao_mensal"), "mes", [
             ("Acionamentos", "acionamentos", COR_AZUL, False),
             ("Faturamento", "faturamento", COR_PRIMARY, True),
             ("Lucro", "lucro", COR_VERDE, True),
         ]), True),
        ("g2", "Acionamentos por cliente",
         "Volume de acionamentos por cliente da carteira.",
         _fig_barras_v(_topn(d.get("acionamentos_por_cliente"), top_n),
                       "cliente_nome", "acionamentos", COR_AZUL), False),
        ("g3", "Acionamentos por agente",
         "Volume de acionamentos atendidos por agente.",
         _fig_barras_v(_topn(d.get("acionamentos_por_agente"), top_n),
                       "agente_nome", "acionamentos", COR_TEAL), False),
        ("g4", "Clientes — pagamento",
         "Clientes da carteira por valor total pago.",
         _fig_barras_h(_topn(d.get("ranking_clientes_pagamento"), top_n),
                       "cliente_nome", "valor_total", COR_PRIMARY, money=True), False),
        ("g5", "Agentes — pagamento",
         "Agentes por valor total recebido.",
         _fig_barras_h(_topn(d.get("ranking_agentes_pagamento"), top_n),
                       "agente_nome", "valor_total", COR_VERDE, money=True), False),
    ]


def _specs_cliente(d: dict, top_n) -> list:
    return [
        ("g1", "Evolução mensal",
         "Acionamentos e quilometragem (total e excedente) mês a mês.",
         _fig_linha(d.get("evolucao_mensal"), "mes", [
             ("Acionamentos", "acionamentos", COR_AZUL, False),
             ("KM total", "km_total", COR_TEAL, False),
             ("KM excedente", "km_excedente", COR_VERMELHO, False),
         ]), True),
        ("g2", "Veículos mais acionados",
         "Distribuição dos acionamentos por placa.",
         _fig_donut(_topn(d.get("veiculos_mais_acionados"), top_n), "placa",
                    "acionamentos"), False),
        ("g3", "KM por veículo — total × excedente",
         "Quilometragem total e excedente por placa.",
         _fig_agrupada(_topn(d.get("km_por_veiculo"), top_n), "placa", [
             ("KM total", "km_total", COR_TEAL),
             ("KM excedente", "km_excedente", COR_VERMELHO),
         ]), False),
        ("g4", "Serviços mais solicitados",
         "Distribuição dos acionamentos por tipo de serviço.",
         _fig_donut(
             [{"_label": f"{s.get('codigo', '')} · {s.get('nome_variacao', '')}".strip(" ·"),
               "acionamentos": s.get("acionamentos")}
              for s in _topn(d.get("servicos_mais_solicitados") or [], top_n)],
             "_label", "acionamentos"), False),
    ]


def _specs(tipo: str, d: dict, top_n=None) -> list:
    if tipo == "admin":
        return _specs_admin(d, top_n)
    if tipo == "comercial":
        return _specs_comercial(d, top_n)
    return _specs_cliente(d, top_n)


# ============================================
# Gráficos (aba Dashboards — grade web)
# ============================================

def _graph(fig: go.Figure, gid: str, altura: int = 340) -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": f"{altura}px"},
        config={
            "displaylogo": False,
            "displayModeBar": "hover",
            "modeBarButtonsToRemove": [
                "zoom2d", "pan2d", "select2d", "lasso2d",
                "zoomIn2d", "zoomOut2d", "autoScale2d", "resetScale2d",
            ],
            "responsive": True,
        },
    )


def _card(titulo: str, legenda: str, conteudo, *, lg: int = 6) -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.H5(titulo, className="grafico-titulo"),
                html.P(legenda, className="grafico-legenda"),
                conteudo,
            ]),
            className="mb-3 grafico-card",
        ),
        lg=lg, xs=12,
    )


def _tabela_rotas(itens) -> dbc.Table:
    if not itens:
        return dbc.Table(html.Tbody(html.Tr(html.Td(
            "Sem rotas no período.", className="text-muted"))), borderless=True)
    linhas = []
    for i, rota in enumerate(itens, 1):
        linhas.append(html.Tr([
            html.Td(str(i), className="text-muted fw-bold", style={"width": "32px"}),
            html.Td(rota.get("origem") or "—", className="fw-medium"),
            html.Td("→", className="text-muted"),
            html.Td(rota.get("destino") or "—", className="fw-medium"),
            html.Td(_fmt_int(rota.get("acionamentos")),
                    className="text-center fw-bold", style={"color": COR_AZUL}),
        ]))
    return dbc.Table(
        [html.Thead(html.Tr([
            html.Th("#"), html.Th("Origem"), html.Th(""),
            html.Th("Destino"), html.Th("Acion.", className="text-center"),
        ])), html.Tbody(linhas)],
        hover=True, responsive=True, className="align-middle",
    )


def _grade_web(tipo: str, d: dict, top_n=None):
    cards = [
        _card(titulo, legenda, _graph(fig, f"{PREFIX}-{gid}"),
              lg=(12 if wide else 6))
        for gid, titulo, legenda, fig, wide in _specs(tipo, d, top_n)
    ]
    # Cliente: rotas é tabela (não vai pro modo TV), entra só na grade web.
    if tipo == "cliente":
        cards.append(_card(
            "Rotas mais solicitadas",
            "Trajetos origem → destino com mais acionamentos.",
            _tabela_rotas(_topn(d.get("rotas_mais_solicitadas"), top_n)), lg=12))
    return html.Div(dbc.Row(cards, className="g-3"))


# ============================================
# Visualização (modo TV) — telas paginadas/rotativas
# ============================================

def _tv_card(gid, titulo, fig, _wide):
    # No modo TV todos os cards são md=6 (grade uniforme 2 colunas). O `wide`
    # vale só pra grade web — aqui é ignorado de propósito (ver TV_POR_PAGINA).
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.H5(titulo, className="grafico-titulo dashboard-tv-grafico-titulo"),
                _graph(fig, f"{PREFIX}-{gid}-tv", altura=300),
            ]),
            className="grafico-card dashboard-tv-grafico-card h-100",
        ),
        md=6,
    )


def _tv_view(tipo: str, d: dict, kpis: list[KPI], top_n=None):
    """Modo TV (1920×1080): KPIs fixos no topo + gráficos numa grade que
    quebra em telas navegáveis/rotativas acima de `por_pagina` (mesma infra
    de assets/tv_paginacao.js usada pelas outras operações)."""
    specs = _specs(tipo, d, top_n)
    _dash = page_data.dashboard_por_id(DASHBOARD_ID)
    rotacao = getattr(_dash, "tv_rotacao_segundos", None) or _TV_ROTACAO_SEGUNDOS
    por_pagina = getattr(_dash, "tv_por_pagina", None) or TV_POR_PAGINA or _TV_POR_PAGINA

    kpis_row = html.Div(_render_kpis(kpis, tv=True))

    def _tela(fatia, ativa):
        n_linhas = max(1, -(-len(fatia) // 2))  # teto(cards / 2 colunas)
        cards = [_tv_card(gid, t, fig, wide) for gid, t, _l, fig, wide in fatia]
        return html.Div(
            dbc.Row(cards, className="g-2 dashboard-tv-row mt-1", justify="center"),
            className="tv-page tv-page-grade" + (" tv-page-active" if ativa else ""),
            style={"--tv-grade-rows": str(n_linhas)},
        )

    if len(specs) <= por_pagina:
        grade = _tela(specs, ativa=True)
        return html.Div(
            [kpis_row, html.Div([grade], className="dashboard-tv-pages")],
            className="dashboard-tv-mode",
        )

    paginas = [
        _tela(specs[i:i + por_pagina], ativa=(i == 0))
        for i in range(0, len(specs), por_pagina)
    ]
    miolo = html.Div(
        paginas, className="dashboard-tv-pages",
        **{"data-tv-rotate-secs": str(rotacao)},
    )
    return html.Div(
        [kpis_row, miolo, _tv_nav(len(paginas))],
        className="dashboard-tv-mode",
    )


# ============================================
# Exportação (Excel multi-aba + PDF)
# ============================================

def _to_date(s):
    """'YYYY-MM-DD' (do DatePicker) → date, ou None."""
    try:
        return date.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None


def _tabelas_export(tipo: str, d: dict) -> list:
    """(nome_aba, DataFrame) p/ o Excel: Resumo + cada tabela do tipo. Exporta
    os dados COMPLETOS do período (não aplica o Top N da tela — Excel é p/
    análise; o recorte de período já está embutido nos dados buscados)."""
    tabs = []
    resumo = d.get("resumo", {}) or {}
    if resumo:
        tabs.append(("Resumo", pd.DataFrame(
            [{"Métrica": k, "Valor": v} for k, v in resumo.items()])))

    def add(nome, itens):
        if itens:
            tabs.append((nome, pd.DataFrame(itens)))

    if tipo == "admin":
        g = d.get("graficos", {}) or {}
        cli = d.get("clientes", {}) or {}
        agt = d.get("agentes", {}) or {}
        com = d.get("comerciais", {}) or {}
        add("Lucro mensal", g.get("lucro_mensal"))
        add("Acionamentos por dia", g.get("acionamentos_por_dia"))
        add("Acion por comercial", g.get("comerciais_acionamentos"))
        add("Clientes - acionamentos", cli.get("mais_acionamentos"))
        add("Clientes - pagamento", cli.get("mais_pagam"))
        add("Agentes - acionamentos", agt.get("mais_acionamentos"))
        add("Agentes - pagamento", agt.get("mais_bem_pagos"))
        add("Comerciais - lucro", com.get("ranking_por_lucro"))
        add("Clientes por comercial", com.get("ranking_clientes_lucro"))
    elif tipo == "comercial":
        add("Evolucao mensal", d.get("evolucao_mensal"))
        add("Acion por cliente", d.get("acionamentos_por_cliente"))
        add("Acion por agente", d.get("acionamentos_por_agente"))
        add("Clientes - pagamento", d.get("ranking_clientes_pagamento"))
        add("Agentes - pagamento", d.get("ranking_agentes_pagamento"))
    else:  # cliente
        add("Evolucao mensal", d.get("evolucao_mensal"))
        add("Veiculos", d.get("veiculos_mais_acionados"))
        add("KM por veiculo", d.get("km_por_veiculo"))
        add("Servicos", d.get("servicos_mais_solicitados"))
        add("Rotas", d.get("rotas_mais_solicitadas"))
    return tabs


def _excel_bytes(tipo: str, d: dict) -> bytes:
    """.xlsx com uma aba por tabela (Resumo + rankings)."""
    tabs = _tabelas_export(tipo, d)
    if not tabs:
        tabs = [("Resumo", pd.DataFrame([{"info": "sem dados no período"}]))]
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome, df in tabs:
            df.to_excel(writer, index=False, sheet_name=(nome or "Dados")[:31])
    return buf.getvalue()


def _acoes_export():
    return html.Div(
        [BotaoExportarExcel(f"{PREFIX}-export"), BotaoExportarPDF(f"{PREFIX}-pdf")],
        className="d-flex gap-2 align-items-center",
    )


# ============================================
# Telas auxiliares / filtros
# ============================================

def _tela_erro(titulo: str, mensagem: str):
    return dbc.Container(
        dbc.Card(dbc.CardBody([
            html.Div(html.I(className="bi bi-exclamation-triangle"),
                     style={"fontSize": "2.5rem", "color": COR_LARANJA}),
            html.H2(titulo, className="mt-3 mb-2"),
            html.P(mensagem, className="text-muted mb-0"),
        ]), className="text-center p-4 shadow-sm"),
        className="py-5", style={"maxWidth": "620px"},
    )


_PRESETS = [
    {"label": "Tudo", "value": "tudo"},
    {"label": "Últimos 7 dias", "value": "7"},
    {"label": "Últimos 30 dias", "value": "30"},
    {"label": "Este mês", "value": "mes"},
    {"label": "Este ano", "value": "ano"},
    {"label": "Personalizado", "value": "custom"},
]

_TOPN_OPCOES = [
    {"label": "Top 5", "value": "5"},
    {"label": "Top 10", "value": "10"},
    {"label": "Top 15", "value": "15"},
    {"label": "Todos", "value": "todos"},
]


def _periodo_controls(inicio, fim, preset="tudo", topn="10"):
    return dbc.Row([
        dbc.Col([
            dbc.Label("Período rápido", className="fw-semibold mb-1"),
            dbc.Select(id=f"{PREFIX}-periodo-rapido", options=_PRESETS,
                       value=preset, size="sm"),
        ], md="auto", xs=12),
        dbc.Col([
            dbc.Label("Período personalizado", className="fw-semibold mb-1"),
            dcc.DatePickerRange(
                id=f"{PREFIX}-datas",
                start_date=inicio or None,
                end_date=fim or None,
                display_format="DD/MM/YYYY",
                clearable=True,
                with_portal=True,
            ),
        ], md="auto", xs=12),
        dbc.Col(
            dbc.Button([html.I(className="bi bi-funnel me-1"), "Filtrar"],
                       id=f"{PREFIX}-filtrar", color="primary", size="sm"),
            md="auto", xs=12, className="d-flex align-items-end",
        ),
        dbc.Col([
            dbc.Label(
                ["Itens nas rankings ",
                 html.I(className="bi bi-info-circle",
                        title="Quantos itens mostrar nos gráficos de ranking/distribuição")],
                className="fw-semibold mb-1"),
            dbc.Select(id=f"{PREFIX}-topn", options=_TOPN_OPCOES,
                       value=topn, size="sm"),
        ], md="auto", xs=12),
    ], className="g-3 align-items-end")


# ============================================
# Resolução de acesso (dois fluxos)
# ============================================

def _resolver_acesso(url_token, url_tipo):
    """Decide token+tipo a partir de como a página foi aberta. Retorna
    (token, tipo, erro_componente). Em sucesso, erro_componente é None.

    Fluxo 1 — redirect do gsacionamento: a URL traz ?token=&tipo=. O token é
    a própria credencial do usuário; usamos como veio.

    Fluxo 2 — card do Hub OU redirect admin do gsacionamento (sem token na
    URL): mostramos o painel ADMIN com o token de serviço (GS_ADMIN_TOKEN),
    que fica só no servidor. SEM pedir login do Hub — o gsacionamento manda o
    admin direto pra /dashboard/admin/ e a entrada tem que ser imediata (o
    token no .env é a credencial). Rede interna; acesso controlado fora daqui."""
    if url_token:
        tipo = str(url_tipo or "admin").strip().lower()
        if tipo not in gs.TIPOS_VALIDOS:
            return None, None, _tela_erro(
                "Acesso inválido", f"Tipo de acesso desconhecido: '{tipo}'.")
        return url_token, tipo, None

    token = gs.admin_token()
    if not token:
        return None, None, _tela_erro(
            "Configuração pendente",
            "Defina GS_ADMIN_TOKEN no .env do Hub com um token de admin do GS "
            "Acionamento para exibir o painel geral aqui.",
        )
    return token, "admin", None


# ============================================
# Layout
# ============================================

def layout(token=None, tipo=None, id=None, inicio=None, fim=None, **_kwargs):
    acesso_token, tipo, erro = _resolver_acesso(token, tipo)
    if erro is not None:
        return erro

    try:
        # Timeout moderado: a página é navegação deliberada, mas não deve
        # congelar por muito tempo se o gsacionamento estiver fora.
        dados = gs.buscar_dashboard(acesso_token, tipo, inicio, fim, timeout=12)
    except gs.GSAcionamentoError as e:
        return _tela_erro("Não foi possível abrir o painel", e.mensagem)

    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    if dashboard is None:
        return _tela_erro("Operação não encontrada",
                          "A operação GS Acionamento não está cadastrada.")

    kpis = _kpis_tipo(tipo, dados.get("resumo", {}) or {})
    top_n = _topn_val("10")

    # Período rápido inicial reflete os params da URL: com inicio/fim vira
    # "Personalizado"; sem datas é "Tudo".
    preset_inicial = "custom" if (inicio or fim) else "tudo"
    filtros = _periodo_controls(inicio, fim, preset=preset_inicial)

    return html.Div([
        # Guarda só o token DA URL (já exposto no navegador) e o tipo, p/ o
        # callback de período re-resolver o acesso. No fluxo interno (sem token
        # na URL), `url_token` é None e o callback recupera o token de ADMIN no
        # servidor — o token de serviço NUNCA vai pro navegador.
        dcc.Store(id=f"{PREFIX}-ctx", data={"url_token": token, "tipo": tipo}),
        # Últimos dados buscados — o filtro Top N reformata os gráficos a
        # partir daqui SEM rebater na API. São os mesmos dados já desenhados
        # na tela (nenhuma exposição extra; o token NUNCA entra aqui).
        dcc.Store(id=f"{PREFIX}-dados", data={"tipo": tipo, "dados": dados}),
        # Necessário pros callbacks clientside do modo TV (alvos de data-*).
        dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID),
        DashboardTemplate(
            dashboard,
            kpis=html.Div(_render_kpis(kpis), id=f"{PREFIX}-kpis"),
            filtros=filtros,
            actions=_acoes_export(),
            graficos=html.Div(_grade_web(tipo, dados, top_n), id=f"{PREFIX}-graficos"),
            visualizacao=html.Div(_tv_view(tipo, dados, kpis, top_n), id=f"{PREFIX}-tv"),
            id_prefix=PREFIX,
            # Sem aba "Dados": fonte ao vivo já agregada, não há dataset cru.
            mostrar_dados=False,
        ),
    ])


# ============================================
# Filtros — período (Filtrar / período rápido → refetch) + Top N (reformata
# sem refetch). Um callback só, decidindo pela origem (dash.ctx.triggered_id).
# ============================================

def _alerta(msg):
    return dbc.Alert(
        [html.I(className="bi bi-exclamation-triangle-fill me-2"), msg],
        color="warning",
    )


@callback(
    Output(f"{PREFIX}-kpis", "children"),
    Output(f"{PREFIX}-graficos", "children"),
    Output(f"{PREFIX}-tv", "children"),
    Output(f"{PREFIX}-datas", "start_date"),
    Output(f"{PREFIX}-datas", "end_date"),
    Output(f"{PREFIX}-dados", "data"),
    Input(f"{PREFIX}-filtrar", "n_clicks"),
    Input(f"{PREFIX}-periodo-rapido", "value"),
    Input(f"{PREFIX}-topn", "value"),
    State(f"{PREFIX}-datas", "start_date"),
    State(f"{PREFIX}-datas", "end_date"),
    State(f"{PREFIX}-ctx", "data"),
    State(f"{PREFIX}-dados", "data"),
    prevent_initial_call=True,
)
def _aplicar(_n, preset, topn_sel, start, end, ctx, store):
    trig = dash.ctx.triggered_id
    top_n = _topn_val(topn_sel)
    NU = dash.no_update

    # --- Top N: só reformata os gráficos a partir dos dados já buscados ---
    if trig == f"{PREFIX}-topn":
        store = store or {}
        dados, tipo = store.get("dados"), store.get("tipo")
        if not dados or not tipo:
            return NU, NU, NU, NU, NU, NU
        kpis = _kpis_tipo(tipo, dados.get("resumo", {}) or {})
        # KPIs não mudam com Top N (NU); só grade e TV são recompostos.
        return NU, _grade_web(tipo, dados, top_n), _tv_view(tipo, dados, kpis, top_n), NU, NU, NU

    # --- Período rápido "Personalizado": não faz nada (usa picker + Filtrar) ---
    if trig == f"{PREFIX}-periodo-rapido" and preset == "custom":
        return NU, NU, NU, NU, NU, NU

    # --- Refetch (Filtrar ou período rápido com datas) ---
    if trig == f"{PREFIX}-periodo-rapido":
        start, end = _preset_datas(preset)
        nova_start, nova_end = start, end  # reflete no seletor de datas
    else:  # Filtrar: usa as datas atuais do picker (não as reescreve)
        nova_start, nova_end = NU, NU

    ctx = ctx or {}
    acesso_token, tipo, erro = _resolver_acesso(ctx.get("url_token"), ctx.get("tipo"))
    if erro is not None:
        return _alerta("Sessão encerrada ou acesso indisponível. Recarregue a página."), NU, NU, NU, NU, NU
    try:
        dados = gs.buscar_dashboard(acesso_token, tipo, start, end, timeout=12)
    except gs.GSAcionamentoError as e:
        return _alerta(e.mensagem), NU, NU, NU, NU, NU

    kpis = _kpis_tipo(tipo, dados.get("resumo", {}) or {})
    return (
        _render_kpis(kpis),
        _grade_web(tipo, dados, top_n),
        _tv_view(tipo, dados, kpis, top_n),
        nova_start, nova_end,
        {"tipo": tipo, "dados": dados},
    )


# ============================================
# Exportar Excel / PDF (a partir dos últimos dados buscados, no Store)
# ============================================

@callback(
    Output(f"{PREFIX}-export-download", "data"),
    Input(f"{PREFIX}-export-btn", "n_clicks"),
    State(f"{PREFIX}-dados", "data"),
    State(f"{PREFIX}-datas", "start_date"),
    State(f"{PREFIX}-datas", "end_date"),
    prevent_initial_call=True,
)
def _exportar_excel(_n, store, start, end):
    store = store or {}
    dados, tipo = store.get("dados"), store.get("tipo")
    if not dados or not tipo:
        return None
    nome = nome_arquivo("gs_acionamento", _to_date(start), _to_date(end))
    return dcc.send_bytes(_excel_bytes(tipo, dados), filename=nome)


@callback(
    Output(f"{PREFIX}-pdf-download", "data"),
    Input(f"{PREFIX}-pdf-btn", "n_clicks"),
    State(f"{PREFIX}-dados", "data"),
    State(f"{PREFIX}-topn", "value"),
    State(f"{PREFIX}-datas", "start_date"),
    State(f"{PREFIX}-datas", "end_date"),
    running=running_pdf(f"{PREFIX}-pdf"),
    prevent_initial_call=True,
)
def _exportar_pdf(_n, store, topn_sel, start, end):
    store = store or {}
    dados, tipo = store.get("dados"), store.get("tipo")
    if not dados or not tipo:
        return None
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    top_n = _topn_val(topn_sel)
    kpis = _kpis_tipo(tipo, dados.get("resumo", {}) or {})
    # Mesmas figuras da tela (respeita o Top N — o PDF é um retrato do painel).
    figuras = [(titulo, fig) for _gid, titulo, _leg, fig, _wide
               in _specs(tipo, dados, top_n)]
    di, df_ = _to_date(start), _to_date(end)
    periodo = (di, df_) if (di and df_) else None
    filtros = [("Itens nas rankings", "Todos" if top_n is None else f"Top {top_n}")]
    pdf_bytes = gerar_pdf_dashboard(
        dashboard=dashboard,
        df=pd.DataFrame(),
        figuras=figuras,
        kpis=kpis,
        periodo=periodo,
        filtros=filtros,
    )
    return dcc.send_bytes(pdf_bytes, filename="gs_acionamento.pdf")


# ============================================
# Clientside: modo TV / tela cheia / voltar (prefixados por operação)
# Espelham pages/jamef.py — entram na Visualização em tela cheia, ESC volta,
# relógio no topo. A paginação/rotação vive em assets/tv_paginacao.js.
# ============================================

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return window.dash_clientside.no_update;
        var ab = document.querySelector('#gsa-tabs .nav-link');
        if (ab) ab.click();
        return '';
    }
    """,
    Output(f"{PREFIX}-current-id", "data-voltar-state"),
    Input(f"{PREFIX}-tv-voltar-btn", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return window.dash_clientside.no_update;
        if (document.fullscreenElement) {
            if (document.exitFullscreen) document.exitFullscreen().catch(function(){});
        } else {
            var el = document.documentElement;
            if (el.requestFullscreen) el.requestFullscreen().catch(function(){});
        }
        return '';
    }
    """,
    Output(f"{PREFIX}-current-id", "data-fs-state"),
    Input(f"{PREFIX}-fullscreen-btn", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    """
    function(active_tab) {
        var body = document.body;
        if (!body) return window.dash_clientside.no_update;
        if (!window._tv_gsa_installed) {
            window._tv_gsa_installed = true;
            document.addEventListener('keydown', function(e) {
                if (e.key !== 'Escape') return;
                if (!document.body.classList.contains('tv-mode-active')) return;
                var ab = document.querySelector('#gsa-tabs .nav-link');
                if (ab) ab.click();
            });
            document.addEventListener('fullscreenchange', function() {
                [50, 250, 600].forEach(function(d) {
                    setTimeout(function() {
                        window.dispatchEvent(new Event('resize'));
                    }, d);
                });
            });
            function _tick() {
                var el = document.getElementById('gsa-tv-relogio');
                if (!el) return;
                var a = new Date();
                el.textContent = String(a.getHours()).padStart(2, '0') + ':' +
                                 String(a.getMinutes()).padStart(2, '0');
            }
            _tick();
            setInterval(_tick, 30000);
        }
        if (active_tab === 'aba-visualizacao') {
            body.classList.add('tv-mode-active');
            if (!document.fullscreenElement) {
                var el = document.documentElement;
                if (el.requestFullscreen) el.requestFullscreen().catch(function(){});
            }
            [100, 400, 800].forEach(function(d) {
                setTimeout(function() {
                    window.dispatchEvent(new Event('resize'));
                }, d);
            });
        } else {
            body.classList.remove('tv-mode-active');
            if (document.fullscreenElement && document.exitFullscreen) {
                document.exitFullscreen().catch(function(){});
            }
        }
        return active_tab || '';
    }
    """,
    Output(f"{PREFIX}-current-id", "data-tv-state"),
    Input(f"{PREFIX}-tabs", "active_tab"),
)
