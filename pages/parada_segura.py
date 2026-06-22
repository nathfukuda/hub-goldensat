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
        # KPIs e gráficos vêm da config declarativa em operacoes.json
        # (data/metricas.py) — sem código por gráfico.
        custom=True,
        # Coluna de data exposta pelo db_configs.json (já em horário local,
        # dd/mm/yyyy HH:MM). Habilita o filtro de período/dia da semana.
        date_col="Data/Hora",
        # Abre mostrando todo o histórico (como o "Período de análise" do BI)
        # — assim os KPIs batem com os da Home, que somam o período todo.
        periodo_default="tudo",
        # Filtro de Embarcador (como o dropdown EMBARCADOR do BI).
        filtro_entidade_coluna="Embarcador",
        filtro_entidade_label="Embarcador",
        # Filtro de Posto (recorta os dados pela coluna "Posto").
        filtro_secundario_coluna="Posto",
        filtro_secundario_label="Posto",
        # PDF com 1 gráfico por linha em largura cheia (maiores) — as barras
        # horizontais e a rosca ficam pequenas demais no 2-up.
        pdf_figuras_por_linha=1,
        # Seletor "Gráficos exibidos" junto dos demais filtros, não no topo
        # da área de gráficos.
        seletor_graficos_em_filtros=True,
        # "Atualizar agora" chama a API de verdade (ingestão sob demanda) e
        # traz os dados frescos na hora, em vez de só reler o que a última
        # ingestão agendada (3h) gravou.
        ingerir_ao_atualizar=True,
    )
except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Parada Segura", path="/dashboards/parada-segura",
        order=10, exc=_exc,
    )
