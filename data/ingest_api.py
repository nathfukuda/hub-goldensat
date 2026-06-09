"""Ingestão de dados de APIs externas em SQLite.

Para cada config em api_configs.json:
  1) Decide a janela de dias a buscar (backfill no 1º run, só hoje depois);
  2) Para cada dia, monta a URL substituindo {begintime}/{endtime};
  3) Faz GET, parseia JSON, deriva DataFrame com pd.json_normalize;
  4) INSERT OR IGNORE na tabela_destino usando chave_unica como PK — re-runs
     no mesmo dia só pegam alarmes novos, sem duplicar os já existentes.

A tabela é criada na 1ª execução; chaves novas que aparecerem em runs
futuros geram ALTER TABLE ADD COLUMN automaticamente. SQLite enquanto
está local; quando migrar pro Render+Postgres, troca-se o driver.
"""

import json
import logging
import re
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import sleep as _sleep
from typing import Any, Iterable

import pandas as pd
import requests

from data import api_auth, api_config, ingestao_historico, ingestao_saude

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"

# 30s aguenta endpoints lentos sem travar o ciclo (pageRecords=99999 pode
# levar vários segundos pra renderizar do lado do servidor remoto).
_TIMEOUT_SEG = 30
_FORMATO_DATETIME = "%Y-%m-%d %H:%M:%S"

# Erro de rede transitório (timeout, conexão recusada, 5xx) não deve perder
# o dia inteiro até o próximo ciclo de 3h — tenta de novo com backoff curto.
_TENTATIVAS = 3
_BACKOFF_SEG = 2


def _get_com_retry(url: str, headers: dict) -> requests.Response:
    """GET com algumas tentativas e backoff linear. Repete só em erro
    transitório (rede/timeout/5xx/429); 4xx de config (401/403/404) falha
    na hora — repetir não adianta e só atrasa o ciclo."""
    ultimo_erro: Exception | None = None
    for tentativa in range(1, _TENTATIVAS + 1):
        try:
            resp = requests.get(url, headers=headers, timeout=_TIMEOUT_SEG)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            ultimo_erro = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status is not None and 400 <= status < 500 and status != 429:
                raise  # erro de cliente (credencial/URL) — não reentra
            if tentativa < _TENTATIVAS:
                logger.warning(
                    "GET falhou (tentativa %d/%d): %s — repetindo em %ds",
                    tentativa, _TENTATIVAS, e, _BACKOFF_SEG * tentativa,
                )
                _sleep(_BACKOFF_SEG * tentativa)
    assert ultimo_erro is not None
    raise ultimo_erro


def montar_url(template: str, dia: date) -> str:
    """Substitui {begintime}/{endtime} no template pelo intervalo do dia
    (00:00:00 até 23:59:59). Outros placeholders ficam intactos pra o
    consumidor poder estender no futuro (ex.: {deviIdno})."""
    inicio = datetime.combine(dia, time(0, 0, 0))
    fim = datetime.combine(dia, time(23, 59, 59))
    return template.format(
        begintime=inicio.strftime(_FORMATO_DATETIME),
        endtime=fim.strftime(_FORMATO_DATETIME),
    )


def _extrair_registros(payload: Any) -> list[dict]:
    """Acha a lista de objetos dentro do JSON da API.

    Suporta: lista no top-level OU dict com uma lista de dicts em alguma
    chave (ex.: {"alarms": [...], "total": 123} → usa "alarms")."""
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for v in payload.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def _sanitizar(nome: str) -> str:
    """Nome de tabela/coluna SQLite-safe (alfanumérico + underscore)."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", (nome or "").strip())
    if not s:
        return "col"
    if s[0].isdigit():
        s = "c_" + s
    return s


def _para_sqlite(v: Any) -> Any:
    """Converte valor pandas/JSON para tipo SQLite-compatível.

    pd.isna() só é seguro em escalares — em list/dict ele explode. Por
    isso o check de tipo vem antes."""
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and pd.isna(v) else v
    if isinstance(v, str):
        return v
    # dict/list/qualquer outra coisa vira string — preserva o dado bruto
    # sem precisar criar coluna especial.
    return json.dumps(v, ensure_ascii=False)


def _garantir_tabela(
    conn: sqlite3.Connection,
    tabela: str,
    chave_safe: str,
    colunas_safe: Iterable[str],
) -> None:
    """Cria tabela se ausente; faz ALTER ADD COLUMN para cada chave nova."""
    existe = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tabela,)
    ).fetchone()
    if not existe:
        conn.execute(
            f'CREATE TABLE "{tabela}" ('
            f'"{chave_safe}" TEXT PRIMARY KEY, '
            f'"_ingerido_em" TEXT NOT NULL'
            f")"
        )
    cols_existentes = {
        r[1] for r in conn.execute(f'PRAGMA table_info("{tabela}")').fetchall()
    }
    for c in colunas_safe:
        if c not in cols_existentes:
            conn.execute(f'ALTER TABLE "{tabela}" ADD COLUMN "{c}" TEXT')


def _ingerir_dia(
    cfg: dict, dia: date, conn: sqlite3.Connection
) -> tuple[int, int]:
    """Busca os dados do dia e insere. Retorna (inseridos, ignorados)."""
    url = montar_url(cfg["url_template"], dia)
    headers: dict = {}
    if cfg.get("headers"):
        try:
            headers = json.loads(cfg["headers"])
        except json.JSONDecodeError as e:
            raise ValueError(
                f"Headers da config '{cfg['nome']}' não são JSON: {e}"
            ) from e

    # Auth gerenciada (token renovável): injeta apikey + Bearer e renova o
    # token se venceu. No-op pra configs sem bloco 'auth' (ex.: JSL, cujo
    # jsession já vem embutido na URL).
    headers = api_auth.aplicar_auth(cfg, headers)

    resp = _get_com_retry(url, headers)

    try:
        payload = resp.json()
    except ValueError as e:
        raise ValueError(
            f"Resposta de '{cfg['nome']}' não é JSON: {e}"
        ) from e

    registros = _extrair_registros(payload)
    if not registros:
        return 0, 0

    chave = cfg.get("chave_unica") or "guid"
    if not any(chave in r for r in registros):
        raise KeyError(
            f"Chave única '{chave}' não encontrada em nenhum registro de "
            f"'{cfg['nome']}'. Ajuste 'chave_unica' na config."
        )

    df = pd.json_normalize(registros)
    df.columns = [_sanitizar(str(c)) for c in df.columns]
    chave_safe = _sanitizar(chave)

    # Linhas sem a chave única não dá pra deduplicar — descarta com aviso.
    if chave_safe in df.columns:
        antes = len(df)
        df = df[df[chave_safe].notna() & (df[chave_safe].astype(str) != "")]
        if len(df) < antes:
            logger.warning(
                "Ingestão %s dia=%s: %d registros sem chave '%s' descartados",
                cfg["nome"], dia, antes - len(df), chave,
            )
    if df.empty:
        return 0, 0

    tabela = _sanitizar(cfg.get("tabela_destino") or f"api_{cfg['nome']}")
    _garantir_tabela(conn, tabela, chave_safe, df.columns)

    ingerido_em = datetime.now().isoformat(timespec="seconds")
    cols = list(df.columns) + ["_ingerido_em"]
    cols_sql = ",".join(f'"{c}"' for c in cols)
    placeholders = ",".join(["?"] * len(cols))
    sql = f'INSERT OR IGNORE INTO "{tabela}" ({cols_sql}) VALUES ({placeholders})'

    valores = []
    for _, row in df.iterrows():
        rec = [_para_sqlite(v) for v in row]
        rec.append(ingerido_em)
        valores.append(rec)

    # executemany não retorna inseridos vs ignorados individualmente, então
    # diferimos do COUNT(*): mais barato que checar GUID por GUID antes.
    antes = conn.execute(f'SELECT COUNT(*) FROM "{tabela}"').fetchone()[0]
    conn.executemany(sql, valores)
    conn.commit()
    depois = conn.execute(f'SELECT COUNT(*) FROM "{tabela}"').fetchone()[0]
    inseridos = depois - antes
    ignorados = len(valores) - inseridos
    return inseridos, ignorados


def _ultima_ingestao_ok(nome: str) -> "date | None":
    """Data da execução mais recente com status 'ok' no histórico. Base
    para detectar e preencher o vão de dias depois de o app ficar fora do
    ar. None quando não há registro OK (histórico ausente/antigo)."""
    for r in ingestao_historico.listar(nome, limite=50):
        quando = r.get("quando")
        if r.get("status") == "ok" and isinstance(quando, datetime):
            return quando.date()
    return None


def _janela_a_buscar(cfg: dict, conn: sqlite3.Connection) -> list[date]:
    """Tabela vazia → backfill de dias_backfill dias; senão → do dia da
    última ingestão OK até hoje.

    Re-buscar dias anteriores em todo ciclo é desperdício: alarmes não
    mudam depois de criados. Mas voltar só "hoje" tinha um furo: se o app
    ficasse fora do ar por dias, os dias do intervalo nunca seriam buscados
    (não são "hoje" e a tabela não está vazia) — viravam um vão permanente.
    Então preenchemos da última ingestão OK até hoje (inclusive). Re-buscar
    é idempotente (INSERT OR IGNORE); teto em dias_backfill pra um app
    parado meses não disparar centenas de requests de uma vez."""
    tabela = _sanitizar(cfg.get("tabela_destino") or f"api_{cfg['nome']}")
    existe = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tabela,)
    ).fetchone()
    hoje = date.today()
    n_backfill = int(cfg.get("dias_backfill") or 30)
    if existe:
        n_linhas = conn.execute(f'SELECT COUNT(*) FROM "{tabela}"').fetchone()[0]
        if n_linhas > 0:
            ultima = _ultima_ingestao_ok(cfg["nome"])
            if ultima is None or ultima >= hoje:
                return [hoje]
            n_gap = min((hoje - ultima).days, n_backfill)
            return [hoje - timedelta(days=i) for i in range(n_gap, -1, -1)]
    return [hoje - timedelta(days=i) for i in range(n_backfill - 1, -1, -1)]


def ingerir_api(nome: str) -> dict[str, tuple[int, int]]:
    """Ingere uma config pelo nome. Retorna {iso_data: (inseridos, ignorados)}.

    Falhas em um dia específico não impedem os outros — logam e seguem.
    Resultado agregado alimenta data.ingestao_saude pra UI em /admin/dados.
    """
    cfg = next((c for c in api_config.carregar() if c["nome"] == nome), None)
    if cfg is None:
        ingestao_saude.marcar_erro(nome, "Config não encontrada")
        raise ValueError(f"API config '{nome}' não encontrada.")
    if not cfg.get("url_template"):
        ingestao_saude.marcar_erro(nome, "url_template vazio")
        raise ValueError(f"API config '{nome}' sem url_template.")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    resultados: dict[str, tuple[int, int]] = {}
    total_ins = total_ign = 0
    primeiro_erro: str | None = None
    with sqlite3.connect(DB_PATH) as conn:
        dias = _janela_a_buscar(cfg, conn)
        for dia in dias:
            try:
                ins, ign = _ingerir_dia(cfg, dia, conn)
                resultados[dia.isoformat()] = (ins, ign)
                total_ins += ins
                total_ign += ign
                logger.info(
                    "Ingestão %s dia=%s: %d inseridos, %d ignorados",
                    nome, dia, ins, ign,
                )
            except Exception as e:
                logger.exception(
                    "Ingestão %s dia=%s falhou", nome, dia,
                )
                resultados[dia.isoformat()] = (-1, -1)
                if primeiro_erro is None:
                    primeiro_erro = f"{type(e).__name__}: {e}"

    if primeiro_erro is not None:
        ingestao_saude.marcar_erro(nome, primeiro_erro)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=total_ins, ignorados=total_ign,
            dias=len(dias), mensagem=primeiro_erro,
        )
    else:
        ingestao_saude.marcar_sucesso(nome, total_ins, total_ign, len(dias))
        ingestao_historico.registrar(
            nome, status="ok", inseridos=total_ins, ignorados=total_ign,
            dias=len(dias),
        )
    return resultados


def ingerir_todas() -> None:
    """Ingere todas as configs do api_configs.json. Falhas isoladas por config."""
    for cfg in api_config.carregar():
        try:
            ingerir_api(cfg["nome"])
        except Exception:
            logger.exception("Ingestão da API '%s' falhou", cfg.get("nome"))
