"""Ingestão da API GS Controller (dashboards Nestlé) — modelo ESPELHO.

Desenhado do zero pro formato da GS Controller, que é diferente da JSL e do
Waker:

  - JSL (data/ingest_api.py): StandardApiAction, busca dia-a-dia com
    {begintime}/{endtime} e deduplica eventos por `guid` (INSERT OR IGNORE).
  - Waker (data/ingest_waker.py): views agregadas PostgREST, modelo SNAPSHOT
    (uma foto datada por ciclo).
  - GS Controller (este módulo): três endpoints REST só-leitura
    (/api/viagens/, /api/equipamentos/, /api/grid/) que devolvem o DUMP
    COMPLETO dos registros ativos (is_active=true), paginado no padrão Django
    REST (envelope count/next/previous/results).

Por que ESPELHO (replace-all) e não os outros dois modelos:
  - INSERT OR IGNORE congelaria os campos mutáveis: `status` de uma viagem vai
    de REGISTRADA → EM_VIAGEM → FINALIZADA, e `updated_at` muda a cada ciclo.
    Deduplicar por `id` (UUID) manteria o primeiro valor pra sempre — errado.
  - SNAPSHOT datado duplicaria linhas que JÁ carregam suas próprias datas de
    etapa/SLA (data_chegada_destino, sla_maritimo, finalizada_em…). A série
    temporal sai do próprio dump; carimbar snapshots só incharia o banco.

Então a cada ciclo substituímos a tabela pelo retorno atual da API. A troca é
feita numa tabela temporária que só vira a definitiva depois do dump inteiro
baixado com sucesso — se a API cair no meio, a tabela boa anterior fica
intacta (nunca zeramos dados por causa de uma falha de rede).

Três recursos → três tabelas (gsc_viagens, gsc_equipamentos, gsc_grid) na
mesma data/raw/api_data.db das outras fontes. Os dados NÃO são filtrados por
cliente aqui — a API devolve tudo; o recorte "Nestlé" é feito na leitura, no
dashboard (query/filtro), pra a mesma ingestão poder servir outros clientes.

Auth: token fixo (combinado previamente), enviado em Authorization: Bearer.
Sem renovação. Base e token vêm do .env (NESTLE_API_BASE / NESTLE_API_TOKEN);
segredo nunca vai pro git.
"""

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from data import ingestao_historico, ingestao_saude
from data.gs_env import base_url, token
# Primitivas estáveis reusadas (mesma escolha do ingest_waker): reusar
# utilitário ≠ clonar o padrão — o fluxo abaixo é próprio deste módulo.
from data.ingest_api import _get_com_retry, _para_sqlite, _sanitizar

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"

# 5000 é o máximo aceito pela API (?page_size). Traz o recurso inteiro em
# poucas páginas; o loop segue `next` até o fim, então mesmo acima de 5000 o
# dump vem completo (sem o truncamento silencioso do ingest_api genérico).
_PAGE_SIZE = 5000

# Registro declarativo dos recursos a espelhar. Adicionar um novo endpoint é
# só somar uma entrada aqui.
#   nome    → identificador lógico (saúde/histórico/db_config/UI de admin)
#   recurso → segmento da URL em /api/<recurso>/
#   tabela  → tabela destino em api_data.db
RECURSOS = [
    {"nome": "gsc_viagens", "recurso": "viagens", "tabela": "gsc_viagens"},
    {"nome": "gsc_equipamentos", "recurso": "equipamentos", "tabela": "gsc_equipamentos"},
    {"nome": "gsc_grid", "recurso": "grid", "tabela": "gsc_grid"},
]


def _headers() -> dict:
    """Header de auth com o token fixo. Levanta se ausente — sem token a API
    responde 403, então falhar cedo com mensagem clara é melhor que um 403
    críptico no meio do ciclo."""
    tok = token()
    if not tok:
        raise RuntimeError(
            "NESTLE_API_TOKEN ausente no .env — a API GS Controller "
            "responde 403 sem token."
        )
    return {"Authorization": f"Bearer {tok}"}


def _puxar_tudo(recurso: str) -> list[dict]:
    """Segue a paginação Django REST e devolve todos os registros do recurso.

    O corpo tem envelope {count, next, previous, results}. Seguimos `next` até
    virar null. Fallback: se algum dia a API devolver uma lista pura (sem
    envelope), também funciona."""
    headers = _headers()
    url = f"{base_url()}/api/{recurso}/?page_size={_PAGE_SIZE}"
    registros: list[dict] = []
    while url:
        resp = _get_com_retry(url, headers)
        try:
            dados = resp.json()
        except ValueError as e:
            raise ValueError(f"Resposta de /api/{recurso}/ não é JSON: {e}") from e

        if isinstance(dados, dict) and "results" in dados:
            registros.extend(r for r in dados["results"] if isinstance(r, dict))
            url = dados.get("next")
        elif isinstance(dados, list):
            registros.extend(r for r in dados if isinstance(r, dict))
            url = None
        else:
            raise ValueError(
                f"Formato inesperado de /api/{recurso}/ (esperava envelope "
                "com 'results' ou lista)."
            )
    return registros


def _gravar_espelho(
    conn: sqlite3.Connection, tabela: str, registros: list[dict]
) -> int:
    """Substitui a tabela pelo dump atual, via tabela temporária + swap.

    A tabela definitiva só é trocada depois do novo conteúdo estar gravado —
    se algo falhar antes, o `ALTER RENAME` não roda e a tabela anterior fica
    intacta. Recria o schema a cada ciclo (colunas novas da API entram sozinhas)."""
    df = pd.json_normalize(registros)
    # Coerção pra tipos SQLite-safe: bool→int, dict/list→json, NaN→None.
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
    """Espelha um recurso pelo nome lógico. Retorna o nº de linhas gravadas.

    Alimenta ingestao_saude/ingestao_historico igual às outras fontes, pra
    aparecer no painel /admin/dados. Resposta vazia NÃO zera a tabela (protege
    contra um retorno vazio por falha do lado remoto) — mantém o último bom."""
    cfg = next((r for r in RECURSOS if r["nome"] == nome), None)
    if cfg is None:
        ingestao_saude.marcar_erro(nome, "Recurso GS Controller desconhecido")
        raise ValueError(f"Recurso GS Controller '{nome}' não encontrado.")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        registros = _puxar_tudo(cfg["recurso"])
        if not registros:
            logger.warning(
                "Ingestão GS Controller %s: resposta vazia — tabela mantida.",
                nome,
            )
            n = 0
        else:
            with sqlite3.connect(DB_PATH) as conn:
                n = _gravar_espelho(conn, cfg["tabela"], registros)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão GS Controller '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg
        )
        raise

    logger.info("Ingestão GS Controller %s: %d linhas espelhadas.", nome, n)
    ingestao_saude.marcar_sucesso(nome, n, 0, 1)
    ingestao_historico.registrar(nome, status="ok", inseridos=n, ignorados=0, dias=1)
    return n


def fontes() -> list[str]:
    """Nomes lógicos das fontes GS Controller. Usado pela /admin/dados pra
    listar a saúde da ingestão (elas não vivem no api_configs.json)."""
    return [r["nome"] for r in RECURSOS]


def ingerir_por_nome(nome: str) -> None:
    """Roda a ingestão de UMA fonte pelo nome lógico (botão 'Rodar agora')."""
    ingerir_recurso(nome)


def ingerir_todas_gsc() -> None:
    """Ingere todos os recursos GS Controller. Falhas isoladas por recurso."""
    for cfg in RECURSOS:
        try:
            ingerir_recurso(cfg["nome"])
        except Exception:
            logger.exception(
                "Ingestão GS Controller '%s' falhou", cfg.get("nome")
            )
