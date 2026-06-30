"""Operação Tags — inventário de dispositivos (devices_device).

Só o específico da Tags vive aqui (gráficos de cadastros, rótulos e idade
da frota; KPIs da paleta amarelo/ouro). O filtro de período opera sobre
"Criado em" (não há "Hora de início"); a coluna vem com timezone
(utc=True). O esqueleto comum vem da factory, que chama dash.register_page
internamente. IDs/callbacks usam o prefixo "tags-".
"""

import pandas as pd

from data.schema import KPI
from data import metricas
from pages.base_operacao import fallback_operacao, make_operacao_page


# ============================================
# Specs de gráficos (compartilhado entre web e PDF)
# ============================================

def _rotulo_preenchido(serie: pd.Series) -> pd.Series:
    return serie.notna() & (serie.astype(str).str.strip() != "") & (
        serie.astype(str).str.strip().str.lower() != "nan"
    )


_MESES_PT = {
    1: "jan", 2: "fev", 3: "mar", 4: "abr", 5: "mai", 6: "jun",
    7: "jul", 8: "ago", 9: "set", 10: "out", 11: "nov", 12: "dez",
}


def _prep_cadastros_mes(df):
    if "Criado em" not in df.columns:
        return None
    dt = pd.to_datetime(df["Criado em"], errors="coerce", utc=True).dropna()
    if dt.empty:
        return None
    serie = dt.dt.tz_localize(None).dt.to_period("M")
    cont = serie.value_counts().sort_index().reset_index()
    cont.columns = ["mes", "tags"]
    # Formato "mar/2026": o Plotly auto-detecta o eixo X como categoria
    # (não como data) — strings "2026-03" eram lidas como ISO date e a
    # barra mensal virava um range cruzando meses no rótulo.
    cont["mes"] = cont["mes"].apply(lambda p: f"{_MESES_PT[p.month]}/{p.year}")
    return cont, "mes", "tags"


def _prep_top_rotulos(df):
    if "Rótulo" not in df.columns:
        return None
    s = df.loc[_rotulo_preenchido(df["Rótulo"]), "Rótulo"].astype(str).str.strip()
    if s.empty:
        return None
    top = s.value_counts().head(10).reset_index()
    top.columns = ["rotulo", "tags"]
    return top, "rotulo", "tags"


def _prep_idade_cadastros(df):
    if "Criado em" not in df.columns:
        return None
    dt = pd.to_datetime(df["Criado em"], errors="coerce", utc=True).dropna()
    if dt.empty:
        return None
    dias = (pd.Timestamp.now(tz="UTC") - dt).dt.days
    cont = pd.DataFrame(
        {
            "idade": [
                "Até 1 mês",
                "1 a 3 meses",
                "3 a 6 meses",
                "6 a 12 meses",
                "Mais de 1 ano",
            ],
            "tags": [
                int((dias <= 30).sum()),
                int(((dias > 30) & (dias <= 90)).sum()),
                int(((dias > 90) & (dias <= 180)).sum()),
                int(((dias > 180) & (dias <= 365)).sum()),
                int((dias > 365).sum()),
            ],
        }
    )
    if cont["tags"].sum() == 0:
        return None
    return cont, "idade", "tags"


def _prep_crescimento_frota(df):
    if "Criado em" not in df.columns:
        return None
    dt = pd.to_datetime(df["Criado em"], errors="coerce", utc=True).dropna()
    if dt.empty:
        return None
    diarios = dt.dt.tz_localize(None).dt.date.value_counts().sort_index()
    # Eixo X em "dd/mm" — formato que o Plotly não tenta ler como data ISO
    # (mesmo padrão que evitou o range cruzando meses no gráfico mensal).
    cont = pd.DataFrame(
        {
            "dia": pd.to_datetime(diarios.index).strftime("%d/%m"),
            "tags": diarios.cumsum().values,
        }
    )
    return cont, "dia", "tags"


TAGS_SPECS = [
    (
        "Cadastros por mês",
        "tags-cadastros-mes",
        _prep_cadastros_mes,
        "Quantidade de tags cadastradas por mês (data de criação).",
        "bar",
        # 6º elemento: metadado de foco (cross-filter). Clicar num mês recorta
        # tudo pra aquele mês — derivado da coluna de data "Criado em".
        {"kind": "serie_mensal", "coluna": "Criado em"},
    ),
    (
        "Crescimento da frota",
        "tags-crescimento",
        _prep_crescimento_frota,
        "Total acumulado de tags ao longo do tempo (data de cadastro).",
        "line",
    ),
    (
        "Top 10 rótulos",
        "tags-top-rotulos",
        _prep_top_rotulos,
        "Operadores/clientes com mais tags na frota (top 10 por rótulo).",
        "bar",
        # Clicar num rótulo foca naquele operador/cliente.
        {"kind": "distribuicao", "coluna": "Rótulo"},
    ),
    (
        "Idade dos cadastros",
        "tags-idade",
        _prep_idade_cadastros,
        "Distribuição da frota por tempo desde o cadastro.",
        "bar",
    ),
]


# ============================================
# KPIs (paleta derivada da cor da operação Tags — #F5C518)
# ============================================

_CORES = {
    "total": "#F5C518",
    "com": "#B58E00",
    "operadores": "#6C757D",
    "idade": "#1A1A1A",
}


def _fmt_int(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def _compute_kpis_tags(df) -> list[KPI]:
    if df is None or df.empty:
        v = "—"
        return [
            KPI(label="Total de tags", valor=v, icone="bi-upc-scan", cor=_CORES["total"]),
            KPI(label="Com rótulo", valor=v, icone="bi-tag-fill", cor=_CORES["com"]),
            KPI(label="Operadores distintos", valor=v, icone="bi-people-fill", cor=_CORES["operadores"]),
            KPI(label="Idade média (dias)", valor=v, icone="bi-clock-history", cor=_CORES["idade"]),
        ]

    total = len(df)

    if "Rótulo" in df.columns:
        marcados = _rotulo_preenchido(df["Rótulo"])
        com = int(marcados.sum())
        operadores = int(
            df.loc[marcados, "Rótulo"].astype(str).str.strip().nunique()
        )
    else:
        com = 0
        operadores = 0

    idade_media = "—"
    if "Criado em" in df.columns:
        dt = pd.to_datetime(df["Criado em"], errors="coerce", utc=True).dropna()
        if not dt.empty:
            dias = (pd.Timestamp.now(tz="UTC") - dt).dt.days
            idade_media = _fmt_int(int(round(dias.mean())))

    # Sparkline + variação por KPI (tendência ao longo de "Criado em"). A idade
    # média não tem tendência útil (só cresce), fica sem.
    sp_t, var_t = metricas.tendencia_kpi(df, "Criado em", "contagem")
    sp_c, var_c = metricas.tendencia_kpi(df, "Criado em", "nao_nulo", "Rótulo")
    sp_o, var_o = metricas.tendencia_kpi(df, "Criado em", "unicos", "Rótulo")
    return [
        KPI(label="Total de tags", valor=_fmt_int(total), icone="bi-upc-scan",
            cor=_CORES["total"], sparkline=sp_t, variacao=var_t),
        KPI(label="Com rótulo", valor=_fmt_int(com), icone="bi-tag-fill",
            cor=_CORES["com"], sparkline=sp_c, variacao=var_c),
        KPI(label="Operadores distintos", valor=_fmt_int(operadores), icone="bi-people-fill",
            cor=_CORES["operadores"], sparkline=sp_o, variacao=var_o),
        KPI(label="Idade média (dias)", valor=idade_media, icone="bi-clock-history", cor=_CORES["idade"]),
    ]


# Erros aqui (ex.: spec referenciando coluna inexistente, kpi_builder com
# bug) ficam isolados à Tags — ver pages/base_operacao.py:fallback_operacao.
try:
    layout = make_operacao_page(
        __name__,
        dashboard_id="tags",
        prefix="tags",
        path="/dashboards/tags",
        name="Tags",
        date_col="Criado em",
        utc=True,
        periodo_default="90d",
        periodo_label="Período (data de cadastro)",
        resumo_template="Cadastro entre {inicio} e {fim}",
        specs=TAGS_SPECS,
        kpi_builder=_compute_kpis_tags,
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Tags", path="/dashboards/tags", order=10, exc=_exc,
    )
