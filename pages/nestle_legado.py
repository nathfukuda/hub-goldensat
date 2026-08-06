"""Operação Nestlé — Legado (Grid Internacional / INT).

Segundo card da Nestlé: as informações ANTIGAS, do sistema legado (app Django
"Nestle", rotas /nestle/grid/...). Contraparte do card novo (pages/nestle.py,
GS Controller). Rota ESTÁTICA `/dashboards/nestle-legado` (order=10).

Desenhada do zero (padrão próprio, sem factory). Como o INT expõe UM grid só
(uma linha por equipamento), a página é uma VISÃO ÚNICA (sem abas), diferente
do card GS Controller que tem 3 recursos. Estado: CANVAS EM BRANCO — mostra a
contagem de registros e um preview das colunas; os indicadores serão montados
do zero.

Fonte: tabela `int_grid` em data/raw/api_data.db, espelhada por
data/ingest_intnestle.py (endpoint aberto /nestle/grid/api/). Enquanto
INT_API_BASE não entra no .env e a ingestão não roda, cai em DADOS DE EXEMPLO
(banner avisa). Assim que a tabela existir e tiver linhas, `_carregar` lê o real.

A string "register_page" precisa aparecer no arquivo para o scanner de páginas
do Dash importá-lo (ver dash/_pages.py); dash.register_page abaixo satisfaz isso.
"""

import sqlite3
import unicodedata
from datetime import date
from pathlib import Path

import dash
from dash import (Input, Output, State, callback, clientside_callback,
                  dash_table, dcc, html)
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from components.page_layout import PageLayout
from components.kpi_card import KPICard
from components.periodo_filter import PRESETS, get_date_range
# Modo TV (aba Visualização) reaproveitado da factory: montagem das telas
# rotativas + a barra de navegação + o JS de fullscreen. O comportamento de
# rotação vive no assets/tv_paginacao.js (global, auto-instala via observer).
from pages.base_operacao import (
    _JS_FULLSCREEN, _JS_TV_MODE, _JS_VOLTAR,
    _TV_POR_PAGINA, _TV_ROTACAO_SEGUNDOS,
    _tv_nav, tv_chart_card,
)
from data import nestle_clean, page_data
from data.schema import KPI
from auth import cliente_autenticado, is_admin


dash.register_page(
    __name__,
    path="/dashboards/nestle-legado",
    name="Nestlé — Legado",
    order=10,
)

DASHBOARD_ID = "nestle-legado"
PREFIX = "nestle-legado"

# Paleta da operação (validada com o validador da skill de dataviz, modo claro):
# azul = dados/fluxo operacional; dourado = destaque de marca (Golden Sat);
# verde/âmbar/vermelho = status (sempre com rótulo+ícone, nunca cor sozinha).
COR_NESTLE = "#0B5FA5"   # azul Nestlé — cor da operação (barras/mapa/fluxo)
COR_GOLDEN = "#B8860B"   # dourado Golden Sat — totais/baseline de contrato
COR_OK = "#16A34A"       # verde — estoque/positivo
COR_WARN = "#D97706"     # âmbar — atenção (danificado, faixa média)
COR_CRIT = "#DC2626"     # vermelho — alerta (quarentena, perdido, fora de operação)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"


# ============================================
# Carregamento (tabela real int_grid → fallback de exemplo)
# ============================================

def _df(colunas: list[str], linhas: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(linhas, columns=colunas)


# Amostra mínima só para o preview de colunas funcionar antes de o INT conectar.
# Colunas seguem os nomes REAIS da API do grid internacional (seção 4 da doc).
_GRID_EXEMPLO = _df(
    ["id", "id_planilha", "cliente", "modelo", "local_de_entrega",
     "status_operacao", "status_automatico", "data_envio", "data_insercao",
     "sla_insercao", "sla_maritimo", "bl", "container", "destino", "quarentena"],
    [
        (1, "517426", "Nestlé", "Tetis", "Patrocínio/MG", "Estoque Cliente", "Em Estoque", "2026-05-10", "2026-05-12", "3", "40", "MEDU111", "MRKU111", "BREMEN", 0),
        (2, "830408000367", "Nestlé", "Guardian", "Guaxupé/MG", "Em Viagem", "Em Viagem", "2026-06-01", "2026-06-03", "2", "38", "MSCU222", "TCLU222", "HAMBURG", 0),
        (3, "769459", "Nestlé", "Tetis", "Santos/SP", "No Destino", "No Destino", "2026-06-15", "2026-06-17", "4", "42", "HLXU333", "MRKU333", "ANTWERP", 1),
    ],
)


def _ler_tabela(tabela: str) -> "pd.DataFrame | None":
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


def _carregar() -> "tuple[pd.DataFrame, bool]":
    """Devolve (df, usando_exemplo). Lê int_grid; ausente/vazia → exemplo.
    Aplica a limpeza da operação Nestlé (tira teste/lixo, canoniza cliente)."""
    real = _ler_tabela("int_grid")
    if real is not None:
        return nestle_clean.limpar(real), False
    return nestle_clean.limpar(_GRID_EXEMPLO), True


# ============================================
# KPIs (construídos aos poucos, sobre as colunas reais)
# ============================================

def _sub_header(icone: str, texto: str) -> html.Div:
    """Rótulo pequeno de sub-seção (ícone + texto), pra dar hierarquia."""
    return html.Div(
        [html.I(className=f"bi {icone} me-2"), texto],
        className="text-muted small text-uppercase fw-semibold mb-2 mt-1",
        style={"letterSpacing": "0.04em"},
    )


def _kpi_grupos(grupos: "dict[str, list[KPI]]") -> html.Div:
    """Renderiza os KPIs em grupos rotulados (Operação × Alertas)."""
    blocos = []
    for (titulo, icone), kpis in grupos.items():
        blocos.append(_sub_header(icone, titulo))
        blocos.append(dbc.Row(
            [dbc.Col(KPICard(k), lg=3, md=4, sm=6, className="mb-3") for k in kpis],
            className="g-3 mb-1",
        ))
    return html.Div(blocos, className="mb-2")


def _kpis_legado(df: pd.DataFrame) -> "dict[tuple, list[KPI]]":
    tem_status = "status_operacao" in df.columns
    # "Alertas / Quarentena" (Danger / Alerts) = equipamentos marcados como
    # quarentena (campo `quarentena` = 1). Confirmado contra o Power BI (=3).
    quarentena = 0
    if "quarentena" in df.columns:
        q = pd.to_numeric(df["quarentena"], errors="coerce").fillna(0)
        quarentena = int((q > 0).sum())
    # "Quantidade em contrato" = soma da quantidade contratada por cliente,
    # da Lista de Clientes (tabela int_clientes, não vem do grid).
    qtd_contrato = 0
    cli = _ler_tabela("int_clientes")
    if cli is not None and "quantidade" in cli.columns:
        qtd_contrato = int(pd.to_numeric(cli["quantidade"], errors="coerce").fillna(0).sum())
    # "Em estoque na Golden Sat" = equipamento na base (status "Equipamento na
    # Base") — por localização, todos os clientes.
    na_base = int((df["status_operacao"] == "Equipamento na Base").sum()) if tem_status else 0
    # "Em estoque nas fazendas" = status "Estoque Cliente", só fazendas de
    # verdade (tira Corteva/Prysmian/Controle/Golden). Bate com o gráfico.
    est_faz = 0
    if tem_status:
        est = df[df["status_operacao"] == "Estoque Cliente"]
        est_faz = len(nestle_clean.so_fazendas(est))
    # "Em trânsito" = status "Em viagem" (todos, contagem operacional).
    transito = int((df["status_operacao"] == "Em viagem").sum()) if tem_status else 0
    # "Aguardando logística reversa" = status "Retirado, Ag. Envio" (equipamento
    # retirado no destino, aguardando o envio de volta). Confirmado contra o
    # Power BI (destinos batem: Masiques/Molenbergnatie/Bremen/Avenches/Romont).
    aguard_reversa = int((df["status_operacao"] == "Retirado, Ag. Envio").sum()) if tem_status else 0
    # Estados de problema. "Fora da operação" não é status cru — é o
    # guarda-chuva de danificado + extraviado (os que saem de operação).
    danificado = int((df["status_operacao"] == "Danificado").sum()) if tem_status else 0
    extraviado = int((df["status_operacao"] == "Extraviado").sum()) if tem_status else 0
    fora_operacao = danificado + extraviado
    operacao = [
        KPI(label="Quantidade em contrato", valor=str(qtd_contrato),
            icone="bi-file-earmark-text", cor=COR_GOLDEN),
        KPI(label="Em estoque na Golden Sat", valor=str(na_base),
            icone="bi-box-seam", cor=COR_OK),
        KPI(label="Em estoque nas fazendas", valor=str(est_faz),
            icone="bi-tree", cor=COR_OK),
        KPI(label="Em trânsito", valor=str(transito),
            icone="bi-truck", cor=COR_NESTLE),
        KPI(label="Aguardando logística reversa", valor=str(aguard_reversa),
            icone="bi-hourglass-split", cor=COR_NESTLE),
    ]
    alertas = [
        KPI(label="Alertas (quarentena)", valor=str(quarentena),
            icone="bi-exclamation-triangle", cor=COR_CRIT,
            marker_cor=COR_CRIT if quarentena > 0 else None,
            marker_alarm=quarentena > 0),
        KPI(label="Fora da operação", valor=str(fora_operacao),
            icone="bi-x-octagon", cor=COR_CRIT),
        KPI(label="Perdido", valor=str(extraviado),
            icone="bi-geo-alt-slash", cor=COR_CRIT),
        KPI(label="Equipamento danificado", valor=str(danificado),
            icone="bi-tools", cor=COR_WARN),
    ]
    return {
        ("Operação", "bi-diagram-3"): operacao,
        ("Alertas", "bi-exclamation-octagon"): alertas,
    }


# ============================================
# Gráficos (go.Figure) — mesmas convenções visuais do restante do Hub
# ============================================
_FONT = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Helvetica Neue', Arial, sans-serif"
)
_GRID = "#F1F3F5"
_AXIS = "#DEE2E6"
_CINZA = "#ADB5BD"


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


def _graph(fig: go.Figure, gid: str, altura: int = 380) -> dcc.Graph:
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


def _card_grafico(titulo: str, graph: dcc.Graph) -> dbc.Card:
    return dbc.Card(
        dbc.CardBody([html.Div(titulo, className="fw-semibold mb-2"), graph]),
        className="h-100 shadow-sm",
    )


def _grafico_por_fazenda(
    df: pd.DataFrame, status: str, vazio_msg: str, top: int = 15
) -> go.Figure:
    """Equipamentos de um `status_operacao` distribuídos por fazenda (= campo
    `cliente`, canonizado pela limpeza). Só fazendas de verdade — tira os
    não-produtores (Corteva/Prysmian/Controle/Golden) via so_fazendas."""
    if "status_operacao" not in df.columns or "cliente" not in df.columns:
        return _fig_vazia()
    sub = nestle_clean.so_fazendas(df[df["status_operacao"] == status])
    if sub.empty:
        return _fig_vazia(vazio_msg)
    cont = (
        sub["cliente"].fillna("(sem cliente)").replace("", "(sem cliente)")
        .value_counts().head(top)
    )
    labels = list(cont.index)[::-1]  # maior no topo
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_NESTLE,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} equipamentos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


def _grafico_dias_destino(df: pd.DataFrame) -> go.Figure:
    """Chegada no destino em DIAS: distribuição dos equipamentos 'No destino'
    em 3 faixas de tempo de viagem (sla_viagem = data_chegada_destino −
    data_insercao), com cores de semáforo. Mesmo espírito do print do sistema
    antigo (ARRIVED AT DESTINATION / DAYS)."""
    if "status_operacao" not in df.columns or "sla_viagem" not in df.columns:
        return _fig_vazia()
    nd = df[df["status_operacao"] == "No destino"]
    dias = pd.to_numeric(nd["sla_viagem"], errors="coerce")
    dias = dias[dias.notna() & (dias >= 0)]
    if dias.empty:
        return _fig_vazia("Sem dados de dias até o destino.")
    labels = ["Menos de 2 semanas", "Entre 2 e 4 semanas", "Mais de 4 semanas"]
    vals = [
        int((dias < 14).sum()),
        int(((dias >= 14) & (dias <= 28)).sum()),
        int((dias > 28).sum()),
    ]
    cores = [COR_OK, COR_WARN, COR_CRIT]  # verde / âmbar / vermelho (semáforo)
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color=cores,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} equipamentos<extra></extra>",
    ))
    return _estilo(fig)


def _norm_destino(s):
    """Chave de destino tolerante a caixa/espaços (o campo tem MOLENBERGNATIE
    e Molenbergnatie como o mesmo destino). None quando vazio/NaN."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    s = " ".join(str(s).split()).strip()
    if not s or s.lower() == "nan":
        return None
    return s.upper()


# Status da logística reversa. "Aguardando embarque internacional" = já em
# reversa (voltando); "Retirado, Ag. Envio" = aguardando iniciar a reversa.
STATUS_REVERSA = "Aguardando Embarque Internacional"
STATUS_AGUARDA_REVERSA = "Retirado, Ag. Envio"


def _grafico_por_destino(
    df: pd.DataFrame, status: str, vazio_msg: str, top: int = 15
) -> go.Figure:
    """Equipamentos de um `status_operacao` por DESTINO, agrupando variações de
    caixa do nome (Molenbergnatie/MOLENBERGNATIE viram um só)."""
    if "status_operacao" not in df.columns or "destino" not in df.columns:
        return _fig_vazia()
    sub = df[df["status_operacao"] == status].copy()
    if sub.empty:
        return _fig_vazia(vazio_msg)
    sub["_dest"] = sub["destino"].map(_norm_destino)
    sub = sub[sub["_dest"].notna()]
    if sub.empty:
        return _fig_vazia("Sem destino informado.")
    cont = sub["_dest"].value_counts().head(top)
    labels = [d.title() for d in cont.index][::-1]  # maior no topo, caixa amena
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_NESTLE,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} equipamentos<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


# Portos reconhecidos no campo `local`. A grafia lá é caótica (Antuérpia tem
# ~6 variações, com bytes de mojibake), então casamos por PALAVRA-CHAVE estável
# (ASCII) e devolvemos o nome canônico. `local` também tem não-portos (Marítimo,
# Aguardando dados, fazendas) que caem fora (retorno None).
_PORTOS = [
    ("santos", "Porto de Santos"),
    ("antu", "Porto de Antuérpia"),
    ("bremen", "Porto de Bremen"),
    ("barcelona", "Porto de Barcelona"),
    ("tanger", "Porto de Tânger"),
    ("salvador", "Porto de Salvador"),
    ("rio de janeiro", "Porto do Rio de Janeiro"),
    ("hamburg", "Porto de Hamburgo"),
    ("itaguai", "Porto de Itaguaí"),
]


def _porto(s):
    """Porto canônico a partir do campo `local`, ou None se não for porto."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    t = " ".join(str(s).split()).lower()
    if t in ("", "nan"):
        return None
    for kw, nome in _PORTOS:
        if kw in t:
            return nome
    return None


# "Porto Brasil" na tela do INT = data de chegada ao porto (data_chegada_porto);
# é uma coluna distinta de `local`. Confirmado por amostragem.
COL_PORTO_BRASIL = "data_chegada_porto"


def _grafico_container_status(df: pd.DataFrame, top: int = 15) -> go.Figure:
    """Container Status: containers por PORTO preenchido em `local`, contando
    só os que JÁ têm data em Porto Brasil (data_chegada_porto). Marítimo/
    Aguardando dados/etc. ficam de fora (não são porto)."""
    if "local" not in df.columns:
        return _fig_vazia()
    sub = df
    # Exige a data de Porto Brasil preenchida.
    if COL_PORTO_BRASIL in df.columns:
        d = df[COL_PORTO_BRASIL].fillna("").astype(str).str.strip().str.lower()
        sub = df[(d != "") & (d != "nan")]
    portos = sub["local"].map(_porto).dropna()
    if portos.empty:
        return _fig_vazia("Nenhum porto com data em Porto Brasil.")
    cont = portos.value_counts().head(top)
    labels = list(cont.index)[::-1]  # maior no topo
    vals = list(cont.values)[::-1]
    fig = go.Figure(go.Bar(
        x=vals, y=labels, orientation="h", marker_color=COR_NESTLE,
        text=vals, textposition="auto",
        hovertemplate="%{y}: %{x} containers<extra></extra>",
    ))
    return _estilo(fig, horizontal=True)


# ============================================
# Mapa — equipamentos por destino
# ============================================
# Geocode por palavra-chave (ASCII estável) → (nome exibido, lat, lon). Ordem
# importa: específicos antes dos genéricos (bremerhaven antes de bremen). O GPS
# real do rastreador está vazio, então localizamos pelo destino. Destinos fora
# desta lista (ex.: Masiques) entram como "não localizados".
_GEO_DESTINOS = [
    ("molenbergnatie", "Antuérpia (Molenbergnatie), BE", 51.26, 4.42),
    ("bremerhaven", "Bremerhaven, DE", 53.55, 8.58),
    ("bremen", "Bremen, DE", 53.08, 8.80),
    ("antwerp", "Antuérpia, BE", 51.22, 4.40),
    ("antu", "Antuérpia, BE", 51.22, 4.40),
    ("romont", "Romont, CH", 46.70, 6.91),
    ("avenches", "Avenches, CH", 46.88, 7.04),
    ("coffein", "Hamburgo, DE", 53.55, 10.00),
    ("piraeu", "Piraeus, GR", 37.94, 23.65),
    ("maua", "Mauá, BR", -23.67, -46.46),
    ("belg", "Bélgica", 50.85, 4.35),
]


# Origem da operação: região cafeeira de Minas Gerais (ponto de partida das
# linhas de fluxo até os destinos internacionais).
_BR_ORIGEM = (-21.0, -45.0)


def _geo_destino(norm_dest):
    """(nome, lat, lon) do destino normalizado, ou None se não localizado.
    Compara sem acento (o destino cru tem 'Bélgica', 'Antuérpia'…)."""
    if not norm_dest:
        return None
    t = "".join(
        c for c in unicodedata.normalize("NFD", norm_dest.lower())
        if unicodedata.category(c) != "Mn"
    )
    for kw, nome, lat, lon in _GEO_DESTINOS:
        if kw in t:
            return nome, lat, lon
    return None


def _mapa_equipamentos(df: pd.DataFrame):
    """Bolhas por destino (equipamentos ativos = fora de Reversa Finalizada),
    tamanho = quantidade. Retorna (figura, lista_nao_localizados)."""
    ativos = df[~df["status_operacao"].isin(["Reversa Finalizada"])].copy()
    ativos["_d"] = ativos["destino"].map(_norm_destino)
    ativos = ativos[ativos["_d"].notna()]

    pontos = {}  # nome -> [lat, lon, count]
    nao_loc = {}  # destino -> count
    for dest, grp in ativos.groupby("_d"):
        geo = _geo_destino(dest)
        n = len(grp)
        if geo is None:
            nao_loc[dest.title()] = nao_loc.get(dest.title(), 0) + n
            continue
        nome, lat, lon = geo
        if nome not in pontos:
            pontos[nome] = [lat, lon, 0]
        pontos[nome][2] += n

    if not pontos:
        return _fig_vazia("Sem destinos localizáveis."), nao_loc, []

    nomes = list(pontos)
    lats = [pontos[n][0] for n in nomes]
    lons = [pontos[n][1] for n in nomes]
    counts = [pontos[n][2] for n in nomes]

    maxc = max(counts) or 1
    fig = go.Figure()
    # 1) Linhas de fluxo origem (Brasil) → destino, UMA por rota, com espessura
    #    e opacidade proporcionais ao volume — rotas maiores saltam à vista.
    #    Desenhadas da menor pra maior, pra a mais grossa ficar por cima.
    for la, lo, c in sorted(zip(lats, lons, counts), key=lambda x: x[2]):
        w = 0.6 + (c / maxc) * 5.0
        op = 0.14 + (c / maxc) * 0.42
        fig.add_trace(go.Scattergeo(
            lat=[_BR_ORIGEM[0], la], lon=[_BR_ORIGEM[1], lo], mode="lines",
            line=dict(width=round(w, 2), color=f"rgba(11,95,165,{op:.2f})"),
            hoverinfo="skip", showlegend=False,
        ))
    # 2) Origem no Brasil (dourado Golden Sat).
    fig.add_trace(go.Scattergeo(
        lat=[_BR_ORIGEM[0]], lon=[_BR_ORIGEM[1]], mode="markers",
        marker=dict(size=10, color=COR_GOLDEN, line=dict(width=1.5, color="white")),
        hovertext=["Origem — fazendas (Brasil)"],
        hovertemplate="%{hovertext}<extra></extra>", showlegend=False,
    ))
    # 3) Bolhas de destino (azul, tamanho = quantidade). SEM rótulo em cima —
    #    o cluster europeu é denso demais e os números colidem; a leitura fica
    #    no hover e na lista de maiores destinos ao lado do mapa.
    fig.add_trace(go.Scattergeo(
        lat=lats, lon=lons, mode="markers",
        hovertext=[f"{n}: {c} equipamentos" for n, c in zip(nomes, counts)],
        hovertemplate="%{hovertext}<extra></extra>",
        marker=dict(
            size=counts, sizemode="area",
            sizeref=2.0 * max(counts) / (46.0 ** 2), sizemin=7,
            color=counts,  # tom sequencial on-brand (claro→escuro = menor→maior)
            colorscale=[[0, "#7FB2DE"], [1, "#0A3D6B"]], showscale=False,
            opacity=0.85, line=dict(width=1.2, color="white"),
        ),
        showlegend=False,
    ))
    fig.update_geos(
        showcountries=True, countrycolor="#D3D9DF",
        showland=True, landcolor="#EDF0F3",
        showocean=True, oceancolor="#F5F9FC",
        showcoastlines=False,
        projection_type="natural earth",
        fitbounds="locations",
    )
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, size=12),
    )
    tops = sorted(zip(nomes, counts), key=lambda x: -x[1])
    return fig, nao_loc, tops


def _mapa_card(df: pd.DataFrame, sfx: str = "") -> dbc.Card:
    fig, nao_loc, tops = _mapa_equipamentos(df)

    # Lista dos maiores destinos, ao lado do mapa (substitui os rótulos que
    # colidiam no cluster europeu). Cada item: bolinha azul + nome + contagem.
    itens_top = []
    for nome, c in tops[:8]:
        itens_top.append(html.Div(
            [
                html.Span(className="d-inline-block rounded-circle me-2",
                          style={"width": "8px", "height": "8px",
                                 "backgroundColor": COR_NESTLE}),
                html.Span(nome, className="small"),
                html.Span(str(c), className="small fw-semibold ms-auto"),
            ],
            className="d-flex align-items-center mb-1",
        ))
    lista = html.Div(
        [html.Div("Maiores destinos", className="text-muted small text-uppercase mb-2",
                  style={"letterSpacing": "0.04em"})] + itens_top,
        className="ps-lg-2",
    )

    nota = None
    if nao_loc:
        itens = ", ".join(
            f"{k} ({v})" for k, v in sorted(nao_loc.items(), key=lambda x: -x[1])
        )
        nota = html.Div(
            [html.I(className="bi bi-geo-alt me-1"),
             f"Não localizados no mapa: {itens}"],
            className="text-muted small mt-2",
        )

    corpo = [
        html.Div("Mapa — equipamentos ativos por destino", className="fw-semibold mb-2"),
        dbc.Row(
            [
                dbc.Col(_graph(fig, f"{PREFIX}-mapa{sfx}", altura=420), lg=9),
                dbc.Col(lista, lg=3, className="d-flex flex-column justify-content-center"),
            ],
            className="g-2 align-items-center",
        ),
    ]
    if nota is not None:
        corpo.append(nota)
    return dbc.Card(dbc.CardBody(corpo), className="h-100 shadow-sm")


# ============================================
# Faixa de SLA — tempos médios por etapa (dias)
# ============================================
# Etapas do fluxo com rótulo (sla_nomes oficiais). Só as que existem no
# /nestle/grid/api/ — sla_porto_nacional/embarque/liberacao têm rótulo mas não
# vêm nos dados brutos.
_SLA_ETAPAS = [
    ("sla_insercao", "Inserção do equipamento"),
    ("sla_terrestre", "Tráfego rodoviário nacional"),
    ("sla_maritimo", "Viagem marítima"),
    ("sla_terminal_internacional", "Terminal contêiner intl."),
    ("sla_terrestre_internacional", "Transporte terrestre intl."),
    ("sla_retirada", "Remoção no destino"),
    ("sla_envio_brasil", "Envio Brasil"),
    ("sla_chegada_brasil", "Chegada Brasil"),
    ("sla_internacional", "SLA internacional"),
]


def _sla_mediana(df: pd.DataFrame, col: str) -> "int | None":
    """Mediana robusta de um SLA (dias). Usa mediana (não média) porque os
    campos têm outliers grotescos (erros de cadastro) que estouram a média —
    por isso a `sla_media_geral` oficial vem com valores de milhares de dias."""
    if col not in df.columns:
        return None
    v = pd.to_numeric(df[col], errors="coerce")
    v = v[(v >= 1) & (v <= 365)]
    return int(round(v.median())) if len(v) else None


def _tempo_retorno(df: pd.DataFrame) -> "int | None":
    """Tempo médio de retorno do equipamento = ciclo completo, da inserção até
    a volta ao Brasil (data_brasil − data_insercao), em dias (mediana)."""
    if "data_brasil" not in df.columns or "data_insercao" not in df.columns:
        return None
    ini = pd.to_datetime(df["data_insercao"], errors="coerce")
    fim = pd.to_datetime(df["data_brasil"], errors="coerce")
    d = (fim - ini).dt.days
    d = d[(d >= 0) & (d <= 1000)]
    return int(round(d.median())) if len(d) else None


def _sla_tile(label: str, dias: "int | None", *, destaque: bool = False) -> dbc.Card:
    cor = COR_GOLDEN if destaque else COR_NESTLE
    valor = "—" if dias is None else str(dias)
    return dbc.Card(
        dbc.CardBody([
            html.Div(label, className="text-muted small",
                     style={"minHeight": "2.4em", "lineHeight": "1.2"}),
            html.Div([
                html.Span(valor, className="fw-bold",
                          style={"fontSize": "1.5rem", "color": cor}),
                html.Span(" dias", className="text-muted small ms-1"),
            ]),
        ]),
        className="h-100 shadow-sm text-center",
    )


def _faixa_sla(df: pd.DataFrame) -> html.Div:
    tiles = [
        dbc.Col(_sla_tile(lbl, _sla_mediana(df, col)),
                xs=6, sm=4, md=3, lg=2, className="mb-3")
        for col, lbl in _SLA_ETAPAS
    ]
    tiles.append(
        dbc.Col(_sla_tile("Tempo médio de retorno", _tempo_retorno(df), destaque=True),
                xs=6, sm=4, md=3, lg=2, className="mb-3")
    )
    return html.Div(
        [
            html.Div(
                "Faixa de SLA — tempos médios por etapa (dias, mediana)",
                className="fw-semibold mb-2 mt-2",
            ),
            dbc.Row(tiles, className="g-2"),
        ],
        className="mb-2",
    )


# ============================================
# Inserções por ano
# ============================================

def _num_tile(label: str, valor, *, destaque: bool = False) -> dbc.Card:
    cor = COR_GOLDEN if destaque else COR_NESTLE
    return dbc.Card(
        dbc.CardBody([
            html.Div(label, className="text-muted small",
                     style={"minHeight": "1.6em"}),
            html.Div(str(valor), className="fw-bold",
                     style={"fontSize": "1.5rem", "color": cor}),
        ]),
        className="h-100 shadow-sm text-center",
    )


def _insercoes_ano(df: pd.DataFrame) -> html.Div:
    """Contagem de inserções (data_insercao) por ano + total."""
    if "data_insercao" not in df.columns:
        return html.Div()
    anos = pd.to_datetime(df["data_insercao"], errors="coerce").dt.year.dropna().astype(int)
    vc = anos.value_counts().sort_index()
    tiles = [
        dbc.Col(_num_tile(f"Inserções {ano}", int(n)),
                xs=6, sm=3, md=2, className="mb-2")
        for ano, n in vc.items()
    ]
    tiles.append(
        dbc.Col(_num_tile("Total de inserções", int(len(anos)), destaque=True),
                xs=6, sm=3, md=2, className="mb-2")
    )
    return html.Div(
        [
            html.Div("Inserções por ano", className="fw-semibold mb-2 mt-3"),
            dbc.Row(tiles, className="g-2"),
        ],
        className="mb-2",
    )


# ============================================
# Tabela de dados (ID, Fazenda, Destino, BL, Container, Status)
# ============================================
_TABELA_COLS = [
    ("id_planilha", "ID"),
    ("cliente", "Fazenda"),
    ("destino", "Destino"),
    ("bl", "BL"),
    ("container", "Container"),
    ("status_operacao", "Status"),
]


def _tabela_dados(df: pd.DataFrame) -> dash_table.DataTable:
    cols = [(c, lbl) for c, lbl in _TABELA_COLS if c in df.columns]
    tab = df[[c for c, _ in cols]].copy()
    tab.columns = [lbl for _, lbl in cols]
    return dash_table.DataTable(
        id=f"{PREFIX}-tabela",
        data=tab.fillna("").astype(str).to_dict("records"),
        columns=[{"name": lbl, "id": lbl} for lbl in tab.columns],
        page_size=15,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_as_list_view=True,
        style_header={
            "backgroundColor": COR_NESTLE,
            "color": "white",
            "fontWeight": "600",
            "border": "none",
        },
        style_cell={
            "fontFamily": _FONT,
            "fontSize": "0.85rem",
            "padding": "8px 10px",
            "textAlign": "left",
            "maxWidth": 220,
            "overflow": "hidden",
            "textOverflow": "ellipsis",
        },
        style_data_conditional=[
            {"if": {"row_index": "odd"}, "backgroundColor": "#F8F9FA"},
        ],
        page_action="native",
    )


# ============================================
# Canvas (visão única)
# ============================================

def _preview_dados(df: pd.DataFrame) -> html.Details:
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
                style={"maxHeight": "460px", "overflow": "auto"},
            ),
        ],
        className="mt-3",
    )


def _banner_exemplo() -> dbc.Alert:
    return dbc.Alert(
        [
            html.I(className="bi bi-info-circle me-2"),
            html.Strong("Dados de exemplo. "),
            "A API do INT (grid internacional) ainda não está conectada. Assim "
            "que INT_API_BASE entrar no .env e a ingestão rodar, este card passa "
            "a ler o grid legado real automaticamente.",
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
# Barra de filtros (período/datas/dias da semana) — mesmo padrão das outras
# operações; recorte pela data de cadastro (data_insercao).
# ============================================
_DATE_COL = "data_insercao"


def _barra_filtros() -> html.Div:
    return html.Div(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Período (data de cadastro)", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-periodo-preset",
                                options=[{"label": l, "value": v} for v, l in PRESETS.items()],
                                value="tudo", clearable=False,
                            ),
                        ], md=3, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Datas", className="fw-semibold mb-1"),
                            dcc.DatePickerRange(
                                id=f"{PREFIX}-periodo-datas",
                                display_format="DD/MM/YYYY", clearable=True,
                                with_portal=True, max_date_allowed=date.today(),
                            ),
                        ], md=5, xs=12,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Dias da semana", className="fw-semibold mb-1"),
                            dcc.Dropdown(
                                id=f"{PREFIX}-dia-semana",
                                options=[{"label": d, "value": i}
                                         for i, d in page_data.DIAS_SEMANA_PT.items()],
                                value=[], multi=True, placeholder="Todos os dias",
                            ),
                        ], md=4, xs=12,
                    ),
                ],
                className="g-2",
            ),
            html.Div(_caption_texto("tudo", None, None),
                     id=f"{PREFIX}-periodo-caption", className="text-muted small mt-2"),
        ],
        className="dashboard-filtros-global nestle-legado-filtros mb-3",
    )


def _filtrar(df: pd.DataFrame, preset, start, end, dias) -> pd.DataFrame:
    # "Todo o período" sem filtro de dia-da-semana = SEM recorte nenhum. Sem
    # isso, aplicar_filtros descartaria as linhas sem data de cadastro — e TODO
    # o estoque (Estoque Cliente + Equipamento na Base) não tem data_insercao,
    # sumindo do dashboard por padrão. Num período específico eles saem mesmo
    # (não há data pra encaixá-los na janela), o que é o comportamento esperado.
    if preset == "tudo" and not dias:
        return df
    return page_data.aplicar_filtros(
        df, preset, start, end, dias or [], date_col=_DATE_COL,
    )


def _caption_texto(preset, start, end):
    if preset == "tudo":
        return [html.I(className="bi bi-calendar-range me-1"),
                "Todo o período de cadastro"]
    ini, fim = get_date_range(preset, start, end)
    return [html.I(className="bi bi-calendar-range me-1"),
            f"Cadastro entre {ini.strftime('%d/%m/%Y')} e {fim.strftime('%d/%m/%Y')}"]


def _specs_graficos(df: pd.DataFrame):
    """(titulo, id_name, figura) dos 7 gráficos — fonte única usada pela aba
    Dashboards e pela Visualização (TV), pra não duplicar as chamadas."""
    return [
        ("Equipamentos em estoque por fazenda", "estoque-fazendas",
         _grafico_por_fazenda(df, "Estoque Cliente", "Nenhum equipamento em estoque de cliente.")),
        ("Equipamentos em trânsito (em viagem) por cliente", "transito-cliente",
         _grafico_por_fazenda(df, "Em viagem", "Nenhum equipamento em trânsito.")),
        ("Chegaram no destino (no destino) por cliente", "nodestino-cliente",
         _grafico_por_fazenda(df, "No destino", "Nenhum equipamento no destino.")),
        ("Chegada no destino em dias (tempo de viagem)", "dias-destino",
         _grafico_dias_destino(df)),
        ("Aguardando logística reversa por destino", "aguarda-reversa-destino",
         _grafico_por_destino(df, STATUS_AGUARDA_REVERSA, "Nenhum equipamento aguardando reversa.")),
        ("Logística reversa (aguardando embarque internacional) por destino", "reversa-destino",
         _grafico_por_destino(df, STATUS_REVERSA, "Nenhum equipamento em logística reversa.")),
        ("Container Status (por porto)", "container-status",
         _grafico_container_status(df)),
    ]


def _graficos_row(df: pd.DataFrame, sfx: str = "", altura: int = 320) -> dbc.Row:
    """Os 7 gráficos por etapa/destino. `sfx` sufixa os IDs pra o mesmo gráfico
    poder aparecer em abas diferentes (Dashboards × Visualização) sem colidir."""
    return dbc.Row(
        [
            dbc.Col(
                _card_grafico(titulo, _graph(fig, f"{PREFIX}-{name}{sfx}", altura)),
                lg=6, className="mb-3",
            )
            for titulo, name, fig in _specs_graficos(df)
        ],
        className="g-3",
    )


def _tab_dashboards(df: pd.DataFrame) -> html.Div:
    return html.Div(
        [
            html.Div(f"{len(df)} registros no período", className="text-muted small mb-3"),
            _kpi_grupos(_kpis_legado(df)),
            _sub_header("bi-bar-chart-line", "Distribuições por etapa e destino"),
            _graficos_row(df),
            dbc.Row(dbc.Col(_mapa_card(df), lg=12), className="g-3 mb-1"),
            _faixa_sla(df),
            _insercoes_ano(df),
        ],
        className="pt-3",
    )


def _tv_logos_bar(dashboard) -> html.Div:
    """Barra de topo do modo TV (visível só em tv-mode-active, via CSS): logo
    Golden Sat + nome da operação centralizado + relógio + tela cheia + Voltar.
    Mesma estrutura do DashboardTemplate; os botões usam os JS da factory."""
    op_nome = html.Div(
        [
            html.Div("Operação", className="dashboard-tv-op-eyebrow"),
            html.Div(dashboard.titulo, className="dashboard-tv-op-nome"),
        ],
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
                    dbc.Col(
                        html.Img(src=dashboard.logo, className="dashboard-tv-logo")
                        if dashboard.logo else html.Span(),
                        width="auto",
                    ),
                    dbc.Col(
                        html.Div(
                            [
                                html.I(className="bi bi-clock me-1"),
                                html.Span("atualizado ", className="dashboard-tv-relogio-label"),
                                html.Span("--:--", id=f"{PREFIX}-tv-relogio"),
                            ],
                            className="dashboard-tv-relogio-wrapper",
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            html.I(className="bi bi-arrows-fullscreen"),
                            id=f"{PREFIX}-fullscreen-btn", color="link", size="sm",
                            className="dashboard-fullscreen-btn",
                            title="Expandir para tela cheia (ESC para sair)",
                        ),
                        width="auto",
                    ),
                    dbc.Col(
                        dbc.Button(
                            [html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                            id=f"{PREFIX}-tv-voltar-btn", color="link", size="sm",
                            className="dashboard-tv-voltar-btn",
                            title="Voltar para Dashboards",
                        ),
                        width="auto",
                    ),
                ],
                align="center", className="dashboard-tv-header g-2",
            ),
            op_nome,
        ],
        className="dashboard-tv-logos-bar",
    )


def _tv_graph(fig: go.Figure, gid: str) -> dcc.Graph:
    """dcc.Graph responsivo pro modo TV: a altura vem do container (CSS da grade
    de telas), não fixa em px — senão o Plotly corta ao encher a tela."""
    return dcc.Graph(
        id=gid, figure=fig, style={"height": "100%", "width": "100%"},
        config={"displaylogo": False, "displayModeBar": False, "responsive": True},
    )


def _tv_pagina(fatia, ativa: bool) -> html.Div:
    """Uma TELA do modo TV em 2 COLUNAS. Os gráficos são de barra HORIZONTAL —
    numa grade de 3 col. ficam estreitos/altos e as barras estouram (feio). Com
    2 col. os gráficos ficam largos (bom pra barra horizontal); o gráfico ímpar
    sozinho na última linha ocupa a largura inteira."""
    n = len(fatia)
    n_linhas = max(1, -(-n // 2))
    cols = []
    for i, c in enumerate(fatia):
        sozinho = (i == n - 1) and (n % 2 == 1)  # último e ímpar → largura cheia
        cols.append(dbc.Col(c, md=12 if sozinho else 6))
    return html.Div(
        dbc.Row(cols, className="g-3 dashboard-tv-row"),
        className="tv-page tv-page-grade" + (" tv-page-active" if ativa else ""),
        style={"--tv-grade-rows": str(n_linhas)},
    )


def _tab_visualizacao(df: pd.DataFrame) -> html.Div:
    """Modo TV igual às outras operações: KPIs fixos no topo + telas rotativas
    dos gráficos (giram sozinhas a cada _TV_ROTACAO_SEGUNDOS). Ativar a aba
    entra em tela cheia (via _JS_TV_MODE); ←/→ trocam de tela, espaço pausa,
    Esc sai. A rotação vem do assets/tv_paginacao.js (auto-instala no DOM)."""
    kpis = [k for grupo in _kpis_legado(df).values() for k in grupo]
    kpis_row = dbc.Row(
        [dbc.Col(KPICard(k)) for k in kpis],
        className="g-3 dashboard-tv-kpis mb-4",
    )
    cards = [
        tv_chart_card(titulo, _tv_graph(fig, f"{PREFIX}-{name}-viz"))
        for titulo, name, fig in _specs_graficos(df)
    ]
    # Divisão equilibrada: em vez de encher a 1ª tela (6) e deixar 1 sozinho,
    # reparte os gráficos ~igualmente entre as telas (7 → 4 + 3). Nº de telas =
    # ceil(n/POR_PAGINA); por_tela real = ceil(n/nº de telas).
    n = len(cards) or 1
    n_telas = max(1, -(-n // _TV_POR_PAGINA))
    por_tela = -(-n // n_telas)
    fatias = [cards[i:i + por_tela] for i in range(0, len(cards), por_tela)] or [[]]
    paginas = [_tv_pagina(f, i == 0) for i, f in enumerate(fatias)]
    miolo = html.Div(
        paginas, className="dashboard-tv-pages",
        **{"data-tv-rotate-secs": str(_TV_ROTACAO_SEGUNDOS)},
    )
    return html.Div(
        [kpis_row, miolo, _tv_nav(len(paginas))],
        className="dashboard-tv-mode nestle-legado-tv pt-2",
    )


def _tab_dados(df: pd.DataFrame) -> html.Div:
    return html.Div([_tabela_dados(df), _preview_dados(df)], className="pt-3")


def layout(**_kwargs):
    dashboard = page_data.dashboard_por_id(DASHBOARD_ID)
    if dashboard is None:
        return dbc.Container(
            html.H1("Operação Nestlé — Legado não encontrada"), className="py-5"
        )
    if not is_admin() and not cliente_autenticado(DASHBOARD_ID):
        return _acesso_indisponivel()

    df, usando_exemplo = _carregar()
    voltar = dbc.Button(
        [html.I(className="bi bi-arrow-left me-1"), "Home"],
        href="/", color="link", className="dashboard-voltar",
    )

    df_ini = _filtrar(df, "tudo", None, None, [])
    tab_kw = dict(active_label_class_name="dashboard-tab-active")
    abas = dbc.Tabs(
        [
            dbc.Tab(
                dcc.Loading(html.Div(_tab_dashboards(df_ini), id=f"{PREFIX}-tab-dash"),
                            type="circle", color=COR_NESTLE, delay_show=200),
                label="Dashboards", tab_id="aba-dashboards", **tab_kw,
            ),
            dbc.Tab(html.Div(_tab_visualizacao(df_ini), id=f"{PREFIX}-tab-viz"),
                    label="Visualização", tab_id="aba-visualizacao", **tab_kw),
            dbc.Tab(html.Div(_tab_dados(df_ini), id=f"{PREFIX}-tab-dados"),
                    label="Dados", tab_id="aba-dados", **tab_kw),
        ],
        id=f"{PREFIX}-tabs", active_tab="aba-dashboards", className="dashboard-tabs",
    )

    corpo = [_tv_logos_bar(dashboard)]  # visível só em tv-mode-active (CSS)
    if usando_exemplo:
        corpo.append(_banner_exemplo())
    corpo.append(_barra_filtros())
    corpo.append(abas)
    # Store alvo dos callbacks clientside do modo TV (fullscreen/voltar/relógio).
    corpo.append(dcc.Store(id=f"{PREFIX}-current-id", data=DASHBOARD_ID))

    return html.Div(
        [
            voltar,
            PageLayout(
                titulo=dashboard.titulo,
                subtitulo=dashboard.descricao,
                logo=dashboard.logo,
                ocultar_admin_nav=True,
                children=corpo,
            ),
        ],
        className="dashboard-operacao-page",
        style={"--op-cor": dashboard.cor} if dashboard.cor else {},
    )


# ============================================
# Callbacks
# ============================================

# Modo TV: ativar a aba Visualização entra em tela cheia + liga a rotação
# (body.tv-mode-active). Mesmo JS das outras operações (base_operacao), com o
# nosso prefixo. A rotação em si é do assets/tv_paginacao.js (global).
clientside_callback(
    _JS_TV_MODE.replace("__PREFIX__", PREFIX),
    Output(f"{PREFIX}-current-id", "data-tv-state"),
    Input(f"{PREFIX}-tabs", "active_tab"),
)

# Botões da barra de topo do TV: "Voltar" sai do modo (volta pra Dashboards) e
# o botão de tela cheia alterna o fullscreen. Mesmos JS das outras operações.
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
def _nestle_legado_to_custom(start, end, _preset):
    # Escolher intervalo manual promove o preset pra "Personalizado" (senão
    # get_date_range ignora as datas selecionadas).
    if start and end:
        return "custom"
    return dash.no_update


@callback(
    Output(f"{PREFIX}-tab-dash", "children"),
    Output(f"{PREFIX}-tab-viz", "children"),
    Output(f"{PREFIX}-tab-dados", "children"),
    Output(f"{PREFIX}-periodo-caption", "children"),
    Input(f"{PREFIX}-periodo-preset", "value"),
    Input(f"{PREFIX}-periodo-datas", "start_date"),
    Input(f"{PREFIX}-periodo-datas", "end_date"),
    Input(f"{PREFIX}-dia-semana", "value"),
    prevent_initial_call=True,
)
def _nestle_legado_filtrar(preset, start, end, dias):
    df, _ = _carregar()
    df_f = _filtrar(df, preset, start, end, dias)
    return (
        _tab_dashboards(df_f), _tab_visualizacao(df_f), _tab_dados(df_f),
        _caption_texto(preset, start, end),
    )
