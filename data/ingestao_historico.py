"""Histórico persistente dos ciclos de ingestão.

Cada chamada de `ingest_api.ingerir_api` registra uma linha aqui — assim
admin vê tendências ("inseridos por execução nas últimas 24h"), detecta
quando um endpoint mudou (volume cai pra zero subitamente) e tem trilha
de auditoria das execuções manuais via botão "Rodar agora".

Storage: SQLite no mesmo arquivo de `data/raw/api_data.db` (separar em
arquivo próprio seria overhead operacional sem ganho real — backup e
migração andam juntos).

Migração pra Postgres (quando subir na AWS):
  - `INTEGER PRIMARY KEY` (SQLite, auto-rowid) → `SERIAL PRIMARY KEY` em PG
  - Demais colunas (TEXT, INTEGER, default 0) são idênticas
  - `quando TEXT` em ISO em vez de TIMESTAMP — evita conversão de tz no
    SQLite e fica trivial parsear nos dois drivers
  - Trocar o driver: `from data import db_source` já tem o caminho pra
    SQLAlchemy + psycopg2; este módulo bate em SQLite direto pra ser
    barato, mas o schema é portável.
"""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"

LIMITE_PADRAO = 20


def _conectar() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _garantir_tabela(conn: sqlite3.Connection) -> None:
    """Cria tabela + índice se não existirem. Idempotente."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _ingestao_historico (
            id          INTEGER PRIMARY KEY,
            nome        TEXT NOT NULL,
            quando      TEXT NOT NULL,
            status      TEXT NOT NULL,
            inseridos   INTEGER NOT NULL DEFAULT 0,
            ignorados   INTEGER NOT NULL DEFAULT 0,
            dias        INTEGER NOT NULL DEFAULT 0,
            mensagem    TEXT
        )
        """
    )
    # Índice por (nome, id desc) acelera o "últimas N execuções" — query
    # mais comum da UI.
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_ingestao_historico_nome_id
        ON _ingestao_historico(nome, id DESC)
        """
    )


def registrar(
    nome: str,
    status: str,
    inseridos: int = 0,
    ignorados: int = 0,
    dias: int = 0,
    mensagem: str | None = None,
) -> None:
    """Registra uma execução. `status` é "ok" ou "erro" (mesmo vocabulário
    de ingestao_saude)."""
    if not nome:
        return
    with _conectar() as conn:
        _garantir_tabela(conn)
        conn.execute(
            """
            INSERT INTO _ingestao_historico
                (nome, quando, status, inseridos, ignorados, dias, mensagem)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nome,
                datetime.now().isoformat(timespec="seconds"),
                status,
                int(inseridos or 0),
                int(ignorados or 0),
                int(dias or 0),
                (mensagem or "").strip() or None,
            ),
        )
        conn.commit()


def listar(nome: str, limite: int = LIMITE_PADRAO) -> list[dict[str, Any]]:
    """Últimas `limite` execuções de uma config, mais recentes primeiro.

    Retorna lista de dicts com colunas {quando, status, inseridos,
    ignorados, dias, mensagem}. `quando` vem como datetime já parseado."""
    with _conectar() as conn:
        _garantir_tabela(conn)
        rows = conn.execute(
            """
            SELECT quando, status, inseridos, ignorados, dias, mensagem
            FROM _ingestao_historico
            WHERE nome = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (nome, int(limite)),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["quando"] = datetime.fromisoformat(d["quando"])
        except (TypeError, ValueError):
            pass
        out.append(d)
    return out


def resumo_recente(nome: str, ciclos: int = 20) -> dict:
    """Estatística dos últimos `ciclos`: total OK / erro / inseridos
    agregados / data da última execução. Usado pra um sub-card de
    diagnóstico ("nos últimos 20 ciclos: 18 OK · 2 erro · 145 inseridos")."""
    runs = listar(nome, limite=ciclos)
    if not runs:
        return {"total": 0, "ok": 0, "erro": 0, "inseridos": 0, "ultima": None}
    return {
        "total": len(runs),
        "ok": sum(1 for r in runs if r["status"] == "ok"),
        "erro": sum(1 for r in runs if r["status"] == "erro"),
        "inseridos": sum(r["inseridos"] or 0 for r in runs),
        "ultima": runs[0]["quando"] if isinstance(runs[0]["quando"], datetime) else None,
    }
