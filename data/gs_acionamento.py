"""Cliente da API de dashboard do GS Acionamento (gsacionamento).

Diferente das demais fontes do Hub, esta NÃO é ingerida: o gsacionamento
redireciona o usuário já autenticado para /dashboard/?token=...&tipo=...&id=...
e a página busca os dados AO VIVO com o token DRF daquele usuário. A API
devolve o painel já agregado (resumo + gráficos + rankings), variando por
quem é o usuário:

    tipo=admin     → GET {BASE}/api/dashboard/admin/
    tipo=comercial → GET {BASE}/api/comercial/dashboard/
    tipo=cliente   → GET {BASE}/api/cliente/dashboard/

O `id` da URL é só contexto — a API identifica o usuário pelo token.
Filtro de período opcional: ?inicio=YYYY-MM-DD&fim=YYYY-MM-DD.

Segurança: o token é credencial de usuário; NUNCA é logado (só o tipo e o
status HTTP entram no log).
"""

import logging
import os
import time

import requests

from data.schema import KPI

logger = logging.getLogger(__name__)

# Servidor de teste por padrão; em produção o gsacionamento aponta para o
# domínio real via GS_BASE_URL no .env. Sem barra final (montamos os paths).
_BASE_PADRAO = "http://10.0.3.211:8000"

# Endpoint por tipo de usuário. O admin foge do padrão (/api/dashboard/admin/);
# os demais são /api/<tipo>/dashboard/ (ver doc dashboards-externos.md).
# 'financeiro' não tem endpoint ainda (visão definida em reunião) — fica de fora.
_ENDPOINTS = {
    "admin": "/api/dashboard/admin/",
    "comercial": "/api/comercial/dashboard/",
    "cliente": "/api/cliente/dashboard/",
    "coordenador": "/api/coordenador/dashboard/",
    "gerente": "/api/gerente/dashboard/",
}

TIPOS_VALIDOS = tuple(_ENDPOINTS)

_TIMEOUT_SEG = 20


class GSAcionamentoError(Exception):
    """Falha amigável ao buscar o dashboard. `mensagem` já é apresentável ao
    usuário; `status` é o HTTP quando houve resposta (None em erro de rede)."""

    def __init__(self, mensagem: str, status: int | None = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status


def base_url() -> str:
    """URL base do gsacionamento (env GS_BASE_URL, sem barra final)."""
    return (os.environ.get("GS_BASE_URL") or _BASE_PADRAO).rstrip("/")


def admin_token() -> str | None:
    """Token DRF de serviço (usuário admin do gsacionamento) usado quando a
    página é aberta DE DENTRO do Hub, sem token na URL — aí mostramos o painel
    geral (tipo=admin) com este token. Fica só no servidor (env GS_ADMIN_TOKEN);
    nunca é enviado ao navegador. None se não configurado."""
    return (os.environ.get("GS_ADMIN_TOKEN") or "").strip() or None


def gerar_token(username: str, password: str) -> dict:
    """Gera o token DRF do admin via POST /api/dashboard/token/ (faz uma vez;
    o token não expira). Retorna o JSON {token, user_id, username}. Levanta
    GSAcionamentoError em falha. Utilitário p/ obter o valor de GS_ADMIN_TOKEN
    — NÃO é chamado no fluxo normal da página."""
    url = base_url() + "/api/dashboard/token/"
    try:
        resp = requests.post(
            url, json={"username": username, "password": password},
            timeout=_TIMEOUT_SEG,
        )
    except requests.RequestException as e:
        raise GSAcionamentoError(f"Falha de rede ao gerar token: {e}") from e
    if resp.status_code in (400, 401, 403):
        raise GSAcionamentoError(
            "Usuário ou senha inválidos para gerar o token.", status=resp.status_code)
    if not resp.ok:
        raise GSAcionamentoError(
            f"Erro {resp.status_code} ao gerar token.", status=resp.status_code)
    return resp.json()


def buscar_dashboard(
    token: str,
    tipo: str,
    inicio: str | None = None,
    fim: str | None = None,
    timeout: int | None = None,
    cliente_id: "str | int | None" = None,
) -> dict:
    """Busca o dashboard do `tipo` com o `token` do usuário. Devolve o JSON
    como dict. Levanta GSAcionamentoError com mensagem pronta em qualquer
    falha (params inválidos, rede, 401/403/4xx/5xx, resposta não-JSON).

    `timeout` sobrepõe o default (_TIMEOUT_SEG) — o card da Home usa um valor
    curto pra não travar a varredura se a API estiver lenta."""
    if not token or not tipo:
        raise GSAcionamentoError("Acesso inválido: token ou tipo ausente na URL.")
    tipo = tipo.strip().lower()
    caminho = _ENDPOINTS.get(tipo)
    if caminho is None:
        raise GSAcionamentoError(f"Tipo de acesso desconhecido: '{tipo}'.")

    url = base_url() + caminho
    params = {}
    if inicio:
        params["inicio"] = inicio
    if fim:
        params["fim"] = fim
    # Admin vendo a visão de um cliente específico: a API exige ?cliente_id=X
    # (o próprio cliente é resolvido pelo token dele, sem isso).
    if tipo == "cliente" and cliente_id:
        params["cliente_id"] = cliente_id

    try:
        resp = requests.get(
            url,
            headers={"Authorization": f"Token {token}"},
            params=params or None,
            timeout=timeout or _TIMEOUT_SEG,
        )
    except requests.RequestException as e:
        # Log sem token nem querystring (params ficam fora da msg).
        logger.warning("GS Acionamento (%s): falha de rede: %s", tipo, e)
        raise GSAcionamentoError(
            "Não foi possível conectar ao servidor do GS Acionamento. "
            "Tente novamente em alguns instantes."
        ) from e

    if resp.status_code == 401:
        raise GSAcionamentoError(
            "Sessão expirada ou token inválido. Volte ao GS Acionamento e "
            "abra o dashboard novamente.",
            status=401,
        )
    if resp.status_code == 403:
        raise GSAcionamentoError(
            "Você não tem permissão para acessar este painel.", status=403
        )
    if resp.status_code >= 500:
        logger.warning("GS Acionamento (%s): HTTP %s", tipo, resp.status_code)
        raise GSAcionamentoError(
            "O GS Acionamento está indisponível no momento. Tente mais tarde.",
            status=resp.status_code,
        )
    if not resp.ok:
        logger.warning("GS Acionamento (%s): HTTP %s", tipo, resp.status_code)
        raise GSAcionamentoError(
            f"Não foi possível carregar o painel (erro {resp.status_code}).",
            status=resp.status_code,
        )

    try:
        return resp.json()
    except ValueError as e:
        logger.warning("GS Acionamento (%s): resposta não-JSON", tipo)
        raise GSAcionamentoError(
            "O servidor devolveu uma resposta inesperada. Tente novamente."
        ) from e


# ============================================
# KPIs do card da Home (resumo admin ao vivo)
# ============================================

# Cache curto: a Home recomputa KPIs a cada render/busca. Sem cache, cada
# carregamento da Home dispararia um GET na API admin. 60s mantém o card
# fresco sem martelar o gsacionamento.
_KPIS_TTL_SEG = 60
# Cache NEGATIVO: quando a API está fora, NÃO re-tenta a cada render (senão a
# Home trava ~timeout por carregamento esperando um servidor morto). Após uma
# falha, segura 30s antes de tentar de novo — a Home volta instantânea.
_KPIS_ERRO_TTL_SEG = 30
# Timeout curto no fetch do card: é best-effort e roda no caminho da Home;
# um servidor fora não pode segurar a Home por muito tempo.
_KPIS_TIMEOUT_SEG = 4
_kpis_cache: dict = {"ts": 0.0, "val": None, "erro_ts": 0.0}

# Cores dos mini-KPIs do card — paleta da LOGO (ouro do brasão + verdes).
_COR_KPI = {"ouro": "#E7B800", "verde": "#2FAE4F", "azul": "#0B5E2A", "roxo": "#1B7A38"}


def _fmt_int_card(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt_money_card(v) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    # Compacto pro card: milhares = "k", milhões = "mi" (evita números largos
    # estourando o mini-card). Ex.: 13867 -> "R$ 13,9 mil".
    if abs(n) >= 1_000_000:
        return f"R$ {n / 1_000_000:.1f} mi".replace(".", ",")
    if abs(n) >= 1_000:
        return f"R$ {n / 1_000:.1f} mil".replace(".", ",")
    return f"R$ {n:.0f}"


def kpis_card_admin() -> "list[KPI] | None":
    """KPIs headline do card da Home (Acionamentos, Concluídos, Faturamento,
    Lucro), buscando o resumo admin AO VIVO. Best-effort: sem token ou em
    qualquer falha/timeout, retorna None (o card só fica sem KPIs). Cacheado
    por _KPIS_TTL_SEG e com timeout curto pra não travar a Home."""
    token = admin_token()
    if not token:
        return None
    agora = time.time()
    cache = _kpis_cache
    if cache["val"] is not None and (agora - cache["ts"]) < _KPIS_TTL_SEG:
        return cache["val"]
    # Falhou há pouco? Não re-tenta agora (evita travar a Home por timeout a
    # cada render enquanto o gsacionamento está fora).
    if cache.get("erro_ts") and (agora - cache["erro_ts"]) < _KPIS_ERRO_TTL_SEG:
        return None
    try:
        d = buscar_dashboard(token, "admin", timeout=_KPIS_TIMEOUT_SEG)
    except GSAcionamentoError:
        cache["erro_ts"] = agora
        return None
    r = d.get("resumo", {}) or {}
    kpis = [
        KPI(label="Acionamentos", valor=_fmt_int_card(r.get("total_acionamentos")),
            icone="bi-flag", cor=_COR_KPI["ouro"]),
        KPI(label="Concluídos", valor=_fmt_int_card(r.get("total_concluidos")),
            icone="bi-check2-circle", cor=_COR_KPI["verde"]),
        KPI(label="Faturamento", valor=_fmt_money_card(r.get("faturamento_bruto")),
            icone="bi-cash-stack", cor=_COR_KPI["azul"]),
        KPI(label="Lucro", valor=_fmt_money_card(r.get("lucro_total")),
            icone="bi-graph-up-arrow", cor=_COR_KPI["roxo"]),
    ]
    cache.update(ts=agora, val=kpis, erro_ts=0.0)
    return kpis
