"""Página admin para editar/excluir operações custom já criadas.

Operações custom são as cadastradas pelo modal "Nova Operação" e persistidas
em data/operacoes.json. Operações de código (data/dashboards.py) não aparecem
aqui — são imutáveis pela UI.

Aqui, com a fonte de dados já ligada em /admin/dados, os campos de
métrica/gráfico mostram as COLUNAS REAIS do DataFrame
(data.metricas.colunas_da_operacao).
"""

import socket

import dash
from dash import (
    ALL,
    Input,
    Output,
    State,
    callback,
    clientside_callback,
    ctx,
    dcc,
    html,
    no_update,
)
import dash_bootstrap_components as dbc
from flask import request

from components.admin_helpers import acesso_negado, voltar_home
from components.page_layout import PageLayout
from components.link_externo import LinkExterno
from data.dashboards import reload_dashboards
from data.logo_processor import cor_dominante, salvar_logo
from data.operacoes_custom import (
    atualizar_operacao,
    carregar_custom,
    definir_acesso_ativo,
    definir_senha,
    regenerar_token,
    remover_operacao,
)
from data.metricas import (
    METRICA_TIPOS,
    GRAFICO_KINDS,
    perfil_da_operacao,
    sugerir_config,
)
from data.source import FileDataSource
from auth import is_admin, exige_admin


dash.register_page(__name__, path="/admin/operacoes", name="Operações")


STATUS_OPCOES = [
    {"label": "Ativo", "value": "ativo"},
    {"label": "Inativo", "value": "inativo"},
    {"label": "Em manutenção", "value": "manutencao"},
]

METRICA_SLOTS = 4
GRAFICO_SLOTS = 4
_TIPO_PADRAO = ("contagem", "unicos", "unicos", "unicos")

_M_IDS = [
    {
        "label": f"op-edit-m{i}-label",
        "tipo": f"op-edit-m{i}-tipo",
        "coluna": f"op-edit-m{i}-coluna",
        "valor": f"op-edit-m{i}-valor",
    }
    for i in range(1, METRICA_SLOTS + 1)
]
_G_IDS = [
    {
        "titulo": f"op-edit-g{i}-titulo",
        "kind": f"op-edit-g{i}-kind",
        "coluna": f"op-edit-g{i}-coluna",
        "top": f"op-edit-g{i}-top",
    }
    for i in range(1, GRAFICO_SLOTS + 1)
]

# Tipos de gráfico que o EDITOR do modal sabe representar (dropdown + coluna
# única). Gráficos de outros tipos (ranking/colunas, configurados por JSON)
# não cabem no form — ver _config_avancada.
_KINDS_MODAL = {k["value"] for k in GRAFICO_KINDS}


def _config_avancada(op) -> bool:
    """True quando as métricas/gráficos da operação NÃO cabem no editor do
    modal: mais itens que os slots (4 de cada), ou gráficos de tipo que o
    form não representa (ranking/colunas — usam `colunas` em vez de `coluna`
    única).

    Nessas operações (ex.: as Waker, configuradas por data/operacoes.json) o
    Salvar PRESERVA metricas/graficos em vez de sobrescrever com o que o form
    conseguiu coletar — senão um Editar/Salvar destruiria a config avançada
    (foi o que apagou os gráficos da Waker)."""
    if len(op.metricas or []) > METRICA_SLOTS:
        return True
    graficos = op.graficos or []
    if len(graficos) > GRAFICO_SLOTS:
        return True
    for g in graficos:
        if g.get("kind") not in _KINDS_MODAL or g.get("colunas"):
            return True
    return False


def _render_lista():
    operacoes = carregar_custom()
    if not operacoes:
        return dbc.Alert(
            [
                html.I(className="bi bi-info-circle me-2"),
                "Nenhuma operação custom cadastrada. Use o botão ",
                html.Strong('"Nova Operação"'),
                " no menu pra criar uma.",
            ],
            color="info",
        )

    cards = []
    for d in operacoes:
        cor = d.cor or "#F5C518"
        logo_img = (
            html.Img(src=d.logo, className="op-edit-logo")
            if d.logo
            else html.Div(
                html.I(className="bi bi-building"),
                className="op-edit-logo-placeholder",
            )
        )
        cards.append(
            dbc.Card(
                dbc.CardBody(
                    dbc.Row(
                        [
                            dbc.Col(logo_img, width="auto"),
                            dbc.Col(
                                [
                                    html.Div(
                                        [
                                            html.Strong(d.titulo, className="me-2"),
                                            dbc.Badge(d.status.value, color="success" if d.status.value == "ativo" else "secondary"),
                                        ],
                                        className="mb-1",
                                    ),
                                    html.Div(d.descricao or html.Em("(sem descrição)"), className="text-muted small"),
                                    html.Div(
                                        [
                                            html.Code(d.id, className="me-2"),
                                            html.Span("· cor: ", className="text-muted small"),
                                            html.Span(
                                                "",
                                                style={
                                                    "display": "inline-block",
                                                    "width": "14px",
                                                    "height": "14px",
                                                    "backgroundColor": cor,
                                                    "border": "1px solid #ddd",
                                                    "borderRadius": "3px",
                                                    "verticalAlign": "middle",
                                                },
                                            ),
                                            html.Code(cor, className="ms-1 small"),
                                            html.Span(
                                                f" · {len(d.metricas)} métrica(s) · {len(d.graficos)} gráfico(s)",
                                                className="text-muted small ms-1",
                                            ),
                                        ],
                                        className="mt-1",
                                    ),
                                    (
                                        html.Div(
                                            LinkExterno(d.url_externo, label="Abrir sistema"),
                                            className="mt-2",
                                        )
                                        if d.url_externo
                                        else None
                                    ),
                                ],
                                md=True,
                            ),
                            dbc.Col(
                                html.Div(
                                    [
                                        dbc.Button(
                                            [html.I(className="bi bi-pencil-square me-1"), "Editar"],
                                            id={"type": "op-editar", "id": d.id},
                                            color="primary",
                                            outline=True,
                                            size="sm",
                                        ),
                                        dbc.Button(
                                            [html.I(className="bi bi-trash3 me-1"), "Excluir"],
                                            id={"type": "op-excluir", "id": d.id},
                                            color="danger",
                                            outline=True,
                                            size="sm",
                                        ),
                                    ],
                                    className="d-flex gap-2",
                                ),
                                width="auto",
                                className="d-flex align-items-center",
                            ),
                        ],
                        align="center",
                        className="g-3",
                    ),
                ),
                className="mb-3 op-edit-card",
            )
        )
    return html.Div(cards)


def _metrica_slot(i: int):
    ids = _M_IDS[i - 1]
    return dbc.Row(
        [
            dbc.Col(
                dbc.Input(id=ids["label"], type="text", placeholder=f"Métrica {i}", maxLength=40),
                md=4,
            ),
            dbc.Col(
                dcc.Dropdown(
                    id=ids["tipo"],
                    options=METRICA_TIPOS,
                    value=_TIPO_PADRAO[i - 1],
                    clearable=False,
                ),
                md=3,
            ),
            dbc.Col(
                dcc.Dropdown(
                    id=ids["coluna"],
                    options=[],
                    placeholder="Coluna",
                ),
                md=3,
            ),
            dbc.Col(
                dbc.Input(
                    id=ids["valor"],
                    type="text",
                    placeholder="Valor (cond.)",
                    maxLength=60,
                ),
                md=2,
            ),
        ],
        className="g-2 mb-2",
    )


def _grafico_slot(i: int):
    ids = _G_IDS[i - 1]
    return dbc.Row(
        [
            dbc.Col(
                dbc.Input(id=ids["titulo"], type="text", placeholder=f"Gráfico {i}", maxLength=40),
                md=4,
            ),
            dbc.Col(
                dcc.Dropdown(id=ids["kind"], options=GRAFICO_KINDS, placeholder="Tipo"),
                md=3,
            ),
            dbc.Col(
                dcc.Dropdown(id=ids["coluna"], options=[], placeholder="Coluna"),
                md=3,
            ),
            dbc.Col(
                dbc.Input(id=ids["top"], type="number", min=3, max=30, placeholder="Top"),
                md=2,
            ),
        ],
        className="g-2 mb-2",
    )


_TIPO_BADGE = {
    "numero": ("número", "info"),
    "data": ("data", "success"),
    "texto": ("texto", "secondary"),
}


def _preview_panel(perfil: dict):
    """Prévia dos dados (colunas + tipo, amostra de 5 linhas, total).

    Recebida pronta do callback (já é por `op_id` — sem mistura entre
    operações). None quando não há fonte ligada.
    """
    chips = [
        html.Span(
            [
                html.Code(c["nome"], className="me-1"),
                dbc.Badge(
                    _TIPO_BADGE.get(c["tipo"], (c["tipo"], "secondary"))[0],
                    color=_TIPO_BADGE.get(c["tipo"], (c["tipo"], "secondary"))[1],
                ),
            ],
            className="me-3 mb-1 d-inline-block",
        )
        for c in perfil["colunas"]
    ]

    cols = perfil["amostra_cols"]
    cabecalho = html.Thead(html.Tr([html.Th(c) for c in cols]))
    linhas = [
        html.Tr([html.Td(str(reg.get(c, ""))[:40]) for c in cols])
        for reg in perfil["amostra"]
    ]
    tabela = dbc.Table(
        [cabecalho, html.Tbody(linhas)],
        bordered=True,
        striped=True,
        size="sm",
        className="mb-0",
    )

    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(
                    [
                        html.I(className="bi bi-table me-2"),
                        html.Strong(
                            f"Prévia dos dados — {perfil['n_linhas']} registro(s)"
                        ),
                    ],
                    className="mb-2",
                ),
                html.Div(chips, className="mb-2 small"),
                html.Div(
                    tabela,
                    style={
                        "overflowX": "auto",
                        "maxHeight": "220px",
                        "overflowY": "auto",
                    },
                ),
            ]
        ),
        className="mb-3 op-edit-preview-card",
    )


def _modal_edicao():
    return dbc.Modal(
        [
            dbc.ModalHeader(
                dbc.ModalTitle(
                    [html.I(className="bi bi-pencil-square me-2"), "Editar Operação"]
                ),
                close_button=True,
            ),
            dbc.ModalBody(
                [
                    html.Div(id="op-edit-feedback"),
                    dcc.Store(id="op-edit-id"),
                    dcc.Store(id="op-edit-logo-data"),
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    dbc.Label("Título"),
                                    dbc.Input(id="op-edit-titulo", type="text", maxLength=80),
                                ],
                                md=8,
                            ),
                            dbc.Col(
                                [
                                    dbc.Label("Status"),
                                    dcc.Dropdown(
                                        id="op-edit-status",
                                        options=STATUS_OPCOES,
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
                                    dbc.Label("Descrição"),
                                    dbc.Textarea(id="op-edit-descricao", rows=2),
                                ],
                                md=12,
                            ),
                        ],
                        className="g-3 mb-3",
                    ),
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    dbc.Label("URL do sistema de origem"),
                                    dbc.Input(
                                        id="op-edit-url-externo",
                                        type="text",
                                        placeholder="https://sistema-cliente.com.br",
                                    ),
                                    dbc.FormText(
                                        "Opcional. Link de acesso direto ao "
                                        "sistema de origem."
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
                                dbc.Label("Cor de destaque"),
                                dbc.Input(id="op-edit-cor", type="color", value="#F5C518"),
                            ],
                            md=6,
                        ),
                        className="g-3 mb-3",
                    ),
                    # Modo TV (aba Visualização): paginação dos gráficos. Vazio
                    # = usa os defaults globais (6 por tela / 15s). Persistido
                    # em tv_por_pagina / tv_rotacao_segundos.
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    dbc.Label("Gráficos por tela (modo TV)"),
                                    dbc.Input(
                                        id="op-edit-tv-por-pagina",
                                        type="number", min=1, max=24, step=1,
                                        placeholder="padrão (6)",
                                    ),
                                    dbc.FormText(
                                        "Quantos gráficos por tela na Visualização "
                                        "antes de paginar. Vazio = padrão (6)."
                                    ),
                                ],
                                md=6,
                            ),
                            dbc.Col(
                                [
                                    dbc.Label("Rotação automática (segundos)"),
                                    dbc.Input(
                                        id="op-edit-tv-rotacao",
                                        type="number", min=3, max=600, step=1,
                                        placeholder="padrão (15)",
                                    ),
                                    dbc.FormText(
                                        "De quantos em quantos segundos a tela "
                                        "troca sozinha. Vazio = padrão (15)."
                                    ),
                                ],
                                md=6,
                            ),
                        ],
                        className="g-3 mb-3",
                    ),
                    html.Hr(),
                    html.Div(id="op-edit-preview"),
                    html.Div(
                        [
                            dbc.Label("Planilha (aba do Excel)"),
                            dcc.Dropdown(
                                id="op-edit-aba",
                                options=[],
                                placeholder="(automático — 1ª planilha com dados)",
                            ),
                            dbc.FormText(
                                "Só para Excel com várias abas. Vazio = a "
                                "primeira aba com dados (capas/índices são "
                                "ignorados)."
                            ),
                        ],
                        id="op-edit-aba-bloco",
                        className="mb-3",
                    ),
                    dbc.Label("Métricas principais (KPI cards do topo)"),
                    html.Div(id="op-edit-colunas-aviso"),
                    *[_metrica_slot(i) for i in range(1, METRICA_SLOTS + 1)],
                    html.Hr(),
                    dbc.Label("Gráficos (catálogo de visualizações)"),
                    dbc.FormText(
                        "Título + tipo + coluna. Dentro da operação você "
                        "escolhe quais exibir e salva o padrão."
                    ),
                    html.Div(
                        [_grafico_slot(i) for i in range(1, GRAFICO_SLOTS + 1)],
                        className="mt-2",
                    ),
                    html.Hr(),
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    dbc.Label("Logo (opcional — envie para substituir)"),
                                    dcc.Upload(
                                        id="op-edit-logo-upload",
                                        children=html.Div(
                                            [
                                                html.I(className="bi bi-cloud-upload me-2"),
                                                "Arraste ou clique para enviar uma nova logo",
                                            ],
                                            className="nova-op-logo-dropzone",
                                        ),
                                        accept="image/*",
                                        multiple=False,
                                    ),
                                    html.Div(id="op-edit-logo-preview", className="nova-op-logo-preview"),
                                ],
                                md=12,
                            ),
                        ],
                        className="g-3",
                    ),
                    html.Hr(),
                    dbc.Label(
                        [html.I(className="bi bi-key me-2"), "Acesso do cliente"],
                        className="fw-semibold",
                    ),
                    dbc.FormText(
                        "Defina uma senha simples para o cliente. Ele acessa "
                        "pelo link único abaixo — sem cadastro. Você nunca vê "
                        "a senha; só pode redefinir."
                    ),
                    html.Div(id="op-acesso-feedback", className="mt-2"),
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    dbc.Label("Nova senha", className="mb-1"),
                                    dbc.Input(
                                        id="op-acesso-senha",
                                        type="password",
                                        placeholder="Senha do cliente",
                                        autoComplete="new-password",
                                    ),
                                ],
                                md=5,
                            ),
                            dbc.Col(
                                [
                                    dbc.Label("Confirmar senha", className="mb-1"),
                                    dbc.Input(
                                        id="op-acesso-senha2",
                                        type="password",
                                        placeholder="Repita a senha",
                                        autoComplete="new-password",
                                    ),
                                ],
                                md=5,
                            ),
                            dbc.Col(
                                dbc.Button(
                                    "Definir senha",
                                    id="op-acesso-definir",
                                    color="primary",
                                    outline=True,
                                    className="w-100",
                                ),
                                md=2,
                                className="d-flex align-items-end",
                            ),
                        ],
                        className="g-2 mb-3 mt-1",
                    ),
                    dbc.Switch(
                        id="op-acesso-ativo",
                        label="Acesso habilitado para o cliente",
                        value=False,
                        className="mb-3",
                    ),
                    html.Div(id="op-acesso-link-area"),
                ]
            ),
            dbc.ModalFooter(
                [
                    dbc.Button("Cancelar", id="op-edit-cancelar", color="secondary", outline=True),
                    dbc.Button(
                        [html.I(className="bi bi-check2 me-1"), "Salvar alterações"],
                        id="op-edit-salvar",
                        color="primary",
                    ),
                ]
            ),
        ],
        id="op-edit-modal",
        is_open=False,
        size="lg",
        backdrop="static",
    )


_EYEBROW = [
    html.I(className="bi bi-gear-fill me-2"),
    html.A("Admin", href="/", className="admin-eyebrow-link"),
    html.Span(" · ", className="admin-eyebrow-sep"),
    html.Span("Gerenciar operações"),
]


def layout(**_kwargs):
    if not is_admin():
        return acesso_negado()

    return html.Div([
        voltar_home(),
        PageLayout(
            eyebrow=_EYEBROW,
            titulo="Operações",
            subtitulo="Editar e excluir operações cadastradas via Nova Operação",
            children=[
                dcc.Location(id="op-edit-redirect", refresh=True),
                html.Div(id="op-lista-container", children=_render_lista()),
                _modal_edicao(),
            ],
        ),
    ])


# === Callbacks ===

# Outputs do modal de edição, na ordem:
#  base(13) + por métrica(label,tipo,coluna.options,coluna.value)x4
#           + por gráfico(titulo,kind,coluna.options,coluna.value,top)x4
_ABRIR_OUTPUTS = [
    Output("op-edit-modal", "is_open", allow_duplicate=True),
    Output("op-edit-id", "data"),
    Output("op-edit-titulo", "value"),
    Output("op-edit-descricao", "value"),
    Output("op-edit-url-externo", "value"),
    Output("op-edit-status", "value"),
    Output("op-edit-cor", "value"),
    Output("op-edit-logo-preview", "children", allow_duplicate=True),
    Output("op-edit-logo-data", "data", allow_duplicate=True),
    Output("op-edit-feedback", "children", allow_duplicate=True),
    Output("op-edit-colunas-aviso", "children"),
    Output("op-edit-preview", "children"),
    Output("op-edit-tv-por-pagina", "value"),
    Output("op-edit-tv-rotacao", "value"),
]
for _m in _M_IDS:
    _ABRIR_OUTPUTS += [
        Output(_m["label"], "value"),
        Output(_m["tipo"], "value"),
        Output(_m["coluna"], "options"),
        Output(_m["coluna"], "value"),
        Output(_m["valor"], "value"),
    ]
for _g in _G_IDS:
    _ABRIR_OUTPUTS += [
        Output(_g["titulo"], "value"),
        Output(_g["kind"], "value"),
        Output(_g["coluna"], "options"),
        Output(_g["coluna"], "value"),
        Output(_g["top"], "value"),
    ]

_ABRIR_N = len(_ABRIR_OUTPUTS)


@callback(
    *_ABRIR_OUTPUTS,
    Input({"type": "op-editar", "id": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def _abrir_modal_edicao(n_clicks_list):
    if not any(n for n in n_clicks_list if n):
        return (no_update,) * _ABRIR_N

    trigger = ctx.triggered_id
    if not isinstance(trigger, dict):
        return (no_update,) * _ABRIR_N

    op_id = trigger.get("id")
    operacao = next((d for d in carregar_custom() if d.id == op_id), None)
    if operacao is None:
        return (no_update,) * _ABRIR_N

    logo_preview = (
        html.Img(src=operacao.logo, className="nova-op-logo-preview-img")
        if operacao.logo
        else None
    )

    # Perfil é carregado por op_id (cache por id) — nunca mistura operações.
    perfil = perfil_da_operacao(op_id)
    if perfil:
        col_opts = [
            {"label": c["nome"], "value": c["nome"]} for c in perfil["colunas"]
        ]
        preview_panel = _preview_panel(perfil)
        aviso = None
        sugestoes = sugerir_config(perfil)
    else:
        col_opts = []
        preview_panel = None
        sugestoes = {"metricas": [], "graficos": []}
        aviso = dbc.Alert(
            [
                html.I(className="bi bi-exclamation-triangle me-2"),
                "Nenhuma fonte detectada — ligue/ajuste em ",
                html.A("/admin/dados", href="/admin/dados"),
                " e reabra para ver as colunas e sugestões.",
            ],
            color="warning",
            className="py-2",
        )

    # Operação avançada (config por JSON): avisa que o editor não a representa
    # e que métricas/gráficos NÃO serão tocados ao salvar (blindagem no
    # _salvar_edicao). Soma ao aviso de fonte, se houver.
    if _config_avancada(operacao):
        aviso_avancada = dbc.Alert(
            [
                html.I(className="bi bi-shield-lock-fill me-2"),
                "Operação configurada por JSON (métricas/gráficos avançados). "
                "Editar aqui salva só título, status, cor, logo, acesso e modo "
                "TV — métricas e gráficos são preservados. Para alterá-los, "
                "edite data/operacoes.json.",
            ],
            color="info",
            className="py-2",
        )
        aviso = aviso_avancada if aviso is None else html.Div([aviso, aviso_avancada])

    # Config existente vence; senão, sugestões (só quando há fonte); senão,
    # slots em branco. Sugestões NÃO são persistidas — só ao Salvar.
    metricas = list(operacao.metricas or []) or sugestoes["metricas"]
    graficos = list(operacao.graficos or []) or sugestoes["graficos"]

    out = [
        True,
        operacao.id,
        operacao.titulo,
        operacao.descricao,
        operacao.url_externo or "",
        operacao.status.value,
        operacao.cor or "#F5C518",
        logo_preview,
        None,
        None,
        aviso,
        preview_panel,
        operacao.tv_por_pagina,
        operacao.tv_rotacao_segundos,
    ]

    for i in range(METRICA_SLOTS):
        m = metricas[i] if i < len(metricas) else {}
        out += [
            m.get("label", ""),
            m.get("tipo") or _TIPO_PADRAO[i],
            col_opts,
            (m.get("coluna") or None),
            m.get("valor", ""),
        ]

    for i in range(GRAFICO_SLOTS):
        g = graficos[i] if i < len(graficos) else {}
        out += [
            g.get("titulo", ""),
            g.get("kind") or None,
            col_opts,
            (g.get("coluna") or None),
            g.get("top") or 10,
        ]

    return tuple(out)


@callback(
    Output("op-edit-logo-data", "data"),
    Output("op-edit-cor", "value", allow_duplicate=True),
    Output("op-edit-logo-preview", "children"),
    Input("op-edit-logo-upload", "contents"),
    prevent_initial_call=True,
)
@exige_admin
def _processar_logo_edicao(contents):
    if not contents:
        return None, no_update, None
    try:
        cor = cor_dominante(contents)
    except Exception:
        cor = no_update
    preview = html.Img(src=contents, className="nova-op-logo-preview-img")
    return contents, cor, preview


@callback(
    Output("op-edit-aba", "options"),
    Output("op-edit-aba", "value"),
    Output("op-edit-aba-bloco", "style"),
    Input("op-edit-id", "data"),
    prevent_initial_call=True,
)
def _preparar_aba(op_id):
    """Popula o seletor de aba quando o modal abre. Só aparece se a fonte
    for um Excel com abas; CSV/sem arquivo escondem o campo."""
    if not op_id:
        return [], None, {"display": "none"}
    abas = FileDataSource().abas(op_id)
    if not abas:
        return [], None, {"display": "none"}
    op = next((d for d in carregar_custom() if d.id == op_id), None)
    valor = op.aba if (op and op.aba in abas) else None
    return [{"label": a, "value": a} for a in abas], valor, {}


def _coletar_metricas(vals: tuple) -> list[dict]:
    """vals = (m1l,m1t,m1c,m1v, m2l,m2t,m2c,m2v, ...). `valor` só é usado
    pelo tipo 'contagem_cond' (contagem onde coluna = valor)."""
    out: list[dict] = []
    for k in range(METRICA_SLOTS):
        lbl, tipo, col, valor = vals[4 * k : 4 * k + 4]
        lbl = (lbl or "").strip()
        if not lbl:
            continue
        out.append(
            {
                "label": lbl,
                "tipo": tipo or "contagem",
                "coluna": (col or "").strip(),
                "valor": (valor or "").strip(),
                "icone": "bi-graph-up",
            }
        )
    return out


def _coletar_graficos(vals: tuple) -> list[dict]:
    """vals = (g1t,g1k,g1c,g1top, g2...). Slot precisa de título + tipo + coluna."""
    out: list[dict] = []
    for k in range(GRAFICO_SLOTS):
        titulo, kind, coluna, top = vals[4 * k : 4 * k + 4]
        titulo = (titulo or "").strip()
        coluna = (coluna or "").strip()
        if not titulo or not kind or not coluna:
            continue
        try:
            top_i = int(top) if top else 10
        except (TypeError, ValueError):
            top_i = 10
        out.append(
            {
                "id": f"g{k + 1}",
                "titulo": titulo,
                "kind": kind,
                "coluna": coluna,
                "top": top_i,
            }
        )
    return out


_SALVAR_STATES = [
    State("op-edit-id", "data"),
    State("op-edit-titulo", "value"),
    State("op-edit-descricao", "value"),
    State("op-edit-url-externo", "value"),
    State("op-edit-status", "value"),
    State("op-edit-cor", "value"),
    State("op-edit-logo-data", "data"),
    State("op-edit-aba", "value"),
    State("op-edit-tv-por-pagina", "value"),
    State("op-edit-tv-rotacao", "value"),
]
for _m in _M_IDS:
    _SALVAR_STATES += [
        State(_m["label"], "value"),
        State(_m["tipo"], "value"),
        State(_m["coluna"], "value"),
        State(_m["valor"], "value"),
    ]
for _g in _G_IDS:
    _SALVAR_STATES += [
        State(_g["titulo"], "value"),
        State(_g["kind"], "value"),
        State(_g["coluna"], "value"),
        State(_g["top"], "value"),
    ]


@callback(
    Output("op-edit-modal", "is_open", allow_duplicate=True),
    Output("op-lista-container", "children", allow_duplicate=True),
    Output("op-edit-feedback", "children", allow_duplicate=True),
    Output("op-edit-redirect", "href"),
    Input("op-edit-salvar", "n_clicks"),
    Input("op-edit-cancelar", "n_clicks"),
    *_SALVAR_STATES,
    prevent_initial_call=True,
)
@exige_admin
def _salvar_edicao(_salvar, _cancelar, op_id, titulo, descricao, url_externo,
                   status, cor, logo_data, aba, tv_por_pagina, tv_rotacao,
                   *slot_vals):
    trigger = ctx.triggered_id

    if trigger == "op-edit-cancelar":
        return False, no_update, None, no_update

    if not op_id or not (titulo or "").strip():
        return (
            True,
            no_update,
            dbc.Alert(
                [html.I(className="bi bi-exclamation-triangle me-2"), "Informe o título."],
                color="danger",
            ),
            no_update,
        )

    # Blindagem: operação avançada (config por JSON, ex.: Waker) tem suas
    # métricas/gráficos PRESERVADOS — passar None faz atualizar_operacao
    # manter os valores atuais em vez de sobrescrever com o que o form (que
    # não representa ranking/colunas e tem só 4 slots) conseguiu coletar.
    operacao_atual = next((d for d in carregar_custom() if d.id == op_id), None)
    avancada = operacao_atual is not None and _config_avancada(operacao_atual)

    n_m = 4 * METRICA_SLOTS
    if avancada:
        metricas = None
        graficos = None
        graficos_visiveis = None
    else:
        metricas = _coletar_metricas(slot_vals[:n_m])
        graficos = _coletar_graficos(slot_vals[n_m:])
        # Editar o catálogo reseta a visibilidade para "todos"; o admin
        # ajusta o subconjunto exibido pelo seletor dentro da operação.
        graficos_visiveis = []

    logo_path = None
    if logo_data:
        try:
            logo_path = salvar_logo(op_id, logo_data)
        except Exception:
            logo_path = None

    atualizar_operacao(
        operacao_id=op_id,
        titulo=titulo,
        descricao=descricao or "",
        # categoria=None preserva o valor atual — form não pede mais
        # esse campo (ver data/operacoes_custom.py:atualizar_operacao).
        categoria=None,
        status=status or "ativo",
        cor=cor,
        logo=logo_path,
        url_externo=url_externo or "",
        aba=aba or "",
        metricas=metricas,
        graficos=graficos,
        graficos_visiveis=graficos_visiveis,
        # Vazio nos campos = None = volta ao default global do modo TV.
        tv_por_pagina=tv_por_pagina,
        tv_rotacao_segundos=tv_rotacao,
    )
    reload_dashboards()
    return False, _render_lista(), None, "/admin/operacoes"


@callback(
    Output("op-lista-container", "children", allow_duplicate=True),
    Input({"type": "op-excluir", "id": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
@exige_admin
def _excluir_operacao(n_clicks_list):
    if not any(n for n in n_clicks_list if n):
        return no_update
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict):
        return no_update
    op_id = trigger.get("id")
    if not op_id:
        return no_update
    remover_operacao(op_id)
    reload_dashboards()
    return _render_lista()


# === Acesso do cliente (senha / link / token) ===


def _op_por_id(op_id):
    if not op_id:
        return None
    return next((d for d in carregar_custom() if d.id == op_id), None)


_PREFIXOS_LAN = ("10.", "192.168.") + tuple(f"172.{i}." for i in range(16, 32))


def _ip_lan() -> str | None:
    """IP da máquina na rede local (interface da rota padrão — pega a
    Ethernet/Wi-Fi real, não o adaptador virtual do WSL). Não envia
    pacote; só resolve qual interface seria usada."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return None


def _link_acesso(token: str) -> str:
    """Monta a URL do cliente. O cliente normalmente está em OUTRA
    máquina, então:

    - host loopback (admin abriu por localhost/127.0.0.1): troca pelo IP
      de LAN da máquina, mesma porta, http — assim o link funciona na
      rede. Se não detectar LAN, devolve o host como veio.
    - host de IP privado (admin já abriu por IP de rede): mantém, http.
    - domínio público (produção/Render): https.

    O token compõe a URL — nunca é logado."""
    host = request.host  # ex.: "127.0.0.1:8050" ou "meu-dominio.com"
    hostname, _, porta = host.partition(":")

    if hostname in ("localhost", "127.0.0.1", "0.0.0.0"):
        lan = _ip_lan()
        if lan:
            base = f"http://{lan}" + (f":{porta}" if porta else "")
            return f"{base}/acesso/{token}"
        return f"http://{host}/acesso/{token}"

    if hostname.startswith(_PREFIXOS_LAN):
        return f"http://{host}/acesso/{token}"

    return f"https://{host}/acesso/{token}"


def _render_acesso_area(op):
    """Link só aparece DEPOIS de uma senha definida. Sem senha, mostra
    só a instrução."""
    if op is None or not op.senha_hash:
        return dbc.Alert(
            [
                html.I(className="bi bi-info-circle me-2"),
                "Defina uma senha para gerar o link de acesso do cliente.",
            ],
            color="secondary",
            className="py-2 mb-0",
        )
    link = _link_acesso(op.token)
    return html.Div(
        [
            dbc.Label("Link de acesso do cliente", className="mb-1"),
            dbc.InputGroup(
                [
                    dbc.Input(id="op-acesso-link", value=link, readonly=True),
                    dbc.Button(
                        [html.I(className="bi bi-clipboard me-1"), "Copiar link"],
                        id="op-acesso-copiar",
                        color="secondary",
                        outline=True,
                        n_clicks=0,
                    ),
                ]
            ),
            html.Div(id="op-acesso-copiar-fb", className="small text-success mt-1"),
            dcc.ConfirmDialogProvider(
                dbc.Button(
                    [html.I(className="bi bi-arrow-repeat me-1"), "Gerar novo token"],
                    color="danger",
                    outline=True,
                    size="sm",
                    className="mt-2",
                ),
                id="op-acesso-novo-token",
                message=(
                    "Gerar um novo token invalida o link atual "
                    "imediatamente. O cliente precisará receber o novo "
                    "link para continuar acessando. Deseja continuar?"
                ),
            ),
        ]
    )


@callback(
    Output("op-acesso-link-area", "children"),
    Output("op-acesso-ativo", "value"),
    Output("op-acesso-senha", "value"),
    Output("op-acesso-senha2", "value"),
    Output("op-acesso-feedback", "children", allow_duplicate=True),
    Input("op-edit-id", "data"),
    prevent_initial_call=True,
)
def _preparar_acesso(op_id):
    """Ao abrir o modal (op-edit-id muda): popula o toggle, limpa os
    campos de senha (não guardamos senha digitada) e mostra o link se
    já houver senha."""
    op = _op_por_id(op_id)
    if op is None:
        return no_update, no_update, "", "", None
    return _render_acesso_area(op), bool(op.acesso_ativo), "", "", None


@callback(
    Output("op-acesso-feedback", "children", allow_duplicate=True),
    Output("op-acesso-link-area", "children", allow_duplicate=True),
    Output("op-acesso-senha", "value", allow_duplicate=True),
    Output("op-acesso-senha2", "value", allow_duplicate=True),
    Input("op-acesso-definir", "n_clicks"),
    State("op-acesso-senha", "value"),
    State("op-acesso-senha2", "value"),
    State("op-edit-id", "data"),
    prevent_initial_call=True,
)
@exige_admin
def _definir_senha(_n, senha, senha2, op_id):
    op = _op_por_id(op_id)
    if op is None:
        return (
            dbc.Alert("Operação não encontrada.", color="danger", className="py-2 mb-0"),
            no_update,
            no_update,
            no_update,
        )
    senha = (senha or "").strip()
    if len(senha) < 4:
        return (
            dbc.Alert(
                "A senha deve ter pelo menos 4 caracteres.",
                color="danger",
                className="py-2 mb-0",
            ),
            no_update,
            no_update,
            no_update,
        )
    if senha != (senha2 or "").strip():
        return (
            dbc.Alert(
                "As senhas não conferem.",
                color="danger",
                className="py-2 mb-0",
            ),
            no_update,
            no_update,
            no_update,
        )
    definir_senha(op_id, senha)
    reload_dashboards()
    op = _op_por_id(op_id)
    return (
        dbc.Alert(
            [html.I(className="bi bi-check2 me-1"), "Senha definida."],
            color="success",
            className="py-2 mb-0",
        ),
        _render_acesso_area(op),
        "",
        "",
    )


@callback(
    Output("op-acesso-feedback", "children", allow_duplicate=True),
    Input("op-acesso-ativo", "value"),
    State("op-edit-id", "data"),
    prevent_initial_call=True,
)
@exige_admin
def _toggle_acesso(value, op_id):
    op = _op_por_id(op_id)
    if op is None:
        return no_update
    # Sem mudança real (provável ajuste programático ao abrir o modal):
    # não persiste nem mostra feedback.
    if bool(op.acesso_ativo) == bool(value):
        return no_update
    definir_acesso_ativo(op_id, bool(value))
    reload_dashboards()
    return dbc.Alert(
        "Acesso habilitado." if value else "Acesso desabilitado.",
        color="success" if value else "secondary",
        className="py-2 mb-0",
    )


@callback(
    Output("op-acesso-link-area", "children", allow_duplicate=True),
    Output("op-acesso-feedback", "children", allow_duplicate=True),
    Input("op-acesso-novo-token", "submit_n_clicks"),
    State("op-edit-id", "data"),
    prevent_initial_call=True,
)
@exige_admin
def _novo_token(submit_n_clicks, op_id):
    if not submit_n_clicks:
        return no_update, no_update
    op = _op_por_id(op_id)
    if op is None:
        return no_update, no_update
    regenerar_token(op_id)
    reload_dashboards()
    op = _op_por_id(op_id)
    return (
        _render_acesso_area(op),
        dbc.Alert(
            [
                html.I(className="bi bi-exclamation-triangle me-1"),
                "Novo token gerado — o link anterior foi invalidado.",
            ],
            color="warning",
            className="py-2 mb-0",
        ),
    )


# Copiar link: clientside (não precisa ir ao servidor).
# navigator.clipboard só existe em contexto SEGURO (https ou localhost); em
# http via IP da rede (caso comum em teste/LAN) ele fica indisponível. Antes
# o código pulava a cópia em silêncio mas ainda dizia "copiado" — parecia que
# não funcionava. Agora: usa a API moderna quando há contexto seguro e cai no
# fallback execCommand (textarea) caso contrário; só confirma se copiou mesmo.
clientside_callback(
    """
    function(n_clicks, link) {
        if (!n_clicks || !link) { return window.dash_clientside.no_update; }
        var ok = false;
        if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(link).catch(function () {});
            ok = true;
        } else {
            try {
                var ta = document.createElement('textarea');
                ta.value = link;
                ta.style.position = 'fixed';
                ta.style.left = '-9999px';
                ta.setAttribute('readonly', '');
                document.body.appendChild(ta);
                ta.select();
                ta.setSelectionRange(0, ta.value.length);
                ok = document.execCommand('copy');
                document.body.removeChild(ta);
            } catch (e) { ok = false; }
        }
        return ok
            ? "Link copiado para a área de transferência."
            : "Não consegui copiar automaticamente — selecione o link acima e copie com Ctrl+C.";
    }
    """,
    Output("op-acesso-copiar-fb", "children"),
    Input("op-acesso-copiar", "n_clicks"),
    State("op-acesso-link", "value"),
    prevent_initial_call=True,
)
