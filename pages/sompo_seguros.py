"""Operação Sompo Seguros — Acionamentos (Setor de Inteligência Golden Sat).

Página de CÓDIGO própria (padrão próprio, sem a factory declarativa e sem clonar
outra operação — ver memória "operações novas = independentes").

Fonte: planilha Excel única subida pelo Hub em data/raw/sompo-seguros.xlsx
(aba "ControleSOMPO", 775 acionamentos). Colunas cruas: DATA, CLIENTE, LAT, LONG,
CIDADE ("Cidade/UF"), VEÍCULO, TIPO DE ACIONAMENTO.

Referência visual: PowerBI do cliente (tema escuro/dourado). Aqui seguimos o
padrão CLARO do Hub por consistência; dá pra virar escuro depois.

⚠️ Só ACIONAMENTOS. A base de ISCAS (2629, por cliente Prysmian/Positivo/...) NÃO
está nesta planilha — a tela de Iscas virá quando a base dela existir.
"""

import io
import re
from datetime import date, datetime
from pathlib import Path

import dash
from dash import (Input, Output, State, callback, clientside_callback,
                  dash_table, dcc, html)
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from components.page_layout import PageLayout
from components.kpi_card import KPICard
from components.atualizar_btn import BotaoAtualizar, running_atualizar
from components.exportar_excel import BotaoExportarExcel
from components.exportar_pdf import BotaoExportarPDF, running_pdf
from components.periodo_filter import PRESETS, get_date_range
from pages.base_operacao import (
    _acesso_indisponivel, _JS_FULLSCREEN, _JS_TV_MODE, _JS_VOLTAR,
    _TV_POR_PAGINA, _TV_ROTACAO_SEGUNDOS, _tv_nav, tv_chart_card,
)
from data import page_data
from data.excel_export import to_xlsx_bytes, nome_arquivo
from data.pdf_export import gerar_pdf_dashboard
from data.schema import KPI
from auth import cliente_autenticado, is_admin

dash.register_page(
    __name__,
    path="/dashboards/sompo-seguros",
    name="Sompo Seguros",
    order=10,
)

DASHBOARD_ID = "sompo-seguros"
PREFIX = "sompo"
COR = "#A00010"          # vermelho Sompo (= cor da logo/op, definida no admin)
COR_ESC = "#6E000B"      # tom escuro pra acentos
_FONT = "Inter, system-ui, -apple-system, sans-serif"
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"
_CINZA = "#ADB5BD"

XLSX = Path(__file__).resolve().parent.parent / "data" / "raw" / "sompo-seguros.xlsx"

_MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]


def _fmt(n) -> str:
    try:
        return f"{int(n):,}".replace(",", ".")
    except Exception:
        return str(n)


# ============================================
# Carga + limpeza da planilha
# ============================================

def _canon_cliente(s: str) -> str:
    """Canoniza o cliente: as variantes ('LIDER/SOMPO', 'LIDER SOMPO',
    'LIDER /SOMPO'...) viram um só. Remove o token SOMPO/EMAIL; o que sobra é o
    subcliente (vazio = a própria SOMPO)."""
    s = re.sub(r"[|/]", " ", str(s).upper())
    s = re.sub(r"\s+", " ", s).strip()
    toks = [t for t in s.split(" ") if t not in ("SOMPO", "EMAIL")]
    return " ".join(toks).strip() or "SOMPO"


# Pasta com as MÚLTIPLAS planilhas da Sompo (o upload do Hub acumula aqui, cada
# uma com o nome do arquivo). O arquivo legado data/raw/sompo-seguros.xlsx segue
# valendo (compatibilidade). Colunas-chave que identificam uma aba de acionamentos.
PASTA = XLSX.parent / DASHBOARD_ID          # data/raw/sompo-seguros/
_COLS_CHAVE = {"DATA", "CLIENTE", "LAT", "LONG", "CIDADE"}
# Não abrir planilhas acima disso só pra espiar abas (a de posições tem ~96MB e
# abrir a workbook custa ~3s + RAM). Dados leves vivem em arquivos pequenos.
_MAX_PEEK_BYTES = 25 * 1024 * 1024   # 25 MB


def _arquivos_sompo() -> list:
    """Todas as planilhas da Sompo: as da pasta (várias) + o arquivo legado."""
    arqs = []
    if PASTA.is_dir():
        for padrao in ("*.xlsx", "*.xlsm", "*.xls", "*.csv"):
            arqs += sorted(PASTA.glob(padrao))
    if XLSX.is_file():
        arqs.append(XLSX)
    return arqs


def _abas_acionamento(path):
    """DataFrames crus das abas que têm as colunas de acionamento (ignora capas/
    índices e planilhas de outro assunto). Suporta .xlsx/.xls e .csv.

    Espia SÓ o cabeçalho (nrows=0) antes de materializar a aba — as planilhas de
    iscas trazem abas gigantes (ex.: POSIÇÕES com ~600k linhas) que não são de
    acionamento; sem o peek, o loader lia tudo só pra jogar fora."""
    saida = []
    try:
        if path.suffix.lower() == ".csv":
            d = pd.read_csv(path)
            if _COLS_CHAVE.issubset({str(c).strip().upper() for c in d.columns}):
                saida.append(d)
            return saida
        # Nem abrir a planilha de posições de ~96MB só pra espiar cabeçalho:
        # abrir a workbook (openpyxl) já custa ~3s + RAM. Acionamento vive em
        # planilhas pequenas; a de 96MB não tem aba de acionamento mesmo.
        if path.stat().st_size > _MAX_PEEK_BYTES:
            return saida
        with pd.ExcelFile(path) as xl:          # `with` evita o WinError 32
            for sh in xl.sheet_names:
                cols = {str(c).strip().upper() for c in xl.parse(sh, nrows=0).columns}
                if _COLS_CHAVE.issubset(cols):
                    saida.append(xl.parse(sh))
    except Exception:
        return saida
    return saida


# Cache do df combinado: reler planilhas grandes (ex.: 95 MB) a cada callback
# deixaria a página lenta. Chaveado pelos (arquivo, mtime, tamanho) — relê só
# quando algo muda (novo upload, edição). Invalida sozinho.
_CACHE: dict = {"chave": None, "df": None}


def _chave_arquivos():
    partes = []
    for p in _arquivos_sompo():
        try:
            st = p.stat()
            partes.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    return tuple(sorted(partes))


def _carregar() -> pd.DataFrame:
    """Combina TODAS as planilhas de acionamento (pasta + legado) num df tratado.
    df vazio se nenhuma tiver dado. Múltiplos arquivos → linhas concatenadas.
    Cacheado pelos mtimes dos arquivos (relê só quando mudam)."""
    chave = _chave_arquivos()
    if _CACHE["chave"] == chave and _CACHE["df"] is not None:
        return _CACHE["df"]
    frames, vistos = [], set()
    for path in _arquivos_sompo():
        # Dedup por ARQUIVO (não por linha): se o MESMO conteúdo aparece 2× (ex.:
        # legado + cópia na pasta), lê uma vez só. Linhas idênticas DENTRO de uma
        # planilha são preservadas — são acionamentos reais (senão 775 viraria 703).
        try:
            assinatura = hash(path.read_bytes())
        except Exception:
            assinatura = None
        if assinatura is not None and assinatura in vistos:
            continue
        vistos.add(assinatura)
        frames += _abas_acionamento(path)
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.rename(columns={
        "DATA": "data", "CLIENTE": "cliente_raw", "LAT": "lat", "LONG": "lon",
        "CIDADE": "cidade", "VEÍCULO": "veiculo", "TIPO DE ACIONAMENTO": "tipo",
    })
    if "data" in df.columns:
        df["data"] = pd.to_datetime(df["data"], errors="coerce", dayfirst=True)
    df["cliente"] = df.get("cliente_raw", "").map(_canon_cliente)
    df["lat"] = pd.to_numeric(df.get("lat"), errors="coerce")
    df["lon"] = pd.to_numeric(df.get("lon"), errors="coerce")
    cidade = df.get("cidade", "").astype(str)
    df["uf"] = cidade.str.extract(r"/\s*([A-Za-z]{2})\s*$")[0].str.upper()
    df["cidade_nome"] = (cidade.str.replace(r"\s*/\s*[A-Za-z]{2}\s*$", "", regex=True)
                         .str.strip().str.title())
    df["tipo"] = df.get("tipo", "").astype(str).str.strip().str.title()
    df = df.reset_index(drop=True)
    _CACHE["chave"], _CACHE["df"] = chave, df
    return df


# ============================================
# Iscas / rastreadores (planilhas novas: GRID, posições por transportadora,
# cadastro de clientes). Domínio SEPARADO dos acionamentos — não passa pelos
# filtros de período/cliente/UF; alimenta a aba "Iscas".
# ============================================

_ISCAS_CACHE: dict = {"chave": None, "grid": None, "pos": None, "clientes": None}


def _limpar_empresa(s) -> str:
    """'MAN SOMPO - TRANSPOLLI' -> 'Transpolli' (tira o prefixo repetido)."""
    t = re.sub(r"(?i)^\s*MAN\s+SOMPO\s*-\s*", "", str(s or "")).strip()
    return t.title() if t else "—"


def _bateria_pct(s):
    """'3.76 (51%)' -> 51.0; sem percentual -> NaN."""
    m = re.search(r"\((\d+)\s*%\)", str(s or ""))
    return float(m.group(1)) if m else float("nan")


def _arquivo_com_aba(nome_aba: str):
    """1º arquivo (do MENOR pro maior) que contém a aba `nome_aba`. PULA
    arquivos gigantes (>25MB): abrir a planilha de posições de ~96MB só pra
    achar a aba GRID custava ~3s + pico de RAM no caminho de request. A GRID
    enxuta vive num .xlsx pequeno ('GRID SOMPO.xlsx'), aberto primeiro."""
    if not PASTA.is_dir():
        return None
    candidatos = sorted(PASTA.glob("*.xls*"), key=lambda x: x.stat().st_size)
    for p in candidatos:
        try:
            if p.stat().st_size > _MAX_PEEK_BYTES:
                continue
            with pd.ExcelFile(p) as xl:
                if any(str(s).strip().lower() == nome_aba.lower() for s in xl.sheet_names):
                    return p
        except Exception:
            continue
    return None


def _carregar_iscas_grid() -> pd.DataFrame:
    """Inventário de iscas (aba GRID): id, empresa, status, bateria %."""
    p = _arquivo_com_aba("GRID")
    if p is None:
        return pd.DataFrame()
    try:
        g = pd.read_excel(p, sheet_name="GRID")
    except Exception:
        return pd.DataFrame()
    g.columns = [str(c).strip().upper() for c in g.columns]
    out = pd.DataFrame({
        "id": g.get("ID"),
        "empresa": g.get("EMPRESA", "").map(_limpar_empresa),
        "status": g.get("STATUS", "").astype(str).str.strip().str.upper(),
        "bateria": g.get("BATERIA", "").map(_bateria_pct),
    })
    return out[out["status"] != ""].reset_index(drop=True)


def _carregar_posicoes_iscas() -> pd.DataFrame:
    """Última posição de cada isca, dos arquivos 'Man Sompo-<transportadora>'
    (cada linha = uma isca). Colunas: id, data, lat, lon, empresa. Dedup por id
    (posição mais recente)."""
    frames = []
    if PASTA.is_dir():
        for p in sorted(PASTA.glob("Man Sompo-*.xls*")):
            try:
                d = pd.read_excel(p)
            except Exception:
                continue
            d.columns = [str(c).strip().upper() for c in d.columns]
            if not {"LATITUDE", "LONGITUDE"}.issubset(d.columns):
                continue
            frames.append(pd.DataFrame({
                "id": d.get("ID"),
                "data": pd.to_datetime(d.get("DATA"), errors="coerce", dayfirst=True),
                "lat": pd.to_numeric(d.get("LATITUDE"), errors="coerce"),
                "lon": pd.to_numeric(d.get("LONGITUDE"), errors="coerce"),
                "empresa": p.stem.replace("Man Sompo-", "").strip().title(),
            }))
    if not frames:
        return pd.DataFrame()
    pos = pd.concat(frames, ignore_index=True)
    return (pos.sort_values("data").drop_duplicates("id", keep="last")
            .reset_index(drop=True))


def _carregar_clientes_sompo() -> pd.DataFrame:
    """Cadastro de clientes (CLIENTES SOMPO): empresa, gerenciadora, tipo de
    contrato. Campos de texto livre (região/operação) ficam de fora — sujos."""
    cands = list(PASTA.glob("CLIENTES*SOMPO*.xls*")) if PASTA.is_dir() else []
    if not cands:
        return pd.DataFrame()
    try:
        c = pd.read_excel(cands[0])
    except Exception:
        return pd.DataFrame()
    c.columns = [str(x).strip().upper() for x in c.columns]
    return pd.DataFrame({
        "empresa": c.get("EMPRESA", "").astype(str).str.strip(),
        "gerenciadora": c.get("GERENCIADORA", "").astype(str).str.strip().str.upper(),
        "tipo_contrato": c.get("TIPO DE CONTRATOS", "").astype(str).str.strip().str.upper(),
    })


def _carregar_iscas():
    """(grid, pos, clientes) das planilhas de iscas, cacheado pelos mtimes dos
    arquivos (relê só quando algo muda)."""
    chave = _chave_arquivos()
    c = _ISCAS_CACHE
    if c["chave"] == chave and c["grid"] is not None:
        return c["grid"], c["pos"], c["clientes"]
    grid = _carregar_iscas_grid()
    pos = _carregar_posicoes_iscas()
    clientes = _carregar_clientes_sompo()
    c.update(chave=chave, grid=grid, pos=pos, clientes=clientes)
    return grid, pos, clientes


# ============================================
# Gráficos (padrão claro da casa)
# ============================================

def _estilo(fig: go.Figure, *, horizontal: bool = False) -> go.Figure:
    fig.update_layout(
        autosize=True, margin=dict(l=48, r=24, t=16, b=40),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        hoverlabel=dict(bgcolor="white", bordercolor=COR,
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


def _graph(fig: go.Figure, gid: str, altura: int = 340) -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": f"{altura}px"},
        config={"displaylogo": False, "displayModeBar": "hover",
                "modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d",
                                           "zoomIn2d", "zoomOut2d", "autoScale2d",
                                           "resetScale2d"],
                "responsive": True})


def _fig_mensal(df: pd.DataFrame) -> go.Figure:
    """Acionamentos por mês (timeline contínua, meses vazios = 0)."""
    d = df["data"].dropna() if "data" in df.columns else pd.Series(dtype="datetime64[ns]")
    if d.empty:
        return _fig_vazia("Sem datas para a série.")
    per = d.dt.to_period("M")
    rng = pd.period_range(per.min(), per.max(), freq="M")
    cont = per.value_counts().reindex(rng, fill_value=0)
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in rng]
    fig = go.Figure(go.Bar(
        x=labels, y=list(cont.values), marker_color=COR,
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_por_ano(df: pd.DataFrame) -> go.Figure:
    d = df["data"].dropna() if "data" in df.columns else pd.Series(dtype="datetime64[ns]")
    if d.empty:
        return _fig_vazia("Sem datas.")
    cont = d.dt.year.value_counts().sort_index()
    labels = [str(a) for a in cont.index]
    fig = go.Figure(go.Bar(
        x=labels, y=list(cont.values), marker_color=COR,
        text=list(cont.values), textposition="outside",
        hovertemplate="%{x}: %{y} acionamentos<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    fig = _estilo(fig)
    fig.update_xaxes(type="category")   # anos são rótulos, não números (2.024,5)
    return fig


def _fig_barras(df: pd.DataFrame, col: str, unidade: str = "acionamentos",
                top: int = 15, titulo: bool = False) -> go.Figure:
    """Contagem por categoria (barra horizontal, maior no topo)."""
    if col not in df.columns:
        return _fig_vazia()
    s = df[col].fillna("").astype(str).str.strip()
    s = s[(s != "") & (s.str.lower() != "nan")]
    if s.empty:
        return _fig_vazia()
    cont = s.value_counts().head(top)
    labels = [(x.title() if titulo else x) for x in cont.index][::-1]
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} " + unidade + "<extra></extra>"))
    return _estilo(fig, horizontal=True)


def _mapa(df: pd.DataFrame, unidade: str = "acionamentos"):
    """Pontos plotados por GPS (só Brasil), agregados em bolhas por local.
    `unidade` rotula o hover (acionamentos / iscas). Retorna (figura, n_pontos)."""
    if not {"lat", "lon"}.issubset(df.columns):
        return _fig_vazia("Sem coordenadas."), 0
    lat, lon = df["lat"], df["lon"]
    ok = (lat.notna() & lon.notna() & lat.between(-34, 6) & lon.between(-74, -34)
          & (lat != 0) & (lon != 0))
    g = df[ok].copy()
    if g.empty:
        return _fig_vazia("Sem coordenadas válidas no Brasil."), 0
    import math
    g["_cl"], g["_co"] = g["lat"].round(1), g["lon"].round(1)
    agg = (g.groupby(["_cl", "_co"])
           .agg(lat=("lat", "mean"), lon=("lon", "mean"), n=("lat", "size"))
           .reset_index())
    tam = [float(min(34.0, 7.0 + 3.2 * math.sqrt(n))) for n in agg["n"]]
    fig = go.Figure()
    fig.add_trace(go.Scattermapbox(       # halo
        lat=agg["lat"], lon=agg["lon"], mode="markers",
        marker=dict(size=[t + 7 for t in tam], color=COR, opacity=0.18),
        hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scattermapbox(
        lat=agg["lat"], lon=agg["lon"], mode="markers",
        marker=dict(size=tam, color=COR, opacity=0.9),
        customdata=agg["n"],
        hovertemplate="%{customdata} " + unidade + "<extra></extra>"))
    fig.update_layout(
        mapbox=dict(style="carto-positron", center=dict(lat=-15.5, lon=-50.5), zoom=3.1),
        margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12),
        hoverlabel=dict(bgcolor="white", bordercolor=COR,
                        font=dict(family=_FONT, size=12, color="#212529")))
    return fig, len(g)


# ============================================
# Blocos de layout
# ============================================

def _kpis(df: pd.DataFrame) -> list[KPI]:
    d = df["data"].dropna() if "data" in df.columns else pd.Series(dtype="datetime64[ns]")
    periodo = f"{d.min():%m/%Y} – {d.max():%m/%Y}" if len(d) else "—"
    return [
        KPI(label="Acionamentos", valor=_fmt(len(df)), icone="bi-broadcast-pin", cor=COR),
        KPI(label="Clientes", valor=_fmt(df["cliente"].nunique()),
            icone="bi-people", cor=COR),
        KPI(label="Estados", valor=_fmt(df["uf"].dropna().nunique()),
            icone="bi-geo-alt", cor=COR),
        KPI(label="Cidades", valor=_fmt(df["cidade_nome"].replace("", pd.NA).nunique()),
            icone="bi-buildings", cor=COR),
        KPI(label="Período", valor=periodo, icone="bi-calendar-range", cor=COR),
    ]


def _kpi_row(kpis: list[KPI]) -> dbc.Row:
    # row-cols-lg-5: os 5 KPIs cabem numa ÚNICA linha em telas grandes (cada um
    # ocupa 1/5 da largura). Em telas menores quebram (3 no md, 2 no celular).
    return dbc.Row([dbc.Col(KPICard(k), className="mb-3") for k in kpis],
                   className="g-3 mb-2 row-cols-2 row-cols-md-3 row-cols-lg-5")


def _sub_header(icone: str, texto: str) -> html.Div:
    return html.Div(
        [html.I(className=f"bi {icone} me-2"), html.Span(texto)],
        className="fw-bold text-uppercase text-muted small mt-4 mb-2",
        style={"letterSpacing": "0.5px"})


def _card_grafico(titulo: str, graph: dcc.Graph, sub: str = "") -> dbc.Card:
    cab = [html.Div(titulo, className="fw-semibold mb-2")]
    if sub:
        cab = [html.Div(titulo, className="fw-semibold"),
               html.Div(sub, className="text-muted small mb-2")]
    return dbc.Card(dbc.CardBody(cab + [graph]), className="h-100 shadow-sm")


def _mapa_card(df: pd.DataFrame) -> dbc.Card:
    fig, n = _mapa(df)
    return dbc.Card(dbc.CardBody([
        html.Div("Localização dos acionamentos (GPS)", className="fw-semibold"),
        html.Div(f"{_fmt(n)} acionamentos com coordenada válida no Brasil",
                 className="text-muted small mb-2"),
        _graph(fig, f"{PREFIX}-mapa", altura=460),
    ]), className="h-100 shadow-sm")


_TABELA_COLS = [
    ("data", "Data"), ("cliente", "Cliente"), ("cidade_nome", "Cidade"),
    ("uf", "UF"), ("veiculo", "Veículo"), ("tipo", "Tipo"),
]


def _tabela(df: pd.DataFrame) -> dash_table.DataTable:
    cols = [(c, l) for c, l in _TABELA_COLS if c in df.columns]
    tab = df[[c for c, _ in cols]].copy()
    if "data" in tab.columns:
        tab["data"] = pd.to_datetime(tab["data"], errors="coerce").dt.strftime("%d/%m/%Y")
    tab.columns = [l for _, l in cols]
    return dash_table.DataTable(
        id=f"{PREFIX}-tabela",
        data=tab.fillna("").astype(str).to_dict("records"),
        columns=[{"name": l, "id": l} for l in tab.columns],
        page_size=15, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"}, style_as_list_view=True,
        style_header={"backgroundColor": COR, "color": "white",
                      "fontWeight": "600", "border": "none"},
        style_cell={"fontFamily": _FONT, "fontSize": "0.85rem",
                    "padding": "8px 10px", "textAlign": "left", "maxWidth": 220,
                    "overflow": "hidden", "textOverflow": "ellipsis"},
        style_data_conditional=[{"if": {"row_index": "odd"},
                                 "backgroundColor": "#F8F9FA"}])


# ============================================
# Filtros, selo e conteúdo (para o callback re-renderizar)
# ============================================

def _ultima_atualizacao() -> str | None:
    """Momento da última alteração da planilha (mtime do arquivo)."""
    try:
        return datetime.fromtimestamp(XLSX.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return None


def _selo_atualizacao():
    ts = _ultima_atualizacao()
    if not ts:
        return html.Span()
    return html.Span(
        [html.I(className="bi bi-arrow-repeat me-1"), f"Atualizado em {ts}"],
        className="sompo-atualizacao text-muted small",
        title="Última alteração da planilha ControleSOMPO")


def _clientes_ufs(df: pd.DataFrame):
    clientes = sorted(df["cliente"].dropna().astype(str).unique()) if "cliente" in df.columns else []
    ufs = sorted(u for u in df["uf"].dropna().astype(str).unique() if u) if "uf" in df.columns else []
    return clientes, ufs


def _barra_filtros(clientes, ufs) -> html.Div:
    op_cli = [{"label": "Todos os clientes", "value": "__todos__"}] + \
             [{"label": c, "value": c} for c in clientes]
    op_uf = [{"label": "Todos os estados", "value": "__todos__"}] + \
            [{"label": u, "value": u} for u in ufs]
    return html.Div([
        dbc.Row([
            dbc.Col([dbc.Label("Período", className="fw-semibold mb-1"),
                     dcc.Dropdown(id=f"{PREFIX}-preset",
                                  options=[{"label": l, "value": v} for v, l in PRESETS.items()],
                                  value="tudo", clearable=False)], md=3, xs=12),
            dbc.Col([dbc.Label("Datas", className="fw-semibold mb-1"),
                     dcc.DatePickerRange(id=f"{PREFIX}-datas", display_format="DD/MM/YYYY",
                                         clearable=True, with_portal=True,
                                         max_date_allowed=date.today())], md=4, xs=12),
            dbc.Col([dbc.Label("Cliente", className="fw-semibold mb-1"),
                     dcc.Dropdown(id=f"{PREFIX}-cliente-f", options=op_cli,
                                  value="__todos__", clearable=False)], md=3, xs=12),
            dbc.Col([dbc.Label("Estado", className="fw-semibold mb-1"),
                     dcc.Dropdown(id=f"{PREFIX}-uf-f", options=op_uf,
                                  value="__todos__", clearable=False)], md=2, xs=12),
        ], className="g-2"),
        html.Div(_caption("tudo", None, None), id=f"{PREFIX}-caption",
                 className="text-muted small mt-2"),
    ], className="dashboard-filtros-global mb-3")


def _caption(preset, start, end):
    if preset == "tudo":
        return [html.I(className="bi bi-calendar-range me-1"), "Todo o período"]
    ini, fim = get_date_range(preset, start, end)
    return [html.I(className="bi bi-calendar-range me-1"),
            f"Acionamentos entre {ini:%d/%m/%Y} e {fim:%d/%m/%Y}"]


def _filtrar(df, preset, start, end, cliente, uf) -> pd.DataFrame:
    if df.empty:
        return df
    out = df
    if preset and preset != "tudo" and "data" in out.columns:
        out = page_data.aplicar_filtros(out, preset, start, end, [], date_col="data")
    if cliente and cliente != "__todos__" and "cliente" in out.columns:
        out = out[out["cliente"].astype(str) == cliente]
    if uf and uf != "__todos__" and "uf" in out.columns:
        out = out[out["uf"].astype(str) == uf]
    return out


def _conteudo_acionamentos(df: pd.DataFrame) -> list:
    """Miolo da aba Acionamentos (KPIs + gráficos + mapa + tabela). Re-renderizado
    pelo callback de filtro."""
    if df.empty:
        return [dbc.Alert("Nenhum acionamento para os filtros selecionados.",
                          color="light", className="border")]
    return [
        html.Div(f"{_fmt(len(df))} acionamentos", className="text-muted small mb-3"),
        _kpi_row(_kpis(df)),
        _sub_header("bi-graph-up", "Acionamentos no tempo"),
        dbc.Row(dbc.Col(
            _card_grafico("Acionamentos mensais",
                          _graph(_fig_mensal(df), f"{PREFIX}-mensal", altura=360)),
            lg=12), className="g-3 mb-2"),
        # Sem "por cliente"/"por tipo": ~92% é SOMPO e 100% PRESERVAÇÃO — viram
        # barra única. "Por ano" + "por estado" já dão o recorte útil.
        _sub_header("bi-geo", "Onde acontecem"),
        dbc.Row([
            dbc.Col(_card_grafico("Acionamentos por ano",
                                  _graph(_fig_por_ano(df), f"{PREFIX}-ano")),
                    lg=4, className="mb-3"),
            dbc.Col(_card_grafico("Acionamentos por estado (UF)",
                                  _graph(_fig_barras(df, "uf"), f"{PREFIX}-uf")),
                    lg=8, className="mb-3"),
        ], className="g-3"),
        dbc.Row(dbc.Col(
            _card_grafico("Top cidades",
                          _graph(_fig_barras(df, "cidade_nome", top=12), f"{PREFIX}-cidade")),
            lg=12), className="g-3 mb-2"),
        dbc.Row(dbc.Col(_mapa_card(df), lg=12), className="g-3 mb-2"),
    ]


def _kpis_iscas(grid: pd.DataFrame, clientes: pd.DataFrame) -> list[KPI]:
    em_uso = int((grid["status"] == "EM USO").sum()) if not grid.empty else 0
    nao = int((grid["status"] == "NÃO UTILIZADA").sum()) if not grid.empty else 0
    transp = int(grid["empresa"].nunique()) if not grid.empty else 0
    return [
        KPI(label="Iscas", valor=_fmt(len(grid)), icone="bi-cpu", cor=COR),
        KPI(label="Em uso", valor=_fmt(em_uso), icone="bi-check-circle", cor=COR),
        KPI(label="Não utilizadas", valor=_fmt(nao), icone="bi-pause-circle", cor=COR),
        KPI(label="Transportadoras", valor=_fmt(transp), icone="bi-truck", cor=COR),
        KPI(label="Clientes", valor=_fmt(len(clientes)), icone="bi-people", cor=COR),
    ]


def _tab_iscas() -> html.Div:
    """Aba Iscas: inventário (GRID), transportadoras, mapa das posições e
    carteira de clientes. Domínio independente — NÃO reage aos filtros de
    acionamento (por isso é renderizada uma vez, fora do callback)."""
    grid, pos, clientes = _carregar_iscas()
    if grid.empty and clientes.empty and pos.empty:
        return html.Div(dbc.Alert(
            "Sem dados de iscas nas planilhas da pasta (GRID / posições / clientes).",
            color="light", className="border"), className="pt-4")

    blocos = [
        html.Div("Inventário de iscas, transportadoras e carteira de clientes.",
                 className="text-muted small mb-3 pt-2"),
        _kpi_row(_kpis_iscas(grid, clientes)),
    ]
    if not grid.empty:
        blocos += [
            _sub_header("bi-cpu", "Iscas"),
            dbc.Row([
                dbc.Col(_card_grafico("Iscas por status",
                                      _graph(_fig_barras(grid, "status", unidade="iscas"),
                                             f"{PREFIX}-iscas-status")),
                        lg=5, className="mb-3"),
                dbc.Col(_card_grafico("Iscas por transportadora",
                                      _graph(_fig_barras(grid, "empresa", unidade="iscas"),
                                             f"{PREFIX}-iscas-transp")),
                        lg=7, className="mb-3"),
            ], className="g-3"),
        ]
    if not pos.empty:
        fig_m, n = _mapa(pos, unidade="iscas")
        blocos += [
            _sub_header("bi-geo", "Localização das iscas"),
            dbc.Row(dbc.Col(dbc.Card(dbc.CardBody([
                html.Div("Última posição de cada isca (GPS)", className="fw-semibold"),
                html.Div(f"{_fmt(n)} iscas com coordenada válida no Brasil",
                         className="text-muted small mb-2"),
                _graph(fig_m, f"{PREFIX}-iscas-mapa", altura=460),
            ]), className="h-100 shadow-sm"), lg=12), className="g-3 mb-2"),
        ]
    if not clientes.empty:
        blocos += [
            _sub_header("bi-people", "Carteira de clientes"),
            dbc.Row([
                dbc.Col(_card_grafico("Clientes por gerenciadora",
                                      _graph(_fig_barras(clientes, "gerenciadora",
                                                         unidade="clientes", top=10),
                                             f"{PREFIX}-cli-ger")),
                        lg=6, className="mb-3"),
                dbc.Col(_card_grafico("Clientes por tipo de contrato",
                                      _graph(_fig_barras(clientes, "tipo_contrato",
                                                         unidade="clientes", top=10),
                                             f"{PREFIX}-cli-tipo")),
                        lg=6, className="mb-3"),
            ], className="g-3"),
        ]
    return html.Div(blocos, className="pt-2")


def _tab_dados(df: pd.DataFrame) -> html.Div:
    """Aba Dados: a tabela de acionamentos (respeita os filtros)."""
    if df.empty:
        return html.Div(dbc.Alert("Nenhum acionamento para os filtros selecionados.",
                                  color="light", className="border"), className="pt-4")
    return html.Div([
        html.Div(f"{_fmt(len(df))} acionamentos", className="text-muted small mb-2"),
        _tabela(df),
    ], className="pt-4")


# ============================================
# Visualização (telão) — mesma mecânica da Nestlé/base_operacao
# ============================================

def _tv_graph(fig: go.Figure, gid: str, altura: str = "100%") -> dcc.Graph:
    return dcc.Graph(id=gid, figure=fig, style={"height": altura, "width": "100%"},
                     config={"displaylogo": False, "displayModeBar": False, "responsive": True})


def _tv_pagina(fatia, ativa: bool, titulo=None, grade: bool = True) -> html.Div:
    n = len(fatia)
    n_linhas = max(1, -(-n // 2))
    cols = []
    for i, c in enumerate(fatia):
        sozinho = (i == n - 1) and (n % 2 == 1)
        cols.append(dbc.Col(c, md=12 if sozinho else 6))
    corpo = ([titulo] if titulo is not None else []) + \
            [dbc.Row(cols, className="g-3 dashboard-tv-row")]
    classe = "tv-page" + (" tv-page-grade" if grade else "") + \
             (" tv-page-active" if ativa else "")
    return html.Div(corpo, className=classe, style={"--tv-grade-rows": str(n_linhas)})


def _tv_titulo(nome: str, icone: str, i: int, total: int) -> html.Div:
    filhos = [html.I(className=f"bi {icone} me-2"), html.Span(nome)]
    if total > 1:
        filhos.append(html.Span(f" ({i}/{total})", className="tv-page-titulo-num"))
    return html.Div(filhos, className="tv-page-titulo")


def _tv_logos_bar(titulo, logo) -> html.Div:
    op_nome = html.Div(
        [html.Div("Operação", className="dashboard-tv-op-eyebrow"),
         html.Div(titulo, className="dashboard-tv-op-nome")],
        className="dashboard-tv-op-bloco", style={"--op-cor": COR})
    ts = _ultima_atualizacao() or "--:--"
    return html.Div([
        dbc.Row([
            dbc.Col(html.Img(src="/assets/logo.png", className="dashboard-tv-logo"), width="auto"),
            dbc.Col(width=True),
            dbc.Col(html.Img(src=logo, className="dashboard-tv-logo") if logo else html.Span(),
                    width="auto"),
            dbc.Col(html.Div([html.I(className="bi bi-clock me-1"),
                              html.Span("atualizado ", className="dashboard-tv-relogio-label"),
                              html.Span(ts, id=f"{PREFIX}-tv-relogio")],
                             className="dashboard-tv-relogio-wrapper"), width="auto"),
            dbc.Col(dbc.Button(html.I(className="bi bi-arrows-fullscreen"),
                               id=f"{PREFIX}-fullscreen-btn", color="link", size="sm",
                               className="dashboard-fullscreen-btn",
                               title="Expandir para tela cheia (ESC para sair)"), width="auto"),
            dbc.Col(dbc.Button([html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                               id=f"{PREFIX}-tv-voltar-btn", color="link", size="sm",
                               className="dashboard-tv-voltar-btn"), width="auto"),
        ], align="center", className="dashboard-tv-header g-2"),
        op_nome,
    ], className="dashboard-tv-logos-bar")


def _secoes_viz(df: pd.DataFrame):
    # No telão as barras horizontais precisam caber em células menores → enxuga
    # o nº de categorias (UF top 12, cidades top 8) pra não cortar os rótulos.
    return [
        ("Acionamentos", "bi-broadcast-pin", [
            ("Acionamentos mensais", _fig_mensal(df)),
            ("Acionamentos por ano", _fig_por_ano(df)),
            ("Acionamentos por cliente", _fig_barras(df, "cliente")),
            ("Acionamentos por estado (UF)", _fig_barras(df, "uf", top=12)),
            ("Top cidades", _fig_barras(df, "cidade_nome", top=8)),
        ]),
    ]


def _tab_visualizacao(df: pd.DataFrame) -> html.Div:
    kpis_row = dbc.Row([dbc.Col(KPICard(k)) for k in _kpis(df)],
                       className="g-3 dashboard-tv-kpis mb-4 row-cols-2 row-cols-md-3 row-cols-xl-5")
    pgs, idx = [], 0
    for nome, icone, specs in _secoes_viz(df):
        cards = [tv_chart_card(t, _tv_graph(f, f"{PREFIX}-viz-{i}-{idx}"))
                 for i, (t, f) in enumerate(specs)]
        if not cards:
            continue
        # 4 por tela (2×2) em vez de 6: no telão os gráficos densos da Sompo
        # (mensal com 32 meses, barras horizontais) ficam maiores e legíveis.
        por_pagina = min(4, _TV_POR_PAGINA)
        n_telas = max(1, -(-len(cards) // por_pagina))
        por = -(-len(cards) // n_telas)
        fatias = [cards[i:i + por] for i in range(0, len(cards), por)]
        for j, fat in enumerate(fatias):
            pgs.append(_tv_pagina(fat, idx == 0, titulo=_tv_titulo(nome, icone, j + 1, len(fatias))))
            idx += 1
    mfig, _n = _mapa(df)
    mwrap = html.Div(_tv_graph(mfig, f"{PREFIX}-viz-mapa", altura="74vh"),
                     style={"maxWidth": "1750px", "width": "100%", "margin": "0 auto"})
    pgs.append(_tv_pagina([tv_chart_card("Localização dos acionamentos", mwrap)],
                          ativa=False, grade=False,
                          titulo=_tv_titulo("Acionamentos — mapa", "bi-geo", 1, 1)))

    # --- Páginas de Iscas (domínio novo): telão passa a alternar Acionamentos e
    #     Iscas. Mesmos gráficos da aba Iscas (status/transportadora/clientes) +
    #     mapa. Dados carregados à parte (independentes dos filtros). ---
    grid, pos, clientes = _carregar_iscas()
    iscas_specs = []
    if not grid.empty:
        iscas_specs += [
            ("Iscas por status", _fig_barras(grid, "status", unidade="iscas")),
            ("Iscas por transportadora", _fig_barras(grid, "empresa", unidade="iscas")),
        ]
    if not clientes.empty:
        iscas_specs += [
            ("Clientes por gerenciadora",
             _fig_barras(clientes, "gerenciadora", unidade="clientes", top=10)),
            ("Clientes por tipo de contrato",
             _fig_barras(clientes, "tipo_contrato", unidade="clientes", top=10)),
        ]
    if iscas_specs:
        cards_i = [tv_chart_card(t, _tv_graph(f, f"{PREFIX}-viz-isca-{i}"))
                   for i, (t, f) in enumerate(iscas_specs)]
        por_i = min(4, _TV_POR_PAGINA)
        n_telas_i = max(1, -(-len(cards_i) // por_i))
        p_i = -(-len(cards_i) // n_telas_i)
        fatias_i = [cards_i[i:i + p_i] for i in range(0, len(cards_i), p_i)]
        for j, fat in enumerate(fatias_i):
            pgs.append(_tv_pagina(fat, ativa=False,
                                  titulo=_tv_titulo("Iscas", "bi-cpu", j + 1, len(fatias_i))))
    if not pos.empty:
        mfig_i, _ni = _mapa(pos, unidade="iscas")
        mwrap_i = html.Div(_tv_graph(mfig_i, f"{PREFIX}-viz-isca-mapa", altura="74vh"),
                           style={"maxWidth": "1750px", "width": "100%", "margin": "0 auto"})
        pgs.append(_tv_pagina([tv_chart_card("Localização das iscas", mwrap_i)],
                              ativa=False, grade=False,
                              titulo=_tv_titulo("Iscas — mapa", "bi-geo", 1, 1)))

    miolo = html.Div(pgs, className="dashboard-tv-pages",
                     **{"data-tv-rotate-secs": str(_TV_ROTACAO_SEGUNDOS)})
    return html.Div([kpis_row, miolo, _tv_nav(len(pgs))],
                    className="dashboard-tv-mode sompo-tv pt-2")


# ============================================
# Layout
# ============================================

def layout(**_kwargs):
    if not is_admin() and not cliente_autenticado(DASHBOARD_ID):
        return _acesso_indisponivel()

    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    titulo = dashboard.titulo if dashboard else "Sompo Seguros"
    logo = (dashboard.logo if dashboard and dashboard.logo
            else "/assets/logos/sompo-seguros.jpg")
    cor = dashboard.cor if dashboard and dashboard.cor else COR
    descricao = dashboard.descricao if dashboard else None

    df = _carregar()
    clientes, ufs = _clientes_ufs(df)

    voltar = dbc.Button([html.I(className="bi bi-arrow-left me-1"), "Home"],
                        href="/", color="link", className="dashboard-voltar")

    toolbar = html.Div([
        _selo_atualizacao(),
        html.Div([
            BotaoAtualizar(f"{PREFIX}-refresh", label="Atualizar agora"),
            BotaoExportarExcel(f"{PREFIX}-export"),
            BotaoExportarPDF(f"{PREFIX}-pdf"),
        ], className="d-flex gap-2"),
    ], className="sompo-toolbar d-flex justify-content-between align-items-center "
                 "flex-wrap gap-2 mb-3")

    if df.empty:
        conteudo = [toolbar, dbc.Alert(
            "Não foi possível ler a planilha de acionamentos "
            "(data/raw/sompo-seguros.xlsx, aba ControleSOMPO).", color="warning")]
    else:
        abas = dbc.Tabs([
            dbc.Tab(html.Div(_conteudo_acionamentos(df), id=f"{PREFIX}-tab-acionamentos"),
                    label="Acionamentos", tab_id="sompo-acionamentos"),
            # Iscas: domínio próprio (planilhas novas), estático — não entra no
            # callback de filtro (que só mexe em acionamentos/dados/visualização).
            dbc.Tab(html.Div(_tab_iscas(), id=f"{PREFIX}-tab-iscas"),
                    label="Iscas", tab_id="sompo-iscas"),
            dbc.Tab(html.Div(_tab_dados(df), id=f"{PREFIX}-tab-dados"),
                    label="Dados", tab_id="sompo-dados"),
            dbc.Tab(html.Div(_tab_visualizacao(df), id=f"{PREFIX}-tab-viz"),
                    label="Visualização", tab_id="aba-visualizacao"),
        ], id=f"{PREFIX}-tabs", active_tab="sompo-acionamentos", className="dashboard-tabs")
        conteudo = [
            _tv_logos_bar(titulo, logo),   # visível só em tv-mode-active (CSS)
            toolbar,
            _barra_filtros(clientes, ufs),
            abas,
            dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID),
            dcc.Store(id=f"{PREFIX}-refresh-trigger", data=0),
            html.Div(id=f"{PREFIX}-refresh-sink", style={"display": "none"}),
        ]

    return html.Div(
        [voltar, PageLayout(titulo=titulo, subtitulo=descricao, logo=logo,
                            ocultar_admin_nav=True, children=conteudo)],
        className="dashboard-operacao-page", style={"--op-cor": cor})


# ============================================
# PDF — padrão único do Hub (data/pdf_export.gerar_pdf_dashboard): logo do
# cliente no topo, marca-d'água Golden ao fundo, linha na cor da operação e
# rodapé. Antes o Sompo tinha um _pdf_bytes próprio (sem as marcas) — removido
# pra padronizar com as demais operações. As figuras vão no callback abaixo.
# ============================================


# ============================================
# Callbacks
# ============================================

@callback(
    Output(f"{PREFIX}-preset", "value"),
    Input(f"{PREFIX}-datas", "start_date"),
    Input(f"{PREFIX}-datas", "end_date"),
    prevent_initial_call=True,
)
def _sompo_to_custom(start, end):
    return "custom" if (start and end) else dash.no_update


@callback(
    Output(f"{PREFIX}-tab-acionamentos", "children"),
    Output(f"{PREFIX}-tab-dados", "children"),
    Output(f"{PREFIX}-tab-viz", "children"),
    Output(f"{PREFIX}-caption", "children"),
    Input(f"{PREFIX}-preset", "value"),
    Input(f"{PREFIX}-datas", "start_date"),
    Input(f"{PREFIX}-datas", "end_date"),
    Input(f"{PREFIX}-cliente-f", "value"),
    Input(f"{PREFIX}-uf-f", "value"),
    prevent_initial_call=True,
)
def _sompo_filtrar(preset, start, end, cliente, uf):
    df = _filtrar(_carregar(), preset, start, end, cliente, uf)
    return (_conteudo_acionamentos(df), _tab_dados(df), _tab_visualizacao(df),
            _caption(preset, start, end))


@callback(
    Output(f"{PREFIX}-refresh-trigger", "data"),
    Input(f"{PREFIX}-refresh-btn", "n_clicks"),
    State(f"{PREFIX}-refresh-trigger", "data"),
    running=running_atualizar(f"{PREFIX}-refresh", label="Atualizar agora"),
    prevent_initial_call=True,
)
def _sompo_atualizar(_n_clicks, token):
    """Relê a planilha (o browser recarrega via clientside → _carregar() de novo)."""
    return (token or 0) + 1


clientside_callback(
    "function(t){ if (t) { window.location.reload(); } return ''; }",
    Output(f"{PREFIX}-refresh-sink", "children"),
    Input(f"{PREFIX}-refresh-trigger", "data"),
    prevent_initial_call=True,
)


@callback(
    Output(f"{PREFIX}-export-download", "data"),
    Input(f"{PREFIX}-export-btn", "n_clicks"),
    State(f"{PREFIX}-preset", "value"), State(f"{PREFIX}-datas", "start_date"),
    State(f"{PREFIX}-datas", "end_date"), State(f"{PREFIX}-cliente-f", "value"),
    State(f"{PREFIX}-uf-f", "value"),
    prevent_initial_call=True,
)
def _exportar_excel(_n, preset, start, end, cliente, uf):
    df = _filtrar(_carregar(), preset, start, end, cliente, uf)
    if df.empty:
        return dash.no_update
    cols = [c for c, _ in _TABELA_COLS if c in df.columns] + ["lat", "lon"]
    out = df[[c for c in cols if c in df.columns]].copy()
    return dcc.send_bytes(to_xlsx_bytes(out, "Acionamentos"),
                          filename=nome_arquivo("sompo_acionamentos"))


@callback(
    Output(f"{PREFIX}-pdf-download", "data"),
    Input(f"{PREFIX}-pdf-btn", "n_clicks"),
    State(f"{PREFIX}-preset", "value"), State(f"{PREFIX}-datas", "start_date"),
    State(f"{PREFIX}-datas", "end_date"), State(f"{PREFIX}-cliente-f", "value"),
    State(f"{PREFIX}-uf-f", "value"),
    running=running_pdf(f"{PREFIX}-pdf"),
    prevent_initial_call=True,
)
def _exportar_pdf(_n, preset, start, end, cliente, uf):
    df = _filtrar(_carregar(), preset, start, end, cliente, uf)
    if df.empty:
        return dash.no_update
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    grid, pos, clientes = _carregar_iscas()
    # TODOS os gráficos do painel (Acionamentos + Iscas), incluindo os mapas —
    # o kaleido rasteriza o mapbox com o fundo. Passa pelo gerador padrão do
    # Hub → marca do cliente + Golden. (Iscas não dependem dos filtros de
    # acionamento: entram sempre, é inventário.)
    figuras = [
        ("Acionamentos mensais", _fig_mensal(df)),
        ("Acionamentos por ano", _fig_por_ano(df)),
        ("Acionamentos por estado (UF)", _fig_barras(df, "uf")),
        ("Top cidades", _fig_barras(df, "cidade_nome", top=12)),
        ("Localização dos acionamentos", _mapa(df)[0]),
    ]
    if not grid.empty:
        figuras += [
            ("Iscas por status", _fig_barras(grid, "status", unidade="iscas")),
            ("Iscas por transportadora", _fig_barras(grid, "empresa", unidade="iscas")),
        ]
    if not clientes.empty:
        figuras += [
            ("Clientes por gerenciadora",
             _fig_barras(clientes, "gerenciadora", unidade="clientes", top=10)),
            ("Clientes por tipo de contrato",
             _fig_barras(clientes, "tipo_contrato", unidade="clientes", top=10)),
        ]
    if not pos.empty:
        figuras.append(("Localização das iscas", _mapa(pos, unidade="iscas")[0]))
    periodo = None if preset == "tudo" else get_date_range(preset, start, end)
    filtros = []
    if cliente and cliente != "__todos__":
        filtros.append(("Cliente", str(cliente)))
    if uf and uf != "__todos__":
        filtros.append(("Estado", str(uf)))
    pdf = gerar_pdf_dashboard(
        dashboard=dashboard, df=df, figuras=figuras, kpis=_kpis(df),
        periodo=periodo, filtros=filtros or None, n_registros=len(df),
    )
    return dcc.send_bytes(pdf, filename=nome_arquivo("sompo_acionamentos").replace(".xlsx", ".pdf"))


# ---- Visualização (telão): tela cheia + rotação; fullscreen; voltar ----------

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
