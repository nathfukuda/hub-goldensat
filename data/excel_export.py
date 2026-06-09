"""Exportação padrão em .xlsx — usada por TODAS as operações.

Um único ponto de verdade pra gerar o arquivo Excel a partir de um
DataFrame já filtrado: gera .xlsx de verdade (openpyxl) — abre certo no
Excel em qualquer idioma/locale, sem o problema de separador (';' vs ',')
nem de acento que o CSV tinha. Remove as colunas técnicas (as mesmas que a
tabela esconde) pra não vazar `_ingerido_em`, `_snapshot_data` etc.
"""

from io import BytesIO

import pandas as pd

from data import page_data


def to_xlsx_bytes(df: "pd.DataFrame", sheet_name: str = "Dados") -> bytes:
    """DataFrame → bytes de um .xlsx (1 aba). Descarta colunas técnicas.

    `df` deve vir JÁ FILTRADO pela tela — este helper só serializa.

    Remove: as colunas em COLUNAS_TECNICAS e qualquer coluna com prefixo `_`
    (convenção de coluna interna da ingestão, ex.: `_snapshot_data`,
    `_ingerido_em` do Waker) — não devem ir pro export do cliente.
    """
    tecnicas = [
        c for c in df.columns
        if c in page_data.COLUNAS_TECNICAS or str(c).startswith("_")
    ]
    visivel = df.drop(columns=tecnicas, errors="ignore")
    buf = BytesIO()
    # Nome de aba do Excel: máx. 31 chars e sem caracteres proibidos.
    aba = (sheet_name or "Dados")[:31] or "Dados"
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        visivel.to_excel(writer, index=False, sheet_name=aba)
    return buf.getvalue()


def nome_arquivo(base: str, inicio=None, fim=None) -> str:
    """Nome padrão do arquivo: `<base>_<inicio>_a_<fim>.xlsx` quando há
    período, senão `<base>.xlsx`. Datas no formato AAAA-MM-DD."""
    base = (base or "export").strip() or "export"
    if inicio is not None and fim is not None:
        return f"{base}_{inicio:%Y-%m-%d}_a_{fim:%Y-%m-%d}.xlsx"
    return f"{base}.xlsx"
