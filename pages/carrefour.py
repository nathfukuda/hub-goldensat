"""Operação Carrefour — acionamentos + iscas (frota rastreada).

Operação de CÓDIGO (não declarativa): tem mapa de calor geográfico e SLA
calculado dos horários, que a factory declarativa não faz. Rota ESTÁTICA
`/dashboards/carrefour` (order=10, precede a dinâmica /dashboards/<id>).

Duas bases, geradas por scripts/etl_carrefour.py a partir dos Excel crus
(Desktop\\Carrefour):

  data/raw/carrefour_acionamentos.csv  — 1 linha = 1 acionamento (RJ+SP), com
      origem/destino (rotas), horários e SLA (solic→início), km.
  data/raw/carrefour_iscas.csv         — 1 linha = 1 dispositivo, lat/long reais
      (frota Carrefour). É o "mapa de calor das regiões" que o cliente pediu:
      as iscas estão nos veículos, então o GPS delas = onde a operação concentra.

O que o cliente pediu (WhatsApp) e onde está atendido:
  • acionamentos por mês/ano ....... _fig_acionamentos_mes
  • SLA de acionamento ............. KPI "SLA médio" + _fig_sla_faixas
  • rotas percorridas .............. _fig_top_rotas / _fig_top_origens/destinos
  • rota mais perigosa (+ acion.) .. _fig_top_rotas (intensidade = volume)
  • mapa de calor das regiões ...... _mapa_iscas (densidade sobre GPS real)
  • iscas: quantidade no GRID ...... KPI "Iscas no GRID"
  • iscas: performance ............. _fig_iscas_estoque + recência de GPS

Espelha o star schema de models.py (Viagem = acionamento, PosicaoGps = isca);
enquanto o banco não entra, lê os CSVs. Os códigos de local (CAL, VVS…) sobem
pro mapa quando o de-para (data/carrefour_locais.csv) for preenchido.

A string "register_page" precisa aparecer no arquivo para o scanner do Dash.
"""

import re
import unicodedata
from datetime import date
from pathlib import Path

import dash
from dash import (ALL, Input, Output, State, callback, clientside_callback,
                  dash_table, dcc, html)
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from components.page_layout import PageLayout
from components.kpi_card import KPICard
from components.periodo_filter import PRESETS, get_date_range
from components.exportar_excel import BotaoExportarExcel
from data.excel_export import to_xlsx_bytes, nome_arquivo
from pages.base_operacao import (
    _JS_FULLSCREEN, _JS_TV_MODE, _JS_VOLTAR,
    _TV_POR_PAGINA, _TV_ROTACAO_SEGUNDOS,
    _tv_nav, tv_chart_card,
)
from data import page_data
from data.schema import KPI
from auth import cliente_autenticado, is_admin


dash.register_page(
    __name__,
    path="/dashboards/carrefour",
    name="Carrefour",
    order=10,
)

DASHBOARD_ID = "carrefour"
PREFIX = "carrefour"

# Paleta (convenção do Hub: azul = operação/rota; verde/âmbar/vermelho = status,
# sempre com rótulo+ícone). Azul Carrefour da logo; vermelho Carrefour para
# INTENSIDADE de risco (rota mais perigosa = mais acionamentos = mais vermelho).
COR_CARREFOUR = "#004E9F"   # azul — cor da operação (barras/mapa/base)
COR_ACENTO = "#E30613"      # vermelho Carrefour — perigo/intensidade
COR_OK = "#16A34A"          # verde — SLA rápido / positivo
COR_WARN = "#D97706"        # âmbar — atenção (SLA médio)
COR_CRIT = "#DC2626"        # vermelho — alerta (SLA lento)

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
# carrefour.csv é a fonte canônica (FileDataSource: id->data/raw/{id}.csv), então
# Saúde das Fontes e o KPI do card leem o mesmo arquivo que a página.
ARQ_ACION = RAW_DIR / "carrefour.csv"
ARQ_ISCAS = RAW_DIR / "carrefour_iscas.csv"

_DATE_COL = "data"


# ============================================
# Carregamento
# ============================================

def _carregar_acionamentos() -> pd.DataFrame:
    if not ARQ_ACION.is_file():
        return pd.DataFrame()
    df = pd.read_csv(ARQ_ACION, encoding="utf-8-sig")
    if "data" in df.columns:
        df["data"] = pd.to_datetime(df["data"], errors="coerce")
    if "sla_min" in df.columns:
        df["sla_min"] = pd.to_numeric(df["sla_min"], errors="coerce")
    if "km_total" in df.columns:
        df["km_total"] = pd.to_numeric(df["km_total"], errors="coerce")
    # limpa vazios de origem/destino ("nan", "", "-")
    for c in ("origem", "destino", "agente", "motorista"):
        if c in df.columns:
            s = df[c].astype(str).str.strip()
            df[c] = s.where(~s.str.lower().isin(["", "nan", "-", "none"]), other=pd.NA)
    return df


def _carregar_iscas() -> pd.DataFrame:
    if not ARQ_ISCAS.is_file():
        return pd.DataFrame()
    df = pd.read_csv(ARQ_ISCAS, encoding="utf-8-sig")
    for c in ("latitude", "longitude"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    if "data_gps" in df.columns:
        df["data_gps"] = pd.to_datetime(df["data_gps"], errors="coerce")
    return df


# ============================================
# Helpers visuais (mesmas convenções do restante do Hub)
# ============================================
_FONT = ("Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
         "'Helvetica Neue', Arial, sans-serif")
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"
_CINZA = "#ADB5BD"


def _formatar_num(n) -> str:
    try:
        return f"{int(round(float(n))):,}".replace(",", ".")
    except (ValueError, TypeError):
        return "—"


def _estilo(fig: go.Figure, *, horizontal: bool = False) -> go.Figure:
    fig.update_layout(
        autosize=True, margin=dict(l=48, r=24, t=16, b=40),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        hoverlabel=dict(bgcolor="white", bordercolor=COR_CARREFOUR,
                        font=dict(family=_FONT, size=12, color="#212529")),
        showlegend=False,
    )
    fig.update_traces(marker_cornerradius=5, selector=dict(type="bar"))
    if horizontal:
        fig.update_yaxes(showgrid=False, automargin=True)
        fig.update_xaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    else:
        fig.update_xaxes(showgrid=False, showline=True, linecolor=_AXIS, zeroline=False)
        fig.update_yaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False)
    return fig


def _fig_vazia(msg: str = "Sem dados para exibir.") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False,
                       font=dict(family=_FONT, size=13, color=_CINZA))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    fig.update_layout(margin=dict(l=8, r=8, t=8, b=8),
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
    return fig


def _graph(fig: go.Figure, gid: str, altura: int = 320) -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": f"{altura}px"},
        config={
            "displaylogo": False, "displayModeBar": "hover",
            "modeBarButtonsToRemove": [
                "zoom2d", "pan2d", "select2d", "lasso2d",
                "zoomIn2d", "zoomOut2d", "autoScale2d", "resetScale2d",
            ],
            "responsive": True,
        },
    )


def _card_grafico(titulo: str, graph: dcc.Graph, sub: str = "") -> dbc.Card:
    cabec = [html.Div(titulo, className="fw-semibold mb-2")]
    if sub:
        cabec = [html.Div(titulo, className="fw-semibold"),
                 html.Div(sub, className="text-muted small mb-2")]
    return dbc.Card(dbc.CardBody(cabec + [graph]), className="h-100 shadow-sm")


def _sub_header(icone: str, texto: str) -> html.Div:
    return html.Div(
        [html.I(className=f"bi {icone} me-2"), texto],
        className="text-muted small text-uppercase fw-semibold mb-2 mt-1",
        style={"letterSpacing": "0.04em"},
    )


def _rotulo(s) -> str:
    """Texto de eixo enxuto (colapsa espaços, título)."""
    return " ".join(str(s).split())


# ============================================
# KPIs
# ============================================

def _kpis_acionamentos(df: pd.DataFrame) -> "dict[tuple, list[KPI]]":
    """KPIs do dashboard de ACIONAMENTOS (volume, rotas, SLA)."""
    total = len(df)
    rotas = 0
    if {"origem", "destino"}.issubset(df.columns):
        rotas = df.dropna(subset=["origem", "destino"]).groupby(
            ["origem", "destino"]).ngroups
    destinos = int(df["destino"].nunique()) if "destino" in df.columns else 0
    motoristas = int(df["motorista"].nunique()) if "motorista" in df.columns else 0
    km = df["km_total"].sum() if "km_total" in df.columns else 0
    dias = int(df["data"].dt.date.nunique()) if "data" in df.columns and total else 0

    sla = df["sla_min"].dropna() if "sla_min" in df.columns else pd.Series(dtype=float)
    sla_med = int(round(sla.mean())) if len(sla) else None
    sla_rapido = int((sla <= 30).sum()) if len(sla) else 0
    pct_rapido = round(100 * sla_rapido / len(sla)) if len(sla) else 0

    operacao = [
        KPI(label="Acionamentos", valor=_formatar_num(total),
            icone="bi-broadcast-pin", cor=COR_CARREFOUR),
        KPI(label="Rotas distintas", valor=_formatar_num(rotas),
            icone="bi-signpost-split", cor=COR_CARREFOUR),
        KPI(label="Regiões (destinos)", valor=_formatar_num(destinos),
            icone="bi-geo-alt", cor=COR_CARREFOUR),
        KPI(label="Motoristas", valor=_formatar_num(motoristas),
            icone="bi-person-badge", cor=COR_CARREFOUR),
        KPI(label="Km total", valor=_formatar_num(km),
            icone="bi-speedometer", cor=COR_CARREFOUR),
        KPI(label="Dias operados", valor=_formatar_num(dias),
            icone="bi-calendar-check", cor=COR_CARREFOUR),
    ]
    cor_sla = COR_OK if (sla_med or 0) <= 45 else (COR_WARN if (sla_med or 0) <= 90 else COR_CRIT)
    sla_grp = [
        KPI(label="SLA médio (solic.→início)",
            valor=(f"{sla_med} min" if sla_med is not None else "—"),
            icone="bi-stopwatch", cor=cor_sla),
        KPI(label="Acionamentos rápidos (≤30 min)", valor=f"{pct_rapido}%",
            icone="bi-lightning-charge", cor=COR_OK),
    ]
    return {
        ("Operação", "bi-diagram-3"): operacao,
        ("SLA de acionamento", "bi-speedometer2"): sla_grp,
    }


# Divisão do parque por tipo de dispositivo (coluna `fonte` do ETL):
#   NOVO  = planilha "Carrefour Novo"       → ISCAS (de fato)
#   RASTREADOR = planilha "Carrefour Rastreador" (frota) → RASTREADORES
def _iscas_novo(iscas: pd.DataFrame) -> pd.DataFrame:
    return iscas[iscas["fonte"] == "NOVO"] if "fonte" in iscas.columns else iscas.iloc[0:0]


def _iscas_rastreador(iscas: pd.DataFrame) -> pd.DataFrame:
    return iscas[iscas["fonte"] == "RASTREADOR"] if "fonte" in iscas.columns else iscas.iloc[0:0]


def _kpis_dispositivo(df: pd.DataFrame, disp: pd.DataFrame,
                      rotulo: str, sing: str) -> "dict[tuple, list[KPI]]":
    """KPIs de um parque de dispositivos (iscas OU rastreadores): tamanho no
    GRID, saúde do rastreamento (recência do GPS) e cobertura nos acionamentos."""
    grid = len(disp)
    reportando = paradas = 0
    if "data_gps" in disp.columns and not disp.empty:
        dg = pd.to_datetime(disp["data_gps"], errors="coerce").dropna()
        if len(dg):
            dias = (pd.Timestamp.now().normalize() - dg.dt.normalize()).dt.days
            reportando = int((dias <= 7).sum())
            paradas = int((dias > 30).sum())
    com = 0
    placas = _placas_com_isca(disp)
    if placas and "placa_mot" in df.columns:
        com = int(df["placa_mot"].map(_placa_norm).isin(placas).sum())

    grupo = [
        KPI(label=f"{rotulo} no GRID", valor=_formatar_num(grid),
            icone="bi-cpu", cor=COR_CARREFOUR),
        KPI(label="Reportando (≤7 dias)", valor=_formatar_num(reportando),
            icone="bi-broadcast", cor=COR_OK),
        KPI(label="Paradas (>30 dias)", valor=_formatar_num(paradas),
            icone="bi-exclamation-triangle", cor=COR_CRIT,
            marker_cor=COR_CRIT if paradas > 0 else None, marker_alarm=paradas > 0),
        KPI(label=f"Acionamentos com {sing}", valor=_formatar_num(com),
            icone="bi-geo-fill", cor=COR_CARREFOUR),
    ]
    return {(rotulo, "bi-cpu"): grupo}


def _kpi_grupos(grupos: "dict[tuple, list[KPI]]") -> html.Div:
    blocos = []
    for (titulo, icone), kpis in grupos.items():
        blocos.append(_sub_header(icone, titulo))
        blocos.append(dbc.Row(
            [dbc.Col(KPICard(k), lg=3, md=4, sm=6, className="mb-3") for k in kpis],
            className="g-3 mb-1",
        ))
    return html.Div(blocos, className="mb-2")


# ============================================
# Gráficos — acionamentos
# ============================================
_MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]


def _fig_acionamentos_mes(df: pd.DataFrame) -> go.Figure:
    """Acionamentos por mês (quantidade/mês/ano)."""
    if "data" not in df.columns or df["data"].isna().all():
        return _fig_vazia()
    s = df.dropna(subset=["data"]).copy()
    s["_m"] = s["data"].dt.to_period("M")
    cont = s.groupby("_m").size().sort_index()
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in cont.index]
    vals = list(cont.values)
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_CARREFOUR,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_sla_faixas(df: pd.DataFrame) -> go.Figure:
    """Distribuição do SLA de acionamento (solic.→início) em faixas de semáforo."""
    if "sla_min" not in df.columns:
        return _fig_vazia()
    sla = df["sla_min"].dropna()
    if sla.empty:
        return _fig_vazia("Sem horários para calcular SLA.")
    labels = ["≤ 30 min", "31–60 min", "61–120 min", "> 120 min"]
    vals = [
        int((sla <= 30).sum()),
        int(((sla > 30) & (sla <= 60)).sum()),
        int(((sla > 60) & (sla <= 120)).sum()),
        int((sla > 120).sum()),
    ]
    cores = [COR_OK, "#84CC16", COR_WARN, COR_CRIT]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=cores,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_top_rotas(df: pd.DataFrame, top: int = 12) -> go.Figure:
    """Top rotas (origem → destino) por nº de acionamentos. Cor por intensidade
    (mais acionamentos = mais vermelho = maior volume, não risco por viagem)."""
    if not {"origem", "destino"}.issubset(df.columns):
        return _fig_vazia()
    sub = df.dropna(subset=["origem", "destino"]).copy()
    if sub.empty:
        return _fig_vazia("Sem rotas informadas.")
    sub["_rota"] = sub["origem"].map(_rotulo) + "  →  " + sub["destino"].map(_rotulo)
    cont = sub["_rota"].value_counts().head(top)
    labels = list(cont.index)[::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h",
        marker=dict(color=vals, colorscale=[[0, "#FCA5A5"], [1, COR_ACENTO]],
                    showscale=False),
        text=vals, textposition="auto",
        hovertemplate="%{y}<br>%{x} acionamentos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _fold(s) -> str:
    """Chave sem acento/maiúscula/espaços colapsados — funde variações de grafia
    (SAMS NITERÓI vs SAMS NITEROI viram o mesmo destino)."""
    s = " ".join(str(s).split())
    s = "".join(c for c in unicodedata.normalize("NFD", s)
                if unicodedata.category(c) != "Mn")
    return s.upper()


def _fig_top_coluna(df: pd.DataFrame, col: str, vazio: str, top: int = 12) -> go.Figure:
    """Ranking horizontal genérico de uma coluna (destino/origem/agente…)."""
    if col not in df.columns:
        return _fig_vazia()
    sub = df.dropna(subset=[col])
    if sub.empty:
        return _fig_vazia(vazio)
    cont = sub[col].map(_rotulo).value_counts().head(top)
    labels = list(cont.index)[::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_CARREFOUR,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} acionamentos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _fig_sla_mes(df: pd.DataFrame) -> go.Figure:
    """SLA médio de acionamento (solic.→início) por mês — tendência do tempo de
    resposta. Linha com a faixa-alvo de 45 min como referência."""
    if "data" not in df.columns or "sla_min" not in df.columns:
        return _fig_vazia()
    s = df.dropna(subset=["data", "sla_min"]).copy()
    if s.empty:
        return _fig_vazia("Sem horários para calcular SLA.")
    s["_m"] = s["data"].dt.to_period("M")
    med = s.groupby("_m")["sla_min"].mean().sort_index()
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in med.index]
    vals = [round(v) for v in med.values]
    fig = go.Figure(go.Scatter(
        x=labels, y=vals, mode="lines+markers+text",
        line=dict(color=COR_CARREFOUR, width=3),
        marker=dict(size=7, color=COR_CARREFOUR),
        text=[f"{v}" for v in vals], textposition="top center",
        hovertemplate="%{x}: %{y} min<extra></extra>",
    ))
    fig.add_hline(y=45, line_dash="dot", line_color=COR_OK,
                  annotation_text="alvo 45 min", annotation_position="bottom right",
                  annotation_font_color=COR_OK)
    fig.update_yaxes(rangemode="tozero", title_text="min")
    return _estilo(fig)


def _hhmm_para_min(serie: pd.Series) -> pd.Series:
    """Coluna de horário "HH:MM" (texto) → minutos desde 00:00."""
    t = pd.to_datetime(serie.astype(str).str.slice(0, 5), format="%H:%M", errors="coerce")
    return t.dt.hour * 60 + t.dt.minute


def _fig_duracao_faixas(df: pd.DataFrame) -> go.Figure:
    """Duração do acompanhamento (início→fim) distribuída em faixas de tempo.
    Sem semáforo: acompanhamento mais longo não é necessariamente pior (depende
    da rota) — é só o perfil de quanto tempo a operação fica em campo."""
    if not {"h_inicial", "h_final"}.issubset(df.columns):
        return _fig_vazia()
    dur = _hhmm_para_min(df["h_final"]) - _hhmm_para_min(df["h_inicial"])
    dur = dur[(dur >= 0) & (dur <= 1440)]
    if dur.empty:
        return _fig_vazia("Sem horários para calcular a duração.")
    labels = ["Até 1h", "1–2h", "2–3h", "Mais de 3h"]
    vals = [
        int((dur <= 60).sum()),
        int(((dur > 60) & (dur <= 120)).sum()),
        int(((dur > 120) & (dur <= 180)).sum()),
        int((dur > 180).sum()),
    ]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_CARREFOUR,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_hora_dia(df: pd.DataFrame) -> go.Figure:
    """Acionamentos por horário do dia (hora da solicitação).

    Substitui o gráfico por dia da semana: é uma distribuição intradiária simples
    e direta ("a demanda concentra no começo da manhã, pico às 6h"), fácil de
    explicar e sem o efeito cíclico que confundia ao lado do gráfico "por mês"."""
    if "h_solic" not in df.columns:
        return _fig_vazia()
    h = pd.to_numeric(df["h_solic"].astype(str).str.slice(0, 2), errors="coerce").dropna()
    h = h[(h >= 0) & (h <= 23)].astype(int)
    if h.empty:
        return _fig_vazia("Sem horário de solicitação.")
    cont = h.value_counts()
    lo, hi = int(h.min()), int(h.max())
    horas = list(range(lo, hi + 1))
    vals = [int(cont.get(x, 0)) for x in horas]
    labels = [f"{x:02d}h" for x in horas]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_CARREFOUR,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


# ============================================
# Gráficos — iscas
# ============================================

def _placa_norm(s) -> str:
    """Placa comparável (sem hífen/espaço, maiúscula) — pra casar iscas×acion."""
    return str(s).upper().replace("-", "").replace(" ", "").strip()


def _placas_com_isca(iscas: pd.DataFrame) -> set:
    if iscas.empty or "placa" not in iscas.columns:
        return set()
    return {_placa_norm(p) for p in iscas["placa"].dropna() if _placa_norm(p) not in ("", "NAN")}


def _fig_rotas_com_iscas(df: pd.DataFrame, iscas: pd.DataFrame, top: int = 12) -> go.Figure:
    """Rotas que mais rodam com veículo rastreado (placa do motorista bate com
    uma isca). Cobertura parcial — só os acionamentos cujo veículo tem isca."""
    placas = _placas_com_isca(iscas)
    if not placas or "placa_mot" not in df.columns or not {"origem", "destino"}.issubset(df.columns):
        return _fig_vazia("Sem cruzamento placa × isca.")
    sub = df.dropna(subset=["origem", "destino"]).copy()
    sub = sub[sub["placa_mot"].map(_placa_norm).isin(placas)]
    if sub.empty:
        return _fig_vazia("Nenhum acionamento com veículo rastreado.")
    sub["_rota"] = sub["origem"].map(_rotulo) + "  →  " + sub["destino"].map(_rotulo)
    cont = sub["_rota"].value_counts().head(top)
    labels = list(cont.index)[::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color="#0EA5A0",
        text=vals, textposition="auto",
        hovertemplate="%{y}<br>%{x} acionamentos com isca<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _fig_cobertura_isca_mes(df: pd.DataFrame, iscas: pd.DataFrame) -> go.Figure:
    """% de acionamentos com veículo rastreado (isca) por mês — adoção do
    rastreamento ao longo do tempo. Cruza a placa do motorista com as iscas."""
    placas = _placas_com_isca(iscas)
    if not placas or "data" not in df.columns or "placa_mot" not in df.columns:
        return _fig_vazia("Sem cruzamento placa × isca.")
    s = df.dropna(subset=["data"]).copy()
    s["_isca"] = s["placa_mot"].map(_placa_norm).isin(placas)
    s["_m"] = s["data"].dt.to_period("M")
    g = s.groupby("_m").agg(total=("_isca", "size"), com=("_isca", "sum")).sort_index()
    if g.empty:
        return _fig_vazia("Sem dados no período.")
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in g.index]
    pct = [round(100 * c / t) if t else 0 for c, t in zip(g["com"], g["total"])]
    fig = go.Figure(go.Scatter(
        x=labels, y=pct, mode="lines+markers+text",
        line=dict(color=COR_CARREFOUR, width=3),
        marker=dict(size=7, color=COR_CARREFOUR),
        text=[f"{v}%" for v in pct], textposition="top center",
        customdata=list(zip(g["com"].astype(int), g["total"].astype(int))),
        hovertemplate="%{x}: %{y}% (%{customdata[0]} de %{customdata[1]})<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero", ticksuffix="%")
    return _estilo(fig)


def _fig_disp_mais_acionados(df: pd.DataFrame, disp: pd.DataFrame, top: int = 12) -> go.Figure:
    """Dispositivos (placa) que mais aparecem nos acionamentos — os veículos que
    mais trabalham. Cruza a placa do dispositivo com a placa do motorista."""
    placas = _placas_com_isca(disp)
    if not placas or "placa_mot" not in df.columns:
        return _fig_vazia("Sem cruzamento placa × dispositivo.")
    mapa = {_placa_norm(p): _rotulo(p)
            for p in disp.get("placa", pd.Series(dtype=str)).dropna()}
    s = df.copy()
    s["_p"] = s["placa_mot"].map(_placa_norm)
    s = s[s["_p"].isin(placas)]
    if s.empty:
        return _fig_vazia("Nenhum acionamento com esses dispositivos.")
    cont = s["_p"].value_counts().head(top)
    labels = [mapa.get(p, p) for p in cont.index][::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_CARREFOUR,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} acionamentos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _fig_mes_ultimo_sinal(disp: pd.DataFrame) -> go.Figure:
    """Distribuição das iscas pelo MÊS do último sinal de GPS — mostra quando o
    parque foi ficando em silêncio. Timeline contínua (meses sem sinal = 0)."""
    if disp.empty or "data_gps" not in disp.columns:
        return _fig_vazia("Sem data de GPS.")
    g = pd.to_datetime(disp["data_gps"], errors="coerce").dropna()
    if g.empty:
        return _fig_vazia("Sem data de GPS válida.")
    per = g.dt.to_period("M")
    rng = pd.period_range(per.min(), per.max(), freq="M")
    cont = per.value_counts().reindex(rng, fill_value=0).sort_index()
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in cont.index]
    vals = [int(v) for v in cont.values]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_CARREFOUR,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} iscas (último sinal)<extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_disp_por_uf(disp: pd.DataFrame) -> go.Figure:
    """Distribuição dos dispositivos por estado (UF do endereço) — usado na aba
    iscas, cujos dispositivos não cruzam com os acionamentos (lote separado)."""
    if disp.empty or "endereco" not in disp.columns:
        return _fig_vazia("Sem endereço.")
    uf = disp["endereco"].map(_uf_endereco).fillna("—")
    cont = uf.value_counts()
    if cont.empty:
        return _fig_vazia("Sem UF identificável.")
    labels = list(cont.index)[::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_CARREFOUR,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} dispositivos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _fig_ultima_comunicacao(disp: pd.DataFrame, top: int = 15) -> go.Figure:
    """Dias desde o último GPS, por dispositivo (pior no topo). Semáforo:
    verde ≤7d, âmbar ≤30d, vermelho acima — expõe iscas paradas/possivelmente
    perdidas. Rótulo = placa (o nome costuma vir vazio nesse lote)."""
    if disp.empty or "data_gps" not in disp.columns:
        return _fig_vazia("Sem data de GPS.")
    d = disp.copy()
    d["_g"] = pd.to_datetime(d["data_gps"], errors="coerce")
    d = d.dropna(subset=["_g"])
    if d.empty:
        return _fig_vazia("Sem data de GPS válida.")
    d["_dias"] = (pd.Timestamp.now().normalize() - d["_g"].dt.normalize()).dt.days
    d = d.sort_values("_dias", ascending=False).head(top).iloc[::-1]
    labels = [_rotulo(p) for p in d.get("placa", pd.Series(["—"] * len(d)))]
    vals = [int(x) for x in d["_dias"]]
    cores = [COR_OK if v <= 7 else (COR_WARN if v <= 30 else COR_CRIT) for v in vals]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=cores,
        text=[f"{v}d" for v in vals], textposition="auto",
        hovertemplate="%{y}: %{x} dias desde o último GPS<extra></extra>",
    ))
    fig.update_xaxes(title_text="dias")
    return _estilo(fig, horizontal=True)


# ============================================
# Mapa de calor — GPS das iscas (concentração geográfica da operação)
# ============================================

def _zoom_para_span(span: float) -> float:
    """Zoom mapbox aproximado que cabe um span (em graus) de lat/long."""
    import math
    if span <= 0:
        return 6.0
    z = math.log2(360.0 / span) - 0.5
    return max(3.0, min(10.0, z))


def _mapa_iscas(iscas: pd.DataFrame):
    """Densidade sobre o GPS real das iscas (mapa de calor das regiões) +
    marcadores por dispositivo. Retorna (figura, n_pontos)."""
    if iscas.empty or not {"latitude", "longitude"}.issubset(iscas.columns):
        return _fig_vazia("Sem coordenadas de iscas."), 0
    g = iscas.dropna(subset=["latitude", "longitude"])
    g = g[(g["latitude"].between(-34, 6)) & (g["longitude"].between(-74, -30))]
    if g.empty:
        return _fig_vazia("Sem coordenadas válidas."), 0

    lat, lon = g["latitude"], g["longitude"]
    clat, clon = float(lat.mean()), float(lon.mean())
    span = max(lat.max() - lat.min(), lon.max() - lon.min(), 0.5)
    zoom = _zoom_para_span(span)

    nomes = g["nome"] if "nome" in g.columns else g.get("placa", pd.Series([""] * len(g)))
    placas = g["placa"] if "placa" in g.columns else pd.Series([""] * len(g))
    htext = [f"{_rotulo(n)}<br>Placa: {_rotulo(p)}" for n, p in zip(nomes, placas)]

    fig = go.Figure()
    # 1) Camada de calor (densidade) — vermelho onde concentra.
    fig.add_trace(go.Densitymapbox(
        lat=lat, lon=lon, radius=30, showscale=False,
        colorscale=[[0, "rgba(0,78,159,0)"], [0.35, "rgba(0,78,159,0.55)"],
                    [0.7, "rgba(217,119,6,0.75)"], [1, COR_ACENTO]],
        hoverinfo="skip",
    ))
    # 2) Marcadores por dispositivo (leitura ponto a ponto no hover).
    fig.add_trace(go.Scattermapbox(
        lat=lat, lon=lon, mode="markers",
        marker=dict(size=9, color=COR_CARREFOUR),
        hovertext=htext, hovertemplate="%{hovertext}<extra></extra>",
    ))
    fig.update_layout(
        mapbox=dict(style="carto-positron", center=dict(lat=clat, lon=clon), zoom=zoom),
        margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12), showlegend=False,
    )
    return fig, len(g)


def _mapa_card(iscas: pd.DataFrame, sfx: str = "") -> dbc.Card:
    fig, n = _mapa_iscas(iscas)
    return dbc.Card(
        dbc.CardBody([
            html.Div("Mapa de calor — concentração geográfica da frota (iscas GPS)",
                     className="fw-semibold"),
            html.Div(f"{n} dispositivos rastreados · vermelho = maior concentração",
                     className="text-muted small mb-2"),
            _graph(fig, f"{PREFIX}-mapa{sfx}", altura=460),
        ]),
        className="h-100 shadow-sm",
    )


# ============================================
# Tabela de dados
# ============================================
_TABELA_COLS = [
    ("data", "Data"), ("origem", "Origem"), ("destino", "Destino"),
    ("agente", "Agente"), ("motorista", "Motorista"),
    ("sla_min", "SLA (min)"), ("km_total", "Km"), ("uf", "UF"),
]


def _tabela_dados(df: pd.DataFrame) -> dash_table.DataTable:
    cols = [(c, lbl) for c, lbl in _TABELA_COLS if c in df.columns]
    tab = df[[c for c, _ in cols]].copy()
    if "data" in tab.columns:
        tab["data"] = pd.to_datetime(tab["data"], errors="coerce").dt.strftime("%d/%m/%Y")
    if "sla_min" in tab.columns:
        tab["sla_min"] = pd.to_numeric(tab["sla_min"], errors="coerce").round(0)
    tab.columns = [lbl for _, lbl in cols]
    return dash_table.DataTable(
        id=f"{PREFIX}-tabela",
        data=tab.fillna("").astype(str).to_dict("records"),
        columns=[{"name": lbl, "id": lbl} for lbl in tab.columns],
        page_size=15, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"}, style_as_list_view=True,
        style_header={"backgroundColor": COR_CARREFOUR, "color": "white",
                      "fontWeight": "600", "border": "none"},
        style_cell={"fontFamily": _FONT, "fontSize": "0.85rem",
                    "padding": "8px 10px", "textAlign": "left", "maxWidth": 220,
                    "overflow": "hidden", "textOverflow": "ellipsis"},
        style_data_conditional=[{"if": {"row_index": "odd"},
                                 "backgroundColor": "#F8F9FA"}],
        page_action="native",
    )


# ============================================
# Specs de gráficos (fonte única: Dashboards + Visualização)
# ============================================

def _specs_acionamentos(df: pd.DataFrame):
    """(titulo, id, figura, legenda) dos gráficos de ACIONAMENTOS."""
    return [
        ("Acionamentos por mês", "acion-mes", _fig_acionamentos_mes(df),
         "Volume de acionamentos por mês ao longo do período (cada barra = um mês)."),
        ("SLA de acionamento (solic. → início)", "sla-faixas", _fig_sla_faixas(df),
         "Tempo entre solicitação e início do acompanhamento — verde é rápido, vermelho é lento."),
        ("Rotas mais acionadas (origem → destino)", "top-rotas", _fig_top_rotas(df),
         "Rotas com mais acionamentos (quanto mais vermelho, maior o volume). Origem ≈ sempre o CD."),
        ("Regiões mais acionadas (destino)", "top-destinos",
         _fig_top_coluna(df, "destino", "Sem destinos."),
         "Destinos com o maior número de acionamentos."),
        ("SLA médio por mês (tempo de resposta)", "sla-mes", _fig_sla_mes(df),
         "Tempo médio de resposta por mês; a linha pontilhada é o alvo de 45 minutos."),
        ("Duração do acompanhamento (início → fim)", "duracao-faixas", _fig_duracao_faixas(df),
         "Distribuição de quanto tempo a operação fica em campo por acionamento."),
        ("Acionamentos por horário do dia", "hora-dia", _fig_hora_dia(df),
         "Distribuição pela hora da solicitação — mostra o pico de demanda ao longo do dia."),
        ("Agentes com mais acionamentos", "top-agentes",
         _fig_top_coluna(df, "agente", "Sem agentes."),
         "Agentes que mais atenderam acionamentos."),
    ]


def _specs_dispositivo(df: pd.DataFrame, disp: pd.DataFrame, sfx: str, sing: str,
                       cruzamento: bool = True):
    """(titulo, id, figura, legenda) dos gráficos de um parque de dispositivos.
    `sfx` deixa os ids únicos por aba; `sing` é o nome singular dos rótulos.

    `cruzamento=True` (rastreadores da frota, que batem com os acionamentos):
    rotas com dispositivo + cobertura por mês. `cruzamento=False` (iscas do lote
    Novo, que NÃO batem com acionamentos): troca por gráficos próprios do parque
    (por estado + última comunicação). Performance é comum aos dois."""
    if cruzamento:
        # Rastreadores (frota): cruzam com os acionamentos + saúde do GPS.
        return [
            (f"Rotas que mais rodam com {sing}", f"rotas-{sfx}",
             _fig_rotas_com_iscas(df, disp),
             f"Rotas cujo veículo tem {sing} — cruzamento por placa."),
            (f"Cobertura de {sing} por mês", f"cobertura-{sfx}",
             _fig_cobertura_isca_mes(df, disp),
             f"% de acionamentos com {sing} ao longo do tempo (adoção do rastreamento)."),
            (f"{sing.capitalize()}s mais acionados", f"top-disp-{sfx}",
             _fig_disp_mais_acionados(df, disp),
             "Cada barra é um veículo da frota (placa); o número é quantos acionamentos ele acompanhou. Aponta os veículos mais usados na operação."),
        ]
    # Iscas (lote Novo): não cruzam com acionamentos → gráficos próprios do parque.
    return [
        (f"{sing.capitalize()}s por estado", f"estado-{sfx}",
         _fig_disp_por_uf(disp),
         f"Distribuição das {sing}s por UF (do endereço do último GPS)."),
        (f"Última comunicação por {sing}", f"ultcom-{sfx}",
         _fig_ultima_comunicacao(disp),
         f"Dias desde o último GPS por {sing} — verde recente, vermelho parada há muito tempo."),
        ("Mês do último sinal", f"mes-sinal-{sfx}",
         _fig_mes_ultimo_sinal(disp),
         f"Cada barra conta as {sing}s cujo GPS mais recente é daquele mês. À esquerda = paradas há mais tempo; à direita = reportaram mais recentemente."),
    ]


def _graficos_row(specs, altura: int = 320, gid_fn=None) -> dbc.Row:
    """Grade 2-col a partir de uma lista de specs. `gid_fn(name)` decide o id de
    cada gráfico — usado no cross-filter (id dict = clicável)."""
    def _gid(name):
        return gid_fn(name) if gid_fn else f"{PREFIX}-{name}"
    return dbc.Row(
        [
            dbc.Col(_card_grafico(titulo, _graph(fig, _gid(name), altura), sub=legenda),
                    lg=6, className="mb-3")
            for titulo, name, fig, legenda in specs
        ],
        className="g-3",
    )


# ============================================
# Cross-filter (foco): clicar numa barra recorta o dashboard de acionamentos.
# ============================================
# id do gráfico → (kind do foco, orientação p/ o clientside extrair o valor).
_XFOCO = {
    "acion-mes": ("mes", "bar"),
    "sla-faixas": ("sla_faixa", "bar"),
    "top-rotas": ("rota", "barh"),
    "top-destinos": ("destino", "barh"),
    "duracao-faixas": ("duracao", "bar"),
    "hora-dia": ("hora", "bar"),
    "top-agentes": ("agente", "barh"),
}


def _gid_foco(name: str):
    """Id do dcc.Graph: dict clicável (cross-filter) se focável; senão string."""
    if name in _XFOCO:
        kind, orient = _XFOCO[name]
        return {"type": f"{PREFIX}-xfgraf", "index": name, "kind": kind, "orient": orient}
    return f"{PREFIX}-{name}"


def _aplicar_foco(df: pd.DataFrame, xf) -> pd.DataFrame:
    """Recorta os acionamentos pelo clique num gráfico. No-op sem foco ou se
    algo falhar (nunca derruba o painel)."""
    if df is None or not xf:
        return df
    kind, valor = xf.get("kind"), xf.get("valor")
    if valor is None:
        return df
    v = str(valor)
    try:
        if kind == "destino":
            return df[df["destino"].map(_rotulo) == v]
        if kind == "agente":
            return df[df["agente"].map(_rotulo) == v]
        if kind == "rota":
            partes = [p.strip() for p in v.split("→")]
            if len(partes) == 2:
                o, d = partes
                return df[(df["origem"].map(_rotulo) == o) & (df["destino"].map(_rotulo) == d)]
            return df
        if kind == "mes":
            s = df.dropna(subset=["data"])
            lab = (s["data"].dt.month.map(lambda m: _MESES_PT[m - 1])
                   + "/" + s["data"].dt.year.astype(str).str[2:])
            return s[lab == v]
        if kind == "hora":
            h = int(v[:2])
            return df[pd.to_numeric(df["h_solic"].astype(str).str.slice(0, 2), errors="coerce") == h]
        if kind == "sla_faixa":
            sla = pd.to_numeric(df["sla_min"], errors="coerce")
            faixas = {"≤ 30 min": sla <= 30, "31–60 min": (sla > 30) & (sla <= 60),
                      "61–120 min": (sla > 60) & (sla <= 120), "> 120 min": sla > 120}
            return df[faixas[v]] if v in faixas else df
        if kind == "duracao":
            dur = _hhmm_para_min(df["h_final"]) - _hhmm_para_min(df["h_inicial"])
            faixas = {"Até 1h": dur <= 60, "1–2h": (dur > 60) & (dur <= 120),
                      "2–3h": (dur > 120) & (dur <= 180), "Mais de 3h": dur > 180}
            return df[faixas[v].fillna(False)] if v in faixas else df
    except Exception:
        return df
    return df


# ============================================
# Barra de filtros (mesmo padrão das outras operações)
# ============================================

def _barra_filtros() -> html.Div:
    return html.Div(
        [
            html.Div(
                [
                    dbc.Label("Operação", className="fw-semibold mb-1 me-3 mb-0"),
                    dbc.RadioItems(
                        id=f"{PREFIX}-uf", options=UF_OPCOES, value="todos",
                        inline=True, className="carrefour-uf-seletor",
                    ),
                ],
                className="d-flex align-items-center flex-wrap gap-2 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col([
                        dbc.Label("Período (data do acionamento)", className="fw-semibold mb-1"),
                        dcc.Dropdown(
                            id=f"{PREFIX}-periodo-preset",
                            options=[{"label": l, "value": v} for v, l in PRESETS.items()],
                            value="tudo", clearable=False),
                    ], md=3, xs=12),
                    dbc.Col([
                        dbc.Label("Datas", className="fw-semibold mb-1"),
                        dcc.DatePickerRange(
                            id=f"{PREFIX}-periodo-datas", display_format="DD/MM/YYYY",
                            clearable=True, with_portal=True, max_date_allowed=date.today()),
                    ], md=5, xs=12),
                    dbc.Col([
                        dbc.Label("Dias da semana", className="fw-semibold mb-1"),
                        dcc.Dropdown(
                            id=f"{PREFIX}-dia-semana",
                            options=[{"label": d, "value": i}
                                     for i, d in page_data.DIAS_SEMANA_PT.items()],
                            value=[], multi=True, placeholder="Todos os dias"),
                    ], md=4, xs=12),
                ],
                className="g-2",
            ),
            html.Div(
                [
                    html.Div(_caption_texto("tudo", None, None),
                             id=f"{PREFIX}-periodo-caption", className="text-muted small"),
                    BotaoExportarExcel(f"{PREFIX}-export"),
                ],
                className="d-flex justify-content-between align-items-center mt-2",
            ),
        ],
        className="dashboard-filtros-global carrefour-filtros mb-3",
    )


def _filtrar(df: pd.DataFrame, preset, start, end, dias) -> pd.DataFrame:
    if preset == "tudo" and not dias:
        return df
    return page_data.aplicar_filtros(df, preset, start, end, dias or [], date_col=_DATE_COL)


# ---- Filtro por UF (operação SP × RJ) --------------------------------------
# Acionamentos têm coluna `uf`; iscas não — a UF é extraída do endereço (a
# última sigla de estado válida no texto, ex.: "... - RJ, 26175-240" → RJ).
_UFS_BR = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
}
UF_OPCOES = [
    {"label": "Todos", "value": "todos"},
    {"label": "Rio de Janeiro (RJ)", "value": "RJ"},
    {"label": "São Paulo (SP)", "value": "SP"},
]


# Estado por extenso → UF (fallback quando o endereço não traz a sigla, ex.:
# "... DUQUE DE CAXIAS, RIO DE JANEIRO 25085"). Sem acento (comparado folded).
_UF_NOMES = {
    "RIO GRANDE DO SUL": "RS", "RIO GRANDE DO NORTE": "RN", "RIO DE JANEIRO": "RJ",
    "MATO GROSSO DO SUL": "MS", "MATO GROSSO": "MT", "MINAS GERAIS": "MG",
    "ESPIRITO SANTO": "ES", "SANTA CATARINA": "SC", "DISTRITO FEDERAL": "DF",
    "SAO PAULO": "SP", "PARANA": "PR", "PERNAMBUCO": "PE", "MARANHAO": "MA",
    "PARAIBA": "PB", "AMAZONAS": "AM", "RONDONIA": "RO", "TOCANTINS": "TO",
    "ALAGOAS": "AL", "SERGIPE": "SE", "RORAIMA": "RR", "AMAPA": "AP",
    "BAHIA": "BA", "CEARA": "CE", "GOIAS": "GO", "PIAUI": "PI", "ACRE": "AC",
    "PARA": "PA",
}
_UF_NOMES_ORD = sorted(_UF_NOMES, key=len, reverse=True)  # longos primeiro


def _uf_endereco(e) -> "str | None":
    """UF a partir do endereço da isca: primeiro pela sigla de 2 letras (última
    válida no texto); se não achar, pelo nome do estado por extenso."""
    if e is None or (isinstance(e, float) and pd.isna(e)):
        return None
    txt = _fold(e)  # sem acento, maiúsculo, espaços colapsados
    toks = [t for t in re.findall(r"\b([A-Z]{2})\b", txt) if t in _UFS_BR]
    if toks:
        return toks[-1]
    for nome in _UF_NOMES_ORD:
        if re.search(rf"\b{re.escape(nome)}\b", txt):
            return _UF_NOMES[nome]
    return None


def _uf_acion(df: pd.DataFrame, uf) -> pd.DataFrame:
    if uf in (None, "todos") or "uf" not in df.columns:
        return df
    return df[df["uf"] == uf]


def _uf_iscas(iscas: pd.DataFrame, uf) -> pd.DataFrame:
    if uf in (None, "todos") or iscas.empty or "endereco" not in iscas.columns:
        return iscas
    return iscas[iscas["endereco"].map(_uf_endereco) == uf]


def _caption_texto(preset, start, end, uf=None):
    if preset == "tudo":
        base = [html.I(className="bi bi-calendar-range me-1"), "Todo o período"]
    else:
        ini, fim = get_date_range(preset, start, end)
        base = [html.I(className="bi bi-calendar-range me-1"),
                f"Acionamentos entre {ini.strftime('%d/%m/%Y')} e {fim.strftime('%d/%m/%Y')}"]
    if uf and uf != "todos":
        base += [html.Span(" · ", className="text-muted"),
                 html.I(className="bi bi-geo-alt me-1"), f"Operação {uf}"]
    return base


# ============================================
# Abas
# ============================================

def _tab_acionamentos(df: pd.DataFrame) -> html.Div:
    """Dashboard de ACIONAMENTOS: KPIs de volume/SLA + gráficos de acionamentos."""
    return html.Div(
        [
            html.Div(f"{_formatar_num(len(df))} acionamentos no período",
                     className="text-muted small mb-3"),
            _kpi_grupos(_kpis_acionamentos(df)),
            _sub_header("bi-bar-chart-line", "Acionamentos, SLA e rotas"),
            _graficos_row(_specs_acionamentos(df), gid_fn=_gid_foco),
        ],
        className="pt-3",
    )


def _tab_dispositivo(df: pd.DataFrame, disp: pd.DataFrame, sfx: str,
                     rotulo: str, sing: str, cruzamento: bool, extra=None) -> html.Div:
    """Dashboard de um parque de dispositivos (iscas OU rastreadores): KPIs de
    rastreamento + gráficos + mapa de calor, restrito ao subconjunto `disp`.
    `cruzamento` escolhe o conjunto de gráficos (ver _specs_dispositivo).
    `extra` é um bloco opcional inserido entre os gráficos e o mapa (ex.: o
    inventário das iscas)."""
    corpo = [
        html.Div(f"{_formatar_num(len(disp))} {rotulo.lower()} no GRID",
                 className="text-muted small mb-3"),
        _kpi_grupos(_kpis_dispositivo(df, disp, rotulo, sing)),
        _sub_header("bi-cpu", f"Rastreamento e performance — {rotulo.lower()}"),
        _graficos_row(_specs_dispositivo(df, disp, sfx, sing, cruzamento)),
    ]
    if extra is not None:
        corpo.append(extra)
    corpo += [
        _sub_header("bi-geo", "Onde a operação concentra (mapa de calor)"),
        dbc.Row(dbc.Col(_mapa_card(disp, sfx=f"-{sfx}"), lg=12), className="g-3 mb-2"),
    ]
    return html.Div(corpo, className="pt-3")


def _tab_iscas(df: pd.DataFrame, iscas: pd.DataFrame) -> html.Div:
    """Dashboard de ISCAS = só a planilha "Carrefour Novo" (fonte NOVO). Lote
    separado que não cruza com os acionamentos → gráficos próprios do parque."""
    return _tab_dispositivo(df, _iscas_novo(iscas), "isca", "Iscas", "isca",
                            cruzamento=False)


def _tab_rastreadores(df: pd.DataFrame, iscas: pd.DataFrame) -> html.Div:
    """Dashboard de RASTREADORES = a frota (planilha "Carrefour Rastreador"),
    que cruza com os acionamentos → mantém rotas/cobertura."""
    return _tab_dispositivo(df, _iscas_rastreador(iscas), "rastr", "Rastreadores",
                            "rastreador", cruzamento=True)


def _tv_graph(fig: go.Figure, gid: str, altura: str = "100%") -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": altura, "width": "100%"},
        config={"displaylogo": False, "displayModeBar": False, "responsive": True})


def _tv_pagina(fatia, ativa: bool, titulo=None, grade: bool = True) -> html.Div:
    """Uma tela do telão. `grade=True` = grade 2-col com altura calculada pelo
    CSS (nº de linhas). `grade=False` = tela livre (ex.: mapa), sem a regra de
    altura do CSS — o conteúdo controla a própria altura (evita estourar quando
    é 1 gráfico só, que ganharia ~100vh)."""
    n = len(fatia)
    n_linhas = max(1, -(-n // 2))
    cols = []
    for i, c in enumerate(fatia):
        sozinho = (i == n - 1) and (n % 2 == 1)
        cols.append(dbc.Col(c, md=12 if sozinho else 6))
    corpo = []
    if titulo is not None:
        corpo.append(titulo)
    corpo.append(dbc.Row(cols, className="g-3 dashboard-tv-row"))
    classe = "tv-page" + (" tv-page-grade" if grade else "") + \
             (" tv-page-active" if ativa else "")
    return html.Div(corpo, className=classe, style={"--tv-grade-rows": str(n_linhas)})


# Seções da Visualização (telão): cada uma vira 1+ telas rotativas, rotuladas.
# (Iscas fora — não vai pro cliente; ver _tab_iscas, ainda no código.)
_TV_SECOES = [
    ("Dashboard acionamentos", "bi-broadcast-pin"),
    ("Dashboard rastreadores", "bi-broadcast"),
]


def _tv_titulo(nome: str, icone: str, i: int, total: int) -> html.Div:
    """Faixa de título de uma tela do telão (qual dashboard está sendo exibido)."""
    filhos = [html.I(className=f"bi {icone} me-2"), html.Span(nome)]
    if total > 1:
        filhos.append(html.Span(f" ({i}/{total})", className="tv-page-titulo-num"))
    return html.Div(filhos, className="tv-page-titulo")


def _tab_visualizacao(df: pd.DataFrame, iscas: pd.DataFrame) -> html.Div:
    # KPIs do topo do telão: só os essenciais (juntar acionamentos + iscas +
    # rastreadores dá 16 e estoura a linha). Aqui = Operação (5) + SLA médio +
    # tamanho de cada parque no GRID. O detalhe gira nos gráficos abaixo.
    acion = _kpis_acionamentos(df)
    op_kpis = next(iter(acion.values()))            # grupo "Operação" (6)
    sla_kpis = list(acion.values())[1]              # grupo "SLA" -> [0] = SLA médio
    grid_rastr = next(iter(
        _kpis_dispositivo(df, _iscas_rastreador(iscas), "Rastreadores", "rastreador").values()))[0]
    kpis = op_kpis[:6] + [sla_kpis[0], grid_rastr]  # 6 + 2 = 8 (4 + 4)
    kpis_row = dbc.Row(
        [dbc.Col(KPICard(k)) for k in kpis],
        className="g-3 dashboard-tv-kpis mb-4 row-cols-2 row-cols-md-4")

    # Uma seção por dashboard; cada seção é fatiada em telas de _TV_POR_PAGINA,
    # e cada tela leva o título da seção (com "(i/n)" quando tem mais de uma).
    # (Iscas fora — não vai pro cliente.)
    secoes_specs = [
        _specs_acionamentos(df),
        _specs_dispositivo(df, _iscas_rastreador(iscas), "rastr", "rastreador", cruzamento=True),
    ]
    paginas = []
    for (nome, icone), specs in zip(_TV_SECOES, secoes_specs):
        cards = [tv_chart_card(t, _tv_graph(fig, f"{PREFIX}-{name}-viz"))
                 for t, name, fig, _leg in specs]
        if not cards:
            continue
        n_telas = max(1, -(-len(cards) // _TV_POR_PAGINA))
        por_tela = -(-len(cards) // n_telas)
        fatias = [cards[i:i + por_tela] for i in range(0, len(cards), por_tela)]
        for j, fat in enumerate(fatias):
            paginas.append((_tv_titulo(nome, icone, j + 1, len(fatias)), fat))

    pgs = [_tv_pagina(fat, i == 0, titulo=tit) for i, (tit, fat) in enumerate(paginas)]

    # Tela do mapa de calor (frota) — tela LIVRE (grade=False) com altura fixa,
    # senão como é 1 gráfico só ele ganharia ~100vh e estouraria a tela.
    mapa_fig, _n = _mapa_iscas(_iscas_rastreador(iscas))
    mapa_card = tv_chart_card("Mapa de calor — concentração geográfica da frota",
                              _tv_graph(mapa_fig, f"{PREFIX}-mapa-viz", altura="60vh"))
    pgs.append(_tv_pagina(
        [mapa_card], ativa=False, grade=False,
        titulo=_tv_titulo("Dashboard rastreadores — mapa", "bi-geo", 1, 1)))
    miolo = html.Div(pgs, className="dashboard-tv-pages",
                     **{"data-tv-rotate-secs": str(_TV_ROTACAO_SEGUNDOS)})
    return html.Div([kpis_row, miolo, _tv_nav(len(pgs))],
                    className="dashboard-tv-mode carrefour-tv pt-2")


def _tab_dados(df: pd.DataFrame) -> html.Div:
    return html.Div([_tabela_dados(df)], className="pt-3")


def _tv_logos_bar(dashboard) -> html.Div:
    op_nome = html.Div(
        [html.Div("Operação", className="dashboard-tv-op-eyebrow"),
         html.Div(dashboard.titulo, className="dashboard-tv-op-nome")],
        className="dashboard-tv-op-bloco",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(html.Img(src="/assets/logo.png", className="dashboard-tv-logo"),
                            width="auto"),
                    dbc.Col(width=True),
                    dbc.Col(html.Img(src=dashboard.logo, className="dashboard-tv-logo")
                            if dashboard.logo else html.Span(), width="auto"),
                    dbc.Col(html.Div(
                        [html.I(className="bi bi-clock me-1"),
                         html.Span("atualizado ", className="dashboard-tv-relogio-label"),
                         html.Span("--:--", id=f"{PREFIX}-tv-relogio")],
                        className="dashboard-tv-relogio-wrapper"), width="auto"),
                    dbc.Col(dbc.Button(
                        html.I(className="bi bi-arrows-fullscreen"),
                        id=f"{PREFIX}-fullscreen-btn", color="link", size="sm",
                        className="dashboard-fullscreen-btn",
                        title="Expandir para tela cheia (ESC para sair)"), width="auto"),
                    dbc.Col(dbc.Button(
                        [html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                        id=f"{PREFIX}-tv-voltar-btn", color="link", size="sm",
                        className="dashboard-tv-voltar-btn",
                        title="Voltar para Dashboards"), width="auto"),
                ],
                align="center", className="dashboard-tv-header g-2",
            ),
            op_nome,
        ],
        className="dashboard-tv-logos-bar",
    )


# ============================================
# Layout + acesso
# ============================================

def _acesso_indisponivel() -> dbc.Container:
    return dbc.Container(
        dbc.Alert(
            [html.I(className="bi bi-lock me-2"),
             "Acesso indisponível. Faça login como administrador ou use um "
             "link de acesso válido para esta operação."],
            color="secondary"),
        className="py-5",
    )


def layout(**_kwargs):
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    if dashboard is None:
        return dbc.Container(html.H1("Operação Carrefour não encontrada"), className="py-5")
    if not is_admin() and not cliente_autenticado(DASHBOARD_ID):
        return _acesso_indisponivel()

    df = _carregar_acionamentos()
    iscas = _carregar_iscas()

    voltar = dbc.Button([html.I(className="bi bi-arrow-left me-1"), "Home"],
                        href="/", color="link", className="dashboard-voltar")

    df_ini = _filtrar(df, "tudo", None, None, [])
    tab_kw = dict(active_label_class_name="dashboard-tab-active")
    abas = dbc.Tabs(
        [
            dbc.Tab(
                dcc.Loading(html.Div(_tab_acionamentos(df_ini), id=f"{PREFIX}-tab-acion"),
                            type="circle", color=COR_CARREFOUR, delay_show=200),
                label="Dashboards acionamentos", tab_id="aba-acionamentos", **tab_kw),
            dbc.Tab(
                dcc.Loading(html.Div(_tab_rastreadores(df_ini, iscas), id=f"{PREFIX}-tab-rastr"),
                            type="circle", color=COR_CARREFOUR, delay_show=200),
                label="Dashboard rastreadores", tab_id="aba-rastreadores", **tab_kw),
            dbc.Tab(html.Div(_tab_visualizacao(df_ini, iscas), id=f"{PREFIX}-tab-viz"),
                    label="Visualização", tab_id="aba-visualizacao", **tab_kw),
            dbc.Tab(html.Div(_tab_dados(df_ini), id=f"{PREFIX}-tab-dados"),
                    label="Dados", tab_id="aba-dados", **tab_kw),
        ],
        id=f"{PREFIX}-tabs", active_tab="aba-acionamentos", className="dashboard-tabs",
    )

    corpo = [
        _tv_logos_bar(dashboard), _barra_filtros(),
        # Cross-filter: store do foco ativo + chip "Foco: valor ✕" (só na aba
        # acionamentos, onde o clique recorta o painel).
        dcc.Store(id=f"{PREFIX}-xfilter", data=None),
        html.Div(id=f"{PREFIX}-xfilter-info", className="mb-2"),
        abas,
        dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID),
    ]

    return html.Div(
        [voltar,
         PageLayout(titulo=dashboard.titulo, subtitulo=dashboard.descricao,
                    logo=dashboard.logo, ocultar_admin_nav=True, children=corpo)],
        className="dashboard-operacao-page",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )


# ============================================
# Callbacks
# ============================================

clientside_callback(
    _JS_TV_MODE.replace("__PREFIX__", PREFIX),
    Output(f"{PREFIX}-current-id", "data-tv-state"),
    Input(f"{PREFIX}-tabs", "active_tab"),
)
clientside_callback(
    _JS_VOLTAR.replace("__PREFIX__", PREFIX),
    Output(f"{PREFIX}-current-id", "data-voltar-state"),
    Input(f"{PREFIX}-tv-voltar-btn", "n_clicks"),
    prevent_initial_call=True,
)
clientside_callback(
    _JS_FULLSCREEN.replace("__PREFIX__", PREFIX),
    Output(f"{PREFIX}-current-id", "data-fs-state"),
    Input(f"{PREFIX}-fullscreen-btn", "n_clicks"),
    prevent_initial_call=True,
)


@callback(
    Output(f"{PREFIX}-periodo-preset", "value"),
    Input(f"{PREFIX}-periodo-datas", "start_date"),
    Input(f"{PREFIX}-periodo-datas", "end_date"),
    State(f"{PREFIX}-periodo-preset", "value"),
    prevent_initial_call=True,
)
def _carrefour_to_custom(start, end, _preset):
    if start and end:
        return "custom"
    return dash.no_update


@callback(
    Output(f"{PREFIX}-export-download", "data"),
    Input(f"{PREFIX}-export-btn", "n_clicks"),
    State(f"{PREFIX}-periodo-preset", "value"),
    State(f"{PREFIX}-periodo-datas", "start_date"),
    State(f"{PREFIX}-periodo-datas", "end_date"),
    State(f"{PREFIX}-dia-semana", "value"),
    State(f"{PREFIX}-uf", "value"),
    prevent_initial_call=True,
)
def _carrefour_exportar_excel(_n, preset, start, end, dias, uf):
    """Exporta os acionamentos JÁ FILTRADOS (período + dias + operação SP/RJ)
    em .xlsx padrão — mesmo comportamento das outras operações."""
    df = _uf_acion(_filtrar(_carregar_acionamentos(), preset, start, end, dias), uf)
    if df is None or df.empty:
        return None
    d = pd.to_datetime(df["data"], errors="coerce") if "data" in df.columns else None
    dmin = d.min() if d is not None and d.notna().any() else None
    dmax = d.max() if d is not None and d.notna().any() else None
    base = "carrefour" + (f"_{uf}" if uf and uf != "todos" else "")
    return dcc.send_bytes(to_xlsx_bytes(df), filename=nome_arquivo(base, dmin, dmax))


# ----- Cross-filter (foco): clicar numa barra recorta a aba acionamentos -----
# Clientside lê kind/orientação do id do gráfico e extrai o valor do ponto
# clicado (x pra barra vertical, y pra horizontal). Clicar de novo no mesmo
# valor limpa (toggle); o chip ✕ também limpa.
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
        if (id.orient === 'barh') valor = pt.y;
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
def _carrefour_xfilter_chip(xf):
    if not xf:
        return None
    return dbc.Button(
        [html.I(className="bi bi-funnel-fill me-2"),
         f"Foco: {xf.get('valor')}", html.I(className="bi bi-x-lg ms-2")],
        id=f"{PREFIX}-xfilter-clear", color="secondary", outline=True, size="sm",
        title="Clique para limpar o foco",
    )


@callback(
    Output(f"{PREFIX}-xfilter", "data", allow_duplicate=True),
    Input(f"{PREFIX}-xfilter-clear", "n_clicks"),
    prevent_initial_call=True,
)
def _carrefour_xfilter_limpar(n):
    return None if n else dash.no_update


@callback(
    Output(f"{PREFIX}-tab-acion", "children"),
    Output(f"{PREFIX}-tab-rastr", "children"),
    Output(f"{PREFIX}-tab-viz", "children"),
    Output(f"{PREFIX}-tab-dados", "children"),
    Output(f"{PREFIX}-periodo-caption", "children"),
    Input(f"{PREFIX}-periodo-preset", "value"),
    Input(f"{PREFIX}-periodo-datas", "start_date"),
    Input(f"{PREFIX}-periodo-datas", "end_date"),
    Input(f"{PREFIX}-dia-semana", "value"),
    Input(f"{PREFIX}-uf", "value"),
    Input(f"{PREFIX}-xfilter", "data"),
    prevent_initial_call=True,
)
def _carrefour_filtrar(preset, start, end, dias, uf, xfilter):
    df = _carregar_acionamentos()
    iscas = _carregar_iscas()
    df_f = _uf_acion(_filtrar(df, preset, start, end, dias), uf)
    iscas_f = _uf_iscas(iscas, uf)
    # O foco (clique numa barra) recorta SÓ a aba acionamentos.
    df_acion = _aplicar_foco(df_f, xfilter)
    return (
        _tab_acionamentos(df_acion), _tab_rastreadores(df_f, iscas_f),
        _tab_visualizacao(df_f, iscas_f), _tab_dados(df_f),
        _caption_texto(preset, start, end, uf),
    )
