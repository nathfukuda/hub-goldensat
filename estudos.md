O que é o dash?
é construído sobre Ploty.js, React e Flask, conecta elementos modernos de UI como dropodwons, sliders e gráficos diretamente ao código Python. Na prática só escreve em Python e o Dash cuida de todo o JavaScript e HTML por baixo dos panos.

Conceitos Fundamentais
O Dash tem 3 pilares que precisa dominar:

1. Layout - o que aparece na tela
O layout é uma árvore de componentes Python que representa o HTML da página. Usando dois módulos principais: 

from dash import Dash, html, dcc

html -> equivale às tags HTML (<div>, <h1>, <p>...)
dcc -> Dash Core Compompnents: componentes interativos prontos (gráficos, dropdwons, sliders, date pinckers...)

2. Callbacks - a interatividade (reatividade)
São funcções Python decoradas que reagem a mundanças nos componetes. 
# Exemplo
from dash import Input, Output, callback
import plotly.express as px
import pandas as pd

@callback(
    Output("grafico-vendas", "figure"),  # o que vai ser atualizado
    Input("filtro-ano", "value")          # o que dispara a atualização
)
def atualizar_grafico(ano_selecionado):
    df_filtrado = df[df["ano"] == ano_selecionado]
    fig = px.bar(df_filtrado, x="mes", y="vendas", title=f"Vendas {ano_selecionado}")
    return fig

# Explicação
Output = componente que muda
Input = p que o usuário mexeu
A função recebe os valores dos inputs e retorna os novos valores dos outputs.

3. Plotly express - os gráficos 

# Exemplo
import plotly.express as px

# Gráfico de linha
fig = px.line(df, x="data", y="receita", title="Receita Mensal")

# Gráfico de barras
fig = px.bar(df, x="produto", y="quantidade", color="categoria")

# Scatter plot
fig = px.scatter(df, x="custo", y="lucro", size="volume", hover_name="produto")
Todos retornam um objeto figure que você passa para dcc.Graph(figure=fig).