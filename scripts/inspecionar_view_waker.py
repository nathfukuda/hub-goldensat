"""Inspeciona o schema real de uma view do waker (PostgREST), usando a auth
já validada. Objetivo: ver as colunas/tipos que a API DEVOLVE antes de
desenhar a ingestão — os nomes na collection do Postman são suposições.

Uso (da raiz do projeto):
    python scripts/inspecionar_view_waker.py
    python scripts/inspecionar_view_waker.py vw_estatisticas_empresa_grafico

Sem segredos na saída. Mostra: nº de linhas, colunas, tipos e a 1ª linha.
"""

import json
import os
import sys
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))


def _carregar_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    for linha in env_file.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        if chave.strip() and chave.strip() not in os.environ:
            os.environ[chave.strip()] = valor.strip().strip('"').strip("'")


_carregar_dotenv()

from data import api_auth  # noqa: E402

BASE_URL = "https://api.goldensat.wakerapp.com.br"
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


def main() -> int:
    view = sys.argv[1] if len(sys.argv) > 1 else "mv_estatisticas_empresa_total"
    cfg = {"nome": "waker", "auth": WAKER_AUTH}

    try:
        headers = api_auth.aplicar_auth(cfg, {"Accept": "application/json"})
    except api_auth.AuthError as e:
        print("[ERRO] auth:", e)
        return 1

    # Sem ?select= → traz TODAS as colunas reais. limit=3 pra amostrar.
    url = f"{BASE_URL}/rest/v1/{view}?limit=3"
    print(f"GET /rest/v1/{view}?limit=3\n")
    try:
        resp = requests.get(url, headers=headers, timeout=20)
    except requests.RequestException as e:
        print("[ERRO] rede:", e)
        return 1

    if resp.status_code != 200:
        print(f"[ERRO] HTTP {resp.status_code}")
        print((resp.text or "")[:400])
        return 1

    dados = resp.json()
    if not isinstance(dados, list) or not dados:
        print("Resposta vazia ou inesperada:", str(dados)[:300])
        return 1

    primeira = dados[0]
    print(f"Linhas retornadas (amostra): {len(dados)}")
    print(f"Colunas ({len(primeira)}):\n")
    for col, val in primeira.items():
        tipo = type(val).__name__
        amostra = json.dumps(val, ensure_ascii=False)
        if len(amostra) > 60:
            amostra = amostra[:60] + "…"
        print(f"  {col:<28} {tipo:<8} = {amostra}")

    print("\n1ª linha completa (JSON):")
    print(json.dumps(primeira, ensure_ascii=False, indent=2)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
