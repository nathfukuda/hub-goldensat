"""Operação Nestlé — Hub logístico (página de código, padrão próprio).

Rota ESTÁTICA `/dashboards/nestle` (order=10, precede a rota dinâmica
`/dashboards/<id>` de pages/dashboard.py, order=100). Desenhada do zero — não
usa a factory declarativa (make_operacao_page) nem clona Jamef/JSL. Reaproveita
só os COMPONENTES compartilhados (PageLayout).

Estado: CANVAS EM BRANCO. As três abas (Viagens, Equipamentos, Grid) estão
prontas para receber os gráficos, que serão montados do zero. Cada aba mostra
só a contagem de registros e um preview das colunas (para orientar a montagem);
nenhum gráfico ou KPI pré-fabricado.

Fonte de dados: as três tabelas espelhadas por data/ingest_gscontroller.py em
data/raw/api_data.db — gsc_viagens · gsc_equipamentos · gsc_grid. Enquanto o
token da API não entra no .env (NESTLE_API_BASE/NESTLE_API_TOKEN) e a ingestão
não roda, a página cai em DADOS DE EXEMPLO (banner avisa). Assim que as tabelas
existirem e tiverem linhas, `_carregar` passa a lê-las automaticamente.

A string "register_page" precisa aparecer no arquivo para o scanner de páginas
do Dash importá-lo (ver dash/_pages.py); dash.register_page abaixo satisfaz isso.
"""

import sqlite3
from pathlib import Path

import dash
from dash import html
import dash_bootstrap_components as dbc
import pandas as pd

from components.page_layout import PageLayout
from components.kpi_card import KPICard
from data import nestle_clean, page_data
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
COR_NESTLE = "#0B5FA5"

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


# ============================================
# KPIs (construídos aos poucos, sobre as colunas reais)
# ============================================

def _kpi_row(kpis: list[KPI]) -> dbc.Row:
    return dbc.Row(
        [dbc.Col(KPICard(k), lg=3, md=4, sm=6, className="mb-3") for k in kpis],
        className="g-3 mb-2",
    )


def _kpis_equipamentos(df: pd.DataFrame) -> list[KPI]:
    # "Em estoque na Golden Sat" = equipamento fisicamente na base
    # (status_estoque NA_BASE / "Equipamento na Base"), distinto de
    # ESTOQUE_CLIENTE (estoque no cliente).
    na_base = int((df["status_estoque"] == "NA_BASE").sum()) if "status_estoque" in df.columns else 0
    return [
        KPI(
            label="Em estoque na Golden Sat",
            valor=str(na_base),
            icone="bi-box-seam",
            cor=COR_NESTLE,
        ),
    ]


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
            dbc.Tab(_aba(dados["viagens"]), label="Viagens",
                    tab_id="nestle-viagens"),
            dbc.Tab(_aba(dados["equipamentos"],
                         kpis=_kpis_equipamentos(dados["equipamentos"])),
                    label="Equipamentos", tab_id="nestle-equipamentos"),
            dbc.Tab(_aba(dados["grid"]), label="Grid",
                    tab_id="nestle-grid"),
        ],
        id=f"{PREFIX}-tabs",
        active_tab="nestle-viagens",
        className="dashboard-tabs",
    )

    conteudo = []
    if usando_exemplo:
        conteudo.append(_banner_exemplo())
    conteudo.append(abas)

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
