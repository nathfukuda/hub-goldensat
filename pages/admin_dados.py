import base64
import json
import logging
from pathlib import Path

import dash
from dash import ALL, Input, MATCH, Output, State, callback, ctx, dcc, html, no_update
import dash_bootstrap_components as dbc

from components.page_layout import PageLayout
from components.table import Table
from components.admin_helpers import acesso_negado, voltar_home
from components.permissoes_modal import PermissoesModal
from components.link_externo import LinkExterno
from data.dashboards import DASHBOARDS
from data.mocks import MockDataSource
from data.readers import DATA_DIR
from data.source import FileDataSource
from data import api_config, cache, db_config, ingest_api, ingest_gscontroller, ingest_intnestle, ingest_waker, ingestao_historico, ingestao_saude, saude, upload_validation
from auth import is_admin, exige_admin

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/admin/dados", name="Fontes de Dados")


EXTENSOES_OK = (".csv", ".xlsx", ".xls", ".xlsm")

# Operações que aceitam MÚLTIPLAS planilhas: o upload acumula em
# data/raw/<id>/<nome-do-arquivo> (mantém o nome, não sobrescreve). A página da
# operação lê a pasta inteira. As demais seguem salvando 1 arquivo <id>.<ext>.
_MULTI_ARQUIVO = {"sompo-seguros"}


def _dropdown_operacoes():
    return [{"label": d.titulo, "value": d.id} for d in DASHBOARDS]


def _titulo_operacao(dashboard_id: str) -> str:
    return next((d.titulo for d in DASHBOARDS if d.id == dashboard_id), dashboard_id)


def _campo_url_externo(component_id: str, md: int = 12):
    """Campo opcional 'URL do sistema de origem' — link humano para o
    sistema onde os dados brutos vivem (não é a URL técnica de conexão)."""
    return dbc.Col(
        [
            dbc.Label("URL do sistema de origem", html_for=component_id),
            dbc.Input(
                id=component_id,
                placeholder="https://sistema-cliente.com.br",
                type="text",
            ),
            dbc.FormText("Opcional. Link de acesso direto ao sistema de origem."),
        ],
        md=md,
    )


# ============================================
# Seção: Upload de arquivo
# ============================================

def _secao_upload():
    return html.Section(
        [
            html.H3(
                [html.I(className="bi bi-upload me-2"), "Anexar arquivo (CSV / Excel)"],
                className="admin-secao-titulo",
            ),
            html.P(
                "Selecione a operação destino, depois arraste/escolha o arquivo. "
                "Ele será salvo como <id-da-operação>.<ext> em data/raw/.",
                className="text-muted small mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Operação destino", html_for="upload-dashboard"),
                            dcc.Dropdown(
                                id="upload-dashboard",
                                options=_dropdown_operacoes(),
                                placeholder="Selecione a operação...",
                                clearable=False,
                            ),
                        ],
                        md=6,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dcc.Upload(
                id="admin-upload",
                children=html.Div(
                    [
                        html.I(className="bi bi-cloud-upload-fill admin-upload-icon"),
                        html.Div("Clique ou arraste arquivo aqui", className="mt-2"),
                        html.Div(
                            f".csv, .xlsx, .xlsm, .xls (máx. "
                            f"{upload_validation.LIMITE_BYTES // (1024*1024)} MB)",
                            className="text-muted small mt-1",
                        ),
                    ]
                ),
                multiple=False,
                # accept omitido de propósito: com um `accept` restrito, o
                # navegador BARRA (cinza/ignora ao arrastar) formatos de fora da
                # lista SEM avisar → "não aparece nada". Deixando aberto, o
                # arquivo chega ao servidor e a validação dá a mensagem certa.
                # max_size também removido (descarte silencioso do browser); o
                # servidor valida tamanho em upload_validation.validar() com msg.
                className="admin-upload",
            ),
            html.Div(id="admin-upload-feedback", className="mt-3"),
        ],
        className="mb-5",
    )


# ============================================
# Seção: Conexão com API
# ============================================

# Cores semânticas — mesmas do data.saude pra coerência visual entre
# "saúde da leitura" (saude.py) e "saúde da ingestão" (este módulo).
_INGESTAO_CORES = {
    "ok":       ("#16A34A", "Ingestão OK"),
    "atrasado": ("#D97706", "Último ciclo há mais de 4h"),
    "erro":     ("#DC2626", "Último ciclo falhou"),
    "sem_dado": ("var(--color-text-muted)", "Ainda não rodou neste boot"),
}


def _conteudo_card_ingestao(nome: str):
    """Bolinha + nome + status + linhas de detalhe. Extraído pra o
    callback de 'Rodar agora' poder re-renderizar só essa parte do card,
    deixando o botão estável (mesma instância DOM, sem flicker)."""
    est = ingestao_saude.estado(nome)
    cor, texto = _INGESTAO_CORES[est["status"]]
    classes_dot = ""
    if est["status"] in ("erro", "atrasado"):
        classes_dot = " saude-pulse"

    linhas_info = []
    if est["ultima_ok"]:
        linhas_info.append(
            html.Div(
                [
                    html.I(className="bi bi-clock-history me-1"),
                    f"Última: {saude.humanizar_tempo(est['ultima_ok'])}",
                ],
                className="ingestao-card-linha",
            )
        )
    if est["status"] == "ok" and est["inseridos"] > 0:
        linhas_info.append(
            html.Div(
                [
                    html.I(className="bi bi-plus-circle me-1"),
                    f"{est['inseridos']:,}".replace(",", ".") + " inseridos no último ciclo",
                ],
                className="ingestao-card-linha",
            )
        )
    if est["status"] == "ok" and est["ignorados"] > 0:
        linhas_info.append(
            html.Div(
                [
                    html.I(className="bi bi-dash-circle me-1"),
                    f"{est['ignorados']:,}".replace(",", ".") + " ignorados (já estavam no banco)",
                ],
                className="ingestao-card-linha small text-muted",
            )
        )
    if est["mensagem"] and est["status"] == "erro":
        linhas_info.append(
            html.Div(
                [html.I(className="bi bi-exclamation-triangle me-1"), est["mensagem"]],
                className="ingestao-card-erro",
            )
        )

    return [
        html.Div(
            [
                html.Span(
                    html.I(className="bi bi-circle-fill"),
                    style={"color": cor, "fontSize": "0.7rem"},
                    className=f"me-2 align-middle{classes_dot}",
                ),
                html.Span(nome, className="ingestao-card-nome"),
                html.Small(texto, className="text-muted ms-auto"),
            ],
            className="d-flex align-items-center mb-2",
        ),
        *linhas_info,
    ]


_RODAR_AGORA_IDLE = [
    html.I(className="bi bi-arrow-clockwise me-1"),
    "Rodar agora",
]
_RODAR_AGORA_BUSY = [
    html.I(className="bi bi-hourglass-split me-1"),
    "Rodando...",
]


def _renderizar_historico(nome: str):
    """Tabela compacta com as últimas N execuções da config. Render
    custom (não DataTable do Dash) porque o dataset é pequeno e a UX
    cabe melhor numa lista de linhas leves dentro do Collapse."""
    runs = ingestao_historico.listar(nome, limite=20)
    if not runs:
        return html.P(
            "Sem execuções registradas ainda.",
            className="text-muted small mb-0",
        )
    resumo = ingestao_historico.resumo_recente(nome, ciclos=20)
    linhas = []
    for r in runs:
        ok = r["status"] == "ok"
        cor = "#16A34A" if ok else "#DC2626"
        quando_txt = (
            r["quando"].strftime("%d/%m %H:%M")
            if hasattr(r["quando"], "strftime")
            else str(r["quando"])
        )
        if ok:
            detalhe = f"{r['inseridos']:,}".replace(",", ".") + " inseridos"
            if r["ignorados"]:
                detalhe += f" · {r['ignorados']} ignorados"
        else:
            detalhe = r["mensagem"] or "Erro sem detalhe"
        linhas.append(
            html.Div(
                [
                    html.Span(
                        html.I(className="bi bi-circle-fill"),
                        style={"color": cor, "fontSize": "0.55rem"},
                        className="me-2 align-middle",
                    ),
                    html.Span(quando_txt, className="ingestao-hist-quando"),
                    html.Span(detalhe, className="ingestao-hist-detalhe ms-auto"),
                ],
                className="ingestao-hist-linha",
            )
        )
    return html.Div(
        [
            html.Div(
                [
                    html.Span("Últimos ", className="text-muted small"),
                    html.Strong(str(resumo["total"]), className="small"),
                    html.Span(" ciclos: ", className="text-muted small"),
                    html.Span(f"{resumo['ok']} OK", className="text-success small me-2"),
                    html.Span(
                        f"· {resumo['erro']} erro" if resumo["erro"] else "",
                        className="text-danger small me-2",
                    ),
                    html.Span(
                        "· " + f"{resumo['inseridos']:,}".replace(",", ".") + " inseridos no total",
                        className="text-muted small",
                    ),
                ],
                className="mb-2",
            ),
            html.Div(linhas, className="ingestao-hist-tabela"),
        ]
    )


_HISTORICO_IDLE = [html.I(className="bi bi-clock-history me-1"), "Histórico"]


def _card_ingestao(cfg: dict):
    """Card compacto com a saúde da ingestão de UMA config. Inclui:
    - botão 'Rodar agora' (ingerir_api(nome) sob demanda)
    - botão 'Histórico' (abre Collapse com últimos 20 ciclos)
    Pattern-matching callbacks abaixo, 1 por ação."""
    nome = cfg.get("nome", "?")
    return dbc.Col(
        html.Div(
            [
                html.Div(
                    _conteudo_card_ingestao(nome),
                    id={"type": "ingestao-conteudo", "nome": nome},
                ),
                html.Div(
                    [
                        dbc.Button(
                            _HISTORICO_IDLE,
                            id={"type": "ingestao-historico-btn", "nome": nome},
                            color="link",
                            size="sm",
                            className="ingestao-card-historico",
                        ),
                        dbc.Button(
                            _RODAR_AGORA_IDLE,
                            id={"type": "ingestao-rodar-btn", "nome": nome},
                            color="link",
                            size="sm",
                            className="ingestao-card-rodar",
                        ),
                    ],
                    className="ingestao-card-rodape",
                ),
                dbc.Collapse(
                    html.Div(
                        id={"type": "ingestao-hist-conteudo", "nome": nome},
                        className="ingestao-hist-wrapper",
                    ),
                    id={"type": "ingestao-hist-collapse", "nome": nome},
                    is_open=False,
                ),
            ],
            className="ingestao-card",
        ),
        md=6, xs=12,
    )


@callback(
    Output({"type": "ingestao-hist-collapse", "nome": MATCH}, "is_open"),
    Output({"type": "ingestao-hist-conteudo", "nome": MATCH}, "children"),
    Input({"type": "ingestao-historico-btn", "nome": MATCH}, "n_clicks"),
    State({"type": "ingestao-hist-collapse", "nome": MATCH}, "is_open"),
    State({"type": "ingestao-historico-btn", "nome": MATCH}, "id"),
    prevent_initial_call=True,
)
def _toggle_historico(_n_clicks, esta_aberto, btn_id):
    nome = btn_id["nome"]
    if esta_aberto:
        # Fecha sem reler — o conteúdo fica em cache no DOM até abrir de novo.
        return False, no_update
    return True, _renderizar_historico(nome)


@callback(
    Output({"type": "ingestao-conteudo", "nome": MATCH}, "children"),
    Output({"type": "ingestao-hist-conteudo", "nome": MATCH}, "children", allow_duplicate=True),
    Input({"type": "ingestao-rodar-btn", "nome": MATCH}, "n_clicks"),
    State({"type": "ingestao-rodar-btn", "nome": MATCH}, "id"),
    prevent_initial_call=True,
    # Botão desabilita + troca rótulo "Rodando..." enquanto o callback
    # roda. ingerir_api faz HTTP request (~1-30s) — feedback é crítico.
    running=[
        (Output({"type": "ingestao-rodar-btn", "nome": MATCH}, "disabled"), True, False),
        (Output({"type": "ingestao-rodar-btn", "nome": MATCH}, "children"), _RODAR_AGORA_BUSY, _RODAR_AGORA_IDLE),
    ],
)
@exige_admin
def _rodar_ingestao_agora(_n_clicks, btn_id):
    nome = btn_id["nome"]
    try:
        # Fontes Waker vivem no ingest_waker (não no api_configs.json) —
        # roteia pro dispatcher certo. Roda no processo do app (tem WAKER_*
        # no .env), grava no histórico SQLite compartilhado com o worker.
        if nome in ingest_waker.fontes():
            ingest_waker.ingerir_por_nome(nome)
        elif nome in ingest_gscontroller.fontes():
            ingest_gscontroller.ingerir_por_nome(nome)
        elif nome in ingest_intnestle.fontes():
            ingest_intnestle.ingerir_por_nome(nome)
        else:
            ingest_api.ingerir_api(nome)
    except Exception:
        # ingerir_* já chama ingestao_saude.marcar_erro / registra histórico
        # internamente — aqui só não deixamos a exception escapar pra UI.
        pass
    # Atualiza ambos: card visível + histórico (mesmo fechado, fica fresco
    # pra quando admin abrir).
    return _conteudo_card_ingestao(nome), _renderizar_historico(nome)


def _painel_ingestao():
    """Bloco no topo da aba API com saúde de cada fonte de ingestão + próximo
    ciclo do scheduler. Inclui as configs do api_configs.json E as fontes do
    Waker (ingest_waker, que não vivem no JSON). Sem nenhuma fonte, não mostra
    nada (form abaixo é o ponto de entrada)."""
    configs = api_config.carregar()
    # Fontes Waker entram como cards próprios (cfg mínimo só com o nome). A
    # saúde vem do histórico SQLite — compartilhado com o worker que ingere.
    configs = list(configs) + [
        {"nome": n} for n in
        ingest_waker.fontes() + ingest_gscontroller.fontes() + ingest_intnestle.fontes()
    ]
    if not configs:
        return None

    proxima = ingestao_saude.proxima_execucao()
    if proxima:
        from datetime import datetime
        delta = proxima - datetime.now()
        seg = int(delta.total_seconds())
        if seg <= 0:
            proxima_txt = "rodando agora"
        elif seg < 3600:
            proxima_txt = f"em {seg // 60} min"
        else:
            proxima_txt = f"em {seg // 3600}h{(seg % 3600) // 60:02d}"
    else:
        proxima_txt = "—"

    return html.Div(
        [
            html.H3(
                [html.I(className="bi bi-activity me-2"), "Estado da ingestão"],
                className="admin-secao-titulo",
            ),
            html.Div(
                [
                    html.I(className="bi bi-arrow-repeat me-2"),
                    html.Span("Próximo ciclo do scheduler: "),
                    html.Strong(proxima_txt, className="ms-1 ingestao-proxima"),
                ],
                className="text-muted small mb-3",
            ),
            dbc.Row(
                [_card_ingestao(cfg) for cfg in configs],
                className="g-3 mb-4",
            ),
        ]
    )


def _secao_api():
    painel = _painel_ingestao()
    return html.Section(
        ([painel] if painel else []) + [
            html.H3(
                [html.I(className="bi bi-cloud-fill me-2"), "Conectar com API"],
                className="admin-secao-titulo",
            ),
            html.P(
                "Cadastre uma fonte via API REST. O scheduler ingere os dados em "
                "SQLite a cada 3h (1ª execução faz backfill de N dias) e o dashboard "
                "lê do banco — fica resiliente a quedas do endpoint externo.",
                className="text-muted small mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Nome lógico", html_for="api-nome"),
                            dbc.Input(
                                id="api-nome",
                                placeholder="ex: vendas_erp",
                                type="text",
                            ),
                            dbc.FormText("Identificador usado em ler('nome')"),
                        ],
                        md=6,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Operação destino", html_for="api-dashboard"),
                            dcc.Dropdown(
                                id="api-dashboard",
                                options=_dropdown_operacoes(),
                                placeholder="Selecione a operação...",
                                clearable=False,
                            ),
                        ],
                        md=6,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Row(
                [_campo_url_externo("api-url-externo")],
                className="g-3 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("URL com placeholders de data", html_for="api-url"),
                            dbc.Input(
                                id="api-url",
                                placeholder="https://api.exemplo.com/alertas?inicio={begintime}&fim={endtime}",
                                type="text",
                            ),
                            dbc.FormText(
                                "Use {begintime} e {endtime} no lugar das datas — "
                                "o scheduler substitui por 00:00:00 e 23:59:59 de "
                                "cada dia da janela."
                            ),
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
                            dbc.Label("Headers (JSON, opcional)", html_for="api-headers"),
                            dbc.Textarea(
                                id="api-headers",
                                placeholder='{"Authorization": "Bearer token"}',
                                rows=3,
                            ),
                            dbc.FormText("Cabeçalhos HTTP em JSON, e.g. para auth"),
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
                            dbc.Label("Chave única", html_for="api-chave-unica"),
                            dbc.Input(
                                id="api-chave-unica",
                                placeholder="guid",
                                type="text",
                                value="guid",
                            ),
                            dbc.FormText(
                                "Campo do JSON usado pra deduplicar inserts "
                                "(ex.: guid, id, alarmId)."
                            ),
                        ],
                        md=4,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Tabela destino", html_for="api-tabela"),
                            dbc.Input(
                                id="api-tabela",
                                placeholder="(auto: api_<nome>)",
                                type="text",
                            ),
                            dbc.FormText(
                                "Tabela em data/raw/api_data.db onde os dados ficam. "
                                "Deixe vazio para auto-gerar."
                            ),
                        ],
                        md=4,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Dias de backfill", html_for="api-backfill"),
                            dbc.Input(
                                id="api-backfill",
                                type="number",
                                value=30,
                                min=1,
                                max=365,
                            ),
                            dbc.FormText(
                                "Quantos dias para trás puxar no 1º run "
                                "(depois só atualiza hoje)."
                            ),
                        ],
                        md=4,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Button(
                [html.I(className="bi bi-save me-1"), "Salvar configuração"],
                id="api-salvar-btn",
                color="primary",
                n_clicks=0,
            ),
            html.Div(id="api-feedback", className="mt-3"),
            html.Div(id="api-lista", className="mt-4", children=_render_lista_apis_placeholder()),
        ],
        className="mb-5",
    )


def _render_lista_apis_placeholder():
    """Renderiza a lista de APIs (chamada inicial ao montar a página)."""
    configs = api_config.carregar()
    return _render_lista_apis(configs)


# ============================================
# Seção: Conexão com Banco de Dados
# ============================================

TIPO_LABEL = {t["value"]: t["label"] for t in db_config.TIPOS_DB}


def _secao_db():
    return html.Section(
        [
            html.H3(
                [html.I(className="bi bi-hdd-stack-fill me-2"), "Conectar com Banco de Dados"],
                className="admin-secao-titulo",
            ),
            html.P(
                "Cadastre uma fonte via banco e associe a uma operação. "
                "A conexão real será implementada depois — por enquanto a "
                "configuração é apenas persistida em data/db_configs.json.",
                className="text-muted small mb-2",
            ),
            dbc.Alert(
                [
                    html.I(className="bi bi-shield-exclamation me-2"),
                    "Senhas são salvas em texto puro no JSON local. Não use credenciais "
                    "de produção até a camada de segredos estar pronta.",
                ],
                color="warning",
                className="small py-2 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Nome lógico", html_for="db-nome"),
                            dbc.Input(
                                id="db-nome",
                                placeholder="ex: vendas_postgres",
                                type="text",
                            ),
                            dbc.FormText("Identificador único do dataset."),
                        ],
                        md=4,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Operação destino", html_for="db-dashboard"),
                            dcc.Dropdown(
                                id="db-dashboard",
                                options=_dropdown_operacoes(),
                                placeholder="Selecione a operação...",
                                clearable=False,
                            ),
                        ],
                        md=4,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Tipo", html_for="db-tipo"),
                            dcc.Dropdown(
                                id="db-tipo",
                                options=db_config.TIPOS_DB,
                                value="postgres",
                                clearable=False,
                            ),
                        ],
                        md=4,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Row(
                [_campo_url_externo("db-url-externo")],
                className="g-3 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Database / arquivo", html_for="db-database"),
                            dbc.Input(
                                id="db-database",
                                placeholder="ex: vendas_prod  ou  C:\\dados\\local.db",
                                type="text",
                            ),
                            dbc.FormText(
                                id="db-database-help",
                                children="Nome da database no servidor.",
                            ),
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
                            dbc.Label("Host", html_for="db-host"),
                            dbc.Input(
                                id="db-host",
                                placeholder="ex: db.empresa.com",
                                type="text",
                            ),
                        ],
                        md=8,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Porta", html_for="db-porta"),
                            dbc.Input(
                                id="db-porta",
                                placeholder="5432",
                                type="number",
                                min=1,
                                max=65535,
                            ),
                        ],
                        md=4,
                    ),
                ],
                id="db-row-conexao",
                className="g-3 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Usuário", html_for="db-usuario"),
                            dbc.Input(
                                id="db-usuario",
                                placeholder="ex: app_readonly",
                                type="text",
                                autoComplete="off",
                            ),
                        ],
                        md=6,
                    ),
                    dbc.Col(
                        [
                            dbc.Label("Senha", html_for="db-senha"),
                            dbc.Input(
                                id="db-senha",
                                type="password",
                                autoComplete="new-password",
                            ),
                        ],
                        md=6,
                    ),
                ],
                id="db-row-credenciais",
                className="g-3 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            dbc.Label("Query SQL (opcional)", html_for="db-query"),
                            dbc.Textarea(
                                id="db-query",
                                placeholder="SELECT * FROM tabela WHERE data >= CURRENT_DATE - INTERVAL '30 day'",
                                rows=3,
                            ),
                            dbc.FormText(
                                'Consulta que retorna os dados. Se vazio, usa '
                                'SELECT * FROM "<id_da_operação>" como padrão.'
                            ),
                        ],
                        md=12,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Button(
                [html.I(className="bi bi-save me-1"), "Salvar configuração"],
                id="db-salvar-btn",
                color="primary",
                n_clicks=0,
            ),
            html.Div(id="db-feedback", className="mt-3"),
            html.Div(id="db-lista", className="mt-4", children=_render_lista_dbs_placeholder()),
        ],
        className="mb-5",
    )


def _render_lista_dbs_placeholder():
    return _render_lista_dbs(db_config.carregar())


def _render_lista_dbs(configs=None):
    if configs is None:
        configs = db_config.carregar()
    if not configs:
        return html.Div(
            "Nenhuma conexão de banco cadastrada.",
            className="text-muted fst-italic",
        )

    def _resumo_conexao(c):
        tipo = c.get("tipo", "")
        if tipo == "sqlite":
            return html.Code(c.get("database") or "—")
        host = c.get("host") or "—"
        porta = c.get("porta") or db_config.PORTAS_PADRAO.get(tipo) or ""
        database = c.get("database") or ""
        alvo = f"{host}:{porta}/{database}" if porta else f"{host}/{database}"
        return html.Code(alvo)

    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                dbc.Row(
                    [
                        dbc.Col(
                            [
                                html.Div(
                                    [
                                        html.Strong(c["nome"]),
                                        html.Span(" → ", className="text-muted"),
                                        html.Span(
                                            _titulo_operacao(c.get("dashboard_id", "")),
                                            className="text-primary",
                                        ),
                                        dbc.Badge(
                                            TIPO_LABEL.get(c.get("tipo", ""), c.get("tipo", "—")),
                                            color="secondary",
                                            className="ms-2",
                                        ),
                                    ],
                                    className="mb-1",
                                ),
                                html.Div(_resumo_conexao(c), className="mb-1"),
                                html.Div(
                                    " · ".join(
                                        p for p in [
                                            (f"Criado em {c['criado_em']}"
                                             if c.get("criado_em") else ""),
                                            (f"query definida ({len(c['query'])} chars)"
                                             if c.get("query") else ""),
                                        ] if p
                                    ),
                                    className="text-muted small",
                                ),
                                (
                                    html.Div(
                                        LinkExterno(
                                            c.get("url_externo"),
                                            label="Abrir sistema",
                                        ),
                                        className="mt-2",
                                    )
                                    if c.get("url_externo")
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
                                        id={"type": "db-editar", "nome": c["nome"]},
                                        color="primary",
                                        outline=True,
                                        size="sm",
                                        n_clicks=0,
                                        title="Editar esta conexão",
                                    ),
                                    dbc.Button(
                                        [html.I(className="bi bi-trash3 me-1"), "Excluir"],
                                        id={"type": "db-excluir", "nome": c["nome"]},
                                        color="danger",
                                        outline=True,
                                        size="sm",
                                        n_clicks=0,
                                        title="Remover esta conexão",
                                    ),
                                ],
                                className="d-flex gap-2",
                            ),
                            md="auto",
                            className="d-flex align-items-center",
                        ),
                    ],
                    align="center",
                    className="g-2",
                )
            )
            for c in configs
        ]
    )


def _render_lista_apis(configs=None):
    if configs is None:
        configs = api_config.carregar()
    if not configs:
        return html.Div(
            "Nenhuma API cadastrada.",
            className="text-muted fst-italic",
        )
    def _meta(c):
        tabela = c.get("tabela_destino") or f"api_{c['nome']}"
        partes = [
            f"Criado em {c.get('criado_em', '—')}",
            f" · chave: {c.get('chave_unica', 'guid')}",
            f" · tabela: {tabela}",
            f" · backfill: {c.get('dias_backfill', 30)}d",
        ]
        if c.get("headers"):
            partes.append(f" · headers: {c['headers'][:60]}…")
        return partes

    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                [
                    html.Div(
                        [
                            html.Strong(c["nome"]),
                            html.Span(" → ", className="text-muted"),
                            html.Span(_titulo_operacao(c.get("dashboard_id", "")), className="text-primary"),
                        ],
                        className="mb-1",
                    ),
                    html.Div(
                        html.Code(c.get("url_template") or c.get("url") or ""),
                        className="mb-1",
                    ),
                    html.Div(_meta(c), className="text-muted small"),
                    (
                        html.Div(
                            LinkExterno(c.get("url_externo"), label="Abrir sistema"),
                            className="mt-2",
                        )
                        if c.get("url_externo")
                        else None
                    ),
                ]
            )
            for c in configs
        ]
    )


# ============================================
# Seção: Listar fontes existentes
# ============================================

def _card_dataset(nome: str, source, label_operacao: str | None = None, deletavel: bool = False):
    try:
        df = source.ler(nome)
        n_linhas = len(df)
        colunas = ", ".join(map(str, df.columns))
        preview = Table(df.head(10), page_size=10)
        meta = f"{n_linhas} linhas · {len(df.columns)} colunas"
        cols_div = html.Div(
            ["colunas: ", html.Code(colunas)],
            className="admin-dataset-cols",
        )
    except Exception as e:  # noqa: BLE001
        meta = "—"
        cols_div = html.Div(f"Erro ao carregar: {e}", className="text-danger")
        preview = None

    titulo_linha = [html.I(className="bi bi-table me-2"), nome]
    if label_operacao:
        titulo_linha.append(
            html.Span(
                [" → ", html.Span(label_operacao, className="text-primary")],
                className="ms-1",
            )
        )

    header_cols = [
        dbc.Col(
            html.Div(
                [
                    html.H5(titulo_linha, className="mb-1"),
                    html.Div(meta, className="text-muted small"),
                    cols_div,
                ]
            ),
            md=True,
        ),
    ]
    if deletavel:
        header_cols.append(
            dbc.Col(
                dcc.ConfirmDialogProvider(
                    children=dbc.Button(
                        [html.I(className="bi bi-trash me-1"), "Excluir"],
                        color="danger",
                        outline=True,
                        size="sm",
                    ),
                    id={"type": "admin-delete-arquivo", "nome": nome},
                    message=f'Excluir o arquivo "{nome}"? Essa ação não pode ser desfeita.',
                ),
                md="auto",
                className="d-flex align-items-start",
            )
        )

    body = [
        dbc.Row(header_cols, align="start", className="g-2 mb-3"),
    ]
    if preview is not None:
        body.append(preview)
    return dbc.Card(dbc.CardBody(body), className="mb-3 admin-dataset-card")


def _secao_listar_mocks():
    source = MockDataSource()
    nomes = source.listar()
    cards = (
        [_card_dataset(n, source, label_operacao=_titulo_operacao(n)) for n in nomes]
        if nomes
        else [html.Div("Nenhum mock cadastrado.", className="text-muted fst-italic py-3")]
    )
    return html.Section(
        [
            html.H3(
                [html.I(className="bi bi-cpu me-2"), "Mocks (em memória)"],
                className="admin-secao-titulo",
            ),
            html.Div(cards),
        ],
        className="mb-5",
    )


def _secao_listar_arquivos():
    source = FileDataSource()
    nomes = source.listar()
    cards = (
        [_card_dataset(n, source, label_operacao=_titulo_operacao(n), deletavel=True) for n in nomes]
        if nomes
        else [
            html.Div(
                "Nenhum arquivo. Use o upload acima pra adicionar.",
                className="text-muted fst-italic py-3",
            )
        ]
    )
    return html.Section(
        [
            html.H3(
                [html.I(className="bi bi-folder2-open me-2"), "Arquivos locais (data/raw/)"],
                className="admin-secao-titulo",
            ),
            html.Div(cards),
        ],
        className="mb-5",
    )


def _lista_fontes(_token=0):
    return html.Div([_secao_listar_mocks(), _secao_listar_arquivos()])


# ============================================
# Layout
# ============================================

_EYEBROW = [
    html.I(className="bi bi-gear-fill me-2"),
    html.A("Admin", href="/", className="admin-eyebrow-link"),
    html.Span(" · ", className="admin-eyebrow-sep"),
    html.Span("Fontes de dados"),
]


def layout(**_kwargs):
    if not is_admin():
        return acesso_negado()

    return html.Div([
        voltar_home(),
        PageLayout(
        eyebrow=_EYEBROW,
        titulo="Fontes de Dados",
        subtitulo="Anexe arquivos, conecte APIs e bancos, e visualize datasets disponíveis",
        children=[
            dcc.Store(id="admin-refresh-token", data=0),
            # Tabs: cada formato de fonte tem seu próprio formulário, e só
            # o da aba ativa fica visível. Reduz scroll e foco visual.
            # `dbc.Tabs` monta o conteúdo de TODAS as abas no DOM (só esconde
            # via CSS), então os callbacks de cada seção continuam respondendo
            # mesmo quando a aba não está ativa — sem mexer no resto.
            dbc.Tabs(
                [
                    dbc.Tab(
                        _secao_upload(),
                        label="Arquivo (CSV / Excel)",
                        tab_id="aba-upload",
                    ),
                    dbc.Tab(
                        _secao_api(),
                        label="API",
                        tab_id="aba-api",
                    ),
                    dbc.Tab(
                        _secao_db(),
                        label="Banco de Dados",
                        tab_id="aba-db",
                    ),
                    dbc.Tab(
                        html.Div(
                            [
                                html.Div(id="admin-delete-feedback"),
                                html.Div(
                                    id="admin-fontes-lista",
                                    children=_lista_fontes(),
                                ),
                            ],
                            className="pt-3",
                        ),
                        label="Fontes cadastradas",
                        tab_id="aba-existentes",
                    ),
                ],
                id="admin-dados-tabs",
                active_tab="aba-upload",
                className="mb-4 admin-dados-tabs",
            ),
            PermissoesModal(),
        ],
        ),
    ])


# ============================================
# Callbacks
# ============================================

@callback(
    Output("admin-upload-feedback", "children"),
    Output("admin-refresh-token", "data"),
    Output("perm-trigger", "data", allow_duplicate=True),
    Input("admin-upload", "contents"),
    State("admin-upload", "filename"),
    State("upload-dashboard", "value"),
    State("admin-refresh-token", "data"),
    prevent_initial_call=True,
)
@exige_admin
def _upload(contents, filename, dashboard_id, token):
    if not contents or not filename:
        return no_update, no_update, no_update

    if not dashboard_id:
        return (
            dbc.Alert(
                "Selecione a operação destino antes de fazer upload.",
                color="warning",
                dismissable=True,
            ),
            no_update,
            no_update,
        )

    ext = Path(filename).suffix.lower()
    if ext not in EXTENSOES_OK:
        return (
            dbc.Alert(
                f"Extensão não suportada. Aceitas: {', '.join(EXTENSOES_OK)}",
                color="danger",
                dismissable=True,
            ),
            no_update,
            no_update,
        )

    try:
        _content_type, content_string = contents.split(",", 1)
        decoded = base64.b64decode(content_string)
    except (ValueError, base64.binascii.Error) as e:
        return (
            dbc.Alert(f"Erro ao decodificar o arquivo: {e}", color="danger", dismissable=True),
            no_update,
            no_update,
        )

    try:
        upload_validation.validar(decoded, ext)
    except upload_validation.ValidationError as e:
        logger.warning(
            "Upload rejeitado: operacao=%s arquivo=%r bytes=%d motivo=%s",
            dashboard_id, filename, len(decoded), e,
        )
        return (
            dbc.Alert(str(e), color="danger", dismissable=True),
            no_update,
            no_update,
        )

    # Defesa contra path traversal: dashboard_id vem do dropdown, mas o
    # request do Dash não é validado server-side antes do callback — um
    # cliente forjado poderia mandar "../foo". resolve()+relative_to()
    # garante que o destino final fica dentro de DATA_DIR.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if dashboard_id in _MULTI_ARQUIVO:
        # Acumula: data/raw/<id>/<nome-original>. Reusar o mesmo nome sobrescreve
        # só aquele arquivo; nomes diferentes somam. Só o basename (anti-traversal).
        pasta = (DATA_DIR / dashboard_id).resolve()
        pasta.mkdir(parents=True, exist_ok=True)
        destino = (pasta / Path(filename).name).resolve()
        base_permitida = pasta
    else:
        destino = (DATA_DIR / f"{dashboard_id}{ext}").resolve()
        base_permitida = DATA_DIR.resolve()
    try:
        destino.relative_to(base_permitida)
    except ValueError:
        return (
            dbc.Alert(
                f"Nome de arquivo/operação inválido: {filename!r}",
                color="danger",
                dismissable=True,
            ),
            no_update,
            no_update,
        )

    try:
        destino.write_bytes(decoded)
    except OSError as e:
        logger.error(
            "Falha ao salvar upload: destino=%s erro=%s",
            destino, e,
        )
        return (
            dbc.Alert(f"Erro ao salvar: {e}", color="danger", dismissable=True),
            no_update,
            no_update,
        )

    logger.info(
        "Upload OK: operacao=%s arquivo=%r bytes=%d destino=%s",
        dashboard_id, filename, len(decoded), destino.name,
    )
    return (
        dbc.Alert(
            [
                html.I(className="bi bi-check-circle-fill me-2"),
                f'Arquivo "{filename}" salvo como {destino.name} para a operação "{_titulo_operacao(dashboard_id)}".',
            ],
            color="success",
            dismissable=True,
        ),
        (token or 0) + 1,
        {"tipo": "arquivo", "fonte_id": dashboard_id, "operacao_id": dashboard_id},
    )


@callback(
    Output("admin-delete-feedback", "children"),
    Output("admin-refresh-token", "data", allow_duplicate=True),
    Input({"type": "admin-delete-arquivo", "nome": ALL}, "submit_n_clicks"),
    State("admin-refresh-token", "data"),
    prevent_initial_call=True,
)
@exige_admin
def _excluir_arquivo(_n_clicks_list, token):
    triggered = ctx.triggered_id
    if not triggered or not isinstance(triggered, dict):
        return no_update, no_update

    if not any(_n_clicks_list or []):
        return no_update, no_update

    nome = triggered.get("nome")
    if not nome:
        return no_update, no_update

    source = FileDataSource()
    alvo = None
    for ext in source.EXTENSOES:
        candidato = source.base_dir / f"{nome}{ext}"
        if candidato.exists():
            alvo = candidato
            break

    if alvo is None:
        return (
            dbc.Alert(f'Arquivo "{nome}" não encontrado.', color="warning", dismissable=True),
            no_update,
        )

    try:
        alvo.unlink()
    except OSError as e:
        return (
            dbc.Alert(f"Erro ao excluir: {e}", color="danger", dismissable=True),
            no_update,
        )

    return (
        dbc.Alert(
            [
                html.I(className="bi bi-check-circle-fill me-2"),
                f'Arquivo "{alvo.name}" excluído.',
            ],
            color="success",
            dismissable=True,
        ),
        (token or 0) + 1,
    )


@callback(
    Output("admin-fontes-lista", "children"),
    Input("admin-refresh-token", "data"),
    prevent_initial_call=True,
)
def _refresh_lista(token):
    return _lista_fontes(token)


@callback(
    Output("api-feedback", "children"),
    Output("api-lista", "children"),
    Output("api-nome", "value"),
    Output("api-url-externo", "value"),
    Output("api-dashboard", "value"),
    Output("api-url", "value"),
    Output("api-headers", "value"),
    Output("api-chave-unica", "value"),
    Output("api-tabela", "value"),
    Output("api-backfill", "value"),
    Output("perm-trigger", "data", allow_duplicate=True),
    Input("api-salvar-btn", "n_clicks"),
    State("api-nome", "value"),
    State("api-url-externo", "value"),
    State("api-dashboard", "value"),
    State("api-url", "value"),
    State("api-headers", "value"),
    State("api-chave-unica", "value"),
    State("api-tabela", "value"),
    State("api-backfill", "value"),
    prevent_initial_call=True,
)
@exige_admin
def _salvar_api(
    _n_clicks, nome, url_externo, dashboard_id, url, headers,
    chave_unica, tabela_destino, dias_backfill,
):
    nome = (nome or "").strip()
    url_externo = (url_externo or "").strip()
    url = (url or "").strip()
    headers = (headers or "").strip()
    chave_unica = (chave_unica or "guid").strip()
    tabela_destino = (tabela_destino or "").strip() or f"api_{nome}"
    try:
        dias_backfill = int(dias_backfill) if dias_backfill else 30
    except (TypeError, ValueError):
        dias_backfill = 30

    # 11 outputs: 1 (feedback) + 9 inputs do form + perm-trigger
    no_updates_resto = (no_update,) * 10

    if not nome or not url or not dashboard_id:
        return (
            dbc.Alert(
                "Preencha nome, operação destino e URL.",
                color="warning",
                dismissable=True,
            ),
            *no_updates_resto,
        )

    if headers:
        try:
            json.loads(headers)
        except json.JSONDecodeError as e:
            return (
                dbc.Alert(
                    f"Headers não são JSON válido: {e}",
                    color="danger",
                    dismissable=True,
                ),
                *no_updates_resto,
            )

    api_config.adicionar(
        nome=nome,
        dashboard_id=dashboard_id,
        url_template=url,
        chave_unica=chave_unica,
        tabela_destino=tabela_destino,
        dias_backfill=dias_backfill,
        headers=headers,
        url_externo=url_externo,
    )

    # Gera db_config espelhada — assim o DatabaseDataSource já consegue
    # servir os dados pro dashboard assim que o scheduler ingerir. Nome
    # prefixado com "api_" para não colidir com db_configs criadas à mão.
    db_config.adicionar(
        nome=f"api_{nome}",
        dashboard_id=dashboard_id,
        tipo="sqlite",
        url_externo=url_externo,
        database="data/raw/api_data.db",
        query=f'SELECT * FROM "{tabela_destino}"',
    )

    feedback = dbc.Alert(
        [
            html.I(className="bi bi-check-circle-fill me-2"),
            f'Configuração "{nome}" salva para a operação '
            f'"{_titulo_operacao(dashboard_id)}". '
            f"O scheduler vai ingerir nos próximos minutos "
            f"(backfill de {dias_backfill} dias no 1º run).",
        ],
        color="success",
        dismissable=True,
    )
    return (
        feedback,
        _render_lista_apis(),
        "", "", None, "", "", "guid", "", 30,
        {"tipo": "api", "fonte_id": nome, "operacao_id": dashboard_id},
    )


@callback(
    Output("db-row-conexao", "style"),
    Output("db-row-credenciais", "style"),
    Output("db-porta", "placeholder"),
    Output("db-database", "placeholder"),
    Output("db-database-help", "children"),
    Input("db-tipo", "value"),
)
def _toggle_campos_db(tipo):
    # SQLite: esconde host/porta/usuario/senha. O campo "Database" continua
    # visível e é reusado como caminho do arquivo .db.
    if tipo == "sqlite":
        hide = {"display": "none"}
        return (
            hide,
            hide,
            "",
            "C:\\dados\\local.db",
            "Caminho absoluto do arquivo .db no servidor.",
        )

    porta_padrao = db_config.PORTAS_PADRAO.get(tipo)
    placeholder_porta = str(porta_padrao) if porta_padrao else ""
    return (
        {},
        {},
        placeholder_porta,
        "ex: vendas_prod",
        "Nome da database no servidor.",
    )


@callback(
    Output("db-feedback", "children", allow_duplicate=True),
    Output("db-lista", "children", allow_duplicate=True),
    Output("db-nome", "value", allow_duplicate=True),
    Output("db-url-externo", "value", allow_duplicate=True),
    Output("db-dashboard", "value", allow_duplicate=True),
    Output("db-host", "value", allow_duplicate=True),
    Output("db-porta", "value", allow_duplicate=True),
    Output("db-usuario", "value", allow_duplicate=True),
    Output("db-senha", "value", allow_duplicate=True),
    Output("db-database", "value", allow_duplicate=True),
    Output("db-query", "value", allow_duplicate=True),
    Output("perm-trigger", "data", allow_duplicate=True),
    Input("db-salvar-btn", "n_clicks"),
    State("db-nome", "value"),
    State("db-url-externo", "value"),
    State("db-dashboard", "value"),
    State("db-tipo", "value"),
    State("db-host", "value"),
    State("db-porta", "value"),
    State("db-usuario", "value"),
    State("db-senha", "value"),
    State("db-database", "value"),
    State("db-query", "value"),
    prevent_initial_call=True,
)
@exige_admin
def _salvar_db(_n_clicks, nome, url_externo, dashboard_id, tipo, host, porta, usuario, senha, database, query):
    nome = (nome or "").strip()
    url_externo = (url_externo or "").strip()
    tipo = (tipo or "").strip()
    host = (host or "").strip()
    porta = str(porta) if porta not in (None, "") else ""
    usuario = (usuario or "").strip()
    senha = senha or ""
    # Strip aspas duplas/simples — comum em copy-paste do Windows Explorer.
    database = (database or "").strip().strip('"').strip("'").strip()
    query = (query or "").strip()

    # Resets (nome, url-externo, dashboard, host, porta, usuario, senha,
    # database, query) + perm-trigger nos returns de falha.
    nada = (no_update,) * 10

    if not nome or not dashboard_id or not tipo:
        return (
            dbc.Alert(
                "Preencha nome, operação destino e tipo de banco.",
                color="warning",
                dismissable=True,
            ),
            no_update,
            *nada,
        )

    if tipo == "sqlite":
        if not database:
            return (
                dbc.Alert(
                    "Para SQLite, informe o caminho do arquivo .db no campo Database.",
                    color="warning",
                    dismissable=True,
                ),
                no_update,
                *nada,
            )
        # Limpa campos não usados em SQLite
        host = ""
        porta = ""
        usuario = ""
        senha = ""
    else:
        if not host or not database:
            return (
                dbc.Alert(
                    "Para esse tipo de banco, host e database são obrigatórios.",
                    color="warning",
                    dismissable=True,
                ),
                no_update,
                *nada,
            )

    db_config.adicionar(
        nome=nome,
        dashboard_id=dashboard_id,
        tipo=tipo,
        url_externo=url_externo,
        host=host,
        porta=porta,
        usuario=usuario,
        senha=senha,
        database=database,
        query=query,
    )
    # Sem isto, db_source.DatabaseDataSource continuaria servindo a versão
    # antiga da config (query/host/senha) até o TTL de 3h expirar — admin
    # editou e nada mudou na tela, comportamento confuso.
    cache.invalidar(prefixo="db")
    feedback = dbc.Alert(
        [
            html.I(className="bi bi-check-circle-fill me-2"),
            f'Configuração "{nome}" ({TIPO_LABEL.get(tipo, tipo)}) salva para a operação '
            f'"{_titulo_operacao(dashboard_id)}".',
        ],
        color="success",
        dismissable=True,
    )
    return (
        feedback,
        _render_lista_dbs(),
        "", "", None, "", "", "", "", "", "",
        {"tipo": "db", "fonte_id": nome, "operacao_id": dashboard_id},
    )


@callback(
    Output("db-lista", "children", allow_duplicate=True),
    Output("db-feedback", "children", allow_duplicate=True),
    Input({"type": "db-excluir", "nome": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
@exige_admin
def _excluir_db(n_clicks_list):
    # Só age se algum botão realmente foi clicado (não no render inicial).
    if not any(n for n in n_clicks_list if n):
        return no_update, no_update

    trigger = ctx.triggered_id
    if not trigger or not isinstance(trigger, dict):
        return no_update, no_update

    nome = trigger.get("nome")
    if not nome:
        return no_update, no_update

    db_config.remover(nome)
    cache.invalidar(prefixo="db")

    feedback = dbc.Alert(
        [
            html.I(className="bi bi-trash3 me-2"),
            f'Conexão "{nome}" excluída.',
        ],
        color="info",
        dismissable=True,
    )
    return _render_lista_dbs(), feedback


@callback(
    Output("db-nome", "value", allow_duplicate=True),
    Output("db-url-externo", "value", allow_duplicate=True),
    Output("db-dashboard", "value", allow_duplicate=True),
    Output("db-tipo", "value", allow_duplicate=True),
    Output("db-host", "value", allow_duplicate=True),
    Output("db-porta", "value", allow_duplicate=True),
    Output("db-usuario", "value", allow_duplicate=True),
    Output("db-senha", "value", allow_duplicate=True),
    Output("db-database", "value", allow_duplicate=True),
    Output("db-query", "value", allow_duplicate=True),
    Output("db-feedback", "children", allow_duplicate=True),
    Output("perm-trigger", "data", allow_duplicate=True),
    Input({"type": "db-editar", "nome": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
@exige_admin
def _editar_db(n_clicks_list):
    if not any(n for n in n_clicks_list if n):
        return (no_update,) * 12

    trigger = ctx.triggered_id
    if not trigger or not isinstance(trigger, dict):
        return (no_update,) * 12

    nome = trigger.get("nome")
    if not nome:
        return (no_update,) * 12

    cfg = next((c for c in db_config.carregar() if c["nome"] == nome), None)
    if not cfg:
        return (no_update,) * 12

    feedback = dbc.Alert(
        [
            html.I(className="bi bi-pencil-square me-2"),
            f'Editando "{nome}". Faça as alterações no formulário e clique em '
            '"Salvar" — como o nome lógico é único, o registro existente '
            "será sobrescrito.",
        ],
        color="primary",
        dismissable=True,
    )

    return (
        cfg.get("nome", ""),
        cfg.get("url_externo", ""),
        cfg.get("dashboard_id", ""),
        cfg.get("tipo", "postgres"),
        cfg.get("host", ""),
        cfg.get("porta", ""),
        cfg.get("usuario", ""),
        cfg.get("senha", ""),
        cfg.get("database", ""),
        cfg.get("query", ""),
        feedback,
        {"tipo": "db", "fonte_id": nome, "operacao_id": cfg.get("dashboard_id", "")},
    )
