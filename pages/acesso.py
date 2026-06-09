"""Tela de acesso do cliente — rota /acesso/<token>.

Cada operação custom tem um token único na URL. O cliente abre o link,
digita a senha definida pelo admin e é levado ao dashboard da sua
operação. Não há cadastro nem recuperação de senha (o admin redefine).

Princípio de não-vazamento: token inexistente, acesso desligado ou senha
ainda não definida levam todos à MESMA página de erro genérica — de fora
não dá pra saber se um token existe. O token nunca aparece em log nem em
mensagem de erro.
"""

import logging

import dash
from dash import Input, Output, State, callback, dcc, html, no_update
import dash_bootstrap_components as dbc
from flask import request, session

from auth import verificar_senha
from data import rate_limit
from data.operacoes_custom import operacao_por_token, operacoes_do_grupo

logger = logging.getLogger(__name__)

dash.register_page(
    __name__,
    path_template="/acesso/<token>",
    name="Acesso",
)


def _operacao_liberada(token):
    """Operação só é 'acessável' se existe, está ativa e tem senha
    definida. Caso contrário tratamos como indisponível (erro genérico)."""
    op = operacao_por_token(token)
    if op is None or not op.acesso_ativo or not op.senha_hash:
        return None
    return op


def _pagina_erro():
    return html.Div(
        html.Div(
            [
                html.I(
                    className="bi bi-shield-exclamation auth-card-icone",
                ),
                html.H1("Acesso indisponível", className="auth-card-titulo"),
                html.P(
                    "Este link expirou ou foi desativado. "
                    "Procure quem te enviou pra confirmar o endereço "
                    "ou reativar o acesso.",
                    className="auth-card-subtitulo",
                ),
            ],
            className="auth-card text-center",
        ),
        className="auth-screen",
    )


def _tela_login(op, token):
    logo = (
        html.Img(src=op.logo, className="acesso-logo-operacao mb-3")
        if op.logo
        else None
    )
    return html.Div(
        [
            dcc.Location(id="acesso-redirect", refresh=True),
            # Token fica só aqui para o callback revalidar no
            # servidor — nunca é exibido nem logado.
            dcc.Store(id="acesso-token", data=token),
            html.Div(
                [
                    html.Div(
                        [
                            logo,
                            html.H1(op.titulo, className="auth-card-titulo"),
                            html.P(
                                op.descricao or "",
                                className="auth-card-subtitulo",
                            ),
                        ],
                        className="text-center",
                    ),
                    dbc.Label(
                        "Senha de acesso",
                        html_for="acesso-senha",
                        className="fw-semibold",
                    ),
                    dbc.Input(
                        id="acesso-senha",
                        type="password",
                        placeholder="Digite a senha",
                        autoFocus=True,
                        n_submit=0,
                    ),
                    html.Div(
                        id="acesso-feedback",
                        className="mt-2",
                    ),
                    dbc.Button(
                        "Acessar",
                        id="acesso-btn",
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


def layout(token=None, **_kwargs):
    op = _operacao_liberada(token)
    if op is None:
        return _pagina_erro()
    return _tela_login(op, token)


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


@callback(
    Output("acesso-redirect", "href"),
    Output("acesso-feedback", "children"),
    Input("acesso-btn", "n_clicks"),
    Input("acesso-senha", "n_submit"),
    State("acesso-senha", "value"),
    State("acesso-token", "data"),
    prevent_initial_call=True,
)
def _autenticar(_n_clicks, _n_submit, senha, token):
    # Revalida sempre no servidor a partir do token (não confia no client).
    op = _operacao_liberada(token)
    if op is None:
        return no_update, dbc.Alert(
            "Este link foi desativado enquanto a página estava aberta. Recarregue.",
            color="danger",
            className="py-2 mb-0",
        )

    # Rate limit por (token, IP): contém brute-force vindo de uma origem
    # sem trancar outros IPs legítimos que tentem o mesmo token.
    # request.remote_addr no Render virá do proxy enquanto ProxyFix não
    # estiver configurado — TODO ao deploy.
    ip = (request.remote_addr or "").strip() or "desconhecido"
    chave = (token, ip)

    bloqueado, restante = rate_limit.esta_bloqueado(chave)
    if bloqueado:
        logger.warning(
            "Tentativa em janela de bloqueio: operacao=%s ip=%s restante=%ds",
            op.id, ip, restante,
        )
        return no_update, _alerta_bloqueio(restante)

    if not verificar_senha(op.senha_hash, senha):
        agora_bloqueado, restante = rate_limit.registrar_falha(chave)
        if agora_bloqueado:
            logger.warning(
                "Lockout disparado: operacao=%s ip=%s duracao=%ds",
                op.id, ip, restante,
            )
            return no_update, _alerta_bloqueio(restante)
        logger.info("Senha incorreta: operacao=%s ip=%s", op.id, ip)
        # Mensagem genérica: sem tentativas restantes, sem dizer se o
        # usuário/token existe.
        return no_update, dbc.Alert(
            "Senha incorreta.",
            color="danger",
            className="py-2 mb-0",
        )

    rate_limit.registrar_sucesso(chave)
    logger.info("Login OK: operacao=%s ip=%s", op.id, ip)
    # Sessão autenticada para o GRUPO desta operação (ou só ela, se isolada).
    # `permanent` faz valer o PERMANENT_SESSION_LIFETIME (8h) de app.py.
    grupo_ids = operacoes_do_grupo(op.id)  # op.id sempre vem primeiro
    session.permanent = True
    session["operacoes_autenticadas"] = grupo_ids
    # Mantido por compat (greeting/`/sair`); é a operação "principal" logada.
    session["operacao_autenticada"] = op.id
    session["token_usado"] = token
    # Cliente vai pra "/" — onde pages/home.py renderiza a home reduzida
    # (logo + título + card da operação dele + Sair) em vez de pular
    # direto pro dashboard.
    return "/", None
