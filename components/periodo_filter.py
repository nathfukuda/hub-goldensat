from datetime import date, timedelta

from dash import dcc
import dash_bootstrap_components as dbc


PRESETS: dict[str, str] = {
    "tudo": "Todo o período",
    "7d": "Últimos 7 dias",
    "30d": "Últimos 30 dias",
    "90d": "Últimos 90 dias",
    "mtd": "Este mês",
    "lm": "Mês passado",
    "ytd": "Este ano",
    "custom": "Personalizado",
}


def PeriodoFilter(id_prefix: str = "dashboard", default: str = "30d"):
    return dbc.Row(
        [
            dbc.Col(
                dcc.Dropdown(
                    id=f"{id_prefix}-periodo-preset",
                    options=[{"label": label, "value": v} for v, label in PRESETS.items()],
                    value=default,
                    clearable=False,
                    className="periodo-preset",
                ),
                md=4, xs=12,
            ),
            dbc.Col(
                dcc.DatePickerRange(
                    id=f"{id_prefix}-periodo-datas",
                    display_format="DD/MM/YYYY",
                    className="periodo-datas",
                ),
                md=8, xs=12,
            ),
        ],
        align="center",
        className="g-2 periodo-filter",
    )


def get_date_range(preset: str, start_iso: str | None = None, end_iso: str | None = None) -> tuple[date, date]:
    hoje = date.today()

    if preset == "custom" and start_iso and end_iso:
        return (date.fromisoformat(start_iso), date.fromisoformat(end_iso))

    # "tudo": janela larga o suficiente pra cobrir todo o histórico — o
    # filtro vira efetivamente um no-op (mostra todos os registros). Piso
    # em 2000 cobre qualquer operação real sem depender de ler o dado aqui.
    if preset == "tudo":
        return (date(2000, 1, 1), hoje)

    if preset == "7d":
        return (hoje - timedelta(days=7), hoje)
    if preset == "30d":
        return (hoje - timedelta(days=30), hoje)
    if preset == "90d":
        return (hoje - timedelta(days=90), hoje)
    if preset == "mtd":
        return (hoje.replace(day=1), hoje)
    if preset == "lm":
        primeiro_mes_atual = hoje.replace(day=1)
        ultimo_mes_passado = primeiro_mes_atual - timedelta(days=1)
        return (ultimo_mes_passado.replace(day=1), ultimo_mes_passado)
    if preset == "ytd":
        return (date(hoje.year, 1, 1), hoje)

    return (hoje - timedelta(days=30), hoje)
