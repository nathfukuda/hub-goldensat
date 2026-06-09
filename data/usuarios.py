"""Carrega funcionários internos da Goldensat de data/usuarios.json.

Formato do arquivo (lista de dicts):

    [
      {"usuario": "joao",  "senha_hash": "$2b$12$..."},
      {"usuario": "maria", "senha_hash": "$2b$12$..."}
    ]

Admin gera os hashes com:
    python -c "from auth import gerar_hash_senha; print(gerar_hash_senha('SENHA'))"

e edita o JSON à mão (uma linha por funcionário). Sem CRUD pela UI por
enquanto — quando crescer, vira tela em /admin/usuarios.
"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

USUARIOS_FILE = Path(__file__).resolve().parent / "usuarios.json"


def _carregar() -> list[dict]:
    if not USUARIOS_FILE.is_file():
        return []
    try:
        data = json.loads(USUARIOS_FILE.read_text(encoding="utf-8"))
        return [u for u in data if isinstance(u, dict)]
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Erro lendo %s: %s", USUARIOS_FILE.name, e)
        return []


def buscar_hash(usuario: str) -> str | None:
    """Hash bcrypt da senha do funcionário; None se não encontrado."""
    alvo = (usuario or "").strip()
    if not alvo:
        return None
    for u in _carregar():
        if (u.get("usuario") or "").strip() == alvo:
            return u.get("senha_hash")
    return None
