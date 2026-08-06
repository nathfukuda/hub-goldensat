"""Gera o guia dos dashboards do Carrefour em PDF (multipágina, formatado).

Contraparte em PDF de docs/carrefour_dashboards.md — mesmo conteúdo, para
apresentar ao cliente/gestão. Usa reportlab/Platypus (fluxo de texto, tabelas
e quebra de página automáticos), com a identidade azul do Carrefour.

Uso:  python scripts/gerar_pdf_carrefour_dashboards.py
Saída: docs/carrefour_dashboards.pdf
"""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, ListFlowable,
    ListItem, HRFlowable, KeepTogether,
)

AZUL = HexColor("#004E9F")       # Carrefour — títulos/cabeçalhos
AZUL_D = HexColor("#00346B")     # variação escura
VERM = HexColor("#E30613")       # acento (risco)
GRAF = HexColor("#212529")
MUT = HexColor("#6C757D")
LINHA = HexColor("#DEE2E6")
BG = HexColor("#EAF1F9")         # azul bem claro (fundo de célula)

OUT = Path(__file__).resolve().parents[1] / "docs" / "carrefour_dashboards.pdf"

ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontName="Helvetica-Bold",
                    fontSize=14.5, textColor=AZUL, spaceBefore=16, spaceAfter=5, leading=17)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold",
                    fontSize=11, textColor=AZUL_D, spaceBefore=11, spaceAfter=3, leading=13)
BODY = ParagraphStyle("BODY", parent=ss["BodyText"], fontName="Helvetica",
                      fontSize=9.5, textColor=GRAF, leading=13.5, alignment=TA_LEFT, spaceAfter=3)
BULLET = ParagraphStyle("BULLET", parent=BODY, leftIndent=6, spaceAfter=1)
CELL = ParagraphStyle("CELL", parent=BODY, fontSize=8.5, leading=11, spaceAfter=0)
CELLH = ParagraphStyle("CELLH", parent=CELL, fontName="Helvetica-Bold", textColor=white)
NOTE = ParagraphStyle("NOTE", parent=BODY, fontSize=8.5, textColor=MUT, leading=11.5)


def p(txt, style=BODY):
    return Paragraph(txt, style)


def bullets(itens):
    return ListFlowable(
        [ListItem(p(t, BULLET), value="•", leftIndent=12) for t in itens],
        bulletType="bullet", start="•", leftIndent=10, spaceBefore=1, spaceAfter=5,
    )


def tabela(header, linhas, larguras):
    dados = [[p(c, CELLH) for c in header]] + [[p(c, CELL) for c in ln] for ln in linhas]
    t = Table(dados, colWidths=[w * cm for w in larguras], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, BG]),
        ("GRID", (0, 0), (-1, -1), 0.5, LINHA),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def grafico(titulo, mostra, calculo, ler, ressalva=None):
    """Bloco de um gráfico: título + linhas rotuladas (mantido junto na página)."""
    linhas = [
        p(f"<b>O que mostra:</b> {mostra}", BULLET),
        p(f"<b>Como é calculado:</b> {calculo}", BULLET),
        p(f"<b>Como ler:</b> {ler}", BULLET),
    ]
    if ressalva:
        linhas.append(p(f"<b>Atenção:</b> {ressalva}", BULLET))
    return KeepTogether([p(titulo, H2)] + linhas)


def build():
    story = []

    # ---- Capa / cabeçalho ----
    faixa = Table([[p("Hub Carrefour", ParagraphStyle(
        "T", fontName="Helvetica-Bold", fontSize=22, textColor=white, leading=25))]],
        colWidths=[17 * cm])
    faixa.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), AZUL),
        ("TOPPADDING", (0, 0), (-1, -1), 14), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
    ]))
    sub = Table([[p("Guia dos Dashboards — o que cada gráfico mostra e como ler", ParagraphStyle(
        "S", fontName="Helvetica", fontSize=11, textColor=white, leading=13))]],
        colWidths=[17 * cm])
    sub.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), AZUL_D),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story += [faixa, sub, Spacer(1, 8)]
    story.append(p("Página no Hub: <b>/dashboards/carrefour</b> &nbsp;·&nbsp; "
                   "Operação de acionamentos (RJ/SP) + frota rastreada.", NOTE))
    story.append(HRFlowable(width="100%", thickness=1, color=LINHA, spaceBefore=6, spaceAfter=2))

    # ---- 1. Origem dos dados ----
    story.append(p("1. Origem dos dados", H1))
    story.append(p("A operação tem duas bases, geradas pelo ETL a partir dos Excel crus "
                   "(pasta Desktop\\Carrefour):", BODY))
    story.append(tabela(
        ["Base", "Arquivo gerado", "Conteúdo", "Linhas"],
        [["Acionamentos", "data/raw/carrefour.csv",
          "1 linha = 1 acionamento (RJ 2025/2026 + SP): origem/destino, horários, SLA e km", "1.147"],
         ["Rastreadores", "data/raw/carrefour_iscas.csv",
          "1 linha = 1 rastreador da frota (fonte RASTREADOR), com GPS real", "25"]],
        [2.6, 4.2, 8.2, 1.5]))
    story.append(Spacer(1, 4))
    story.append(bullets([
        "<b>Período dos acionamentos:</b> 01/10/2025 a 18/07/2026.",
        "<b>Reprocessar</b> (quando os Excel mudarem): rodar <b>python scripts/etl_carrefour.py</b>.",
        "<b>SLA:</b> diferença entre o horário de solicitação e o de início do acompanhamento, "
        "em minutos — é o tempo de resposta do acionamento.",
        "<b>Coordenadas dos rastreadores:</b> vieram sem a vírgula decimal; o ETL normaliza para a faixa do Brasil.",
        "Todos os gráficos respeitam os filtros do topo (<b>operação SP/RJ</b> e <b>período/datas/dias</b>) — ao trocar, tudo recalcula.",
    ]))
    story.append(p("Obs.: a base de dispositivos também tem um lote de <b>iscas</b> (Carrefour Novo), "
                   "hoje <b>fora da visão do cliente</b> (o código existe, mas a aba foi removida).", NOTE))

    # ---- 2. Seletor de operação (UF) ----
    story.append(p("2. Seletor de operação (SP / RJ)", H1))
    story.append(p("No topo da página há um seletor <b>Todos / Rio de Janeiro (RJ) / São Paulo (SP)</b> "
                   "que recorta TUDO de uma vez — acionamentos e rastreadores, em todas as abas.", BODY))
    story.append(bullets([
        "<b>Acionamentos</b> são filtrados pela coluna de UF; <b>rastreadores</b>, pela UF extraída do endereço do GPS.",
        "Distribuição: <b>RJ 1.127 acionamentos</b> · <b>SP 20</b>. Em SP o volume é pequeno (os gráficos ficam esparsos).",
        "Em <b>Todos</b> nada é perdido; em RJ/SP você vê só a fatia daquele estado.",
    ]))

    # ---- 3. KPIs ----
    story.append(p("3. KPIs (cartões no topo)", H1))
    story.append(p("Aba Acionamentos — Operação", H2))
    story.append(tabela(
        ["KPI", "O que é", "Como é calculado"],
        [["Acionamentos", "Total de acionamentos no período", "Contagem de linhas"],
         ["Rotas distintas", "Combinações origem→destino diferentes", "Nº de pares (origem, destino) únicos"],
         ["Regiões (destinos)", "Destinos diferentes", "Destinos únicos"],
         ["Motoristas", "Motoristas que atuaram", "Motoristas únicos"],
         ["Km total", "Quilometragem somada", "Soma de km_total"],
         ["Dias operados", "Dias com acionamento", "Datas únicas"]],
        [3.2, 6.4, 6.9]))
    story.append(Spacer(1, 4))
    story.append(p("Aba Acionamentos — SLA", H2))
    story.append(tabela(
        ["KPI", "O que é", "Como é calculado"],
        [["SLA médio (solic.→início)", "Tempo médio de resposta",
          "Média do SLA. Cor: verde ≤ 45 min, âmbar ≤ 90, vermelho acima"],
         ["Acionamentos rápidos (≤ 30 min)", "% que começaram em até 30 min", "Proporção de SLA ≤ 30 min"]],
        [3.2, 6.4, 6.9]))
    story.append(Spacer(1, 4))
    story.append(p("Aba Rastreadores", H2))
    story.append(tabela(
        ["KPI", "O que é", "Como é calculado"],
        [["Rastreadores no GRID", "Tamanho da frota rastreada", "Contagem de dispositivos (fonte RASTREADOR)"],
         ["Reportando (≤ 7 dias)", "Rastreadores com GPS recente", "Último GPS há 7 dias ou menos"],
         ["Paradas (> 30 dias)", "Rastreadores silenciosos", "Último GPS há mais de 30 dias"],
         ["Acionamentos com rastreador", "Acionamentos cujo veículo tem rastreador", "Cruzamento por placa"]],
        [3.6, 6.2, 6.7]))

    # ---- 4. Dashboard acionamentos ----
    story.append(p("4. Dashboard acionamentos", H1))
    story.append(grafico(
        "4.1 Acionamentos por mês",
        "o volume de acionamentos em cada mês do período.",
        "agrupa os acionamentos por mês (coluna data) e conta.",
        "cada barra é um mês; a soma de todas as barras = total de acionamentos.",
        "o último mês pode estar em aberto (dados até certo dia) — ao explicar, lembrar que "
        "uma queda no mês corrente não significa necessariamente redução real da operação."))
    story.append(grafico(
        "4.2 SLA de acionamento (solic. → início)",
        "a distribuição do tempo de resposta em faixas.",
        "classifica cada acionamento pelo SLA em ≤ 30 / 31–60 / 61–120 / &gt; 120 min.",
        "semáforo — verde/verde-claro é rápido, âmbar é atenção, vermelho é lento (&gt; 120 min). "
        "Quanto mais massa à esquerda, melhor."))
    story.append(grafico(
        "4.3 Rotas mais perigosas (origem → destino)",
        "as rotas com mais acionamentos — proxy de rota mais arriscada.",
        "conta acionamentos por par origem→destino e mostra o top 12.",
        "barras horizontais, maior no topo; quanto mais vermelha, mais acionamentos (mais risco).",
        "a origem é quase sempre \"CD CARREFOUR\" (o centro de distribuição), então a rota "
        "é essencialmente definida pelo destino."))
    story.append(grafico(
        "4.4 Regiões mais acionadas (destino)",
        "os destinos com mais acionamentos — \"onde você mais teve acionamentos\".",
        "conta acionamentos por destino, top 12.",
        "barras horizontais, maior no topo. Mesmo dado do 4.3, focado no destino (rótulo mais limpo)."))
    story.append(grafico(
        "4.5 SLA médio por mês (tempo de resposta)",
        "a evolução do tempo médio de resposta mês a mês.",
        "média do SLA por mês.",
        "a linha pontilhada verde é o alvo de 45 min; pontos acima estão fora do alvo. "
        "Serve pra ver tendência (melhora/piora)."))
    story.append(grafico(
        "4.6 Duração do acompanhamento (início → fim)",
        "a distribuição de quanto tempo a operação fica em campo por acionamento, em faixas.",
        "duração = horário final − horário inicial; classifica em Até 1h / 1–2h / 2–3h / Mais de 3h.",
        "a maioria fica entre 1–2h (504) e 2–3h (382) — ~77% dos acompanhamentos duram de 1 a 3 horas.",
        "sem semáforo: acompanhamento mais longo não é necessariamente pior (depende da rota)."))
    story.append(grafico(
        "4.7 Acionamentos por horário do dia",
        "em que horas do dia a demanda de acionamentos se concentra.",
        "usa a hora da solicitação (H. Solic.) e conta os acionamentos por hora (05h, 06h…).",
        "há um pico forte às 6h e a manhã concentra ~77% dos acionamentos, com leve retomada à tarde. "
        "Fácil de explicar e útil pra dimensionar turno."))
    story.append(grafico(
        "4.8 Agentes com mais acionamentos",
        "os agentes que mais atenderam acionamentos.",
        "conta acionamentos por agente, top 12.",
        "barras horizontais, maior no topo. Útil pra ver a distribuição de carga entre agentes."))

    # ---- 5. Dashboard rastreadores ----
    story.append(p("5. Dashboard rastreadores (frota)", H1))
    story.append(grafico(
        "5.1 Rotas que mais rodam com rastreador",
        "as rotas cujo veículo tem rastreador instalado.",
        "cruza a placa do motorista do acionamento com as placas dos rastreadores; dos que batem, "
        "conta por rota (top 12). Cobertura: ~711 dos 1.147 acionamentos.",
        "barras horizontais — mostra onde o rastreamento está de fato presente."))
    story.append(grafico(
        "5.2 Cobertura de rastreador por mês",
        "o % de acionamentos com veículo rastreado a cada mês — adoção do rastreamento no tempo.",
        "por mês, divide os acionamentos cujo veículo tem rastreador (placa bate) pelo total do mês.",
        "começou em ~78%, caiu ao fundo em fev/mar (~38%) e recuperou até ~79% em julho."))
    story.append(grafico(
        "5.3 Rastreadores mais acionados",
        "os veículos da frota que mais trabalham.",
        "conta, por placa de rastreador, quantos acionamentos aquele veículo acompanhou (top 12).",
        "cada barra é um veículo (placa); o número é quantos acionamentos ele fez. "
        "Ex.: FED-3840 (82), TTW1D09 (79) lideram — os veículos-chave da operação."))
    story.append(grafico(
        "5.4 Mapa de calor — concentração geográfica da frota",
        "onde a frota se concentra geograficamente (mapa de calor).",
        "densidade sobre o GPS real dos rastreadores (carto-positron).",
        "manchas vermelhas = maior concentração (o Rio de Janeiro se destaca); marcadores = cada dispositivo. "
        "Fica no fim da aba Rastreadores e também é uma tela da Visualização."))

    # ---- 6. Abas ----
    story.append(p("6. Abas da página", H1))
    story.append(tabela(
        ["Aba", "Para quê"],
        [["Dashboards acionamentos", "KPIs de volume/SLA + os gráficos de acionamentos (seção 4)."],
         ["Dashboard rastreadores", "KPIs da frota + rotas/cobertura/mais acionados + mapa (seção 5)."],
         ["Visualização", "Modo TV/telão: telas rotativas em tela cheia (acionamentos + rastreadores + mapa), "
          "cada uma rotulada com o dashboard exibido. Setas ←/→ trocam a tela, espaço pausa, Esc sai."],
         ["Dados", "Tabela dos acionamentos (ordenável e filtrável), para conferência linha a linha."]],
        [3.6, 12.9]))

    # ---- 7. Recursos da página ----
    story.append(p("7. Recursos da página", H1))
    story.append(bullets([
        "<b>Filtros (topo):</b> operação SP/RJ + período/datas/dias da semana — recortam tudo de uma vez.",
        "<b>Foco ao clicar (cross-filter):</b> na aba Acionamentos, clicar numa barra (mês, faixa de SLA, "
        "rota, destino, hora, agente) recorta o painel inteiro para aquele valor; um chip \"Foco: … ✕\" "
        "aparece no topo — clique nele (ou na mesma barra) para limpar.",
        "<b>Exportar Excel:</b> o botão na barra de filtros baixa os acionamentos JÁ filtrados em .xlsx.",
        "<b>Visualização (telão):</b> tela cheia rotativa, cada tela rotulada com o dashboard exibido.",
    ]))

    # ---- 8. Ressalvas ----
    story.append(p("8. Ressalvas e pendências", H1))
    story.append(bullets([
        "<b>Origem = CD:</b> 1.114 dos 1.147 acionamentos partem do \"CD CARREFOUR\", então rota ≈ destino.",
        "<b>Mapa via GPS da frota:</b> a concentração geográfica vem do GPS dos rastreadores, não das coordenadas dos acionamentos.",
        "<b>De-para de local pendente:</b> para levar as regiões dos acionamentos ao mapa, é preciso "
        "mapear os códigos de destino (CAL, VVS, HMC…) para cidade/bairro.",
        "<b>SP com pouco dado:</b> só 20 acionamentos — no filtro SP os gráficos ficam esparsos.",
        "<b>Iscas fora:</b> o lote de iscas (Carrefour Novo) foi tirado da visão do cliente; o código segue no arquivo.",
        "<b>Banco:</b> hoje lê CSVs; o star schema (models.py) já prevê a migração para banco sem mudar os dashboards.",
    ]))

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(LINHA)
        canvas.setLineWidth(0.6)
        canvas.line(1.8 * cm, 1.2 * cm, A4[0] - 1.8 * cm, 1.2 * cm)
        canvas.setFillColor(MUT)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(1.8 * cm, 0.85 * cm, "Hub GoldenSat · Carrefour · Guia dos Dashboards")
        canvas.drawRightString(A4[0] - 1.8 * cm, 0.85 * cm, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(OUT), pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.6 * cm, bottomMargin=1.6 * cm,
        title="Hub Carrefour — Guia dos Dashboards", author="GoldenSat")
    doc.build(story, onFirstPage=rodape, onLaterPages=rodape)
    print("PDF gerado:", OUT)


if __name__ == "__main__":
    build()
