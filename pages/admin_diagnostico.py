"""Página /admin/diagnostico — visão única do estado do sistema.

Hoje a saúde da leitura (data/saude.py) e a saúde da ingestão
(data/ingestao_saude.py) vivem em telas diferentes: card da Home pra
operação, aba API em /admin/dados pra ingestão. Pra responder "tá tudo
bem?" o admin tinha que pular entre lugares.

Esta página consolida:
  - Resumo executivo no topo (alarmes ativos)
  - Saúde por operação: bolinha + última leitura + erro de fonte
  - Saúde por API ingerida: bolinha + última execução + qtd inserida
  - Estado do cache: total de entradas + contagem por prefixo + botão limpar

Refresh manual: botão "Atualizar" no canto superior direito recarrega a
página (eyebrow tem horário do último snapshot pra dar referência).

A scanner do Dash precisa que o texto "register_page" apareça no arquivo
pra importar — ver memory dash-scanner-register-page.
"""

import logging
from datetime import datetime

import dash
from dash import Input, Output, callback, html, no_update
import dash_bootstrap_components as dbc

from components.page_layout import PageLayout
from components.admin_helpers import acesso_negado, voltar_home
from data import (
    api_config,
    cache,
    ingest_api,
    ingestao_historico,
    ingestao_saude,
    saude,
)
from data.dashboards import DASHBOARDS
from data.schema import DashboardStatus
from auth import is_admin

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/admin/diagnostico", name="Diagnóstico")


_EYEBROW = [
    html.I(className="bi bi-gear-fill me-2"),
    html.A("Admin", href="/", className="admin-eyebrow-link"),
    html.Span(" · ", className="admin-eyebrow-sep"),
    html.Span("Diagnóstico"),
]


# Mesmas cores semânticas dos outros lugares (data.saude, dashboard_card,
# admin_dados._INGESTAO_CORES). Centralizar aqui seria refactor maior;
# por enquanto duplicação aceitável (constantes pequenas).
_STATUS_COR = {
    "ok": "#16A34A",
    "atrasado": "#D97706",
    "erro": "#DC2626",
    "sem_dado": "var(--color-text-muted)",
}


# ============================================
# Resumo executivo (topo)
# ============================================

def _resumo_executivo():
    ativos = [d for d in DASHBOARDS if d.status == DashboardStatus.ATIVO]
    op_ids = [d.id for d in ativos]
    sg_op = saude.estado_global(op_ids)

    configs_api = api_config.carregar()
    ing_ids = [c["nome"] for c in configs_api]
    sg_ing = ingestao_saude.estado_global(ing_ids)

    alarmes = sg_op["erro"] + sg_op["atrasado"] + sg_ing["erro"] + sg_ing["atrasado"]
    if alarmes == 0:
        cor_borda = "#16A34A"
        titulo = "Tudo verde"
        sub = (
            f"{sg_op['ok']}/{sg_op['total']} operações lendo OK · "
            f"{sg_ing['ok']}/{sg_ing['total']} ingestões OK"
        )
        icone = "bi-check-circle-fill"
    elif sg_op["erro"] + sg_ing["erro"] > 0:
        cor_borda = "#DC2626"
        titulo = f"{sg_op['erro'] + sg_ing['erro']} fonte(s) com erro"
        partes = []
        if sg_op["erro"]:
            partes.append(f"{sg_op['erro']} operação(ões)")
        if sg_ing["erro"]:
            partes.append(f"{sg_ing['erro']} ingestão(ões)")
        sub = "Veja abaixo: " + " · ".join(partes)
        icone = "bi-exclamation-octagon-fill"
    else:
        cor_borda = "#D97706"
        titulo = f"{sg_op['atrasado'] + sg_ing['atrasado']} fonte(s) atrasada(s)"
        sub = "Últimas leituras OK ficaram velhas — verifique se ainda há fluxo"
        icone = "bi-clock-history"

    return html.Div(
        [
            html.Div(
                [
                    html.I(className=f"bi {icone} me-3 diag-resumo-icone"),
                    html.Div(
                        [
                            html.Div(titulo, className="diag-resumo-titulo"),
                            html.Div(sub, className="diag-resumo-sub"),
                        ],
                        className="flex-grow-1",
                    ),
                    html.Div(
                        [
                            html.Div("Snapshot", className="diag-resumo-rotulo"),
                            html.Div(
                                datetime.now().strftime("%H:%M:%S"),
                                className="diag-resumo-hora",
                            ),
                        ],
                        className="text-end",
                    ),
                ],
                className="d-flex align-items-center",
            ),
        ],
        className="diag-resumo",
        style={"borderLeftColor": cor_borda},
    )


# ============================================
# Saúde por operação (leitura)
# ============================================

def _linha_operacao(d):
    est = saude.estado(d.id)
    cor = _STATUS_COR[est["status"]]
    pulse = " saude-pulse" if est["status"] in ("erro", "atrasado") else ""

    if est["ultima_ok"]:
        sub = f"Última leitura {saude.humanizar_tempo(est['ultima_ok'])}"
    elif est["mensagem"]:
        sub = est["mensagem"]
    else:
        sub = "Ainda não tentou ler nesta sessão"

    badge = None
    if est["status"] == "erro" and est["mensagem"]:
        badge = html.Div(
            [html.I(className="bi bi-exclamation-triangle me-1"), est["mensagem"]],
            className="diag-linha-erro",
        )

    return html.Div(
        [
            html.Div(
                [
                    html.Span(
                        html.I(className="bi bi-circle-fill"),
                        style={"color": cor, "fontSize": "0.7rem"},
                        className=f"me-2 align-middle{pulse}",
                    ),
                    html.Span(d.titulo, className="diag-linha-nome"),
                    html.Span(f"({d.id})", className="diag-linha-id ms-2"),
                    dbc.Button(
                        [html.I(className="bi bi-pencil me-1"), "Editar fonte"],
                        href="/admin/dados",
                        color="link",
                        size="sm",
                        className="ms-auto diag-linha-ir",
                    ),
                ],
                className="d-flex align-items-center",
            ),
            html.Div(sub, className="diag-linha-sub"),
            badge,
        ],
        className="diag-linha",
    )


def _secao_operacoes():
    ativos = [d for d in DASHBOARDS if d.status != DashboardStatus.INATIVO]
    if not ativos:
        return None
    return html.Div(
        [
            html.H3(
                [html.I(className="bi bi-broadcast-pin me-2"), "Saúde da leitura por operação"],
                className="admin-secao-titulo",
            ),
            html.P(
                "Estado da última leitura de cada operação ativa. Reflete "
                "o que apareceu na Home/dashboard mais recentemente.",
                className="text-muted small mb-3",
            ),
            html.Div([_linha_operacao(d) for d in ativos], className="diag-lista"),
        ],
        className="mb-5",
    )


# ============================================
# Saúde por API de ingestão
# ============================================

def _linha_api(cfg):
    nome = cfg["nome"]
    est = ingestao_saude.estado(nome)
    cor = _STATUS_COR[est["status"]]
    pulse = " saude-pulse" if est["status"] in ("erro", "atrasado") else ""

    if est["ultima_ok"]:
        sub_partes = [f"Última execução {saude.humanizar_tempo(est['ultima_ok'])}"]
        if est["status"] == "ok" and est["inseridos"]:
            sub_partes.append(
                f"{est['inseridos']:,}".replace(",", ".") + " inseridos"
            )
        sub = " · ".join(sub_partes)
    elif est["mensagem"]:
        sub = est["mensagem"]
    else:
        sub = "Ainda não rodou neste boot"

    res = ingestao_historico.resumo_recente(nome, ciclos=20)
    historico_txt = (
        f"Últimos {res['total']} ciclos: {res['ok']} OK"
        + (f" · {res['erro']} erro" if res["erro"] else "")
    )

    badge = None
    if est["status"] == "erro" and est["mensagem"]:
        badge = html.Div(
            [html.I(className="bi bi-exclamation-triangle me-1"), est["mensagem"]],
            className="diag-linha-erro",
        )

    return html.Div(
        [
            html.Div(
                [
                    html.Span(
                        html.I(className="bi bi-circle-fill"),
                        style={"color": cor, "fontSize": "0.7rem"},
                        className=f"me-2 align-middle{pulse}",
                    ),
                    html.Span(nome, className="diag-linha-nome"),
                    html.Span(
                        f"→ {cfg.get('tabela_destino', 'api_' + nome)}",
                        className="diag-linha-id ms-2",
                    ),
                ],
                className="d-flex align-items-center",
            ),
            html.Div(sub, className="diag-linha-sub"),
            html.Div(historico_txt, className="diag-linha-historico"),
            badge,
        ],
        className="diag-linha",
    )


def _secao_ingestao():
    configs = api_config.carregar()
    if not configs:
        return None
    proxima = ingestao_saude.proxima_execucao()
    if proxima:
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
                [html.I(className="bi bi-cloud-download me-2"), "Saúde da ingestão de APIs"],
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
            html.Div([_linha_api(c) for c in configs], className="diag-lista"),
        ],
        className="mb-5",
    )


# ============================================
# Cache
# ============================================

def _secao_cache():
    stats = cache.estatisticas()
    if stats["total"] == 0:
        sub = "Cache vazio — nenhuma consulta recente."
    else:
        partes = []
        for prefixo, qtd in sorted(stats["por_prefixo"].items(), key=lambda x: -x[1]):
            partes.append(f"{qtd} {prefixo}")
        sub = " · ".join(partes)

    return html.Div(
        [
            html.H3(
                [html.I(className="bi bi-database-fill-gear me-2"), "Cache em memória"],
                className="admin-secao-titulo",
            ),
            html.P(
                "Entradas vivas no cache do servidor. TTL típico: 3h pras "
                "leituras de fonte (banco/arquivo), 30s pra agregados da Home, "
                "3h pro parse de datas. Clear força recarga na próxima leitura.",
                className="text-muted small mb-3",
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.Div("Total de entradas", className="diag-cache-rotulo"),
                            html.Div(str(stats["total"]), className="diag-cache-num"),
                        ],
                        className="diag-cache-bloco",
                    ),
                    html.Div(sub, className="diag-cache-detalhe"),
                    dbc.Button(
                        [html.I(className="bi bi-trash me-1"), "Limpar cache"],
                        id="diag-clear-cache",
                        color="outline-secondary",
                        size="sm",
                        className="ms-auto",
                    ),
                ],
                className="d-flex align-items-center diag-cache-card",
            ),
            html.Div(id="diag-clear-feedback", className="mt-2"),
        ],
        className="mb-5",
    )


# ============================================
# Layout + callback de refresh
# ============================================

def layout(**_kwargs):
    if not is_admin():
        return acesso_negado()
    return html.Div(
        [
            voltar_home(),
            PageLayout(
                eyebrow=_EYEBROW,
                titulo="Diagnóstico",
                subtitulo="Saúde das fontes, ingestão de APIs e cache — tudo em uma tela",
                children=[
                    _resumo_executivo(),
                    _secao_operacoes(),
                    _secao_ingestao(),
                    _secao_cache(),
                ],
            ),
        ]
    )


@callback(
    Output("diag-clear-feedback", "children"),
    Input("diag-clear-cache", "n_clicks"),
    prevent_initial_call=True,
)
def _limpar_cache(_n_clicks):
    cache.invalidar()
    return dbc.Alert(
        [
            html.I(className="bi bi-check2 me-2"),
            "Cache esvaziado. Próxima leitura de cada fonte vai bater na origem.",
        ],
        color="success",
        className="py-2 mb-0",
        dismissable=True,
    )
