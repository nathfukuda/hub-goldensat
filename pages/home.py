import unicodedata
from dataclasses import replace as dc_replace

import dash
from dash import Input, Output, callback, dcc, html
import dash_bootstrap_components as dbc
from flask import session

from components.page_layout import PageLayout
from components.dashboard_card import DashboardCard
from components.kpis_globais import KPISGlobaisRow, _agregar_metricas_genericas
from data import atualizacao, operacoes_custom, page_data, saude
from data.kpis import compute_kpis, dashboards_com_kpis
from data.schema import DashboardStatus
from pages.base_operacao import _redirect_para
from auth import usuario_autenticado


def _um_por_grupo(dashboards):
    """Colapsa operações agrupadas a UM card (a principal do grupo). Operações
    sem `grupo` passam direto. Preserva a ordem; os painéis-filhos do grupo
    são alcançados pela barra de navegação dentro da operação, não como cards
    soltos na Home."""
    by_id = {d.id: d for d in dashboards}
    vistos = set()
    out = []
    for d in dashboards:
        grupo = (getattr(d, "grupo", None) or "").strip()
        if not grupo:
            out.append(d)
            continue
        if grupo in vistos:
            continue
        vistos.add(grupo)
        pid = operacoes_custom.id_principal_do_grupo(grupo)
        # Usa o objeto principal da própria lista (preserva os KPIs já
        # computados); se a principal não está na lista (ex.: inativa), cai
        # no item atual.
        out.append(by_id.get(pid, d))
    return out

dash.register_page(__name__, path="/", name="Home")


def _normalizar(texto: str) -> str:
    """Lowercase + remove acentos (busca pt-BR-friendly)."""
    nfd = unicodedata.normalize("NFD", texto)
    return "".join(c for c in nfd if unicodedata.category(c) != "Mn").lower()


def _stat(numero: str, rotulo: str):
    """Bloco de estatística do banner: número grande em cima, rótulo
    pequeno embaixo. Vira uma faixa de KPIs no hero em vez de prosa inline
    — lê melhor e dá presença aos números."""
    return html.Div(
        [
            html.Span(numero, className="home-banner-stat-num"),
            html.Span(rotulo, className="home-banner-stat-rot"),
        ],
        className="home-banner-stat",
    )


def _fatos_home():
    """Faixa de stats do banner: o que está acontecendo AGORA no sistema
    (operações ativas, registros, última carga). Substitui o texto
    institucional que não passava nenhuma informação."""
    ops, registros, _datasets = _agregar_metricas_genericas()
    stats = []
    if ops == 0:
        stats.append(_stat("0", "operações ativas"))
    else:
        plural = "ões" if ops > 1 else "ão"
        plural_s = "s" if ops > 1 else ""
        stats.append(_stat(str(ops), f"operaç{plural} ativa{plural_s}"))
    if registros:
        stats.append(_stat(f"{registros:,}".replace(",", "."), "registros"))
    ts = atualizacao.ultima()
    if ts is not None:
        stats.append(_stat(saude.humanizar_tempo(ts), "última carga"))
    return stats


def _saudacao() -> str:
    """Eyebrow do banner — personaliza com o nome do usuário logado quando
    possível ("Olá, ana"), cai pra "Bem-vindo" se a sessão não tem nome.
    Capitaliza pra ficar natural mesmo quando o usuário foi cadastrado
    em caixa baixa."""
    nome = (session.get("usuario") or "").strip()
    if nome:
        return f"Olá, {nome.split('@')[0].split('.')[0].capitalize()}"
    return "Bem-vindo"


def _skeleton_stats():
    """Placeholder shimmer pros stats enquanto a primeira leitura roda em
    paralelo (3 fontes). Dá a sensação de "tá vindo" em vez de buraco."""
    return [
        html.Div(
            [
                html.Span(className="home-banner-skeleton home-banner-skeleton-num"),
                html.Span(className="home-banner-skeleton home-banner-skeleton-rot"),
            ],
            className="home-banner-stat",
        )
        for _ in range(3)
    ]


def _welcome_banner():
    # Banner = único cabeçalho da Home (PageLayout entra sem título pra não
    # duplicar). Layout horizontal: à esquerda saudação + título + subtítulo;
    # à direita a faixa de stats. Em telas estreitas as colunas empilham.
    return html.Div(
        html.Div(
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Div(
                                [
                                    html.I(className="bi bi-stars me-2"),
                                    _saudacao(),
                                ],
                                className="home-banner-eyebrow",
                            ),
                            html.H1(
                                "Hub de Inteligência Operacional",
                                className="home-banner-titulo",
                            ),
                            html.P(
                                "Central de dashboards e indicadores operacionais",
                                className="home-banner-subtitulo",
                            ),
                        ],
                        md=True,
                    ),
                    # Stats populados em callback (_carregar_fatos) — layout
                    # volta rápido e os skeletons aparecem na hora. Sem isto o
                    # user esperava 1-2s vendo navbar + buraco.
                    dbc.Col(
                        html.Div(
                            _skeleton_stats(),
                            id="home-banner-fatos",
                            className="home-banner-stats",
                        ),
                        md="auto",
                        className="home-banner-stats-col",
                    ),
                ],
                align="center",
                className="g-4",
            ),
            className="home-banner-inner",
        ),
        className="home-banner",
    )


def _section_header(icone: str, titulo: str, badge_texto: str | None = None, link_url: str | None = None, link_label: str | None = None):
    titulo_blocos = [
        html.I(className=f"bi {icone} me-2 section-titulo-icone"),
        html.Span(titulo, className="section-titulo-texto"),
    ]
    if badge_texto:
        titulo_blocos.append(
            dbc.Badge(
                badge_texto,
                pill=True,
                className="ms-2 section-titulo-badge",
            )
        )

    cols = [dbc.Col(html.Div(titulo_blocos, className="section-titulo-wrapper"), md=True)]
    if link_url and link_label:
        cols.append(
            dbc.Col(
                dbc.Button(
                    [link_label, html.I(className="bi bi-arrow-right ms-1")],
                    href=link_url,
                    color="link",
                    size="sm",
                    className="section-titulo-link",
                ),
                md="auto",
            )
        )

    return dbc.Row(cols, align="center", className="section-header mb-3")


def _search_input():
    return dbc.InputGroup(
        [
            dbc.InputGroupText(html.I(className="bi bi-search")),
            dbc.Input(
                id="home-search",
                placeholder="Buscar por nome ou descrição...",
                type="search",
                debounce=False,
            ),
        ],
        # Reusa o CSS antigo de /catalogo (mantido em assets/style.css).
        className="catalogo-search",
    )


def _operacoes_section():
    # Operações inativas saem da Home (melhor visualização). Continuam
    # em /admin/operacoes (lista todas) para reativar quando preciso.
    # "Manutenção" permanece visível — é estado distinto de inativar.
    return html.Div(
        [
            _section_header("bi-broadcast-pin", "Operações Monitoradas"),
            dbc.Row(
                dbc.Col(_search_input(), lg=6, md=12),
                className="g-3 mb-4",
                align="center",
            ),
            # _filtrar_operacoes carrega dashboards_com_kpis() (lê N fontes).
            # Loading wrapper dá feedback durante a 1ª computação.
            dcc.Loading(
                html.Div(id="home-grid"),
                type="circle",
                color="var(--color-primary)",
                delay_show=150,
                parent_className="home-loading",
            ),
        ]
    )


@callback(
    Output("home-banner-fatos", "children"),
    Input("home-search", "value"),
)
def _carregar_fatos(_termo):
    # Fires on mount (value=None) e a cada busca. Como _fatos_home() é
    # cacheado por 30s em _agregar_metricas_genericas, repete não custa.
    return _fatos_home()


@callback(
    Output("home-kpis-globais", "children"),
    Input("home-search", "value"),
)
def _carregar_kpis_globais(_termo):
    # Mesmo padrão: monta KPIs ao primeiro tick do callback ciclo de vida
    # (busca vazia inicial). Spinner roda no wrapper dcc.Loading enquanto.
    return KPISGlobaisRow()


@callback(
    Output("home-grid", "children"),
    Input("home-search", "value"),
)
def _filtrar_operacoes(termo: str | None):
    termo_norm = _normalizar((termo or "").strip())

    filtrados = [
        d for d in dashboards_com_kpis()
        if d.status != DashboardStatus.INATIVO
    ]
    # Um card por grupo: os painéis-irmãos (ex.: Waker · Motoristas) ficam
    # acessíveis pela barra de navegação dentro da operação, não como cards.
    filtrados = _um_por_grupo(filtrados)

    if termo_norm:
        filtrados = [
            d for d in filtrados
            if termo_norm in _normalizar(d.titulo)
            or termo_norm in _normalizar(d.descricao)
        ]

    if not filtrados:
        msg = (
            "Não achei nada com esse termo. Tente outro."
            if termo_norm
            else "Nenhuma operação ativa por enquanto."
        )
        return html.Div(
            [html.I(className="bi bi-inbox me-2"), msg],
            className="catalogo-vazio",
        )

    return dbc.Row(
        [dbc.Col(DashboardCard(d), lg=4, md=6, xs=12) for d in filtrados],
        className="g-3",
    )


def _visao_geral_section():
    return html.Div(
        [
            _section_header("bi-speedometer2", "Visão Geral"),
            # Wrapper async: KPIs globais leem 3 fontes em paralelo
            # (_agregar_metricas_genericas). dcc.Loading mostra spinner
            # enquanto a callback _carregar_kpis_globais roda. delay_show
            # evita flash em refresh com cache quente.
            dcc.Loading(
                html.Div(id="home-kpis-globais"),
                type="circle",
                color="var(--color-primary)",
                delay_show=150,
                parent_className="home-loading",
            ),
        ]
    )


def _layout_cliente(op_ids: list[str]):
    """Home reduzida pro cliente autenticado por token: os cards das
    operações do grupo dele e o botão de Sair. Sem catálogo, sem KPIs
    globais. Com uma operação só, comporta-se como antes (um card)."""
    dashboards = [page_data.dashboard_por_id(i) for i in op_ids]
    dashboards = [d for d in dashboards if d is not None]
    if not dashboards:
        # Todas as operações do grupo foram removidas enquanto a sessão
        # existia — /sair limpa a sessão e volta pra tela de login do token.
        return _redirect_para("/sair")
    # Um card por grupo: o cliente vê a entrada (principal) e navega pros
    # painéis-irmãos pela barra dentro da operação.
    dashboards = _um_por_grupo(dashboards)

    cards = []
    for d in dashboards:
        kpis = compute_kpis(d.id)
        d_card = dc_replace(d, kpis=kpis) if kpis else d
        # Um card maior quando é só um; dois por linha quando há mais.
        larg = dict(md=8, lg=6) if len(dashboards) == 1 else dict(md=6, lg=5)
        cards.append(dbc.Col(DashboardCard(d_card), **larg))

    principal = dashboards[0].titulo
    if len(dashboards) == 1:
        subtitulo = "Acesse o dashboard da sua operação abaixo."
    else:
        subtitulo = "Acesse os dashboards da sua operação abaixo."

    return PageLayout(
        titulo=f"Olá, {principal}",
        subtitulo=subtitulo,
        # O "Sair" do cliente vive só na navbar (canto superior direito);
        # não duplicamos aqui no conteúdo.
        children=[
            dbc.Row(
                cards,
                justify="center",
                className="mb-4 g-3",
            ),
        ],
    )


def layout(**_kwargs):
    # 1) Cliente externo (token) que não é admin/funcionário vê as
    # operações do grupo dele. Admin/funcionário ignora a sessão de cliente
    # (caso tenha sobrado no cookie) e cai no hub.
    op_ids = session.get("operacoes_autenticadas")
    if not op_ids:
        # Compat com sessões antigas (antes do grupo): cai no campo único.
        unico = session.get("operacao_autenticada")
        op_ids = [unico] if unico else []
    if op_ids and not usuario_autenticado():
        return _layout_cliente(op_ids)

    # 2) Admin OU funcionário interno — hub completo (admin tem ainda
    # acesso ao /admin/*, funcionário só visualiza).
    if usuario_autenticado():
        # Sem titulo/subtitulo: o _welcome_banner já é o cabeçalho. PageLayout
        # ainda injeta o AdminNav pra quem é admin.
        return PageLayout(
            children=[
                _welcome_banner(),
                _visao_geral_section(),
                _operacoes_section(),
            ],
        )

    # 3) Visitante anônimo (nem cliente, nem interno) — manda pro login.
    return _redirect_para("/login")
