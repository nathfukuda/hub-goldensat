"""Estado de saúde de cada operação — visto na bolinha do card e nos
KPIs globais da Home.

Persistência em memória (perde no restart e repopula na 1ª leitura). É
intencional: as fontes têm cache de 3h, então em poucos segundos após o
boot o estado volta pro mesmo lugar. Persistir em arquivo só agregaria
I/O sem ganho real — o sinal interessante ("a fonte tá ok AGORA?") é
sempre do último fetch real.
"""

import threading
from datetime import datetime, timedelta


def humanizar_tempo(dt: datetime) -> str:
    """'há instantes' / 'há 12 min' / 'há 3 h' / 'há 2 d'."""
    delta = datetime.now() - dt
    s = int(delta.total_seconds())
    if s < 60:
        return "há instantes"
    if s < 3600:
        return f"há {s // 60} min"
    if s < 86400:
        return f"há {s // 3600} h"
    return f"há {s // 86400} d"


# Janela "fresco": acima disto, o sinal vira amarelo no card e a fonte
# entra em "atrasado" no KPI global. 24h cobre fontes diárias (mais comum
# nas operações da Goldensat) sem disparar falso-positivo no almoço.
JANELA_FRESCO_H = 24


_lock = threading.Lock()
_estado: dict[str, dict] = {}


def marcar_sucesso(op_id: str) -> None:
    """Registra que `op_id` teve uma leitura real bem-sucedida agora."""
    if not op_id:
        return
    with _lock:
        _estado[op_id] = {
            "ultimo_status": "ok",
            "ultima_ok": datetime.now(),
            "ultimo_erro": None,
        }


def marcar_erro(op_id: str, mensagem: str | None) -> None:
    """Registra erro na última tentativa de leitura. Preserva o
    `ultima_ok` anterior (útil pra diferenciar "nunca funcionou" de
    "funcionava ontem mas agora caiu")."""
    if not op_id:
        return
    with _lock:
        atual = _estado.get(op_id, {})
        _estado[op_id] = {
            "ultimo_status": "erro",
            "ultima_ok": atual.get("ultima_ok"),
            "ultimo_erro": (mensagem or "").strip() or "Falha ao ler",
        }


def estado(op_id: str) -> dict:
    """Retorna `{status, ultima_ok, mensagem}` para uso na UI.

    `status` é um dos: "ok" (verde), "atrasado" (amarelo), "erro"
    (vermelho), "sem_dado" (cinza — nunca tentou ler ou tentou e nada
    veio). A UI usa esse rótulo direto pra escolher cor e ícone.
    """
    with _lock:
        atual = _estado.get(op_id)
    if not atual:
        return {"status": "sem_dado", "ultima_ok": None, "mensagem": None}

    ultimo_status = atual.get("ultimo_status")
    ultima_ok = atual.get("ultima_ok")
    mensagem = atual.get("ultimo_erro")

    if ultimo_status == "erro":
        return {"status": "erro", "ultima_ok": ultima_ok, "mensagem": mensagem}

    if ultima_ok and (datetime.now() - ultima_ok) > timedelta(hours=JANELA_FRESCO_H):
        return {"status": "atrasado", "ultima_ok": ultima_ok, "mensagem": None}

    return {"status": "ok", "ultima_ok": ultima_ok, "mensagem": None}


def estado_global(op_ids: list[str]) -> dict:
    """Conta operações em cada status. `op_ids` é a lista de operações
    consideradas no agregado (a Home passa só as ATIVAS)."""
    contagem = {"ok": 0, "atrasado": 0, "erro": 0, "sem_dado": 0}
    ultimas = []
    for op_id in op_ids:
        s = estado(op_id)
        contagem[s["status"]] += 1
        if s["ultima_ok"]:
            ultimas.append(s["ultima_ok"])
    contagem["total"] = len(op_ids)
    contagem["ultima_ok_geral"] = max(ultimas) if ultimas else None
    return contagem


def resetar(op_id: str | None = None) -> None:
    """Limpa o estado — útil em testes ou após reconfigurar a fonte."""
    with _lock:
        if op_id is None:
            _estado.clear()
        else:
            _estado.pop(op_id, None)
