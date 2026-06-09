"""Página da operação Infinity (genérica) — tabela da fonte configurada.

Rota estática /dashboards/infinity; IDs/callbacks com prefixo "infinity-".
make_operacao_page() chama dash.register_page internamente.
"""

from pages.base_operacao import fallback_operacao, make_operacao_page

# Erros aqui ficam isolados à Infinity — ver
# pages/base_operacao.py:fallback_operacao.
try:
    layout = make_operacao_page(
        __name__,
        dashboard_id="infinity",
        prefix="infinity",
        path="/dashboards/infinity",
        name="Infinity",
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Infinity", path="/dashboards/infinity", order=10,
        exc=_exc,
    )
