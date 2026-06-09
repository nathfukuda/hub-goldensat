"""Estado dos ciclos de ingestão de APIs externas.

Espelha o padrão de `data/saude.py` (que rastreia saúde das leituras das
operações) — mas pra ingestão: a cada ciclo do scheduler em
`ingest_api.ingerir_api`, registramos o resultado por config. A UI
em `/admin/dados → API` lê esse estado pra mostrar "última execução há
1h · 14 inseridos · próximo em 2h" em vez de só ter o log.

Persistência em memória pelo mesmo motivo de saude.py: o scheduler roda
a cada 3h, então o estado se repopula naturalmente; persistir em arquivo
agregaria I/O sem ganho real.
"""

import threading
from datetime import datetime, timedelta


# Janela "saudável" — acima disto a UI marca o ciclo como atrasado. 4h
# cobre o intervalo de 3h do scheduler com uma folga; abaixo disso falsos
# positivos quando o ciclo demora pra rodar.
JANELA_OK_H = 4


_lock = threading.Lock()
_estado: dict[str, dict] = {}
_proxima_execucao: datetime | None = None


def marcar_sucesso(nome: str, inseridos: int, ignorados: int, dias: int) -> None:
    """Registra ciclo concluído com sucesso. `dias` é a quantidade de dias
    processados no ciclo (1 em runs normais; N no backfill)."""
    if not nome:
        return
    with _lock:
        _estado[nome] = {
            "ultimo_status": "ok",
            "ultima_ok": datetime.now(),
            "ultimo_erro": None,
            "inseridos": int(inseridos),
            "ignorados": int(ignorados),
            "dias": int(dias),
        }


def marcar_erro(nome: str, mensagem: str | None) -> None:
    """Registra falha no ciclo. Preserva `ultima_ok` do estado anterior
    (útil pra diferenciar 'nunca funcionou' de 'caiu agora')."""
    if not nome:
        return
    with _lock:
        atual = _estado.get(nome, {})
        _estado[nome] = {
            "ultimo_status": "erro",
            "ultima_ok": atual.get("ultima_ok"),
            "ultimo_erro": (mensagem or "").strip() or "Falha no ciclo",
            "inseridos": atual.get("inseridos", 0),
            "ignorados": atual.get("ignorados", 0),
            "dias": atual.get("dias", 0),
        }


def registrar_proxima_execucao(quando: datetime | None) -> None:
    """Scheduler avisa quando vai rodar o próximo ciclo. UI exibe
    'próximo em X' em humanizado. None desliga essa exibição."""
    global _proxima_execucao
    with _lock:
        _proxima_execucao = quando


def estado(nome: str) -> dict:
    """`{status, ultima_ok, mensagem, inseridos, ignorados, dias}`.
    `status` ∈ {ok, atrasado, erro, sem_dado}. Mesmo vocabulário do
    `data.saude` pra reusar cores/ícones na UI.

    Fonte de verdade: o HISTÓRICO em SQLite (data/raw/api_data.db,
    bind-mounted) — compartilhado entre o worker (que ingere) e o app (que
    mostra esta tela). Sem isso, com a ingestão no worker Celery, o app não
    enxergaria nada (o `_estado` in-memory é local ao processo). O in-memory
    fica só de fallback (instante antes do 1º registro / sem histórico)."""
    derivado = _estado_do_historico(nome)
    if derivado is not None:
        return derivado

    with _lock:
        atual = _estado.get(nome)
    if not atual:
        return {
            "status": "sem_dado", "ultima_ok": None, "mensagem": None,
            "inseridos": 0, "ignorados": 0, "dias": 0,
        }
    base = {
        "ultima_ok": atual.get("ultima_ok"),
        "mensagem": atual.get("ultimo_erro"),
        "inseridos": atual.get("inseridos", 0),
        "ignorados": atual.get("ignorados", 0),
        "dias": atual.get("dias", 0),
    }
    if atual.get("ultimo_status") == "erro":
        return {"status": "erro", **base}
    if base["ultima_ok"] and (datetime.now() - base["ultima_ok"]) > timedelta(hours=JANELA_OK_H):
        return {"status": "atrasado", **base, "mensagem": None}
    return {"status": "ok", **base, "mensagem": None}


def _estado_do_historico(nome: str) -> dict | None:
    """Deriva o estado atual da execução mais recente no histórico SQLite.
    None quando não há histórico (cai no fallback in-memory)."""
    # Import tardio: ingestao_historico bate em SQLite; evita custo no import
    # e qualquer ciclo de import.
    from data import ingestao_historico

    runs = ingestao_historico.listar(nome, limite=20)
    if not runs:
        return None
    ultimo = runs[0]
    ultima_ok = next(
        (r["quando"] for r in runs
         if r.get("status") == "ok" and isinstance(r.get("quando"), datetime)),
        None,
    )
    base = {
        "ultima_ok": ultima_ok,
        "mensagem": ultimo.get("mensagem"),
        "inseridos": ultimo.get("inseridos", 0),
        "ignorados": ultimo.get("ignorados", 0),
        "dias": ultimo.get("dias", 0),
    }
    if ultimo.get("status") == "erro":
        return {"status": "erro", **base}
    quando = ultimo.get("quando")
    if isinstance(quando, datetime) and (datetime.now() - quando) > timedelta(hours=JANELA_OK_H):
        return {"status": "atrasado", **base, "mensagem": None}
    return {"status": "ok", **base, "mensagem": None}


def proxima_execucao() -> datetime | None:
    """Quando o scheduler vai rodar o próximo ciclo (None = não programado)."""
    with _lock:
        return _proxima_execucao


def estado_global(nomes: list[str]) -> dict:
    """Contagem agregada — usado pra um KPI futuro tipo 'APIs com erro'."""
    cont = {"ok": 0, "atrasado": 0, "erro": 0, "sem_dado": 0}
    for n in nomes:
        cont[estado(n)["status"]] += 1
    cont["total"] = len(nomes)
    return cont


def resetar() -> None:
    """Limpa o estado — usado em testes."""
    global _proxima_execucao
    with _lock:
        _estado.clear()
        _proxima_execucao = None
