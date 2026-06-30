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
    {"label": "Percentual onde coluna = valor (entre preenchidas)", "value": "percentual"},
    {"label": "Contagem onde coluna preenchida (não-vazia)", "value": "nao_nulo"},
    {"label": "Valores únicos (de uma coluna)", "value": "unicos"},
    {"label": "Dias distintos (de uma coluna de data)", "value": "dias_distintos"},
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
    {"label": "Série temporal por mês (barras)", "value": "serie_mensal"},
    {"label": "Por dia da semana (barras)", "value": "dias_semana"},
    {"label": "Por hora do dia (barras)", "value": "horarios"},
    {"label": "Fluxo por hora do dia (linha)", "value": "serie_horaria"},
    {"label": "Por período do dia (barras)", "value": "periodo_dia"},
]
_GRAFICO_KINDS_VALIDOS = {g["value"] for g in GRAFICO_KINDS}

_ORDEM_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

# Abreviação pt-BR dos meses, indexada por número (1–12) — usada no rótulo do
# eixo X do gráfico mensal (ex.: "jul/25").
_MESES_PT = ["", "jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]
_MESES_PT_REV = {m: i for i, m in enumerate(_MESES_PT) if m}


def _parse_mes_ano(rotulo):
    """"mar/2026" ou "mar/25" → (3, 2026). None se não casar. Aceita ano de 2
    ou 4 dígitos, pra bater com qualquer formato de gráfico mensal."""
    try:
        mes_str, ano_str = str(rotulo).split("/")
    except ValueError:
        return None
    mes = _MESES_PT_REV.get(mes_str.strip().lower())
    if mes is None:
        return None
    try:
        ano = int(ano_str.strip())
    except ValueError:
        return None
    if ano < 100:
        ano += 2000
    return mes, ano

# Faixas do dia para o gráfico "período de parada" (mesmos cortes do BI:
# Matutino 06–12, Vespertino 12–18, Noturno 18–06).
_FAIXAS_DIA = ["Matutino", "Vespertino", "Noturno"]


def _faixa_periodo(h: int) -> str:
    if 6 <= h < 12:
        return "Matutino"
    if 12 <= h < 18:
        return "Vespertino"
    return "Noturno"


def _fmt_num(n) -> str:
    try:
        return f"{int(round(float(n))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n)


def _fmt_compacto(n) -> str:
    """Número compacto pt-BR pros KPIs: 12.300 → '12,3 mil', 1.234.567 →
    '1,2 mi'. Abaixo de 1000 mostra exato (com separador de milhar). Tira o
    ',0' (12.000 → '12 mil')."""
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    a = abs(v)
    if a < 1000:
        return _fmt_num(v)
    for limite, sufixo in ((1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if a >= limite:
            q = v / limite
            s = f"{q:.1f}".rstrip("0").rstrip(".").replace(".", ",")
            return f"{s} {sufixo}"
    return _fmt_num(v)


def _num_kpi(n):
    """(display compacto, exato) — o exato vai pro tooltip do card."""
    return _fmt_compacto(n), _fmt_num(n)


# ============================================
# KPIs (métricas → cards)
# ============================================

def _valor_metrica(df: "pd.DataFrame | None", spec: dict):
    """Retorna (display, titulo). `display` é a string mostrada no card —
    compacta nos numéricos (12,3 mil). `titulo` é o valor EXATO pro tooltip
    (None quando o display já é o exato, ex.: %/data/texto)."""
    tipo = spec.get("tipo", "contagem")
    coluna = (spec.get("coluna") or "").strip()

    if df is None or df.empty:
        return "—", None

    if tipo == "contagem":
        return _num_kpi(len(df))

    if not coluna or coluna not in df.columns:
        return "—", None

    serie = df[coluna]

    if tipo == "texto":
        # Mostra o valor da coluna como está (sem coerção numérica/data) — pro
        # caso de rótulos já formatados (ex.: "06h"). Pega o 1º não-vazio.
        nao_nulos = serie.dropna().astype(str)
        nao_nulos = nao_nulos[nao_nulos.str.strip() != ""]
        return (nao_nulos.iloc[0] if not nao_nulos.empty else "—"), None

    if tipo == "contagem_cond":
        valor = str(spec.get("valor", "")).strip()
        if not valor:
            return "—", None
        return _num_kpi((serie.astype(str).str.strip() == valor).sum())

    if tipo == "percentual":
        # % de linhas onde a coluna == valor, considerando só as PREENCHIDAS
        # como denominador (vazios/"None" ficam de fora). Ex.: taxa de
        # conformidade = % de 'NÃO' entre as inconformidades preenchidas.
        valor = str(spec.get("valor", "")).strip()
        if not valor:
            return "—", None
        preench = serie.dropna().astype(str).str.strip()
        preench = preench[(preench != "") & (preench.str.lower() != "none")]
        if preench.empty:
            return "—", None
        bate = (preench == valor).sum()
        return f"{round(100 * bate / len(preench))}%", None

    if tipo == "nao_nulo":
        # Conta linhas com a coluna preenchida — vazio/"None" (texto que vem
        # de campos JSON nulos serializados) não contam. Usado pra "iscas
        # inseridas" / "cadeados inseridos" (id_rastreador / id_cadeado).
        nao = serie.dropna().astype(str).str.strip()
        nao = nao[(nao != "") & (nao.str.lower() != "none")]
        return _num_kpi(len(nao))

    if tipo == "unicos":
        return _num_kpi(serie.nunique(dropna=True))

    if tipo == "dias_distintos":
        # Nº de dias-calendário distintos presentes na coluna de data —
        # "quantidade de dias de operação" no BI.
        dt = pd.to_datetime(serie, errors="coerce", utc=True, dayfirst=True).dropna()
        if dt.empty:
            return "—", None
        return _num_kpi(dt.dt.tz_localize(None).dt.date.nunique())

    if tipo in ("soma", "media"):
        num = pd.to_numeric(serie, errors="coerce").dropna()
        if num.empty:
            return "—", None
        valor = num.sum() if tipo == "soma" else num.mean()
        return _num_kpi(valor)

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
                return mais_recente.strftime("%d/%m/%Y"), None
            return mais_recente.strftime("%d/%m/%Y %H:%M"), None
        num = pd.to_numeric(serie, errors="coerce").dropna()
        if not num.empty:
            return _num_kpi(num.max())
        nao_nulos = serie.dropna()
        return (str(nao_nulos.max()) if not nao_nulos.empty else "—"), None

    return "—", None


# Cores do "semáforo" (bom / médio / ruim) — para KPIs de % que definem
# `semaforo: {bom, medio}` no operacoes.json (ex.: taxa de conformidade).
_SEMAFORO_VERDE = "#2F9E44"
_SEMAFORO_AMBAR = "#F08C00"
_SEMAFORO_VERMELHO = "#E03131"


def _cor_semaforo(valor: str, spec: dict):
    """Cor do KPI por faixa de saúde quando a métrica define `semaforo` e o
    valor é um % numérico (≥bom → verde, ≥medio → âmbar, senão vermelho).
    Sem `semaforo`/valor não-%, usa a `cor` do spec."""
    sem = spec.get("semaforo")
    if sem and isinstance(valor, str) and valor.strip().endswith("%"):
        try:
            n = float(valor.strip().rstrip("%").replace(",", "."))
        except ValueError:
            n = None
        if n is not None:
            if n >= float(sem.get("bom", 90)):
                return _SEMAFORO_VERDE
            if n >= float(sem.get("medio", 75)):
                return _SEMAFORO_AMBAR
            return _SEMAFORO_VERMELHO
    return spec.get("cor") or None


def _serie_metrica(df, spec, date_col):
    """Série temporal da métrica (pandas Series indexada por Period), pro
    mini-sparkline E pra variação. Agrupa pela coluna de DATA — por dia (span
    até ~45d) ou por mês. Só pros tipos que viram série; senão None."""
    if df is None or df.empty or not date_col or date_col not in df.columns:
        return None
    tipo = spec.get("tipo", "contagem")
    coluna = (spec.get("coluna") or "").strip()
    if tipo not in ("contagem", "contagem_cond", "nao_nulo", "soma", "media", "unicos"):
        return None
    dt = pd.to_datetime(df[date_col], errors="coerce", utc=True, dayfirst=True)
    base = df.assign(_dt=dt.dt.tz_localize(None)).dropna(subset=["_dt"])
    if len(base) < 2:
        return None
    span = (base["_dt"].max() - base["_dt"].min()).days
    chave = base["_dt"].dt.to_period("D" if span <= 45 else "M")
    try:
        if tipo == "contagem":
            serie = base.groupby(chave).size()
        elif tipo == "contagem_cond":
            valor = str(spec.get("valor", "")).strip()
            if not valor or coluna not in base.columns:
                return None
            serie = (base[coluna].astype(str).str.strip() == valor).groupby(chave).sum()
        elif tipo == "nao_nulo":
            if coluna not in base.columns:
                return None
            s = base[coluna].astype(str).str.strip()
            serie = ((s != "") & (s.str.lower() != "none")).groupby(chave).sum()
        elif tipo == "unicos":
            if coluna not in base.columns:
                return None
            serie = base.groupby(chave)[coluna].nunique()
        else:  # soma / media
            if coluna not in base.columns:
                return None
            n = pd.to_numeric(base[coluna], errors="coerce")
            serie = n.groupby(chave).sum() if tipo == "soma" else n.groupby(chave).mean()
    except Exception:
        return None
    serie = serie.sort_index().dropna()
    return serie if len(serie) >= 2 else None


def _variacao_da_serie(serie):
    """Variação % do último período vs o anterior. Se o último período é o
    ATUAL (contém hoje), ele pode estar incompleto — então compara os dois
    períodos COMPLETOS anteriores, pra não mostrar uma "queda" falsa. None se
    não der pra calcular (poucos pontos, base zero)."""
    vals = [float(v) for v in serie.values]
    if len(vals) < 2:
        return None
    try:
        ultimo = serie.index[-1]
        agora = pd.Timestamp.now()
        atual_incompleto = ultimo.start_time <= agora <= ultimo.end_time
    except Exception:
        atual_incompleto = False
    if atual_incompleto and len(vals) >= 3:
        atual, anterior = vals[-2], vals[-3]
    else:
        atual, anterior = vals[-1], vals[-2]
    if anterior == 0:
        return None
    return round((atual - anterior) / anterior * 100, 1)


def tendencia_kpi(df, date_col, tipo, coluna=None, valor=None):
    """(sparkline, variacao) pra um KPI montado em CÓDIGO (páginas bespoke como
    Rastreadores / Tags / Jamef). Espelha o motor declarativo, mas com
    parâmetros explícitos em vez de um spec. `tipo`: contagem | soma | media |
    unicos | nao_nulo | contagem_cond. Devolve (None, None) se não der série."""
    spec = {"tipo": tipo}
    if coluna:
        spec["coluna"] = coluna
    if valor is not None:
        spec["valor"] = valor
    serie = _serie_metrica(df, spec, date_col)
    if serie is None:
        return None, None
    vals = [float(v) for v in serie.values][-24:]
    return vals, _variacao_da_serie(serie)


def computar_metricas(
    df: "pd.DataFrame | None", specs: list[dict], date_col: str | None = None
) -> list[KPI]:
    """Cada spec de métrica vira um KPI card. Coluna ausente / sem dados → '—'.
    `date_col` (opcional): habilita o mini-sparkline de tendência e a variação
    período-a-período (seta ↑/↓)."""
    kpis: list[KPI] = []
    for spec in specs or []:
        if spec.get("tipo") not in _METRICA_TIPOS_VALIDOS:
            continue
        label = (spec.get("label") or "").strip()
        if not label:
            continue
        valor, titulo = _valor_metrica(df, spec)
        serie = _serie_metrica(df, spec, date_col) if date_col else None
        sparkline = [float(v) for v in serie.values][-24:] if serie is not None else None
        variacao = _variacao_da_serie(serie) if serie is not None else None
        kpis.append(
            KPI(
                label=label,
                valor=valor,
                valor_titulo=titulo if (titulo and titulo != valor) else None,
                icone=spec.get("icone") or "bi-graph-up",
                cor=_cor_semaforo(valor, spec),
                sparkline=sparkline,
                variacao=variacao,
            )
        )
    return kpis


# ============================================
# Foco (cross-filter): clicar num gráfico recorta o df
# ============================================

def aplicar_foco(df, xf):
    """Recorta o df pelo clique num gráfico. `xf` = {coluna, valor, kind}.

    - Categoria (distribuicao/ranking): match direto na coluna.
    - Derivados de data (dia da semana, hora, período, dia, mês): deriva o
      mesmo recorte do gráfico a partir da coluna de DATA.
    No-op se sem foco / coluna ausente."""
    if df is None or not xf:
        return df
    coluna = xf.get("coluna")
    valor = xf.get("valor")
    kind = xf.get("kind") or "distribuicao"
    if not coluna or coluna not in df.columns or valor is None:
        return df

    if kind in ("distribuicao", "ranking"):
        return df[df[coluna].astype(str) == str(valor)]

    base = pd.to_datetime(
        df[coluna], errors="coerce", utc=True, dayfirst=True
    ).dt.tz_localize(None)
    if kind == "dias_semana":
        return df[base.dt.dayofweek.map(page_data.DIAS_SEMANA_PT) == valor]
    if kind in ("horarios", "serie_horaria"):
        horas = base.dt.hour.map(
            lambda h: f"{int(h):02d}h" if pd.notna(h) else None
        )
        return df[horas == valor]
    if kind == "periodo_dia":
        per = base.dt.hour.map(
            lambda h: _faixa_periodo(int(h)) if pd.notna(h) else None
        )
        return df[per == valor]
    if kind == "serie_mensal":
        # valor = "mar/2026" ou "mar/25" → parseia de volta pra (mês, ano), pra
        # bater independente do formato do ano que o gráfico usou.
        ma = _parse_mes_ano(valor)
        if ma is None:
            return df
        mes, ano = ma
        return df[(base.dt.month == mes) & (base.dt.year == ano)]
    if kind == "serie_temporal":
        return df[base.dt.strftime("%d/%m") == valor]
    # kind desconhecido → tenta match direto.
    return df[df[coluna].astype(str) == str(valor)]


# ============================================
# Gráficos (catálogo declarativo → specs da factory)
# ============================================

def _prep_distribuicao(coluna: str, top: int, excluir=None):
    """Distribuição por categoria. `excluir` remove valores antes do top
    (ex.: tirar 'NÃO' das inconformidades, ou 'Outro' dos postos)."""
    excluidos = {str(e).strip() for e in (excluir or [])}

    def _prep(df):
        if coluna not in df.columns:
            return None
        dist = distribuicao(df, coluna)
        if excluidos:
            dist = dist[~dist[coluna].astype(str).str.strip().isin(excluidos)]
        dist = dist.head(top)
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


def _prep_serie_mensal(coluna: str):
    """Contagem por mês-calendário (ano+mês), ordenado cronologicamente.
    Eixo X formatado como 'jul/25'. Equivalente ao 'Controle mensal' do BI —
    diferente de serie_temporal, que conta por DIA (denso demais p/ 1 ano)."""
    def _prep(df):
        if coluna not in df.columns:
            return None
        dt = pd.to_datetime(
            df[coluna], errors="coerce", utc=True, dayfirst=True
        ).dropna()
        if dt.empty:
            return None
        per = dt.dt.tz_localize(None).dt.to_period("M")
        cont = per.value_counts().sort_index()
        labels = [f"{_MESES_PT[p.month]}/{str(p.year)[2:]}" for p in cont.index]
        dados = pd.DataFrame({"mes": labels, "contagem": cont.values})
        return dados, "mes", "contagem"

    return _prep


def _prep_periodo_dia(coluna: str):
    """Contagem por faixa do dia (Matutino/Vespertino/Noturno) a partir da
    HORA da coluna de data. Equivalente ao 'Período de parada' do BI."""
    def _prep(df):
        if coluna not in df.columns:
            return None
        dt = pd.to_datetime(
            df[coluna], errors="coerce", utc=True, dayfirst=True
        ).dropna()
        if dt.empty:
            return None
        horas = dt.dt.tz_localize(None).dt.hour
        cat = horas.map(_faixa_periodo)
        cont = cat.value_counts().reindex(_FAIXAS_DIA, fill_value=0).reset_index()
        cont.columns = ["periodo", "contagem"]
        if cont["contagem"].sum() == 0:
            return None
        return cont, "periodo", "contagem"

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


def _prep_colunas(colunas_spec: list, ordenar: bool = False):
    """Barras a partir de um CONJUNTO de colunas, somadas entre as linhas.
    Cada item de colunas_spec é {"col": <nome>, "label": <rótulo amigável>}.
    Usado pra recortes wide do waker (comportamentos, emoções) onde cada
    categoria é uma coluna própria, não um valor dentro de uma coluna.

    `ordenar=True` ordena decrescente — usado na barra horizontal, pra o
    degradê (maior = mais forte) fazer sentido. Na vertical mantém a ordem
    da config (ex.: dias da semana)."""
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
        if ordenar:
            d = d.sort_values("valor", ascending=False).reset_index(drop=True)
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
    # "rosca" transforma um gráfico de contagem (distribuição/período) em
    # donut em vez de barras — bom pra poucas categorias (tipo, período).
    formato = str(gspec.get("formato") or "").strip().lower()
    if kind == "distribuicao":
        try:
            top = int(gspec.get("top") or 10)
        except (TypeError, ValueError):
            top = 10
        prep = _prep_distribuicao(coluna, top, gspec.get("excluir"))
        if formato == "rosca":
            return prep, "rosca"
        # orientacao "h" → barra horizontal (rótulos longos não cortam).
        orient = str(gspec.get("orientacao") or "").strip().lower()
        return prep, ("barh" if orient in ("h", "horizontal") else "bar")
    if kind == "serie_temporal":
        return _prep_serie_temporal(coluna), "line"
    if kind == "serie_mensal":
        return _prep_serie_mensal(coluna), "bar"
    if kind == "dias_semana":
        return _prep_dias_semana(coluna), "bar"
    if kind == "horarios":
        return _prep_horarios(coluna), "bar"
    if kind == "serie_horaria":
        return _prep_horarios(coluna), "line"
    if kind == "periodo_dia":
        return _prep_periodo_dia(coluna), ("rosca" if formato == "rosca" else "bar")
    if kind == "ranking":
        try:
            top = int(gspec.get("top") or 10)
        except (TypeError, ValueError):
            top = 10
        prep = _prep_ranking((gspec.get("rotulo") or "").strip(), coluna, top)
        # orientacao "h" → barra horizontal (nomes longos legíveis + degradê).
        orient = str(gspec.get("orientacao") or "").strip().lower()
        return prep, ("barh" if orient in ("h", "horizontal") else "bar")
    if kind == "colunas":
        # orientacao "h" → barra horizontal ordenada (degradê + rótulos
        # legíveis), boa pra distribuições assimétricas; senão barra vertical
        # na ordem da config (ex.: dias da semana).
        orient = str(gspec.get("orientacao") or "").strip().lower()
        horizontal = orient in ("h", "horizontal")
        prep = _prep_colunas(gspec.get("colunas") or [], ordenar=horizontal)
        return prep, ("barh" if horizontal else "bar")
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
    # Texto limpo/business (sem jargão tipo "Top X valores mais frequentes de
    # 'coluna'"). O título já diz o assunto; a descrição só dá o recorte.
    if kind == "distribuicao":
        return f"Distribuição por {coluna.lower()}." if coluna else "Distribuição por categoria."
    fixas = {
        "serie_temporal": "Evolução diária.",
        "serie_mensal": "Evolução mensal.",
        "dias_semana": "Distribuição por dia da semana.",
        "horarios": "Distribuição por hora do dia.",
        "serie_horaria": "Distribuição por hora do dia.",
        "periodo_dia": "Distribuição por período do dia (manhã, tarde e noite).",
        "ranking": "Do maior para o menor.",
        "colunas": "Comparação entre as categorias.",
        "mapa": "Distribuição geográfica.",
    }
    return fixas.get(kind, "")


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
        # 6º elemento (gspec): usado pelo cross-filter pra embutir coluna/kind
        # no id do gráfico. _spec_unpack lê só os 5 primeiros, então é
        # ignorado por render_figuras/PDF/TV — backward-compatible.
        specs.append(
            (titulo, f"dashboard-graf-{gid}", prep, descricao, tipo_chart, g)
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
