"""Persistência de configurações de conexão com banco de dados.

Mirror de data/api_config.py — apenas guarda a config em JSON; a conexão
real será implementada depois.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import TypedDict


CONFIG_PATH = Path(__file__).resolve().parent / "db_configs.json"


TIPOS_DB = [
    {"label": "PostgreSQL", "value": "postgres"},
    {"label": "MySQL / MariaDB", "value": "mysql"},
    {"label": "SQL Server", "value": "sqlserver"},
    {"label": "SQLite", "value": "sqlite"},
]


PORTAS_PADRAO = {
    "postgres": 5432,
    "mysql": 3306,
    "sqlserver": 1433,
    "sqlite": None,
}


class DBConfig(TypedDict):
    nome: str
    dashboard_id: str
    url_externo: str
    tipo: str
    host: str
    porta: str
    usuario: str
    senha: str
    database: str
    query: str
    criado_em: str


def carregar() -> list[DBConfig]:
    if not CONFIG_PATH.exists():
        return []
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def salvar_tudo(configs: list[DBConfig]) -> None:
    CONFIG_PATH.write_text(
        json.dumps(configs, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def adicionar(
    *,
    nome: str,
    dashboard_id: str,
    tipo: str,
    url_externo: str = "",
    host: str = "",
    porta: str = "",
    usuario: str = "",
    senha: str = "",
    database: str = "",
    query: str = "",
) -> DBConfig:
    configs = carregar()
    novo: DBConfig = {
        "nome": nome,
        "dashboard_id": dashboard_id,
        "url_externo": url_externo,
        "tipo": tipo,
        "host": host,
        "porta": porta,
        "usuario": usuario,
        "senha": senha,
        "database": database,
        "query": query,
        "criado_em": datetime.now().isoformat(timespec="seconds"),
    }
    configs = [c for c in configs if c["nome"] != nome]
    configs.append(novo)
    salvar_tudo(configs)
    return novo


def remover(nome: str) -> None:
    configs = [c for c in carregar() if c["nome"] != nome]
    salvar_tudo(configs)
