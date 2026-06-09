"""Cache simples com TTL (time-to-live), thread-safe.

Usado pra não refazer a mesma consulta a banco remoto a cada callback do
Dash (cada interação dispara vários callbacks que carregam os mesmos dados).
É infra compartilhada — não acopla as páginas entre si.
"""

import threading
import time
from typing import Any, Callable

_lock = threading.Lock()
_store: dict[Any, tuple[float, Any]] = {}


def get_or_set(chave: Any, produtor: Callable[[], Any], ttl: float) -> Any:
    """Retorna o valor cacheado se ainda fresco; senão produz, guarda e retorna.

    Exceções do `produtor` NÃO são cacheadas (erro de banco deve poder ser
    retentado na próxima).
    """
    agora = time.monotonic()
    with _lock:
        hit = _store.get(chave)
        if hit is not None and (agora - hit[0]) < ttl:
            return hit[1]

    valor = produtor()  # fora do lock: produção pode ser lenta (rede)

    with _lock:
        _store[chave] = (time.monotonic(), valor)
    return valor


def invalidar(prefixo: Any = None) -> None:
    """Limpa o cache todo, ou só as chaves cujo 1º elemento == prefixo."""
    with _lock:
        if prefixo is None:
            _store.clear()
            return
        for k in [k for k in _store if isinstance(k, tuple) and k and k[0] == prefixo]:
            _store.pop(k, None)


def estatisticas() -> dict:
    """Snapshot do cache pra diagnóstico: total de entradas + contagem
    por prefixo (1º elemento da chave-tupla). Não revela valores."""
    with _lock:
        chaves = list(_store.keys())
    por_prefixo: dict[str, int] = {}
    for k in chaves:
        prefixo = str(k[0]) if isinstance(k, tuple) and k else "(simples)"
        por_prefixo[prefixo] = por_prefixo.get(prefixo, 0) + 1
    return {"total": len(chaves), "por_prefixo": por_prefixo}
