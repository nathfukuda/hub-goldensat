from datetime import date
from typing import Callable

import pandas as pd


def filtrar_periodo(
    df: pd.DataFrame,
    coluna_data: str,
    inicio: date,
    fim: date,
) -> pd.DataFrame:
    """Filtra linhas cuja coluna_data esteja em [inicio, fim] (inclusivo)."""
    out = df.copy()
    out[coluna_data] = pd.to_datetime(out[coluna_data])
    mask = (out[coluna_data] >= pd.Timestamp(inicio)) & (
        out[coluna_data] <= pd.Timestamp(fim)
    )
    return out.loc[mask].reset_index(drop=True)


def serie_temporal(
    df: pd.DataFrame,
    coluna_data: str,
    coluna_valor: str,
    freq: str = "D",
    agg: str | Callable = "sum",
) -> pd.DataFrame:
    """Agrega valores por período (D/W/ME/QE/YE). Retorna DF com [coluna_data, coluna_valor]."""
    out = df.copy()
    out[coluna_data] = pd.to_datetime(out[coluna_data])
    return (
        out.set_index(coluna_data)[coluna_valor]
        .resample(freq)
        .agg(agg)
        .reset_index()
    )


def top_n(
    df: pd.DataFrame,
    coluna_categoria: str,
    coluna_valor: str,
    n: int = 10,
    agg: str | Callable = "sum",
    ascendente: bool = False,
) -> pd.DataFrame:
    """Top N categorias por valor agregado. Retorna DF com [coluna_categoria, coluna_valor]."""
    return (
        df.groupby(coluna_categoria, as_index=False)[coluna_valor]
        .agg(agg)
        .sort_values(coluna_valor, ascending=ascendente)
        .head(n)
        .reset_index(drop=True)
    )


def distribuicao(
    df: pd.DataFrame,
    coluna: str,
    normalizar: bool = False,
) -> pd.DataFrame:
    """Frequência por categoria. Retorna DF com [coluna, contagem|frequencia]."""
    nome_valor = "frequencia" if normalizar else "contagem"
    s = df[coluna].value_counts(normalize=normalizar).reset_index()
    s.columns = [coluna, nome_valor]
    return s


def media_movel(
    df: pd.DataFrame,
    coluna_valor: str,
    janela: int = 7,
    nome_saida: str = "media_movel",
) -> pd.DataFrame:
    """Adiciona coluna com média móvel da coluna_valor."""
    out = df.copy()
    out[nome_saida] = out[coluna_valor].rolling(window=janela, min_periods=1).mean()
    return out
