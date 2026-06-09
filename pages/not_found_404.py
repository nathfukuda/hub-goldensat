"""Página 404 customizada do Dash.

Dash 2.5+ usa o módulo com o nome exato `not_found_404` como fallback
para URLs não cadastradas — substitui o "Page not found" cru por uma
tela com a identidade do Hub.

A scanner do Dash importa o módulo só se "register_page" aparecer no
texto do arquivo — manter a chamada abaixo visível.
"""

import dash

from components.tela_erro import TelaDeErro

dash.register_page(__name__)


def layout(**_kwargs):
    return TelaDeErro(
        codigo=404,
        titulo="Página não encontrada",
        mensagem=(
            "O endereço que você tentou acessar não existe ou foi removido. "
            "Volte para a Home e tente novamente."
        ),
    )
