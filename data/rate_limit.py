"""Rate limit em memória para a tela de acesso por token.

Bloqueia pares (token, IP) após muitas falhas de senha numa janela curta —
freia brute-force sem trancar a operação inteira só porque um IP atacante
errou muito (outros IPs legítimos da mesma operação continuam tentando).

Estado é por processo. Restart limpa tudo, e múltiplos workers gunicorn
não compartilham — quando for pra produção com mais de 1 worker, mover
pra Redis com mesma API.

bcrypt(12 rounds) em auth.verificar_senha já custa ~200ms por tentativa;
o rate limit aqui é a segunda camada (limita volume, não só velocidade).
"""

import threading
import time
from collections import deque
from typing import Hashable

# 5 falhas em 10 min disparam lockout de 15 min — números conservadores
# pensando em senha definida pelo admin (curta, decorável) e usuário
# legítimo que esqueceu/digitou errado, que ainda tem 5 tentativas antes
# de ser bloqueado.
MAX_TENTATIVAS = 5
JANELA_TENTATIVAS_SEG = 10 * 60
LOCKOUT_SEG = 15 * 60

_lock = threading.Lock()
_tentativas: dict[Hashable, deque[float]] = {}
_bloqueios: dict[Hashable, float] = {}  # chave → timestamp em que expira


def esta_bloqueado(chave: Hashable) -> tuple[bool, int]:
    """(bloqueado, segundos_restantes). Limpa entradas já expiradas."""
    agora = time.monotonic()
    with _lock:
        ate = _bloqueios.get(chave)
        if ate is None:
            return False, 0
        if agora >= ate:
            _bloqueios.pop(chave, None)
            return False, 0
        return True, int(ate - agora)


def registrar_falha(chave: Hashable) -> tuple[bool, int]:
    """Registra uma falha. Retorna (bloqueio_disparado_ou_ativo, segundos_restantes).

    Se já está bloqueado, retorna o tempo restante sem acumular nova entrada
    (o lockout absorve novas tentativas). Quando o número de falhas dentro
    da janela atinge MAX_TENTATIVAS, dispara o lockout e zera o contador.
    """
    agora = time.monotonic()
    with _lock:
        ate = _bloqueios.get(chave)
        if ate is not None and agora < ate:
            return True, int(ate - agora)

        dq = _tentativas.setdefault(chave, deque())
        dq.append(agora)
        janela_inicio = agora - JANELA_TENTATIVAS_SEG
        while dq and dq[0] < janela_inicio:
            dq.popleft()

        if len(dq) >= MAX_TENTATIVAS:
            _bloqueios[chave] = agora + LOCKOUT_SEG
            dq.clear()
            return True, LOCKOUT_SEG
        return False, 0


def registrar_sucesso(chave: Hashable) -> None:
    """Login OK: limpa falhas/bloqueio dessa chave."""
    with _lock:
        _tentativas.pop(chave, None)
        _bloqueios.pop(chave, None)
