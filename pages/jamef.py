"""Operação Jamef — página dedicada (dashboard de código).

Rota ESTÁTICA `/dashboards/jamef` registrada com `order=10`, que tem
precedência sobre a rota dinâmica `/dashboards/<id>` de pages/dashboard.py
(order=100) — mesmo padrão de pages/rastreadores.py e pages/jsl.py.

Por que página de código (e não declarativa): esta operação precisa de
três coisas que o motor declarativo (data/metricas.py) não faz —
(1) drill-down estado→zona (clicar num estado mostra só as zonas dele),
(2) zona NÃO é única por estado ("Centro" existe em 4 estados), então o
gráfico de zonas tem que ser escopado pelo estado, e (3) o filtro de
período opera na coluna `data` (a rota declarativa filtra só por
"Hora de início"). A factory (make_operacao_page) é deliberadamente
evitada — esta operação desenha o próprio padrão e só reaproveita os
COMPONENTES compartilhados (template, botões, KPI card, PDF).

Fonte (data/page_data.py → operacoes.json id "jamef"), colunas:
    id_missao · data · estado · zona · km · horas · horas_extras · km_extras

A string "register_page" precisa aparecer no arquivo para o scanner de
páginas do Dash importá-lo (ver dash/_pages.py); `dash.register_page`
abaixo já satisfaz isso.
"""

import functools

import dash
from dash import Input, Output, State, callback, clientside_callback, dcc, html
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from components.dashboard_template import DashboardTemplate
from components.kpi_card import KPICard
from components.exportar_excel import BotaoExportarExcel
from data.excel_export import to_xlsx_bytes, nome_arquivo
from components.exportar_pdf import BotaoExportarPDF, running_pdf
from components.atualizar_btn import BotaoAtualizar
from data import cache, page_data, metricas
from data.pdf_export import gerar_pdf_dashboard
from data.schema import KPI
from auth import cliente_autenticado, is_admin
# Paginação do modo TV: reusa a infra compartilhada (constante de rotação +
# barra de navegação) que alimenta o JS/CSS globais (assets/tv_paginacao.js).
from pages.base_operacao import _TV_ROTACAO_SEGUNDOS, _tv_nav


dash.register_page(
    __name__,
    path="/dashboards/jamef",
    name="Jamef",
    order=10,
)

PREFIX = "jamef"
DASHBOARD_ID = "jamef"

# "Foco" de estado: sentinela do dropdown / drill-down. Quando ativo, KPIs,
# missões-por-dia e zonas passam a refletir SÓ aquele estado; os gráficos de
# comparação entre estados (missões/km/horas por estado) seguem mostrando
# todos, com o estado focado destacado — assim a barra continua clicável pra
# trocar de estado.
ESTADO_TODOS = "__todos__"

# Paleta = cores da LOGO Jamef: vermelho (símbolo "JJ" / "É JÁ!") + grafite
# (wordmark "jamef"). Sem multicolor: métricas PRINCIPAIS (KM, Horas) em
# vermelho; EXTRAS (KM/Horas extras) em grafite. Os nomes antigos (COR_AZUL
# etc.) viram aliases dentro dessa paleta, pra não mexer nos usos.
COR_JAMEF = "#D02030"
COR_JAMEF_FRACA = "#F4CDD2"
COR_GRAFITE = "#2B2B2B"
COR_GRAFITE_FRACA = "#CED4DA"
COR_AZUL = COR_JAMEF              # KM → vermelho
COR_AZUL_FRACA = COR_JAMEF_FRACA
COR_VERDE = COR_JAMEF            # Horas → vermelho
COR_VERDE_FRACA = COR_JAMEF_FRACA
COR_ROXO = COR_GRAFITE          # KM Extras → grafite
COR_ROXO_FRACA = COR_GRAFITE_FRACA
COR_LARANJA = COR_GRAFITE       # Horas Extras → grafite
COR_LARANJA_FRACA = COR_GRAFITE_FRACA
COR_CINZA = "#ADB5BD"
_FONT = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"

# Abreviações pt-BR dos meses (strftime %b é dependente de locale; mapear
# aqui mantém "jan/fev/mar" independente do SO/locale do servidor).
_MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]

# Dias da semana abreviados, ordem seg→dom (índice = weekday do pandas).
_DIAS_SEMANA_ABREV = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

# Como o gráfico de volume de missões agrupa o eixo do tempo. Padrão "mes":
# com ~1 ano de dados, o diário (365 pontos) fica ilegível; mês = 12 barras.
AGRUPAR_PADRAO = "mes"

# Modo TV: quantos gráficos por tela. 4 = grade 2×2 (md=6, 2 colunas):
# landscape, confortável pra barras/linhas, e telas com tamanho de gráfico
# consistente (sempre 2 linhas). Com 7 gráficos vira 2 telas (4 + 3, a última
# com um par + 1 centralizado). Override via tv_por_pagina no operacoes.json.
TV_POR_PAGINA = 4


# ============================================
# Leitura / formatação
# ============================================

@functools.lru_cache(maxsize=4)
def _dados(sheet: str | None = None) -> "pd.DataFrame | None":
    """Cache em processo da leitura desta operação. Dados são estáticos
    entre reinícios (app roda com use_reloader=False; trocar a planilha
    exige reiniciar), então cachear deixa os filtros instantâneos sem reler
    o Excel. NUNCA muta a fonte — os filtros sempre fatiam uma cópia."""
    return page_data.carregar_dados(DASHBOARD_ID, sheet=sheet)


def _num(serie: pd.Series) -> pd.Series:
    return pd.to_numeric(serie, errors="coerce")


def _data(df: pd.DataFrame) -> pd.Series:
    """Coluna `data` como datetime (dayfirst — datas pt-BR dd/mm/yyyy)."""
    return pd.to_datetime(df["data"], errors="coerce", dayfirst=True)


def _fmt_int(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt(v, sufixo: str = "") -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{_fmt_int(v)}{sufixo}"


# ============================================
# KPIs
# ============================================

def _kpis(df: pd.DataFrame) -> list[KPI]:
    # Sparkline + variação por KPI (tendência ao longo da coluna de data "data").
    def t(tipo, col=None):
        return metricas.tendencia_kpi(df, "data", tipo, col)
    sp_m, var_m = t("contagem")
    sp_km, var_km = t("soma", "km")
    sp_h, var_h = t("soma", "horas")
    sp_he, var_he = t("soma", "horas_extras")
    sp_ke, var_ke = t("soma", "km_extras")
    return [
        KPI(label="Total de Missões", valor=_fmt_int(len(df)),
            icone="bi-flag", cor=COR_JAMEF, sparkline=sp_m, variacao=var_m),
        KPI(label="Total de KM", valor=_fmt(_num(df["km"]).sum(), " km"),
            icone="bi-speedometer2", cor=COR_AZUL, sparkline=sp_km, variacao=var_km),
        KPI(label="Total de Horas", valor=_fmt(_num(df["horas"]).sum(), " h"),
            icone="bi-clock-history", cor=COR_VERDE, sparkline=sp_h, variacao=var_h),
        KPI(label="Horas Extras", valor=_fmt(_num(df["horas_extras"]).sum(), " h"),
            icone="bi-hourglass-split", cor=COR_LARANJA, sparkline=sp_he, variacao=var_he),
        KPI(label="KM Extras", valor=_fmt(_num(df["km_extras"]).sum(), " km"),
            icone="bi-plus-circle", cor=COR_ROXO, sparkline=sp_ke, variacao=var_ke),
    ]


def _render_kpis(kpis: list[KPI], *, tv: bool = False):
    classe = (
        "g-2 dashboard-tv-kpis flex-nowrap" if tv
        else "g-3 flex-nowrap op-kpis-web"
    )
    return dbc.Row([dbc.Col(KPICard(k)) for k in kpis], className=classe)


# ============================================
# Gráficos (go.Figure)
# ============================================

def _layout(fig: go.Figure, altura: int, *, horizontal: bool = False) -> go.Figure:
    # NÃO fixa layout.height: a altura vem SEMPRE do container (style do
    # dcc.Graph na web, CSS calc no modo TV) via autosize+responsive. Fixar
    # height fazia o Plotly.react (atualização ao focar) redesenhar o SVG na
    # altura fixa e TRANSBORDAR o card no modo TV ("o gráfico cresce e não
    # volta"). O PDF não usa isto — _figure_to_image força width/height no
    # to_image. `altura` fica só por compat. de assinatura dos chamadores.
    fig.update_layout(
        autosize=True,
        margin=dict(l=48, r=24, t=16, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        # Tooltip com a cara da marca (fundo branco + borda no vermelho Jamef).
        hoverlabel=dict(
            bgcolor="white",
            bordercolor=COR_JAMEF,
            font=dict(family=_FONT, size=12, color="#212529"),
        ),
        showlegend=False,
    )
    # Barras arredondadas (só cornerradius, mantém a cor) — mesmo polimento das
    # operações da factory.
    fig.update_traces(marker_cornerradius=5, selector=dict(type="bar"))
    if horizontal:
        fig.update_yaxes(showgrid=False, automargin=True)
        fig.update_xaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    else:
        fig.update_xaxes(showgrid=False, showline=True, linecolor=_AXIS,
                         ticks="outside", tickcolor=_AXIS)
        fig.update_yaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    return fig


def _graph(fig: go.Figure, gid: str, altura: int = 340, *, scroll: bool = False) -> dcc.Graph:
    cfg = {
        "displaylogo": False,
        "displayModeBar": "hover",
        "modeBarButtonsToRemove": [
            "zoom2d", "pan2d", "select2d", "lasso2d",
            "zoomIn2d", "zoomOut2d", "autoScale2d", "resetScale2d",
        ],
        "responsive": True,
    }
    if scroll:  # mapa: zoom com a roda do mouse
        cfg["scrollZoom"] = True
    return dcc.Graph(
        id=gid,
        figure=fig,
        style={"height": f"{altura}px"},
        config=cfg,
    )


def _fig_vazia(msg: str = "Sem dados para os filtros selecionados.") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False,
                       font=dict(family=_FONT, size=13, color=COR_CINZA))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _layout(fig, 340)


def _cores(labels, focado, base, fraca):
    """Cor por barra: tudo `base` quando nada focado; quando há foco, só a
    barra do estado focado fica `base` e o resto esmaece (`fraca`)."""
    if not focado or focado == ESTADO_TODOS:
        return base
    return [base if str(l) == str(focado) else fraca for l in labels]


def _barras_v(x, y, cores, altura=340) -> go.Figure:
    fig = go.Figure(go.Bar(
        x=list(x), y=list(y), marker_color=cores,
        text=[_fmt_int(v) for v in y], textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    return _layout(fig, altura)


def _barras_h(labels, valores, cor, altura=380) -> go.Figure:
    # Maior no topo (barh: ordem invertida).
    fig = go.Figure(go.Bar(
        y=list(labels)[::-1], x=list(valores)[::-1], orientation="h",
        marker_color=cor,
        text=[_fmt_int(v) for v in list(valores)[::-1]], textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    return _layout(fig, altura, horizontal=True)


def _fig_missoes_tempo(foco: pd.DataFrame, agrupar: str) -> go.Figure:
    """Volume de missões ao longo do tempo (gráfico de LINHA), agrupado por
    dia/semana/mês. Marcadores aparecem quando há poucos pontos (semana/mês);
    no diário (até 365 pontos) ficariam poluídos, então só a linha. Default
    'mes' evita 365 pontos no ano."""
    dt = _data(foco).dropna()
    if dt.empty:
        return _fig_vazia()

    if agrupar == "dia":
        s = dt.dt.date.value_counts().sort_index()
        x = [d.strftime("%d/%m") for d in s.index]
    elif agrupar == "semana":
        s = dt.dt.to_period("W").value_counts().sort_index()
        x = [p.start_time.strftime("%d/%m") for p in s.index]
    else:  # mês
        s = dt.dt.to_period("M").value_counts().sort_index()
        x = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in s.index]

    y = list(s.values)
    # Marcadores só quando dá pra distingui-los (poucos baldes).
    modo = "lines+markers" if len(x) <= 60 else "lines"
    fig = go.Figure(go.Scatter(
        x=x, y=y, mode=modo,
        line=dict(color=COR_JAMEF, width=2.5),
        marker=dict(size=7, color=COR_JAMEF),
        fill="tozeroy", fillcolor="rgba(208,32,48,0.10)",
        hovertemplate="%{x}<br>%{y} missões<extra></extra>",
    ))
    return _layout(fig, 340)


def _fig_missoes_estado(base: pd.DataFrame, estado_focado) -> go.Figure:
    if base.empty:
        return _fig_vazia()
    cont = base["estado"].value_counts()
    estados = list(cont.index)
    fig = _barras_v(estados, list(cont.values),
                    _cores(estados, estado_focado, COR_JAMEF, COR_JAMEF_FRACA))
    fig.update_traces(
        hovertemplate="%{x}<br>%{y} missões<br><i>clique para focar</i><extra></extra>"
    )
    return fig


def _fig_missoes_zona(base: pd.DataFrame, foco: pd.DataFrame, estado_focado) -> go.Figure:
    # Com estado focado: zonas DAQUELE estado (rótulo limpo). Sem foco: zona
    # não é única ("Centro" em 4 estados), então desambígua com o estado e
    # corta no top 15 pra não virar uma parede de barras.
    if estado_focado and estado_focado != ESTADO_TODOS:
        if foco.empty:
            return _fig_vazia()
        cont = foco["zona"].value_counts()
        return _barras_h(list(cont.index), list(cont.values), COR_JAMEF)
    if base.empty:
        return _fig_vazia()
    g = (
        base.groupby(["zona", "estado"]).size()
        .sort_values(ascending=False).head(15)
    )
    labels = [f"{zona} — {estado}" for zona, estado in g.index]
    return _barras_h(labels, list(g.values), COR_JAMEF)


def _fig_missoes_dia_semana(foco: pd.DataFrame) -> go.Figure:
    """Quantidade de missões por dia da semana (seg→dom). Segue o foco de
    estado, como as demais visões de missões."""
    dt = _data(foco).dropna()
    if dt.empty:
        return _fig_vazia()
    cont = dt.dt.weekday.value_counts().reindex(range(7), fill_value=0).sort_index()
    return _barras_v(_DIAS_SEMANA_ABREV, list(cont.values), COR_JAMEF)


# Coordenadas (capital de cada estado — onde ficam as zonas da operação).
# A planilha não traz lat/lon, então o mapa é por ESTADO, com bolha na
# capital. Id do gráfico de mapa (recebe largura cheia na web e tela própria
# na TV, e fica de fora do PDF — Scattermap não exporta p/ PNG estático).
_ESTADO_COORDS = {
    "Bahia": (-12.9714, -38.5014),          # Salvador
    "Minas Gerais": (-19.9167, -43.9345),   # Belo Horizonte
    "Paraná": (-25.4284, -49.2733),         # Curitiba
    "Rio de Janeiro": (-22.9068, -43.1729), # Rio de Janeiro
    "São Paulo": (-23.5505, -46.6333),      # São Paulo
}
MAPA_GID = "g9"


def _fig_mapa_vazia() -> go.Figure:
    fig = go.Figure(go.Scattermap(lat=[], lon=[]))
    fig.update_layout(
        map=dict(style="open-street-map", center=dict(lat=-18, lon=-45), zoom=3.1),
        margin=dict(l=0, r=0, t=0, b=0), autosize=True, showlegend=False,
    )
    return fig


def _fig_mapa_estados(base: pd.DataFrame, estado_focado) -> go.Figure:
    """Bolhas de missões por estado (na capital). Tamanho ∝ nº de missões;
    com um estado focado, ele fica destacado e os demais esmaecem. SEM
    layout.height (a altura vem do container — ver _layout/gotcha do TV)."""
    if base is None or base.empty:
        return _fig_mapa_vazia()
    cont = base["estado"].value_counts()
    linhas = [(e, _ESTADO_COORDS[e][0], _ESTADO_COORDS[e][1], int(n))
              for e, n in cont.items() if e in _ESTADO_COORDS]
    if not linhas:
        return _fig_mapa_vazia()
    estados = [r[0] for r in linhas]
    lats = [r[1] for r in linhas]
    lons = [r[2] for r in linhas]
    ns = [r[3] for r in linhas]
    nmax = max(ns) or 1
    # Raiz quadrada → área proporcional ao volume, sem o maior dominar.
    sizes = [16 + 40 * ((n / nmax) ** 0.5) for n in ns]
    if estado_focado and estado_focado != ESTADO_TODOS:
        cores = [COR_JAMEF if e == estado_focado else COR_JAMEF_FRACA for e in estados]
    else:
        cores = COR_JAMEF
    fig = go.Figure(go.Scattermap(
        lat=lats, lon=lons, mode="markers+text",
        marker=dict(size=sizes, color=cores, opacity=0.85),
        # Rótulo acima da bolha: nome do estado + nº de missões.
        text=[f"{e}<br>{_fmt_int(n)}" for e, n in zip(estados, ns)],
        textposition="top center",
        textfont=dict(family=_FONT, size=13, color="#212529"),
        customdata=list(zip(estados, ns)),
        hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]} missões<extra></extra>",
    ))
    fig.update_layout(
        map=dict(style="open-street-map", center=dict(lat=-19, lon=-45), zoom=3.2),
        margin=dict(l=0, r=0, t=0, b=0),
        autosize=True, showlegend=False,
        font=dict(family=_FONT, size=12, color="#212529"),
        uirevision="jamef-mapa",  # mantém pan/zoom do usuário entre updates
    )
    return fig


def _fig_soma_estado(base: pd.DataFrame, coluna: str, estado_focado,
                     base_cor, fraca_cor) -> go.Figure:
    if base.empty:
        return _fig_vazia()
    g = (
        base.assign(_v=_num(base[coluna]))
        .groupby("estado")["_v"].sum()
        .sort_values(ascending=False)
    )
    estados = list(g.index)
    fig = _barras_v(estados, list(g.values),
                    _cores(estados, estado_focado, base_cor, fraca_cor))
    return fig


# Catálogo central dos gráficos: id, título, legenda e a função que monta a
# figura a partir de (base, foco, estado). Usado pelo layout, pelo callback
# de filtro, pela Visualização (TV) e pelo PDF — fonte única de verdade.
_GRAFICOS = [
    ("g1", "Missões no período",
     "Volume de missões agrupado por dia, semana ou mês (use 'Agrupar por' nos filtros).",
     lambda base, foco, est, agr: _fig_missoes_tempo(foco, agr)),
    ("g2", "Missões por estado",
     "Total de missões por estado. Clique numa barra para focar nas zonas daquele estado.",
     lambda base, foco, est, agr: _fig_missoes_estado(base, est)),
    ("g3", "Missões por zona",
     "Zonas com mais missões. Ao focar um estado, mostra só as zonas dele.",
     lambda base, foco, est, agr: _fig_missoes_zona(base, foco, est)),
    ("g8", "Missões por dia da semana",
     "Quantidade de missões por dia da semana (segunda a domingo).",
     lambda base, foco, est, agr: _fig_missoes_dia_semana(foco)),
    ("g4", "KM por estado",
     "Soma da quilometragem das missões por estado.",
     lambda base, foco, est, agr: _fig_soma_estado(base, "km", est, COR_AZUL, COR_AZUL_FRACA)),
    ("g5", "Horas por estado",
     "Soma das horas das missões por estado.",
     lambda base, foco, est, agr: _fig_soma_estado(base, "horas", est, COR_VERDE, COR_VERDE_FRACA)),
    ("g6", "KM Extras por estado",
     "Soma da quilometragem extra das missões por estado.",
     lambda base, foco, est, agr: _fig_soma_estado(base, "km_extras", est, COR_ROXO, COR_ROXO_FRACA)),
    ("g7", "Horas Extras por estado",
     "Soma das horas extras das missões por estado.",
     lambda base, foco, est, agr: _fig_soma_estado(base, "horas_extras", est, COR_LARANJA, COR_LARANJA_FRACA)),
    (MAPA_GID, "Mapa de missões por estado",
     "Volume de missões por estado (bolha na capital). Tamanho ∝ nº de missões; o estado focado fica destacado.",
     lambda base, foco, est, agr: _fig_mapa_estados(base, est)),
]


# Ordem dos gráficos (= ordem do catálogo). Usada pra montar os Outputs de
# `figure` do callback de filtro, que atualiza cada gráfico NO LUGAR (sem
# reconstruir o DOM — ver _aplicar).
_GIDS = [g[0] for g in _GRAFICOS]


def _figuras(base: pd.DataFrame, foco: pd.DataFrame, estado, agrupar=AGRUPAR_PADRAO):
    """(id, titulo, legenda, figura) de todos os gráficos do painel."""
    return [(gid, tit, leg, fn(base, foco, estado, agrupar))
            for gid, tit, leg, fn in _GRAFICOS]


def _figuras_por_id(base, foco, estado, agrupar):
    """dict {gid: figura} na ordem de _GIDS — pros Outputs do _aplicar."""
    figmap = {gid: fig for gid, _t, _l, fig in _figuras(base, foco, estado, agrupar)}
    return [figmap[g] for g in _GIDS]


def _card(titulo: str, legenda: str, graph, *, lg: int = 6) -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.H5(titulo, className="grafico-titulo"),
                html.P(legenda, className="grafico-legenda"),
                graph,
            ]),
            className="mb-3 grafico-card",
        ),
        lg=lg, xs=12,
    )


def _view_dashboards(base, foco, estado, agrupar=AGRUPAR_PADRAO, selecionados=None):
    """Aba Dashboards. `selecionados` (ids do seletor 'Gráficos exibidos'):
    vazio = todos; com seleção = só os escolhidos VISÍVEIS. Os demais ficam no
    DOM, ESCONDIDOS — o `_aplicar` atualiza a figura de TODOS os gids no lugar,
    então eles precisam existir (senão o Output quebraria)."""
    defs = _figuras(base, foco, estado, agrupar)
    ocultos = []
    if selecionados:
        visiveis = [d for d in defs if d[0] in selecionados]
        if visiveis:
            ocultos = [d for d in defs if d[0] not in selecionados]
            defs = visiveis
    # g3 (zonas, barras horizontais) e o mapa ganham largura total — ficam
    # mais legíveis. Os demais em 2 colunas (lg=6).
    cards = []
    for gid, titulo, legenda, fig in defs:
        eh_mapa = gid == MAPA_GID
        lg = 12 if gid in ("g3", MAPA_GID) else 6
        graph = _graph(
            fig, f"{PREFIX}-{gid}",
            altura=420 if eh_mapa else 340, scroll=eh_mapa,
        )
        cards.append(_card(titulo, legenda, graph, lg=lg))
    corpo = [dbc.Row(cards, className="g-3")]
    if ocultos:
        corpo.append(
            html.Div(
                [_graph(fig, f"{PREFIX}-{gid}", altura=300, scroll=(gid == MAPA_GID))
                 for gid, _t, _l, fig in ocultos],
                style={"display": "none"},
            )
        )
    return html.Div(corpo)


def _tv_card(titulo, fig, gid, *, md: int = 4):
    eh_mapa = gid == MAPA_GID
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.H5(titulo, className="grafico-titulo dashboard-tv-grafico-titulo"),
                _graph(fig, f"{PREFIX}-{gid}-tv", altura=300, scroll=eh_mapa),
            ]),
            className="grafico-card dashboard-tv-grafico-card h-100",
        ),
        md=md,
    )


def _catalogo_tv():
    """(label, id) de todos os gráficos selecionáveis na Visualização."""
    return [(tit, gid) for gid, tit, _leg, _fn in _GRAFICOS]


def _tv_view(base, foco, estado, kpis, agrupar=AGRUPAR_PADRAO, selecionados=None):
    """Visualização (modo TV, 1920x1080): KPIs fixos no topo + os gráficos
    numa grade 2×2 (md=6, 2 colunas). Acima de TV_POR_PAGINA gráficos, quebra
    em telas navegáveis/rotativas (assets/tv_paginacao.js): cada .tv-page é
    uma fatia; o JS alterna e gira sozinho lendo data-tv-rotate-secs.
    --tv-grade-rows (teto de cards/2) dimensiona a altura de cada gráfico
    pela viewport — 2 linhas por tela = landscape confortável. `justify=center`
    centraliza a última linha quando ímpar (1 card sozinho), sem buraco.

    `selecionados` (ids do seletor 'Gráficos exibidos · Visualização'): vazio =
    todos; com seleção = só os escolhidos VISÍVEIS. Os não-escolhidos continuam
    no DOM, ESCONDIDOS — o `_aplicar` atualiza a figura de TODOS os gids no
    lugar, então eles precisam existir (senão o Output quebraria)."""
    defs = _figuras(base, foco, estado, agrupar)

    ocultos = []
    if selecionados:
        visiveis = [d for d in defs if d[0] in selecionados]
        if visiveis:
            ocultos = [d for d in defs if d[0] not in selecionados]
            defs = visiveis

    _dash = page_data.dashboard_por_id(DASHBOARD_ID)
    rotacao = getattr(_dash, "tv_rotacao_segundos", None) or _TV_ROTACAO_SEGUNDOS
    por_pagina = getattr(_dash, "tv_por_pagina", None) or TV_POR_PAGINA

    # KPIs da TV num container de id estável — o _aplicar atualiza só os
    # children dele (não reconstrói a TV inteira).
    kpis_row = html.Div(_render_kpis(kpis, tv=True), id=f"{PREFIX}-tv-kpis")

    def _tela(fatia, ativa):
        n_linhas = max(1, -(-len(fatia) // 2))  # teto(cards / 2 colunas md=6)
        # O mapa ocupa a largura toda (md=12) — com TV_POR_PAGINA=4 e 9
        # gráficos, ele cai sozinho na última tela, virando um mapa cheio.
        cards = [_tv_card(t, fig, gid, md=(12 if gid == MAPA_GID else 6))
                 for gid, t, _l, fig in fatia]
        return html.Div(
            # justify=center: numa linha completa (2 cards) é no-op; numa linha
            # ímpar (último card sozinho) centraliza esse card.
            dbc.Row(cards, className="g-2 dashboard-tv-row mt-1", justify="center"),
            className="tv-page tv-page-grade" + (" tv-page-active" if ativa else ""),
            style={"--tv-grade-rows": str(n_linhas)},
        )

    if len(defs) <= por_pagina:
        # Cabe numa tela: grade única, sem navegação.
        miolo = html.Div([_tela(defs, ativa=True)], className="dashboard-tv-pages")
        corpo = [kpis_row, miolo]
    else:
        # Várias telas: uma .tv-page por fatia, só a primeira ativa.
        paginas = [
            _tela(defs[i:i + por_pagina], ativa=(i == 0))
            for i in range(0, len(defs), por_pagina)
        ]
        miolo = html.Div(
            paginas,
            className="dashboard-tv-pages",
            **{"data-tv-rotate-secs": str(rotacao)},
        )
        corpo = [kpis_row, miolo, _tv_nav(len(paginas))]

    # Não-selecionados: escondidos, só pra manter os ids `{gid}-tv` vivos pro
    # _aplicar (atualização de figura no lugar).
    if ocultos:
        corpo.append(
            html.Div(
                [_graph(fig, f"{PREFIX}-{gid}-tv", altura=300,
                        scroll=(gid == MAPA_GID))
                 for gid, _t, _l, fig in ocultos],
                style={"display": "none"},
            )
        )

    return html.Div(corpo, className="dashboard-tv-mode")


# ============================================
# Filtros — específicos da operação Jamef
# (toda a lógica vive aqui: NÃO afeta as outras operações)
# ============================================

def _periodo_data(df: pd.DataFrame):
    dt = _data(df).dropna()
    if dt.empty:
        return None, None
    return dt.min().date(), dt.max().date()


def _estados(df: pd.DataFrame) -> list[str]:
    return sorted(df["estado"].dropna().astype(str).unique())


def _filtros_controls(df: pd.DataFrame, opcoes_tv=None):
    dmin, dmax = _periodo_data(df)
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Período", className="fw-semibold mb-1"),
                            dcc.DatePickerRange(
                                id=f"{PREFIX}-f-datas",
                                min_date_allowed=dmin,
                                max_date_allowed=dmax,
                                start_date=dmin,
                                end_date=dmax,
                                display_format="DD/MM/YYYY",
                                clearable=True,
                                with_portal=True,
                            ),
                        ],
                        md=3, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Dias da semana", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-dias",
                                options=[
                                    {"label": dia, "value": i}
                                    for i, dia in page_data.DIAS_SEMANA_PT.items()
                                ],
                                value=[],
                                multi=True,
                                placeholder="Todos os dias",
                            ),
                        ],
                        md=3, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Estado", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-estado",
                                options=(
                                    [{"label": "Todos os estados", "value": ESTADO_TODOS}]
                                    + [{"label": e, "value": e} for e in _estados(df)]
                                ),
                                value=ESTADO_TODOS,
                                clearable=False,
                            ),
                        ],
                        md=3, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label(
                                ["Agrupar por ",
                                 html.I(className="bi bi-info-circle",
                                        title="Afeta o gráfico 'Missões no período'")],
                                className="fw-semibold mb-1",
                            ),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-agrupar",
                                options=[
                                    {"label": "Dia", "value": "dia"},
                                    {"label": "Semana", "value": "semana"},
                                    {"label": "Mês", "value": "mes"},
                                ],
                                value=AGRUPAR_PADRAO,
                                clearable=False,
                            ),
                        ],
                        md=3, xs=12,
                    ),
                    # Seletor "Gráficos exibidos" (aba Dashboards): vazio = todos;
                    # com seleção = só os escolhidos.
                    dbc.Col(
                        [
                            dbc.Label(
                                "Gráficos exibidos", className="fw-semibold mb-1",
                            ),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-graf",
                                options=opcoes_tv or [],
                                value=[],
                                multi=True,
                                placeholder="Todos (padrão)",
                            ),
                        ],
                        md=4, xs=12,
                    ),
                    # Seletor "Gráficos exibidos · Visualização": vazio = TV com
                    # todos; com seleção = só os escolhidos.
                    dbc.Col(
                        [
                            dbc.Label(
                                "Gráficos exibidos · Visualização",
                                className="fw-semibold mb-1",
                            ),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-graf-tv",
                                options=opcoes_tv or [],
                                value=[],
                                multi=True,
                                placeholder="Todos (padrão)",
                            ),
                        ],
                        md=4, xs=12,
                    ),
                ],
                className="g-3 align-items-end",
            ),
            dbc.Button(
                [html.I(className="bi bi-x-circle me-1"), "Limpar filtros"],
                id=f"{PREFIX}-f-limpar",
                color="link",
                size="sm",
                className="mt-2 px-0",
            ),
        ]
    )


def _filtrar(df, start, end, dias, estado, *, com_estado=True):
    """Fatia o DataFrame. `com_estado=False` ignora o foco de estado — usado
    pra base dos gráficos de comparação entre estados (que mostram todos).
    Retorna sempre uma cópia/fatia nova; a fonte nunca é mutada."""
    out = df
    dt = _data(out)
    if start or end:
        dia = dt.dt.date
        mask = dt.notna()
        if start:
            mask &= dia >= pd.to_datetime(start).date()
        if end:
            mask &= dia <= pd.to_datetime(end).date()
        out = out[mask]
        dt = dt[mask]
    if dias:
        out = out[dt.dt.weekday.isin([int(d) for d in dias])]
    if com_estado and estado and estado != ESTADO_TODOS:
        out = out[out["estado"].astype(str) == str(estado)]
    return out


def _periodo_info(base: pd.DataFrame, foco: pd.DataFrame, estado):
    if base is None or len(base) == 0:
        return [
            html.I(className="bi bi-calendar3 me-2"),
            "Nenhuma missão para os filtros selecionados.",
        ]
    dmin, dmax = _periodo_data(base)
    intervalo = f"{dmin:%d/%m/%Y} a {dmax:%d/%m/%Y}" if dmin else "sem datas válidas"
    foco_txt = (
        f"  ·  Estado em foco: {estado}"
        if estado and estado != ESTADO_TODOS else "  ·  Todos os estados"
    )
    return [
        html.I(className="bi bi-calendar3 me-2"),
        f"Período: {intervalo}",
        html.Span(
            f"{foco_txt}  ·  {_fmt_int(len(foco))} missões",
            className="ms-2 text-muted",
        ),
    ]


# ============================================
# Tabela (aba Dados — só admin)
# ============================================

def _tabela(df: pd.DataFrame):
    from components.table import Table
    return Table(df.head(50), page_size=10, id=f"{PREFIX}-tabela")


# ============================================
# Gate de acesso (espelha base_operacao para esta operação)
# ============================================

def _acesso_indisponivel():
    return dbc.Container(
        [
            html.H1("Acesso indisponível", className="mb-3"),
            html.P(
                "Este dashboard não está disponível no momento. "
                "Procure quem é responsável pela operação pra reabilitar o link.",
                className="text-muted",
            ),
        ],
        className="py-5",
    )


# ============================================
# Clientside: modo TV / tela cheia / voltar (prefixados por operação)
# ============================================

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return window.dash_clientside.no_update;
        var ab = document.querySelector('#jamef-tabs .nav-link');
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
        if (!window._tv_jamef_installed) {
            window._tv_jamef_installed = true;
            document.addEventListener('keydown', function(e) {
                if (e.key !== 'Escape') return;
                if (!document.body.classList.contains('tv-mode-active')) return;
                var ab = document.querySelector('#jamef-tabs .nav-link');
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
                var el = document.getElementById('jamef-tv-relogio');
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


# ============================================
# Layout
# ============================================

def layout(**_kwargs):
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    if dashboard is None:
        return dbc.Container(
            html.H1("Operação Jamef não encontrada"), className="py-5"
        )

    cliente_ok = cliente_autenticado(DASHBOARD_ID)
    if not is_admin() and not cliente_ok:
        return _acesso_indisponivel()

    df, erro = page_data.carregar_dados_com_erro(DASHBOARD_ID)
    if df is None:
        return html.Div(
            [
                dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID),
                DashboardTemplate(
                    dashboard,
                    kpis=dbc.Alert(
                        [
                            html.I(className="bi bi-exclamation-triangle-fill me-2"),
                            "Falha ao carregar os dados desta operação. ",
                            html.Span(erro or ""),
                        ],
                        color="warning",
                    ),
                    id_prefix=PREFIX,
                    mostrar_dados=is_admin(),
                ),
            ]
        )

    estado = ESTADO_TODOS
    base = df
    foco = df
    kpis = _kpis(foco)

    opcoes_tv = [{"label": l, "value": v} for l, v in _catalogo_tv()]
    filtros = html.Div(
        [
            _filtros_controls(df, opcoes_tv),
            html.Div(
                _periodo_info(base, foco, estado),
                id=f"{PREFIX}-periodo-info",
                className="periodo-resumo mt-3",
            ),
        ]
    )

    actions = html.Div(
        [
            BotaoAtualizar(f"{PREFIX}-refresh", label="Atualizar agora"),
            BotaoExportarExcel(f"{PREFIX}-export"),
            BotaoExportarPDF(f"{PREFIX}-pdf"),
        ],
        className="d-flex gap-2 align-items-center",
    )

    return html.Div(
        [
            dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID),
            DashboardTemplate(
                dashboard,
                kpis=html.Div(_render_kpis(kpis), id=f"{PREFIX}-kpis"),
                filtros=filtros,
                graficos=html.Div(
                    _view_dashboards(base, foco, estado),
                    id=f"{PREFIX}-graficos",
                ),
                tabela=html.Div(_tabela(df), id=f"{PREFIX}-tabela-wrap"),
                visualizacao=html.Div(
                    _tv_view(base, foco, estado, kpis),
                    id=f"{PREFIX}-tv",
                ),
                actions=actions,
                id_prefix=PREFIX,
                mostrar_dados=is_admin(),
            ),
        ]
    )


# ============================================
# Callbacks de filtro (registrados só por esta página)
# ============================================

# Drill-down: clicar numa barra do gráfico "Missões por estado" foca aquele
# estado (alimenta o dropdown, que dispara o recompute). Clicar de novo no
# mesmo estado limpa o foco. O dropdown e o clique ficam sincronizados.
#
# Escuta as DUAS versões do gráfico: a da aba Dashboards (`g2`) e a do modo
# Visualização (`g2-tv`) — assim dá pra focar também direto na TV.
# ctx.triggered_id diz qual disparou; lemos só o clickData daquele.
#
# IMPORTANTE: o `_aplicar` re-renderiza o container da TV (e dos gráficos),
# então g2/g2-tv são DESTRUÍDOS e RECRIADOS a cada foco. Se a recriação
# trouxesse um clickData antigo, dispararia o drill de novo com valor velho —
# o foco "pingaria" entre estados (tela piscando/quebrando). Por isso este
# callback ZERA o clickData dos dois gráficos (Outputs ...clickData=None):
# depois do foco não sobra valor pra re-disparar, e o guard `if not click`
# ignora o disparo da recriação.
@callback(
    Output(f"{PREFIX}-f-estado", "value", allow_duplicate=True),
    Output(f"{PREFIX}-g2", "clickData", allow_duplicate=True),
    Output(f"{PREFIX}-g2-tv", "clickData", allow_duplicate=True),
    Input(f"{PREFIX}-g2", "clickData"),
    Input(f"{PREFIX}-g2-tv", "clickData"),
    State(f"{PREFIX}-f-estado", "value"),
    prevent_initial_call=True,
)
def _drill_estado(click_web, click_tv, atual):
    click = click_tv if dash.ctx.triggered_id == f"{PREFIX}-g2-tv" else click_web
    if not click:
        return dash.no_update, dash.no_update, dash.no_update
    try:
        est = click["points"][0]["x"]
    except (KeyError, IndexError, TypeError):
        return dash.no_update, dash.no_update, dash.no_update
    novo = ESTADO_TODOS if est == atual else est
    # Zera o clickData dos dois (o que disparou e o irmão) pra a recriação
    # pós-render não reaplicar um clique velho.
    return novo, None, None


# Atualiza o painel ao mexer nos filtros / focar um estado. ATUALIZA NO LUGAR:
# em vez de reconstruir os containers de gráficos/TV (o que destruía e recriava
# cada dcc.Graph e fazia o Plotly redimensionar/crescer no modo TV), troca só
# a prop `figure` de cada gráfico e os `children` dos KPIs. O DOM (cards, telas,
# navegação, alturas) fica intacto — sem resize, sem crescimento, e o gráfico
# clicável (g2/g2-tv) não é recriado. A estrutura é montada uma vez no layout;
# o nº de gráficos/telas nunca muda ao filtrar, então nada precisa ser remontado.
@callback(
    [Output(f"{PREFIX}-kpis", "children"),
     Output(f"{PREFIX}-tv-kpis", "children"),
     Output(f"{PREFIX}-periodo-info", "children")]
    + [Output(f"{PREFIX}-{gid}", "figure") for gid in _GIDS]
    + [Output(f"{PREFIX}-{gid}-tv", "figure") for gid in _GIDS],
    Input(f"{PREFIX}-f-datas", "start_date"),
    Input(f"{PREFIX}-f-datas", "end_date"),
    Input(f"{PREFIX}-f-dias", "value"),
    Input(f"{PREFIX}-f-estado", "value"),
    Input(f"{PREFIX}-f-agrupar", "value"),
    prevent_initial_call=True,
)
def _aplicar(start, end, dias, estado, agrupar):
    df = _dados()
    n_out = 3 + 2 * len(_GIDS)
    if df is None:
        return [dash.no_update] * n_out
    # base = tempo (sem estado) → gráficos de comparação entre estados.
    # foco = base + estado → KPIs, missões no período e zonas.
    base = _filtrar(df, start, end, dias, estado, com_estado=False)
    foco = base if (not estado or estado == ESTADO_TODOS) else \
        base[base["estado"].astype(str) == str(estado)]
    kpis = _kpis(foco)
    figs = _figuras_por_id(base, foco, estado, agrupar)
    # Mesmas figuras alimentam o gráfico da aba Dashboards e o da TV (a prop
    # `figure` é serializada por Output, então reusar o objeto é seguro).
    return [
        _render_kpis(kpis),
        _render_kpis(kpis, tv=True),
        _periodo_info(base, foco, estado),
    ] + figs + figs


# Seletor "Gráficos exibidos · Visualização": muda QUAIS gráficos a TV mostra,
# então RECONSTRÓI o container da TV (diferente do _aplicar, que só troca
# figuras no lugar). Lê o estado atual dos filtros (States) pra recompor com os
# dados certos. Mudança rara (clique no seletor), sem impacto no drill-down.
@callback(
    Output(f"{PREFIX}-tv", "children", allow_duplicate=True),
    Input(f"{PREFIX}-f-graf-tv", "value"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-dias", "value"),
    State(f"{PREFIX}-f-estado", "value"),
    State(f"{PREFIX}-f-agrupar", "value"),
    prevent_initial_call=True,
)
def _tv_seletor(sel, start, end, dias, estado, agrupar):
    df = _dados()
    if df is None:
        return dash.no_update
    base = _filtrar(df, start, end, dias, estado, com_estado=False)
    foco = base if (not estado or estado == ESTADO_TODOS) else \
        base[base["estado"].astype(str) == str(estado)]
    kpis = _kpis(foco)
    return _tv_view(base, foco, estado, kpis, agrupar, selecionados=sel)


# Seletor "Gráficos exibidos" (aba Dashboards): muda QUAIS gráficos aparecem,
# então RECONSTRÓI o container do Resumo (lê o estado atual dos filtros). Mesmo
# padrão do _tv_seletor.
@callback(
    Output(f"{PREFIX}-graficos", "children", allow_duplicate=True),
    Input(f"{PREFIX}-f-graf", "value"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-dias", "value"),
    State(f"{PREFIX}-f-estado", "value"),
    State(f"{PREFIX}-f-agrupar", "value"),
    prevent_initial_call=True,
)
def _graf_seletor(sel, start, end, dias, estado, agrupar):
    df = _dados()
    if df is None:
        return dash.no_update
    base = _filtrar(df, start, end, dias, estado, com_estado=False)
    foco = base if (not estado or estado == ESTADO_TODOS) else \
        base[base["estado"].astype(str) == str(estado)]
    return _view_dashboards(base, foco, estado, agrupar, selecionados=sel)


@callback(
    Output(f"{PREFIX}-f-datas", "start_date"),
    Output(f"{PREFIX}-f-datas", "end_date"),
    Output(f"{PREFIX}-f-dias", "value"),
    Output(f"{PREFIX}-f-estado", "value"),
    Output(f"{PREFIX}-f-agrupar", "value"),
    Input(f"{PREFIX}-f-limpar", "n_clicks"),
    prevent_initial_call=True,
)
def _limpar(_n):
    df = _dados()
    dmin, dmax = _periodo_data(df) if df is not None else (None, None)
    return dmin, dmax, [], ESTADO_TODOS, AGRUPAR_PADRAO


# ============================================
# Atualizar / Exportar CSV / PDF (mesmo padrão de base_operacao)
# ============================================

@callback(
    Output(f"{PREFIX}-refresh-trigger", "data"),
    Input(f"{PREFIX}-refresh-btn", "n_clicks"),
    State(f"{PREFIX}-refresh-trigger", "data"),
    prevent_initial_call=True,
)
def _atualizar_dados(_n, token):
    cache.invalidar()
    _dados.cache_clear()
    return (token or 0) + 1


clientside_callback(
    "function(token) { if (token) { window.location.reload(); } return ''; }",
    Output(f"{PREFIX}-refresh-sink", "children"),
    Input(f"{PREFIX}-refresh-trigger", "data"),
    prevent_initial_call=True,
)


@callback(
    Output(f"{PREFIX}-export-download", "data"),
    Input(f"{PREFIX}-export-btn", "n_clicks"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-dias", "value"),
    State(f"{PREFIX}-f-estado", "value"),
    prevent_initial_call=True,
)
def _exportar_excel(_n, start, end, dias, estado):
    df = _dados()
    if df is None:
        return None
    # Exporta o conjunto do FILTRO ATIVO (período + dias + estado) em .xlsx
    # padrão (data/excel_export) — mesmo formato das demais operações.
    fdf = _filtrar(df, start, end, dias, estado, com_estado=True)
    dmin, dmax = _periodo_data(fdf)
    return dcc.send_bytes(
        to_xlsx_bytes(fdf),
        filename=nome_arquivo("jamef", dmin, dmax),
    )


@callback(
    Output(f"{PREFIX}-pdf-download", "data"),
    Input(f"{PREFIX}-pdf-btn", "n_clicks"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-dias", "value"),
    State(f"{PREFIX}-f-estado", "value"),
    State(f"{PREFIX}-f-agrupar", "value"),
    running=running_pdf(f"{PREFIX}-pdf"),
    prevent_initial_call=True,
)
def _exportar_pdf(_n, start, end, dias, estado, agrupar):
    df = _dados()
    if df is None:
        return None
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    base = _filtrar(df, start, end, dias, estado, com_estado=False)
    foco = base if (not estado or estado == ESTADO_TODOS) else \
        base[base["estado"].astype(str) == str(estado)]
    # Conjunto do filtro ativo (inclui estado) — bate com o CSV e os KPIs.
    fdf = base if (not estado or estado == ESTADO_TODOS) else foco

    # O mapa (Scattermap) fica de fora do PDF — não exporta p/ PNG estático.
    figuras = [(titulo, fig) for _gid, titulo, _leg, fig
               in _figuras(base, foco, estado, agrupar or AGRUPAR_PADRAO)
               if _gid != MAPA_GID]
    dmin, dmax = _periodo_data(fdf)
    periodo = (dmin, dmax) if (dmin and dmax) else None

    # Seção "Filtros aplicados" no PDF — só os filtros realmente ativos.
    filtros = []
    if dias:
        nomes = [page_data.DIAS_SEMANA_PT.get(int(d), str(d)) for d in dias]
        filtros.append(("Dias da semana", ", ".join(nomes)))
    if estado and estado != ESTADO_TODOS:
        filtros.append(("Estado", str(estado)))

    pdf_bytes = gerar_pdf_dashboard(
        dashboard=dashboard,
        df=fdf,
        figuras=figuras,
        kpis=_kpis(foco),
        periodo=periodo,
        filtros=filtros or None,
        n_registros=len(fdf) if filtros else None,
    )
    return dcc.send_bytes(pdf_bytes, filename="jamef.pdf")
