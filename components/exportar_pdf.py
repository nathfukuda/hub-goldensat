from dash import Output, dcc, html
import dash_bootstrap_components as dbc


def _children_padrao(label: str):
    return [html.I(className="bi bi-file-earmark-pdf me-1"), label]


# Conteúdo do botão enquanto o PDF está sendo gerado: spinner + "Gerando...".
# Usa o spinner nativo do Bootstrap (sem componente extra do dbc) pra não
# inflar o bundle. `aria-hidden` esconde o spinner de screen readers — o
# texto "Gerando..." já comunica o estado.
_LOADING_CHILDREN = [
    html.Span(
        className="spinner-border spinner-border-sm me-2",
        role="status",
        **{"aria-hidden": "true"},
    ),
    "Gerando...",
]


def BotaoExportarPDF(id_prefix: str, label: str = "Exportar PDF"):
    """Renderiza botão de download + dcc.Download.

    IDs gerados:
        f"{id_prefix}-btn"      → botão clicável (Input n_clicks)
        f"{id_prefix}-download" → dcc.Download (Output data)
    """
    return html.Span(
        [
            dbc.Button(
                _children_padrao(label),
                id=f"{id_prefix}-btn",
                color="secondary",
                outline=True,
                size="sm",
            ),
            dcc.Download(id=f"{id_prefix}-download"),
        ]
    )


def running_pdf(id_prefix: str, label: str = "Exportar PDF"):
    """Config `running=[...]` pro callback que gera o PDF:

    - desabilita o botão enquanto a geração está em curso (evita
      double-click disparar duas gerações concorrentes);
    - troca o conteúdo do botão pra spinner + "Gerando..." pra feedback
      visual imediato;
    - reverte para o estado original (label + ícone PDF) quando o
      callback termina, mesmo em caso de exceção.
    """
    return [
        (Output(f"{id_prefix}-btn", "disabled"), True, False),
        (
            Output(f"{id_prefix}-btn", "children"),
            _LOADING_CHILDREN,
            _children_padrao(label),
        ),
    ]
