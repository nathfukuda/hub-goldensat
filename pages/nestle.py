"""Operação Nestlé — Hub logístico (página de código, padrão próprio).

Rota ESTÁTICA `/dashboards/nestle` (order=10, precede a rota dinâmica
`/dashboards/<id>` de pages/dashboard.py, order=100). Desenhada do zero — não
usa a factory declarativa (make_operacao_page) nem clona Jamef/JSL. Reaproveita
só os COMPONENTES compartilhados (PageLayout).

Estado: CANVAS EM BRANCO. As três abas (Viagens, Equipamentos, Grid) estão
prontas para receber os gráficos, que serão montados do zero. Cada aba mostra
só a contagem de registros e um preview das colunas (para orientar a montagem);
nenhum gráfico ou KPI pré-fabricado.

FONTE DE DADOS — REGRA FIXA: esta operação recebe informação EXCLUSIVAMENTE da
plataforma NOVA do GS Controller (API v2, https://v2.gscontroller.com.br),
espelhada nas tabelas gsc_viagens · gsc_equipamentos · gsc_grid em
data/raw/api_data.db (por data/ingest_gscontroller.py). NUNCA mistura nem puxa
dados do sistema ANTIGO (INT/int_grid) — esse é outro card, o "Nestlé — Legado"
(pages/nestle_legado.py). São duas operações separadas, cada uma com sua fonte;
qualquer reconciliação entre as duas seria uma decisão explícita à parte.

Enquanto o token da API não entra no .env (NESTLE_API_BASE/NESTLE_API_TOKEN) e a
ingestão não roda, a página cai em DADOS DE EXEMPLO (banner avisa). Assim que as
tabelas existirem e tiverem linhas, `_carregar` passa a lê-las automaticamente.

A string "register_page" precisa aparecer no arquivo para o scanner de páginas
do Dash importá-lo (ver dash/_pages.py); dash.register_page abaixo satisfaz isso.
"""

import sqlite3
from pathlib import Path

import io
from datetime import date

import dash
from dash import (ALL, Input, Output, State, callback, clientside_callback,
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
from data.pdf_export import gerar_pdf_dashboard
from pages.base_operacao import (
    _JS_FULLSCREEN, _JS_TV_MODE, _JS_VOLTAR,
    _TV_POR_PAGINA, _TV_ROTACAO_SEGUNDOS, _tv_nav, tv_chart_card,
)
from data import cache, ingest_gscontroller, nestle_clean, page_data
from data.excel_export import nome_arquivo
from data.schema import KPI
from auth import cliente_autenticado, is_admin


dash.register_page(
    __name__,
    path="/dashboards/nestle",
    name="Nestlé",
    order=10,
)

DASHBOARD_ID = "nestle"
PREFIX = "nestle"
# Primário dos gráficos = cor da logo/op da Nestlé (marrom/taupe #706050), mesma
# do card na Home. Antes era azul hardcoded (#0B5FA5) — destoava da marca.
COR_NESTLE = "#706050"

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"


# ============================================
# Carregamento de dados (tabelas reais do ingestor → fallback de exemplo)
# ============================================

def _df(colunas: list[str], linhas: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(linhas, columns=colunas)


# Amostra mínima só para o preview de colunas funcionar antes de a API conectar.
# Colunas seguem os nomes REAIS da API (já resolvidos: *_display / *_nome /
# *_identificador), pra a troca pelo dado real não exigir renomear nada.
_VIAGENS_EXEMPLO = _df(
    ["status", "status_display", "fazenda_origem_nome", "container",
     "destino_final", "data_inicio", "em_quarentena"],
    [
        ("EM_VIAGEM", "Em Viagem", "Fazenda Santa Rita", "MRKU1234567", "BREMEN PORT", "2026-07-14", 0),
        ("REGISTRADA", "Registrada", "Fazenda Aurora", "MSCU7654321", "HAMBURG", "2026-07-16", 0),
        ("FINALIZADA", "Finalizada", "Sítio Boa Vista", "TCLU1122334", "ANTWERP", "2026-07-09", 1),
    ],
)

_EQUIPAMENTOS_EXEMPLO = _df(
    ["identificador", "modelo", "modelo_display", "cliente",
     "status_estoque", "status_estoque_display", "extraviado_em"],
    [
        ("000243", "GUARDIAN", "Guardian", "Nestlé", "ESTOQUE_CLIENTE", "Estoque Cliente", None),
        ("000244", "TETIS", "Tetis", "Nestlé", "EM_VIAGEM", "Em Viagem", None),
        ("000252", "GUARDIAN", "Guardian", "Nestlé", "EXTRAVIADO", "Extraviado", "2026-06-30"),
    ],
)

_GRID_EXEMPLO = _df(
    ["equipamento_identificador", "equipamento_cliente", "equipamento_modelo",
     "local_entrega_nome", "status_operacao", "status_operacao_display",
     "teve_quarentena"],
    [
        ("000243", "Nestlé", "GUARDIAN", "Patrocínio/MG", "ESTOQUE_CLIENTE", "Estoque Cliente", 0),
        ("000244", "Nestlé", "TETIS", "Guaxupé/MG", "EM_VIAGEM", "Em Viagem", 0),
        ("000246", "Nestlé", "SENSOR_PORTA", "Santos/SP", "NO_DESTINO", "No Destino", 1),
    ],
)


def _ler_tabela(tabela: str) -> "pd.DataFrame | None":
    """Lê uma tabela do api_data.db se existir e tiver linhas; senão None."""
    if not DB_PATH.is_file():
        return None
    try:
        with sqlite3.connect(DB_PATH) as conn:
            existe = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (tabela,),
            ).fetchone()
            if not existe:
                return None
            df = pd.read_sql_query(f'SELECT * FROM "{tabela}"', conn)
    except Exception:
        return None
    return df if not df.empty else None


def _carregar() -> "tuple[dict[str, pd.DataFrame], bool]":
    """Devolve ({recurso: df}, usando_exemplo). Lê as três tabelas reais do
    ingestor; qualquer uma ausente/vazia → cai no exemplo (tudo ou nada, pra a
    página não misturar dado real com fictício)."""
    reais = {
        "viagens": _ler_tabela("gsc_viagens"),
        "equipamentos": _ler_tabela("gsc_equipamentos"),
        "grid": _ler_tabela("gsc_grid"),
    }
    if all(v is not None for v in reais.values()):
        return {k: nestle_clean.limpar(v) for k, v in reais.items()}, False  # type: ignore[return-value]
    return {
        "viagens": nestle_clean.limpar(_VIAGENS_EXEMPLO),
        "equipamentos": nestle_clean.limpar(_EQUIPAMENTOS_EXEMPLO),
        "grid": nestle_clean.limpar(_GRID_EXEMPLO),
    }, True


def _ultima_atualizacao() -> str | None:
    """Momento da última ingestão (máx. `_ingerido_em` das tabelas gsc_*),
    formatado dd/mm/aaaa HH:MM. None se não houver dado real."""
    import sqlite3
    try:
        vals = []
        with sqlite3.connect(DB_PATH) as con:
            for t in ("gsc_equipamentos", "gsc_grid", "gsc_viagens"):
                try:
                    r = con.execute(f'SELECT MAX(_ingerido_em) FROM "{t}"').fetchone()
                    if r and r[0]:
                        vals.append(r[0])
                except sqlite3.Error:
                    continue
        if not vals:
            return None
        dt = pd.to_datetime(max(vals), errors="coerce")
        return dt.strftime("%d/%m/%Y %H:%M") if pd.notna(dt) else None
    except Exception:
        return None


def _selo_atualizacao():
    """Selo 'atualizado em ...' (como o UPDATE do control dashboard do cliente)."""
    ts = _ultima_atualizacao()
    if not ts:
        return html.Span()
    return html.Span(
        [html.I(className="bi bi-arrow-repeat me-1"), f"Atualizado em {ts}"],
        className="nestle-atualizacao text-muted small",
        title="Última ingestão automática da plataforma GS Controller (a cada 1h30)")


# ============================================
# KPIs (construídos aos poucos, sobre as colunas reais)
# ============================================

def _kpi_row(kpis: list[KPI]) -> dbc.Row:
    # Em telas grandes TODOS os KPIs numa linha só (o CSS `.nestle-kpis` força
    # flex igualitário) — funciona pra 6 (Viagens/Equipamentos) e 7 (Grid), que
    # o grid do Bootstrap não faz (só vai até 6/linha). Em telas menores quebra:
    # 3 no tablet, 2 no celular.
    return dbc.Row(
        [dbc.Col(KPICard(k), className="mb-2") for k in kpis],
        className="g-2 mb-2 nestle-kpis row-cols-2 row-cols-md-3",
    )


def _fmt(n) -> str:
    try:
        return f"{int(round(float(n))):,}".replace(",", ".")
    except (ValueError, TypeError):
        return "—"


def _kpis_equipamentos(df: pd.DataFrame) -> list[KPI]:
    """Parque de equipamentos por status de estoque. 'Em estoque na Golden Sat'
    = fisicamente na base (NA_BASE), distinto de 'Estoque Cliente'."""
    col = "status_estoque_display"

    def cnt(v: str) -> int:
        return int((df[col] == v).sum()) if col in df.columns else 0

    # Extraviados = equipamentos com data de extravio preenchida.
    extraviados = 0
    if "extraviado_em" in df.columns:
        extraviados = int(pd.to_datetime(df["extraviado_em"], errors="coerce").notna().sum())

    return [
        KPI(label="Equipamentos (total)", valor=_fmt(len(df)),
            icone="bi-cpu", cor=COR_NESTLE),
        KPI(label="Em estoque na Golden Sat", valor=_fmt(cnt("Equipamento na Base")),
            icone="bi-box-seam", cor=COR_OK),
        KPI(label="No destino", valor=_fmt(cnt("No Destino")),
            icone="bi-geo-alt", cor=COR_NESTLE),
        KPI(label="Em viagem", valor=_fmt(cnt("Em Viagem")),
            icone="bi-truck", cor=COR_WARN),
        KPI(label="Estoque cliente", valor=_fmt(cnt("Estoque Cliente")),
            icone="bi-tree", cor=COR_OK),
        KPI(label="Extraviados", valor=_fmt(extraviados),
            icone="bi-geo-alt-slash", cor=COR_CRIT,
            marker_cor=COR_CRIT if extraviados > 0 else None, marker_alarm=extraviados > 0),
    ]


# ============================================
# Gráficos — mesmas convenções visuais do resto do Hub
# ============================================
_FONT = ("Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
         "'Helvetica Neue', Arial, sans-serif")
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"
_CINZA = "#ADB5BD"
COR_OK = "#16A34A"
COR_WARN = "#D97706"
COR_CRIT = "#DC2626"
COR_GOLDEN = "#B8860B"

# Cor por status de estoque (mapa + legendas). Base = dourado Golden Sat;
# destino = marrom da marca; viagem = âmbar; cliente = verde; extraviado = vermelho.
_COR_STATUS = {
    "Equipamento na Base": COR_GOLDEN,
    "No Destino": COR_NESTLE,
    "Em Viagem": COR_WARN,
    "Estoque Cliente": COR_OK,
    "Extraviado": COR_CRIT,
}

# Status cujo GPS é confiável no mapa (ver _mapa_equipamentos): em trânsito ou
# entregue. "Equipamento na Base" fica de fora — posição congelada de viagem
# antiga plotava 2/3 deles no exterior.
_MAPA_STATUS = ("Em Viagem", "No Destino")


def _estilo(fig: go.Figure, *, horizontal: bool = False) -> go.Figure:
    fig.update_layout(
        autosize=True, margin=dict(l=48, r=24, t=16, b=40),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        hoverlabel=dict(bgcolor="white", bordercolor=COR_NESTLE,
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


def _graph(fig: go.Figure, gid: str, altura: int = 300) -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": f"{altura}px"},
        config={"displaylogo": False, "displayModeBar": "hover",
                "modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d",
                                           "zoomIn2d", "zoomOut2d", "autoScale2d",
                                           "resetScale2d"],
                "responsive": True})


def _card_grafico(titulo: str, graph: dcc.Graph, sub: str = "") -> dbc.Card:
    cab = [html.Div(titulo, className="fw-semibold mb-2")]
    if sub:
        cab = [html.Div(titulo, className="fw-semibold"),
               html.Div(sub, className="text-muted small mb-2")]
    return dbc.Card(dbc.CardBody(cab + [graph]), className="h-100 shadow-sm")


def _sub_header(icone: str, texto: str) -> html.Div:
    return html.Div(
        [html.I(className=f"bi {icone} me-2"), texto],
        className="text-muted small text-uppercase fw-semibold mb-2 mt-1",
        style={"letterSpacing": "0.04em"})


def _fig_por_coluna(df: pd.DataFrame, col: str, cores=None, top: int = 15,
                    normalizar: bool = False, unidade: str = "equipamentos",
                    excluir_vazio: bool = False) -> go.Figure:
    """Contagem por categoria (barra horizontal, maior no topo). `normalizar`
    funde variações de caixa (MOLENBERGNATIE/Molenbergnatie → um só, exibido em
    Título). `excluir_vazio` tira os em branco (ex.: grid sem destino ainda)."""
    if col not in df.columns:
        return _fig_vazia()
    s = df[col].fillna("").astype(str).str.strip()
    if normalizar:  # funde caixa E acento (Antuérpia/Antuerpia; MOLENB/Molenb)
        s = (s.str.normalize("NFKD").str.encode("ascii", "ignore")
             .str.decode("ascii").str.upper())
    if excluir_vazio:
        s = s[s.str.strip() != ""]
    s = s.replace("", "(sem)")
    if s.empty:
        return _fig_vazia()
    cont = s.value_counts().head(top)
    if cont.empty:
        return _fig_vazia()
    idx = list(cont.index)
    disp = [(x.title() if (normalizar and x != "(sem)") else x) for x in idx]
    labels = disp[::-1]
    vals = list(cont.values)[::-1]
    cor = ([cores.get(l, COR_NESTLE) for l in labels] if isinstance(cores, dict)
           else (cores or COR_NESTLE))
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=cor,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} " + unidade + "<extra></extra>"))
    return _estilo(fig, horizontal=True)


def _fig_status_por_modelo(df: pd.DataFrame) -> go.Figure:
    """Composição do status de estoque dentro de cada modelo — empilhado 100%
    (percentual). Normalizar deixa os modelos comparáveis mesmo com tamanhos bem
    diferentes (o Tetis é ~4× os outros); a leitura vira a PROPORÇÃO de cada
    status. O total absoluto aparece no hover."""
    if not {"modelo_display", "status_estoque_display"}.issubset(df.columns):
        return _fig_vazia()
    ct = pd.crosstab(df["modelo_display"].astype(str),
                     df["status_estoque_display"].astype(str))
    if ct.empty:
        return _fig_vazia()
    tot = ct.sum(axis=1)
    ct = ct.loc[tot.sort_values(ascending=True).index]   # maior no topo (barra h)
    pct = ct.div(ct.sum(axis=1), axis=0) * 100
    modelos = [f"{m} ({int(tot[m])})" for m in ct.index]  # nome + total no eixo
    fig = go.Figure()
    for status in ct.columns:
        vp = list(pct[status].values)
        va = list(ct[status].values)
        fig.add_trace(go.Bar(
            name=status, y=modelos, x=vp, orientation="h",
            marker_color=_COR_STATUS.get(status, COR_NESTLE),
            text=[f"{p:.0f}%" if p >= 7 else "" for p in vp],
            textposition="inside", insidetextanchor="middle",
            textfont=dict(color="white", size=11), customdata=va,
            hovertemplate="%{y} · " + status + ": %{customdata} un (%{x:.0f}%)<extra></extra>"))
    fig.update_layout(
        barmode="stack", autosize=True, margin=dict(l=48, r=24, t=52, b=32),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        hoverlabel=dict(bgcolor="white", bordercolor=COR_NESTLE,
                        font=dict(family=_FONT, size=12, color="#212529")),
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                    title_text="", itemsizing="constant",
                    bgcolor="rgba(255,255,255,0.7)"))
    fig.update_traces(marker_cornerradius=3, selector=dict(type="bar"))
    fig.update_xaxes(range=[0, 100], ticksuffix="%", showgrid=False,
                     showline=True, linecolor=_AXIS, zeroline=False)
    fig.update_yaxes(showgrid=False, automargin=True)
    return fig


# ---- Cross-filter (clicar numa barra pra focar a aba) ------------------------
# Cada operação da Nestlé tem 3 dataframes separados (equipamentos/viagens/grid),
# então o foco vale DENTRO de uma aba: clicar num modelo/status/fazenda recorta
# só os outros gráficos daquela aba. Registro: nome do gráfico -> (aba, coluna,
# normaliza?). `norm=1` = a barra mostra o rótulo em Título com acento/caixa
# fundidos (ex.: destino), então o casamento tem que refazer a normalização.
_XFOCO_N = {
    # aba Equipamentos
    "eq-modelo":        ("equipamentos", "modelo_display", 0),
    "eq-status":        ("equipamentos", "status_estoque_display", 0),
    "eq-fazenda":       ("equipamentos", "fazenda_destino_nome", 0),
    "eq-cliente":       ("equipamentos", "cliente", 0),
    # aba Grid
    "gr-status":        ("grid", "status_operacao_display", 0),
    "gr-destino":       ("grid", "destino", 1),
    "gr-local-entrega": ("grid", "local_entrega_nome", 0),
    "gr-fornecedor":    ("grid", "equipamento_cliente", 0),
    # aba Viagens
    "vg-destino":       ("viagens", "destino_final", 1),
    "vg-fazenda":       ("viagens", "fazenda_origem_nome", 0),
}


def _gid(name: str):
    """Id do dcc.Graph: dict clicável (cross-filter) se o gráfico for focável;
    senão string simples. Todos os focáveis são barras horizontais → o valor
    clicado é sempre points[0].y (tratado no callback clientside)."""
    if name in _XFOCO_N:
        tab, col, norm = _XFOCO_N[name]
        return {"type": f"{PREFIX}-xfgraf", "index": name,
                "tab": tab, "col": col, "norm": norm}
    return f"{PREFIX}-{name}"


def _sem_acento_upper(s: pd.Series) -> pd.Series:
    return (s.str.normalize("NFKD").str.encode("ascii", "ignore")
            .str.decode("ascii").str.upper())


def _aplicar_foco_n(df: pd.DataFrame, xf, tab: str) -> pd.DataFrame:
    """Recorta o df da aba `tab` pelo clique. No-op se não há foco, se o foco é
    de outra aba, ou se algo falhar (nunca derruba o painel)."""
    if df is None or not xf or xf.get("tab") != tab:
        return df
    col, valor, norm = xf.get("col"), xf.get("valor"), xf.get("norm")
    if not col or col not in df.columns or valor is None:
        return df
    try:
        v = str(valor)
        s = df[col].fillna("").astype(str).str.strip()
        if norm:
            import unicodedata
            vv = (unicodedata.normalize("NFKD", v).encode("ascii", "ignore")
                  .decode("ascii").upper())
            return df[_sem_acento_upper(s) == vv]
        return df[s.replace("", "(sem)") == v]
    except Exception:
        return df


_MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]


def _dt_naive(serie: pd.Series) -> pd.Series:
    """Datetime tz-safe: normaliza pra UTC e tira o fuso (algumas colunas da API
    vêm com timezone, outras não — subtrair/comparar exige o mesmo tipo)."""
    return pd.to_datetime(serie, errors="coerce", utc=True).dt.tz_localize(None)


def _fig_serie_mensal(df: pd.DataFrame, col_data: str, unidade: str) -> go.Figure:
    """Contagem por mês de uma coluna de data (timeline contínua, meses vazios = 0)."""
    if col_data not in df.columns:
        return _fig_vazia()
    d = _dt_naive(df[col_data]).dropna()
    if d.empty:
        return _fig_vazia("Sem datas para a série.")
    per = d.dt.to_period("M")
    rng = pd.period_range(per.min(), per.max(), freq="M")
    cont = per.value_counts().reindex(rng, fill_value=0).sort_index()
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in cont.index]
    vals = [int(v) for v in cont.values]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_NESTLE,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} " + unidade + "<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _kpis_viagens(df: pd.DataFrame) -> list[KPI]:
    """Viagens: total, finalizadas × em viagem, e alcance (fazendas/destinos)."""
    total = len(df)
    col = "status_display"

    def cnt(v: str) -> int:
        return int((df[col] == v).sum()) if col in df.columns else 0

    faz = df["fazenda_origem_nome"].nunique() if "fazenda_origem_nome" in df.columns else 0
    dest = (df["destino_final"].astype(str).str.upper().replace("NONE", "").nunique()
            if "destino_final" in df.columns else 0)
    dur = _dur_viagem_dias(df)
    dur_med = int(dur.median()) if len(dur) else None
    return [
        KPI(label="Viagens (total)", valor=_fmt(total), icone="bi-truck", cor=COR_NESTLE),
        KPI(label="Finalizadas", valor=_fmt(cnt("Finalizada")),
            icone="bi-check2-circle", cor=COR_OK),
        KPI(label="Em viagem", valor=_fmt(cnt("Em Viagem")),
            icone="bi-truck-front", cor=COR_WARN),
        KPI(label="Duração média", valor=(f"{dur_med} dias" if dur_med is not None else "—"),
            icone="bi-hourglass-split", cor=COR_NESTLE),
        KPI(label="Fazendas de origem", valor=_fmt(faz), icone="bi-tree", cor=COR_NESTLE),
        KPI(label="Destinos", valor=_fmt(dest), icone="bi-geo-alt", cor=COR_NESTLE),
    ]


def _dur_viagem_dias(df: pd.DataFrame) -> pd.Series:
    """Duração de cada viagem em dias (início → chegada confirmada), só das
    concluídas com datas válidas. Filtra fora negativos/absurdos (>500 dias)."""
    if not {"data_inicio", "chegada_confirmada_em"}.issubset(df.columns):
        return pd.Series(dtype=float)
    dias = (_dt_naive(df["chegada_confirmada_em"]) - _dt_naive(df["data_inicio"])).dt.days
    return dias[(dias >= 0) & (dias <= 500)]


def _fig_duracao_viagem(df: pd.DataFrame) -> go.Figure:
    """Distribuição da duração das viagens concluídas, em faixas de tempo.
    Cor única (COR_NESTLE): duração maior não é 'ruim' por si — é o tempo natural
    da rota marítima; a leitura é 'onde se concentra', não semáforo."""
    dias = _dur_viagem_dias(df)
    if dias.empty:
        return _fig_vazia("Sem datas de chegada para calcular a duração.")
    labels = ["Menos de 30 dias", "30 a 60 dias", "Mais de 60 dias"]
    vals = [int((dias < 30).sum()), int(((dias >= 30) & (dias <= 60)).sum()),
            int((dias > 60).sum())]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=COR_NESTLE,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} viagens<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _dt(df: pd.DataFrame, col: str) -> pd.Series:
    """Coluna de data do grid como datetime (NaT onde vazio/ausente)."""
    if col not in df.columns:
        return pd.Series([pd.NaT] * len(df))
    return pd.to_datetime(df[col], errors="coerce")


# Etapas da cadeia logística — computadas das DATAS cruas (os campos sla_* da
# API vêm vazios, mas as datas de cada etapa estão preenchidas).
_SLA_ETAPAS = [
    ("Inserção → porto", "data_insercao", "data_chegada_porto"),
    ("Porto → embarque", "data_chegada_porto", "data_embarque_maritimo"),
    ("Viagem marítima", "data_embarque_maritimo", "data_desembarque_maritimo"),
    ("Desembarque → destino", "data_desembarque_maritimo", "data_chegada_destino"),
    ("Total (inserção → destino)", "data_insercao", "data_chegada_destino"),
]


def _dias_etapa(df: pd.DataFrame, a: str, b: str) -> pd.Series:
    dias = (_dt(df, b) - _dt(df, a)).dt.days
    return dias[(dias >= 0) & (dias <= 500)]


def _fig_sla_etapas(df: pd.DataFrame) -> go.Figure:
    """Tempo mediano de cada etapa (dias). Mantém a ORDEM da cadeia (não ordena
    por valor). Total em dourado (Golden Sat)."""
    nomes, vals = [], []
    for nome, a, b in _SLA_ETAPAS:
        d = _dias_etapa(df, a, b)
        if len(d):
            nomes.append(nome)
            vals.append(int(d.median()))
    if not nomes:
        return _fig_vazia("Sem datas para calcular o SLA.")
    nomes, vals = nomes[::-1], vals[::-1]  # 1ª etapa no topo
    cores = [COR_GOLDEN if "Total" in n else COR_NESTLE for n in nomes]
    fig = go.Figure(go.Bar(
        x=vals, y=nomes, orientation="h", marker_color=cores,
        text=[f"{v} d" for v in vals], textposition="auto",
        hovertemplate="%{y}: %{x} dias (mediana)<extra></extra>"))
    return _estilo(fig, horizontal=True)


def _fig_chegada_dias(df: pd.DataFrame) -> go.Figure:
    """Chegada no destino em faixas de tempo (semáforo), como no Legado."""
    dias = _dias_etapa(df, "data_insercao", "data_chegada_destino")
    if dias.empty:
        return _fig_vazia("Sem dados de chegada ao destino.")
    labels = ["Até 2 semanas", "2 a 4 semanas", "Mais de 4 semanas"]
    vals = [int((dias < 14).sum()), int(((dias >= 14) & (dias <= 28)).sum()),
            int((dias > 28).sum())]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=[COR_OK, COR_WARN, COR_CRIT],
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} itens<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _fig_fluxo_viagens(df: pd.DataFrame) -> go.Figure:
    """Viagens iniciadas × finalizadas por mês em BARRAS AGRUPADAS (duas por mês,
    lado a lado). Sem linhas se cruzando; o 'gap' (iniciadas > finalizadas) fica
    visível direto. Ignora finalização no futuro (erro de cadastro)."""
    if not {"data_inicio", "finalizada_em"}.issubset(df.columns):
        return _fig_vazia()
    hoje = pd.Timestamp.now().normalize()
    ini = _dt_naive(df["data_inicio"]).dropna()
    fim = _dt_naive(df["finalizada_em"]).dropna()
    fim = fim[fim <= hoje]
    if ini.empty and fim.empty:
        return _fig_vazia("Sem datas para a série.")
    todos = pd.concat([ini, fim])
    rng = pd.period_range(todos.min().to_period("M"), todos.max().to_period("M"), freq="M")
    ai = ini.dt.to_period("M").value_counts().reindex(rng, fill_value=0)
    af = fim.dt.to_period("M").value_counts().reindex(rng, fill_value=0)
    labels = [f"{_MESES_PT[p.month - 1]}/{str(p.year)[2:]}" for p in rng]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=labels, y=list(ai.values), name="Iniciadas",
                         marker_color=COR_NESTLE,
                         hovertemplate="%{x} · iniciadas: %{y}<extra></extra>"))
    fig.add_trace(go.Bar(x=labels, y=list(af.values), name="Finalizadas",
                         marker_color=COR_OK,
                         hovertemplate="%{x} · finalizadas: %{y}<extra></extra>"))
    fig.update_layout(
        barmode="group", bargap=0.25, bargroupgap=0.08,
        autosize=True, margin=dict(l=48, r=24, t=44, b=40),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"),
        hoverlabel=dict(bgcolor="white", bordercolor=COR_NESTLE,
                        font=dict(family=_FONT, size=12, color="#212529")),
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                    bgcolor="rgba(255,255,255,0.7)"))
    fig.update_traces(marker_cornerradius=3, selector=dict(type="bar"))
    fig.update_xaxes(showgrid=False, showline=True, linecolor=_AXIS, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID, griddash="dot", zeroline=False,
                     rangemode="tozero")
    return fig


def _fig_tempo_por_destino(df: pd.DataFrame, minimo: int = 5) -> go.Figure:
    """Tempo mediano até o destino (inserção → chegada) POR destino. Só destinos
    com pelo menos `minimo` itens; ordena do mais lento (topo) pro mais rápido."""
    if not {"data_insercao", "data_chegada_destino", "destino"}.issubset(df.columns):
        return _fig_vazia()
    dias = (_dt_naive(df["data_chegada_destino"]) - _dt_naive(df["data_insercao"])).dt.days
    g = df.assign(_d=dias)
    g = g[(g["_d"] >= 0) & (g["_d"] <= 500)]
    dest = g["destino"].fillna("").astype(str).str.strip()
    dest = (dest.str.normalize("NFKD").str.encode("ascii", "ignore")
            .str.decode("ascii").str.upper())
    g = g.assign(_dest=dest)
    g = g[g["_dest"] != ""]
    if g.empty:
        return _fig_vazia("Sem destinos com dados suficientes.")
    med = g.groupby("_dest")["_d"].agg(["median", "size"])
    med = med[med["size"] >= minimo].sort_values("median")  # menor embaixo (barra h)
    if med.empty:
        return _fig_vazia("Sem destinos com dados suficientes.")
    labels = [x.title() for x in med.index]
    vals = [int(v) for v in med["median"].values]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_NESTLE,
        text=[f"{v} d" for v in vals], textposition="auto",
        customdata=[int(s) for s in med["size"].values],
        hovertemplate="%{y}: %{x} dias (mediana) · %{customdata} itens<extra></extra>"))
    return _estilo(fig, horizontal=True)


def _fig_situacao_chegada(df: pd.DataFrame) -> go.Figure:
    """Quanto do grid já chegou ao destino × ainda em aberto (rosca)."""
    if "data_chegada_destino" not in df.columns:
        return _fig_vazia()
    che = _dt_naive(df["data_chegada_destino"])
    chegou, aberto = int(che.notna().sum()), int(che.isna().sum())
    if chegou + aberto == 0:
        return _fig_vazia()
    fig = go.Figure(go.Pie(
        labels=["Chegou ao destino", "Em aberto"], values=[chegou, aberto],
        hole=0.58, sort=False, direction="clockwise",
        marker=dict(colors=[COR_OK, COR_WARN]),
        textinfo="label+percent",
        hovertemplate="%{label}: %{value} itens (%{percent})<extra></extra>"))
    fig.update_layout(
        margin=dict(l=8, r=8, t=8, b=8),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12, color="#212529"), showlegend=False,
        annotations=[dict(text=f"{_fmt(chegou + aberto)}<br>itens", x=0.5, y=0.5,
                          font=dict(size=15, family=_FONT), showarrow=False)])
    return fig


def _fig_itens_aberto_idade(df: pd.DataFrame) -> go.Figure:
    """Idade dos itens ainda EM ABERTO (sem chegada no destino), até hoje.
    Semáforo: mais velho sem chegar = mais crítico. Nota: NÃO uso max(data) como
    'agora' — há uma chegada com data futura (17/12/2026, erro de digitação) que
    puxaria a referência e envelheceria tudo; o relógio real é o honesto aqui."""
    if not {"data_insercao", "data_chegada_destino"}.issubset(df.columns):
        return _fig_vazia()
    ins = _dt_naive(df["data_insercao"])
    che = _dt_naive(df["data_chegada_destino"])
    ref = pd.Timestamp.now().normalize()
    idade = (ref - ins[che.isna()]).dt.days.dropna()
    idade = idade[idade >= 0]
    if idade.empty:
        return _fig_vazia("Nenhum item em aberto com data.")
    labels = ["Até 30 dias", "30 a 60 dias", "60 a 90 dias", "Mais de 90 dias"]
    vals = [int((idade < 30).sum()), int(((idade >= 30) & (idade < 60)).sum()),
            int(((idade >= 60) & (idade <= 90)).sum()), int((idade > 90).sum())]
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=[COR_OK, COR_WARN, "#EA580C", COR_CRIT],
        text=vals, textposition="outside",
        hovertemplate="%{x} em aberto: %{y} itens<extra></extra>"))
    fig.update_yaxes(rangemode="tozero")
    return _estilo(fig)


def _kpis_grid(df: pd.DataFrame) -> list[KPI]:
    """Grid por status da operação + quarentena + tempo médio até o destino."""
    total = len(df)
    col = "status_operacao_display"

    def cnt(v: str) -> int:
        return int((df[col] == v).sum()) if col in df.columns else 0

    quar = 0
    if "teve_quarentena" in df.columns:
        q = df["teve_quarentena"].astype(str).str.strip().str.lower()
        quar = int(q.isin(["1", "true", "sim"]).sum())
    tdest = _dias_etapa(df, "data_insercao", "data_chegada_destino")
    tdest_med = int(tdest.median()) if len(tdest) else None

    return [
        KPI(label="Grid (total)", valor=_fmt(total), icone="bi-grid-3x3-gap", cor=COR_NESTLE),
        KPI(label="Em estoque na Golden Sat", valor=_fmt(cnt("Equipamento na Base")),
            icone="bi-box-seam", cor=COR_OK),
        KPI(label="No destino", valor=_fmt(cnt("No Destino")),
            icone="bi-geo-alt", cor=COR_NESTLE),
        KPI(label="Em viagem", valor=_fmt(cnt("Em Viagem")),
            icone="bi-truck", cor=COR_WARN),
        KPI(label="Estoque cliente", valor=_fmt(cnt("Estoque Cliente")),
            icone="bi-tree", cor=COR_OK),
        KPI(label="Tempo médio até destino",
            valor=(f"{tdest_med} dias" if tdest_med is not None else "—"),
            icone="bi-hourglass-split", cor=COR_NESTLE),
        KPI(label="Em quarentena", valor=_fmt(quar),
            icone="bi-exclamation-triangle", cor=COR_CRIT,
            marker_cor=COR_CRIT if quar > 0 else None, marker_alarm=quar > 0),
    ]


_GRID_TABELA_COLS = [
    ("equipamento_identificador", "ID"),
    ("equipamento_cliente", "Cliente"),
    ("equipamento_modelo", "Modelo"),
    ("destino", "Destino"),
    ("status_operacao_display", "Status"),
    ("container", "Container"),
    ("bl", "BL"),
]


def _tabela_grid(df: pd.DataFrame) -> dash_table.DataTable:
    cols = [(c, l) for c, l in _GRID_TABELA_COLS if c in df.columns]
    tab = df[[c for c, _ in cols]].copy()
    tab.columns = [l for _, l in cols]
    return dash_table.DataTable(
        id=f"{PREFIX}-grid-tabela",
        data=tab.fillna("").astype(str).to_dict("records"),
        columns=[{"name": l, "id": l} for l in tab.columns],
        page_size=15, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"}, style_as_list_view=True,
        style_header={"backgroundColor": COR_NESTLE, "color": "white",
                      "fontWeight": "600", "border": "none"},
        style_cell={"fontFamily": _FONT, "fontSize": "0.85rem",
                    "padding": "8px 10px", "textAlign": "left", "maxWidth": 220,
                    "overflow": "hidden", "textOverflow": "ellipsis"},
        style_data_conditional=[{"if": {"row_index": "odd"},
                                 "backgroundColor": "#F8F9FA"}])


def _tab_grid(df: pd.DataFrame) -> html.Div:
    """Aba Grid: status da operação + destinos + inserções + tabela (sem SLA)."""
    return html.Div(
        [
            html.Div(f"{_fmt(len(df))} registros no grid", className="text-muted small mb-3"),
            _kpi_row(_kpis_grid(df)),
            _sub_header("bi-bar-chart-line", "Status e destinos"),
            dbc.Row(dbc.Col(
                _card_grafico("Grid por status da operação",
                              _graph(_fig_por_coluna(df, "status_operacao_display",
                                                     cores=_COR_STATUS, unidade="itens"),
                                     _gid("gr-status"))),
                lg=12), className="g-3 mb-1"),
            dbc.Row([
                dbc.Col(_card_grafico("Grid por destino (exterior)",
                                      _graph(_fig_por_coluna(df, "destino", normalizar=True,
                                                             unidade="itens", excluir_vazio=True),
                                             _gid("gr-destino"))),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Grid por local de entrega (fazenda)",
                                      _graph(_fig_por_coluna(df, "local_entrega_nome",
                                                             unidade="itens", excluir_vazio=True),
                                             _gid("gr-local-entrega"))),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            _sub_header("bi-hourglass-split", "Tempos da cadeia (computados das datas)"),
            dbc.Row([
                dbc.Col(_card_grafico("Faixa de SLA — tempo por etapa (mediana, dias)",
                                      _graph(_fig_sla_etapas(df), f"{PREFIX}-gr-sla")),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Chegada no destino em dias",
                                      _graph(_fig_chegada_dias(df), f"{PREFIX}-gr-chegada")),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            dbc.Row(dbc.Col(
                _card_grafico("Tempo até o destino por destino (mediana, dias)",
                              _graph(_fig_tempo_por_destino(df), f"{PREFIX}-gr-tempo-dest"),
                              sub="Quais rotas são as mais lentas (só destinos com ≥ 5 itens)"),
                lg=12), className="g-3 mb-1"),
            _sub_header("bi-hourglass-bottom", "Chegada e pendências"),
            dbc.Row([
                dbc.Col(_card_grafico("Situação da chegada",
                                      _graph(_fig_situacao_chegada(df), f"{PREFIX}-gr-situacao"),
                                      sub="Quanto do grid já chegou ao destino × ainda em aberto"),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Itens em aberto por tempo parado",
                                      _graph(_fig_itens_aberto_idade(df), f"{PREFIX}-gr-aberto-idade"),
                                      sub="Há quanto tempo estão em aberto (até hoje); "
                                          "itens em aberto sem data de inserção ficam de fora"),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            _sub_header("bi-diagram-3", "Cadeia e fornecedores"),
            dbc.Row([
                dbc.Col(_card_grafico("Container por porto/local",
                                      _graph(_fig_por_coluna(df, "local", normalizar=True,
                                                             unidade="containers", excluir_vazio=True),
                                             f"{PREFIX}-gr-porto")),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Grid por fornecedor",
                                      _graph(_fig_por_coluna(df, "equipamento_cliente",
                                                             unidade="itens"),
                                             _gid("gr-fornecedor"))),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            dbc.Row(dbc.Col(
                _card_grafico("Inserções por mês (data de inserção)",
                              _graph(_fig_serie_mensal(df, "data_insercao", "inserções"),
                                     f"{PREFIX}-gr-insercoes", altura=340)),
                lg=12), className="g-3 mb-1"),
            _sub_header("bi-table", "Dados do grid"),
            dbc.Row(dbc.Col(
                dbc.InputGroup([
                    dbc.InputGroupText(html.I(className="bi bi-search")),
                    dbc.Input(id=f"{PREFIX}-grid-busca", type="text", debounce=True,
                              placeholder="Buscar por ID, container, BL, destino..."),
                ]), md=6), className="mb-2"),
            _tabela_grid(df),
            _preview_dados(df),
        ],
        className="pt-4")


def _tab_viagens(df: pd.DataFrame) -> html.Div:
    """Aba Viagens: KPIs (finalizadas × em viagem) + por mês/destino/fazenda."""
    return html.Div(
        [
            html.Div(f"{_fmt(len(df))} viagens", className="text-muted small mb-3"),
            _kpi_row(_kpis_viagens(df)),
            _sub_header("bi-bar-chart-line", "Volume e destinos"),
            dbc.Row(dbc.Col(
                _card_grafico("Viagens iniciadas × finalizadas por mês",
                              _graph(_fig_fluxo_viagens(df),
                                     f"{PREFIX}-vg-fluxo", altura=340),
                              sub="Barras lado a lado: quando a de iniciadas passa a de "
                                  "finalizadas, o backlog em aberto cresce"),
                lg=12), className="g-3 mb-1"),
            dbc.Row(dbc.Col(
                _card_grafico("Viagens por mês (data de início)",
                              _graph(_fig_serie_mensal(df, "data_inicio", "viagens"),
                                     f"{PREFIX}-vg-mes", altura=340)),
                lg=12), className="g-3 mb-1"),
            dbc.Row([
                dbc.Col(_card_grafico("Viagens por destino final",
                                      _graph(_fig_por_coluna(df, "destino_final",
                                                             normalizar=True, unidade="viagens"),
                                             _gid("vg-destino"))),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Viagens por fazenda de origem",
                                      _graph(_fig_por_coluna(df, "fazenda_origem_nome",
                                                             unidade="viagens"),
                                             _gid("vg-fazenda"))),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            _sub_header("bi-hourglass-split", "Tempo das viagens"),
            dbc.Row([
                dbc.Col(_card_grafico("Duração das viagens (início → chegada)",
                                      _graph(_fig_duracao_viagem(df),
                                             f"{PREFIX}-vg-duracao")),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Viagens finalizadas por mês",
                                      _graph(_fig_serie_mensal(df, "finalizada_em", "viagens"),
                                             f"{PREFIX}-vg-finalizadas")),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            _preview_dados(df),
        ],
        className="pt-4")


def _mapa_equipamentos(df: pd.DataFrame, zoom_bias: float = 0.0):
    """Equipamentos plotados pelo GPS real, coloridos por status de estoque.
    `zoom_bias` afasta a câmera (usado no telão, que é bem mais largo e cortava
    o Norte-Sul). Retorna (figura, n_pontos)."""
    if not {"latitude", "longitude"}.issubset(df.columns):
        return _fig_vazia("Sem coordenadas."), 0
    lat = pd.to_numeric(df["latitude"], errors="coerce")
    lon = pd.to_numeric(df["longitude"], errors="coerce")
    ok = lat.notna() & lon.notna() & (lat.between(-60, 72)) & (lon.between(-180, 180)) & (lat != 0)
    g = df[ok].copy()
    g["_lat"], g["_lon"] = lat[ok], lon[ok]
    # Só posições CONFIÁVEIS: "Equipamento na Base" deveria estar no Brasil, mas
    # 2/3 vêm com GPS congelado de viagens antigas (aparecem na Europa/Ásia).
    # "Em Viagem" (em trânsito) e "No Destino" (entregue) são as posições
    # coerentes — o resto polui o mapa com fantasmas.
    if "status_estoque_display" in g.columns:
        g = g[g["status_estoque_display"].astype(str).isin(_MAPA_STATUS)]
    if g.empty:
        return _fig_vazia("Sem posições confiáveis (em viagem / no destino)."), 0
    import math
    lat_v, lon_v = g["_lat"], g["_lon"]
    # Enquadra o GROSSO dos equipamentos: caixa do percentil 5–95 (ignora pontos
    # isolados no Pacífico/Ásia que puxavam o zoom lá pra baixo e faziam o mapa
    # mundi repetir de lado). Centro = MEIO da caixa (não a mediana, que caía na
    # Europa e cortava o Brasil). Piso de zoom = 2.2: abaixo disso o mundo se
    # repete em telas largas (Plotly/mapbox não desliga o "world copies").
    lat_lo, lat_hi = lat_v.quantile(0.05), lat_v.quantile(0.95)
    lon_lo, lon_hi = lon_v.quantile(0.05), lon_v.quantile(0.95)
    clat = float((lat_lo + lat_hi) / 2)
    clon = float((lon_lo + lon_hi) / 2)
    span = max(lat_hi - lat_lo, lon_hi - lon_lo, 1.0)
    # Piso de zoom evita o "world copies" (mundo repetido de lado) em telas
    # largas. No telão a largura do mapa é limitada (container centrado), então
    # dá pra afastar mais (piso menor) e caber Brasil↔Europa no eixo Norte-Sul.
    piso = 1.2 if zoom_bias > 0 else 1.7
    zoom = max(piso, min(6.0, math.log2(360.0 / span) - 0.6 - zoom_bias))

    col = "status_estoque_display"
    g["_st"] = g[col].astype(str) if col in g.columns else "Equipamentos"
    # Agrega por célula (~0,1° ≈ 11 km) + status: um porto com 50 equipamentos
    # vira UMA bolha (tamanho ∝ quantidade), em vez de 50 pontos sobrepostos —
    # limpa o mapa e mostra onde está a massa.
    g["_cl"], g["_co"] = g["_lat"].round(1), g["_lon"].round(1)
    agg = (g.groupby(["_st", "_cl", "_co"])
           .agg(lat=("_lat", "mean"), lon=("_lon", "mean"), n=("_lat", "size"))
           .reset_index())

    def _size(n):
        return float(min(34.0, 7.0 + 3.3 * math.sqrt(n)))

    fig = go.Figure()
    for nome, sub in agg.groupby("_st"):
        cor = _COR_STATUS.get(str(nome), COR_NESTLE)
        tam = [_size(n) for n in sub["n"]]
        # brilho suave da mesma cor por baixo (o Scattermapbox não tem contorno
        # de marcador) — destaca a bolha do fundo claro sem pesar.
        fig.add_trace(go.Scattermapbox(
            lat=sub["lat"], lon=sub["lon"], mode="markers",
            marker=dict(size=[t + 7 for t in tam], color=cor, opacity=0.18),
            hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scattermapbox(
            lat=sub["lat"], lon=sub["lon"], mode="markers", name=str(nome),
            marker=dict(size=tam, color=cor, opacity=0.9),
            customdata=sub["n"],
            hovertemplate="%{customdata} equipamentos · " + str(nome) + "<extra></extra>"))
    fig.update_layout(
        mapbox=dict(style="carto-positron", center=dict(lat=clat, lon=clon), zoom=zoom),
        margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12),
        hoverlabel=dict(bgcolor="white", bordercolor=COR_NESTLE,
                        font=dict(family=_FONT, size=12, color="#212529")),
        legend=dict(orientation="h", yanchor="top", y=0.99, xanchor="left", x=0.01,
                    bgcolor="rgba(255,255,255,0.85)", bordercolor="#E5E7EB",
                    borderwidth=1, font=dict(size=11)))
    return fig, len(g)


def _mapa_card(df: pd.DataFrame) -> dbc.Card:
    fig, n = _mapa_equipamentos(df)
    return dbc.Card(
        dbc.CardBody([
            html.Div("Equipamentos em campo (GPS real)", className="fw-semibold"),
            html.Div(f"{_fmt(n)} em viagem ou no destino · os 'na Base' foram omitidos "
                     "(GPS congelado de viagens antigas os plotava no exterior)",
                     className="text-muted small mb-2"),
            _graph(fig, f"{PREFIX}-eq-mapa", altura=440),
        ]),
        className="h-100 shadow-sm")


def _tab_equipamentos(df: pd.DataFrame) -> html.Div:
    """Aba Equipamentos: KPIs de status + por modelo/status + mapa GPS."""
    return html.Div(
        [
            html.Div(f"{_fmt(len(df))} equipamentos", className="text-muted small mb-3"),
            _kpi_row(_kpis_equipamentos(df)),
            _sub_header("bi-bar-chart-line", "Distribuição do parque"),
            dbc.Row([
                dbc.Col(_card_grafico("Equipamentos por modelo",
                                      _graph(_fig_por_coluna(df, "modelo_display"),
                                             _gid("eq-modelo"))),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Equipamentos por status de estoque",
                                      _graph(_fig_por_coluna(df, "status_estoque_display",
                                                             cores=_COR_STATUS),
                                             _gid("eq-status"))),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            _sub_header("bi-diagram-3", "Alocação e composição"),
            dbc.Row([
                dbc.Col(_card_grafico("Equipamentos por fazenda de destino",
                                      _graph(_fig_por_coluna(df, "fazenda_destino_nome",
                                                             unidade="equipamentos"),
                                             _gid("eq-fazenda"))),
                        lg=6, className="mb-2"),
                dbc.Col(_card_grafico("Equipamentos por cliente",
                                      _graph(_fig_por_coluna(df, "cliente",
                                                             unidade="equipamentos"),
                                             _gid("eq-cliente"))),
                        lg=6, className="mb-2"),
            ], className="g-3"),
            dbc.Row(dbc.Col(
                _card_grafico("Status de estoque por modelo",
                              _graph(_fig_status_por_modelo(df),
                                     f"{PREFIX}-eq-status-modelo")),
                lg=12), className="g-3 mb-1"),
            _sub_header("bi-geo", "Onde estão os equipamentos"),
            dbc.Row(dbc.Col(_mapa_card(df), lg=12), className="g-3 mb-2"),
            _preview_dados(df),
        ],
        className="pt-4")


# ============================================
# Abas (uma por recurso)
# ============================================

def _preview_dados(df: pd.DataFrame) -> html.Details:
    """Preview recolhível das colunas disponíveis, para orientar a montagem
    dos gráficos. Fica fechado por padrão pra não poluir o canvas."""
    return html.Details(
        [
            html.Summary(
                "Ver dados (amostra) — colunas disponíveis para os gráficos",
                className="text-muted",
                style={"cursor": "pointer"},
            ),
            html.Div(
                dbc.Table.from_dataframe(
                    df.head(20), striped=True, bordered=False, hover=True,
                    responsive=True, size="sm",
                ),
                className="mt-2",
                style={"maxHeight": "420px", "overflow": "auto"},
            ),
        ],
        className="mt-3",
    )


def _aba(df: pd.DataFrame, kpis: "list[KPI] | None" = None,
         graficos=None) -> html.Div:
    blocos = [
        html.Div(
            f"{len(df)} registros · {len(df.columns)} colunas",
            className="text-muted small mb-3",
        )
    ]
    if kpis:
        blocos.append(_kpi_row(kpis))
    if graficos is not None:
        blocos.append(graficos)
    if not kpis and graficos is None:
        # Aba ainda sem nada montado: placeholder de canvas em branco.
        blocos.append(
            dbc.Alert(
                [
                    html.I(className="bi bi-easel me-2"),
                    "Aba pronta para montar os gráficos do zero.",
                ],
                color="light",
                className="border text-muted",
            )
        )
    blocos.append(_preview_dados(df))
    return html.Div(blocos, className="pt-4")


def _banner_exemplo() -> dbc.Alert:
    return dbc.Alert(
        [
            html.I(className="bi bi-info-circle me-2"),
            html.Strong("Dados de exemplo. "),
            "A API GS Controller ainda não está conectada. Assim que "
            "NESTLE_API_BASE e NESTLE_API_TOKEN entrarem no .env e a ingestão "
            "rodar, este Hub passa a ler os dados reais automaticamente.",
        ],
        color="warning",
        className="mb-4",
    )


def _acesso_indisponivel() -> dbc.Container:
    return dbc.Container(
        dbc.Alert(
            [
                html.I(className="bi bi-lock me-2"),
                "Acesso indisponível. Faça login como administrador ou use um "
                "link de acesso válido para esta operação.",
            ],
            color="secondary",
        ),
        className="py-5",
    )


# ============================================
# Filtro de período (Viagens = data_inicio; Grid = data_insercao; Equipamentos
# é snapshot → sem filtro). "Dias da semana"/"Placas" não se aplicam à Nestlé.
# ============================================

def _fazendas_disponiveis(dados: dict) -> list[str]:
    """Nomes de fazenda presentes nos 3 recursos (destino/entrega/origem)."""
    vals: set[str] = set()
    for key, col in [("equipamentos", "fazenda_destino_nome"),
                     ("grid", "local_entrega_nome"),
                     ("viagens", "fazenda_origem_nome")]:
        df = dados.get(key)
        if df is not None and col in df.columns:
            s = df[col].dropna().astype(str).str.strip()
            vals |= set(s[s != ""].unique())
    return sorted(vals)


def _barra_filtros(fazendas: list[str] | None = None) -> html.Div:
    op_faz = [{"label": "Todas as fazendas", "value": "__todas__"}]
    op_faz += [{"label": f, "value": f} for f in (fazendas or [])]
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col([
                        dbc.Label("Período", className="fw-semibold mb-1"),
                        dcc.Dropdown(
                            id=f"{PREFIX}-periodo-preset",
                            options=[{"label": l, "value": v} for v, l in PRESETS.items()],
                            value="tudo", clearable=False),
                    ], md=4, xs=12),
                    dbc.Col([
                        dbc.Label("Datas", className="fw-semibold mb-1"),
                        dcc.DatePickerRange(
                            id=f"{PREFIX}-periodo-datas", display_format="DD/MM/YYYY",
                            clearable=True, with_portal=True, max_date_allowed=date.today()),
                    ], md=4, xs=12),
                    dbc.Col([
                        dbc.Label("Fazenda", className="fw-semibold mb-1"),
                        dcc.Dropdown(
                            id=f"{PREFIX}-fazenda", options=op_faz,
                            value="__todas__", clearable=False),
                    ], md=4, xs=12),
                ],
                className="g-2",
            ),
            html.Div(_caption_periodo("tudo", None, None),
                     id=f"{PREFIX}-periodo-caption", className="text-muted small mt-2"),
        ],
        className="dashboard-filtros-global mb-3",
    )


def _filtrar_fazenda(df: pd.DataFrame, fazenda: str, col: str) -> pd.DataFrame:
    """Recorta o df por fazenda na coluna do recurso. 'Todas' = sem recorte."""
    if not fazenda or fazenda == "__todas__" or col not in df.columns:
        return df
    return df[df[col].astype(str).str.strip() == fazenda]


def _filtrar_periodo(df: pd.DataFrame, preset, start, end, date_col: str) -> pd.DataFrame:
    """Recorta o df pela coluna de data do recurso. 'tudo' = sem recorte."""
    if preset == "tudo" or date_col not in df.columns:
        return df
    return page_data.aplicar_filtros(df, preset, start, end, [], date_col=date_col)


def _caption_periodo(preset, start, end):
    if preset == "tudo":
        return [html.I(className="bi bi-calendar-range me-1"),
                "Todo o período · Equipamentos mostram o estado atual (snapshot)"]
    ini, fim = get_date_range(preset, start, end)
    return [html.I(className="bi bi-calendar-range me-1"),
            f"Viagens (início) e Grid (inserção) entre {ini.strftime('%d/%m/%Y')} "
            f"e {fim.strftime('%d/%m/%Y')} · Equipamentos = snapshot"]


# ============================================
# Painel de Alertas (o "Danger / Alerts" do control dashboard) — tudo computado
# do próprio dado da v2, sem depender de campo novo da plataforma.
# ============================================

def _alertas(dados: dict) -> list[dict]:
    """Alertas operacionais derivados do dado atual. Cada item: severidade,
    ícone, título, contagem e um recorte (df + colunas) pra listar."""
    eq, gr = dados.get("equipamentos"), dados.get("grid")
    hoje = pd.Timestamp.now().normalize()
    out: list[dict] = []

    # 1. Grid parado > 90 dias sem chegar ao destino (o backlog travado).
    if gr is not None and {"data_insercao", "data_chegada_destino"}.issubset(gr.columns):
        ins, che = _dt_naive(gr["data_insercao"]), _dt_naive(gr["data_chegada_destino"])
        idade = (hoje - ins).dt.days
        m = che.isna() & (idade > 90)
        sub = gr[m].copy()
        if len(sub):
            sub["_dias"] = idade[m]
            sub = sub.sort_values("_dias", ascending=False)
            out.append({"sev": "crit", "icone": "bi-hourglass-bottom",
                        "titulo": "Itens parados há mais de 90 dias (sem chegar ao destino)",
                        "n": len(sub), "df": sub, "cols": [
                            ("equipamento_identificador", "Equipamento"),
                            ("local_entrega_nome", "Fazenda"),
                            ("destino", "Destino"),
                            ("_dias", "Dias parado")]})

    # 2. Equipamentos extraviados.
    if eq is not None and "status_estoque_display" in eq.columns:
        sub = eq[eq["status_estoque_display"] == "Extraviado"].copy()
        if len(sub):
            out.append({"sev": "crit", "icone": "bi-exclamation-octagon",
                        "titulo": "Equipamentos extraviados",
                        "n": len(sub), "df": sub, "cols": [
                            ("identificador", "Equipamento"),
                            ("modelo_display", "Modelo"),
                            ("fazenda_destino_nome", "Fazenda")]})

    # 3. Chegada com data no futuro (erro de cadastro que suja os cálculos).
    if gr is not None and "data_chegada_destino" in gr.columns:
        che = _dt_naive(gr["data_chegada_destino"])
        m = che > hoje
        sub = gr[m].copy()
        if len(sub):
            sub["_data"] = che[m].dt.strftime("%d/%m/%Y")
            out.append({"sev": "warn", "icone": "bi-calendar-x",
                        "titulo": "Chegada com data no futuro (revisar cadastro)",
                        "n": len(sub), "df": sub, "cols": [
                            ("equipamento_identificador", "Equipamento"),
                            ("local_entrega_nome", "Fazenda"),
                            ("_data", "Data de chegada")]})

    return out


def _painel_alertas(dados: dict, limite: int = 40):
    """Bloco de alertas — tudo aberto na tela (aba dedicada). Cada alerta mostra
    a tabelinha dos itens afetados (até `limite`; o resto vira '+N outros')."""
    alertas = _alertas(dados)
    if not alertas:
        return html.Div(
            [html.I(className="bi bi-check-circle-fill me-2"), "Sem alertas no momento"],
            className="nestle-alertas-ok mb-3")

    total = sum(a["n"] for a in alertas)
    itens = []
    for a in alertas:
        cor = COR_CRIT if a["sev"] == "crit" else COR_WARN
        vis = a["df"].head(limite)
        thead = html.Thead(html.Tr([html.Th(lbl) for _, lbl in a["cols"]]))
        linhas = []
        for _, r in vis.iterrows():
            cels = []
            for c, _lbl in a["cols"]:
                v = r.get(c)
                cels.append(html.Td("—" if v is None or (isinstance(v, float) and pd.isna(v))
                                    else str(v)))
            linhas.append(html.Tr(cels))
        tabela = dbc.Table([thead, html.Tbody(linhas)], size="sm", hover=True,
                           borderless=True, className="nestle-alertas-tabela mb-0")
        corpo = [tabela]
        if a["n"] > limite:
            corpo.append(html.Div(f"+ {a['n'] - limite} outros", className="text-muted small mt-1"))
        cabecalho = html.Div([
            html.I(className=f"bi {a['icone']} me-2", style={"color": cor}),
            html.Span(f"{a['n']} ", className="fw-bold", style={"color": cor}),
            html.Span(a["titulo"]),
        ], className="nestle-alertas-titulo")
        itens.append(html.Div(
            [cabecalho, html.Div(corpo, className="nestle-alertas-corpo")],
            className="nestle-alertas-item"))

    header = html.Div([
        html.I(className="bi bi-exclamation-triangle-fill me-2"),
        html.Span("Alertas", className="fw-bold"),
        dbc.Badge(str(total), color="danger", pill=True, className="ms-2"),
    ], className="nestle-alertas-header")
    return dbc.Card(dbc.CardBody([header] + itens),
                    className="nestle-alertas shadow-sm mb-3")


def _rotulo_alertas(dados: dict) -> str:
    """Rótulo da aba Alertas com a contagem total (ex.: 'Alertas (71)')."""
    total = sum(a["n"] for a in _alertas(dados))
    return f"Alertas ({total})" if total else "Alertas"


def _tab_alertas(dados: dict) -> html.Div:
    """Aba Alertas: pontos de atenção da operação inteira (computados do dado)."""
    return html.Div(
        [
            html.Div("Pontos de atenção da operação · clique num alerta para ver "
                     "os itens afetados", className="text-muted small mb-3"),
            _painel_alertas(dados),
        ],
        className="pt-4")


# ============================================
# Visualização (telão): telas rotativas dos gráficos, agrupadas por recurso.
# Mesma mecânica do Carrefour (JS de rotação/fullscreen em base_operacao +
# assets/tv_paginacao.js). CSS scoped em assets/nestle.css (.nestle-tv).
# ============================================

def _tv_graph(fig: go.Figure, gid: str, altura: str = "100%") -> dcc.Graph:
    return dcc.Graph(
        id=gid, figure=fig, style={"height": altura, "width": "100%"},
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


def _tv_logos_bar(dashboard) -> html.Div:
    op_nome = html.Div(
        [html.Div("Operação", className="dashboard-tv-op-eyebrow"),
         html.Div(dashboard.titulo, className="dashboard-tv-op-nome")],
        className="dashboard-tv-op-bloco",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {})
    return html.Div(
        [
            dbc.Row([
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
                dbc.Col(dbc.Button(html.I(className="bi bi-arrows-fullscreen"),
                                   id=f"{PREFIX}-fullscreen-btn", color="link", size="sm",
                                   className="dashboard-fullscreen-btn",
                                   title="Expandir para tela cheia (ESC para sair)"),
                        width="auto"),
                dbc.Col(dbc.Button([html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                                   id=f"{PREFIX}-tv-voltar-btn", color="link", size="sm",
                                   className="dashboard-tv-voltar-btn",
                                   title="Voltar para os dashboards"), width="auto"),
            ], align="center", className="dashboard-tv-header g-2"),
            op_nome,
        ],
        className="dashboard-tv-logos-bar")


# Seções da Visualização: (nome, ícone, [(titulo, fig)]).
def _secoes_viz(dados: dict):
    eq, vg, gr = dados["equipamentos"], dados["viagens"], dados["grid"]
    return [
        ("Equipamentos", "bi-cpu", [
            ("Equipamentos por modelo", _fig_por_coluna(eq, "modelo_display")),
            ("Equipamentos por status de estoque",
             _fig_por_coluna(eq, "status_estoque_display", cores=_COR_STATUS)),
            ("Equipamentos por fazenda de destino",
             _fig_por_coluna(eq, "fazenda_destino_nome", unidade="equipamentos")),
            ("Status de estoque por modelo", _fig_status_por_modelo(eq)),
        ]),
        ("Viagens", "bi-truck", [
            ("Viagens por mês", _fig_serie_mensal(vg, "data_inicio", "viagens")),
            ("Viagens por destino final",
             _fig_por_coluna(vg, "destino_final", normalizar=True, unidade="viagens")),
            ("Viagens por fazenda de origem",
             _fig_por_coluna(vg, "fazenda_origem_nome", unidade="viagens")),
            ("Duração das viagens (início → chegada)", _fig_duracao_viagem(vg)),
            ("Viagens iniciadas × finalizadas por mês", _fig_fluxo_viagens(vg)),
        ]),
        ("Grid", "bi-grid-3x3-gap", [
            ("Grid por status da operação",
             _fig_por_coluna(gr, "status_operacao_display", cores=_COR_STATUS, unidade="itens")),
            ("Grid por destino (exterior)",
             _fig_por_coluna(gr, "destino", normalizar=True, unidade="itens", excluir_vazio=True)),
            ("Grid por local de entrega (fazenda)",
             _fig_por_coluna(gr, "local_entrega_nome", unidade="itens", excluir_vazio=True)),
            ("SLA — tempo por etapa (mediana, dias)", _fig_sla_etapas(gr)),
            ("Chegada no destino em dias", _fig_chegada_dias(gr)),
            ("Tempo até o destino por destino", _fig_tempo_por_destino(gr)),
            ("Situação da chegada", _fig_situacao_chegada(gr)),
            ("Itens em aberto por tempo parado", _fig_itens_aberto_idade(gr)),
            ("Inserções por mês", _fig_serie_mensal(gr, "data_insercao", "inserções")),
        ]),
    ]


def _kpis_viz(dados: dict) -> list[KPI]:
    eq, vg, gr = dados["equipamentos"], dados["viagens"], dados["grid"]

    def c(df, col, v):
        return int((df[col] == v).sum()) if col in df.columns else 0

    return [
        KPI(label="Equipamentos", valor=_fmt(len(eq)), icone="bi-cpu", cor=COR_NESTLE),
        KPI(label="Em estoque na Golden Sat",
            valor=_fmt(c(eq, "status_estoque_display", "Equipamento na Base")),
            icone="bi-box-seam", cor=COR_OK),
        KPI(label="Viagens", valor=_fmt(len(vg)), icone="bi-truck", cor=COR_NESTLE),
        KPI(label="Em viagem", valor=_fmt(c(vg, "status_display", "Em Viagem")),
            icone="bi-truck-front", cor=COR_WARN),
        KPI(label="Grid (itens)", valor=_fmt(len(gr)), icone="bi-grid-3x3-gap", cor=COR_NESTLE),
        KPI(label="No destino", valor=_fmt(c(gr, "status_operacao_display", "No Destino")),
            icone="bi-geo-alt", cor=COR_NESTLE),
    ]


def _tab_visualizacao(dados: dict) -> html.Div:
    kpis = _kpis_viz(dados)
    kpis_row = dbc.Row([dbc.Col(KPICard(k)) for k in kpis],
                       className="g-3 dashboard-tv-kpis mb-4 row-cols-2 row-cols-md-3 row-cols-xl-6")

    pgs = []
    idx = 0
    for nome, icone, specs in _secoes_viz(dados):
        cards = [tv_chart_card(t, _tv_graph(f, f"{PREFIX}-viz-{i}-{idx}"))
                 for i, (t, f) in enumerate(specs)]
        if not cards:
            continue
        n_telas = max(1, -(-len(cards) // _TV_POR_PAGINA))
        por_tela = -(-len(cards) // n_telas)
        fatias = [cards[i:i + por_tela] for i in range(0, len(cards), por_tela)]
        for j, fat in enumerate(fatias):
            pgs.append(_tv_pagina(fat, idx == 0,
                                  titulo=_tv_titulo(nome, icone, j + 1, len(fatias))))
            idx += 1

    # Tela do mapa (equipamentos GPS) — no telão a tela é bem mais larga; sem
    # ajuste o mapa vira uma tira e corta Brasil/Europa. Afasta a câmera
    # (zoom_bias) e limita a largura pra virar um retângulo equilibrado, centrado.
    mapa_fig, _n = _mapa_equipamentos(dados["equipamentos"], zoom_bias=0.9)
    mapa_wrap = html.Div(
        _tv_graph(mapa_fig, f"{PREFIX}-viz-mapa", altura="74vh"),
        style={"maxWidth": "1750px", "width": "100%", "margin": "0 auto"})
    mapa_card = tv_chart_card("Equipamentos no mapa (GPS real)", mapa_wrap)
    pgs.append(_tv_pagina([mapa_card], ativa=False, grade=False,
                          titulo=_tv_titulo("Equipamentos — mapa", "bi-geo", 1, 1)))

    miolo = html.Div(pgs, className="dashboard-tv-pages",
                     **{"data-tv-rotate-secs": str(_TV_ROTACAO_SEGUNDOS)})
    return html.Div([kpis_row, miolo, _tv_nav(len(pgs))],
                    className="dashboard-tv-mode nestle-tv pt-2")


def layout(**_kwargs):
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    if dashboard is None:
        return dbc.Container(
            html.H1("Operação Nestlé não encontrada"), className="py-5"
        )

    if not is_admin() and not cliente_autenticado(DASHBOARD_ID):
        return _acesso_indisponivel()

    dados, usando_exemplo = _carregar()

    voltar = dbc.Button(
        [html.I(className="bi bi-arrow-left me-1"), "Home"],
        href="/", color="link", className="dashboard-voltar",
    )

    abas = dbc.Tabs(
        [
            dbc.Tab(html.Div(_tab_viagens(dados["viagens"]), id=f"{PREFIX}-tab-viagens"),
                    label="Viagens", tab_id="nestle-viagens"),
            dbc.Tab(html.Div(_tab_equipamentos(dados["equipamentos"]),
                             id=f"{PREFIX}-tab-equipamentos"),
                    label="Equipamentos", tab_id="nestle-equipamentos"),
            dbc.Tab(html.Div(_tab_grid(dados["grid"]), id=f"{PREFIX}-tab-grid"),
                    label="Grid", tab_id="nestle-grid"),
            dbc.Tab(html.Div(_tab_alertas(dados), id=f"{PREFIX}-tab-alertas"),
                    label=_rotulo_alertas(dados), tab_id="nestle-alertas-tab"),
            dbc.Tab(html.Div(_tab_visualizacao(dados), id=f"{PREFIX}-tab-viz"),
                    label="Visualização", tab_id="aba-visualizacao"),
        ],
        id=f"{PREFIX}-tabs",
        active_tab="nestle-viagens",
        className="dashboard-tabs",
    )

    # Toolbar: à esquerda o selo "atualizado em ..."; à direita as ações
    # (Atualizar agora + Exportar Excel + Exportar PDF).
    toolbar = html.Div(
        [
            _selo_atualizacao(),
            html.Div(
                [
                    BotaoAtualizar(f"{PREFIX}-refresh", label="Atualizar agora"),
                    BotaoExportarExcel(f"{PREFIX}-export"),
                    BotaoExportarPDF(f"{PREFIX}-pdf"),
                ],
                className="d-flex gap-2",
            ),
        ],
        className="nestle-toolbar d-flex justify-content-between align-items-center "
                  "flex-wrap gap-2 mb-3",
    )

    conteudo = [_tv_logos_bar(dashboard)]  # visível só em tv-mode-active (CSS)
    if usando_exemplo:
        conteudo.append(_banner_exemplo())
    conteudo.append(toolbar)
    conteudo.append(_barra_filtros(_fazendas_disponiveis(dados)))
    conteudo.append(dcc.Store(id=f"{PREFIX}-xfilter", data=None))
    conteudo.append(html.Div(id=f"{PREFIX}-xfilter-info", className="mb-2"))
    conteudo.append(abas)
    conteudo.append(dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID))

    return html.Div(
        [
            voltar,
            PageLayout(
                titulo=dashboard.titulo,
                subtitulo=dashboard.descricao,
                logo=dashboard.logo,
                ocultar_admin_nav=True,
                children=conteudo,
            ),
        ],
        className="dashboard-operacao-page",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )


# ============================================
# Callbacks — Atualizar agora + Exportar Excel
# ============================================

@callback(
    Output(f"{PREFIX}-refresh-trigger", "data"),
    Input(f"{PREFIX}-refresh-btn", "n_clicks"),
    State(f"{PREFIX}-refresh-trigger", "data"),
    running=running_atualizar(f"{PREFIX}-refresh", label="Atualizar agora"),
    prevent_initial_call=True,
)
def _nestle_atualizar(_n_clicks, token):
    """Repuxa os 3 recursos da API v2 (espelho) e invalida o cache; o clientside
    irmão recarrega o browser, que relê as tabelas atualizadas."""
    try:
        ingest_gscontroller.ingerir_todas_gsc()
    except Exception:
        pass
    try:
        cache.invalidar()
    except Exception:
        pass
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
    prevent_initial_call=True,
)
def _nestle_exportar_excel(_n_clicks):
    """Exporta os 3 recursos (viagens/equipamentos/grid) em abas separadas de
    um único .xlsx — dado real da plataforma nova (GS Controller v2)."""
    dados, _ = _carregar()

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for nome, df in dados.items():
            (df if df is not None and not df.empty
             else pd.DataFrame()).to_excel(xw, sheet_name=nome[:31], index=False)
    return dcc.send_bytes(buf.getvalue(), filename=nome_arquivo("nestle_gscontroller"))


# ---- Filtro de período: re-renderiza as abas (Viagens/Grid recortados) -------

@callback(
    Output(f"{PREFIX}-periodo-preset", "value"),
    Input(f"{PREFIX}-periodo-datas", "start_date"),
    Input(f"{PREFIX}-periodo-datas", "end_date"),
    prevent_initial_call=True,
)
def _nestle_to_custom(start, end):
    return "custom" if (start and end) else dash.no_update


@callback(
    Output(f"{PREFIX}-tab-viagens", "children"),
    Output(f"{PREFIX}-tab-equipamentos", "children"),
    Output(f"{PREFIX}-tab-grid", "children"),
    Output(f"{PREFIX}-tab-viz", "children"),
    Output(f"{PREFIX}-periodo-caption", "children"),
    Input(f"{PREFIX}-periodo-preset", "value"),
    Input(f"{PREFIX}-periodo-datas", "start_date"),
    Input(f"{PREFIX}-periodo-datas", "end_date"),
    Input(f"{PREFIX}-fazenda", "value"),
    Input(f"{PREFIX}-xfilter", "data"),
    prevent_initial_call=True,
)
def _nestle_filtrar(preset, start, end, fazenda, xfilter):
    dados, _ = _carregar()

    def _prep(df, date_col, faz_col):
        df = _filtrar_periodo(df, preset, start, end, date_col)
        return _filtrar_fazenda(df, fazenda, faz_col)

    # Período + fazenda em cada recurso (equipamentos = snapshot, sem período).
    vg = _prep(dados["viagens"], "data_inicio", "fazenda_origem_nome")
    gr = _prep(dados["grid"], "data_insercao", "local_entrega_nome")
    eq = _filtrar_fazenda(dados["equipamentos"], fazenda, "fazenda_destino_nome")
    # Cross-filter: o foco recorta só a aba de onde veio o clique.
    vg = _aplicar_foco_n(vg, xfilter, "viagens")
    eq = _aplicar_foco_n(eq, xfilter, "equipamentos")
    gr = _aplicar_foco_n(gr, xfilter, "grid")
    # O telão (Visualização) segue período + fazenda, sem o foco de clique.
    dados_viz = {"viagens": _prep(dados["viagens"], "data_inicio", "fazenda_origem_nome"),
                 "equipamentos": _filtrar_fazenda(dados["equipamentos"], fazenda, "fazenda_destino_nome"),
                 "grid": _prep(dados["grid"], "data_insercao", "local_entrega_nome")}
    return (_tab_viagens(vg), _tab_equipamentos(eq),
            _tab_grid(gr), _tab_visualizacao(dados_viz),
            _caption_periodo(preset, start, end))


# ---- Cross-filter: captura o clique, mostra o chip e limpa (toggle) ----------

# Clicar numa barra focável guarda {tab, col, valor, norm} no store; clicar de
# novo no mesmo valor limpa (toggle). O chip ✕ também limpa.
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
        let valor = pt.y;            // todos os focáveis são barras horizontais
        if (valor === undefined || valor === null) return dc.no_update;
        valor = String(valor);
        if (atual && atual.tab === id.tab && atual.col === id.col
            && String(atual.valor) === valor) {
            return null;
        }
        return {tab: id.tab, col: id.col, valor: valor, norm: id.norm};
    }
    """,
    Output(f"{PREFIX}-xfilter", "data", allow_duplicate=True),
    Input({"type": f"{PREFIX}-xfgraf", "index": ALL, "tab": ALL,
           "col": ALL, "norm": ALL}, "clickData"),
    State(f"{PREFIX}-xfilter", "data"),
    prevent_initial_call=True,
)


_ABA_NOME = {"equipamentos": "Equipamentos", "viagens": "Viagens", "grid": "Grid"}


@callback(
    Output(f"{PREFIX}-xfilter-info", "children"),
    Input(f"{PREFIX}-xfilter", "data"),
)
def _nestle_xfilter_chip(xf):
    if not xf:
        return None
    aba = _ABA_NOME.get(xf.get("tab"), "")
    return dbc.Button(
        [html.I(className="bi bi-funnel-fill me-2"),
         f"Foco em {aba}: {xf.get('valor')}", html.I(className="bi bi-x-lg ms-2")],
        id=f"{PREFIX}-xfilter-clear", color="secondary", outline=True, size="sm",
        title="Clique para limpar o foco",
    )


@callback(
    Output(f"{PREFIX}-xfilter", "data", allow_duplicate=True),
    Input(f"{PREFIX}-xfilter-clear", "n_clicks"),
    prevent_initial_call=True,
)
def _nestle_xfilter_limpar(n):
    return None if n else dash.no_update


# ---- Busca na tabela do Grid: uma caixa que filtra ID/Container/BL/Destino ---

@callback(
    Output(f"{PREFIX}-grid-tabela", "filter_query"),
    Input(f"{PREFIX}-grid-busca", "value"),
    prevent_initial_call=True,
)
def _nestle_grid_busca(q):
    """Traduz a caixa de busca num filter_query nativo (OR entre as colunas de
    identificação). Vazio = sem filtro."""
    if not q or not str(q).strip():
        return ""
    termo = str(q).strip().replace('"', "")
    campos = ["ID", "Container", "BL", "Destino", "Cliente"]
    return " || ".join(f'{{{c}}} contains "{termo}"' for c in campos)


# ---- Exportar PDF: one-pager com os KPIs dos 3 recursos (respeita o período) -

def _pdf_bytes(dados: dict, titulo: str, periodo: "tuple | None") -> bytes:
    """PDF no PADRÃO ÚNICO do Hub (data/pdf_export.gerar_pdf_dashboard): logo do
    cliente no topo, marca-d'água Golden ao fundo, linha na cor da operação e
    rodapé. Combina os KPIs dos 3 recursos (Equipamentos/Viagens/Grid) num bloco
    só e leva os principais gráficos de cada um. Antes o Nestlé tinha um layout
    próprio (sem as marcas) — trocado pra padronizar com as demais operações.
    (`titulo` é mantido na assinatura por compat. com o callback.)"""
    dash_obj = page_data.dashboard_por_id(DASHBOARD_ID)
    eq, vg, gr = dados["equipamentos"], dados["viagens"], dados["grid"]
    kpis = _kpis_equipamentos(eq) + _kpis_viagens(vg) + _kpis_grid(gr)
    figuras = [
        ("Equipamentos por status de estoque",
         _fig_por_coluna(eq, "status_estoque_display", cores=_COR_STATUS)),
        ("Equipamentos por fazenda de destino",
         _fig_por_coluna(eq, "fazenda_destino_nome", unidade="equipamentos")),
        ("Viagens por mês", _fig_serie_mensal(vg, "data_inicio", "viagens")),
        ("Duração das viagens", _fig_duracao_viagem(vg)),
        ("Grid por status da operação",
         _fig_por_coluna(gr, "status_operacao_display", cores=_COR_STATUS, unidade="itens")),
        ("Grid por destino (exterior)",
         _fig_por_coluna(gr, "destino", normalizar=True, unidade="itens", excluir_vazio=True)),
        ("Situação da chegada", _fig_situacao_chegada(gr)),
        ("SLA — tempo por etapa (mediana, dias)", _fig_sla_etapas(gr)),
        ("Chegada no destino em dias", _fig_chegada_dias(gr)),
        ("Itens em aberto por tempo parado", _fig_itens_aberto_idade(gr)),
    ]
    return gerar_pdf_dashboard(
        dashboard=dash_obj, df=pd.DataFrame(), figuras=figuras, kpis=kpis,
        periodo=periodo,
    )


@callback(
    Output(f"{PREFIX}-pdf-download", "data"),
    Input(f"{PREFIX}-pdf-btn", "n_clicks"),
    State(f"{PREFIX}-periodo-preset", "value"),
    State(f"{PREFIX}-periodo-datas", "start_date"),
    State(f"{PREFIX}-periodo-datas", "end_date"),
    running=running_pdf(f"{PREFIX}-pdf"),
    prevent_initial_call=True,
)
def _nestle_exportar_pdf(_n, preset, start, end):
    dados, _ = _carregar()
    dados = {
        "viagens": _filtrar_periodo(dados["viagens"], preset, start, end, "data_inicio"),
        "equipamentos": dados["equipamentos"],
        "grid": _filtrar_periodo(dados["grid"], preset, start, end, "data_insercao"),
    }
    dash_obj = page_data.dashboard_por_id(DASHBOARD_ID)
    titulo = dash_obj.titulo if dash_obj else "Nestlé — GS Controller"
    periodo = None if preset == "tudo" else get_date_range(preset, start, end)
    pdf = _pdf_bytes(dados, titulo, periodo)
    return dcc.send_bytes(pdf, filename=nome_arquivo("nestle_gscontroller").replace(".xlsx", ".pdf"))


# ---- Visualização (telão): entrar em tela cheia + rotação; fullscreen; voltar -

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
