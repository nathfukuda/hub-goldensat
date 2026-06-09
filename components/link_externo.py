from dash import html
import dash_bootstrap_components as dbc


def LinkExterno(url: str | None, label: str = "Sistema de origem"):
    if not url:
        return None

    return dbc.Button(
        [
            html.I(className="bi bi-box-arrow-up-right me-1"),
            label,
        ],
        href=url,
        target="_blank",
        rel="noopener noreferrer",
        external_link=True,
        color="secondary",
        outline=True,
        className="link-externo",
    )
