import re

from dash import html
import dash_bootstrap_components as dbc

from data import saude
from data.page_data import eh_ao_vivo
from data.schema import Dashboard, DashboardStatus


# No card da Home (visão rápida), valores muito largos estouram a coluna. Data +
# hora ("26/05/2026 16:30") vira só a data — a hora fica na página da operação.
_DATA_HORA = re.compile(r"^(\d{2}/\d{2}/\d{4})\s+\d{1,2}:\d{2}(:\d{2})?$")


def _valor_card(valor) -> str:
    s = str(valor)
    m = _DATA_HORA.match(s.strip())
    return m.group(1) if m else s


STATUS_META: dict[DashboardStatus, tuple[str, str, str]] = {
    DashboardStatus.ATIVO: ("Ativo", "success", "bi-circle-fill"),
    DashboardStatus.INATIVO: ("Inativo", "secondary", "bi-dash-circle-fill"),
    DashboardStatus.MANUTENCAO: ("Manutenção", "warning", "bi-tools"),
}


# Cores semânticas pra bolinha de saúde — distintas do status configurado
# (ATIVO/MANUTENÇÃO/INATIVO em STATUS_META), que diz "como a operação foi
# cadastrada"; a bolinha diz "a fonte respondeu na última leitura?".
_SAUDE_META = {
    "ok":       ("#16A34A", "Fonte OK"),
    "atrasado": ("#D97706", "Sem dado novo nas últimas 24h"),
    "erro":     ("#DC2626", "Erro na última leitura"),
    # var(--color-text-muted) flipa em dark mode — cinza fixo (#6C757D)
    # ficava ilegível no fundo escuro do card.
    "sem_dado": ("var(--color-text-muted)", "Sem dado ainda"),
}


def _bolinha_saude(op_id: str):
    # Operação de fonte ao vivo (ex.: GS Acionamento): não tem fonte local
    # de ingestão pra monitorar — os dados vêm na hora pela API. Em vez da
    # bolinha de saúde (que ficaria "sem dado" cinza ou era marcada "erro"),
    # mostra um indicador "ao vivo" neutro/positivo.
    if eh_ao_vivo(op_id):
        return html.Span(
            html.I(className="bi bi-broadcast"),
            title="Dados ao vivo — buscados direto da API da operação",
            style={"color": "#16A34A", "fontSize": "0.8rem", "lineHeight": "1"},
            className="dashboard-card-saude me-2",
        )

    estado = saude.estado(op_id)
    cor, texto = _SAUDE_META[estado["status"]]
    titulo = texto
    if estado["ultima_ok"]:
        titulo = f"{texto} · última leitura {saude.humanizar_tempo(estado['ultima_ok'])}"
    if estado["mensagem"] and estado["status"] == "erro":
        titulo = f"{texto}: {estado['mensagem']}"
    classes = "dashboard-card-saude me-2"
    if estado["status"] in ("erro", "atrasado"):
        classes += " saude-pulse"
    return html.Span(
        html.I(className="bi bi-circle-fill"),
        title=titulo,
        style={"color": cor, "fontSize": "0.75rem", "lineHeight": "1"},
        className=classes,
    )


def DashboardCard(d: Dashboard):
    label_status, color_status, icone_status = STATUS_META[d.status]

    badge_status = dbc.Badge(
        [
            html.I(className=f"bi {icone_status} me-1"),
            label_status,
        ],
        color=color_status,
        pill=True,
        className="dashboard-card-status",
    )

    bolinha = _bolinha_saude(d.id)
    if d.logo:
        titulo_bloco = html.Div(
            [
                bolinha,
                html.Img(src=d.logo, className="dashboard-card-logo"),
                html.Span(d.titulo, className="dashboard-card-titulo"),
            ],
            className="dashboard-card-titulo-wrapper",
        )
    else:
        titulo_bloco = html.Div(
            [bolinha, html.Span(d.titulo, className="dashboard-card-titulo")],
            className="dashboard-card-titulo-wrapper",
        )

    header = dbc.Row(
        [
            dbc.Col(titulo_bloco, md=True),
            dbc.Col(badge_status, md="auto"),
        ],
        align="center",
        className="g-2",
    )

    # O mini-card é um flex row (cada KPI flex:1, valor nowrap) — acima de 4
    # KPIs eles se espremem e estouram o card. A página da operação mostra
    # todos; aqui no resumo da Home cabe um teto de 4 (os primeiros, que são
    # os mais headline na ordem configurada em metricas).
    kpis_mini = html.Div(
        [
            html.Div(
                [
                    html.Div(kpi.label, className="dashboard-card-kpi-label"),
                    html.Div(_valor_card(kpi.valor), className="dashboard-card-kpi-valor"),
                ],
                className="dashboard-card-kpi",
            )
            for kpi in d.kpis[:4]
        ],
        className="dashboard-card-kpis",
    ) if d.kpis else None

    body = [
        header,
        html.P(d.descricao, className="dashboard-card-descricao"),
    ]
    if kpis_mini is not None:
        body.append(kpis_mini)
    body.append(
        dbc.Button(
            [html.I(className="bi bi-arrow-right me-1"), "Acessar"],
            href=d.url,
            color="primary",
            # Sem mt-3: o espaçamento/alinhamento na base vem do CSS
            # (.dashboard-card-botao { margin-top: auto }) pra os botões
            # ficarem alinhados entre cards de alturas diferentes.
            className="dashboard-card-botao",
        )
    )

    card_style = {"--dashboard-card-cor": d.cor} if d.cor else {}
    card_classes = "dashboard-card h-100"
    if d.cor:
        card_classes += " dashboard-card-colorido"

    return dbc.Card(
        dbc.CardBody(body),
        className=card_classes,
        style=card_style,
    )
