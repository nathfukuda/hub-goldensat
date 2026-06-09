"""Modal para criação de nova operação (estilo JSL).

Disponível em todas as páginas que renderizam o PageLayout sob is_admin().
O botão fica no AdminNav e dispara a abertura via callback.

Bloco "Métricas principais": como a fonte de dados só é ligada depois
(em /admin/dados), aqui o admin escolhe a *intenção* — label + tipo de
agregação + (opcional) nome da coluna. Os dropdowns com as colunas reais
ficam no modal de edição em /admin/operacoes, já com a fonte ligada.
"""

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
import dash_bootstrap_components as dbc

from data.dashboards import ids_existentes, reload_dashboards
from data.logo_processor import cor_dominante, salvar_logo
from data.operacoes_custom import adicionar_operacao, gerar_id_unico
from data.metricas import METRICA_TIPOS


STATUS_OPCOES = [
    {"label": "Ativo", "value": "ativo"},
    {"label": "Inativo", "value": "inativo"},
    {"label": "Em manutenção", "value": "manutencao"},
]

# 4 slots = a linha de KPI cards do topo (md=3 cada). Slot vazio = ignorado.
METRICA_SLOTS = 4
_TIPO_PADRAO = ("contagem", "unicos", "unicos", "unicos")


def _metrica_slot(i: int):
    return dbc.Row(
        [
            dbc.Col(
                dbc.Input(
                    id=f"nova-op-m{i}-label",
                    type="text",
                    placeholder=f"Métrica {i} (ex: Total de eventos)",
                    maxLength=40,
                ),
                md=4,
            ),
            dbc.Col(
                dcc.Dropdown(
                    id=f"nova-op-m{i}-tipo",
                    options=METRICA_TIPOS,
                    value=_TIPO_PADRAO[i - 1],
                    clearable=False,
                ),
                md=3,
            ),
            dbc.Col(
                dbc.Input(
                    id=f"nova-op-m{i}-coluna",
                    type="text",
                    placeholder="Coluna (opcional agora)",
                    maxLength=60,
                ),
                md=3,
            ),
            dbc.Col(
                dbc.Input(
                    id=f"nova-op-m{i}-valor",
                    type="text",
                    placeholder="Valor (só p/ condicional)",
                    maxLength=60,
                ),
                md=2,
            ),
        ],
        className="g-2 mb-2",
    )


def _metricas_section():
    return dbc.Row(
        [
            dbc.Col(
                [
                    dbc.Label(
                        [
                            "Métricas principais (KPI cards do topo) ",
                            dbc.Badge("opcional", color="secondary", pill=True),
                        ]
                    ),
                    dbc.Alert(
                        [
                            html.I(className="bi bi-info-circle me-2"),
                            "Pode deixar tudo em branco. Configure depois de "
                            "ligar a fonte em ",
                            html.A("/admin/dados", href="/admin/dados"),
                            ". Edite a operação para ver as colunas reais, uma "
                            "prévia dos dados e sugestões automáticas de métricas.",
                        ],
                        color="info",
                        className="py-2 mb-3",
                    ),
                    *[_metrica_slot(i) for i in range(1, METRICA_SLOTS + 1)],
                ],
                md=12,
            ),
        ],
        className="g-3 mb-3",
    )


def NovaOperacaoModal():
    return html.Div(
        [
            dcc.Location(id="nova-op-redirect", refresh=True),
            dbc.Modal(
                [
                    dbc.ModalHeader(
                        dbc.ModalTitle(
                            [html.I(className="bi bi-plus-circle me-2"), "Nova Operação"]
                        ),
                        close_button=True,
                    ),
                    dbc.ModalBody(
                        [
                            html.Div(id="nova-op-feedback"),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            dbc.Label("Título", html_for="nova-op-titulo"),
                                            dbc.Input(
                                                id="nova-op-titulo",
                                                type="text",
                                                placeholder="ex: JSL Sul",
                                                maxLength=80,
                                            ),
                                        ],
                                        md=8,
                                    ),
                                    dbc.Col(
                                        [
                                            dbc.Label("Status", html_for="nova-op-status"),
                                            dcc.Dropdown(
                                                id="nova-op-status",
                                                options=STATUS_OPCOES,
                                                value="ativo",
                                                clearable=False,
                                            ),
                                        ],
                                        md=4,
                                    ),
                                ],
                                className="g-3 mb-3",
                            ),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            dbc.Label("Descrição", html_for="nova-op-descricao"),
                                            dbc.Textarea(
                                                id="nova-op-descricao",
                                                placeholder="Resumo curto do que essa operação acompanha.",
                                                rows=2,
                                            ),
                                        ],
                                        md=12,
                                    ),
                                ],
                                className="g-3 mb-3",
                            ),
                            dbc.Row(
                                dbc.Col(
                                    [
                                        dbc.Label("Cor de destaque", html_for="nova-op-cor"),
                                        dbc.Input(
                                            id="nova-op-cor",
                                            type="color",
                                            value="#F5C518",
                                        ),
                                        dbc.FormText(
                                            "Definida automaticamente pela logo (se enviada)."
                                        ),
                                    ],
                                    md=6,
                                ),
                                className="g-3 mb-3",
                            ),
                            _metricas_section(),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            dbc.Label("Logo da operação"),
                                            dcc.Upload(
                                                id="nova-op-logo-upload",
                                                children=html.Div(
                                                    [
                                                        html.I(
                                                            className="bi bi-cloud-upload me-2"
                                                        ),
                                                        "Arraste ou clique para enviar a logo",
                                                    ],
                                                    className="nova-op-logo-dropzone",
                                                ),
                                                accept="image/*",
                                                multiple=False,
                                            ),
                                            dbc.FormText(
                                                "PNG/JPG. A cor de destaque será extraída automaticamente."
                                            ),
                                            html.Div(
                                                id="nova-op-logo-preview",
                                                className="nova-op-logo-preview",
                                            ),
                                            dcc.Store(id="nova-op-logo-data"),
                                        ],
                                        md=12,
                                    ),
                                ],
                                className="g-3 mb-3",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Cancelar",
                                id="nova-op-cancelar",
                                color="secondary",
                                outline=True,
                                n_clicks=0,
                            ),
                            dbc.Button(
                                [html.I(className="bi bi-check2 me-1"), "Criar operação"],
                                id="nova-op-salvar",
                                color="primary",
                                n_clicks=0,
                            ),
                        ]
                    ),
                ],
                id="nova-op-modal",
                is_open=False,
                size="lg",
                backdrop="static",
            ),
        ]
    )


@callback(
    Output("nova-op-logo-data", "data"),
    Output("nova-op-cor", "value", allow_duplicate=True),
    Output("nova-op-logo-preview", "children"),
    Input("nova-op-logo-upload", "contents"),
    prevent_initial_call=True,
)
def _processar_logo(contents):
    if not contents:
        return None, no_update, None
    try:
        cor = cor_dominante(contents)
    except Exception:
        cor = no_update
    preview = html.Img(src=contents, className="nova-op-logo-preview-img")
    return contents, cor, preview


# IDs dos slots de métrica (label, tipo, coluna) na ordem dos States/Outputs.
_METRICA_IDS = [
    (
        f"nova-op-m{i}-label",
        f"nova-op-m{i}-tipo",
        f"nova-op-m{i}-coluna",
        f"nova-op-m{i}-valor",
    )
    for i in range(1, METRICA_SLOTS + 1)
]
# Reset: label vazio, tipo padrão do slot, coluna vazia, valor vazio.
_METRICA_RESET = tuple(
    v
    for i in range(METRICA_SLOTS)
    for v in ("", _TIPO_PADRAO[i], "", "")
)


def _coletar_metricas(valores: tuple) -> list[dict]:
    """valores = (m1l,m1t,m1c,m1v, m2l,m2t,m2c,m2v, ...). Slot sem label é
    ignorado. `valor` só é usado pelo tipo 'contagem_cond' (contagem onde
    coluna = valor)."""
    metricas: list[dict] = []
    for k in range(METRICA_SLOTS):
        lbl, tipo, col, valor = valores[4 * k : 4 * k + 4]
        lbl = (lbl or "").strip()
        if not lbl:
            continue
        metricas.append(
            {
                "label": lbl,
                "tipo": tipo or "contagem",
                "coluna": (col or "").strip(),
                "valor": (valor or "").strip(),
                "icone": "bi-graph-up",
            }
        )
    return metricas


@callback(
    Output("nova-op-modal", "is_open"),
    Output("nova-op-feedback", "children"),
    Output("nova-op-redirect", "href"),
    Output("nova-op-titulo", "value"),
    Output("nova-op-descricao", "value"),
    Output("nova-op-cor", "value", allow_duplicate=True),
    Output("nova-op-status", "value"),
    Output("nova-op-logo-data", "data", allow_duplicate=True),
    Output("nova-op-logo-preview", "children", allow_duplicate=True),
    *[Output(cid, "value") for trio in _METRICA_IDS for cid in trio],
    Input("nova-op-abrir", "n_clicks"),
    Input("nova-op-cancelar", "n_clicks"),
    Input("nova-op-salvar", "n_clicks"),
    State("nova-op-modal", "is_open"),
    State("nova-op-titulo", "value"),
    State("nova-op-descricao", "value"),
    State("nova-op-cor", "value"),
    State("nova-op-status", "value"),
    State("nova-op-logo-data", "data"),
    *[State(cid, "value") for trio in _METRICA_IDS for cid in trio],
    prevent_initial_call=True,
)
def _gerenciar_modal(
    _abrir,
    _cancelar,
    _salvar,
    is_open,
    titulo,
    descricao,
    cor,
    status,
    logo_data,
    *metrica_vals,
):
    trigger = ctx.triggered_id
    reset = ("", "", "#F5C518", "ativo", None, None)
    metric_keep = (no_update,) * (4 * METRICA_SLOTS)

    if trigger == "nova-op-abrir":
        return (True, None, no_update, *reset, *_METRICA_RESET)

    if trigger == "nova-op-cancelar":
        return (False, None, no_update, *reset, *_METRICA_RESET)

    if trigger == "nova-op-salvar":
        if not (titulo or "").strip():
            erro = dbc.Alert(
                [html.I(className="bi bi-exclamation-triangle me-2"), "Informe o título da operação."],
                color="danger",
                className="mb-3",
            )
            return (
                True, erro, no_update,
                titulo, descricao, cor, status,
                logo_data, no_update,
                *metric_keep,
            )

        # Salva a logo (se enviada) usando o id que será gerado
        logo_path = None
        if logo_data:
            try:
                novo_id = gerar_id_unico(titulo, ids_existentes())
                logo_path = salvar_logo(novo_id, logo_data)
            except Exception:
                logo_path = None

        # Categoria saiu do form — schema ainda exige o campo, então grava
        # "Outros" como default. Operações antigas mantêm a categoria que
        # já tinham no JSON.
        adicionar_operacao(
            titulo=titulo,
            descricao=descricao or "",
            categoria="Outros",
            status=status or "ativo",
            url_externo=None,
            cor=cor,
            ids_existentes=ids_existentes(),
            logo=logo_path,
            metricas=_coletar_metricas(metrica_vals),
        )
        reload_dashboards()
        return (False, None, "/admin/dados", *reset, *_METRICA_RESET)

    return (
        is_open, no_update, no_update,
        titulo, descricao, cor, status,
        logo_data, no_update,
        *metric_keep,
    )
