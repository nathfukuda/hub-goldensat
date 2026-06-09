from dash import html
import dash_bootstrap_components as dbc

from components.admin_nav import AdminNav
from components.nova_operacao_modal import NovaOperacaoModal
from auth import is_admin


def PageLayout(
    titulo: str | None = None,
    children=None,
    subtitulo: str | None = None,
    actions=None,
    logo: str | None = None,
    eyebrow=None,
    ocultar_admin_nav: bool = False,
):
    """`eyebrow`: linha curta ACIMA do título (status, saúde da fonte,
    breadcrumb). Opcional — quando None nada é renderizado nesse slot.

    `titulo` falsy: o bloco de header inteiro é omitido. Usado pela Home,
    onde o banner de boas-vindas já É o cabeçalho — sem isso ficavam dois
    títulos grandes empilhados ("Hub Golden Sat" + "Hub de Inteligência
    Operacional"). O AdminNav continua aparecendo normalmente."""
    blocos = []

    if titulo:
        titulo_bloco = html.Div(
            [
                html.H1(titulo, className="page-titulo"),
                html.Div(subtitulo, className="page-subtitulo") if subtitulo else None,
            ]
        )

        if logo:
            titulo_bloco = dbc.Row(
                [
                    dbc.Col(
                        html.Img(src=logo, className="page-logo"),
                        width="auto",
                    ),
                    dbc.Col(titulo_bloco),
                ],
                align="center",
                className="g-3",
            )

        header_cols = [dbc.Col(titulo_bloco, md=True)]

        if actions is not None:
            header_cols.append(
                dbc.Col(actions, md="auto", className="d-flex align-items-center")
            )

        header_block = []
        if eyebrow is not None:
            header_block.append(html.Div(eyebrow, className="page-eyebrow"))
        header_block.append(dbc.Row(header_cols, align="center", className="page-header-row"))

        blocos.append(html.Div(header_block, className="page-header mb-4"))

    if is_admin() and not ocultar_admin_nav:
        blocos.append(AdminNav())
        blocos.append(NovaOperacaoModal())
    blocos.append(html.Div(children, className="page-content"))

    return html.Div(blocos)
