from dataclasses import replace
from typing import Callable

import pandas as pd

from data.schema import Dashboard, KPI
from data.dashboards import DASHBOARDS
from data import page_data


def _carregar(dashboard_id: str) -> pd.DataFrame | None:
    """Mesma ordem do dashboard: banco → arquivo → mock (singletons
    compartilhados em data.page_data). Tudo falhou → None."""
    return page_data.carregar_dados(dashboard_id)


def _formatar_num(n: int | float) -> str:
    return f"{int(n):,}".replace(",", ".")


def _kpis_tags(df: pd.DataFrame) -> list[KPI]:
    """KPIs compactos do card da Tags (inventário de dispositivos).

    Espelha a lógica de pages/tags.py, mas enxuto pro card da home/catálogo.
    """
    total = len(df)
    if "Rótulo" in df.columns:
        s = df["Rótulo"].astype(str).str.strip()
        com = int((df["Rótulo"].notna() & (s != "") & (s.str.lower() != "nan")).sum())
    else:
        com = 0
    sem = total - com
    # Paleta derivada da cor da operação Tags (#F5C518).
    return [
        KPI(label="Total de tags", valor=_formatar_num(total), icone="bi-upc-scan", cor="#F5C518"),
        KPI(label="Com rótulo", valor=_formatar_num(com), icone="bi-tag-fill", cor="#B58E00"),
        KPI(label="Sem rótulo", valor=_formatar_num(sem), icone="bi-tag", cor="#6C757D"),
    ]


KPI_BUILDERS: dict[str, Callable[[pd.DataFrame], list[KPI]]] = {
    "tags": _kpis_tags,
}


def compute_kpis(dashboard_id: str) -> list[KPI] | None:
    # Fonte ao vivo (GS Acionamento): KPIs do card vêm do resumo admin buscado
    # na API (não há fonte local). Best-effort e cacheado em data.gs_acionamento.
    if dashboard_id == "gs-acionamento":
        from data import gs_acionamento as gs
        return gs.kpis_card_admin()

    builder = KPI_BUILDERS.get(dashboard_id)
    if builder:
        df = _carregar(dashboard_id)
        if df is None or df.empty:
            return None
        try:
            return builder(df)
        except Exception:
            return None

    # Operação custom: KPI cards vêm da config declarativa (métricas).
    dashboard = page_data.dashboard_por_id(dashboard_id)
    metricas_cfg = getattr(dashboard, "metricas", None) if dashboard else None
    if not metricas_cfg:
        return None
    from data import metricas as metricas_engine

    df = _carregar(dashboard_id)
    try:
        kpis = metricas_engine.computar_metricas(df, metricas_cfg)
    except Exception:
        return None
    return kpis or None


def dashboards_com_kpis() -> list[Dashboard]:
    """Retorna a lista de dashboards com KPIs computados em runtime quando disponíveis."""
    out: list[Dashboard] = []
    for d in DASHBOARDS:
        novos = compute_kpis(d.id)
        out.append(replace(d, kpis=novos) if novos else d)
    return out
