# syntax=docker/dockerfile:1.7
#
# Imagem do GSHub. Build em dois stages:
#   builder  -> compila wheels nativos (psycopg2, pyodbc) com toolchain completa
#   runtime  -> imagem final, enxuta, com só libs de runtime + chromium pro kaleido
#
ARG PYTHON_VERSION=3.13


# ============================================================================
# Stage 1 — Builder: toolchain + pip install em prefixo isolado
# ============================================================================
FROM python:${PYTHON_VERSION}-slim-bookworm AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        unixodbc-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# requirements primeiro pra aproveitar cache do Docker: rebuild só refaz
# a layer de pip install se o arquivo mudar.
COPY requirements.txt ./

RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# ============================================================================
# Stage 2 — Runtime: imagem final
# ============================================================================
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime

# Runtime libs:
#   libpq5         - cliente PostgreSQL (psycopg2)
#   unixodbc       - runtime ODBC (pyodbc)
#   chromium       - Kaleido (export de gráficos Plotly em PDF/PNG)
#   fonts-*        - fontes pro chromium renderizar texto corretamente
#   tini           - init mínimo, encaminha SIGTERM pro gunicorn (graceful shutdown)
#   curl + gnupg   - pra adicionar repo Microsoft (msodbcsql)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        unixodbc \
        chromium \
        fonts-liberation \
        fonts-dejavu \
        tini \
        curl \
        gnupg \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Pacotes Python do builder
COPY --from=builder /install /usr/local

# Usuário não-root (princípio do menor privilégio)
RUN groupadd -r gshub && useradd -r -g gshub -d /app -s /bin/bash gshub

WORKDIR /app

# Código da aplicação
COPY --chown=gshub:gshub . .

# Diretórios mutáveis com permissão correta. Em runtime, esses paths serão
# cobertos por bind mounts (compose) ou named volumes — mas a criação aqui
# garante que a imagem rode sozinha também, sem volume.
RUN mkdir -p /app/data /app/.flask_session \
    && chown -R gshub:gshub /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8050 \
    LOG_LEVEL=INFO

EXPOSE 8050

USER gshub

# Healthcheck dedicado: /healthz é uma rota leve (não carrega layout/DB).
# Se falhar 3x seguidas, container vira "unhealthy" e o orquestrador
# (docker compose, ECS, etc) pode reiniciar.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS http://localhost:${PORT}/healthz > /dev/null || exit 1

# tini = PID 1 que repassa sinais corretamente.
# gunicorn com 1 worker / 8 threads: caches em memória (data/cache.py),
# rate-limit em RAM (data/rate_limit.py) e o scheduler in-process
# (data/scheduler.py) precisam de UM ÚNICO worker. Subir pra 2+ duplica
# o scheduler (ingestão da API roda 2x a cada ciclo, briga pelo SQLite)
# e quebra invalidação de cache/rate-limit (cada worker tem o seu).
# Pra escalar: mover cache+rate-limit pra Redis e tirar o scheduler do
# processo da app (cron do EC2 ou container separado).
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["gunicorn", "app:server", \
     "--bind=0.0.0.0:8050", \
     "--workers=1", \
     "--threads=8", \
     "--worker-class=gthread", \
     "--timeout=120", \
     "--graceful-timeout=30", \
     "--access-logfile=-", \
     "--error-logfile=-"]
