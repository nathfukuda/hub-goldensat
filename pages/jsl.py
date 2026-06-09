"""Operação JSL — shim de rota.

A JSL é, hoje, uma operação declarativa como as demais: título, KPIs e
gráficos vêm da config persistida em data/operacoes.json (motor em
data/metricas.py). Este arquivo existe só para:

- fixar a rota ESTÁTICA `/dashboards/jsl` (order=10 tem precedência sobre
  a rota dinâmica `/dashboards/<id>` de pages/dashboard.py);
- ligar o filtro de placas, que por enquanto é exclusivo da JSL (as
  outras operações custom não têm esse seletor).

Nenhuma lógica específica da JSL vive mais aqui — editar KPIs/gráficos é
feito pela UI em /admin/operacoes, igual a qualquer operação.

make_operacao_page() chama dash.register_page internamente (a string
"register_page" precisa aparecer neste arquivo para o scanner de páginas
do Dash importá-lo — ver dash/_pages.py).
"""

from pages.base_operacao import fallback_operacao, make_operacao_page

# O try/except aqui isola a JSL: se algo no setup desta operação quebrar,
# as demais (Tags, Infinity, Parada Segura, Rastreadores, dashboards
# custom) continuam subindo. Sem o wrap, qualquer erro neste módulo
# derrubaria o app inteiro no boot — ver pages/base_operacao.py:fallback_operacao.
try:
    layout = make_operacao_page(
        __name__,
        dashboard_id="jsl",
        prefix="jsl",
        path="/dashboards/jsl",
        name="JSL",
        order=10,
        custom=True,
        filtro_placas=True,
        # JSL mantém o comportamento antigo de gráficos fixos: o seletor
        # "Gráficos exibidos" fica oculto (mas presente, para os callbacks
        # renderizarem o conjunto padrão — os 5 gráficos).
        ocultar_seletor_graficos=True,
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="JSL", path="/dashboards/jsl", order=10, exc=_exc,
    )
