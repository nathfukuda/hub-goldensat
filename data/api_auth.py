"""Renovação automática de token por operação de API.

Cada config em api_configs.json pode ter um bloco opcional "auth". Quando
presente, o ingest_api pede o token a este módulo ANTES de cada request — o
token fica em cache e só é renovado quando expira. Assim o dashboard não
quebra quando o token da API externa vence (era o caso do waker, cujo JWT
Supabase expira em 1h).

Estratégias suportadas (campo auth["tipo"]):

  - "bearer": login estilo Supabase/PostgREST. Faz POST no endpoint de auth
    com e-mail/senha (password grant) e recebe um JWT com expires_in. Injeta
    dois headers na request de dados:
        apikey:        <apikey>
        Authorization: Bearer <access_token>
    Se não houver e-mail/senha (só um token fixo), usa o token estático e
    nunca renova — cobre o caso de quem cola um service_role/anon key direto.

A JSL (StandardApiAction, token jsession na URL) NÃO usa este módulo: ela
não tem bloco "auth", então aplicar_auth() é no-op pra ela.

Segredos (apikey, e-mail, senha, token) NUNCA ficam no JSON — o bloco auth
só guarda o NOME da env var (ex.: "apikey_env": "WAKER_APIKEY") e o valor é
lido de os.environ. Assim o api_configs.json pode ir pro git sem vazar
credencial.

Cache: em memória, por processo. Com Celery prefork (vários processos) cada
worker mantém seu próprio cache e faz seu próprio login — irrelevante no
escopo atual (1 worker, 1 ciclo/h). Pra escalar pra N workers, mover o cache
pro Redis que já sobe pro broker (TTL = expires_in) elimina o re-login por
processo.
"""

import logging
import os
import threading
from datetime import datetime, timedelta
from typing import Any

import requests

logger = logging.getLogger(__name__)

# Timeout do login: curto, porque é uma chamada leve (troca credencial por
# token). Se o endpoint de auth estiver lento, melhor falhar rápido e logar
# do que segurar o ciclo de ingestão.
_TIMEOUT_LOGIN_SEG = 15

# Renova o token um pouco ANTES de expirar de fato — evita a corrida em que
# o token vence no meio da janela de uso (o ciclo de ingestão pode levar
# dezenas de segundos). 120s de folga é suficiente.
_MARGEM_SEG = 120

# Cache de token por config: nome -> (token, expira_em | None). expira_em
# None = token estático que nunca renova.
_cache: dict[str, tuple[str, datetime | None]] = {}
_lock = threading.Lock()


class AuthError(RuntimeError):
    """Falha ao obter/renovar token (credencial ausente, login recusado)."""


def _env(nome_var: str | None) -> str:
    """Lê uma env var pelo nome guardado no bloco auth. Vazio se ausente."""
    if not nome_var:
        return ""
    return (os.environ.get(nome_var) or "").strip()


def _extrair(payload: Any, campo: str) -> Any:
    """Pega auth[campo] do JSON de resposta, suportando caminho com ponto
    (ex.: 'data.access_token'). A maioria dos provedores devolve o token no
    top-level, mas o caminho aninhado sai de graça."""
    atual = payload
    for parte in campo.split("."):
        if not isinstance(atual, dict):
            return None
        atual = atual.get(parte)
    return atual


def _login_bearer(nome: str, auth: dict) -> tuple[str, datetime | None]:
    """Executa o password grant e devolve (token, expira_em).

    Espera um JSON com o token em auth['token_campo'] (default 'access_token')
    e, opcionalmente, o TTL em auth['expira_campo'] (default 'expires_in',
    em segundos). Sem expires_in na resposta, cai pro auth['ttl_min'].
    """
    apikey = _env(auth.get("apikey_env"))
    email = _env(auth.get("email_env"))
    senha = _env(auth.get("senha_env"))

    if not auth.get("login_url"):
        raise AuthError(f"auth de '{nome}' sem login_url.")
    if not email or not senha:
        raise AuthError(
            f"auth de '{nome}': defina {auth.get('email_env')} e "
            f"{auth.get('senha_env')} no .env para o login (password grant)."
        )

    headers = {"Content-Type": "application/json"}
    # Supabase exige o apikey também na chamada de auth, não só nas de dados.
    if apikey:
        headers["apikey"] = apikey

    try:
        resp = requests.post(
            auth["login_url"],
            json={"email": email, "password": senha},
            headers=headers,
            timeout=_TIMEOUT_LOGIN_SEG,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as e:
        raise AuthError(f"login de '{nome}' falhou: {e}") from e
    except ValueError as e:
        raise AuthError(f"resposta de login de '{nome}' não é JSON: {e}") from e

    token = _extrair(payload, auth.get("token_campo") or "access_token")
    if not token or not isinstance(token, str):
        raise AuthError(
            f"login de '{nome}' não devolveu "
            f"'{auth.get('token_campo') or 'access_token'}' na resposta."
        )

    expira_em = _calcular_expiracao(payload, auth)
    logger.info(
        "Token de '%s' renovado via login (expira %s).",
        nome,
        expira_em.isoformat(timespec="seconds") if expira_em else "—",
    )
    return token, expira_em


def _calcular_expiracao(payload: Any, auth: dict) -> datetime | None:
    """Decide quando o token vence. Prefere o expires_in da resposta; senão
    usa ttl_min da config. Aplica a margem de segurança. None só se não
    houver nenhuma das duas informações (raro — então tratamos como sem
    expiração e renovamos na próxima por garantia via ttl)."""
    segundos = _extrair(payload, auth.get("expira_campo") or "expires_in")
    if not isinstance(segundos, (int, float)):
        ttl_min = auth.get("ttl_min")
        if not ttl_min:
            return None
        segundos = float(ttl_min) * 60
    folga = max(float(segundos) - _MARGEM_SEG, 30)
    return datetime.now() + timedelta(seconds=folga)


def obter_token(nome: str, auth: dict) -> str:
    """Devolve um token válido pra config 'nome', renovando se preciso.

    Caminho do token estático (cenário A): se auth tem 'token_env' apontando
    pra uma env var preenchida e NÃO tem e-mail/senha, usa esse token direto
    e não renova.
    """
    with _lock:
        token_estatico = _env(auth.get("token_env"))
        tem_credenciais = _env(auth.get("email_env")) and _env(auth.get("senha_env"))

        if token_estatico and not tem_credenciais:
            # Token fixo: cacheia uma vez, expira_em=None (nunca renova).
            _cache[nome] = (token_estatico, None)
            return token_estatico

        cached = _cache.get(nome)
        if cached:
            token, expira_em = cached
            if expira_em is None or datetime.now() < expira_em:
                return token

        token, expira_em = _login_bearer(nome, auth)
        _cache[nome] = (token, expira_em)
        return token


def aplicar_auth(cfg: dict, headers: dict) -> dict:
    """Injeta os headers de auth da config sobre `headers` e devolve o novo
    dict. No-op se a config não tiver bloco 'auth' (ex.: JSL).

    Não muta o dict recebido — devolve uma cópia, pra não contaminar headers
    base reusados entre chamadas.
    """
    auth = cfg.get("auth")
    if not auth:
        return headers

    novos = dict(headers)
    tipo = (auth.get("tipo") or "bearer").lower()

    if tipo == "bearer":
        apikey = _env(auth.get("apikey_env"))
        if apikey:
            novos["apikey"] = apikey
        token = obter_token(cfg["nome"], auth)
        novos["Authorization"] = f"Bearer {token}"
        return novos

    raise AuthError(
        f"auth de '{cfg.get('nome')}': tipo '{tipo}' não suportado "
        f"(use 'bearer')."
    )


def invalidar(nome: str | None = None) -> None:
    """Descarta token(s) em cache — força re-login na próxima request. Útil
    quando a API rejeita o token antes do expira_em previsto (revogação)."""
    with _lock:
        if nome is None:
            _cache.clear()
        else:
            _cache.pop(nome, None)


def testar(cfg: dict) -> dict:
    """Tenta obter o token agora e reporta o resultado, sem ingerir dados.
    Pensado pra um botão 'Testar conexão' na tela de admin (follow-up).
    Não levanta — devolve {ok, mensagem, expira_em}."""
    auth = cfg.get("auth")
    if not auth:
        return {"ok": False, "mensagem": "Config sem bloco auth.", "expira_em": None}
    try:
        invalidar(cfg["nome"])
        obter_token(cfg["nome"], auth)
        _, expira_em = _cache.get(cfg["nome"], ("", None))
        return {
            "ok": True,
            "mensagem": "Login OK, token obtido.",
            "expira_em": expira_em.isoformat(timespec="seconds") if expira_em else None,
        }
    except AuthError as e:
        return {"ok": False, "mensagem": str(e), "expira_em": None}
