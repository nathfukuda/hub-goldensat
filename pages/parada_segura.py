"""Página da operação Parada Segura (genérica) — tabela da fonte configurada.

Rota estática /dashboards/parada-segura; IDs/callbacks com prefixo "psegura-".
make_operacao_page() chama dash.register_page internamente.
"""

from pages.base_operacao import fallback_operacao, make_operacao_page

# Erros aqui ficam isolados à Parada Segura — ver
# pages/base_operacao.py:fallback_operacao.
try:
    layout = make_operacao_page(
        __name__,
        dashboard_id="parada-segura",
        prefix="psegura",
        path="/dashboards/parada-segura",
        name="Parada Segura",
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Parada Segura", path="/dashboards/parada-segura",
        order=10, exc=_exc,
    )
