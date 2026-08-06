"""Registro do momento da última carga REAL de dados de uma fonte.

"Real" = fetch que de fato bateu na fonte (cache miss no db_source), não
leitura servida do cache nem alteração de arquivo de config. Serve pro card
"Última Atualização" da home refletir quando os dados foram efetivamente
buscados — coerente com o auto-refresh de 3h.
"""

import threading
from datetime import datetime

_lock = threading.Lock()
_ultima: "datetime | None" = None


def registrar() -> None:
    """Marca agora como o momento da última carga real de dados."""
    global _ultima
    with _lock:
        _ultima = datetime.now()


def ultima() -> "datetime | None":
    with _lock:
        return _ultima


