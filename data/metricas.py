"""Motor declarativo de métricas e gráficos das operações custom.

Operações de código (JSL, Tags) calculam KPIs/gráficos em Python. As
operações criadas pelo admin não têm código — elas guardam, em
operacoes.json, uma lista declarativa de:

- `metricas`: vira os KPI cards do topo (label + agregação + coluna).
- `graficos`: catálogo de visualizações (título + tipo + recorte + coluna).
- `graficos_visiveis`: ids do catálogo escolhidos como padrão a exibir.

Este módulo transforma esses specs + o DataFrame real em KPIs e em
tuplas de spec no formato que `pages/base_operacao.py` já consome
(`render_kpis`, `render_graficos`, `render_figuras`).
"""

import json
import warnings

import pandas as pd
from pandas.api import types as pdtypes

from data.schema import KPI
from data.transformers import distribuicao
from data import page_data


# ============================================
# Tipos suportados (usados também pelos modais)
# ============================================

METRICA_TIPOS = [
    {"label": "Contagem total (linhas)", "value": "contagem"},
    {"label": "Contagem onde coluna = valor", "value": "contagem_cond"},
    {"label": "Valores únicos (de uma coluna)", "value": "unicos"},
    {"label": "Soma (coluna numérica)", "value": "soma"},
    {"label": "Média (coluna numérica)", "value": "media"},
    {"label": "Máximo / mais recente (coluna)", "value": "maximo"},
    {"label": "Valor de uma coluna (texto)", "value": "texto"},
]
_METRICA_TIPOS_VALIDOS = {t["value"] for t in METRICA_TIPOS}

# tipo "contagem" não precisa de coluna; os demais precisam.
METRICA_TIPOS_SEM_COLUNA = {"contagem"}

GRAFICO_KINDS = [
    {"label": "Distribuição por categoria (barras)", "value": "distribuicao"},
    {"label": "Série temporal por dia (linha)", "value": "serie_temporal"},
    {"label": "Por dia da semana (barras)", "value": "dias_semana"},
    {"label": "Por hora do dia (barras)", "value": "horarios"},
]
_GRAFICO_KINDS_VALIDOS = {g["value"] for g in GRAFICO_KINDS}

_ORDEM_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def _fmt_num(n) -> str:
    try:
        return f"{int(round(float(n))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n)


# ============================================
# KPIs (métricas → cards)
# ============================================

def _valor_metrica(df: "pd.DataFrame | None", spec: dict) -> str:
    tipo = spec.get("tipo", "contagem")
    coluna = (spec.get("coluna") or "").strip()

    if df is None or df.empty:
        return "—"

    if tipo == "contagem":
        return _fmt_num(len(df))

    if not coluna or coluna not in df.columns:
        return "—"

    serie = df[coluna]

    if tipo == "texto":
        # Mostra o valor da coluna como está (sem coerção numérica/data) — pro
        # caso de rótulos já formatados (ex.: "06h"). Pega o 1º não-vazio.
        nao_nulos = serie.dropna().astype(str)
        nao_nulos = nao_nulos[nao_nulos.str.strip() != ""]
        return nao_nulos.iloc[0] if not nao_nulos.empty else "—"

    if tipo == "contagem_cond":
        valor = str(spec.get("valor", "")).strip()
        if not valor:
            return "—"
        return _fmt_num((serie.astype(str).str.strip() == valor).sum())

    if tipo == "unicos":
        return _fmt_num(serie.nunique(dropna=True))

    if tipo in ("soma", "media"):
        num = pd.to_numeric(serie, errors="coerce").dropna()
        if num.empty:
            return "—"
        valor = num.sum() if tipo == "soma" else num.mean()
        return _fmt_num(valor)

    if tipo == "maximo":
        # dayfirst=True: as datas das operações são dd/mm/yyyy (pt-BR).
        # Sem isso, dias > 12 viram NaT e meses/dias se invertem.
        dt = pd.to_datetime(serie, errors="coerce", utc=True, dayfirst=True)
        validos = dt.dropna()
        # Trata como data só se a maioria converteu pra datetime.
        if not validos.empty and len(validos) >= max(1, int(0.5 * serie.notna().sum())):
            mais_recente = validos.max().tz_localize(None)
            # Se a coluna não traz hora (todos 00:00:00), exibe só a data —
            # senão poluiria o card com "00:00" pra colunas tipo "Data".
            if mais_recente.hour == 0 and mais_recente.minute == 0 and mais_recente.second == 0:
                return mais_recente.strftime("%d/%m/%Y")
            return mais_recente.strftime("%d/%m/%Y %H:%M")
        num = pd.to_numeric(serie, errors="coerce").dropna()
        if not num.empty:
            return _fmt_num(num.max())
        nao_nulos = serie.dropna()
        return str(nao_nulos.max()) if not nao_nulos.empty else "—"

    return "—"


def computar_metricas(df: "pd.DataFrame | None", specs: list[dict]) -> list[KPI]:
    """Cada spec de métrica vira um KPI card. Coluna ausente / sem dados → '—'."""
    kpis: list[KPI] = []
    for spec in specs or []:
        if spec.get("tipo") not in _METRICA_TIPOS_VALIDOS:
            continue
        label = (spec.get("label") or "").strip()
        if not label:
            continue
        kpis.append(
            KPI(
                label=label,
                valor=_valor_metrica(df, spec),
                icone=spec.get("icone") or "bi-graph-up",
                cor=spec.get("cor") or None,
            )
        )
    return kpis


# ============================================
# Gráficos (catálogo declarativo → specs da factory)
# ============================================

def _prep_distribuicao(coluna: str, top: int):
    def _prep(df):
        if coluna not in df.columns:
            return None
        dist = distribuicao(df, coluna).head(top)
        return (dist, coluna, "contagem") if not dist.empty else None

    return _prep


def _prep_serie_temporal(coluna: str):
    def _prep(df):
        if coluna not in df.columns:
            return None
        dt = pd.to_datetime(
            df[coluna], errors="coerce", utc=True, dayfirst=True
        ).dropna()
        if dt.empty:
            return None
        cont = (
            dt.dt.tz_localize(None).dt.date.value_counts().sort_index().reset_index()
        )
        cont.columns = ["dia", "contagem"]
        cont["dia"] = pd.to_datetime(cont["dia"]).dt.strftime("%d/%m")
        return cont, "dia", "contagem"

    return _prep


def _prep_dias_semana(coluna: str):
    def _prep(df):
        if coluna not in df.columns:
            return None
        dt = pd.to_datetime(
            df[coluna], errors="coerce", utc=True, dayfirst=True
        ).dropna()
        if dt.empty:
            return None
        dias = dt.dt.tz_localize(None).dt.dayofweek.map(page_data.DIAS_SEMANA_PT)
        cont = (
            dias.value_counts().reindex(_ORDEM_DIAS, fill_value=0).reset_index()
        )
        cont.columns = ["dia", "contagem"]
        if cont["contagem"].sum() == 0:
            return None
        return cont, "dia", "contagem"

    return _prep


def _prep_horarios(coluna: str):
    def _prep(df):
        if coluna not in df.columns:
            return None
        dt = pd.to_datetime(
            df[coluna], errors="coerce", utc=True, dayfirst=True
        ).dropna()
        if dt.empty:
            return None
        horas = dt.dt.tz_localize(None).dt.hour
        cont = (
            horas.value_counts().reindex(range(24), fill_value=0).reset_index()
        )
        cont.columns = ["hora", "contagem"]
        cont["hora"] = cont["hora"].apply(lambda h: f"{int(h):02d}h")
        if cont["contagem"].sum() == 0:
            return None
        return cont, "hora", "contagem"

    return _prep


def _prep_ranking(rotulo: str, coluna: str, top: int):
    """Barras de uma coluna numérica por entidade (ex.: viagens por empresa),
    ordenado desc e cortado no top N. Pensado pra fontes AGREGADAS (1 linha por
    entidade) — diferente de `distribuicao`, que CONTA ocorrências; aqui o
    valor já vem pronto na coluna, só ordenamos."""
    def _prep(df):
        if rotulo not in df.columns or coluna not in df.columns:
            return None
        d = df[[rotulo, coluna]].copy()
        d[coluna] = pd.to_numeric(d[coluna], errors="coerce")
        d = d.dropna(subset=[coluna])
        d = d[d[coluna] != 0]
        if d.empty:
            return None
        d = d.sort_values(coluna, ascending=False).head(top)
        return d, rotulo, coluna

    return _prep


def _prep_colunas(colunas_spec: list):
    """Barras a partir de um CONJUNTO de colunas, somadas entre as linhas.
    Cada item de colunas_spec é {"col": <nome>, "label": <rótulo amigável>}.
    Usado pra recortes wide do waker (comportamentos, emoções) onde cada
    categoria é uma coluna própria, não um valor dentro de uma coluna."""
    def _prep(df):
        cats, vals = [], []
        for c in colunas_spec or []:
            col = (c.get("col") or "").strip()
            if not col or col not in df.columns:
                continue
            soma = pd.to_numeric(df[col], errors="coerce").sum()
            cats.append(c.get("label") or col)
            vals.append(soma)
        if not cats or sum(vals) == 0:
            return None
        d = pd.DataFrame({"categoria": cats, "valor": vals})
        return d, "categoria", "valor"

    return _prep


def _prep_serie_array(coluna: str):
    """Linha a partir de uma coluna que guarda um ARRAY (ex.: 24 valores, um
    por hora do dia). Cada célula é uma lista (ou string JSON de lista). Com
    mais de uma linha, faz média posição-a-posição (robusto p/ N empresas);
    com uma, plota direto. Eixo X = índice formatado como 00h…23h."""
    def _prep(df):
        if coluna not in df.columns:
            return None
        series = []
        for v in df[coluna]:
            arr = v
            if isinstance(arr, str):
                try:
                    arr = json.loads(arr)
                except (ValueError, TypeError):
                    arr = None
            if isinstance(arr, list) and arr:
                series.append(
                    [float(x) if isinstance(x, (int, float)) else None for x in arr]
                )
        if not series:
            return None
        n = max(len(s) for s in series)
        valores = []
        for i in range(n):
            col = [s[i] for s in series if i < len(s) and s[i] is not None]
            valores.append(round(sum(col) / len(col), 2) if col else None)
        dados = pd.DataFrame(
            {"hora": [f"{i:02d}h" for i in range(n)], "valor": valores}
        ).dropna(subset=["valor"])
        if dados.empty:
            return None
        return dados, "hora", "valor"

    return _prep


def _prep_mapa(gspec: dict):
    """Pontos num mapa a partir de colunas de latitude/longitude. Coluna
    `rotulo` (opcional) vira o tooltip. Descarta linhas sem coordenada ou em
    (0,0). Retorna (df, lon, lat) — x=lon, y=lat, como o Chart 'mapa' espera."""
    lat = (gspec.get("lat") or "latitude").strip()
    lon = (gspec.get("lon") or "longitude").strip()
    rotulo = (gspec.get("rotulo") or "").strip()

    def _prep(df):
        if lat not in df.columns or lon not in df.columns:
            return None
        usar = [c for c in (lat, lon, rotulo) if c and c in df.columns]
        d = df[usar].copy()
        d[lat] = pd.to_numeric(d[lat], errors="coerce")
        d[lon] = pd.to_numeric(d[lon], errors="coerce")
        d = d.dropna(subset=[lat, lon])
        d = d[(d[lat] != 0) & (d[lon] != 0)]
        if d.empty:
            return None
        if rotulo and rotulo in d.columns:
            d["_hover"] = d[rotulo].astype(str)
        return d, lon, lat

    return _prep


def _prep_de(gspec: dict):
    kind = gspec.get("kind")
    coluna = (gspec.get("coluna") or "").strip()
    if kind == "distribuicao":
        try:
            top = int(gspec.get("top") or 10)
        except (TypeError, ValueError):
            top = 10
        return _prep_distribuicao(coluna, top), "bar"
    if kind == "serie_temporal":
        return _prep_serie_temporal(coluna), "line"
    if kind == "dias_semana":
        return _prep_dias_semana(coluna), "bar"
    if kind == "horarios":
        return _prep_horarios(coluna), "bar"
    if kind == "ranking":
        try:
            top = int(gspec.get("top") or 10)
        except (TypeError, ValueError):
            top = 10
        return _prep_ranking(
            (gspec.get("rotulo") or "").strip(), coluna, top
        ), "bar"
    if kind == "colunas":
        return _prep_colunas(gspec.get("colunas") or []), "bar"
    if kind == "serie_array":
        return _prep_serie_array(coluna), "line"
    if kind == "mapa":
        return _prep_mapa(gspec), "mapa"
    return None, "bar"


def _ids_visiveis(dashboard, selecionados) -> list[str]:
    catalogo = getattr(dashboard, "graficos", None) or []
    todos = [g.get("id") for g in catalogo if g.get("id")]
    if selecionados is not None:
        sel = [s for s in selecionados if s in todos]
        return sel
    padrao = getattr(dashboard, "graficos_visiveis", None) or []
    padrao = [g for g in padrao if g in todos]
    return padrao or todos


def _descricao_auto(g: dict) -> str:
    """Legenda automática a partir do kind + coluna.

    Usada quando o gráfico não tem `descricao` explícita no operacoes.json
    — evita gráficos "anônimos" e dá contexto rápido sobre o que está
    sendo plotado sem precisar configurar nada manualmente."""
    kind = g.get("kind", "")
    coluna = (g.get("coluna") or "").strip()
    top = g.get("top") or 10
    if kind == "distribuicao":
        return f"Top {top} valores mais frequentes de '{coluna}'."
    if kind == "serie_temporal":
        return f"Contagem por dia, a partir de '{coluna}'."
    if kind == "dias_semana":
        return f"Distribuição por dia da semana de '{coluna}'."
    if kind == "horarios":
        return f"Distribuição por hora do dia de '{coluna}'."
    return ""


def specs_de_operacao(dashboard, selecionados=None) -> list:
    """Constrói as tuplas (titulo, chart_id, prep, descricao, tipo) dos
    gráficos do catálogo que estão visíveis (override de sessão ou padrão).
    """
    catalogo = getattr(dashboard, "graficos", None) or []
    visiveis = set(_ids_visiveis(dashboard, selecionados))
    specs = []
    for g in catalogo:
        gid = g.get("id")
        if not gid or gid not in visiveis:
            continue
        prep, tipo_chart = _prep_de(g)
        if prep is None:
            continue
        titulo = g.get("titulo") or gid
        descricao = g.get("descricao") or _descricao_auto(g)
        specs.append(
            (titulo, f"dashboard-graf-{gid}", prep, descricao, tipo_chart)
        )
    return specs


def opcoes_graficos(dashboard) -> list[dict]:
    """Options do dropdown 'Gráficos exibidos' dentro da operação."""
    catalogo = getattr(dashboard, "graficos", None) or []
    return [
        {"label": g.get("titulo") or g.get("id"), "value": g.get("id")}
        for g in catalogo
        if g.get("id")
    ]


def selecao_padrao(dashboard) -> list[str]:
    """Valor inicial do seletor = padrão configurado pelo admin (ou todos)."""
    return _ids_visiveis(dashboard, None)


# ============================================
# Colunas reais (para os dropdowns do modal de edição)
# ============================================

def colunas_da_operacao(dashboard_id: str) -> list[str]:
    """Colunas do DataFrame da fonte ligada à operação (banco→arquivo→mock).

    Vazio quando nenhuma fonte está configurada ainda — o modal de edição
    cai para entrada de texto livre nesse caso.
    """
    try:
        df = page_data.carregar_dados(dashboard_id)
    except Exception:
        return []
    if df is None:
        return []
    # carregar_dados já passou por limpar_cabecalho_excel.
    return [str(c) for c in df.columns]


# ============================================
# Perfil dos dados + sugestões (modal de edição)
# ============================================

def _detectar_tipo(serie: pd.Series) -> str:
    """Classifica uma coluna em 'numero' | 'data' | 'texto'.

    Número é testado ANTES de data: inteiros pequenos não devem virar
    'data' (pd.to_datetime os interpretaria como nanossegundos).
    """
    s = serie.dropna()
    if s.empty:
        return "texto"
    if pdtypes.is_bool_dtype(serie):
        return "texto"
    if pdtypes.is_datetime64_any_dtype(serie):
        return "data"
    if pdtypes.is_numeric_dtype(serie):
        return "numero"
    n = len(s)
    num_ok = pd.to_numeric(s, errors="coerce").notna().sum()
    if num_ok >= 0.8 * n:
        return "numero"
    with warnings.catch_warnings():
        # Datas em formatos variados → parse por elemento; warning é
        # esperado e só polui o log do admin.
        warnings.simplefilter("ignore", UserWarning)
        data_ok = pd.to_datetime(
            s, errors="coerce", utc=True, dayfirst=True
        ).notna().sum()
    if data_ok >= 0.7 * n:
        return "data"
    return "texto"


def perfil_da_operacao(dashboard_id: str) -> dict | None:
    """Perfil da fonte ligada: nº de linhas, colunas (tipo + cardinalidade)
    e amostra das 5 primeiras linhas. None quando não há fonte ligada.

    Sempre carregado por `dashboard_id` (cache por id em db_source) —
    operações diferentes nunca se misturam.
    """
    try:
        df = page_data.carregar_dados(dashboard_id)
    except Exception:
        return None
    if df is None:
        return None

    colunas = []
    for c in df.columns:
        try:
            tipo = _detectar_tipo(df[c])
            n_unicos = int(df[c].nunique(dropna=True))
        except Exception:
            tipo, n_unicos = "texto", 0
        colunas.append({"nome": str(c), "tipo": tipo, "n_unicos": n_unicos})

    amostra = df.head(5).fillna("").astype(str)
    return {
        "n_linhas": int(len(df)),
        "colunas": colunas,
        "amostra_cols": [str(c) for c in df.columns],
        "amostra": amostra.to_dict("records"),
    }


def _categoricas_baixa_card(perfil: dict) -> list[str]:
    """Colunas-texto com cardinalidade baixa o suficiente para distribuição."""
    n = perfil.get("n_linhas") or 0
    out = []
    for c in perfil["colunas"]:
        if c["tipo"] != "texto":
            continue
        u = c.get("n_unicos") or 0
        if 2 <= u <= 30 and (n == 0 or u < n):
            out.append(c["nome"])
    return out


def sugerir_config(perfil: dict) -> dict:
    """Sugestões (não persistidas) a partir dos tipos detectados.

    Métricas: sempre 'Total de registros'; + mais recente (1ª data);
    + distintos (1ª categórica de baixa card.); + soma e média (1ª
    numérica). Gráficos: série temporal e dia-da-semana (1ª data);
    distribuição (categóricas de baixa card.). Limitado a 4 slots cada.
    """
    datas = [c["nome"] for c in perfil["colunas"] if c["tipo"] == "data"]
    nums = [c["nome"] for c in perfil["colunas"] if c["tipo"] == "numero"]
    cats = _categoricas_baixa_card(perfil)

    metricas = [
        {"label": "Total de registros", "tipo": "contagem", "coluna": "", "icone": "bi-hash"}
    ]
    if datas:
        metricas.append(
            {"label": f"{datas[0]} (mais recente)", "tipo": "maximo",
             "coluna": datas[0], "icone": "bi-calendar-check"}
        )
    if cats:
        metricas.append(
            {"label": f"{cats[0]} distintos", "tipo": "unicos",
             "coluna": cats[0], "icone": "bi-collection"}
        )
    if nums:
        metricas.append(
            {"label": f"Soma de {nums[0]}", "tipo": "soma",
             "coluna": nums[0], "icone": "bi-graph-up"}
        )
        metricas.append(
            {"label": f"Média de {nums[0]}", "tipo": "media",
             "coluna": nums[0], "icone": "bi-graph-up"}
        )

    graficos = []
    if datas:
        graficos.append(
            {"titulo": f"{datas[0]} por dia", "kind": "serie_temporal",
             "coluna": datas[0], "top": 10}
        )
    if cats:
        graficos.append(
            {"titulo": f"Distribuição por {cats[0]}", "kind": "distribuicao",
             "coluna": cats[0], "top": 10}
        )
    if datas:
        graficos.append(
            {"titulo": f"{datas[0]} por dia da semana", "kind": "dias_semana",
             "coluna": datas[0], "top": 10}
        )
    if len(cats) > 1:
        graficos.append(
            {"titulo": f"Distribuição por {cats[1]}", "kind": "distribuicao",
             "coluna": cats[1], "top": 10}
        )

    return {"metricas": metricas[:4], "graficos": graficos[:4]}
