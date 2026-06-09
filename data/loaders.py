import pandas as pd


def limpar_cabecalho_excel(df: pd.DataFrame) -> pd.DataFrame:
    """Remove linhas-lixo do topo de Excel exportados que repetem o título do relatório.

    Padrão típico:
        - Linha 0 (vira columns): título repetido em todas as colunas (com .1, .2... como suffix do pandas)
        - Linha 1 (df.iloc[0]): título repetido de novo
        - Linha 2 (df.iloc[1]): cabeçalho real
        - Linha 3+ (df.iloc[2]+): dados

    Detecta isso e ajusta: dropa linhas onde todas as colunas têm o mesmo valor,
    depois promove a primeira linha real a header se os column names atuais forem o título repetido.
    """
    while not df.empty and df.iloc[0].astype(str).nunique() == 1:
        df = df.iloc[1:].reset_index(drop=True)

    if df.empty:
        return df

    col_stems = pd.Series(df.columns).astype(str).str.replace(r"\.\d+$", "", regex=True)
    if col_stems.nunique() == 1:
        df = df.copy()
        df.columns = df.iloc[0].astype(str).str.strip()
        df = df.iloc[1:].reset_index(drop=True)

    return df
