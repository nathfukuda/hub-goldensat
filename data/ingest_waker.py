"""Ingestão do GS Waker (Supabase/PostgREST) — modelo SNAPSHOT.

Desenhado do zero pro formato do waker, que é diferente da JSL:

  - JSL (data/ingest_api.py): StandardApiAction, busca dia-a-dia com
    {begintime}/{endtime} e deduplica eventos por `guid`.
  - Waker (este módulo): views agregadas PostgREST. A
    mv_estatisticas_empresa_total devolve UMA linha de KPIs por empresa,
    sem chave de evento e sem filtro de data que funcione (a inspeção do
    schema real mostrou que `data_inicio`/`data_fim` da collection não
    existem na view).

Por isso o modelo aqui é SNAPSHOT: a cada ciclo gravamos as linhas de todas
as empresas carimbadas com a data do snapshot. PK composta
(empresa_id, _snapshot_data) + INSERT OR REPLACE:
  - rodar várias vezes no mesmo dia → atualiza a foto do dia (sem duplicar);
  - ao longo dos dias → série temporal dos KPIs por empresa.

Auth (apikey + Bearer renovável de 1h) vem de data/api_auth.py. Os dados vão
pra mesma data/raw/api_data.db da JSL, em tabelas próprias.
"""

import logging
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from data import api_auth, ingestao_historico, ingestao_saude
# Primitivas estáveis reusadas (sanitização de nomes, coerção SQLite, GET com
# retry). Reusar utilitário ≠ clonar o padrão da JSL — o fluxo abaixo é próprio.
from data.ingest_api import _get_com_retry, _para_sqlite, _sanitizar

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "raw" / "api_data.db"

BASE_URL = "https://api.goldensat.wakerapp.com.br"

# Bloco auth do waker (mesmo shape do bloco "auth" do api_config). Segredos
# nas env vars WAKER_*; aqui só os nomes. Validado por scripts/testar_waker_auth.py.
WAKER_AUTH = {
    "tipo": "bearer",
    "login_url": f"{BASE_URL}/auth/v1/token?grant_type=password",
    "ttl_min": 60,
    "apikey_env": "WAKER_APIKEY",
    "email_env": "WAKER_EMAIL",
    "senha_env": "WAKER_SENHA",
    "token_env": "WAKER_TOKEN",
    "token_campo": "access_token",
    "expira_campo": "expires_in",
}

# Registro declarativo das views a ingerir. Começa só com o Resumo Executivo;
# adicionar os outros relatórios (02–10) depois é só somar entradas aqui.
#   nome      → identificador lógico (saúde/histórico/db_config)
#   view      → nome da view PostgREST em /rest/v1/
#   tabela    → tabela destino em api_data.db
#   pk_negocio→ coluna que, junto com _snapshot_data, forma a PK do snapshot
#   querystring→ filtros/select extras (vazio = todas as colunas, todas as linhas)
VIEWS = [
    {
        "nome": "waker_resumo_executivo",
        "view": "mv_estatisticas_empresa_total",
        "tabela": "waker_resumo_executivo",
        "pk_negocio": "empresa_id",
        "querystring": "",
    },
]


def _garantir_tabela_snapshot(
    conn: sqlite3.Connection, tabela: str, pk_negocio: str, colunas
) -> None:
    """Cria a tabela com PK composta (pk_negocio, _snapshot_data) se ausente;
    faz ALTER ADD COLUMN pra cada coluna nova da view (schema pode crescer).

    pk_negocio e _snapshot_data já nascem na cláusula PRIMARY KEY, então o
    laço de ALTER só adiciona as demais colunas de dado (o check em
    cols_existentes evita recriar a PK)."""
    existe = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tabela,)
    ).fetchone()
    if not existe:
        conn.execute(
            f'CREATE TABLE "{tabela}" ('
            f'"{pk_negocio}" TEXT NOT NULL, '
            f'"_snapshot_data" TEXT NOT NULL, '
            f'"_ingerido_em" TEXT NOT NULL, '
            f'PRIMARY KEY ("{pk_negocio}", "_snapshot_data")'
            f")"
        )
    cols_existentes = {
        r[1] for r in conn.execute(f'PRAGMA table_info("{tabela}")').fetchall()
    }
    for c in colunas:
        if c not in cols_existentes:
            conn.execute(f'ALTER TABLE "{tabela}" ADD COLUMN "{c}" TEXT')


def _gravar_snapshot(
    conn: sqlite3.Connection, tabela: str, pk_safe: str, df: "pd.DataFrame"
) -> int:
    """Grava o df como snapshot de HOJE: garante a tabela (PK composta
    pk_safe + _snapshot_data), carimba _snapshot_data/_ingerido_em e faz
    INSERT OR REPLACE — re-rodar no mesmo dia atualiza a foto, não duplica.
    Compartilhado entre a ingestão de empresa e a de motoristas."""
    snapshot = date.today().isoformat()
    ingerido_em = datetime.now().isoformat(timespec="seconds")
    _garantir_tabela_snapshot(conn, tabela, pk_safe, df.columns)

    cols = list(df.columns) + ["_snapshot_data", "_ingerido_em"]
    cols_sql = ",".join(f'"{c}"' for c in cols)
    placeholders = ",".join(["?"] * len(cols))
    sql = f'INSERT OR REPLACE INTO "{tabela}" ({cols_sql}) VALUES ({placeholders})'

    valores = []
    for _, row in df.iterrows():
        rec = [_para_sqlite(v) for v in row]
        rec.extend([snapshot, ingerido_em])
        valores.append(rec)

    conn.executemany(sql, valores)
    conn.commit()
    return len(valores)


def _ingerir_view(cfg: dict, conn: sqlite3.Connection) -> int:
    """Busca uma view e grava o snapshot de hoje. Retorna nº de linhas
    (empresas) gravadas."""
    headers = api_auth.aplicar_auth(
        {"nome": cfg["nome"], "auth": WAKER_AUTH}, {"Accept": "application/json"}
    )
    qs = cfg.get("querystring") or ""
    url = f"{BASE_URL}/rest/v1/{cfg['view']}"
    if qs:
        url += f"?{qs}"

    resp = _get_com_retry(url, headers)
    try:
        payload = resp.json()
    except ValueError as e:
        raise ValueError(f"Resposta de '{cfg['nome']}' não é JSON: {e}") from e

    if not isinstance(payload, list) or not payload:
        logger.info("Ingestão %s: view sem linhas, nada a gravar.", cfg["nome"])
        return 0

    df = pd.json_normalize(payload)
    df.columns = [_sanitizar(str(c)) for c in df.columns]
    pk = _sanitizar(cfg["pk_negocio"])
    if pk not in df.columns:
        raise KeyError(
            f"Coluna de PK '{cfg['pk_negocio']}' não veio na view "
            f"'{cfg['view']}'. Colunas: {list(df.columns)[:10]}…"
        )

    # Descarta linhas sem o pk_negocio — não dá pra chavear o snapshot.
    antes = len(df)
    df = df[df[pk].notna() & (df[pk].astype(str) != "")]
    if len(df) < antes:
        logger.warning(
            "Ingestão %s: %d linha(s) sem '%s' descartada(s).",
            cfg["nome"], antes - len(df), cfg["pk_negocio"],
        )
    if df.empty:
        return 0

    n = _gravar_snapshot(conn, cfg["tabela"], pk, df)
    logger.info(
        "Ingestão %s: snapshot de hoje gravado (%d linha(s)).", cfg["nome"], n
    )
    return n


def ingerir_waker(nome: str) -> int:
    """Ingere UMA view pelo nome lógico. Atualiza saúde/histórico (mesma
    telemetria da JSL, pra a UI de /admin/dados poder mostrar depois)."""
    cfg = next((v for v in VIEWS if v["nome"] == nome), None)
    if cfg is None:
        ingestao_saude.marcar_erro(nome, "View não registrada em VIEWS")
        raise ValueError(f"View waker '{nome}' não registrada.")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sqlite3.connect(DB_PATH) as conn:
            linhas = _ingerir_view(cfg, conn)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão waker '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg
        )
        raise

    ingestao_saude.marcar_sucesso(nome, linhas, 0, 1)
    ingestao_historico.registrar(
        nome, status="ok", inseridos=linhas, ignorados=0, dias=1
    )
    return linhas


def _mapa_nomes_motoristas(headers: dict) -> dict:
    """user_id -> motorista_nome a partir da view `eventos` (o agregado de
    motoristas só traz user_id; o nome só existe nos eventos). Pagina em
    blocos de 10k (ordenado por created_at desc) e guarda o 1º nome visto por
    user_id. Teto de segurança em 200k eventos pra não rodar indefinidamente
    se a base crescer muito."""
    mapa: dict = {}
    chunk = 10000
    inicio = 0
    while inicio < 200000:
        h = dict(headers)
        h["Range-Unit"] = "items"
        h["Range"] = f"{inicio}-{inicio + chunk - 1}"
        url = (
            f"{BASE_URL}/rest/v1/eventos"
            "?select=user_id,motorista_nome&order=created_at.desc"
        )
        try:
            resp = _get_com_retry(url, h)
            linhas = resp.json()
        except Exception:
            logger.warning(
                "Mapa de nomes: falha no bloco offset=%d; seguindo com %d nomes.",
                inicio, len(mapa),
            )
            break
        if not isinstance(linhas, list) or not linhas:
            break
        for e in linhas:
            uid = e.get("user_id")
            nome = e.get("motorista_nome")
            if uid and nome and uid not in mapa:
                mapa[uid] = nome
        if len(linhas) < chunk:
            break
        inicio += chunk
    return mapa


def ingerir_motoristas() -> int:
    """Ingere o agregado por motorista (mv_estatisticas_motorista_total),
    enriquecido com o nome resolvido de `eventos`. Snapshot por
    (user_id, _snapshot_data). Relatório 06 (Ranking de Motoristas)."""
    nome = "waker_motoristas"
    tabela = "waker_motoristas"
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        headers = api_auth.aplicar_auth(
            {"nome": nome, "auth": WAKER_AUTH}, {"Accept": "application/json"}
        )
        resp = _get_com_retry(
            f"{BASE_URL}/rest/v1/mv_estatisticas_motorista_total", headers
        )
        rows = resp.json()
        if not isinstance(rows, list) or not rows:
            ingestao_saude.marcar_sucesso(nome, 0, 0, 1)
            ingestao_historico.registrar(
                nome, status="ok", inseridos=0, ignorados=0, dias=1
            )
            return 0

        mapa = _mapa_nomes_motoristas(headers)

        df = pd.json_normalize(rows)
        df.columns = [_sanitizar(str(c)) for c in df.columns]
        pk = _sanitizar("user_id")
        if pk not in df.columns:
            raise KeyError(
                "Coluna 'user_id' ausente em mv_estatisticas_motorista_total."
            )
        df = df[df[pk].notna() & (df[pk].astype(str) != "")]
        # Nome resolvido; fallback pra user_id curto pra nenhuma barra ficar
        # sem rótulo no ranking.
        df["motorista_nome"] = df[pk].map(
            lambda u: mapa.get(str(u)) or f"Motorista {str(u)[:8]}"
        )

        with sqlite3.connect(DB_PATH) as conn:
            n = _gravar_snapshot(conn, tabela, pk, df)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão waker '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg
        )
        raise

    logger.info(
        "Ingestão %s: snapshot gravado (%d motorista(s), %d nome(s) resolvido(s)).",
        nome, n, len(mapa),
    )
    ingestao_saude.marcar_sucesso(nome, n, 0, 1)
    ingestao_historico.registrar(
        nome, status="ok", inseridos=n, ignorados=0, dias=1
    )
    return n


def _escalares_hora(arr) -> tuple:
    """De um array de atenção por hora deriva KPIs escalares:
    (média, mínima, hora_da_mínima 0-23, rótulo '05h'). (None,…) se vazio."""
    nums = [float(x) for x in (arr or []) if isinstance(x, (int, float))]
    if not nums:
        return (None, None, None, None)
    minimo = min(nums)
    hora = nums.index(minimo)
    return (round(sum(nums) / len(nums), 1), round(minimo, 1), hora, f"{hora:02d}h")


def ingerir_horarios() -> int:
    """Ingere a série de atenção por hora (vw_estatisticas_empresa_grafico),
    que tem a coluna ARRAY `attention_level_media_hora` (24 valores). Snapshot
    por (empresa_id, _snapshot_data); deriva colunas escalares pros KPIs do
    painel. Relatório 05 (Horários Críticos)."""
    nome = tabela = "waker_horarios"
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        headers = api_auth.aplicar_auth(
            {"nome": nome, "auth": WAKER_AUTH}, {"Accept": "application/json"}
        )
        resp = _get_com_retry(
            f"{BASE_URL}/rest/v1/vw_estatisticas_empresa_grafico", headers
        )
        rows = resp.json()
        if not isinstance(rows, list) or not rows:
            ingestao_saude.marcar_sucesso(nome, 0, 0, 1)
            ingestao_historico.registrar(
                nome, status="ok", inseridos=0, ignorados=0, dias=1
            )
            return 0

        df = pd.json_normalize(rows)
        df.columns = [_sanitizar(str(c)) for c in df.columns]
        pk = _sanitizar("empresa_id")
        if pk not in df.columns:
            raise KeyError("Coluna 'empresa_id' ausente em vw_estatisticas_empresa_grafico.")
        df = df[df[pk].notna() & (df[pk].astype(str) != "")]

        arr_col = _sanitizar("attention_level_media_hora")
        if arr_col in df.columns:
            escalares = df[arr_col].map(_escalares_hora)
            df["atencao_media"] = [e[0] for e in escalares]
            df["atencao_minima"] = [e[1] for e in escalares]
            df["hora_critica"] = [e[2] for e in escalares]
            df["hora_critica_label"] = [e[3] for e in escalares]

        with sqlite3.connect(DB_PATH) as conn:
            n = _gravar_snapshot(conn, tabela, pk, df)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão waker '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(
            nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg
        )
        raise

    logger.info("Ingestão %s: snapshot gravado (%d linha(s)).", nome, n)
    ingestao_saude.marcar_sucesso(nome, n, 0, 1)
    ingestao_historico.registrar(nome, status="ok", inseridos=n, ignorados=0, dias=1)
    return n


# Eventos: lista por evento (id int como PK natural). Diferente das views
# agregadas — aqui o modelo é "refresh dos N mais recentes" (não snapshot por
# dia, não acúmulo infinito): a cada ciclo troca a tabela pelos EVENTOS_LIMITE
# eventos mais recentes. Mantém a tabela pequena (mapa rápido) e fresca.
EVENTOS_LIMITE = 3000
EVENTOS_SELECT = (
    "id,timestamp,behavior,emotion,latitude,longitude,speed_kmh,"
    "attention_level,motorista_nome,empresa_id"
)


def _garantir_tabela_simples(conn, tabela, colunas) -> None:
    """Cria a tabela (todas as colunas TEXT) se ausente; ALTER ADD pra colunas
    novas. Sem PK — a tabela é trocada inteira a cada ciclo."""
    existe = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tabela,)
    ).fetchone()
    if not existe:
        defs = ", ".join(f'"{c}" TEXT' for c in list(colunas) + ["_ingerido_em"])
        conn.execute(f'CREATE TABLE "{tabela}" ({defs})')
    cols_existentes = {
        r[1] for r in conn.execute(f'PRAGMA table_info("{tabela}")').fetchall()
    }
    for c in list(colunas) + ["_ingerido_em"]:
        if c not in cols_existentes:
            conn.execute(f'ALTER TABLE "{tabela}" ADD COLUMN "{c}" TEXT')


def ingerir_eventos() -> int:
    """Ingere os eventos mais recentes (view `eventos`) num refresh total.
    Relatórios 09 (compliance/uso indevido) e 10 (mapa)."""
    nome = tabela = "waker_eventos"
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        headers = api_auth.aplicar_auth(
            {"nome": nome, "auth": WAKER_AUTH}, {"Accept": "application/json"}
        )
        h = dict(headers)
        h["Range-Unit"] = "items"
        h["Range"] = f"0-{EVENTOS_LIMITE - 1}"
        url = (
            f"{BASE_URL}/rest/v1/eventos"
            f"?select={EVENTOS_SELECT}&order=timestamp.desc"
        )
        resp = _get_com_retry(url, h)
        rows = resp.json()
        if not isinstance(rows, list) or not rows:
            ingestao_saude.marcar_sucesso(nome, 0, 0, 1)
            ingestao_historico.registrar(nome, status="ok", inseridos=0, ignorados=0, dias=1)
            return 0

        df = pd.json_normalize(rows)
        df.columns = [_sanitizar(str(c)) for c in df.columns]
        ingerido_em = datetime.now().isoformat(timespec="seconds")

        with sqlite3.connect(DB_PATH) as conn:
            _garantir_tabela_simples(conn, tabela, df.columns)
            conn.execute(f'DELETE FROM "{tabela}"')
            cols = list(df.columns) + ["_ingerido_em"]
            cols_sql = ",".join(f'"{c}"' for c in cols)
            ph = ",".join(["?"] * len(cols))
            sql = f'INSERT INTO "{tabela}" ({cols_sql}) VALUES ({ph})'
            valores = []
            for _, row in df.iterrows():
                rec = [_para_sqlite(v) for v in row]
                rec.append(ingerido_em)
                valores.append(rec)
            conn.executemany(sql, valores)
            conn.commit()
        n = len(df)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.exception("Ingestão waker '%s' falhou", nome)
        ingestao_saude.marcar_erro(nome, msg)
        ingestao_historico.registrar(nome, status="erro", inseridos=0, ignorados=0, dias=1, mensagem=msg)
        raise

    logger.info("Ingestão %s: %d eventos recentes gravados.", nome, n)
    ingestao_saude.marcar_sucesso(nome, n, 0, 1)
    ingestao_historico.registrar(nome, status="ok", inseridos=n, ignorados=0, dias=1)
    return n


# Nomes lógicos das fontes do waker (pra UI de saúde em /admin/dados e o
# dispatcher de "Rodar agora"). Mantém a ordem de ingestão.
_FONTES_EXTRA = ["waker_motoristas", "waker_horarios", "waker_eventos"]


def fontes() -> list[str]:
    """Lista os nomes lógicos das fontes do waker (views snapshot + as
    dedicadas). Usado pela tela /admin/dados pra listar a saúde da ingestão."""
    return [v["nome"] for v in VIEWS] + list(_FONTES_EXTRA)


def ingerir_por_nome(nome: str) -> None:
    """Roda a ingestão de UMA fonte do waker pelo nome lógico (botão 'Rodar
    agora' da UI). Roteia pro caminho certo (snapshot vs dedicada)."""
    if nome in {v["nome"] for v in VIEWS}:
        ingerir_waker(nome)
    elif nome == "waker_motoristas":
        ingerir_motoristas()
    elif nome == "waker_horarios":
        ingerir_horarios()
    elif nome == "waker_eventos":
        ingerir_eventos()
    else:
        raise ValueError(f"Fonte waker '{nome}' desconhecida.")


def ingerir_todas_waker() -> None:
    """Ingere todas as fontes do waker. Falhas isoladas por fonte."""
    for cfg in VIEWS:
        try:
            ingerir_waker(cfg["nome"])
        except Exception:
            logger.exception("Ingestão waker '%s' falhou", cfg.get("nome"))
    for fn, rotulo in ((ingerir_motoristas, "waker_motoristas"),
                       (ingerir_horarios, "waker_horarios"),
                       (ingerir_eventos, "waker_eventos")):
        try:
            fn()
        except Exception:
            logger.exception("Ingestão waker '%s' falhou", rotulo)
