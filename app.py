import datetime
import logging
import os
import secrets
from pathlib import Path

from dash import Dash, html, page_container
import dash_bootstrap_components as dbc
from flask import redirect, session
from flask_session import Session

from components.navbar import Navbar
from components.footer import Footer
from components import plotly_template

# Estilo global dos gráficos: registra o template "hub" como default do Plotly,
# pra que TODA figura (inclusive as montadas à mão em jamef/rastreadores/tags)
# herde fonte, cores de marca, fundos transparentes e eixos sóbrios sem repetir
# update_layout. Compatível com assets/theme.js, que reaplica cores no dark.
plotly_template.registrar()

BASE_DIR = Path(__file__).resolve().parent


def _configurar_logging() -> None:
    """Logger root único pra toda a app. Cada módulo usa
    `logger = logging.getLogger(__name__)`.

    Nível default INFO (operações importantes), override via LOG_LEVEL=DEBUG
    pra desenvolvimento profundo ou LOG_LEVEL=WARNING pra prod silenciosa.
    Saída pro stdout — Render captura e mostra no painel sem config extra.
    """
    nivel_str = os.environ.get("LOG_LEVEL", "INFO").upper()
    nivel = getattr(logging, nivel_str, logging.INFO)
    logging.basicConfig(
        level=nivel,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        # force=True garante reconfiguração se algo (ex.: Flask/Dash em dev)
        # já tiver tocado no root logger antes desta chamada.
        force=True,
    )


_configurar_logging()
logger = logging.getLogger(__name__)


def _carregar_dotenv() -> None:
    """Carrega .env (KEY=VALUE por linha) para os.environ SEM dependência
    extra. Variáveis já definidas no ambiente (ex.: Render) têm prioridade
    e não são sobrescritas. O .env nunca é commitado (ver .gitignore)."""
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

# Scheduler de ingestão de APIs.
#
# Dois modos, mutuamente exclusivos:
#   - USE_CELERY ligado: o agendamento é do Celery Beat (container separado).
#     A thread in-process NÃO sobe — senão a ingestão rodaria duas vezes por
#     ciclo (Beat + thread), brigando pelo SQLite.
#   - USE_CELERY desligado (default): mantém a thread daemon original
#     (data/scheduler.py), pra quem roda só `python app.py` sem broker.
# Import aqui (e não no topo) porque depende das env vars carregadas acima.
_usar_celery = os.environ.get("USE_CELERY", "").strip().lower() in ("1", "true", "yes")
if _usar_celery:
    logger.info("USE_CELERY ligado — scheduler in-process desabilitado (Celery Beat assume).")
else:
    from data import scheduler as api_scheduler  # noqa: E402
    api_scheduler.iniciar()

# Pré-aquece o cache de dados das operações em background, pra que o primeiro
# acesso (inclusive o cliente que entra por token) não pague o custo de leitura
# a frio (ex.: ~1,5s do Excel do Rastreadores). Roda sempre no processo web —
# o cache é por-processo, independente do scheduler/Celery. Import tardio pelas
# env vars já carregadas acima.
from data import prewarm  # noqa: E402
prewarm.iniciar()


# Fontes da marca: Plus Jakarta Sans (títulos/números — mais personalidade
# que a font stack do sistema) + Inter (corpo — excelente legibilidade em
# tabelas/labels densos). display=swap evita texto invisível durante o
# download; até carregar, cai no fallback definido em --font-family-* no CSS.
_GOOGLE_FONTS = (
    "https://fonts.googleapis.com/css2?"
    "family=Inter:wght@400;500;600;700&"
    "family=Plus+Jakarta+Sans:wght@600;700;800&display=swap"
)

app = Dash(
    __name__,
    use_pages=True,
    external_stylesheets=[dbc.themes.BOOTSTRAP, dbc.icons.BOOTSTRAP, _GOOGLE_FONTS],
    suppress_callback_exceptions=True
)

server = app.server  # obrigatório para o Render

# --- Sessão / segurança --------------------------------------------------
# SECRET_KEY vem do ambiente (.env local, Environment no Render). Nunca é
# commitado. Sem ela, geramos uma chave efêmera só para o processo não
# quebrar em dev — sessões não sobrevivem a restart nesse caso.
_secret = os.environ.get("SECRET_KEY")
if not _secret:
    _em_producao = os.environ.get("HTTPS_ENABLED", "").strip().lower() in ("1", "true", "yes")
    if _em_producao:
        # Em produção, chave efêmera = TODOS os clientes deslogados a cada
        # restart/deploy (a sessão de 8h quebra). É erro de config — grita.
        logger.error(
            "SECRET_KEY AUSENTE em produção (HTTPS_ENABLED=1)! As sessões vão "
            "quebrar a cada restart/deploy. Defina SECRET_KEY no .env da EC2."
        )
    else:
        logger.warning(
            "SECRET_KEY não definida — usando chave efêmera (ok em dev). "
            "Defina SECRET_KEY no .env."
        )
    _secret = secrets.token_urlsafe(64)

_session_dir = BASE_DIR / ".flask_session"
_session_dir.mkdir(exist_ok=True)

server.config.update(
    SECRET_KEY=_secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Cookie com flag Secure só atrás de HTTPS. Setar HTTPS_ENABLED=1 no
    # .env de prod (atrás do Caddy). Em dev (http://localhost) deixar
    # vazio — com Secure ligado em http, o browser ignora o cookie e o
    # login não persiste.
    SESSION_COOKIE_SECURE=os.environ.get("HTTPS_ENABLED", "").strip().lower() in ("1", "true", "yes"),
    # Cliente reentra a senha após 8h (a sessão inteira expira).
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=8),
    SESSION_PERMANENT=True,
    SESSION_TYPE="filesystem",
    SESSION_FILE_DIR=str(_session_dir),
    SESSION_USE_SIGNER=True,
)
server.secret_key = _secret  # explícito, conforme especificado
Session(server)


# --- Proxy reverso (Caddy) -----------------------------------------------
# Em produção a app roda atrás do Caddy: o request chega da rede interna do
# Docker, então request.remote_addr seria o IP do PROXY (não o do cliente) e
# request.scheme seria "http". ProxyFix lê os headers X-Forwarded-For/-Proto/
# -Host que o Caddy injeta e restaura o IP e o esquema reais — essencial pro
# rate-limit por IP da tela de token (pages/acesso.py: sem isso, todos os
# clientes parecem vir do mesmo IP e um brute-force trancaria todo mundo) e
# pra geração correta de URLs https.
#
# Só ligamos atrás de proxy (HTTPS_ENABLED=1 em prod). Em dev, sem proxy,
# confiar nesses headers deixaria um cliente forjar o próprio IP.
if os.environ.get("HTTPS_ENABLED", "").strip().lower() in ("1", "true", "yes"):
    from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

    # x_for/x_proto/x_host=1: confiamos em UMA camada de proxy (o Caddy).
    server.wsgi_app = ProxyFix(server.wsgi_app, x_for=1, x_proto=1, x_host=1)
    logger.info("ProxyFix ativado (atrás de proxy reverso / HTTPS_ENABLED).")


# Aviso no boot se o admin não estiver configurado — em dev é comum, em
# prod é uma porta aberta (ninguém consegue logar como admin sem isso,
# mas o admin pode esquecer de setar).
if not os.environ.get("ADMIN_SENHA_HASH"):
    logger.warning(
        "ADMIN_SENHA_HASH não definida — login de admin desabilitado. "
        "Gere com: python -c \"from auth import gerar_hash_senha; "
        "print(gerar_hash_senha('SUA_SENHA'))\""
    )


@server.route("/healthz")
def _healthz():
    """Healthcheck do Docker/ALB. Resposta leve, sem tocar em DB/sessão/disco:
    se o processo está aceitando requisições, é "ok". Cada dependência
    (banco, API externa, ingestor) tem seu próprio monitoramento."""
    return "ok", 200


@server.route("/sair")
def sair():
    """Logout. Limpa a sessão e devolve:
    - cliente externo → tela do próprio token (/acesso/<token>);
    - admin/funcionário → /login;
    - sem nada → /login (default seguro: o visitante "anônimo" hoje cai
      em /login mesmo via Home).
    """
    token = session.get("token_usado")
    session.clear()
    return redirect(f"/acesso/{token}" if token else "/login")


@server.route("/dashboard/admin/")
@server.route("/dashboard/admin")
def _dashboard_admin_alias():
    """O GS Acionamento redireciona o ADMIN pra cá (sem token na URL). Servimos
    o mesmo painel admin de /dashboard (fluxo interno, token de serviço do
    .env). Redirect simples — a página /dashboard já decide o fluxo admin."""
    return redirect("/dashboard")


@server.route("/catalogo")
def _redirecionar_catalogo():
    """URL legada — a página /catalogo foi consolidada na Home (busca +
    filtro absorvidos lá). Quem chegar por bookmark/histórico cai em /
    sem ver 404."""
    return redirect("/")


# Errorhandlers Flask — substituem as telas default do Werkzeug
# ("Not Found" / "Internal Server Error" sem branding). Dash já tem o seu
# próprio 404 (pages/not_found_404.py); estes só pegam o que escapa do
# roteador Dash: rotas Flask explícitas (/sair, /catalogo, /static/...)
# e exceções não-tratadas em qualquer Flask route.
from components.tela_erro import tela_erro_html


@server.errorhandler(404)
def _flask_404(_e):
    return (
        tela_erro_html(
            codigo=404,
            titulo="Página não encontrada",
            mensagem=(
                "O endereço que você tentou acessar não existe ou foi removido. "
                "Volte para a Home e tente novamente."
            ),
        ),
        404,
    )


@server.errorhandler(500)
def _flask_500(e):
    # Loga o erro real (com traceback via logger.exception) antes de
    # devolver a tela amigável — sem isto a causa fica invisível.
    logger.exception("Erro 500 não tratado: %s", e)
    return (
        tela_erro_html(
            codigo=500,
            titulo="Algo deu errado",
            mensagem=(
                "Tivemos um problema interno ao processar seu pedido. "
                "Tente novamente em alguns instantes."
            ),
        ),
        500,
    )


# Auto-refresh dos dashboards a cada 3h: feito em assets/auto_refresh.js
# (JS estático, sem callback clientside) + TTL de 3h do cache de banco.

def _layout():
    """Layout como função pra que o Navbar seja re-renderizado em cada
    navegação — assim o botão 'Sair' aparece/desaparece conforme a
    sessão muda (login/logout) sem precisar reload manual da página."""
    return html.Div(
        [
            Navbar(),
            dbc.Container(page_container, fluid=True, className="p-4"),
            Footer(),
        ]
    )


app.layout = _layout

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8050))
    host = os.environ.get("HOST", "127.0.0.1")
    debug = os.environ.get("DASH_DEBUG", "false").lower() == "true"
    logger.info("Iniciando app em http://%s:%d (debug=%s, threaded=True)", host, port, debug)
    # use_reloader=False: o auto-reloader do Werkzeug é a causa nº 1 de o
    # servidor de dev "cair sozinho" no Windows (reinicia/derruba o
    # processo a cada toque em arquivo). debug=True mantém os tracebacks.
    # threaded=True: um request lento não trava/derruba os demais.
    app.run(
        host=host,
        port=port,
        debug=debug,
        use_reloader=False,
        dev_tools_hot_reload_interval=600,
        threaded=True,
    )
