"""Leitura de dados a partir de bancos de dados configurados em db_config.

Suporta SQLite (nativamente via stdlib) e PostgreSQL, MySQL/MariaDB e SQL Server
via SQLAlchemy. Os drivers são importados sob demanda: se o usuário tentar usar
um banco sem ter o driver instalado, retorna erro claro indicando o pacote.
"""

import json
import os
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

import pandas as pd

from data import atualizacao, cache, db_config


# Raiz do projeto, usada pra resolver caminhos relativos de arquivos SQLite
# configurados em data/db_configs.json (ex.: "data/raw/dashboard.db").
# Sem isso, Path relativo é resolvido contra o CWD — instável.
BASE_DIR = Path(__file__).resolve().parent.parent


def _env_senha_key(nome: str) -> str:
    """Nome da env var que guarda a senha da conexão `nome`.

    Ex.: "dash_tags" → "DB_SENHA_DASH_TAGS". Caracteres não-alfanuméricos
    viram `_` pra ser válido como identificador shell."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", (nome or "").strip()).upper()
    return f"DB_SENHA_{slug}"


def _senha_efetiva(cfg: db_config.DBConfig) -> str:
    """Senha vinda da env var se definida; senão, a do JSON.

    Política: em produção, a senha só existe na env (.env local, Environment
    no Render). O campo no JSON fica vazio — assim o arquivo pode ser
    commitado sem vazar credencial.
    """
    da_env = os.environ.get(_env_senha_key(cfg.get("nome", "")))
    if da_env:
        return da_env
    return (cfg.get("senha") or "").strip()


class DriverIndisponivel(RuntimeError):
    pass


# Mapa: tipo do banco → (driver default, pacote pip pra instalar)
_DRIVERS = {
    "postgres": ("postgresql+psycopg2", "psycopg2-binary"),
    "mysql": ("mysql+pymysql", "pymysql"),
    "sqlserver": ("mssql+pyodbc", "pyodbc"),
}

_PORTAS_PADRAO = {
    "postgres": 5432,
    "mysql": 3306,
    "sqlserver": 1433,
}


def _limpar_path(raw: str) -> str:
    """Remove aspas duplas/simples que muitas vezes vêm de copy-paste do Windows."""
    return (raw or "").strip().strip('"').strip("'").strip()


def _configs_por_dashboard(dashboard_id: str) -> list[db_config.DBConfig]:
    return [c for c in db_config.carregar() if c.get("dashboard_id") == dashboard_id]


def _query_padrao(cfg: db_config.DBConfig) -> str:
    """Quando a query é deixada em branco, lê todos os registros da tabela
    cujo nome bate com o dashboard_id da operação (ex: dashboard_id='tags' →
    SELECT * FROM "tags"). Aspas duplas garantem compatibilidade com slugs
    que contêm hifens.
    """
    tabela = (cfg.get("dashboard_id") or cfg.get("nome") or "").strip()
    return f'SELECT * FROM "{tabela}"'


def _ler_sqlite(cfg: db_config.DBConfig) -> pd.DataFrame:
    caminho = _limpar_path(cfg.get("database", ""))
    if not caminho:
        raise FileNotFoundError(
            f"SQLite '{cfg['nome']}' sem caminho do arquivo. "
            "Edite a config em /admin/dados."
        )
    p = Path(caminho)
    if not p.is_absolute():
        p = BASE_DIR / p
    if not p.is_file():
        raise FileNotFoundError(f"Arquivo SQLite não encontrado: {p}")

    query = (cfg.get("query") or "").strip() or _query_padrao(cfg)

    # timeout=10 + busy_timeout: espera o lock em vez de estourar "database is
    # locked" enquanto a ingestão faz replace-all (DROP/RENAME). journal_mode=WAL
    # (persistente no arquivo) deixa leitura e escrita coexistirem.
    with sqlite3.connect(p, timeout=10) as conn:
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        return pd.read_sql_query(query, conn)


def _montar_url(cfg: db_config.DBConfig) -> str:
    """Monta a URL de conexão SQLAlchemy a partir da config.

    Faz quote dos campos pra senhas com caracteres especiais funcionarem.
    """
    tipo = cfg.get("tipo", "")
    driver_prefix, _pip_pkg = _DRIVERS[tipo]

    usuario = urllib.parse.quote_plus((cfg.get("usuario") or "").strip())
    senha = urllib.parse.quote_plus(_senha_efetiva(cfg))
    host = (cfg.get("host") or "").strip()
    porta_raw = (cfg.get("porta") or "").strip()
    porta = porta_raw or str(_PORTAS_PADRAO[tipo])
    database = (cfg.get("database") or "").strip()

    if not host or not database:
        raise ValueError(
            f"Config '{cfg['nome']}' incompleta: precisa de host e database. "
            "Edite em /admin/dados."
        )

    credenciais = f"{usuario}:{senha}@" if usuario else ""
    url = f"{driver_prefix}://{credenciais}{host}:{porta}/{database}"

    # SQL Server precisa do driver ODBC na query string
    if tipo == "sqlserver":
        odbc_driver = urllib.parse.quote_plus("ODBC Driver 17 for SQL Server")
        url += f"?driver={odbc_driver}"

    return url


_CONNECT_TIMEOUT_SEG = 2

# Janela de cache da leitura de banco. Política: os dashboards trazem dados
# novos a cada 3 horas (auto-refresh em app.py recarrega a página nesse
# intervalo). Dentro das 3h, filtros/abas/KPIs reusam o cache (instantâneo,
# sem martelar o banco remoto); ao recarregar após 3h o cache expirou e a
# query é refeita, trazendo dados novos. Editar a conexão muda a assinatura
# da config e invalida na hora (não precisa esperar as 3h).
_CACHE_TTL_SEG = 3 * 60 * 60


def _connect_args(tipo: str) -> dict[str, Any]:
    """Argumentos de timeout específicos por driver — falham rápido em vez
    de travar a página esperando RDS/firewall/IP bloqueado responder."""
    if tipo == "postgres":
        return {"connect_timeout": _CONNECT_TIMEOUT_SEG}
    if tipo == "mysql":
        return {"connect_timeout": _CONNECT_TIMEOUT_SEG}
    if tipo == "sqlserver":
        return {"timeout": _CONNECT_TIMEOUT_SEG}
    return {}


def _ler_via_sqlalchemy(cfg: db_config.DBConfig) -> pd.DataFrame:
    tipo = cfg.get("tipo", "")
    _driver_prefix, pip_pkg = _DRIVERS[tipo]

    try:
        from sqlalchemy import create_engine, text
    except ImportError as e:
        raise DriverIndisponivel(
            "SQLAlchemy não está instalado. Rode: pip install SQLAlchemy"
        ) from e

    query = (cfg.get("query") or "").strip() or _query_padrao(cfg)

    url = _montar_url(cfg)

    try:
        engine = create_engine(
            url,
            pool_pre_ping=True,
            connect_args=_connect_args(tipo),
        )
    except ModuleNotFoundError as e:
        raise DriverIndisponivel(
            f"Driver de {tipo} não encontrado ({e.name}). "
            f"Rode: pip install {pip_pkg}"
        ) from e

    try:
        with engine.connect() as conn:
            return pd.read_sql_query(text(query), conn)
    finally:
        engine.dispose()


_HANDLERS = {
    "sqlite": _ler_sqlite,
    "postgres": _ler_via_sqlalchemy,
    "mysql": _ler_via_sqlalchemy,
    "sqlserver": _ler_via_sqlalchemy,
}


class DatabaseDataSource:
    """Fonte de dados que delega para bancos configurados em db_configs.json.

    `nome` aqui é o dashboard_id da operação. Se houver mais de uma config
    associada, usa a primeira (ordem do JSON).
    """

    def ler(self, nome: str, **_kwargs: Any) -> pd.DataFrame:
        configs = _configs_por_dashboard(nome)
        if not configs:
            raise FileNotFoundError(
                f"Nenhuma config de banco associada à operação '{nome}'."
            )

        cfg = configs[0]
        tipo = cfg.get("tipo", "")
        handler = _HANDLERS.get(tipo)
        if handler is None:
            raise ValueError(f"Tipo de banco desconhecido: {tipo!r}")

        def _buscar():
            # Só roda no cache miss = fetch real na fonte. Registra o momento
            # pro card "Última Atualização" da home.
            df = handler(cfg)
            atualizacao.registrar()
            return df

        chave = ("db", nome, json.dumps(cfg, sort_keys=True, default=str))
        return cache.get_or_set(chave, _buscar, ttl=_CACHE_TTL_SEG)

    def listar(self) -> list[str]:
        """Retorna os dashboard_ids únicos que têm config de banco."""
        ids = {c.get("dashboard_id") for c in db_config.carregar() if c.get("dashboard_id")}
        return sorted(ids)
