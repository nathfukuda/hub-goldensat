"""Operação "Waker · Análise Individual" — shim de rota.

Relatório 07: drill-down de risco por motorista. Lê a MESMA tabela do painel
de Motoristas (`waker_motoristas`, via db_config `api_waker_motorista_individual`),
mas com um SELETOR DE MOTORISTA — escolher um motorista filtra o df pra aquela
linha, e os KPIs/gráficos declarativos (data/metricas.py) passam a refletir só
ele. Sem seleção, mostra o agregado.

Precisa de página própria (e não a rota dinâmica /dashboards/<id>) porque o
filtro de entidade é um parâmetro de CÓDIGO da factory — os callbacks são
registrados uma vez com os inputs fixos, então o seletor de motorista entra
via `filtro_entidade_coluna` aqui, com prefixo próprio "waker-ind". Mesma
mecânica do filtro de placas da JSL (pages/jsl.py), só que pela coluna
`motorista_nome`.

Drill-down em DOIS níveis: filtro de **Cliente** (filtro auxiliar, coluna
`nome_fantasia`) → ao escolher um cliente, o callback abaixo restringe o seletor
de **Motorista** (filtro_entidade, coluna `motorista_nome`) aos motoristas
daquele cliente e seleciona todos (= painel mostra o agregado do cliente). O
filtro de Cliente não toca nos dados direto; quem filtra é o de Motorista.

Rota ESTÁTICA com order=10 tem precedência sobre o /dashboards/<id> dinâmico.
make_operacao_page() chama dash.register_page internamente (a string
"register_page" precisa aparecer no arquivo p/ o scanner de páginas do Dash).
"""

from dash import Input, Output, callback

from data import page_data
from pages.base_operacao import fallback_operacao, make_operacao_page

_PATH = "/dashboards/waker-motorista-individual"
_DASHBOARD_ID = "waker-motorista-individual"

try:
    layout = make_operacao_page(
        __name__,
        dashboard_id=_DASHBOARD_ID,
        prefix="waker-ind",
        path=_PATH,
        name="Waker Análise Individual",
        order=10,
        custom=True,
        filtro_entidade_coluna="motorista_nome",
        filtro_entidade_label="Motorista",
        # Filtro de nível mais alto: Cliente (empresa). Só restringe o seletor
        # de Motorista via _restringir_motoristas — não filtra os dados direto.
        filtro_aux_coluna="nome_fantasia",
        filtro_aux_label="Cliente",
        # Conjunto de gráficos fixo (perfil do motorista) — sem o seletor de
        # "Gráficos exibidos" na tela, como nas demais operações do grupo.
        ocultar_seletor_graficos=True,
    )

    @callback(
        Output("waker-ind-placas", "options"),
        Output("waker-ind-placas", "value"),
        Input("waker-ind-filtro-aux", "value"),
        prevent_initial_call=True,
    )
    def _restringir_motoristas(clientes):
        """Cliente escolhido → opções de Motorista = só os daquele cliente, e
        seleciona TODOS (painel mostra o agregado do cliente; o usuário pode
        então afunilar pra um motorista). Sem cliente → todos os motoristas,
        seleção vazia (= sem filtro)."""
        df = page_data.carregar_dados(_DASHBOARD_ID)
        if df is None or "motorista_nome" not in df.columns:
            return [], []
        base = df
        if clientes and "nome_fantasia" in df.columns:
            alvo = [str(c) for c in clientes]
            base = df[df["nome_fantasia"].astype(str).isin(alvo)]
        nomes = sorted(base["motorista_nome"].dropna().astype(str).unique())
        opcoes = [{"label": n, "value": n} for n in nomes]
        return opcoes, (nomes if clientes else [])

except Exception as _exc:
    layout = fallback_operacao(
        __name__, name="Waker Análise Individual", path=_PATH, order=10, exc=_exc,
    )
