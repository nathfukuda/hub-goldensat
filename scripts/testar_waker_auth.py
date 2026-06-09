"""Teste manual da renovação de token do waker (Supabase/PostgREST).

Roda fora do Celery e do Docker — só valida que o login funciona e que o
token autoriza na API de dados, ANTES de montar a ingestão.

Uso:
  1) Preencha no .env:
       WAKER_APIKEY=...        (header apikey — obrigatório)
       WAKER_EMAIL=...         (login)
       WAKER_SENHA=...         (login)
  2) Rode da raiz do projeto:
       python scripts/testar_waker_auth.py

Saída esperada (sucesso):
  [1/2] Login ... OK — token obtido, expira às HH:MM:SS
  [2/2] Ping na API de dados ... OK (HTTP 200, N registros)

Nenhum segredo é impresso. Em caso de falha, mostra o motivo (credencial
ausente, login recusado, etc.) sem vazar valores.
"""

import os
import sys
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))


def _carregar_dotenv() -> None:
    """Mesmo loader do app.py/celery_app.py — o script roda standalone, então
    precisa puxar o .env por conta própria."""
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    for linha in env_file.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        chave = chave.strip()
        valor = valor.strip().strip('"').strip("'")
        if chave and chave not in os.environ:
            os.environ[chave] = valor


_carregar_dotenv()

from data import api_auth  # noqa: E402  (depois do sys.path + dotenv)

# Bloco auth do waker. Mesmo shape que vai pro api_configs.json depois — aqui
# inline pra o teste não depender de uma config persistida. Segredos vêm das
# env vars; aqui só os nomes delas.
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

# View leve pra o ping de dados: limit=1 só pra checar que apikey+Bearer
# autorizam (HTTP 200). Não interpreta o conteúdo.
VIEW_PING = "mv_estatisticas_empresa_total"


def main() -> int:
    cfg = {"nome": "waker", "auth": WAKER_AUTH}

    # Pré-checagem amigável das env vars (antes de bater na rede).
    apikey = (os.environ.get("WAKER_APIKEY") or "").strip()
    email = (os.environ.get("WAKER_EMAIL") or "").strip()
    senha = (os.environ.get("WAKER_SENHA") or "").strip()
    token_fixo = (os.environ.get("WAKER_TOKEN") or "").strip()
    if not apikey:
        print("[ERRO] WAKER_APIKEY não está no .env. Preencha e rode de novo.")
        return 1
    if not (email and senha) and not token_fixo:
        print(
            "[ERRO] Defina WAKER_EMAIL + WAKER_SENHA (login renovável) "
            "OU WAKER_TOKEN (token fixo) no .env."
        )
        return 1

    # [1/2] Login / obtenção do token via api_auth.
    print("[1/2] Login ...", end=" ", flush=True)
    res = api_auth.testar(cfg)
    if not res["ok"]:
        print("FALHOU")
        print("   motivo:", res["mensagem"])
        return 1
    expira = res["expira_em"] or "(token fixo, sem expiração)"
    print(f"OK — token obtido, expira às {expira}")

    # [2/2] Ping real na API de dados com o token recém-obtido.
    print("[2/2] Ping na API de dados ...", end=" ", flush=True)
    headers = api_auth.aplicar_auth(cfg, {"Accept": "application/json"})
    url = f"{BASE_URL}/rest/v1/{VIEW_PING}?limit=1"
    try:
        resp = requests.get(url, headers=headers, timeout=15)
    except requests.RequestException as e:
        print("FALHOU")
        print("   erro de rede:", e)
        return 1
    if resp.status_code == 200:
        try:
            n = len(resp.json())
        except ValueError:
            n = "?"
        print(f"OK (HTTP 200, {n} registro(s))")
        print("\n[OK] Renovação de token e autorização na API funcionando.")
        return 0

    print(f"FALHOU (HTTP {resp.status_code})")
    # 401/403 aqui = token não autoriza nessa view (apikey errada, JWT sem
    # permissão, ou nome da view diferente). Mostra um trecho curto do corpo
    # pra diagnóstico, sem despejar tudo.
    print("   resposta:", (resp.text or "")[:300])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
