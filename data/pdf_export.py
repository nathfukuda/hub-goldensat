import getpass
import os
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from PIL import Image as PILImage
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from data.schema import KPI, Dashboard


ROOT = Path(__file__).resolve().parent.parent
LOGO_GOLDENSAT = ROOT / "assets" / "logo.png"
WATERMARK_OPACIDADE = 0.10
WATERMARK_TAMANHO_CM = 14


def _watermark_image_reader() -> ImageReader | None:
    """Carrega o logo Goldensat com opacidade reduzida (alpha channel scaled)."""
    if not LOGO_GOLDENSAT.exists():
        return None
    img = PILImage.open(LOGO_GOLDENSAT).convert("RGBA")
    alpha = img.split()[3].point(lambda p: int(p * WATERMARK_OPACIDADE))
    img.putalpha(alpha)
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


_WATERMARK_CACHE: ImageReader | None = None


def _draw_watermark(canvas_obj, _doc):
    global _WATERMARK_CACHE
    if _WATERMARK_CACHE is None:
        _WATERMARK_CACHE = _watermark_image_reader()
    if _WATERMARK_CACHE is None:
        return

    page_w, page_h = A4
    size = WATERMARK_TAMANHO_CM * cm
    x = (page_w - size) / 2
    y = (page_h - size) / 2
    canvas_obj.saveState()
    canvas_obj.drawImage(
        _WATERMARK_CACHE,
        x, y,
        width=size, height=size,
        preserveAspectRatio=True,
        mask="auto",
    )
    canvas_obj.restoreState()


def _draw_footer(canvas_obj, _doc, texto: str):
    page_w, _page_h = A4
    canvas_obj.saveState()
    canvas_obj.setStrokeColor(HexColor("#DEE2E6"))
    canvas_obj.setLineWidth(0.5)
    canvas_obj.line(1.5 * cm, 1.3 * cm, page_w - 1.5 * cm, 1.3 * cm)
    canvas_obj.setFont("Helvetica", 8)
    canvas_obj.setFillColor(HexColor("#6C757D"))
    canvas_obj.drawCentredString(page_w / 2, 0.8 * cm, texto)
    canvas_obj.restoreState()


def _draw_pagina_header(canvas_obj, dashboard: Dashboard, periodo):
    """Header repetido em TODA página: nome da operação à esquerda, período
    à direita, linha fina na cor da operação separando do conteúdo. Sem o
    logo (que já aparece na capa) — header de página é só orientação."""
    page_w, page_h = A4
    cor = HexColor(dashboard.cor) if dashboard.cor else HexColor("#F5C518")
    margem_x = 1.5 * cm
    y_linha = page_h - 1.0 * cm
    y_texto = page_h - 0.7 * cm

    canvas_obj.saveState()
    canvas_obj.setStrokeColor(cor)
    canvas_obj.setLineWidth(1.2)
    canvas_obj.line(margem_x, y_linha, page_w - margem_x, y_linha)

    canvas_obj.setFont("Helvetica-Bold", 8)
    canvas_obj.setFillColor(HexColor("#212529"))
    canvas_obj.drawString(margem_x, y_texto, dashboard.titulo.upper())

    if periodo:
        inicio, fim = periodo
        per_txt = f"{inicio.strftime('%d/%m/%Y')} — {fim.strftime('%d/%m/%Y')}"
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(HexColor("#6C757D"))
        canvas_obj.drawRightString(page_w - margem_x, y_texto, per_txt)
    canvas_obj.restoreState()


def _draw_pagina_numero(canvas_obj, atual: int, total: int):
    """Número da página no canto direito do footer, em TODAS as páginas.
    Forma 'X / Y' (compacto, padrão de relatórios)."""
    page_w, _page_h = A4
    canvas_obj.saveState()
    canvas_obj.setFont("Helvetica", 7)
    canvas_obj.setFillColor(HexColor("#6C757D"))
    canvas_obj.drawRightString(page_w - 1.5 * cm, 0.5 * cm, f"{atual} / {total}")
    canvas_obj.restoreState()


def _get_user() -> str:
    return os.environ.get("HUB_USER") or getpass.getuser()


def _make_canvas_relatorio(dashboard: Dashboard, periodo, footer_text: str):
    """Canvas que post-processa as páginas pra desenhar:
    - header (operação + período) em TODAS as páginas
    - número da página (X/Y) em TODAS as páginas
    - footer com metadados (gerado por/em) só na ÚLTIMA

    Padrão: durante o build, showPage só *empilha* o estado de cada
    página. Em save(), conhece o total e pode marcar última e desenhar
    X de Y."""

    class _Canvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._paginas_salvas = []

        def showPage(self):
            self._paginas_salvas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas_salvas)
            for i, state in enumerate(self._paginas_salvas):
                self.__dict__.update(state)
                # Header só a partir da 2ª página — a capa tem o próprio
                # _header(dashboard) com logo e linha amarela, repetir é ruído.
                if i > 0:
                    _draw_pagina_header(self, dashboard, periodo)
                _draw_pagina_numero(self, i + 1, total)
                if i == total - 1:
                    _draw_footer(self, None, footer_text)
                Canvas.showPage(self)
            Canvas.save(self)

    return _Canvas


def _figure_to_image(fig: go.Figure, width: int = 720, height: int = 360) -> BytesIO:
    fig = go.Figure(fig)
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    png_bytes = fig.to_image(format="png", width=width, height=height, scale=2)
    return BytesIO(png_bytes)


def _path_logo_cliente(dashboard: Dashboard) -> Path | None:
    if not dashboard.logo:
        return None
    rel = dashboard.logo.lstrip("/")
    caminho = ROOT / rel
    return caminho if caminho.exists() else None


def _header(dashboard: Dashboard) -> Table:
    """Linha de topo: logo do cliente à esquerda (Goldensat é watermark no fundo)."""
    cliente_path = _path_logo_cliente(dashboard)

    cliente = (
        Image(str(cliente_path), width=2.5 * cm, height=2.5 * cm)
        if cliente_path
        else Paragraph(dashboard.titulo, _estilo("h2"))
    )

    tabela = Table(
        [[cliente, ""]],
        colWidths=[3 * cm, "*"],
    )
    tabela.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LINEBELOW", (0, 0), (-1, -1), 1.2, HexColor("#F5C518")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return tabela


_styles = getSampleStyleSheet()


def _estilo(nome: str) -> ParagraphStyle:
    if nome == "titulo":
        return ParagraphStyle(
            "titulo",
            parent=_styles["Heading1"],
            fontSize=22,
            textColor=HexColor("#212529"),
            spaceAfter=4,
        )
    if nome == "subtitulo":
        return ParagraphStyle(
            "subtitulo",
            parent=_styles["Normal"],
            fontSize=11,
            textColor=HexColor("#6C757D"),
            spaceAfter=2,
        )
    if nome == "h2":
        return ParagraphStyle(
            "h2",
            parent=_styles["Heading2"],
            fontSize=14,
            textColor=HexColor("#212529"),
            spaceAfter=8,
        )
    if nome == "h3":
        return ParagraphStyle(
            "h3",
            parent=_styles["Heading3"],
            fontSize=12,
            textColor=HexColor("#212529"),
            spaceBefore=12,
            spaceAfter=4,
        )
    if nome == "meta":
        return ParagraphStyle(
            "meta",
            parent=_styles["Normal"],
            fontSize=9,
            textColor=HexColor("#6C757D"),
        )
    if nome == "kpi-label":
        return ParagraphStyle(
            "kpi-label",
            parent=_styles["Normal"],
            fontSize=7,
            textColor=HexColor("#6C757D"),
            leading=9,
            spaceAfter=2,
        )
    if nome == "kpi-valor":
        return ParagraphStyle(
            "kpi-valor",
            parent=_styles["Normal"],
            fontSize=22,
            leading=24,
            textColor=HexColor("#212529"),
        )
    return _styles["Normal"]


def _tint(hex_color: str, factor: float = 0.07) -> HexColor:
    """Mistura a cor com branco para criar um tom suave (background)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r = int(r * factor + 255 * (1 - factor))
    g = int(g * factor + 255 * (1 - factor))
    b = int(b * factor + 255 * (1 - factor))
    return HexColor(f"#{r:02X}{g:02X}{b:02X}")


# Largura útil da página (A4 retrato − margens de 1,5 cm de
# gerar_pdf_dashboard). Usada para dar colunas EXPLÍCITAS e iguais aos
# KPIs — `colWidths="*"` (string) não distribui em N colunas iguais e os
# cards estouravam/quebravam a linha.
_LARGURA_KPIS = A4[0] - 3 * cm


def _kpi_dims(total: int) -> dict:
    """Tamanhos do card conforme a qtde de KPIs na linha. Todos ficam na
    MESMA linha; quanto mais KPIs, menor a fonte do valor e os paddings,
    pra caber legível no A4 retrato sem o valor estourar. <=4 mantém o
    tamanho original (ops como JSL/Tags ficam idênticas)."""
    if total <= 4:
        return dict(valor=22, leading=24, label=7, lbl_lead=9,
                    lp=12, rp=10, tb=10)
    if total <= 6:
        return dict(valor=16, leading=18, label=6.5, lbl_lead=8,
                    lp=8, rp=6, tb=7)
    return dict(valor=13, leading=15, label=6, lbl_lead=7,
                lp=6, rp=5, tb=6)


def _fonte_que_cabe(texto: str, fonte_max: float, largura_disponivel: float, fonte_min: float = 6) -> float:
    """Maior fontsize Helvetica-Bold em que `texto` cabe em `largura_disponivel` (em pt).
    Reduz em passos de 0.5pt; nunca abaixo de fonte_min."""
    f = fonte_max
    while f > fonte_min:
        if pdfmetrics.stringWidth(texto, "Helvetica-Bold", f) <= largura_disponivel:
            return f
        f -= 0.5
    return fonte_min


def _kpi_card(
    kpi: KPI,
    total: int = 1,
    largura: float | None = None,
    valor_fs: float | None = None,
    label_2linhas: bool | None = None,
) -> Table:
    """Card de KPI: faixa lateral colorida + fundo tinted + label + valor.
    `total` = nº de KPIs na linha → escala fonte/padding. `largura` =
    largura fixa do card (em pt) para o reportlab montar N colunas iguais
    numa linha só (sem isso, `colWidths="*"` deixa o card largo demais).
    `valor_fs` = fonte FIXA do valor (em pt). Quando passada, sobrescreve
    o padrão de `_kpi_dims`. Usada pra uniformizar a fonte do valor entre
    todos os cards da linha (senão "443" fica 22pt e "26/05/2026 12:41"
    fica 9pt no card ao lado — visualmente desequilibrado)."""
    cor_hex = kpi.cor or "#F5C518"
    cor = HexColor(cor_hex)
    bg = _tint(cor_hex, factor=0.06)
    d = _kpi_dims(total)

    valor_str = str(kpi.valor)
    if valor_fs is None:
        valor_fs = d["valor"]
    valor_ld = valor_fs + 2

    estilo_label = ParagraphStyle(
        "kpi-label-dyn", parent=_styles["Normal"],
        fontSize=d["label"], leading=d["lbl_lead"],
        textColor=HexColor("#6C757D"), spaceAfter=2,
    )
    estilo_valor = ParagraphStyle(
        "kpi-valor-dyn", parent=_styles["Normal"],
        fontSize=valor_fs, leading=valor_ld,
        textColor=HexColor("#212529"),
    )
    valor_safe = valor_str.replace(" ", "&nbsp;")
    valor_html = f'<font color="{cor_hex}"><b>{valor_safe}</b></font>'

    # Reserva altura de 2 linhas pro rótulo e alinha o conteúdo ao TOPO, pra os
    # VALORES de todos os cards ficarem na MESMA altura mesmo quando um rótulo
    # quebra em 2 linhas. Default: ligado quando há 5+ cards na linha; o
    # chamador pode FORÇAR (label_2linhas=True) no layout multi-linha, onde
    # rótulos longos como "TRANSPORTADORES ASSEGURADOS" quebram mesmo com 4/lin.
    if label_2linhas is None:
        label_2linhas = total > 4
    if label_2linhas:
        row_heights = [d["tb"] + 2 * d["lbl_lead"] + 1, None]
        valign = "TOP"
    else:
        row_heights = None
        valign = "MIDDLE"

    card = Table(
        [
            [Paragraph(kpi.label.upper(), estilo_label)],
            [Paragraph(valor_html, estilo_valor)],
        ],
        colWidths=[largura] if largura else "*",
        rowHeights=row_heights,
    )
    card.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("LINEBEFORE", (0, 0), (0, -1), 3.5, cor),
                ("LINEABOVE", (0, 0), (-1, 0), 0.4, HexColor("#E5E7EB")),
                ("LINEBELOW", (0, -1), (-1, -1), 0.4, HexColor("#E5E7EB")),
                ("LINEAFTER", (-1, 0), (-1, -1), 0.4, HexColor("#E5E7EB")),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), valign),
                ("LEFTPADDING", (0, 0), (-1, -1), d["lp"]),
                ("RIGHTPADDING", (0, 0), (-1, -1), d["rp"]),
                ("TOPPADDING", (0, 0), (0, 0), d["tb"]),
                ("TOPPADDING", (0, 1), (0, 1), 0),
                ("BOTTOMPADDING", (0, 0), (0, 0), 0),
                ("BOTTOMPADDING", (0, 1), (0, 1), d["tb"]),
            ]
        )
    )
    return card


def _kpis_block(kpis: list[KPI]) -> Table:
    if not kpis:
        return Paragraph("Sem KPIs.", _estilo("meta"))

    # Quebra em várias linhas com no MÁXIMO 4 cards por linha — espremer 8 KPIs
    # numa linha só deixava cada card com ~2,2cm e quebrava os rótulos no meio
    # da palavra ("VEÍCULOS ASS / EGURADOS"). Linhas balanceadas: 8→4+4, 7→4+3,
    # 6→3+3, 5→3+2. Até 4 KPIs continua em UMA linha (JSL/Tags idênticas).
    n = len(kpis)
    n_linhas = -(-n // 4)            # teto(n / 4)
    por_linha = -(-n // n_linhas)    # distribui balanceado entre as linhas
    multi = n_linhas > 1

    # col_w = largura útil / cards-por-linha; card interno recebe col_w − 8
    # (padding 4+4 da célula externa) para não estourar.
    col_w = _LARGURA_KPIS / por_linha
    largura_card = col_w - 8
    d = _kpi_dims(por_linha)

    # Fonte uniforme do valor: a MENOR fonte que faz TODOS os valores caberem
    # na largura do card (senão um valor longo reduz só o dele e desequilibra).
    largura_texto = largura_card - (d["lp"] + d["rp"])
    valor_fs = min(
        _fonte_que_cabe(str(k.valor), d["valor"], largura_texto)
        for k in kpis
    )

    # Monta as linhas; a última é completada com células vazias pra manter o
    # alinhamento das colunas. No layout multi-linha forçamos rótulo de 2
    # linhas (alinha os valores entre cards mesmo com rótulos de tamanhos
    # diferentes).
    linhas = []
    for i in range(0, n, por_linha):
        fatia = kpis[i:i + por_linha]
        cards = [
            _kpi_card(k, total=por_linha, largura=largura_card,
                      valor_fs=valor_fs, label_2linhas=multi or None)
            for k in fatia
        ]
        cards += [""] * (por_linha - len(cards))
        linhas.append(cards)

    estilo = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]
    if multi:
        # Respiro vertical entre as linhas (todas menos a última).
        estilo.append(("BOTTOMPADDING", (0, 0), (-1, n_linhas - 2), 8))
    grid = Table(linhas, colWidths=[col_w] * por_linha)
    grid.setStyle(TableStyle(estilo))
    return grid


def _filtros_block(
    dashboard: Dashboard,
    filtros: list[tuple[str, str]] | None,
    n_registros: int | None,
) -> Table:
    """Callout 'Filtros aplicados': lista os filtros ativos (Período, Cliente,
    Motorista, etc.) + quantos registros o recorte retornou. Faixa lateral na
    cor da operação, fundo tinted — mesmo idioma visual dos cards de KPI."""
    cor_hex = dashboard.cor or "#F5C518"
    itens = list(filtros or [])
    if n_registros is not None:
        itens.append(("Registros retornados", f"{int(n_registros):,}".replace(",", ".")))

    linhas = [
        [Paragraph(f"<b>{lbl}</b>", _estilo("meta")), Paragraph(str(val), _estilo("meta"))]
        for lbl, val in itens
    ]
    inner = Table(linhas, colWidths=[4.2 * cm, "*"])
    inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )
    titulo = Paragraph(
        "FILTROS APLICADOS",
        ParagraphStyle(
            "flt-titulo", parent=_styles["Normal"], fontSize=8,
            textColor=HexColor(cor_hex), leading=10, spaceAfter=4,
        ),
    )
    box = Table([[titulo], [inner]], colWidths=["*"])
    box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _tint(cor_hex, factor=0.05)),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, HexColor(cor_hex)),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return box


def gerar_pdf_dashboard(
    dashboard: Dashboard,
    df: pd.DataFrame,
    figuras: list[tuple[str, go.Figure]],
    kpis: list[KPI],
    periodo: tuple[date, date] | None = None,
    filtros: list[tuple[str, str]] | None = None,
    n_registros: int | None = None,
    figuras_por_linha: int = 2,
) -> bytes:
    # figuras_por_linha: 2 (default) = grade compacta 2-up das operações em
    # geral; 1 = um gráfico por linha em largura cheia, para painéis com
    # gráficos densos (ex.: Rastreadores) que ficam ilegíveis no 2-up.
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=f"Relatório {dashboard.titulo}",
    )

    story = []
    story.append(_header(dashboard))
    story.append(Spacer(1, 0.3 * cm))
    story.append(Paragraph(dashboard.titulo, _estilo("titulo")))
    # Accent line fina na cor da operação — mesma técnica do side-stripe
    # nos cards da Home. Marca identidade sem ocupar espaço.
    cor_op = HexColor(dashboard.cor) if dashboard.cor else HexColor("#F5C518")
    accent = Table([[""]], colWidths=[3.5 * cm], rowHeights=[2])
    accent.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), cor_op)]))
    story.append(accent)
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(dashboard.descricao, _estilo("subtitulo")))

    # Filtros aplicados + nº de registros retornados: documenta o RECORTE que
    # gerou este PDF (período, cliente, motorista, placas…), pra o relatório
    # ser autoexplicativo fora da tela.
    if filtros or n_registros is not None:
        story.append(Spacer(1, 0.3 * cm))
        story.append(_filtros_block(dashboard, filtros, n_registros))
        # Respiro antes dos KPIs — senão o callout encosta nos cards.
        story.append(Spacer(1, 0.45 * cm))

    footer_meta = f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} por {_get_user()}"
    if periodo:
        inicio, fim = periodo
        footer_meta += f" · Período: {inicio.strftime('%d/%m/%Y')} a {fim.strftime('%d/%m/%Y')}"

    if kpis:
        story.append(Spacer(1, 0.1 * cm))
        story.append(_kpis_block(kpis))

    if figuras:
        story.append(Spacer(1, 0.5 * cm))
        story.append(Paragraph("Dashboards", _estilo("h2")))

        if figuras_por_linha <= 1:
            # 1-up: um gráfico por linha em largura cheia. Para painéis com
            # gráficos densos (muitas séries/dias, subplots) o 2-up deixa tudo
            # minúsculo — aqui cada gráfico ocupa a largura útil inteira. Custa
            # mais páginas, porém legível. Usado pela operação Rastreadores.
            # Renderiza em 2:1 (1200×600) p/ casar com a proporção do espaço.
            img_w = 17.0 * cm
            img_h = 8.5 * cm

            def _celula_full(titulo, fig):
                return [
                    Paragraph(titulo, _estilo("h3")),
                    Image(_figure_to_image(fig, width=1200, height=600),
                          width=img_w, height=img_h),
                ]

            grid = Table(
                [[_celula_full(t, f)] for t, f in figuras],
                colWidths=[18 * cm],
            )
            grid.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
                    ]
                )
            )
            story.append(grid)
        else:
            # 2-up: dois gráficos por linha (4 gráficos = 1 página em vez de
            # 2). Cada célula = título + imagem 8.2cm × 5cm. Última linha com
            # 1 só gráfico mantém a mesma largura (em vez de esticar e ficar
            # desproporcional). Para 1 gráfico solo a célula B fica vazia.
            col_w = 8.7 * cm  # 2 colunas + ~0.5cm gap horizontal cabem em 18cm
            img_w = 8.2 * cm
            img_h = 5.0 * cm

            def _celula(titulo, fig):
                return [
                    Paragraph(titulo, _estilo("h3")),
                    Image(_figure_to_image(fig, width=520, height=320), width=img_w, height=img_h),
                ]

            linhas = []
            for i in range(0, len(figuras), 2):
                titulo_a, fig_a = figuras[i]
                cell_a = _celula(titulo_a, fig_a)
                if i + 1 < len(figuras):
                    titulo_b, fig_b = figuras[i + 1]
                    cell_b = _celula(titulo_b, fig_b)
                else:
                    cell_b = ""
                linhas.append([cell_a, cell_b])

            grid = Table(
                linhas,
                colWidths=[col_w, col_w],
            )
            grid.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                    ]
                )
            )
            story.append(grid)

    FooterCanvas = _make_canvas_relatorio(dashboard, periodo, footer_meta)
    doc.build(
        story,
        onFirstPage=_draw_watermark,
        onLaterPages=_draw_watermark,
        canvasmaker=FooterCanvas,
    )
    return buffer.getvalue()
