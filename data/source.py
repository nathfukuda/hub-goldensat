from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import pandas as pd

from data.readers import (
    DATA_DIR,
    ler_csv,
    ler_excel,
    listar_abas,
    listar_abas_tabulares,
)


@runtime_checkable
class DataSource(Protocol):
    """Interface genérica para qualquer fonte de dados (arquivo, API, banco)."""

    def ler(self, nome: str, **kwargs: Any) -> pd.DataFrame: ...
    def listar(self) -> list[str]: ...


class FileDataSource:
    """Fonte de dados em arquivos locais (CSV/Excel) sob um diretório base."""

    EXTENSOES = (".csv", ".xlsx", ".xls")

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else DATA_DIR

    def ler(self, nome: str, **kwargs: Any) -> pd.DataFrame:
        for ext in self.EXTENSOES:
            caminho = self.base_dir / f"{nome}{ext}"
            if caminho.exists():
                if ext == ".csv":
                    kwargs.pop("sheet", None)  # CSV não tem abas
                    return ler_csv(caminho, **kwargs)
                return ler_excel(caminho, **kwargs)
        raise FileNotFoundError(
            f"Dataset '{nome}' não encontrado em {self.base_dir} "
            f"(extensões testadas: {', '.join(self.EXTENSOES)})"
        )

    def abas(self, nome: str) -> list[str]:
        """Nomes das abas do Excel desta operação. Lista vazia se a fonte
        for CSV ou não houver arquivo."""
        for ext in self.EXTENSOES:
            caminho = self.base_dir / f"{nome}{ext}"
            if caminho.exists():
                return [] if ext == ".csv" else listar_abas(caminho)
        return []

    def abas_tabulares(self, nome: str) -> list[str]:
        """Como `abas`, mas só as abas com dados (capas/índices fora) —
        é o que o seletor de planilha na tela oferece ao cliente."""
        for ext in self.EXTENSOES:
            caminho = self.base_dir / f"{nome}{ext}"
            if caminho.exists():
                return [] if ext == ".csv" else listar_abas_tabulares(caminho)
        return []

    def listar(self) -> list[str]:
        if not self.base_dir.exists():
            return []
        nomes: set[str] = set()
        for p in self.base_dir.iterdir():
            if p.is_file() and p.suffix.lower() in self.EXTENSOES:
                nomes.add(p.stem)
        return sorted(nomes)


# ============================================
# Singleton swappable em runtime
# ============================================

_source: DataSource = FileDataSource()


def get_source() -> DataSource:
    """Retorna a fonte de dados em uso."""
    return _source


def set_source(source: DataSource) -> None:
    """Troca a fonte de dados global (útil pra testes ou pra apontar pra API)."""
    global _source
    _source = source


def ler(nome: str, **kwargs: Any) -> pd.DataFrame:
    """Atalho: lê um dataset pela fonte atual."""
    return get_source().ler(nome, **kwargs)


def listar() -> list[str]:
    """Atalho: lista datasets disponíveis na fonte atual."""
    return get_source().listar()
