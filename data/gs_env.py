"""Config da API GS Controller lida do ambiente (.env).

Isolado num módulo próprio pra o segredo (token) e a base ficarem num único
lugar, fora do git. O .env é carregado no boot por app._carregar_dotenv (e o
espelho em celery_app), então aqui é só ler os.environ.

Env vars esperadas:
    NESTLE_API_BASE   base sem barra final, ex.: https://controller.exemplo.com
    NESTLE_API_TOKEN  token fixo combinado (vai como Authorization: Bearer …)
"""

import os


def base_url() -> str:
    """Base da API, sem barra final. Vazio se não configurada."""
    base = (os.environ.get("NESTLE_API_BASE") or "").strip().rstrip("/")
    if not base:
        raise RuntimeError(
            "NESTLE_API_BASE ausente no .env (ex.: https://dominio-do-controller)."
        )
    return base


def token() -> str:
    """Token fixo da API. Vazio se não configurado."""
    return (os.environ.get("NESTLE_API_TOKEN") or "").strip()
