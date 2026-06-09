"""Tela de login interno (admin + funcionário Goldensat) — rota /login.

Cliente externo NÃO usa esta tela; continua entrando por /acesso/<token>.

A scanner do Dash importa o módulo só se "register_page" aparecer no texto
do arquivo — manter a chamada visível abaixo (ver memória dash-scanner-...).
"""

import logging

import dash
from dash import Input, Output, State, callback, dcc, html, no_update
import dash_bootstrap_components as dbc
from flask import request, session

from auth import (
    admin_login_disponivel,
    login_admin,
    login_funcionario,
    usuario_autenticado,
)
from data import rate_limit

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/login", name="Login")


def _alerta_bloqueio(seg_restantes: int) -> dbc.Alert:
    if seg_restantes >= 60:
        rotulo = f"{(seg_restantes + 59) // 60} min"
    else:
        rotulo = f"{seg_restantes}s"
    return dbc.Alert(
        f"Muitas tentativas. Aguarde {rotulo} e tente novamente.",
        color="warning",
        className="py-2 mb-0",
    )


def _tela_login():
    aviso = None
    if not admin_login_disponivel():
        # Sem hash de admin configurado o login só funciona pra funcionário
        # cadastrado em data/usuarios.json — admin não consegue entrar. Avisa
        # visualmente em vez de deixar o admin batendo a cabeça.
        aviso = dbc.Alert(
            [
                html.I(className="bi bi-exclamation-triangle me-2"),
                "ADMIN_SENHA_HASH não está definida no .env — login de admin desabilitado.",
            ],
            color="warning",
            className="py-2 mb-3",
        )

    return html.Div(
        [
            dcc.Location(id="login-redirect", refresh=True),
            html.Div(
                [
                    html.Div(
                        [
                            html.Img(
                                src="/assets/logo.png",
                                className="auth-card-logo",
                                alt="Golden Sat",
                            ),
                            html.H1("Acesso interno", className="auth-card-titulo"),
                            html.P(
                                "Entre com seu usuário e senha.",
                                className="auth-card-subtitulo",
                            ),
                        ],
                        className="text-center",
                    ),
                    aviso,
                    dbc.Label("Usuário", html_for="login-usuario", className="fw-semibold"),
                    dbc.Input(
                        id="login-usuario",
                        type="text",
                        autoFocus=True,
                    ),
                    dbc.Label(
                        "Senha",
                        html_for="login-senha",
                        className="fw-semibold mt-3",
                    ),
                    dbc.Input(
                        id="login-senha",
                        type="password",
                        n_submit=0,
                    ),
                    html.Div(id="login-feedback", className="mt-2"),
                    dbc.Button(
                        "Entrar",
                        id="login-btn",
                        color="primary",
                        className="w-100 mt-3",
                        n_clicks=0,
                    ),
                ],
                className="auth-card",
            ),
        ],
        className="auth-screen",
    )


def layout(**_kwargs):
    # Já autenticado como admin/funcionário? volta pra home.
    if usuario_autenticado():
        return dcc.Location(id="login-redirect-ja-logado", href="/", refresh=True)
    return _tela_login()


@callback(
    Output("login-redirect", "href"),
    Output("login-feedback", "children"),
    Input("login-btn", "n_clicks"),
    Input("login-senha", "n_submit"),
    State("login-usuario", "value"),
    State("login-senha", "value"),
    prevent_initial_call=True,
)
def _autenticar(_n_clicks, _n_submit, usuario, senha):
    usuario = (usuario or "").strip()
    ip = (request.remote_addr or "").strip() or "desconhecido"
    # Prefixo "login" diferencia do rate-limit do /acesso (que é "token").
    chave = ("login", usuario, ip)

    bloqueado, restante = rate_limit.esta_bloqueado(chave)
    if bloqueado:
        logger.warning(
            "Tentativa em janela de bloqueio: usuario=%r ip=%s restante=%ds",
            usuario, ip, restante,
        )
        return no_update, _alerta_bloqueio(restante)

    if not usuario:
        return no_update, dbc.Alert(
            "Informe o usuário.", color="danger", className="py-2 mb-0",
        )

    role: str | None = None
    if login_admin(usuario, senha):
        role = "admin"
    elif login_funcionario(usuario, senha):
        role = "funcionario"

    if role is None:
        agora_bloqueado, restante = rate_limit.registrar_falha(chave)
        if agora_bloqueado:
            logger.warning(
                "Lockout disparado: usuario=%r ip=%s duracao=%ds",
                usuario, ip, restante,
            )
            return no_update, _alerta_bloqueio(restante)
        logger.info("Login falhou: usuario=%r ip=%s", usuario, ip)
        # Mensagem genérica: não dizemos se o usuário existe ou não.
        return no_update, dbc.Alert(
            "Usuário ou senha incorretos.",
            color="danger",
            className="py-2 mb-0",
        )

    rate_limit.registrar_sucesso(chave)
    logger.info("Login OK: usuario=%r role=%s ip=%s", usuario, role, ip)
    session.permanent = True
    session["role"] = role
    session["usuario"] = usuario
    return "/", None
