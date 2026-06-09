from typing import Any, Callable

import pandas as pd


# Dict de mocks vazio - estrutura preservada pra adicionar geradores futuros.
# Exemplo de uso quando popular:
#   def mock_xyz(): return pd.DataFrame(...)
#   MOCKS = {"xyz": mock_xyz}
MOCKS: dict[str, Callable[..., pd.DataFrame]] = {}


class MockDataSource:
    """Fonte de dados em memória, gerada deterministicamente (seed fixa)."""

    def ler(self, nome: str, **kwargs: Any) -> pd.DataFrame:
        if nome not in MOCKS:
            raise FileNotFoundError(
                f"Mock '{nome}' não cadastrado. Disponíveis: {sorted(MOCKS.keys())}"
            )
        return MOCKS[nome](**kwargs)

    def listar(self) -> list[str]:
        return sorted(MOCKS.keys())
