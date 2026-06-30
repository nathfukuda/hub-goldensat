"""Gera um one-pager PDF (visão geral para gestão) de cada operação com dados.

Uso: IS_ADMIN=1 ./venv/Scripts/python.exe scripts/gerar_pdfs_ops.py
Saída: C:\\Users\\nathalia.fukuda\\Desktop\\PDFs_Hub\\Hub_<op>.pdf

Cada operação puxa os KPIs do seu jeito (declarativa via config; páginas de
código via _kpis). Período e destaques são auto-detectados do df.
"""
import os
import sys
import importlib

# Roda de scripts/ — adiciona a raiz do projeto ao path pra achar app/data.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("IS_ADMIN", "1")

import pandas as pd
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen.canvas import Canvas

import app as appmod  # noqa: F401  (registra páginas/contexto)
from data import cache, page_data, metricas as M
from data.dashboards import DASHBOARDS

cache.invalidar()

OUTDIR = r"C:\Users\nathalia.fukuda\Desktop\PDFs_Hub"
os.makedirs(OUTDIR, exist_ok=True)

# Sem dados locais (Infinity, GS é API ao vivo) e sub-painéis do Waker (são
# drill-downs, não operações que o gestor vê na Home).
PULAR = {
    "infinity", "gs-acionamento", "waker-horarios", "waker-motoristas",
    "waker-motorista-individual", "waker-eventos",
}

RECURSOS = [
    "Foco ao clicar: clique numa barra e o painel inteiro filtra para aquele recorte.",
    "Filtros por período e categorias; tendência (seta) e mini-gráfico em cada indicador.",
    "Modo Visualização (TV): tela cheia rotativa, ideal para um monitor na operação.",
    "Exportar em PDF e Excel; dados atualizados automaticamente.",
]


def mil(n):
    try:
        return f"{int(n):,}".replace(",", ".")
    except Exception:
        return str(n)


def _rgb(hexcor):
    h = (hexcor or "#888888").lstrip("#")
    if len(h) != 6:
        h = "888888"
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def text_on(hexcor):
    r, g, b = _rgb(hexcor)
    return HexColor("#2B2B2B") if (0.299 * r + 0.587 * g + 0.114 * b) > 165 else white


def get_kpis(opid, dash, df):
    try:
        if opid == "jamef":
            return importlib.import_module("pages.jamef")._kpis(df)
        if opid == "rastreadores":
            return importlib.import_module("pages.rastreadores")._kpis(df)
        if opid == "tags":
            return importlib.import_module("pages.tags")._compute_kpis_tags(df)
        if getattr(dash, "metricas", None):
            return M.computar_metricas(df, dash.metricas)
        return dash.kpis or []
    except Exception as e:
        print("  ! KPI falhou", opid, e)
        return dash.kpis or []


def detectar_data(df):
    cands = [c for c in df.columns
             if any(k in c.lower() for k in ("data", "hora", "criado", "snapshot"))]
    best, bn, rng = None, 0, (None, None)
    for c in cands:
        try:
            dt = pd.to_datetime(df[c], errors="coerce", dayfirst=True, utc=True).dropna()
        except Exception:
            continue
        if len(dt) > bn and len(dt) >= max(2, 0.4 * len(df)):
            best, bn, rng = c, len(dt), (dt.min(), dt.max())
    return best, rng


_IGNORAR = ("id", "guid", "mac", "token", "cnpj", "hash", "senha", "_dt",
            "snapshot", "inger", "raz")


def destaques(df, date_col):
    out = []
    for c in df.columns:
        if c == date_col or any(k in c.lower() for k in _IGNORAR):
            continue
        s = df[c]
        if s.dtype == object or str(s.dtype).startswith("cat"):
            # Pula colunas numéricas disfarçadas de texto (BATERIA, TEMPERATURA):
            # "Bateria 100 é o mais frequente" não é um destaque útil.
            if pd.to_numeric(s, errors="coerce").notna().mean() > 0.8:
                continue
            vc = (s.astype(str).str.strip()
                  .replace({"": None, "none": None, "None": None, "nan": None})
                  .dropna().value_counts())
            if 2 <= vc.size <= 40 and vc.iloc[0] < len(df):
                out.append((c, str(vc.index[0]), int(vc.iloc[0]), int(vc.size)))
        if len(out) >= 3:
            break
    return out


def _secao(c, t, yy, cor_d, cor, mx):
    c.setFillColor(cor_d)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(mx, yy, t)
    c.setStrokeColor(cor)
    c.setLineWidth(1.5)
    c.line(mx, yy - 0.12 * cm, mx + 1.8 * cm, yy - 0.12 * cm)


def build(dash, df, path):
    cor = dash.cor or "#888888"
    r, g, b = _rgb(cor)
    GOLD = HexColor(cor)
    GOLD_D = HexColor("#%02x%02x%02x" % (int(r * .7), int(g * .7), int(b * .7)))
    GRAF, MUT = HexColor("#2B2B2B"), HexColor("#6C757D")
    BG = HexColor("#%02x%02x%02x" % (int(r * .12 + 255 * .88),
                                     int(g * .12 + 255 * .88),
                                     int(b * .12 + 255 * .88)))
    LINE = HexColor("#E3E3E3")
    TXT = text_on(cor)
    W, H = A4
    mx = 1.5 * cm
    c = Canvas(path, pagesize=A4)

    date_col, (dmin, dmax) = detectar_data(df)
    if dmin is not None and dmax is not None:
        a, bb = dmin.strftime("%d/%m/%Y"), dmax.strftime("%d/%m/%Y")
        periodo = f"Retrato de {bb}" if a == bb else f"Período coberto: {a} a {bb}"
    else:
        periodo = "Dados da operação"
    kpis = get_kpis(dash.id, dash, df)

    # Header
    c.setFillColor(GOLD)
    c.rect(0, H - 3.0 * cm, W, 3.0 * cm, fill=1, stroke=0)
    if dash.logo:
        try:
            c.drawImage(ImageReader(dash.logo.lstrip("/")), mx, H - 2.55 * cm,
                        height=1.7 * cm, preserveAspectRatio=True, anchor="sw", mask="auto")
        except Exception:
            pass
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(W - mx, H - 1.55 * cm, f"Hub {dash.titulo}")
    c.setFont("Helvetica", 10.5)
    c.drawRightString(W - mx, H - 2.15 * cm, "Painel da operação — Visão geral para gestão")

    # Intro
    y = H - 3.7 * cm
    c.setFillColor(GRAF)
    c.setFont("Helvetica", 9.5)
    intro = (getattr(dash, "descricao", None) or "").strip() or (
        f"Painel único da operação {dash.titulo}: reúne os indicadores e gráficos "
        "de forma visual e sempre atualizada. Substitui planilha/BI manual.")
    for ln in simpleSplit(intro, "Helvetica", 9.5, W - 2 * mx)[:4]:
        c.drawString(mx, y, ln)
        y -= 0.42 * cm
    y -= 0.12 * cm
    c.setFillColor(MUT)
    c.setFont("Helvetica-Oblique", 8.5)
    c.drawString(mx, y, f"{periodo}   |   {mil(len(df))} registros")
    y -= 0.55 * cm

    # KPIs (grade 4 colunas)
    _secao(c, "Números atuais", y, GOLD_D, GOLD, mx)
    y -= 0.55 * cm
    cols, gap, ch = 4, 0.3 * cm, 1.85 * cm
    cw = (W - 2 * mx - (cols - 1) * gap) / cols
    kk = kpis[:8]
    for i, k in enumerate(kk):
        rr, ci = i // cols, i % cols
        x = mx + ci * (cw + gap)
        cy = y - rr * (ch + gap) - ch
        c.setFillColor(BG)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        c.roundRect(x, cy, cw, ch, 0.18 * cm, fill=1, stroke=1)
        c.setFillColor(GRAF)
        c.setFont("Helvetica-Bold", 15.5)
        c.drawString(x + 0.28 * cm, cy + ch - 0.85 * cm, str(k.valor))
        c.setFillColor(MUT)
        c.setFont("Helvetica", 6.7)
        for j, ln in enumerate(simpleSplit(k.label.upper(), "Helvetica", 6.7, cw - 0.5 * cm)[:2]):
            c.drawString(x + 0.28 * cm, cy + 0.55 * cm - j * 0.28 * cm, ln)
    nrows = (len(kk) + cols - 1) // cols
    y = y - nrows * (ch + gap) - 0.35 * cm

    def bullets(tit, itens, yy):
        if not itens:
            return yy
        _secao(c, tit, yy, GOLD_D, GOLD, mx)
        yy -= 0.6 * cm
        c.setFont("Helvetica", 9.2)
        for d in itens:
            c.setFillColor(GOLD)
            c.circle(mx + 0.12 * cm, yy + 0.1 * cm, 0.07 * cm, fill=1, stroke=0)
            c.setFillColor(GRAF)
            lns = simpleSplit(d, "Helvetica", 9.2, W - 2 * mx - 0.6 * cm)
            for k2, ln in enumerate(lns):
                c.drawString(mx + 0.45 * cm, yy - k2 * 0.4 * cm, ln)
            yy -= 0.46 * cm * max(1, len(lns))
        return yy - 0.1 * cm

    des = destaques(df, date_col)
    des_txt = [f"Mais frequente em {col}: {v} ({mil(n)} registros, {nu} categorias)."
               for (col, v, n, nu) in des]
    if des_txt:
        y = bullets("Destaques da operação", des_txt, y)
    y = bullets("O que o painel oferece", RECURSOS, y)

    # Footer
    c.setStrokeColor(LINE)
    c.setLineWidth(0.8)
    c.line(mx, 1.35 * cm, W - mx, 1.35 * cm)
    c.setFillColor(MUT)
    c.setFont("Helvetica", 7.5)
    c.drawString(mx, 1.0 * cm, f"Hub GoldenSat · {dash.titulo} · dados atualizados automaticamente")
    c.drawRightString(W - mx, 1.0 * cm, f"Gerado em {pd.Timestamp.now().strftime('%d/%m/%Y')}")
    c.showPage()
    c.save()


def main():
    feitos = []
    for d in DASHBOARDS:
        if d.id in PULAR:
            continue
        df = page_data.carregar_dados(d.id)
        if df is None or len(df) < 2:
            print("  - pulado (sem dados):", d.id)
            continue
        path = os.path.join(OUTDIR, f"Hub_{d.id.replace('-', '_')}.pdf")
        try:
            build(d, df, path)
            feitos.append((d.titulo, os.path.basename(path)))
        except Exception as e:
            print("  ! FALHOU", d.id, repr(e)[:100])
    print("\nPASTA:", OUTDIR)
    for t, f in feitos:
        print("  OK", t, "->", f)


if __name__ == "__main__":
    main()
