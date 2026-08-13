"""Gera o "Manual do Hub" em PDF a partir de um arquivo Markdown simples.

Documento de REFERÊNCIA (sem marca) — só pra ter as informações de cada
operação e cada gráfico fáceis de consultar. Uso:

    python scripts/gerar_manual_hub.py <entrada.md> <saida.pdf>

Formato do Markdown aceito (subconjunto):
    # Título do documento
    ## Nome da operação           (inicia uma seção, com régua fina)
    ### Subtítulo
    **Rótulo:** texto             (linha com rótulo em negrito)
    - **Título do gráfico** — parágrafo explicando o gráfico
    texto normal                  (parágrafo)
    Inline: **negrito** é suportado.
"""

import re
import sys
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, KeepTogether)

TINTA = HexColor("#1A1A2E")
CINZA = HexColor("#5A6472")
ACCENT = HexColor("#0B5E2A")   # verde Golden (só como fio/rótulo, não é "marca")
CLARO = HexColor("#8A94A6")

_ss = getSampleStyleSheet()

H1 = ParagraphStyle("H1", parent=_ss["Heading1"], fontName="Helvetica-Bold",
                    fontSize=26, leading=30, textColor=TINTA, spaceAfter=6)
SUBT = ParagraphStyle("SUBT", parent=_ss["Normal"], fontName="Helvetica",
                      fontSize=12, leading=16, textColor=CINZA, spaceAfter=2)
H2 = ParagraphStyle("H2", parent=_ss["Heading2"], fontName="Helvetica-Bold",
                    fontSize=16, leading=20, textColor=ACCENT,
                    spaceBefore=16, spaceAfter=4)
H3 = ParagraphStyle("H3", parent=_ss["Heading3"], fontName="Helvetica-Bold",
                    fontSize=12, leading=15, textColor=TINTA,
                    spaceBefore=8, spaceAfter=3)
LBL = ParagraphStyle("LBL", parent=_ss["Normal"], fontName="Helvetica",
                     fontSize=10.5, leading=15, textColor=TINTA, spaceAfter=3)
BODY = ParagraphStyle("BODY", parent=_ss["Normal"], fontName="Helvetica",
                      fontSize=10, leading=14.5, textColor=TINTA, spaceAfter=4,
                      alignment=TA_LEFT)
BULLET = ParagraphStyle("BULLET", parent=BODY, leftIndent=14, firstLineIndent=-10,
                        spaceAfter=6)


def _inline(text: str) -> str:
    """Escapa e converte **negrito** -> <b>negrito</b> pro Paragraph."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return text


def _regua():
    t = Table([[""]], colWidths=[17.5 * cm], rowHeights=[1.4])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), ACCENT)]))
    return t


def construir(md: str, titulo_doc: str = "Manual do Hub") -> list:
    story = [
        Paragraph(titulo_doc, H1),
        Paragraph("Operações do Hub, seus indicadores e o que cada gráfico mostra.",
                  SUBT),
        Paragraph(f"Gerado em {datetime.now().strftime('%d/%m/%Y')}",
                  ParagraphStyle("d", parent=SUBT, fontSize=9, textColor=CLARO)),
        Spacer(1, 6), _regua(), Spacer(1, 10),
    ]
    for raw in md.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            story.append(Spacer(1, 2))
            continue
        if line.startswith("# "):
            continue  # título do doc já foi renderizado acima
        if line.startswith("## "):
            story.append(Spacer(1, 6))
            story.append(KeepTogether([Paragraph(_inline(line[3:]), H2), _regua()]))
        elif line.startswith("### "):
            story.append(Paragraph(_inline(line[4:]), H3))
        elif line.startswith("- "):
            story.append(Paragraph("•&nbsp;" + _inline(line[2:]), BULLET))
        elif s.startswith("**") and ":" in s:
            story.append(Paragraph(_inline(s), LBL))
        else:
            story.append(Paragraph(_inline(s), BODY))
    return story


def main():
    if len(sys.argv) < 3:
        print("uso: python scripts/gerar_manual_hub.py <entrada.md> <saida.pdf>")
        sys.exit(1)
    entrada, saida = sys.argv[1], sys.argv[2]
    with open(entrada, encoding="utf-8") as fh:
        md = fh.read()
    doc = SimpleDocTemplate(saida, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title="Manual do Hub")
    doc.build(construir(md))
    print(f"OK -> {saida}")


if __name__ == "__main__":
    main()
