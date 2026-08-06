"""ETL Carrefour — Excel crus (Desktop\\Carrefour) -> CSVs limpos em data/raw.

Gera duas bases que a operação de código `pages/carrefour.py` consome:

  data/raw/carrefour_acionamentos.csv
      Uma linha = um acionamento (RJ 2025/2026 + SP). Colunas canônicas +
      SLA calculado dos horários (H. Solic./Inicial/Final), que o CSV tratado
      anterior tinha descartado.

  data/raw/carrefour_iscas.csv
      Uma linha = um dispositivo (Rastreador + Novo). lat/long normalizadas
      (o Excel gravou sem a vírgula decimal -> auto-escala pra faixa do Brasil).

Reprocessável: rode de novo quando os Excel forem atualizados. Espelha o
star schema de models.py (Viagem = acionamento, PosicaoGps = isca), mas em
CSV enquanto o banco não entra.

Uso:  python scripts/etl_carrefour.py
"""
from __future__ import annotations

import unicodedata
from pathlib import Path

import pandas as pd

ORIGEM_DIR = Path(r"C:\Users\nathalia.fukuda\Desktop\Carrefour")
DEST_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"


def _norm(s: str) -> str:
    """Fold acentos + minúsculas + colapsa espaços, pra casar nomes de coluna."""
    s = unicodedata.normalize("NFD", str(s))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(s.lower().split())


def _col(df: pd.DataFrame, *alvos: str) -> str | None:
    """Acha a coluna cujo nome normalizado casa (por igualdade ou prefixo)."""
    mapa = {_norm(c): c for c in df.columns}
    for alvo in alvos:
        a = _norm(alvo)
        if a in mapa:
            return mapa[a]
        for k, orig in mapa.items():
            if k.startswith(a) or a.startswith(k):
                return orig
    return None


def _minutos(t) -> float | None:
    """datetime.time -> minutos desde 00:00. NaN se vazio."""
    if pd.isna(t) or t is None:
        return None
    try:
        return t.hour * 60 + t.minute + t.second / 60
    except AttributeError:
        return None


def _sla(solic, inicio) -> float | None:
    """Minutos entre solicitação e início. Negativo (erro de digitação) -> NaN."""
    a, b = _minutos(solic), _minutos(inicio)
    if a is None or b is None:
        return None
    d = b - a
    if d < 0:  # provável virada de dia ou erro; descarta pra não sujar a média
        d += 24 * 60
    return d if 0 <= d <= 24 * 60 else None


# ─────────────────────────── ACIONAMENTOS ───────────────────────────

def _ler_acionamentos_folha(df: pd.DataFrame, fonte: str) -> pd.DataFrame:
    g = lambda *a: (df[_col(df, *a)] if _col(df, *a) is not None else pd.Series([None] * len(df)))
    out = pd.DataFrame({
        "data": pd.to_datetime(g("data"), errors="coerce", dayfirst=True),
        "origem": g("origem").astype(str).str.strip(),
        "destino": g("destino").astype(str).str.strip(),
        "agente": g("agente").astype(str).str.strip(),
        "motorista": g("motorista").astype(str).str.strip(),
        "placa_agente": g("placa agente").astype(str).str.strip(),
        "placa_mot": g("placa mot").astype(str).str.strip(),
        "h_solic": g("h. solic", "h solic"),
        "h_inicial": g("h. inicial", "h.inicio", "h inicio", "h. inicio"),
        "h_final": g("h. final", "h.final", "h final"),
        "km_total": pd.to_numeric(g("km total"), errors="coerce"),
        "obs": g("obs", "observacao"),
        "fonte": fonte,
    })
    out["sla_min"] = [_sla(s, i) for s, i in zip(g("h. solic", "h solic"),
                                                 g("h. inicial", "h.inicio", "h inicio", "h. inicio"))]
    # horários como texto HH:MM (o CSV não guarda datetime.time bem)
    def _hhmm(t) -> str:
        if pd.isna(t):
            return ""
        try:
            return f"{t.hour:02d}:{t.minute:02d}"
        except (AttributeError, TypeError, ValueError):
            return ""
    for c in ("h_solic", "h_inicial", "h_final"):
        out[c] = out[c].apply(_hhmm)
    return out[out["data"].notna() | (out["origem"].str.len() > 0)]


def etl_acionamentos() -> pd.DataFrame:
    partes = []
    rj = ORIGEM_DIR / "Relatório Carrefour - João - RJ.xlsx"
    with pd.ExcelFile(rj) as xl:
        for sh in xl.sheet_names:
            partes.append(_ler_acionamentos_folha(xl.parse(sh), f"RJ {sh}"))
    sp = ORIGEM_DIR / "CARREFOUR - SP.xlsx"
    if sp.exists():
        partes.append(_ler_acionamentos_folha(pd.read_excel(sp), "SP"))
    df = pd.concat(partes, ignore_index=True)
    # descarta linhas-lixo (sem data e sem destino real)
    df = df[df["data"].notna()].reset_index(drop=True)
    df["uf"] = df["fonte"].str.startswith("RJ").map({True: "RJ", False: "SP"})
    return df


# ─────────────────────────────── ISCAS ──────────────────────────────

def _coord(v, limite: float) -> float | None:
    """Auto-escala: divide por 10 até cair na faixa geográfica plausível."""
    try:
        x = float(str(v).replace(",", "."))
    except (ValueError, TypeError):
        return None
    if x == 0:
        return None
    while abs(x) > limite:
        x /= 10
    return round(x, 6)


def _ler_iscas(caminho: Path, fonte: str) -> pd.DataFrame:
    df = pd.read_excel(caminho)
    g = lambda *a: (df[_col(df, *a)] if _col(df, *a) is not None else pd.Series([None] * len(df)))
    out = pd.DataFrame({
        "id_disp": g("id_disp").astype(str).str.strip(),
        "fabricante": g("fabricante").astype(str).str.strip(),
        "cliente_estoque": g("cliente", "cliente *estoque").astype(str).str.strip(),
        "placa": g("placa").astype(str).str.strip(),
        "nome": g("nome").astype(str).str.strip(),
        "data_gps": pd.to_datetime(g("data gps"), errors="coerce", dayfirst=True),
        "endereco": g("endereco").astype(str).str.strip(),
        "fonte": fonte,
    })
    # Bordas do Brasil: latitude até ~-34 (Chuí), longitude até ~-74 (Acre).
    # A vírgula decimal foi perdida e a posição varia (lat -8, -12, -22, -29...);
    # dividir por 10 até cair na faixa recupera o valor sem ambiguidade.
    out["latitude"] = [_coord(v, 34) for v in g("latitude")]
    out["longitude"] = [_coord(v, 74) for v in g("longitude")]
    return out


def etl_iscas() -> pd.DataFrame:
    partes = [
        _ler_iscas(ORIGEM_DIR / "Carrefour Rastreador.xlsx", "RASTREADOR"),
        _ler_iscas(ORIGEM_DIR / "Carrefour Novo.xlsx", "NOVO"),
    ]
    return pd.concat(partes, ignore_index=True)


def main() -> None:
    DEST_DIR.mkdir(parents=True, exist_ok=True)

    ac = etl_acionamentos()
    # Nome canônico da fonte: o FileDataSource mapeia id->data/raw/{id}.csv, então
    # "carrefour.csv" é o que a Saúde das Fontes e o KPI do card leem. É o superset
    # do CSV de viagens tratado antes (mesmos acionamentos, agora com SLA).
    ac.to_csv(DEST_DIR / "carrefour.csv", index=False, encoding="utf-8-sig")
    sla_ok = ac["sla_min"].notna()
    print(f"acionamentos: {len(ac)} linhas -> carrefour.csv")
    print(f"  período: {ac['data'].min():%d/%m/%Y} a {ac['data'].max():%d/%m/%Y}")
    print(f"  SLA médio (solic->início): {ac.loc[sla_ok,'sla_min'].mean():.0f} min "
          f"({int(sla_ok.sum())} com horário)")
    print(f"  top destinos: {ac['destino'].value_counts().head(5).to_dict()}")

    isc = etl_iscas()
    isc.to_csv(DEST_DIR / "carrefour_iscas.csv", index=False, encoding="utf-8-sig")
    geo_ok = isc["latitude"].notna() & isc["longitude"].notna()
    print(f"iscas: {len(isc)} linhas -> carrefour_iscas.csv")
    print(f"  com GPS válido: {int(geo_ok.sum())} | fabricantes: {isc['fabricante'].value_counts().to_dict()}")
    if geo_ok.any():
        print(f"  bbox lat [{isc.loc[geo_ok,'latitude'].min():.3f}, {isc.loc[geo_ok,'latitude'].max():.3f}] "
              f"lon [{isc.loc[geo_ok,'longitude'].min():.3f}, {isc.loc[geo_ok,'longitude'].max():.3f}]")


if __name__ == "__main__":
    main()
