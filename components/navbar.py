from dash import dcc, html
import dash_bootstrap_components as dbc
from flask import has_request_context, session

from auth import is_admin


def _esta_autenticado() -> bool:
    """Qualquer sessão autenticada — admin, funcionário OU cliente externo.
    Usado só pra decidir se mostra o botão 'Sair' na navbar."""
    if not has_request_context():
        return False
    return bool(
        session.get("role") in ("admin", "funcionario")
        or session.get("operacao_autenticada")
    )


def _menu_admin():
    """Dropdown de engrenagem com os atalhos do admin (Fontes de dados +
    Gerenciar operações). Só renderiza pra admin — o lugar certo dessas
    ações é na navbar, acessível de qualquer página. Substitui o bloco
    _atalhos_admin que vivia na Home."""
    if not is_admin():
        return None
    return dbc.DropdownMenu(
        label=html.I(className="bi bi-gear-fill", title="Configurações de admin"),
        children=[
            dbc.DropdownMenuItem(
                [html.I(className="bi bi-activity me-2"), "Diagnóstico"],
                href="/admin/diagnostico",
            ),
            dbc.DropdownMenuItem(divider=True),
            dbc.DropdownMenuItem(
                [html.I(className="bi bi-database-gear me-2"), "Fontes de dados"],
                href="/admin/dados",
            ),
            dbc.DropdownMenuItem(
                [html.I(className="bi bi-collection me-2"), "Gerenciar operações"],
                href="/admin/operacoes",
            ),
        ],
        align_end=True,
        caret=False,
        color="link",
        className="navbar-admin-menu",
        toggle_style={"color": "var(--color-text)", "padding": "0.25rem 0.5rem"},
    )


def Navbar(titulo: str = "Hub Golden Sat", subtitulo: str = "Central de Dashboards"):
    brand = dbc.Row(
        [
            dbc.Col(
                dcc.Link(
                    html.Img(src="/assets/logo.png", height="56px", className="navbar-logo"),
                    href="/",
                    title="Voltar para a Home",
                ),
                width="auto",
            ),
            dbc.Col(
                html.Div(
                    [
                        html.Div(titulo, className="navbar-titulo"),
                        html.Div(subtitulo, className="navbar-subtitulo"),
                    ],
                    className="text-center",
                ),
                width="auto",
            ),
        ],
        align="center",
        justify="center",
        className="g-3 w-100",
    )

    # Toggle de tema (claro/escuro). Sem callback Dash: o click é tratado
    # em assets/theme.js via delegação no document — assim o estado
    # persistido em localStorage é aplicado antes do primeiro paint (sem
    # flash) e o botão sobrevive a re-renders do Dash.
    toggle_tema = html.Button(
        html.I(id="theme-toggle-icone", className="bi bi-moon-stars-fill"),
        id="theme-toggle",
        type="button",
        className="theme-toggle-btn",
        title="Alternar tema (claro/escuro)",
        **{"aria-label": "Alternar tema (claro/escuro)"},
    )

    # Botão 'Sair' só aparece quando há sessão. external_link=True força
    # navegação tradicional (rota Flask em app.py), sem o roteador Dash.
    botoes_direita = []
    menu_admin = _menu_admin()
    if menu_admin is not None:
        botoes_direita.append(menu_admin)
    botoes_direita.append(toggle_tema)
    if _esta_autenticado():
        botoes_direita.append(
            dbc.Button(
                [html.I(className="bi bi-box-arrow-right me-2"), "Sair"],
                href="/sair",
                color="danger",
                outline=True,
                size="sm",
                className="navbar-sair",
                external_link=True,
                title="Sair da sessão",
            )
        )

    # Wrapper absolute-positioned (CSS .navbar-direita) flutua à direita
    # da brand row (que é w-100). Sem isto o Sair caía em nova linha
    # abaixo da navbar.
    container_direita = html.Div(botoes_direita, className="navbar-direita")

    return dbc.Navbar(
        dbc.Container(
            [brand, container_direita],
            fluid=True,
            className="navbar-container",
        ),
        color="light",
        sticky="top",
        className="shadow-sm mb-4",
    )
