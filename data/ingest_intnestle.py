"""Ingestão da API do INT — Grid Internacional (Nestlé), sistema LEGADO.

O card "Nestlé — Legado" lê os dados antigos do grid internacional, expostos
por um app Django (rotas /nestle/grid/...). Diferente do GS Controller:

  - GS Controller (data/ingest_gscontroller.py): 3 endpoints REST paginados,
    token Bearer.
  - INT / Grid Internacional (este módulo): UM endpoint aberto (sem auth) que
    devolve TODOS os registros de uma vez, sem paginação, no envelope
    {"status": "success", "data": [...]}.

Usamos `/nestle/grid/api/` (dados brutos) em vez de `/nestle/grid/json/`: o
`json/` recalcula agregações a cada chamada (a doc pede pra evitar polling
frequente); as agregações a gente recompõe no dashboard a partir do bruto,
igual ao GS Controller.

Modelo ESPELHO (replace-all), mesma escolha do GS Controller: cada ciclo troca
a tabela pelo dump atual via tabela temporária + swap (a tabela boa anterior só
é substituída depois do novo dump baixado com sucesso). Grava em
data/raw/api_data.db → tabela `int_grid`.

Config no .env: `INT_API_BASE` (base sem barra final, ex.:
https://sistema.grupogoldensat.com.br). Sem token (endpoint aberto).
"""

import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from data import ingestao_historico, ingestao_saude
# Primitivas estáveis reusadas (mesma escolha do ingest_waker/gscontroller):
# reusar utilitário ≠ clonar o padrão — o fluxo abaixo é próprio.
from data.ingest_api import _get_com_retry, _para_sqlite, _sanitizar

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"

# Recursos da Operação Nestlé no INT a espelhar. Cada um vira uma tabela em
# api_data.db e um card no /admin/dados.
#   nome    → identificador lógico (saúde/histórico/db_config/UI)
#   tabela  → tabela destino
#   recurso → caminho no INT (padrão /nestle/<seção>/{api|json}/)
RECURSOS = [
    {"nome": "int_grid", "tabela": "int_grid", "recurso": "/nestle/grid/api/"},
    {"nome": "int_clientes", "tabela": "int_clientes", "recurso": "/nestle/clientes/json/"},
]


def base_url() -> str:
    """Base da API do INT, sem barra final. Levanta se ausente."""
    base = (os.environ.get("INT_API_BASE") or "").strip().rstrip("/")
    if not base:
        raise RuntimeError(
            "INT_API_BASE ausente no .env (ex.: https://sistema.grupogoldensat.com.br)."
        )
    return base


def _puxar_tudo(recurso: str) -> list[dict]:
    """GET único no endpoint aberto e extrai a lista `data`. Sem paginação."""
    url = f"{base_url()}{recurso}"
    resp = _get_com_retry(url, {})
    try:
        payload = resp.json()
    except ValueError as e:
        raise ValueError(f"Resposta de {recurso} não é JSON: {e}") from e

    if not isinstance(payload, dict):
        raise ValueError(f"Formato inesperado de {recurso} (esperava objeto).")
    if payload.get("status") != "success":
        raise RuntimeError(
            f"INT respondeu status != success: {payload.get('message') or payload.get('status')}"
        )
    data = payload.get("data")
    if not isinstance(data, list):
        raise ValueError(f"{recurso} sem lista 'data'.")
    return [r for r in data if isinstance(r, dict)]


def _gravar_espelho(
    conn: sqlite3.Connection, tabela: str, registros: list[dict]
) -> int:
    """Substitui a tabela pelo dump atual, via tabela temporária + swap."""
    df = pd.json_normalize(registros)
    for col in df.columns:
        df[col] = df[col].map(_para_sqlite)
    df.columns = [_sanitizar(str(c)) for c in df.columns]
    df["_ingerido_em"] = datetime.now().isoformat(timespec="seconds")

    tmp = f"{tabela}__tmp"
    df.to_sql(tmp, conn, if_exists="replace", index=False)
    conn.execute(f'DROP TABLE IF EXISTS "{tabela}"')
    conn.execute(f'ALTER TABLE "{tmp}" RENAME TO "{tabela}"')
    conn.commit()
    return len(df)


def ingerir_recurso(nome: str) -> int:
    """Espelha um recurso do INT pelo nome lógico. Retorna nº de linhas.

    Alimenta ingestao_saude/ingestao_historico igual às outras fontes. Resposta
    vazia NÃO zera a tabela (mantém o último bom)."""
    cfg = next((r for r in RECURSOS if r["nome"] == nome), None)
    if cfg is None:
        ingestao_saude.marcar_erro(nome, "Recurso INT desconhecido")
        raise ValueError(f"Recurso INT '{nome}' não encontrado.")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        registros = _puxar_tudo(cfg["recurso"])
        if not registros:
            logger.warning("Ingestão INT %s: resposta vazia — tabela mantida.", nome)
            n = 0
        else:
            with sqlite3.connect(DB_PATH) as conn:
                n = _gravar_espelho(conn, cfg["tabela"], registros)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão INT '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg
        )
        raise

    logger.info("Ingestão INT %s: %d linhas espelhadas.", nome, n)
    ingestao_saude.marcar_sucesso(nome, n, 0, 1)
    ingestao_historico.registrar(nome, status="ok", inseridos=n, ignorados=0, dias=1)
    return n


def fontes() -> list[str]:
    """Nomes lógicos das fontes do INT. Usado pela /admin/dados."""
    return [r["nome"] for r in RECURSOS]


def ingerir_por_nome(nome: str) -> None:
    """Roda a ingestão de UM recurso pelo nome lógico (botão 'Rodar agora')."""
    ingerir_recurso(nome)


def ingerir_todas_int() -> None:
    """Ingere todos os recursos do INT. Falhas isoladas por recurso."""
    for cfg in RECURSOS:
        try:
            ingerir_recurso(cfg["nome"])
        except Exception:
            logger.exception("Ingestão INT '%s' falhou", cfg.get("nome"))
