"""Persistência das permissões de visibilidade de dados (SQLite).

Banco de metadados do app em data/app.db (separado dos dados de operação).
Tabela única `data_permissions` com os campos exigidos pela spec:

    operacao_id, fonte_id, tabela, coluna, visivel

`fonte_id` é o nome lógico único da conexão (o `nome` em db_configs.json /
api_configs.json; para arquivos, o nome do arquivo sem extensão).

Esta camada só persiste/le. O consumo do lado do cliente (filtrar o
dashboard) será plugado numa fase futura — `colunas_visiveis` /
`tabelas_visiveis` já ficam prontos pra isso.
"""

import sqlite3
from pathlib import Path
from typing import TypedDict

APP_DB_PATH = Path(__file__).resolve().parent / "app.db"


class PermissaoRegistro(TypedDict):
    tabela: str
    coluna: str
    visivel: bool


_SCHEMA = """
CREATE TABLE IF NOT EXISTS data_permissions (
    operacao_id TEXT NOT NULL,
    fonte_id    TEXT NOT NULL,
    tabela      TEXT NOT NULL,
    coluna      TEXT NOT NULL,
    visivel     INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (operacao_id, fonte_id, tabela, coluna)
)
"""


def _conectar() -> sqlite3.Connection:
    """Abre conexão garantindo que o schema existe. row_factory = dict-like."""
    APP_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(APP_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(_SCHEMA)
    conn.commit()
    return conn


def salvar_permissoes(
    operacao_id: str,
    fonte_id: str,
    registros: list[PermissaoRegistro],
) -> int:
    """Substitui TODAS as permissões de (operacao_id, fonte_id) pelos registros.

    Estratégia replace: apaga o que existe pra esse par e regrava — assim
    desmarcar uma coluna na edição realmente remove a permissão. Retorna a
    quantidade de linhas gravadas.
    """
    operacao_id = (operacao_id or "").strip()
    fonte_id = (fonte_id or "").strip()
    if not operacao_id or not fonte_id:
        raise ValueError("operacao_id e fonte_id são obrigatórios.")

    linhas = [
        (
            operacao_id,
            fonte_id,
            str(r["tabela"]),
            str(r["coluna"]),
            1 if r.get("visivel", True) else 0,
        )
        for r in registros
    ]

    with _conectar() as conn:
        conn.execute(
            "DELETE FROM data_permissions WHERE operacao_id = ? AND fonte_id = ?",
            (operacao_id, fonte_id),
        )
        if linhas:
            conn.executemany(
                "INSERT INTO data_permissions "
                "(operacao_id, fonte_id, tabela, coluna, visivel) "
                "VALUES (?, ?, ?, ?, ?)",
                linhas,
            )
        conn.commit()
    return len(linhas)


def carregar_permissoes(operacao_id: str, fonte_id: str) -> list[dict]:
    """Todas as linhas persistidas pra (operacao_id, fonte_id).

    Usado pra pré-marcar o modal quando o admin edita a conexão.
    """
    with _conectar() as conn:
        cur = conn.execute(
            "SELECT tabela, coluna, visivel FROM data_permissions "
            "WHERE operacao_id = ? AND fonte_id = ? "
            "ORDER BY tabela, coluna",
            ((operacao_id or "").strip(), (fonte_id or "").strip()),
        )
        return [
            {"tabela": r["tabela"], "coluna": r["coluna"], "visivel": bool(r["visivel"])}
            for r in cur.fetchall()
        ]


def fontes_configuradas(operacao_id: str) -> list[str]:
    """fonte_ids que já têm permissão configurada pra uma operação."""
    with _conectar() as conn:
        cur = conn.execute(
            "SELECT DISTINCT fonte_id FROM data_permissions WHERE operacao_id = ?",
            ((operacao_id or "").strip(),),
        )
        return [r["fonte_id"] for r in cur.fetchall()]


# ============================================
# Leitura pro lado do cliente (pronto, ainda não consumido)
# ============================================

def tem_permissoes(operacao_id: str, fonte_id: str) -> bool:
    """True se existe QUALQUER configuração pra esse par.

    Semântica pra fase futura: sem configuração → sem restrição (mostra
    tudo); com configuração → mostra só o marcado como visível.
    """
    with _conectar() as conn:
        cur = conn.execute(
            "SELECT 1 FROM data_permissions "
            "WHERE operacao_id = ? AND fonte_id = ? LIMIT 1",
            ((operacao_id or "").strip(), (fonte_id or "").strip()),
        )
        return cur.fetchone() is not None


def tabelas_visiveis(operacao_id: str, fonte_id: str) -> set[str]:
    """Tabelas com ao menos uma coluna visível pra esse par."""
    with _conectar() as conn:
        cur = conn.execute(
            "SELECT DISTINCT tabela FROM data_permissions "
            "WHERE operacao_id = ? AND fonte_id = ? AND visivel = 1",
            ((operacao_id or "").strip(), (fonte_id or "").strip()),
        )
        return {r["tabela"] for r in cur.fetchall()}


def colunas_visiveis(operacao_id: str, fonte_id: str, tabela: str) -> set[str]:
    """Colunas visíveis de uma tabela pra esse par."""
    with _conectar() as conn:
        cur = conn.execute(
            "SELECT coluna FROM data_permissions "
            "WHERE operacao_id = ? AND fonte_id = ? AND tabela = ? AND visivel = 1",
            (
                (operacao_id or "").strip(),
                (fonte_id or "").strip(),
                str(tabela),
            ),
        )
        return {r["coluna"] for r in cur.fetchall()}
