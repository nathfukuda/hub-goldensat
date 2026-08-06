"""Scheduler em background pra ingestão periódica das APIs.

Roda em thread daemon iniciada por app.py. Faz o 1º ciclo logo após o
startup (5s de delay, pra não atrasar o boot) e depois a cada 1h30. Cada
ciclo chama ingest_api.ingerir_todas(), que isola falhas por config.

Decisões:
  - Sem APScheduler: thread + time.sleep evita dependência nova. Para o
    escopo (um job por processo, intervalo fixo) é suficiente.
  - daemon=True: morre junto com o processo principal — sem zumbi (já temos
    histórico de zumbi na 8050 quando o reloader do Flask falha).
  - Idempotente: iniciar() múltiplas vezes não cria threads paralelas.
  - app.py já usa use_reloader=False, então não há risco de dois processos
    Werkzeug rodando o scheduler simultaneamente.
"""

import logging
import threading
import time
from datetime import datetime, timedelta

from data import ingest_api, ingest_gscontroller, ingest_intnestle, ingest_waker, ingestao_saude

logger = logging.getLogger(__name__)

_INTERVALO_SEG = 90 * 60       # 1h30
_DELAY_INICIAL_SEG = 5         # primeiro tick logo após o startup

_thread: threading.Thread | None = None
_lock = threading.Lock()


def _loop() -> None:
    time.sleep(_DELAY_INICIAL_SEG)
    while True:
        logger.info("Scheduler: iniciando ciclo de ingestão")
        try:
            ingest_api.ingerir_todas()
            ingest_waker.ingerir_todas_waker()
            ingest_gscontroller.ingerir_todas_gsc()
            ingest_intnestle.ingerir_todas_int()
        except Exception:
            # Defensive: cada ingerir_todas já isola por fonte, mas se algo
            # explodir além disso (importerror, etc.) o loop não pode morrer.
            logger.exception("Scheduler: erro inesperado no ciclo")
        proxima = datetime.now() + timedelta(seconds=_INTERVALO_SEG)
        ingestao_saude.registrar_proxima_execucao(proxima)
        logger.info(
            "Scheduler: ciclo concluído; próximo em %d segundos",
            _INTERVALO_SEG,
        )
        time.sleep(_INTERVALO_SEG)


def iniciar() -> None:
    """Inicia o scheduler. Idempotente: chamadas extras viram no-op."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(
            target=_loop, name="api-scheduler", daemon=True
        )
        _thread.start()
    logger.info(
        "Scheduler de APIs iniciado (intervalo=%ds, primeiro tick em %ds)",
        _INTERVALO_SEG, _DELAY_INICIAL_SEG,
    )
