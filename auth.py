import os
from pathlib import Path

from flask import has_request_context, session
from flask_bcrypt import check_password_hash, generate_password_hash

from data import usuarios as _usuarios_store

ADMIN_FLAG_FILE = Path(__file__).resolve().parent / ".admin"

# bcrypt: 12 rounds é o mínimo exigido (custo ~2^12). Subir aqui encarece
# proporcionalmente cada login/definição de senha.
BCRYPT_ROUNDS = 12


def gerar_hash_senha(senha: str) -> str:
    """Hash bcrypt (>=12 rounds) da senha. Retorna str para serializar no
    JSON da operação. Nunca registra/loga a senha em claro."""
    return generate_password_hash(senha, BCRYPT_ROUNDS).decode("utf-8")


def verificar_senha(senha_hash: str | None, senha: str | None) -> bool:
    """True se `senha` corresponde a `senha_hash`. Tolera entradas vazias
    sem levantar exceção (retorna False)."""
    if not senha_hash or not senha:
        return False
    try:
        return check_password_hash(senha_hash, senha)
    except (ValueError, TypeError):
        return False


# ============================================
# Login interno (admin + funcionário)
# ============================================

def _admin_credenciais() -> tuple[str, str | None]:
    """Lê usuário e hash da senha do admin do ambiente.

    Sem ADMIN_SENHA_HASH definido, login_admin sempre retorna False —
    o admin precisa ser configurado por env var antes de logar.
    """
    return (
        (os.environ.get("ADMIN_USUARIO") or "admin").strip(),
        os.environ.get("ADMIN_SENHA_HASH") or None,
    )


def admin_login_disponivel() -> bool:
    """True se ADMIN_SENHA_HASH está setado (admin pode logar)."""
    return _admin_credenciais()[1] is not None


def login_admin(usuario: str, senha: str) -> bool:
    """Confere as credenciais contra ADMIN_USUARIO/ADMIN_SENHA_HASH."""
    usuario_cfg, hash_cfg = _admin_credenciais()
    if not hash_cfg:
        return False
    if (usuario or "").strip() != usuario_cfg:
        return False
    return verificar_senha(hash_cfg, senha)


def login_funcionario(usuario: str, senha: str) -> bool:
    """Confere as credenciais contra data/usuarios.json."""
    senha_hash = _usuarios_store.buscar_hash(usuario)
    return verificar_senha(senha_hash, senha)


# ============================================
# Checks de sessão
# ============================================

def cliente_autenticado(operacao_id: str | None) -> bool:
    """True se a sessão Flask atual está autenticada para ESTA operação.

    Suporta grupo de acesso: a sessão guarda `operacoes_autenticadas` (lista
    das operações liberadas por um único login de grupo). Mantém fallback no
    `operacao_autenticada` (str) para sessões antigas criadas antes do grupo.

    Sem contexto de request (ex.: import time) retorna False. A expiração
    é controlada pelo PERMANENT_SESSION_LIFETIME configurado em app.py —
    quando o cookie expira a sessão volta vazia e isto vira False.
    """
    if not operacao_id or not has_request_context():
        return False
    autorizadas = session.get("operacoes_autenticadas")
    if autorizadas:
        return operacao_id in autorizadas
    return session.get("operacao_autenticada") == operacao_id


def is_admin() -> bool:
    """True se a sessão atual é de admin.

    Ordem: sessão (login via /login) > backdoor de dev (arquivo .admin) >
    override por env (IS_ADMIN=1, útil em ambientes onde criar o arquivo
    é complicado, ex.: Render).
    """
    if has_request_context() and session.get("role") == "admin":
        return True
    if ADMIN_FLAG_FILE.is_file():
        return True
    return os.environ.get("IS_ADMIN", "").strip().lower() in ("1", "true", "yes")


def is_funcionario() -> bool:
    """True se a sessão atual é de funcionário interno (não-admin)."""
    return has_request_context() and session.get("role") == "funcionario"


def usuario_autenticado() -> bool:
    """Admin OU funcionário interno — qualquer usuário Goldensat logado.

    Diferente de cliente_autenticado (que é por operação via /acesso/<token>).
    """
    return is_admin() or is_funcionario()
