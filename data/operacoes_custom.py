"""Persistência de operações criadas pelo admin via UI.

Armazena em data/operacoes.json (lista de dicts). Mantém o formato compatível
com data.schema.Dashboard.
"""

import json
import re
import unicodedata
import uuid
from pathlib import Path

from auth import gerar_hash_senha
from data.schema import Dashboard, DashboardStatus, KPI

OPERACOES_FILE = Path(__file__).resolve().parent / "operacoes.json"

# Sentinela pra distinguir "argumento não passado" (preserva o valor atual)
# de "passado como None" (limpa → volta ao default). Usado em atualizar_operacao.
_MANTER = object()


def _slugify(texto: str) -> str:
    nfd = unicodedata.normalize("NFD", texto or "")
    sem_acento = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", sem_acento).strip("-").lower()
    return slug or "operacao"


def _int_ou_none(v) -> int | None:
    """Coage para int positivo; qualquer coisa inválida/<=0 vira None (cai
    no default global). Tolera string/float/None vindos do JSON editado à mão."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _to_dict(d: Dashboard) -> dict:
    return {
        "id": d.id,
        "titulo": d.titulo,
        "descricao": d.descricao,
        "categoria": d.categoria,
        "url": d.url,
        "kpis": [{"label": k.label, "valor": k.valor} for k in d.kpis],
        "status": d.status.value,
        "url_externo": d.url_externo,
        "cor": d.cor,
        "logo": d.logo,
        "aba": d.aba,
        "metricas": list(d.metricas or []),
        "graficos": list(d.graficos or []),
        "graficos_visiveis": list(d.graficos_visiveis or []),
        "token": d.token,
        "senha_hash": d.senha_hash,
        "acesso_ativo": bool(d.acesso_ativo),
        "grupo": d.grupo,
        "tv_por_pagina": d.tv_por_pagina,
        "tv_rotacao_segundos": d.tv_rotacao_segundos,
    }


def _from_dict(raw: dict) -> Dashboard:
    return Dashboard(
        id=raw["id"],
        titulo=raw["titulo"],
        descricao=raw.get("descricao", ""),
        categoria=raw.get("categoria", "Outros"),
        url=raw.get("url", f"/dashboards/{raw['id']}"),
        kpis=[KPI(label=k["label"], valor=k.get("valor", "—")) for k in raw.get("kpis", [])],
        status=DashboardStatus(raw.get("status", "ativo")),
        url_externo=raw.get("url_externo"),
        cor=raw.get("cor"),
        logo=raw.get("logo"),
        aba=raw.get("aba") or None,
        metricas=raw.get("metricas") or [],
        graficos=raw.get("graficos") or [],
        graficos_visiveis=raw.get("graficos_visiveis") or [],
        token=raw.get("token") or None,
        senha_hash=raw.get("senha_hash") or None,
        acesso_ativo=bool(raw.get("acesso_ativo", False)),
        grupo=(raw.get("grupo") or None),
        tv_por_pagina=_int_ou_none(raw.get("tv_por_pagina")),
        tv_rotacao_segundos=_int_ou_none(raw.get("tv_rotacao_segundos")),
    )


def _novo_token() -> str:
    """Token público (uuid4 hex) usado na URL /acesso/<token>."""
    return uuid.uuid4().hex


def carregar_custom() -> list[Dashboard]:
    if not OPERACOES_FILE.is_file():
        return []
    try:
        raw_list = json.loads(OPERACOES_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    operacoes = [_from_dict(raw) for raw in raw_list if isinstance(raw, dict)]

    # Backfill idempotente: operações criadas antes do controle de acesso
    # não têm token. Geramos uma vez e persistimos — a partir daí o token
    # é estável (é a URL do cliente). Sem senha/acesso_ativo o link ainda
    # não é liberado, então o backfill não expõe nada.
    faltando = [d for d in operacoes if not d.token]
    if faltando:
        for d in faltando:
            d.token = _novo_token()
        _salvar_lista(operacoes)
    return operacoes


def _salvar_lista(operacoes: list[Dashboard]) -> None:
    payload = [_to_dict(d) for d in operacoes]
    OPERACOES_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def gerar_id_unico(titulo: str, ids_existentes: set[str]) -> str:
    base = _slugify(titulo)
    if base not in ids_existentes:
        return base
    i = 2
    while f"{base}-{i}" in ids_existentes:
        i += 1
    return f"{base}-{i}"


def adicionar_operacao(
    *,
    titulo: str,
    descricao: str,
    categoria: str,
    status: str,
    url_externo: str | None,
    cor: str | None,
    ids_existentes: set[str],
    logo: str | None = None,
    metricas: list | None = None,
) -> Dashboard:
    novo_id = gerar_id_unico(titulo, ids_existentes)
    operacao = Dashboard(
        id=novo_id,
        titulo=titulo.strip(),
        descricao=(descricao or "").strip(),
        categoria=(categoria or "Outros").strip(),
        url=f"/dashboards/{novo_id}",
        kpis=[],
        status=DashboardStatus(status),
        url_externo=(url_externo or "").strip() or None,
        cor=(cor or "").strip() or None,
        logo=(logo or "").strip() or None,
        metricas=metricas or [],
        graficos=[],
        graficos_visiveis=[],
        # Token gerado UMA vez na criação (nunca muda sozinho — é a URL do
        # cliente). Sem senha e com acesso desligado: o admin define a
        # senha e liga o acesso depois, em /admin/operacoes.
        token=_novo_token(),
        senha_hash=None,
        acesso_ativo=False,
    )

    atuais = carregar_custom()
    atuais.append(operacao)
    _salvar_lista(atuais)
    return operacao


def atualizar_operacao(
    *,
    operacao_id: str,
    titulo: str,
    descricao: str,
    categoria: str,
    status: str,
    cor: str | None,
    logo: str | None = None,
    url_externo: str | None = None,
    aba: str | None = None,
    metricas: list | None = None,
    graficos: list | None = None,
    graficos_visiveis: list | None = None,
    tv_por_pagina=_MANTER,
    tv_rotacao_segundos=_MANTER,
) -> Dashboard | None:
    """Edita uma operação custom existente, preservando id e url.

    Campos com valor None (url_externo, metricas, graficos,
    graficos_visiveis) são preservados como estavam — facilita updates
    parciais.

    tv_por_pagina / tv_rotacao_segundos usam o sentinela _MANTER como
    default: quem não passa preserva o valor atual; o form passa o valor
    (ou None pra limpar → volta ao default global do modo TV).
    """
    atuais = carregar_custom()
    for i, d in enumerate(atuais):
        if d.id != operacao_id:
            continue
        atualizada = Dashboard(
            id=d.id,
            titulo=titulo.strip() or d.titulo,
            descricao=(descricao or "").strip(),
            # categoria=None preserva o valor atual — o form de edição
            # não pede mais esse campo, mas o schema ainda exige e
            # operações antigas têm valores ("Operacional", "Outros") que
            # não queremos sobrescrever pra "Outros" a cada edição.
            categoria=(
                d.categoria if categoria is None
                else ((categoria or "Outros").strip())
            ),
            url=d.url,
            kpis=d.kpis,
            status=DashboardStatus(status),
            url_externo=(
                d.url_externo
                if url_externo is None
                else ((url_externo or "").strip() or None)
            ),
            cor=(cor or "").strip() or None,
            logo=(logo or "").strip() or d.logo,
            aba=(d.aba if aba is None else ((aba or "").strip() or None)),
            metricas=d.metricas if metricas is None else metricas,
            graficos=d.graficos if graficos is None else graficos,
            graficos_visiveis=(
                d.graficos_visiveis
                if graficos_visiveis is None
                else graficos_visiveis
            ),
            # Acesso do cliente NÃO é tocado por esta edição — token,
            # senha e acesso_ativo só mudam pelas funções dedicadas
            # (definir_senha / definir_acesso_ativo / regenerar_token).
            token=d.token,
            senha_hash=d.senha_hash,
            acesso_ativo=d.acesso_ativo,
            grupo=d.grupo,
            tv_por_pagina=(
                d.tv_por_pagina if tv_por_pagina is _MANTER
                else _int_ou_none(tv_por_pagina)
            ),
            tv_rotacao_segundos=(
                d.tv_rotacao_segundos if tv_rotacao_segundos is _MANTER
                else _int_ou_none(tv_rotacao_segundos)
            ),
        )
        atuais[i] = atualizada
        _salvar_lista(atuais)
        return atualizada
    return None


def definir_graficos_visiveis(operacao_id: str, ids: list[str]) -> bool:
    """Grava só o padrão de gráficos exibidos (botão 'Salvar como padrão'
    dentro da operação, restrito ao admin). Retorna True se gravou."""
    atuais = carregar_custom()
    for i, d in enumerate(atuais):
        if d.id != operacao_id:
            continue
        catalogo_ids = {g.get("id") for g in (d.graficos or []) if g.get("id")}
        d.graficos_visiveis = [x for x in (ids or []) if x in catalogo_ids]
        atuais[i] = d
        _salvar_lista(atuais)
        return True
    return False


def remover_operacao(operacao_id: str) -> bool:
    """Remove uma operação custom pelo id. Retorna True se removeu."""
    atuais = carregar_custom()
    novas = [d for d in atuais if d.id != operacao_id]
    if len(novas) == len(atuais):
        return False
    _salvar_lista(novas)
    return True


# ============================================
# Acesso do cliente (token / senha / on-off)
# ============================================

def operacao_por_token(token: str | None) -> Dashboard | None:
    """Operação cujo token bate exatamente. None se não houver match —
    o chamador deve responder com erro genérico (sem revelar se o token
    existe). Token vazio nunca casa."""
    if not token:
        return None
    return next((d for d in carregar_custom() if d.token == token), None)


def operacoes_do_grupo(operacao_id: str) -> list[str]:
    """IDs das operações no mesmo grupo de acesso de `operacao_id`.

    Operação sem `grupo` (ou grupo vazio) forma um grupo só dela — então o
    retorno é sempre `[operacao_id]` no caso isolado. O id consultado vem
    SEMPRE primeiro (é o "principal" do ponto de vista de quem logou)."""
    ops = carregar_custom()
    alvo = next((d for d in ops if d.id == operacao_id), None)
    if alvo is None:
        return [operacao_id]
    grupo = (alvo.grupo or "").strip()
    if not grupo:
        return [alvo.id]
    irmas = [d.id for d in ops if (d.grupo or "").strip() == grupo and d.id != alvo.id]
    return [alvo.id] + irmas


def membros_do_grupo(grupo: str) -> list[Dashboard]:
    """Operações de um grupo, em ordem de arquivo mas com a PRINCIPAL primeiro.
    Principal = a operação cujo `id` == `grupo` (convenção); senão a primeira.
    Grupo vazio → lista vazia. Usado pela barra de navegação do grupo."""
    grupo = (grupo or "").strip()
    if not grupo:
        return []
    membros = [d for d in carregar_custom() if (d.grupo or "").strip() == grupo]
    # sort estável: id==grupo (principal) vem antes; o resto mantém a ordem.
    membros.sort(key=lambda d: d.id != grupo)
    return membros


def id_principal_do_grupo(grupo: str) -> str | None:
    """Id da operação principal (entrada) do grupo. None se grupo vazio/sem
    membros. Usado pela Home pra mostrar 1 card por grupo."""
    membros = membros_do_grupo(grupo)
    return membros[0].id if membros else None


def op_de_acesso_do_grupo(operacao_id: str) -> Dashboard | None:
    """Operação do grupo que carrega o ponto de acesso (acesso_ativo + senha
    + token). Prefere a própria `operacao_id` se ela qualifica; senão a 1ª
    irmã do grupo que qualifica. None se nenhuma do grupo tem acesso ligado.

    Usado pra mandar quem chega numa operação-filha (sem acesso próprio)
    direto pro login do token principal do grupo."""
    ops = carregar_custom()
    por_id = {d.id: d for d in ops}
    alvo = por_id.get(operacao_id)
    if alvo is None:
        return None

    def _qualifica(d: Dashboard) -> bool:
        return bool(d.acesso_ativo and d.senha_hash and d.token)

    if _qualifica(alvo):
        return alvo
    grupo = (alvo.grupo or "").strip()
    if not grupo:
        return None
    for d in ops:
        if d.id != alvo.id and (d.grupo or "").strip() == grupo and _qualifica(d):
            return d
    return None


def definir_senha(operacao_id: str, senha: str) -> bool:
    """Grava o hash bcrypt da nova senha. A senha em claro não é
    persistida nem retornada. Senha vazia é rejeitada (retorna False)."""
    senha = (senha or "").strip()
    if not senha:
        return False
    atuais = carregar_custom()
    for i, d in enumerate(atuais):
        if d.id != operacao_id:
            continue
        d.senha_hash = gerar_hash_senha(senha)
        atuais[i] = d
        _salvar_lista(atuais)
        return True
    return False


def definir_acesso_ativo(operacao_id: str, ativo: bool) -> bool:
    """Liga/desliga o acesso do cliente sem apagar a operação."""
    atuais = carregar_custom()
    for i, d in enumerate(atuais):
        if d.id != operacao_id:
            continue
        d.acesso_ativo = bool(ativo)
        atuais[i] = d
        _salvar_lista(atuais)
        return True
    return False


def regenerar_token(operacao_id: str) -> str | None:
    """Gera um token novo — o link anterior para de funcionar na hora.
    Retorna o novo token (o chamador monta a URL) ou None se não achou."""
    atuais = carregar_custom()
    for i, d in enumerate(atuais):
        if d.id != operacao_id:
            continue
        d.token = _novo_token()
        atuais[i] = d
        _salvar_lista(atuais)
        return d.token
    return None
