"""Tasks Celery da ingestão. Casca fina sobre data/ingest_api.py — a lógica
de ingestão (janela de dias, dedup, saúde) continua lá; aqui só expomos os
pontos de entrada que o Beat (periódico) e a UI (sob demanda) disparam.

Idempotência: ingerir_api faz INSERT OR IGNORE, então reexecutar uma task
não duplica dados — combina com task_acks_late no celery_app.
"""

import logging

from celery_app import celery
from data import ingest_api, ingest_gscontroller, ingest_intnestle, ingest_waker

logger = logging.getLogger(__name__)


@celery.task(name="data.tasks.ingerir_todas_task")
def ingerir_todas_task() -> None:
    """Disparada pelo Beat no intervalo configurado. Ingere as fontes de cada
    família (cada uma isola as próprias falhas):
      - ingest_api  → JSL e demais StandardApiAction (dia-a-dia, dedup guid);
      - ingest_waker→ Waker PostgREST (snapshot por empresa);
      - ingest_gscontroller → GS Controller REST (espelho por recurso)."""
    logger.info("Celery: iniciando ciclo de ingestão")
    ingest_api.ingerir_todas()
    ingest_waker.ingerir_todas_waker()
    ingest_gscontroller.ingerir_todas_gsc()
    ingest_intnestle.ingerir_todas_int()
    logger.info("Celery: ciclo de ingestão concluído")


@celery.task(name="data.tasks.ingerir_api_task")
def ingerir_api_task(nome: str) -> dict:
    """Ingere uma única config pelo nome (uso sob demanda, ex.: botão 'Rodar
    agora' delegando pro worker em vez de rodar no processo web)."""
    logger.info("Celery: ingestão sob demanda de '%s'", nome)
    return ingest_api.ingerir_api(nome)
