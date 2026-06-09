from data.schema import Dashboard
from data.operacoes_custom import carregar_custom


# Vazio: todas as operações (JSL inclusa) agora são registros em
# data/operacoes.json. A JSL continua tendo página própria
# (pages/jsl.py) só para fixar a rota estática e o filtro de placas;
# o conteúdo dela é declarativo, como o das demais.
_DASHBOARDS_BASE: list[Dashboard] = []


# Lista mutável; reload_dashboards() reconstrói a partir do JSON.
DASHBOARDS: list[Dashboard] = list(_DASHBOARDS_BASE) + carregar_custom()


def reload_dashboards() -> None:
    """Recarrega DASHBOARDS in-place a partir dos estáticos + JSON de customizadas."""
    DASHBOARDS[:] = list(_DASHBOARDS_BASE) + carregar_custom()


def ids_existentes() -> set[str]:
    return {d.id for d in DASHBOARDS}
