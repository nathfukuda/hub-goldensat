from pathlib import Path
from typing import Any

import pandas as pd

from data import cache


DATA_DIR = Path(__file__).resolve().parent / "raw"

# Mesma janela do cache de banco. O mtime entra na chave do cache, então a
# invalidação real acontece quando o arquivo é substituído (admin sobe um
# .xlsx novo → mtime muda → chave nova → leitura fresca). O TTL só limita
# o tempo que entradas órfãs (mtime antigo) ficam ocupando memória.
_FILE_CACHE_TTL_SEG = 3 * 60 * 60


def _resolver(arquivo: str | Path) -> Path:
    caminho = Path(arquivo)
    if not caminho.is_absolute():
        caminho = DATA_DIR / caminho
    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")
    return caminho


def _mtime(caminho: Path) -> float:
    try:
        return caminho.stat().st_mtime
    except OSError:
        return 0.0


def ler_csv(
    arquivo: str | Path,
    sep: str = ",",
    encoding: str = "utf-8",
    decimal: str = ".",
    parse_dates: list[str] | bool | None = None,
    **kwargs: Any,
) -> pd.DataFrame:
    caminho = _resolver(arquivo)
    chave = (
        "file_csv",
        str(caminho),
        _mtime(caminho),
        sep,
        encoding,
        decimal,
        repr(parse_dates),
        repr(sorted(kwargs.items())),
    )
    return cache.get_or_set(
        chave,
        lambda: pd.read_csv(
            caminho,
            sep=sep,
            encoding=encoding,
            decimal=decimal,
            parse_dates=parse_dates,
            **kwargs,
        ),
        ttl=_FILE_CACHE_TTL_SEG,
    )


def ler_csv_br(arquivo: str | Path, **kwargs: Any) -> pd.DataFrame:
    """Defaults pra CSVs brasileiros: separador ';' e decimal ','."""
    kwargs.setdefault("sep", ";")
    kwargs.setdefault("decimal", ",")
    kwargs.setdefault("encoding", "utf-8")
    return ler_csv(arquivo, **kwargs)


def _aba_tabular(xl: pd.ExcelFile, nome_aba) -> bool:
    """True se a aba parece uma tabela de dados: >=2 linhas e >=2 colunas
    *densamente preenchidas* (>=50% das linhas com valor). Capas/índices
    têm só uma coluna densa (lista de nomes) + células esparsas soltas, e
    são rejeitados — evita o dashboard parar numa aba "Content"."""
    try:
        amostra = pd.read_excel(xl, sheet_name=nome_aba, header=None, nrows=15)
    except Exception:  # noqa: BLE001 — aba ilegível: trata como não-tabular
        return False
    n = len(amostra)
    if amostra.empty or n < 2:
        return False
    cols_densas = [c for c in amostra.columns if amostra[c].notna().sum() >= n / 2]
    return len(cols_densas) >= 2


def _escolher_aba(xl: pd.ExcelFile) -> str | int:
    """Primeira aba tabular na ordem do arquivo; se nenhuma qualificar,
    cai na primeira aba (comportamento antigo)."""
    for nome in xl.sheet_names:
        if _aba_tabular(xl, nome):
            return nome
    return 0


def _ler_excel_raw(
    caminho: Path,
    sheet: str | int | None,
    **kwargs: Any,
) -> pd.DataFrame:
    # `with pd.ExcelFile(...)` FECHA o handle do arquivo ao sair — sem
    # isso o processo segura o .xlsx aberto (no Windows = WinError 32 ao
    # tentar excluir o arquivo pelo hub).
    if sheet is None or sheet == "":
        with pd.ExcelFile(caminho) as xl:
            return pd.read_excel(xl, sheet_name=_escolher_aba(xl), **kwargs)
    try:
        return pd.read_excel(caminho, sheet_name=sheet, **kwargs)
    except ValueError:
        # Aba inexistente (nome digitado errado / arquivo trocado).
        with pd.ExcelFile(caminho) as xl:
            return pd.read_excel(xl, sheet_name=_escolher_aba(xl), **kwargs)


def ler_excel(
    arquivo: str | Path,
    sheet: str | int | None = None,
    **kwargs: Any,
) -> pd.DataFrame:
    """Lê uma planilha de um Excel.

    - `sheet=None` (padrão): escolhe automaticamente a primeira aba
      tabular, pulando capas/índices (ex.: aba "Content").
    - `sheet` com nome/índice: lê essa aba. Se o nome não existir no
      arquivo, cai no automático em vez de quebrar.

    Resultado é cacheado por (caminho, mtime, sheet, kwargs). O DataFrame
    devolvido é COMPARTILHADO entre chamadores — quem precisa mutar deve
    fazer `.copy()` antes (o fluxo atual já faz: aplicar_filtros copia, e
    limpar_cabecalho_excel devolve um df novo via reset_index).
    """
    caminho = _resolver(arquivo)
    chave = (
        "file_excel",
        str(caminho),
        _mtime(caminho),
        sheet,
        repr(sorted(kwargs.items())),
    )
    return cache.get_or_set(
        chave,
        lambda: _ler_excel_raw(caminho, sheet, **kwargs),
        ttl=_FILE_CACHE_TTL_SEG,
    )


def _listar_abas_raw(caminho: Path) -> list[str]:
    with pd.ExcelFile(caminho) as xl:
        return list(xl.sheet_names)


def listar_abas(arquivo: str | Path) -> list[str]:
    """Nomes das abas de um Excel (vazio se não for Excel ou não existir)."""
    try:
        caminho = _resolver(arquivo)
        chave = ("file_abas", str(caminho), _mtime(caminho))
        return cache.get_or_set(
            chave,
            lambda: _listar_abas_raw(caminho),
            ttl=_FILE_CACHE_TTL_SEG,
        )
    except (FileNotFoundError, ValueError, OSError):
        return []


def _listar_abas_tabulares_raw(caminho: Path) -> list[str]:
    with pd.ExcelFile(caminho) as xl:
        tabulares = [s for s in xl.sheet_names if _aba_tabular(xl, s)]
        return tabulares or list(xl.sheet_names)


def listar_abas_tabulares(arquivo: str | Path) -> list[str]:
    """Abas que parecem tabela de dados, na ordem do arquivo — mesma
    heurística de `_escolher_aba` (capas/índices tipo "Content" ficam de
    fora). Usado pelo seletor de planilha na tela: o cliente só vê abas
    que rendem dados. Se nenhuma qualificar, devolve todas (degrada para
    o comportamento de listar_abas em vez de um seletor vazio)."""
    try:
        caminho = _resolver(arquivo)
        chave = ("file_abas_tab", str(caminho), _mtime(caminho))
        return cache.get_or_set(
            chave,
            lambda: _listar_abas_tabulares_raw(caminho),
            ttl=_FILE_CACHE_TTL_SEG,
        )
    except (FileNotFoundError, ValueError, OSError):
        return []


def listar_arquivos(
    extensoes: tuple[str, ...] = (".csv", ".xlsx", ".xls"),
) -> list[Path]:
    if not DATA_DIR.exists():
        return []
    return sorted(
        p for p in DATA_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in extensoes
    )
