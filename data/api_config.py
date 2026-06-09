"""Persistência das configs de ingestão de APIs externas.

A leitura dos dados em si é feita pelo data/ingest_api.py, que roda em
loop pelo data/scheduler.py e escreve em data/raw/api_data.db. O Hub
sempre lê do banco (via DatabaseDataSource), nunca direto da API — assim
o dashboard fica resiliente a quedas/lentidão do endpoint externo.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import TypedDict


CONFIG_PATH = Path(__file__).resolve().parent / "api_configs.json"


class APIConfig(TypedDict, total=False):
    nome: str
    dashboard_id: str
    url_externo: str
    url_template: str       # URL com {begintime} e {endtime} para substituir por dia
    headers: str            # JSON string com headers HTTP (opcional)
    chave_unica: str        # campo do JSON usado como PK pra deduplicar inserts
    tabela_destino: str     # nome da tabela SQLite onde os dados ficam
    dias_backfill: int      # quantos dias para trás buscar no primeiro run
    criado_em: str
    # Bloco opcional de autenticação com renovação automática de token. Quando
    # presente, data/api_auth.py injeta os headers (apikey + Bearer) e renova
    # o token quando vence. Ausente (ex.: JSL) = sem auth gerenciada. Segredos
    # ficam no .env; aqui só vão os NOMES das env vars. Shape esperado:
    #   {
    #     "tipo": "bearer",
    #     "login_url": "https://.../auth/v1/token?grant_type=password",
    #     "ttl_min": 60,
    #     "apikey_env": "WAKER_APIKEY",
    #     "email_env": "WAKER_EMAIL",
    #     "senha_env": "WAKER_SENHA",
    #     "token_env": "WAKER_TOKEN",     # fallback estático (sem renovação)
    #     "token_campo": "access_token",
    #     "expira_campo": "expires_in"
    #   }
    auth: dict


def carregar() -> list[APIConfig]:
    if not CONFIG_PATH.exists():
        return []
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def salvar_tudo(configs: list[APIConfig]) -> None:
    CONFIG_PATH.write_text(
        json.dumps(configs, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def adicionar(
    *,
    nome: str,
    dashboard_id: str,
    url_template: str,
    chave_unica: str = "guid",
    tabela_destino: str = "",
    dias_backfill: int = 30,
    headers: str = "",
    url_externo: str = "",
    auth: dict | None = None,
) -> APIConfig:
    configs = carregar()
    novo: APIConfig = {
        "nome": nome,
        "dashboard_id": dashboard_id,
        "url_externo": url_externo,
        "url_template": url_template,
        "headers": headers,
        "chave_unica": chave_unica or "guid",
        "tabela_destino": tabela_destino or f"api_{nome}",
        "dias_backfill": int(dias_backfill or 30),
        "criado_em": datetime.now().isoformat(timespec="seconds"),
    }
    # Só grava o bloco auth quando existe — mantém as configs antigas (JSL)
    # limpas, sem uma chave "auth": null pendurada.
    if auth:
        novo["auth"] = auth
    configs = [c for c in configs if c["nome"] != nome]
    configs.append(novo)
    salvar_tudo(configs)
    return novo


def remover(nome: str) -> None:
    configs = [c for c in carregar() if c["nome"] != nome]
    salvar_tudo(configs)
