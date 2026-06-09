"""Introspecção de fontes de dados pro modal de permissões.

Lista tabelas/recursos, colunas, tipos e contagem (quando viável) para:
  - Banco: Postgres/MySQL/SQL Server (SQLAlchemy Inspector) e SQLite (stdlib)
  - Excel: cada sheet vira uma "tabela"; CSV: o arquivo é uma "tabela"
  - API: fetch mínimo de uma URL → flatten do JSON em colunas

Cada coluna é marcada como sensível por heurística de nome (cpf, senha,
email, ...). Tudo é disparado por ação do admin, então custo de COUNT/fetch
é aceitável; mesmo assim, em Postgres usamos estimativa do catálogo pra não
travar em tabelas gigantes.
"""

import json
import sqlite3
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from data.db_source import _DRIVERS, _connect_args, _limpar_path, _montar_url


# ============================================
# Heurística de dados sensíveis
# ============================================

_PADROES_SENSIVEIS = (
    "cpf", "cnpj", "rg", "senha", "password", "passwd", "secret", "token",
    "apikey", "api_key", "chave", "email", "mail", "telefone", "celular",
    "phone", "cartao", "card", "cvv", "nascimento", "birth", "endereco",
    "passaporte", "cnh",
)


def _normalizar(texto: str) -> str:
    nfd = unicodedata.normalize("NFD", str(texto or ""))
    sem_acento = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return sem_acento.lower()


def coluna_sensivel(nome: str) -> bool:
    n = _normalizar(nome)
    return any(p in n for p in _PADROES_SENSIVEIS)


# ============================================
# Estruturas de retorno
# ============================================

@dataclass
class ColunaInfo:
    nome: str
    tipo: str
    sensivel: bool = False

    def __post_init__(self):
        if not self.sensivel:
            self.sensivel = coluna_sensivel(self.nome)


@dataclass
class TabelaInfo:
    nome: str
    colunas: list[ColunaInfo] = field(default_factory=list)
    n_linhas: int | None = None       # None = desconhecido
    aproximado: bool = False          # True = n_linhas é estimativa

    @property
    def n_colunas(self) -> int:
        return len(self.colunas)


# ============================================
# Banco de dados
# ============================================

def _introspectar_sqlite(caminho: str) -> list[TabelaInfo]:
    p = _limpar_path(caminho)
    if not p or not Path(p).is_file():
        raise FileNotFoundError(f"Arquivo SQLite não encontrado: {p or '(vazio)'}")
    out: list[TabelaInfo] = []
    with sqlite3.connect(p) as conn:
        conn.row_factory = sqlite3.Row
        tabelas = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        for t in tabelas:
            cols = [
                ColunaInfo(nome=r["name"], tipo=(r["type"] or "").upper() or "—")
                for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()
            ]
            try:
                n = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except sqlite3.Error:
                n = None
            out.append(TabelaInfo(nome=t, colunas=cols, n_linhas=n))
    return out


def _estimativas_postgres(conn) -> dict[str, int]:
    """Estimativa rápida de linhas por tabela (catálogo, sem COUNT)."""
    from sqlalchemy import text

    rows = conn.execute(
        text(
            "SELECT relname, reltuples::bigint AS n "
            "FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace "
            "WHERE c.relkind = 'r' AND ns.nspname = 'public'"
        )
    ).fetchall()
    return {r[0]: (int(r[1]) if r[1] is not None and r[1] >= 0 else None) for r in rows}


def _introspectar_sqlalchemy(cfg: dict) -> list[TabelaInfo]:
    from sqlalchemy import create_engine, inspect, text

    tipo = cfg.get("tipo", "")
    url = _montar_url(cfg)
    engine = create_engine(url, pool_pre_ping=True, connect_args=_connect_args(tipo))
    try:
        insp = inspect(engine)
        schema = "public" if tipo == "postgres" else None
        nomes = sorted(insp.get_table_names(schema=schema))

        with engine.connect() as conn:
            estimativas: dict[str, int] = {}
            if tipo == "postgres":
                try:
                    estimativas = _estimativas_postgres(conn)
                except Exception:
                    estimativas = {}

            out: list[TabelaInfo] = []
            for t in nomes:
                cols = [
                    ColunaInfo(nome=c["name"], tipo=str(c.get("type", "—")))
                    for c in insp.get_columns(t, schema=schema)
                ]
                n: int | None = estimativas.get(t)
                aprox = n is not None
                if n is None:
                    # MySQL/SQLServer/sem estatística: COUNT(*) com guarda.
                    try:
                        ref = f'"{t}"' if tipo != "mysql" else f"`{t}`"
                        n = conn.execute(text(f"SELECT COUNT(*) FROM {ref}")).scalar()
                        aprox = False
                    except Exception:
                        n = None
                out.append(TabelaInfo(nome=t, colunas=cols, n_linhas=n, aproximado=aprox))
        return out
    finally:
        engine.dispose()


def introspectar_db(cfg: dict) -> list[TabelaInfo]:
    """Introspecta uma conexão de banco (dict no formato de db_configs.json)."""
    tipo = cfg.get("tipo", "")
    if tipo == "sqlite":
        return _introspectar_sqlite(cfg.get("database", ""))
    if tipo in _DRIVERS:
        return _introspectar_sqlalchemy(cfg)
    raise ValueError(f"Tipo de banco não suportado para introspecção: {tipo!r}")


# ============================================
# Arquivos (Excel / CSV)
# ============================================

def _colunas_de_df(df: pd.DataFrame) -> list[ColunaInfo]:
    return [
        ColunaInfo(nome=str(c), tipo=str(df[c].dtype))
        for c in df.columns
    ]


def introspectar_arquivo(caminho: str | Path) -> list[TabelaInfo]:
    """Excel → uma TabelaInfo por sheet; CSV → uma só (o arquivo)."""
    p = Path(caminho)
    if not p.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {p}")

    ext = p.suffix.lower()
    if ext == ".csv":
        df = pd.read_csv(p)
        return [TabelaInfo(nome=p.stem, colunas=_colunas_de_df(df), n_linhas=len(df))]

    if ext in (".xlsx", ".xls"):
        xl = pd.ExcelFile(p)
        out: list[TabelaInfo] = []
        for sheet in xl.sheet_names:
            df = xl.parse(sheet)
            out.append(
                TabelaInfo(nome=str(sheet), colunas=_colunas_de_df(df), n_linhas=len(df))
            )
        return out

    raise ValueError(f"Extensão não suportada para introspecção: {ext}")


# ============================================
# API REST
# ============================================

def _achatar_json(payload) -> tuple[list[str], int | None]:
    """Deriva colunas (chaves) e nº de registros de um JSON.

    - lista de objetos → colunas = união das chaves; n = len
    - objeto com uma lista de objetos dentro → usa essa lista
    - objeto plano → colunas = chaves; n = 1
    """
    registros = None
    if isinstance(payload, list):
        registros = payload
    elif isinstance(payload, dict):
        # Procura a primeira lista de dicts dentro do objeto (ex.: {"data":[...]})
        for v in payload.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                registros = v
                break
        if registros is None:
            return list(payload.keys()), 1

    if not registros:
        return [], 0

    colunas: list[str] = []
    for item in registros[:50]:
        if isinstance(item, dict):
            for k in item:
                if k not in colunas:
                    colunas.append(k)
    return colunas, len(registros)


def introspectar_api(url: str, headers_json: str = "", rotulo: str | None = None) -> list[TabelaInfo]:
    """Fetch GET na URL e deriva colunas do JSON. Um recurso por chamada."""
    url = (url or "").strip()
    if not url:
        raise ValueError("URL da API vazia.")

    headers = {}
    if (headers_json or "").strip():
        try:
            headers = json.loads(headers_json)
        except json.JSONDecodeError as e:
            raise ValueError(f"Headers não são JSON válido: {e}") from e

    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
        bruto = resp.read().decode("utf-8", errors="replace")
    try:
        payload = json.loads(bruto)
    except json.JSONDecodeError as e:
        raise ValueError(f"Resposta da API não é JSON: {e}") from e

    nomes, n = _achatar_json(payload)
    cols = [ColunaInfo(nome=c, tipo="json") for c in nomes]
    return [TabelaInfo(nome=rotulo or url, colunas=cols, n_linhas=n)]
