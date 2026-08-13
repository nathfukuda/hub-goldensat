import time
from datetime import datetime
from pathlib import Path

import dash_bootstrap_components as dbc

from components.kpi_card import KPICard
from data import atualizacao, db_config, saude
from data.dashboards import DASHBOARDS
from data.kpis import _carregar
from data.page_data import FONTES_AO_VIVO
from data.operacoes_custom import OPERACOES_FILE
from data.readers import listar_arquivos
from data.schema import DashboardStatus, KPI


_CACHE_TTL_SEG = 30
_cache_metricas: dict[str, tuple[float, tuple[int, int, int]]] = {}


def _ultima_atualizacao() -> str:
    """Quando os dados foram buscados da fonte pela última vez.

    Usa o timestamp da última carga REAL (fetch que bateu no banco — ver
    data/atualizacao; com o cache de 3h, isso ocorre a cada ~3h). Também
    considera o mtime de arquivos em data/raw/ (upload é atualização de
    dado de verdade). NÃO usa operacoes.json (config, não dado) nem o
    mtime do arquivo SQLite (o fetch real já é mais preciso).
    """
    candidatos: list[datetime] = []

    ts = atualizacao.ultima()
    if ts is not None:
        candidatos.append(ts)

    for p in listar_arquivos():
        try:
            candidatos.append(datetime.fromtimestamp(p.stat().st_mtime))
        except OSError:
            pass

    if not candidatos:
        return "—"
    return max(candidatos).strftime("%d/%m/%Y %H:%M")


def _formatar_num(n: int | float) -> str:
    return f"{int(n):,}".replace(",", ".")


def _agregar_metricas_genericas() -> tuple[int, int, int]:
    """Métricas independentes do schema das operações.

    Carrega TODAS as fontes em paralelo (ThreadPoolExecutor) — sem isso, cada
    timeout de conexão bloqueia a página por segundos em sequência. Com I/O
    paralelo, todos os timeouts acontecem dentro da mesma janela.

    Resultado é cacheado por _CACHE_TTL_SEG (30s) — segunda chamada dentro
    da janela retorna instantaneamente.

    Retorna: (operacoes_ativas, total_registros, datasets_carregados)
    """
    from concurrent.futures import ThreadPoolExecutor

    agora = time.time()
    cache_hit = _cache_metricas.get("agregado")
    if cache_hit and (agora - cache_hit[0]) < _CACHE_TTL_SEG:
        return cache_hit[1]

    ativos = [d for d in DASHBOARDS if d.status == DashboardStatus.ATIVO]
    operacoes_ativas = len(ativos)

    if not ativos:
        resultado = (0, 0, 0)
        _cache_metricas["agregado"] = (agora, resultado)
        return resultado

    def _carregar_safe(dashboard_id: str):
        try:
            return _carregar(dashboard_id)
        except Exception:
            return None

    # Fontes ao vivo (ex.: GS Acionamento) não têm fonte local pra carregar —
    # ficam de fora da varredura (senão somariam 0 registros e poluiriam a
    # contagem). Seguem contando em operacoes_ativas (são operações reais).
    ids_locais = [d.id for d in ativos if d.id not in FONTES_AO_VIVO]
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(ids_locais)))) as pool:
        dfs = list(pool.map(_carregar_safe, ids_locais))

    total_registros = 0
    datasets_carregados = 0
    for df in dfs:
        if df is None or df.empty:
            continue
        datasets_carregados += 1
        total_registros += len(df)

    resultado = (operacoes_ativas, total_registros, datasets_carregados)
    _cache_metricas["agregado"] = (agora, resultado)
    return resultado


def _saude_resumo(ativos_ids: list[str]) -> tuple[str, str, bool]:
    """Devolve (valor, cor, alarm) pra o marker dot do KPI de saúde.
    Cores semânticas (verde/amarelo/vermelho) — sai da paleta monocromática
    pra esse KPI específico porque funciona como alarme, não elemento de
    marca. `var(--color-text-muted)` pro estado neutro flipa em dark mode.
    `alarm=True` em erro/atrasado liga o pulse na bolinha (chamada de
    atenção pros estados acionáveis)."""
    s = saude.estado_global(ativos_ids)
    total = s["total"]
    ok = s["ok"]
    if total == 0:
        return "—", "var(--color-text-muted)", False
    if s["erro"]:
        return f"{ok}/{total} ({s['erro']} com erro)", "#DC2626", True
    if s["atrasado"]:
        return f"{ok}/{total} ({s['atrasado']} atrasada)", "#D97706", True
    if s["sem_dado"]:
        return f"{ok}/{total} ({s['sem_dado']} sem dado)", "var(--color-text-muted)", False
    return f"{ok}/{total} OK", "#16A34A", False


def _kpis_globais() -> list[KPI]:
    operacoes_ativas, total_registros, datasets = _agregar_metricas_genericas()
    # Saúde das Fontes só considera operações com fonte local — as ao vivo
    # (GS Acionamento) não têm fonte pra monitorar e não devem contar como
    # "sem dado"/"erro" no agregado.
    ativos_ids = [
        d.id for d in DASHBOARDS
        if d.status == DashboardStatus.ATIVO and d.id not in FONTES_AO_VIVO
    ]
    saude_valor, saude_cor, saude_alarm = _saude_resumo(ativos_ids)

    # Todos os cards são neutros (superfície branca, número escuro legível).
    # A cor fica só no círculo do ícone — todos no amarelo Goldensat (fallback
    # do CSS quando cor=None). Antes os 3 informativos usavam tons de dourado
    # quase iguais (#F5C518/#D9AC10/#8B6914), que pareciam erro em vez de
    # intenção. Unificar lê mais limpo; a diferenciação vem do ícone + label.
    # O KPI de Saúde carrega o sinal no marker dot (verde/amarelo/vermelho).
    return [
        KPI(
            label="Operações Monitoradas",
            valor=_formatar_num(operacoes_ativas),
            icone="bi-broadcast-pin",
        ),
        KPI(
            label="Datasets com Dados",
            # Denominador = operações com FONTE LOCAL (exclui as ao vivo, que não
            # têm dataset pra carregar). Senão o GS Acionamento fazia parecer que
            # "faltava 1" (14/15) sem nada estar errado.
            valor=(
                f"{datasets}/{len(ativos_ids)}"
                if ativos_ids else "—"
            ),
            icone="bi-database-fill-check",
        ),
        KPI(
            label="Total de Registros",
            valor=_formatar_num(total_registros),
            icone="bi-bar-chart-fill",
        ),
        KPI(
            label="Saúde das Fontes",
            valor=saude_valor,
            icone="bi-heart-pulse-fill",
            marker_cor=saude_cor,
            marker_alarm=saude_alarm,
        ),
    ]


def KPISGlobaisRow():
    return dbc.Row(
        [dbc.Col(KPICard(k), md=3, sm=6, xs=12) for k in _kpis_globais()],
        className="g-3 mb-5",
    )
