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


def _kpis_nestle_legado(df: pd.DataFrame) -> list[KPI]:
    """KPIs compactos do card da Nestlé — Legado (grid internacional / INT).
    Espelha os KPIs-chave de pages/nestle_legado.py, enxuto pra home."""
    from data import nestle_clean

    tem = "status_operacao" in df.columns

    def cnt(status: str) -> int:
        return int((df["status_operacao"] == status).sum()) if tem else 0

    # Em estoque nas fazendas = "Estoque Cliente" só de fazendas de verdade.
    est = df[df["status_operacao"] == "Estoque Cliente"] if tem else df.iloc[0:0]
    est_faz = len(nestle_clean.so_fazendas(nestle_clean.limpar(est)))

    return [
        KPI(label="Em estoque na Golden Sat", valor=_formatar_num(cnt("Equipamento na Base")),
            icone="bi-box-seam", cor="#16A34A"),
        KPI(label="Em estoque nas fazendas", valor=_formatar_num(est_faz),
            icone="bi-tree", cor="#16A34A"),
        KPI(label="Em trânsito", valor=_formatar_num(cnt("Em viagem")),
            icone="bi-truck", cor="#0B5FA5"),
        KPI(label="Aguardando reversa", valor=_formatar_num(cnt("Retirado, Ag. Envio")),
            icone="bi-hourglass-split", cor="#0B5FA5"),
    ]


def _kpis_carrefour(df: pd.DataFrame) -> list[KPI]:
    """KPIs compactos do card do Carrefour (acionamentos + iscas).
    Espelha os KPIs-chave de pages/carrefour.py, enxuto pra home."""
    total = len(df)
    sla = pd.to_numeric(df.get("sla_min"), errors="coerce").dropna() if "sla_min" in df.columns else pd.Series(dtype=float)
    sla_med = int(round(sla.mean())) if len(sla) else None
    rotas = 0
    if {"origem", "destino"}.issubset(df.columns):
        rotas = df.dropna(subset=["origem", "destino"]).groupby(["origem", "destino"]).ngroups

    # Rastreadores no GRID = a frota (fonte RASTREADOR na base de dispositivos,
    # arquivo irmão). As iscas (fonte NOVO) ficaram fora — não vão pro cliente.
    grid_rastr = 0
    try:
        from pathlib import Path
        iscas_path = Path(__file__).resolve().parent / "raw" / "carrefour_iscas.csv"
        if iscas_path.is_file():
            disp = pd.read_csv(iscas_path, encoding="utf-8-sig")
            grid_rastr = int((disp.get("fonte") == "RASTREADOR").sum()) if "fonte" in disp else len(disp)
    except Exception:
        grid_rastr = 0

    cor = "#004E9F"
    cor_sla = "#16A34A" if (sla_med or 0) <= 45 else ("#D97706" if (sla_med or 0) <= 90 else "#DC2626")
    return [
        KPI(label="Acionamentos", valor=_formatar_num(total), icone="bi-broadcast-pin", cor=cor),
        KPI(label="SLA médio", valor=(f"{sla_med} min" if sla_med is not None else "—"),
            icone="bi-stopwatch", cor=cor_sla),
        KPI(label="Rotas distintas", valor=_formatar_num(rotas), icone="bi-signpost-split", cor=cor),
        KPI(label="Rastreadores no GRID", valor=_formatar_num(grid_rastr), icone="bi-cpu", cor=cor),
    ]


def _kpis_nestle(_df: pd.DataFrame) -> list[KPI]:
    """Principais indicadores do card da Nestlé — GS Controller (dado da v2).
    Lê as tabelas gsc_* direto (o `_df` recebido é o gsc_grid do db_config, mas
    aqui queremos o retrato dos 3 recursos). Só plataforma NOVA (ver pages/nestle.py)."""
    import sqlite3
    from pathlib import Path
    from data import nestle_clean

    dbp = Path(__file__).resolve().parent / "raw" / "api_data.db"

    def _tab(t: str) -> pd.DataFrame:
        try:
            with sqlite3.connect(dbp) as con:
                df = pd.read_sql_query(f'SELECT * FROM "{t}"', con)
            return nestle_clean.limpar(df)
        except Exception:
            return pd.DataFrame()

    eq, vg = _tab("gsc_equipamentos"), _tab("gsc_viagens")

    def cnt(df: pd.DataFrame, col: str, val: str) -> int:
        return int((df[col] == val).sum()) if col in df.columns else 0

    cor = "#0B5FA5"
    return [
        KPI(label="Equipamentos", valor=_formatar_num(len(eq)), icone="bi-cpu", cor=cor),
        KPI(label="Em estoque na Golden Sat",
            valor=_formatar_num(cnt(eq, "status_estoque_display", "Equipamento na Base")),
            icone="bi-box-seam", cor="#16A34A"),
        KPI(label="Em viagem",
            valor=_formatar_num(cnt(eq, "status_estoque_display", "Em Viagem")),
            icone="bi-truck", cor="#D97706"),
        KPI(label="Viagens", valor=_formatar_num(len(vg)), icone="bi-truck-front", cor=cor),
    ]


def _kpis_sompo() -> "list[KPI] | None":
    """KPIs do card da Sompo Seguros (acionamentos). A fonte é uma planilha Excel
    (sem db_config), então não passa pelo `carregar_dados` — reusa o `_carregar`
    da própria página (import tardio pra evitar ciclo; o módulo já está carregado
    pelo Dash)."""
    try:
        from pages import sompo_seguros as sp
        df = sp._carregar()
    except Exception:
        return None
    if df is None or df.empty:
        return None
    cor = "#A00010"
    # Guarda cada coluna: se a planilha perder/renomear uma, um KeyError aqui
    # subiria pra `dashboards_com_kpis` (que chama isto fora do try/except) e
    # derrubaria a GRADE DE OPERAÇÕES da Home inteira, pra todos.
    clientes = df["cliente"].nunique() if "cliente" in df.columns else 0
    estados = df["uf"].dropna().nunique() if "uf" in df.columns else 0
    cidades = df["cidade_nome"].astype(str).str.strip().replace("", pd.NA).nunique() \
        if "cidade_nome" in df.columns else 0
    return [
        KPI(label="Acionamentos", valor=_formatar_num(len(df)),
            icone="bi-broadcast-pin", cor=cor),
        KPI(label="Clientes", valor=_formatar_num(clientes),
            icone="bi-people", cor=cor),
        KPI(label="Estados", valor=_formatar_num(estados),
            icone="bi-geo-alt", cor=cor),
        KPI(label="Cidades", valor=_formatar_num(cidades),
            icone="bi-buildings", cor=cor),
    ]


KPI_BUILDERS: dict[str, Callable[[pd.DataFrame], list[KPI]]] = {
    "tags": _kpis_tags,
    "nestle-legado": _kpis_nestle_legado,
    "carrefour": _kpis_carrefour,
    "nestle": _kpis_nestle,
}


def compute_kpis(dashboard_id: str) -> list[KPI] | None:
    # Fonte ao vivo (GS Acionamento): KPIs do card vêm do resumo admin buscado
    # na API (não há fonte local). Best-effort e cacheado em data.gs_acionamento.
    if dashboard_id == "gs-acionamento":
        from data import gs_acionamento as gs
        try:
            return gs.kpis_card_admin()
        except Exception:
            return None

    # Sompo Seguros: planilha Excel, sem db_config → caso especial (lê direto).
    if dashboard_id == "sompo-seguros":
        try:
            return _kpis_sompo()
        except Exception:
            return None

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
