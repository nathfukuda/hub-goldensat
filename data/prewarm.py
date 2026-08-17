"""Pré-aquecimento do cache de dados no startup do processo web.

A leitura de fontes grandes (ex.: Excel do Rastreadores, ~51k linhas) custa
~1,5s a frio. Sem pré-aquecimento, esse custo cai no PRIMEIRO usuário que
acessa a operação depois de cada restart/expiração de cache — inclusive o
cliente que entra pelo token e espera a home/painel carregar.

Este módulo carrega, numa thread daemon (após um pequeno delay pra não atrasar
o boot/healthcheck), os dados de cada operação ATIVA com fonte local. Quando o
usuário chega, o cache do reader (data/readers.py, TTL 3h por caminho+mtime) já
está quente e a leitura vira instantânea — o mesmo caminho usado pela página da
operação e pelos KPIs do card (data/kpis._carregar → page_data.carregar_dados).

Decisões:
  - Thread daemon: morre junto com o processo, sem zumbi.
  - Idempotente: iniciar() múltiplas vezes não cria threads paralelas.
  - Best-effort: falha em uma operação é logada e NÃO interrompe as demais.
  - Fontes ao vivo (FONTES_AO_VIVO, ex.: GS Acionamento) não têm fonte local
    pra aquecer — ficam de fora, igual à varredura de KPIs globais da Home.
"""

import logging
import threading
import time

from data import page_data
from data.dashboards import DASHBOARDS
from data.page_data import FONTES_AO_VIVO
from data.schema import DashboardStatus

logger = logging.getLogger(__name__)

# Deixa o boot e o primeiro healthcheck respirarem antes de gastar CPU/IO
# carregando arquivos. O custo é pago em background; não bloqueia ninguém.
_DELAY_INICIAL_SEG = 3

_thread: threading.Thread | None = None
_lock = threading.Lock()


def _operacoes_para_aquecer() -> list[str]:
    """Operações ativas com fonte local (mesmo conjunto da varredura de KPIs
    globais da Home: ativas, menos as de fonte ao vivo)."""
    return [
        d.id for d in DASHBOARDS
        if d.status == DashboardStatus.ATIVO and d.id not in FONTES_AO_VIVO
    ]


def _aquecer() -> None:
    time.sleep(_DELAY_INICIAL_SEG)
    ids = _operacoes_para_aquecer()
    logger.info("Pré-aquecimento: carregando %d operações em background", len(ids))
    for op_id in ids:
        t = time.perf_counter()
        try:
            page_data.carregar_dados(op_id)
            logger.info("Pré-aquecido %s em %.2fs", op_id, time.perf_counter() - t)
        except Exception:
            # Fonte indisponível/ainda não configurada não é fatal: o cache
            # só fica frio pra essa operação (ela paga o custo no 1º acesso).
            logger.warning("Pré-aquecimento falhou para %s (segue)", op_id, exc_info=True)
    # Aquece os caches do MÓDULO Sompo (a varredura genérica acima lê só o
    # legado via reader; os caches próprios de acionamentos/iscas ficam frios,
    # e o 1º visitante pagaria a leitura das planilhas). Best-effort.
    try:
        from pages import sompo_seguros as _sp
        _sp._carregar()
        _sp._carregar_iscas()
        logger.info("Pré-aquecido cache do módulo Sompo (acionamentos + iscas)")
    except Exception:
        logger.warning("Pré-aquecimento do módulo Sompo falhou (segue)", exc_info=True)
    logger.info("Pré-aquecimento concluído")


def iniciar() -> None:
    """Sobe a thread de pré-aquecimento (uma só por processo)."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_aquecer, name="prewarm", daemon=True)
        _thread.start()
