from typing import Any

from dash import dash_table, html

from components.chart import FONT_FAMILY


# Heurística pra detectar colunas que se beneficiam de fonte monospace
# (identificadores técnicos: GUID, hash, MAC, números seriais). Mantém
# alinhamento visual de strings que o olho lê como "código".
_COLS_MONO = ("guid", "uuid", "id", "mac", "hash", "token", "device_num", "device_num", "nick_name")


def _eh_coluna_mono(nome: str) -> bool:
    n = (nome or "").strip().lower()
    return any(chave in n for chave in _COLS_MONO)


def _extrair_data_e_colunas(dados: Any, colunas: list[dict] | None):
    if hasattr(dados, "to_dict"):
        data = dados.to_dict("records")
        cols = colunas or [{"name": str(c), "id": str(c)} for c in dados.columns]
    else:
        data = list(dados)
        cols = colunas or (
            [{"name": k, "id": k} for k in data[0].keys()] if data else []
        )
    return data, cols


def Table(
    dados: Any,
    colunas: list[dict] | None = None,
    page_size: int = 10,
    id: str | None = None,
):
    data, cols = _extrair_data_e_colunas(dados, colunas)
    total_linhas = len(data)

    props: dict[str, Any] = {
        "data": data,
        "columns": cols,
        "page_size": page_size,
        "page_action": "native",
        "sort_action": "native",
        "filter_action": "native",
        "style_table": {
            "overflowX": "auto",
            "borderRadius": "0.5rem",
            "border": "1px solid var(--color-border)",
        },
        "style_cell": {
            "fontFamily": FONT_FAMILY,
            "fontSize": "0.875rem",
            "color": "var(--color-text)",
            "padding": "0.75rem 1rem",
            "textAlign": "left",
            "border": "none",
            "backgroundColor": "var(--color-surface)",
            "maxWidth": "320px",
            "overflow": "hidden",
            "textOverflow": "ellipsis",
        },
        "style_header": {
            "fontWeight": "600",
            "color": "var(--color-text-muted)",
            "backgroundColor": "var(--color-bg)",
            "borderBottom": "2px solid var(--color-border)",
            "textTransform": "uppercase",
            "fontSize": "0.72rem",
            "letterSpacing": "0.6px",
            "padding": "0.85rem 1rem",
        },
        "style_data": {
            "borderBottom": "1px solid var(--color-border)",
        },
        "style_data_conditional": [
            {
                "if": {"row_index": "odd"},
                "backgroundColor": "color-mix(in srgb, var(--color-surface) 96%, var(--color-text) 4%)",
            },
            {
                "if": {"state": "active"},
                "backgroundColor": "color-mix(in srgb, var(--op-cor, var(--color-primary)) 18%, var(--color-surface))",
                "border": "1px solid var(--op-cor, var(--color-primary))",
            },
            {
                "if": {"state": "selected"},
                "backgroundColor": "color-mix(in srgb, var(--op-cor, var(--color-primary)) 14%, var(--color-surface))",
            },
        ] + [
            # Colunas técnicas (GUID, MAC, etc.) em fonte monoespaçada — o
            # olho identifica como "código" e fica mais fácil escanear.
            {
                "if": {"column_id": c["id"]},
                "fontFamily": "ui-monospace, 'SF Mono', Menlo, Consolas, monospace",
                "fontSize": "0.82rem",
                "color": "var(--color-text-muted)",
            }
            for c in cols if _eh_coluna_mono(c.get("id", ""))
        ],
        "style_filter": {
            "backgroundColor": "var(--color-bg)",
            "borderBottom": "1px solid var(--color-border)",
            "padding": "0.3rem 1rem",
        },
        "css": [
            {
                "selector": ".dash-filter input",
                "rule": (
                    "font-size: 0.8rem !important; "
                    "padding: 0.25rem 0.5rem !important; "
                    "border: 1px solid var(--color-border) !important; "
                    "border-radius: 0.25rem !important; "
                    "background-color: var(--color-surface) !important; "
                    "color: var(--color-text) !important;"
                ),
            },
            {
                "selector": ".dash-spreadsheet-menu",
                "rule": "display: none;",
            },
            # Hover por linha — bem sutil. Sobrepõe zebra/selected sem
            # competir, dando feedback "qual linha o olho está".
            {
                "selector": ".dash-spreadsheet-inner tr:hover td.dash-cell",
                "rule": "background-color: color-mix(in srgb, var(--op-cor, var(--color-primary)) 8%, var(--color-surface)) !important;",
            },
            # Botões de paginação: menos "Bootstrap padrão", mais coerentes.
            {
                "selector": ".previous-page, .next-page, .first-page, .last-page",
                "rule": (
                    "color: var(--color-text-muted) !important; "
                    "border-radius: 0.25rem !important; "
                    "padding: 0.25rem 0.5rem !important;"
                ),
            },
            {
                "selector": ".previous-page:hover, .next-page:hover, .first-page:hover, .last-page:hover",
                "rule": "color: var(--op-cor, var(--color-primary)) !important;",
            },
        ],
    }

    if id:
        props["id"] = id

    tabela = dash_table.DataTable(**props)

    # Contador discreto acima da tabela ("X de Y registros · Y páginas").
    # Hoje o usuário não tem ideia do total quando navega — só vê "Page 1".
    paginas = max(1, -(-total_linhas // page_size))
    contador = html.Div(
        [
            html.I(className="bi bi-list-ol me-2"),
            html.Span(f"{total_linhas:,}".replace(",", "."), className="op-tabela-contador-num"),
            html.Span(f" registros · {paginas} página(s)", className="op-tabela-contador-rotulo"),
        ],
        className="op-tabela-contador",
    )

    return html.Div([contador, tabela], className="op-tabela-wrapper")
