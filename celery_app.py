"""Instância Celery do GSHub: agendamento e execução da ingestão de APIs.

Substitui o scheduler in-process (data/scheduler.py) quando USE_CELERY=1.
Dois processos sobem separados do web:
  - worker  → executa as tasks (data/tasks.py)
  - beat    → dispara a ingestão no intervalo configurado

Broker e backend de resultado: Redis (CELERY_BROKER_URL). No docker-compose
o host é "redis"; rodando local fora do Docker, "localhost".

Windows (dev local FORA do Docker): o pool padrão 'prefork' do Celery não
funciona no Windows — as tasks travam. Rode o worker com:
    celery -A celery_app worker --loglevel=INFO --pool=solo
Dentro do Docker o worker roda em container Linux, então 'prefork' funciona
normal e nada disso é necessário.

O .env é carregado antes de ler as envs (mesmo loader do app.py), pra que
worker e beat enxerguem CELERY_BROKER_URL, INGEST_INTERVALO_MIN e os
segredos das APIs (WAKER_*).
"""

import os
from pathlib import Path

from celery import Celery

BASE_DIR = Path(__file__).resolve().parent


def _carregar_dotenv() -> None:
    """Espelha app._carregar_dotenv: KEY=VALUE por linha, sem dependência
    extra. Envs já no ambiente (ex.: docker-compose) têm prioridade."""
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    for linha in env_file.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        chave = chave.strip()
        valor = valor.strip().strip('"').strip("'")
        if chave and chave not in os.environ:
            os.environ[chave] = valor


_carregar_dotenv()

_broker = os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
_backend = os.environ.get("CELERY_RESULT_BACKEND", _broker)

celery = Celery(
    "gshub",
    broker=_broker,
    backend=_backend,
    # As tasks vivem em data/tasks.py; include garante que worker e beat as
    # registram no startup.
    include=["data.tasks"],
)

# Intervalo único da ingestão (você optou por todas no mesmo ritmo). Default
# 60 min (waker de 1h); ajuste via env sem tocar no código.
_intervalo_min = int(os.environ.get("INGEST_INTERVALO_MIN", "60"))

celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone=os.environ.get("TZ", "America/Sao_Paulo"),
    enable_utc=True,
    # Reconhece a task só depois de concluída: se o worker morrer no meio,
    # a task volta pra fila em vez de se perder. Ingestão é idempotente
    # (INSERT OR IGNORE), então reprocessar é seguro.
    task_acks_late=True,
    worker_max_tasks_per_child=100,
    # Mantém o retry de conexão no startup (comportamento atual) e silencia o
    # CPendingDeprecationWarning do Celery 6.0. Sem isto, um Redis que demora a
    # subir faria o worker desistir na largada em vez de reesperar.
    broker_connection_retry_on_startup=True,
    # Resultado não precisa viver muito — é só telemetria do ciclo.
    result_expires=3600,
    beat_schedule={
        "ingerir-todas": {
            "task": "data.tasks.ingerir_todas_task",
            "schedule": float(_intervalo_min * 60),
        },
    },
)
