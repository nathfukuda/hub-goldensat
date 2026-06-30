"""Operação Rastreadores — página dedicada (dashboards de código).

Rota ESTÁTICA `/dashboards/rastreadores` registrada com `order=10`, que
tem precedência sobre a rota dinâmica `/dashboards/<id>` de
pages/dashboard.py (order=100) — mesmo padrão de pages/jsl.py.

Os dados JÁ estão conectados e carregando pela camada de dados existente
(data/page_data.py). Esta página só LÊ e VISUALIZA — nada na camada de
dados é alterado:

- `page_data.carregar_dados("rastreadores")` → aba "Temperatura e
  Posições" (a `aba` fixada da operação): ID, Hora, Coordenadas,
  Localização, TEMPERATURA, BATERIA.
- `page_data.carregar_dados("rastreadores", sheet="Temperatura")` →
  resumo diário (Grouping, Média, Mínima, Máxima, Inicial, Final).
- aba "Umidade" está toda zerada (não é exibida).

A string "register_page" precisa aparecer neste arquivo para o scanner
de páginas do Dash importá-lo (ver dash/_pages.py); `dash.register_page`
abaixo já satisfaz isso.
"""

import dash
import functools
import math

from dash import (
    ALL, Input, Output, State, callback, clientside_callback, dcc, html,
    dash_table,
)
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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
# Paginação do modo TV: reusa a infra compartilhada (constantes + barra de
# navegação) que alimenta o JS/CSS globais (assets/tv_paginacao.js). Só
# estes helpers de apresentação — o resto da página segue independente.
from pages.base_operacao import _TV_POR_PAGINA, _TV_ROTACAO_SEGUNDOS, _tv_cols, _tv_nav


dash.register_page(
    __name__,
    path="/dashboards/rastreadores",
    name="Rastreadores",
    order=10,
)

PREFIX = "rastreadores"
DASHBOARD_ID = "rastreadores"

# Paleta — padrão da marca Grupo Mateus (azul + vermelho da logo).
# Antes a primária era o amarelo GoldenSat (#F5C518); agora a identidade
# visual desta operação segue as cores da logo do cliente.
COR_PRIMARIA = "#0067AB"      # azul Grupo Mateus (cor primária / volume)
COR_AZUL = "#0067AB"          # mesmo azul de marca (séries "frio"/mínima)
COR_AZUL_CLARO = "#4DABF7"    # azul claro p/ diferenciar séries azuis
COR_VERMELHO = "#DA251C"      # vermelho Grupo Mateus (destaque / calor)
COR_LARANJA = "#E8590C"
COR_VERDE = "#2F9E44"
COR_CINZA = "#ADB5BD"
# Mesma fonte do app (Inter) que o resto dos gráficos — ver components.chart.
_FONT = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"


# ============================================
# Helpers de formatação / leitura
# ============================================

def _n(x) -> str:
    """Inteiro no formato pt-BR (milhar com ponto)."""
    try:
        return f"{int(round(float(x))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _temp(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if pd.isna(f):
        return "—"
    return f"{f:.1f}".replace(".", ",") + " °C"


def _num(serie: pd.Series) -> pd.Series:
    """Coage para número; '-----' e vazios viram NaN (não alteram a fonte)."""
    return pd.to_numeric(serie, errors="coerce")


def _bateria(df: pd.DataFrame) -> pd.Series:
    """BATERIA tratando 0 como SEM LEITURA (NaN). Conferência rigorosa
    nos dados: a bateria real vai de 70 a 100% — não existe nenhum valor
    entre 0 e 70. Os '0' são frames-sentinela inválidos (vinham junto de
    TEMPERATURA=0, num surto, com o veículo parado), não bateria a 0%.
    Contá-los inflava falsamente o KPI 'Bateria baixa (< 30%)'."""
    s = _num(df["BATERIA"])
    return s.where(s != 0)


def _cidade_de(v) -> str | None:
    """Extrai a CIDADE do endereço. Formato normal:
    '<rua>, [bairro,] <Cidade>, <UF [CEP]>, Brazil' → cidade = penúltimo
    token após remover o país. Retorna None quando NÃO há cidade
    resolvível: vazio/'-----', fallback do geocodificador
    ('... km from Coração do Brasil') ou quando sobra só o país."""
    s = str(v).strip()
    if not s or s == "-----" or s.lower() == "nan":
        return None
    if "km from" in s.lower():  # geocódigo sem cidade (só distância)
        return None
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if parts and parts[-1].lower() in ("brazil", "brasil"):
        parts = parts[:-1]
    cidade = parts[-2] if len(parts) >= 2 else (parts[-1] if parts else None)
    if cidade and cidade.lower() in ("brazil", "brasil"):
        return None
    return cidade


def _cidade(serie: pd.Series) -> pd.Series:
    """Série de cidades a partir da coluna Localização (vetor via map)."""
    return serie.map(_cidade_de)


@functools.lru_cache(maxsize=8)
def _dados(sheet: str | None = None) -> "pd.DataFrame | None":
    """Cache em processo das leituras desta operação. Dados são estáticos
    entre reinícios (app roda com use_reloader=False; trocar a planilha
    exige reiniciar de qualquer forma) — então cachear deixa os filtros
    instantâneos sem reler o Excel a cada interação. NÃO altera a fonte."""
    return page_data.carregar_dados(DASHBOARD_ID, sheet=sheet)


# ============================================
# KPI cards
# ============================================

def _kpis(df: pd.DataFrame) -> list[KPI]:
    temp = _num(df["TEMPERATURA"])
    bat = _bateria(df)
    total = len(df)

    frio = int((temp < 0).sum())
    calor = int((temp > 30).sum())
    bat_min = bat.min()  # menor bateria real (sentinela 0 já é NaN)
    bat_min_txt = "—" if pd.isna(bat_min) else f"{int(round(bat_min))}%"

    # Tendência (sparkline + variação) ao longo de "Hora". Só nos KPIs que viram
    # série naturalmente: volume e temperatura média. Mín/máx/bateria são
    # extremos e frio/calor são limiares numéricos — sem tendência simples.
    sp_tot, var_tot = metricas.tendencia_kpi(df, "Hora", "contagem")
    sp_med, var_med = metricas.tendencia_kpi(df, "Hora", "media", "TEMPERATURA")
    return [
        KPI(label="Total de registros", valor=_n(total),
            icone="bi-collection", cor=COR_PRIMARIA, sparkline=sp_tot, variacao=var_tot),
        KPI(label="Temperatura média",
            valor=_temp(temp.mean()),
            icone="bi-thermometer-half", cor=COR_AZUL, sparkline=sp_med, variacao=var_med),
        KPI(label="Temperatura mínima",
            valor=_temp(temp.min()),
            icone="bi-thermometer-snow", cor=COR_AZUL_CLARO),
        KPI(label="Temperatura máxima",
            valor=_temp(temp.max()),
            icone="bi-thermometer-sun", cor="#F08C00"),
        # Alertas — vermelho/laranja
        KPI(label="Leituras de frio (< 0 °C)", valor=_n(frio),
            icone="bi-snow", cor=COR_LARANJA),
        KPI(label="Leituras de calor (> 30 °C)", valor=_n(calor),
            icone="bi-fire", cor=COR_VERMELHO),
        KPI(label="Menor bateria", valor=bat_min_txt,
            icone="bi-battery-half", cor=COR_VERDE),
    ]


def _render_kpis(kpis: list[KPI], *, tv: bool = False):
    if tv:
        # Modo TV (1920x1080): o CSS reserva altura para UMA linha de KPIs
        # e os gráficos ocupam o resto via calc((100vh - 340px)/2). Com 7
        # KPIs, `width=3` quebraria em 2 linhas e estouraria os 1080px
        # (a parte de cima some, pois body.tv-mode-active tem overflow
        # hidden). Colunas iguais sem `width` + flex-nowrap = 1 linha só.
        return dbc.Row(
            [dbc.Col(KPICard(k)) for k in kpis],
            className="g-2 dashboard-tv-kpis flex-nowrap",
        )
    # Hub/web (aba Dashboards): todos os KPIs numa LINHA só — colunas
    # iguais (sem `md`/`width`) + flex-nowrap impede a quebra em 2 linhas
    # que o `md=3` causava com 7 KPIs. Em telas estreitas (.op-kpis-web no
    # CSS) a regra deixa quebrar, senão os cards ficariam ilegíveis.
    return dbc.Row(
        [dbc.Col(KPICard(k)) for k in kpis],
        className="g-3 flex-nowrap op-kpis-web",
    )


# ============================================
# Gráficos (go.Figure — múltiplas séries / barras horizontais)
# ============================================

def _aplicar_layout(fig: go.Figure, altura: int, *, legenda: bool = False):
    fig.update_layout(
        height=altura,
        margin=dict(l=48, r=24, t=24 if legenda else 16, b=40),
        # Fundo transparente: card por trás define a cor (claro/escuro).
        # font/grid/eixo são reaplicados no client (assets/theme.js).
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        # Tooltip com a cara da marca (fundo branco + borda na cor do Mateus).
        hoverlabel=dict(
            bgcolor="white",
            bordercolor=COR_PRIMARIA,
            font=dict(family=_FONT, size=12, color="#212529"),
        ),
        showlegend=legenda,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
    )
    # Barras arredondadas (só cornerradius, mantém a cor) — mesmo polimento das
    # operações da factory.
    fig.update_traces(marker_cornerradius=5, selector=dict(type="bar"))
    fig.update_xaxes(showgrid=False, showline=True, linecolor=_AXIS,
                     ticks="outside", tickcolor=_AXIS)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    return fig


def _graph(
    fig: go.Figure, gid: str, altura: int = 340, *, scroll: bool = False
) -> dcc.Graph:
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


def _horas(df: pd.DataFrame) -> pd.Series:
    """Coluna 'Hora' parseada para datetime, CACHEADA (page_data._parsed_datetime).

    Cada figura reparseava `pd.to_datetime` na coluna inteira (~51k linhas) do
    zero — 4+ parses por carga de página, ~0,1s cada. O parser cacheado parseia
    UMA vez por DataFrame (chave = id(df)+len) e reusa entre todas as figuras e
    entre recarregamentos enquanto o df viver no cache do reader (dd/mm/yyyy via
    dayfirst). Mantém o índice do df, então alinha com as demais colunas."""
    return page_data._parsed_datetime(df, "Hora", False)


def _fig_temp_diaria(df: pd.DataFrame) -> go.Figure:
    """Mín/méd/máx de temperatura por dia, calculado das LEITURAS REAIS
    da aba principal (não da aba 'Temperatura', que estava inconsistente
    com os dados). Assim bate com KPIs, mapa e o restante do painel."""
    d = pd.DataFrame({
        "dia": _horas(df),
        "t": _num(df["TEMPERATURA"]),
    }).dropna(subset=["dia", "t"])
    g = (
        d.assign(dia=d["dia"].dt.date)
        .groupby("dia")["t"].agg(media="mean", minima="min", maxima="max")
        .reset_index()
        .sort_values("dia")
    )
    x = [pd.Timestamp(v).strftime("%d/%m") for v in g["dia"]]
    media, minima, maxima = g["media"], g["minima"], g["maxima"]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x, y=media, name="Média", mode="lines+markers",
        line=dict(color=COR_PRIMARIA, width=3),
        marker=dict(size=6, color=COR_PRIMARIA),
    ))
    fig.add_trace(go.Scatter(
        x=x, y=minima, name="Mínima", mode="lines+markers",
        line=dict(color=COR_AZUL_CLARO, width=2, dash="dash"),
        marker=dict(size=5, color=COR_AZUL_CLARO),
    ))
    fig.add_trace(go.Scatter(
        x=x, y=maxima, name="Máxima", mode="lines+markers",
        line=dict(color=COR_VERMELHO, width=2, dash="dash"),
        marker=dict(size=5, color=COR_VERMELHO),
    ))
    fig.add_hline(y=0, line_dash="dash", line_color=COR_CINZA, line_width=1)
    _aplicar_layout(fig, 340, legenda=True)
    fig.update_yaxes(title_text="°C")
    return fig


def _fig_registros_dia(df: pd.DataFrame) -> go.Figure:
    dt = _horas(df)
    por_dia = dt.dropna().dt.date.value_counts().sort_index()
    x = [d.strftime("%d/%m") for d in por_dia.index]
    y = list(por_dia.values)
    fig = go.Figure(go.Bar(
        x=x, y=y, marker_color=COR_PRIMARIA,
        text=y, textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    _aplicar_layout(fig, 340)
    return fig


def _fig_bateria(df: pd.DataFrame) -> go.Figure:
    b = _bateria(df).dropna()
    faixas = [
        ("Crítico (< 30%)", int((b < 30).sum()), COR_VERMELHO),
        ("Baixo (30–49%)", int(((b >= 30) & (b < 50)).sum()), COR_LARANJA),
        ("Normal (50–79%)", int(((b >= 50) & (b < 80)).sum()), COR_PRIMARIA),
        ("Cheio (≥ 80%)", int((b >= 80).sum()), COR_VERDE),
    ]
    # Barras horizontais: inverte para "Crítico" aparecer no topo.
    faixas = faixas[::-1]
    labels = [f[0] for f in faixas]
    vals = [f[1] for f in faixas]
    cores = [f[2] for f in faixas]
    fig = go.Figure(go.Bar(
        y=labels, x=vals, orientation="h",
        marker_color=cores, text=vals, textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    _aplicar_layout(fig, 320)
    fig.update_yaxes(showgrid=False)
    fig.update_xaxes(showgrid=True, gridcolor=_GRID)
    return fig


def _fig_top_cidades(df: pd.DataFrame) -> go.Figure:
    cid = _cidade(df["Localização"]).dropna()
    cid = cid[(cid.astype(str).str.strip() != "") & (cid != "-----")]
    top = cid.value_counts().head(10)
    # Maior no topo (barh: ordem invertida).
    top = top.iloc[::-1]
    labels = [s if len(s) <= 42 else s[:39] + "…" for s in top.index]
    vals = list(top.values)
    fig = go.Figure(go.Bar(
        y=labels, x=vals, orientation="h",
        marker_color=COR_PRIMARIA, text=vals, textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
        hovertext=list(top.index), hoverinfo="text+x",
    ))
    _aplicar_layout(fig, 360)
    fig.update_yaxes(showgrid=False, automargin=True)
    fig.update_xaxes(showgrid=True, gridcolor=_GRID)
    return fig


_DIAS_SEMANA_PT = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _fig_registros_hora(df: pd.DataFrame) -> go.Figure:
    """Volume de leituras por hora do dia (0–23h) — revela o padrão de
    transmissão dos dispositivos ao longo do dia."""
    dt = _horas(df).dropna()
    cont = dt.dt.hour.value_counts().reindex(range(24), fill_value=0).sort_index()
    x = [f"{h:02d}h" for h in cont.index]
    y = list(cont.values)
    fig = go.Figure(go.Bar(
        x=x, y=y, marker_color=COR_AZUL,
        text=y, textposition="outside",
        textfont=dict(size=10, color="#212529"), cliponaxis=False,
    ))
    _aplicar_layout(fig, 340)
    return fig


def _fig_registros_semana(df: pd.DataFrame) -> go.Figure:
    """Volume de leituras por dia da semana (seg–dom)."""
    dt = _horas(df).dropna()
    cont = dt.dt.weekday.value_counts().reindex(range(7), fill_value=0).sort_index()
    y = list(cont.values)
    fig = go.Figure(go.Bar(
        x=_DIAS_SEMANA_PT, y=y, marker_color=COR_VERDE,
        text=y, textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    _aplicar_layout(fig, 340)
    return fig


def _fig_temp_faixas(df: pd.DataFrame) -> go.Figure:
    """Distribuição das leituras por faixa de temperatura — quantas leituras
    caem em cada intervalo de °C."""
    t = _num(df["TEMPERATURA"]).dropna()
    faixas = [
        ("< 0 °C", int((t < 0).sum()), COR_AZUL),
        ("0–10 °C", int(((t >= 0) & (t < 10)).sum()), COR_AZUL_CLARO),
        ("10–20 °C", int(((t >= 10) & (t < 20)).sum()), COR_CINZA),
        ("20–30 °C", int(((t >= 20) & (t < 30)).sum()), COR_LARANJA),
        ("≥ 30 °C", int((t >= 30).sum()), COR_VERMELHO),
    ]
    labels = [f[0] for f in faixas]
    vals = [f[1] for f in faixas]
    cores = [f[2] for f in faixas]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=cores,
        text=vals, textposition="outside",
        textfont=dict(size=11, color="#212529"), cliponaxis=False,
    ))
    _aplicar_layout(fig, 340)
    return fig


def _fig_mapa(df: pd.DataFrame) -> go.Figure:
    """Mapa AGREGADO POR CIDADE (igual ao gráfico 'Cidades mais
    frequentes'): uma bolha por cidade, posicionada no centro médio das
    leituras com coordenada válida; tamanho e cor = nº de registros.
    Hover traz cidade, nº de registros e temperatura média."""
    co = df["Coordenadas"].astype(str).str.strip()
    mask = (co != "-----") & (co != "") & (co.str.lower() != "nan")
    ll = co[mask].str.split(",", n=1, expand=True)
    base = df[mask].copy()
    base["__lat"] = pd.to_numeric(ll[0], errors="coerce").values
    base["__lon"] = (
        pd.to_numeric(ll[1], errors="coerce").values
        if ll.shape[1] > 1
        else float("nan")
    )
    base = base.dropna(subset=["__lat", "__lon"])
    base["__cidade"] = _cidade(base["Localização"])
    base = base[
        base["__cidade"].notna()
        & (base["__cidade"].astype(str).str.strip() != "")
        & (base["__cidade"] != "-----")
    ]

    fig = go.Figure()
    if base.empty:
        fig.update_layout(
            map=dict(style="open-street-map",
                     center=dict(lat=-14.2, lon=-51.9), zoom=3),
            margin=dict(l=0, r=0, t=0, b=0), height=480,
        )
        return fig

    base["__t"] = _num(base["TEMPERATURA"])
    g = (
        base.groupby("__cidade")
        .agg(lat=("__lat", "mean"), lon=("__lon", "mean"),
             n=("__lat", "size"), tmed=("__t", "mean"))
        .reset_index()
        .sort_values("n", ascending=False)
    )

    nmax = max(int(g["n"].max()), 1)
    # Bolha: raiz quadrada do nº de registros (entre 12 e 48 px) para a
    # área crescer proporcional ao volume sem cidades grandes dominarem.
    sizes = [12 + 36 * ((v / nmax) ** 0.5) for v in g["n"]]
    customdata = [
        (
            cidade,
            int(n),
            (f"{t:.1f}".replace(".", ",") if pd.notna(t) else "—"),
        )
        for cidade, n, t in zip(g["__cidade"], g["n"], g["tmed"])
    ]
    fig.add_trace(go.Scattermap(
        lat=g["lat"], lon=g["lon"], mode="markers",
        marker=dict(
            size=sizes, color=g["n"], opacity=0.8,
            colorscale=[[0, "#A9CCE3"], [0.5, "#3B82B5"], [1, COR_AZUL]],
            cmin=int(g["n"].min()), cmax=nmax,
            colorbar=dict(title="Registros", thickness=12, len=0.85),
        ),
        customdata=customdata,
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>%{customdata[1]} registros"
            "<br>temp. média %{customdata[2]} °C<extra></extra>"
        ),
        name="Cidades",
    ))

    la1, la2 = g["lat"].min(), g["lat"].max()
    lo1, lo2 = g["lon"].min(), g["lon"].max()
    lat_span = max(la2 - la1, 1e-3)
    lon_span = max(lo2 - lo1, 1e-3)
    zoom = max(2.0, min(12.0, min(
        math.log2(360 / lon_span), math.log2(170 / lat_span)
    ) - 0.4))
    fig.update_layout(
        map=dict(
            style="open-street-map",
            center=dict(lat=(la1 + la2) / 2, lon=(lo1 + lo2) / 2),
            zoom=zoom,
        ),
        margin=dict(l=0, r=0, t=0, b=0),
        height=480,
        showlegend=False,
        font=dict(family=_FONT, size=12, color="#212529"),
    )
    return fig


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


# ============================================
# Builders reutilizáveis (layout inicial + callback de filtro)
# ============================================

def _figuras(df: pd.DataFrame):
    """(titulo, legenda, figura, id) dos gráficos do painel."""
    return [
        (
            "Temperatura diária — mínima, média e máxima",
            "Mín/méd/máx por dia das leituras reais. Linha de referência "
            "em 0 °C separa leituras de congelamento.",
            _fig_temp_diaria(df),
            "g1",
        ),
        (
            "Volume de registros por dia",
            "Quantidade de leituras recebidas em cada dia do período.",
            _fig_registros_dia(df),
            "g2",
        ),
        (
            "Nível de bateria dos dispositivos",
            "Distribuição das leituras por faixa de carga da bateria.",
            _fig_bateria(df),
            "g3",
        ),
        (
            "Cidades mais frequentes",
            "Top 10 cidades por número de registros.",
            _fig_top_cidades(df),
            "g4",
        ),
        (
            "Registros por hora do dia",
            "Volume de leituras recebidas em cada hora (0–23h).",
            _fig_registros_hora(df),
            "g7",
        ),
        (
            "Registros por dia da semana",
            "Volume de leituras recebidas em cada dia da semana.",
            _fig_registros_semana(df),
            "g8",
        ),
        (
            "Distribuição de temperatura",
            "Quantidade de leituras por faixa de temperatura (°C).",
            _fig_temp_faixas(df),
            "g9",
        ),
    ]


# Foco (cross-filter) — quais gráficos são clicáveis e como filtrar. Os
# rótulos do Rastreadores têm formato PRÓPRIO (cidade derivada de "Localização"
# e truncada, dia da semana "seg".."dom", hora "06h"), então o foco é sob
# medida — o genérico de metricas.py não casaria. cid → (kind, orientação).
_XFOCO_RASTR = {
    "g4": ("cidade", "barh"),       # Cidades mais frequentes
    "g7": ("horarios", "bar"),      # Registros por hora
    "g8": ("dias_semana", "bar"),   # Registros por dia da semana
}


def _gid_foco(cid: str):
    """Id do dcc.Graph: dict clicável (cross-filter) se o gráfico é focável;
    senão o id string normal `rastreadores-<cid>`."""
    if cid in _XFOCO_RASTR:
        kind, orient = _XFOCO_RASTR[cid]
        return {"type": f"{PREFIX}-xfgraf", "index": cid,
                "kind": kind, "orient": orient}
    return f"{PREFIX}-{cid}"


def _aplicar_foco(df: pd.DataFrame, xf):
    """Recorta o df pelo clique num gráfico (kind + valor). No-op sem foco ou
    se algo falhar (nunca derruba o painel)."""
    if df is None or not xf:
        return df
    kind = xf.get("kind")
    valor = xf.get("valor")
    if valor is None:
        return df
    try:
        if kind == "cidade":
            return df[_cidade(df["Localização"]).astype(str) == str(valor)]
        if kind == "horarios":
            return df[_horas(df).dt.hour == int(str(valor)[:2])]
        if kind == "dias_semana":
            if valor not in _DIAS_SEMANA_PT:
                return df
            return df[_horas(df).dt.weekday == _DIAS_SEMANA_PT.index(valor)]
    except Exception:
        return df
    return df


_COMP_CORES = [COR_AZUL, COR_VERMELHO, COR_VERDE, COR_LARANJA]


def _comparativo_placas(df: pd.DataFrame) -> go.Figure:
    """Gráfico 'Comparativo por placa': painel de mini-barras (subplots),
    um por métrica, com as placas lado a lado. Subplots resolvem a
    diferença de escala/unidade entre as métricas. Acompanha os filtros
    (uma placa selecionada → uma barra só por painel)."""
    serie = _placa(df["ID"])
    placas = sorted(p for p in serie.unique() if p)

    def _metricas(sub):
        t = _num(sub["TEMPERATURA"])
        b = _bateria(sub).dropna()
        tv = t.dropna()
        return {
            "Total de leituras": len(sub),
            "Temp. média (°C)": round(float(tv.mean()), 1) if len(tv) else 0,
            "Temp. mínima (°C)": round(float(tv.min()), 1) if len(tv) else 0,
            "Temp. máxima (°C)": round(float(tv.max()), 1) if len(tv) else 0,
            "Frio < 0 °C": int((t < 0).sum()),
            "Calor > 30 °C": int((t > 30).sum()),
            "Menor bateria (%)": int(round(b.min())) if len(b) else 0,
        }

    dados = {pl: _metricas(df[serie == pl]) for pl in placas}
    nomes = list(_metricas(df).keys())
    cor = {pl: _COMP_CORES[i % len(_COMP_CORES)]
           for i, pl in enumerate(placas)}

    cols = 4
    rows = -(-len(nomes) // cols)  # teto
    fig = make_subplots(
        rows=rows, cols=cols, subplot_titles=nomes,
        horizontal_spacing=0.06, vertical_spacing=0.16,
    )
    # Uma trace POR PLACA (em vez de uma trace por painel com cor por barra):
    # assim a placa vira uma entrada de LEGENDA colorida, mostrada uma única
    # vez (showlegend só no 1º painel + legendgroup). Os rótulos do eixo X
    # ficam escondidos — repetir a placa minúscula em cada um dos 7 painéis
    # era ilegível, ainda mais estreito no modo TV. A cor identifica a placa.
    for i, met in enumerate(nomes):
        r, c = i // cols + 1, i % cols + 1
        for pl in placas:
            v = dados[pl][met]
            fig.add_trace(go.Bar(
                x=[pl], y=[v],
                name=pl, legendgroup=pl, showlegend=(i == 0),
                marker_color=cor[pl],
                text=[f"{v}"], textposition="outside",
                textfont=dict(size=10, color="#212529"),
                cliponaxis=False,
            ), row=r, col=c)

    # SEM height fixo: responsive=True faz o gráfico preencher o container
    # (card no web, tela cheia no TV). Fixar height brigava com a altura que
    # o CSS força no modo TV e cortava o gráfico/legenda. Margens folgadas
    # em cima (títulos dos painéis) e embaixo (legenda) evitam o corte.
    fig.update_layout(
        autosize=True,
        margin=dict(l=40, r=20, t=52, b=92),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=11, color="#212529"),
        bargap=0.35,
        showlegend=True,
        # Legenda horizontal na base, centralizada — placa→cor, lida de uma vez.
        legend=dict(
            orientation="h", yanchor="top", y=-0.10,
            xanchor="center", x=0.5, font=dict(size=12),
            title_text="",
        ),
    )
    fig.update_annotations(font_size=11)  # títulos dos subplots
    # Esconde os rótulos do eixo X (a placa vem da legenda); mantém a linha.
    fig.update_xaxes(showline=True, linecolor=_AXIS, showticklabels=False)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID, zeroline=False,
                     tickfont=dict(size=9))
    return fig


def _view_dashboards(defs, mapa_fig, comp_fig, selecionados=None):
    """Conteúdo da aba Dashboards: os 4 gráficos + comparativo por placa
    + o mapa (largura total). Figuras já vêm prontas (1x/render).

    `selecionados` (ids do seletor 'Gráficos exibidos'): vazio = todos; com
    seleção = só os escolhidos (comparativo='comp', mapa='mapa')."""
    if selecionados:
        defs = [d for d in defs if d[3] in selecionados]
        mostra_comp = "comp" in selecionados
        mostra_mapa = "mapa" in selecionados
    else:
        mostra_comp = mostra_mapa = True
    cards = [
        _card(titulo, legenda, _graph(fig, _gid_foco(cid)))
        for titulo, legenda, fig, cid in defs
    ]
    linhas = []
    if cards:
        linhas.append(dbc.Row(cards, className="g-3"))
    if mostra_comp:
        linhas.append(dbc.Row(
            _card(
                "Comparativo por placa",
                "Mesmas métricas calculadas separadamente por placa "
                "(acompanha os filtros).",
                _graph(comp_fig, f"{PREFIX}-g6-comp", altura=380),
                lg=12,
            ),
            className="g-3",
        ))
    if mostra_mapa:
        linhas.append(dbc.Row(
            _card(
                "Mapa de registros por cidade",
                "Uma bolha por cidade, no centro médio das leituras com "
                "coordenada válida. Tamanho e cor indicam o nº de registros.",
                _graph(mapa_fig, f"{PREFIX}-g5-mapa", altura=480, scroll=True),
                lg=12,
            ),
            className="g-3",
        ))
    return html.Div(linhas)


def _tv_card(titulo, fig, cid, *, md: int = 6, scroll: bool = False):
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.H5(
                    titulo,
                    className="grafico-titulo dashboard-tv-grafico-titulo",
                ),
                _graph(fig, f"{PREFIX}-{cid}-tv", altura=300, scroll=scroll),
            ]),
            className="grafico-card dashboard-tv-grafico-card h-100",
        ),
        md=md,
    )


def _catalogo_tv(defs):
    """(label, id) de TODOS os gráficos selecionáveis na Visualização: os
    simples (defs) + comparativo + mapa. Alimenta o seletor 'Gráficos
    exibidos · Visualização'."""
    op = [(t, cid) for t, _l, _f, cid in defs]
    op.append(("Comparativo por placa", "comp"))
    op.append(("Mapa de registros por cidade", "mapa"))
    return op


def _tv_grade_selecionada(kpis_row, escolhidos, rotacao):
    """Tela(s) só com os gráficos escolhidos no seletor. Colunas adaptativas
    (_tv_cols) pra a grade não ficar com coluna vazia nem esticada."""
    paginas = []
    for i in range(0, len(escolhidos), _TV_POR_PAGINA):
        fatia = escolhidos[i:i + _TV_POR_PAGINA]
        n = len(fatia)
        n_cols = _tv_cols(n)
        md = max(1, 12 // n_cols)
        n_linhas = max(1, -(-n // n_cols))
        cards = [
            _tv_card(t, fig, cid, md=md, scroll=(cid == "mapa"))
            for t, fig, cid in fatia
        ]
        paginas.append(
            html.Div(
                dbc.Row(cards, className="g-2 dashboard-tv-row mt-1"),
                className="tv-page tv-page-grade" + (" tv-page-active" if i == 0 else ""),
                style={"--tv-grade-rows": str(n_linhas)},
            )
        )
    if len(paginas) == 1:
        return html.Div([kpis_row, paginas[0]], className="dashboard-tv-mode")
    miolo = html.Div(
        paginas, className="dashboard-tv-pages",
        **{"data-tv-rotate-secs": str(rotacao)},
    )
    return html.Div(
        [kpis_row, miolo, _tv_nav(len(paginas))], className="dashboard-tv-mode"
    )


def _tv_view(defs, kpis, mapa_fig, comp_fig, selecionados=None):
    """Modo TV (1920x1080): KPIs fixos no topo. Os gráficos simples (defs)
    preenchem telas em grade md=4 (até _TV_POR_PAGINA por tela). O
    comparativo por placa e o mapa, por serem densos/largos, ganham cada um
    sua PRÓPRIA tela em largura cheia (.tv-page-largo, mais alta no CSS) —
    em 1/3 da largura ficavam ilegíveis. Navegação/rotação automática via
    assets/tv_paginacao.js. Uma tela só = sem navegação.

    `selecionados` (ids do seletor 'Gráficos exibidos · Visualização'): vazio =
    layout completo de 2 telas (abaixo); com seleção = grade só dos gráficos
    escolhidos (comparativo/mapa entram como cards normais)."""
    kpis_row = _render_kpis(kpis, tv=True)

    _dash = page_data.dashboard_por_id(DASHBOARD_ID)
    rotacao = getattr(_dash, "tv_rotacao_segundos", None) or _TV_ROTACAO_SEGUNDOS

    if selecionados:
        catalogo = [(t, fig, cid) for t, _l, fig, cid in defs]
        catalogo.append(("Comparativo por placa", comp_fig, "comp"))
        catalogo.append(("Mapa de registros por cidade", mapa_fig, "mapa"))
        escolhidos = [c for c in catalogo if c[2] in selecionados]
        if escolhidos:
            return _tv_grade_selecionada(kpis_row, escolhidos, rotacao)

    # 2 telas fixas:
    #   1) TODOS os gráficos simples numa grade (md=4 = 3 colunas). A altura
    #      de cada um é dividida pelo nº de linhas (--tv-grade-rows no CSS),
    #      descontando o cromo do card, então cabem sempre na tela sem corte.
    #   2) Comparativo (em cima, maior) + Mapa (embaixo, menor), os dois em
    #      largura cheia empilhados (.tv-page-dupla): o comparativo mantém a
    #      largura que precisa pros 4 painéis e o mapa fica legível, sem
    #      precisar de tela só pra ele.
    # "Distribuição de temperatura" (g9) vai pra tela 2, ao lado do mapa —
    # assim a tela 1 (grade) fica com 6 gráficos = 2 linhas, que cabem sem
    # corte (a 3ª linha era a que estourava).
    defs_grade = [d for d in defs if d[3] != "g9"]
    temp_def = next((d for d in defs if d[3] == "g9"), None)

    simples = [_tv_card(t, fig, cid, md=4) for t, _leg, fig, cid in defs_grade]
    n_linhas = max(1, -(-len(simples) // 3))  # teto(n/3 colunas)

    tela_grade = html.Div(
        dbc.Row(simples, className="g-2 dashboard-tv-row mt-1"),
        className="tv-page tv-page-active tv-page-grade",
        style={"--tv-grade-rows": str(n_linhas)},
    )

    # Tela 2: comparativo em largura cheia (em cima) + linha de baixo com
    # distribuição de temperatura e mapa lado a lado (md=6 cada).
    cards_baixo = []
    if temp_def is not None:
        _t, _l, _tfig, _tcid = temp_def
        cards_baixo.append(_tv_card(_t, _tfig, _tcid, md=6))
    cards_baixo.append(
        _tv_card("Mapa de registros por cidade", mapa_fig, "g5map", md=6, scroll=True)
    )
    tela_dupla = html.Div(
        [
            dbc.Row(
                _tv_card("Comparativo por placa", comp_fig, "g6comp", md=12),
                className="g-2 dashboard-tv-row mt-1 tv-row-comp",
            ),
            dbc.Row(cards_baixo, className="g-2 dashboard-tv-row mt-1 tv-row-baixo"),
        ],
        className="tv-page tv-page-dupla",
    )

    paginas = [tela_grade, tela_dupla]
    miolo = html.Div(
        paginas,
        className="dashboard-tv-pages",
        **{"data-tv-rotate-secs": str(rotacao)},
    )
    return html.Div(
        [kpis_row, miolo, _tv_nav(len(paginas))],
        className="dashboard-tv-mode",
    )


# ============================================
# Filtros — específicos da operação Rastreadores
# (toda a lógica vive nesta página: NÃO afeta as outras operações,
#  que continuam usando o filtro padrão de pages/base_operacao.py)
# ============================================

def _periodo_data(df: pd.DataFrame):
    dt = _horas(df).dropna()
    if dt.empty:
        return None, None
    return dt.min().date(), dt.max().date()


def _cidades(df: pd.DataFrame) -> list[str]:
    cid = _cidade(df["Localização"]).dropna()
    cid = cid[(cid.astype(str).str.strip() != "") & (cid != "-----")]
    return sorted(cid.unique())


# A "placa" é o prefixo do ID sem o sequencial numérico final:
# SMM9J59 -> SMM9J, SNJ0A10449 -> SNJ0A. Há 2 placas nesta base.
PLACA_TODAS = "__todas__"

# Rótulo real de cada prefixo (o ID não traz a placa literal). Aplicado
# em _placa, então propaga para filtro, gráfico de cobertura e resumo.
_PLACA_ALIAS = {"SNJ0A": "SNJ0A23", "SMM9J": "SMM9J59"}


def _placa(serie: pd.Series) -> pd.Series:
    base = serie.astype(str).str.strip().str.replace(
        r"\d+$", "", regex=True
    )
    return base.replace(_PLACA_ALIAS)


def _placas_disponiveis(df: pd.DataFrame) -> list[str]:
    return sorted(p for p in _placa(df["ID"]).unique() if p)


def _filtros_controls(df: pd.DataFrame, opcoes_tv=None):
    dmin, dmax = _periodo_data(df)
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Placa", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-placa",
                                options=(
                                    [{"label": "Todas as placas",
                                      "value": PLACA_TODAS}]
                                    + [{"label": pl, "value": pl}
                                       for pl in _placas_disponiveis(df)]
                                ),
                                value=PLACA_TODAS,
                                clearable=False,
                            ),
                        ],
                        md=2, xs=12,
                    ),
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
                            dbc.Label("Cidade", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-cidade",
                                options=[
                                    {"label": cid, "value": cid}
                                    for cid in _cidades(df)
                                ],
                                multi=True,
                                placeholder="Todas as cidades",
                            ),
                        ],
                        md=4, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Temperatura", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-f-temp",
                                options=[
                                    {"label": "Todas", "value": "todos"},
                                    {"label": "Apenas frio (< 0 °C)",
                                     "value": "frio"},
                                    {"label": "Apenas calor (> 30 °C)",
                                     "value": "calor"},
                                    {"label": "Com leitura", "value": "com"},
                                    {"label": "Sem leitura", "value": "sem"},
                                ],
                                value="todos",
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
                    # Seletor "Gráficos exibidos · Visualização": vazio = TV
                    # completa (2 telas); com seleção = só os escolhidos.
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


def _aplicar_filtros(df, start, end, cidades, temp_status,
                     placa=PLACA_TODAS):
    """Fatia o DataFrame principal conforme a seleção. Retorna sempre uma
    fatia nova — a fonte (cache) nunca é mutada."""
    out = df
    if placa and placa != PLACA_TODAS:
        out = out[_placa(out["ID"]) == placa]
    if start or end:
        dt = pd.to_datetime(out["Hora"], errors="coerce", dayfirst=True)
        dia = dt.dt.date
        mask = dt.notna()
        if start:
            mask &= dia >= pd.to_datetime(start).date()
        if end:
            mask &= dia <= pd.to_datetime(end).date()
        out = out[mask]
    if cidades:
        alvo = [str(x) for x in cidades]
        out = out[_cidade(out["Localização"]).isin(alvo)]
    if temp_status and temp_status != "todos":
        t = _num(out["TEMPERATURA"])
        if temp_status == "frio":
            out = out[t < 0]
        elif temp_status == "calor":
            out = out[t > 30]
        elif temp_status == "com":
            out = out[t.notna()]
        elif temp_status == "sem":
            out = out[t.isna()]
    return out


def _periodo_info(df: pd.DataFrame):
    if df is None or len(df) == 0:
        return [
            html.I(className="bi bi-calendar3 me-2"),
            "Nenhum registro para os filtros selecionados.",
        ]
    dmin, dmax = _periodo_data(df)
    validas = int(_num(df["TEMPERATURA"]).notna().sum())
    intervalo = (
        f"{dmin:%d/%m/%Y} a {dmax:%d/%m/%Y}" if dmin else "sem datas válidas"
    )
    placas = _placas_disponiveis(df)
    placa_txt = (
        placas[0] if len(placas) == 1
        else (" + ".join(placas) if placas else "—")
    )
    return [
        html.I(className="bi bi-calendar3 me-2"),
        f"Período: {intervalo}",
        html.Span(
            f"  ·  Placa(s): {placa_txt}"
            f"  ·  {_n(len(df))} registros  ·  {_n(validas)} com temperatura",
            className="ms-2 text-muted",
        ),
    ]


# ============================================
# Tabela (já existe na operação — aqui só somamos formatação condicional)
# ============================================

def _seletor_planilha(dashboard):
    """Dropdown 'Planilha' na aba Dados — troca a aba do Excel mostrada na
    tabela. Reusa `FILE_SOURCE.abas_tabulares` (só abas com dados, capas
    ficam de fora). Sempre renderizado (escondido se < 2 abas) para o
    callback `_trocar_aba` ter alvo estável."""
    abas = page_data.FILE_SOURCE.abas_tabulares(DASHBOARD_ID)
    aba_atual = (
        dashboard.aba
        if (dashboard.aba and dashboard.aba in abas)
        else (abas[0] if abas else None)
    )
    return html.Div(
        dbc.Row(
            dbc.Col(
                [
                    dbc.Label("Planilha", className="fw-semibold mb-1"),
                    dcc.Dropdown(
                        id=f"{PREFIX}-aba-seletor",
                        options=[{"label": a, "value": a} for a in abas],
                        value=aba_atual,
                        clearable=False,
                        style={"maxWidth": "360px"},
                    ),
                ],
                md="auto",
            ),
            className="g-2",
        ),
        className="mb-3 op-aba-seletor",
        style={} if len(abas) >= 2 else {"display": "none"},
    )


def _tabela(df: pd.DataFrame) -> dash_table.DataTable:
    dados = df.head(50)
    return dash_table.DataTable(
        id=f"{PREFIX}-tabela",
        data=dados.to_dict("records"),
        columns=[{"name": str(c), "id": str(c)} for c in dados.columns],
        page_size=10,
        page_action="native",
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={
            "fontFamily": _FONT,
            "fontSize": "0.875rem",
            "color": "#212529",
            "padding": "0.6rem 0.75rem",
            "textAlign": "left",
            "border": "none",
            "backgroundColor": "#FFFFFF",
        },
        style_header={
            "fontWeight": "600",
            "color": "#212529",
            "backgroundColor": "#F8F9FA",
            "borderBottom": f"2px solid {_AXIS}",
            "textTransform": "uppercase",
            "fontSize": "0.75rem",
            "letterSpacing": "0.5px",
        },
        style_data={"borderBottom": "1px solid #F1F3F5"},
        style_data_conditional=[
            {"if": {"row_index": "odd"}, "backgroundColor": "#FCFCFD"},
            # Formatação condicional pedida:
            {"if": {"filter_query": "{TEMPERATURA} < 0",
                    "column_id": "TEMPERATURA"},
             "backgroundColor": "#D0EBFF", "color": "#0B4F8A"},
            {"if": {"filter_query": "{TEMPERATURA} > 30",
                    "column_id": "TEMPERATURA"},
             "backgroundColor": "#FFE8CC", "color": "#9C4221"},
            {"if": {"filter_query": "{BATERIA} < 30",
                    "column_id": "BATERIA"},
             "backgroundColor": "#FFC9C9", "color": "#A12020"},
        ],
        css=[{"selector": ".dash-spreadsheet-menu", "rule": "display: none;"}],
    )


# ============================================
# Gate de acesso (espelha pages/base_operacao.py para esta operação)
# ============================================

def _acesso_indisponivel():
    return dbc.Container(
        [
            html.H1("Acesso indisponível", className="mb-3"),
            html.P(
                "Este dashboard não está disponível no momento. "
                "Procure quem é responsável pela operação pra "
                "reabilitar o link.",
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
        var ab = document.querySelector('#rastreadores-tabs .nav-link');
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
        if (!window._tv_rastreadores_installed) {
            window._tv_rastreadores_installed = true;
            document.addEventListener('keydown', function(e) {
                if (e.key !== 'Escape') return;
                if (!document.body.classList.contains('tv-mode-active')) return;
                var ab = document.querySelector('#rastreadores-tabs .nav-link');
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
                var el = document.getElementById('rastreadores-tv-relogio');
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
            // O tv-mode liga overflow:hidden e CONGELA o scroll onde
            // estava (a aba Dashboards é longa por causa do mapa). Sem
            // isso, a barra do topo com o botão "Voltar" fica acima da
            // área visível e não dá pra rolar de volta. Força o topo
            // agora e de novo após o fullscreen/reflow.
            function _topo() {
                window.scrollTo(0, 0);
                document.documentElement.scrollTop = 0;
                document.body.scrollTop = 0;
            }
            _topo();
            if (!document.fullscreenElement) {
                var el = document.documentElement;
                if (el.requestFullscreen) el.requestFullscreen().catch(function(){});
            }
            [50, 150, 400, 800].forEach(function(d) {
                setTimeout(function() {
                    _topo();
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
            html.H1("Operação Rastreadores não encontrada"), className="py-5"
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

    kpis = _kpis(df)
    defs = _figuras(df)
    mapa_fig = _fig_mapa(df)
    comp_fig = _comparativo_placas(df)

    opcoes_tv = [{"label": l, "value": v} for l, v in _catalogo_tv(defs)]
    filtros = html.Div(
        [
            _filtros_controls(df, opcoes_tv),
            html.Div(
                _periodo_info(df),
                id=f"{PREFIX}-periodo-info",
                className="periodo-resumo mt-3",
            ),
            # Foco (cross-filter): store do foco ativo + chip "Foco: valor ✕".
            dcc.Store(id=f"{PREFIX}-xfilter", data=None),
            html.Div(id=f"{PREFIX}-xfilter-info", className="op-xfilter-info mt-2"),
        ]
    )

    # Mesmo padrão das outras operações (base_operacao): botões de
    # exportar CSV e PDF no cabeçalho.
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
                    _view_dashboards(defs, mapa_fig, comp_fig),
                    id=f"{PREFIX}-graficos",
                ),
                tabela=html.Div(
                    [
                        _seletor_planilha(dashboard),
                        html.Div(_tabela(df), id=f"{PREFIX}-tabela-wrap"),
                    ]
                ),
                visualizacao=html.Div(
                    _tv_view(defs, kpis, mapa_fig, comp_fig),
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

# A aba Dados é independente dos filtros: ela mostra a planilha crua
# escolhida no seletor (callback _trocar_aba). Os filtros (período/
# localização/temperatura) só fazem sentido na planilha operacional e
# alimentam KPIs/gráficos/Visualização — não a tabela.
@callback(
    Output(f"{PREFIX}-kpis", "children"),
    Output(f"{PREFIX}-graficos", "children"),
    Output(f"{PREFIX}-tv", "children"),
    Output(f"{PREFIX}-periodo-info", "children"),
    Input(f"{PREFIX}-f-placa", "value"),
    Input(f"{PREFIX}-f-datas", "start_date"),
    Input(f"{PREFIX}-f-datas", "end_date"),
    Input(f"{PREFIX}-f-cidade", "value"),
    Input(f"{PREFIX}-f-temp", "value"),
    Input(f"{PREFIX}-f-graf", "value"),
    Input(f"{PREFIX}-f-graf-tv", "value"),
    Input(f"{PREFIX}-xfilter", "data"),
    prevent_initial_call=True,
)
def _aplicar(placa, start, end, cidades, temp_status, graf, graf_tv, xfilter):
    df = _dados()
    if df is None:
        return (dash.no_update,) * 4
    fdf = _aplicar_filtros(df, start, end, cidades, temp_status, placa)
    kpis = _kpis(fdf)
    defs = _figuras(fdf)
    mapa_fig = _fig_mapa(fdf)
    comp_fig = _comparativo_placas(fdf)
    # Foco (cross-filter): afeta SÓ os gráficos da aba Dashboards. KPIs, TV,
    # mapa e comparativo usam o df sem foco. Só refaz as figuras se há foco
    # (clique) — filtro normal não paga o custo de montar tudo 2x.
    if xfilter:
        defs_dash = _figuras(_aplicar_foco(fdf, xfilter))
        mapa_dash = _fig_mapa(_aplicar_foco(fdf, xfilter))
    else:
        defs_dash, mapa_dash = defs, mapa_fig
    return (
        _render_kpis(kpis),
        _view_dashboards(defs_dash, mapa_dash, comp_fig, selecionados=graf),
        _tv_view(defs, kpis, mapa_fig, comp_fig, selecionados=graf_tv),
        _periodo_info(fdf),
    )


# ----- Foco (cross-filter): clicar numa coluna foca os gráficos -----
# Clientside: lê kind/orientação do id do gráfico e extrai o valor do ponto.
# Pra "Cidades" (barra horizontal) usa o hovertext (cidade COMPLETA), já que o
# rótulo da barra vem truncado. Clicar de novo na mesma categoria limpa
# (toggle); o chip ✕ também limpa.
clientside_callback(
    """
    function(clicks, atual) {
        const dc = window.dash_clientside;
        const tg = dc.callback_context.triggered;
        if (!tg || !tg.length || !tg[0].value) return dc.no_update;
        const click = tg[0].value;
        const pid = tg[0].prop_id;
        let id;
        try { id = JSON.parse(pid.slice(0, pid.lastIndexOf('.'))); }
        catch (e) { return dc.no_update; }
        const pt = (click.points || [{}])[0];
        let valor;
        if (pt.hovertext !== undefined && pt.hovertext !== null) valor = pt.hovertext;
        else if (id.orient === 'barh') valor = pt.y;
        else valor = pt.x;
        if (valor === undefined || valor === null) return dc.no_update;
        valor = String(valor);
        if (atual && atual.kind === id.kind && String(atual.valor) === valor) {
            return null;
        }
        return {kind: id.kind, valor: valor};
    }
    """,
    Output(f"{PREFIX}-xfilter", "data", allow_duplicate=True),
    Input({"type": f"{PREFIX}-xfgraf", "index": ALL, "kind": ALL,
           "orient": ALL}, "clickData"),
    State(f"{PREFIX}-xfilter", "data"),
    prevent_initial_call=True,
)


@callback(
    Output(f"{PREFIX}-xfilter-info", "children"),
    Input(f"{PREFIX}-xfilter", "data"),
)
def _xfilter_chip(xf):
    if not xf:
        return None
    return dbc.Button(
        [
            html.I(className="bi bi-funnel-fill me-2"),
            f"Foco: {xf.get('valor')}",
            html.I(className="bi bi-x-lg ms-2"),
        ],
        id=f"{PREFIX}-xfilter-clear",
        color="secondary",
        outline=True,
        size="sm",
        title="Clique para limpar o foco",
    )


@callback(
    Output(f"{PREFIX}-xfilter", "data", allow_duplicate=True),
    Input(f"{PREFIX}-xfilter-clear", "n_clicks"),
    prevent_initial_call=True,
)
def _xfilter_limpar(n):
    return None if n else dash.no_update


@callback(
    Output(f"{PREFIX}-tabela-wrap", "children"),
    Input(f"{PREFIX}-aba-seletor", "value"),
    prevent_initial_call=True,
)
def _trocar_aba(aba):
    if not aba:
        return dash.no_update
    df_aba = _dados(sheet=aba)
    if df_aba is None:
        return dbc.Alert(
            "Sem dados para esta planilha.", color="warning", className="mb-0"
        )
    return _tabela(df_aba)


@callback(
    Output(f"{PREFIX}-f-placa", "value"),
    Output(f"{PREFIX}-f-datas", "start_date"),
    Output(f"{PREFIX}-f-datas", "end_date"),
    Output(f"{PREFIX}-f-cidade", "value"),
    Output(f"{PREFIX}-f-temp", "value"),
    Input(f"{PREFIX}-f-limpar", "n_clicks"),
    prevent_initial_call=True,
)
def _limpar(_n):
    df = _dados()
    dmin, dmax = _periodo_data(df) if df is not None else (None, None)
    return PLACA_TODAS, dmin, dmax, [], "todos"


# ============================================
# Exportar CSV / PDF (mesmo padrão de base_operacao)
# ============================================

# Botão "Atualizar agora": invalida cache global e força reload do browser
# via clientside_callback abaixo. Mesma estratégia das ops da factory.
@callback(
    Output(f"{PREFIX}-refresh-trigger", "data"),
    Input(f"{PREFIX}-refresh-btn", "n_clicks"),
    State(f"{PREFIX}-refresh-trigger", "data"),
    prevent_initial_call=True,
)
def _atualizar_dados(_n, token):
    cache.invalidar()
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
    State(f"{PREFIX}-f-placa", "value"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-cidade", "value"),
    State(f"{PREFIX}-f-temp", "value"),
    prevent_initial_call=True,
)
def _exportar_excel(_n, placa, start, end, cidades, temp_status):
    df = _dados()
    if df is None:
        return None
    # Agora RESPEITA os filtros da tela (antes exportava a base inteira) e
    # sai em .xlsx padrão (data/excel_export), igual às demais operações.
    fdf = _aplicar_filtros(df, start, end, cidades, temp_status, placa)
    dmin, dmax = _periodo_data(fdf)
    return dcc.send_bytes(
        to_xlsx_bytes(fdf),
        filename=nome_arquivo("rastreadores", dmin, dmax),
    )


@callback(
    Output(f"{PREFIX}-pdf-download", "data"),
    Input(f"{PREFIX}-pdf-btn", "n_clicks"),
    State(f"{PREFIX}-f-placa", "value"),
    State(f"{PREFIX}-f-datas", "start_date"),
    State(f"{PREFIX}-f-datas", "end_date"),
    State(f"{PREFIX}-f-cidade", "value"),
    State(f"{PREFIX}-f-temp", "value"),
    # Desabilita o botão e mostra "Gerando..." enquanto o PDF é gerado.
    running=running_pdf(f"{PREFIX}-pdf"),
    prevent_initial_call=True,
)
def _exportar_pdf(_n, placa, start, end, cidades, temp_status):
    df = _dados()
    if df is None:
        return None
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    fdf = _aplicar_filtros(df, start, end, cidades, temp_status, placa)
    # Os 4 gráficos + o comparativo por placa. O mapa fica de fora:
    # Scattermap não exporta p/ PNG estático (as outras ops também só
    # levam barras/linhas ao PDF).
    figuras = [(titulo, fig) for titulo, _leg, fig, _cid in _figuras(fdf)]
    figuras.append(("Comparativo por placa", _comparativo_placas(fdf)))
    dmin, dmax = _periodo_data(fdf)
    periodo = (dmin, dmax) if (dmin and dmax) else None
    pdf_bytes = gerar_pdf_dashboard(
        dashboard=dashboard,
        df=fdf,
        figuras=figuras,
        kpis=_kpis(fdf),
        periodo=periodo,
        # Gráficos densos (séries de muitos dias + subplots do comparativo)
        # ficavam minúsculos no 2-up. 1 por linha = largura cheia, legível.
        figuras_por_linha=1,
    )
    return dcc.send_bytes(pdf_bytes, filename="rastreadores.pdf")
