from dash import Output, dcc, html
import dash_bootstrap_components as dbc


def _children_padrao(label: str):
    return [html.I(className="bi bi-arrow-clockwise me-1"), label]


_LOADING_CHILDREN = [
    dbc.Spinner(size="sm", spinner_class_name="me-1"),
    "Atualizando...",
]


def running_atualizar(id_prefix: str, label: str = "Atualizar"):
    """Config `running=[...]` pro callback de atualização que faz ingestão sob
    demanda (chama a API): desabilita o botão e troca pra spinner +
    "Atualizando..." enquanto a busca está em curso (~segundos), revertendo ao
    terminar. Só faz sentido quando o callback realmente vai à fonte; refresh
    instantâneo (só cache) não precisa."""
    return [
        (Output(f"{id_prefix}-btn", "disabled"), True, False),
        (
            Output(f"{id_prefix}-btn", "children"),
            _LOADING_CHILDREN,
            _children_padrao(label),
        ),
    ]


def BotaoAtualizar(id_prefix: str, label: str = "Atualizar"):
    """Renderiza botão "Atualizar agora" + Store/Sink de plumbing.

    A página plugadora wire-a dois callbacks:
      - server: limpa o cache em data/cache.py (Input no `-btn`, Output no `-trigger`).
      - clientside: recarrega o browser quando `-trigger` muda (Output no `-sink`).

    IDs gerados:
        f"{id_prefix}-btn"     → botão clicável
        f"{id_prefix}-trigger" → dcc.Store que segura o token de refresh
        f"{id_prefix}-sink"    → div oculto usado como Output do clientside
    """
    return html.Span(
        [
            dbc.Button(
                [html.I(className="bi bi-arrow-clockwise me-1"), label],
                id=f"{id_prefix}-btn",
                color="secondary",
                outline=True,
                size="sm",
                title="Limpar cache e recarregar os dados desta operação",
            ),
            dcc.Store(id=f"{id_prefix}-trigger", data=0),
            html.Div(id=f"{id_prefix}-sink", style={"display": "none"}),
        ]
    )
