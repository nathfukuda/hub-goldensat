"""Modal stepper de configuração de visibilidade de dados (3 etapas).

Abre automaticamente após salvar uma conexão (o wiring no admin_dados grava
o `perm-trigger`). Fluxo:

  Etapa 1 — escolher tabelas/sheets/recursos (nº de colunas/linhas)
  Etapa 2 — por tabela escolhida, escolher colunas (tipo + flag sensível)
  Etapa 3 — resumo + operação destino + Confirmar (grava em data_permissions)

Todos os ids usam prefixo "perm-". A introspecção roda server-side num
callback disparado pelo gatilho. O consumo do lado do cliente é fase futura.
"""

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update
import dash_bootstrap_components as dbc

from datetime import date, timedelta

from data import api_config, db_config, ingest_api, introspect, permissions
from data.dashboards import DASHBOARDS
from data.source import FileDataSource


# ============================================
# Layout (fragmento pra dropar no admin_dados)
# ============================================

def PermissoesModal():
    return html.Div(
        [
            dcc.Store(id="perm-trigger"),
            dcc.Store(id="perm-introspect"),
            dcc.Store(id="perm-step", data=1),
            dcc.Store(id="perm-sel"),
            dbc.Modal(
                [
                    dbc.ModalHeader(dbc.ModalTitle("Visibilidade dos dados")),
                    dbc.ModalBody(id="perm-body"),
                    dbc.ModalFooter(
                        [
                            html.Div(id="perm-erro-inline", className="me-auto"),
                            dbc.Button(
                                [html.I(className="bi bi-arrow-left me-1"), "Voltar"],
                                id="perm-voltar", color="secondary", outline=True, n_clicks=0,
                            ),
                            dbc.Button(
                                ["Próximo", html.I(className="bi bi-arrow-right ms-1")],
                                id="perm-proximo", color="primary", n_clicks=0,
                            ),
                            dbc.Button(
                                [html.I(className="bi bi-check-circle me-1"), "Confirmar"],
                                id="perm-confirmar", color="success", n_clicks=0,
                            ),
                        ]
                    ),
                ],
                id="perm-modal",
                size="xl",
                is_open=False,
                backdrop="static",
                scrollable=True,
            ),
            html.Div(id="perm-feedback"),
        ]
    )


# ============================================
# Helpers
# ============================================

def _tabelas_para_dict(tabs: list[introspect.TabelaInfo]) -> list[dict]:
    return [
        {
            "nome": t.nome,
            "n_linhas": t.n_linhas,
            "aproximado": t.aproximado,
            "colunas": [
                {"nome": c.nome, "tipo": c.tipo, "sensivel": c.sensivel}
                for c in t.colunas
            ],
        }
        for t in tabs
    ]


def _introspectar_por_contexto(ctx_data: dict) -> tuple[list[dict], str | None]:
    """Roda a introspecção conforme o tipo da fonte. Retorna (tabelas, erro)."""
    tipo = ctx_data.get("tipo")
    fonte_id = ctx_data.get("fonte_id")
    try:
        if tipo == "db":
            cfg = next((c for c in db_config.carregar() if c["nome"] == fonte_id), None)
            if not cfg:
                return [], f"Conexão de banco '{fonte_id}' não encontrada."
            return _tabelas_para_dict(introspect.introspectar_db(cfg)), None

        if tipo == "api":
            cfg = next((c for c in api_config.carregar() if c["nome"] == fonte_id), None)
            if not cfg:
                return [], f"API '{fonte_id}' não encontrada."
            # url_template tem {begintime}/{endtime} — pra introspecção precisa
            # de uma URL real. Usa ontem (data passada, determinística e
            # geralmente já tem dado).
            template = cfg.get("url_template") or cfg.get("url") or ""
            try:
                url = ingest_api.montar_url(template, date.today() - timedelta(days=1))
            except (KeyError, IndexError):
                url = template  # template sem placeholders — usa como está
            return (
                _tabelas_para_dict(
                    introspect.introspectar_api(
                        url, cfg.get("headers", ""), rotulo=fonte_id
                    )
                ),
                None,
            )

        if tipo == "arquivo":
            src = FileDataSource()
            alvo = None
            for ext in src.EXTENSOES:
                p = src.base_dir / f"{fonte_id}{ext}"
                if p.exists():
                    alvo = p
                    break
            if alvo is None:
                return [], f"Arquivo da fonte '{fonte_id}' não encontrado em data/raw/."
            return _tabelas_para_dict(introspect.introspectar_arquivo(alvo)), None

        return [], f"Tipo de fonte desconhecido: {tipo!r}"
    except Exception as e:  # noqa: BLE001
        return [], f"Falha ao introspectar a fonte: {e}"


def _stepper(step: int):
    passos = [(1, "Tabelas"), (2, "Colunas"), (3, "Confirmação")]
    itens = []
    for n, rotulo in passos:
        estado = "perm-step-done" if n < step else ("perm-step-active" if n == step else "")
        itens.append(
            html.Div(
                [
                    html.Span(str(n), className="perm-step-num"),
                    html.Span(rotulo, className="perm-step-label"),
                ],
                className=f"perm-step-item {estado}",
            )
        )
    return html.Div(itens, className="perm-stepper mb-4")


# ============================================
# Render por etapa
# ============================================

def _render_etapa1(tabelas: list[dict], sel_tabelas: list[str]):
    if not tabelas:
        return dbc.Alert("Nenhuma tabela/recurso encontrado nesta fonte.", color="warning")
    opcoes = []
    for t in tabelas:
        n = t.get("n_linhas")
        aprox = "~" if t.get("aproximado") else ""
        n_txt = f"{aprox}{n} linhas" if n is not None else "linhas: ?"
        opcoes.append(
            {
                "label": f"  {t['nome']}  ·  {len(t['colunas'])} colunas  ·  {n_txt}",
                "value": t["nome"],
            }
        )
    return html.Div(
        [
            html.P("Selecione as tabelas/recursos que farão parte desta operação:",
                   className="text-muted"),
            dbc.Checklist(
                id={"type": "perm-chk-tab", "scope": "all"},
                options=opcoes,
                value=sel_tabelas if sel_tabelas else [t["nome"] for t in tabelas],
            ),
        ]
    )


def _render_etapa2(tabelas: list[dict], sel_tabelas: list[str], sel_colunas: dict):
    escolhidas = [t for t in tabelas if t["nome"] in (sel_tabelas or [])]
    if not escolhidas:
        return dbc.Alert("Volte e selecione ao menos uma tabela.", color="warning")
    cards = []
    for t in escolhidas:
        nome = t["nome"]
        previas = sel_colunas.get(nome)
        opcoes = []
        for c in t["colunas"]:
            label = [html.Code(c["nome"]), html.Span(f"  {c['tipo']}", className="text-muted small ms-1")]
            if c["sensivel"]:
                label.append(
                    dbc.Badge([html.I(className="bi bi-shield-lock-fill me-1"), "sensível"],
                              color="danger", className="ms-2")
                )
            opcoes.append({"label": html.Span(label), "value": c["nome"]})
        valor = previas if previas is not None else [c["nome"] for c in t["colunas"]]
        cards.append(
            dbc.Card(
                dbc.CardBody(
                    [
                        html.H6(
                            [html.I(className="bi bi-table me-2"), nome,
                             html.Span(f"  ({len(t['colunas'])} colunas)",
                                       className="text-muted small")],
                            className="mb-3",
                        ),
                        dbc.Checklist(
                            id={"type": "perm-chk-col", "tabela": nome},
                            options=opcoes,
                            value=valor,
                        ),
                    ]
                ),
                className="mb-3",
            )
        )
    return html.Div(
        [
            html.P("Marque as colunas que o cliente poderá visualizar. "
                   "Colunas sensíveis vêm destacadas.", className="text-muted"),
            *cards,
        ]
    )


def _render_etapa3(tabelas: list[dict], sel_tabelas: list[str], sel_colunas: dict,
                   operacao_id: str | None):
    linhas = []
    total_cols = 0
    for nome in sel_tabelas or []:
        cols = sel_colunas.get(nome, [])
        total_cols += len(cols)
        linhas.append(
            html.Li([html.Strong(nome), f" — {len(cols)} coluna(s) visível(is)"])
        )
    resumo = dbc.Alert(
        [
            html.Div([html.I(className="bi bi-list-check me-2"),
                      f"{len(sel_tabelas or [])} tabela(s), {total_cols} coluna(s) liberada(s)."]),
            html.Ul(linhas, className="mb-0 mt-2") if linhas else None,
        ],
        color="light",
    )
    return html.Div(
        [
            resumo,
            dbc.Label("Vincular esta configuração à operação:", className="fw-semibold"),
            dcc.Dropdown(
                id="perm-operacao",
                options=[{"label": d.titulo, "value": d.id} for d in DASHBOARDS],
                value=operacao_id,
                clearable=False,
            ),
            html.Div(
                "Clientes só verão as tabelas/colunas marcadas (consumo no "
                "dashboard será habilitado quando houver login de cliente).",
                className="text-muted small mt-2",
            ),
        ]
    )


# ============================================
# Callbacks
# ============================================

@callback(
    Output("perm-modal", "is_open", allow_duplicate=True),
    Output("perm-introspect", "data"),
    Output("perm-step", "data", allow_duplicate=True),
    Output("perm-sel", "data", allow_duplicate=True),
    Input("perm-trigger", "data"),
    prevent_initial_call=True,
)
def _abrir(ctx_data):
    if not ctx_data:
        return no_update, no_update, no_update, no_update

    tabelas, erro = _introspectar_por_contexto(ctx_data)

    fonte_id = ctx_data.get("fonte_id", "")
    operacao_id = ctx_data.get("operacao_id", "")

    # Pré-marca a partir do que já estava salvo (caso de edição).
    salvas = permissions.carregar_permissoes(operacao_id, fonte_id)
    sel_tabelas: list[str] = []
    sel_colunas: dict[str, list[str]] = {}
    for r in salvas:
        if r["visivel"]:
            sel_colunas.setdefault(r["tabela"], []).append(r["coluna"])
            if r["tabela"] not in sel_tabelas:
                sel_tabelas.append(r["tabela"])

    introspect_data = {"erro": erro, "tabelas": tabelas}
    sel = {
        "tabelas": sel_tabelas,
        "colunas": sel_colunas,
        "operacao_id": operacao_id,
        "fonte_id": fonte_id,
    }
    return True, introspect_data, 1, sel


@callback(
    Output("perm-body", "children"),
    Output("perm-voltar", "disabled"),
    Output("perm-proximo", "style"),
    Output("perm-confirmar", "style"),
    Input("perm-step", "data"),
    Input("perm-introspect", "data"),
    State("perm-sel", "data"),
)
def _render(step, introspect_data, sel):
    introspect_data = introspect_data or {}
    sel = sel or {}
    erro = introspect_data.get("erro")
    tabelas = introspect_data.get("tabelas", [])
    step = step or 1

    hide = {"display": "none"}
    show = {}

    if erro:
        corpo = html.Div([_stepper(step), dbc.Alert(
            [html.I(className="bi bi-exclamation-triangle-fill me-2"), erro], color="danger")])
        return corpo, True, hide, hide

    if step == 1:
        corpo = html.Div([_stepper(1), _render_etapa1(tabelas, sel.get("tabelas", []))])
        return corpo, True, show, hide
    if step == 2:
        corpo = html.Div([_stepper(2), _render_etapa2(
            tabelas, sel.get("tabelas", []), sel.get("colunas", {}))])
        return corpo, False, show, hide
    corpo = html.Div([_stepper(3), _render_etapa3(
        tabelas, sel.get("tabelas", []), sel.get("colunas", {}), sel.get("operacao_id"))])
    return corpo, False, hide, show


@callback(
    Output("perm-step", "data", allow_duplicate=True),
    Output("perm-sel", "data", allow_duplicate=True),
    Input("perm-proximo", "n_clicks"),
    Input("perm-voltar", "n_clicks"),
    State("perm-step", "data"),
    State("perm-sel", "data"),
    State({"type": "perm-chk-tab", "scope": ALL}, "value"),
    State({"type": "perm-chk-col", "tabela": ALL}, "value"),
    State({"type": "perm-chk-col", "tabela": ALL}, "id"),
    prevent_initial_call=True,
)
def _navegar(_prox, _volt, step, sel, chk_tab, chk_cols_vals, chk_cols_ids):
    if not ctx.triggered_id:
        return no_update, no_update
    step = step or 1
    sel = dict(sel or {})

    # `perm-chk-tab` é pattern-matching: ALL devolve lista (vazia se a etapa 1
    # não estiver renderizada), evitando erro de State de id inexistente.
    if step == 1 and chk_tab:
        sel["tabelas"] = chk_tab[0]
    if step == 2 and chk_cols_ids:
        cols = dict(sel.get("colunas", {}))
        for cid, val in zip(chk_cols_ids, chk_cols_vals):
            cols[cid["tabela"]] = val or []
        sel["colunas"] = cols

    if ctx.triggered_id == "perm-proximo":
        novo = min(3, step + 1)
    else:
        novo = max(1, step - 1)
    return novo, sel


@callback(
    Output("perm-modal", "is_open", allow_duplicate=True),
    Output("perm-feedback", "children"),
    Output("perm-erro-inline", "children"),
    Input("perm-confirmar", "n_clicks"),
    State("perm-sel", "data"),
    State("perm-introspect", "data"),
    State("perm-operacao", "value"),
    prevent_initial_call=True,
)
def _confirmar(n, sel, introspect_data, operacao_id):
    if not n:
        return no_update, no_update, no_update

    sel = sel or {}
    introspect_data = introspect_data or {}
    fonte_id = sel.get("fonte_id", "")
    sel_tabelas = sel.get("tabelas", []) or []
    sel_colunas = sel.get("colunas", {}) or {}

    if not operacao_id:
        return no_update, no_update, dbc.Badge(
            "Selecione a operação destino.", color="danger")
    if not sel_tabelas:
        return no_update, no_update, dbc.Badge(
            "Nenhuma tabela selecionada.", color="danger")

    # Pra cada tabela selecionada, persiste TODAS as colunas (visivel = marcada).
    por_nome = {t["nome"]: t for t in introspect_data.get("tabelas", [])}
    registros: list[permissions.PermissaoRegistro] = []
    for tab in sel_tabelas:
        visiveis = set(sel_colunas.get(tab, []))
        todas = [c["nome"] for c in por_nome.get(tab, {}).get("colunas", [])]
        for col in todas:
            registros.append(
                {"tabela": tab, "coluna": col, "visivel": col in visiveis}
            )

    try:
        n_grav = permissions.salvar_permissoes(operacao_id, fonte_id, registros)
    except Exception as e:  # noqa: BLE001
        return no_update, no_update, dbc.Badge(f"Erro ao salvar: {e}", color="danger")

    feedback = dbc.Alert(
        [
            html.I(className="bi bi-check-circle-fill me-2"),
            f"Permissões salvas: {len(sel_tabelas)} tabela(s), "
            f"{n_grav} regra(s) de coluna para a operação.",
        ],
        color="success",
        dismissable=True,
        duration=6000,
    )
    return False, feedback, ""
