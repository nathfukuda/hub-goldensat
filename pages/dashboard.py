"""Fallback dinâmico para operações SEM página dedicada.

Operações com página própria (JSL, Tags, Infinity, Parada Segura) usam
rota estática registrada com `order` menor (=10). No roteador do Dash
(`_path_to_page`), o registro de menor `order` é avaliado primeiro, então
a rota estática tem precedência sobre o `path_template` abaixo (order=100)
— por isso NÃO há mais delegação manual via import_module: este módulo só
atende ids genéricos (operações criadas pelo admin em operacoes.json).

IDs/callbacks usam o prefixo "dashboard-" e não colidem com os prefixos
das páginas dedicadas. make_operacao_page() chama dash.register_page
internamente; `dynamic=True` resolve o dashboard_id da URL em runtime e
`custom=True` monta KPIs/gráficos a partir da config declarativa da
operação (data/metricas.py). `ocultar_seletor_graficos=True`: o seletor
'Gráficos exibidos' fica oculto — o cliente vê o conjunto padrão
configurado pelo admin em /admin/operacoes, sem poder alterná-lo na tela.
"""

from pages.base_operacao import fallback_operacao, make_operacao_page

# Fallback dinâmico — atende TODAS as operações custom que não têm shim
# próprio. Por isso este try/except é o mais importante: se ele quebrar,
# todo dashboard genérico fica fora do ar (operações com shim dedicado,
# como JSL/Tags/Infinity, seguem funcionando porque têm rota estática
# com `order` menor).
try:
    layout = make_operacao_page(
        __name__,
        prefix="dashboard",
        path_template="/dashboards/<dashboard_id>",
        name="Dashboard",
        order=100,
        dynamic=True,
        custom=True,
        ocultar_seletor_graficos=True,
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Dashboard", path_template="/dashboards/<dashboard_id>",
        order=100, exc=_exc,
    )


