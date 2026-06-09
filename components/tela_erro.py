"""Tela de erro padronizada — usada na 404 do Dash e (via helper HTML)
nos errorhandlers Flask de app.py.

Centralizada pra que erro em qualquer ponto do app tenha o mesmo visual:
logo Golden + código grande (404/500/etc.) + título + mensagem amigável +
botão "Voltar para a Home".
"""

from dash import html
import dash_bootstrap_components as dbc


# CDNs do Bootstrap usados pelo Dash — replicados na versão HTML pura pra
# os errorhandlers Flask renderizarem com o mesmo visual sem depender do
# bundle do Dash carregar.
_BOOTSTRAP_CSS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.6/dist/css/bootstrap.min.css"
_BOOTSTRAP_ICONS = "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css"


def TelaDeErro(
    codigo: int | str,
    titulo: str,
    mensagem: str,
    *,
    voltar_para: str = "/",
    voltar_label: str = "Voltar para a Home",
):
    """Layout Dash da tela de erro. Para uso dentro de páginas registradas."""
    return dbc.Container(
        dbc.Row(
            dbc.Col(
                html.Div(
                    [
                        html.Img(
                            src="/assets/logo.png",
                            className="tela-erro-logo",
                            alt="Golden Sat",
                        ),
                        html.Div(str(codigo), className="tela-erro-codigo"),
                        html.H1(titulo, className="tela-erro-titulo h2"),
                        html.P(mensagem, className="tela-erro-mensagem text-muted"),
                        dbc.Button(
                            [
                                html.I(className="bi bi-arrow-left me-2"),
                                voltar_label,
                            ],
                            href=voltar_para,
                            color="primary",
                            # external_link força navegação real (não SPA
                            # do Dash) — necessário se voltar_para for rota
                            # Flask (ex.: /login após /sair).
                            external_link=True,
                            className="mt-4",
                        ),
                    ],
                    className="text-center tela-erro",
                ),
                lg=6, md=8, sm=10, xs=12,
            ),
            justify="center",
        ),
        className="py-5",
    )


def tela_erro_html(
    codigo: int | str,
    titulo: str,
    mensagem: str,
    *,
    voltar_para: str = "/",
    voltar_label: str = "Voltar para a Home",
) -> str:
    """Versão HTML pura da mesma tela. Para errorhandlers Flask (404/500),
    onde o Dash não está em volta pra renderizar componentes Python.

    Carrega Bootstrap e o style.css local — o branding fica igual ao da
    versão Dash mesmo numa resposta de erro do Flask.
    """
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{titulo} — Hub Golden Sat</title>
    <link rel="stylesheet" href="{_BOOTSTRAP_CSS}">
    <link rel="stylesheet" href="{_BOOTSTRAP_ICONS}">
    <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
    <div class="container py-5">
        <div class="row justify-content-center">
            <div class="col-lg-6 col-md-8 col-sm-10 text-center tela-erro">
                <img src="/assets/logo.png" class="tela-erro-logo" alt="Golden Sat">
                <div class="tela-erro-codigo">{codigo}</div>
                <h1 class="tela-erro-titulo h2">{titulo}</h1>
                <p class="tela-erro-mensagem text-muted">{mensagem}</p>
                <a href="{voltar_para}" class="btn btn-primary mt-4">
                    <i class="bi bi-arrow-left me-2"></i>{voltar_label}
                </a>
            </div>
        </div>
    </div>
</body>
</html>"""
