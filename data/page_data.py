"""Funções e constantes compartilhadas pelas páginas de operação.

Centraliza o que antes era copiado em pages/jsl.py, tags.py, infinity.py,
parada_segura.py e dashboard.py:

- os singletons das três fontes de dados;
- o carregamento com fallback (banco configurado → arquivo → mock);
- o filtro de período (parametrizável por coluna de data, UTC e placas);
- as constantes DIAS_SEMANA_PT e COLUNAS_TECNICAS.

Os singletons são objetos SEM estado de instância — compartilhá-los é
seguro e não introduz estado global mutável entre operações. A
independência de runtime de cada operação continua garantida pelos IDs,
flags JS (`window._tv_<prefix>_installed`) e seletores (`#<prefix>-tabs`)
prefixados por operação — ver pages/base_operacao.py.
"""

import logging

import pandas as pd

from components.periodo_filter import get_date_range
from data import cache, saude
from data.dashboards import DASHBOARDS
from data.db_source import DatabaseDataSource
from data.source import FileDataSource
from data.mocks import MockDataSource
from data.loaders import limpar_cabecalho_excel

logger = logging.getLogger(__name__)


DIAS_SEMANA_PT = {
    0: "Segunda",
    1: "Terça",
    2: "Quarta",
    3: "Quinta",
    4: "Sexta",
    5: "Sábado",
    6: "Domingo",
}

COLUNAS_TECNICAS = ("stm_ms", "etm_ms")


# Singletons stateless reusados por todas as páginas e por data/kpis.py.
DB_SOURCE = DatabaseDataSource()
FILE_SOURCE = FileDataSource()
MOCK_SOURCE = MockDataSource()
_SOURCES = (DB_SOURCE, FILE_SOURCE, MOCK_SOURCE)


def dashboard_por_id(dashboard_id: str | None):
    """Retorna o Dashboard com este id ou None."""
    return next((d for d in DASHBOARDS if d.id == dashboard_id), None)


# Operações de fonte AO VIVO: NÃO têm fonte local de ingestão (Excel/DB/mock)
# — os dados são buscados na hora pela API da própria operação (ex.: GS
# Acionamento, pages/gs_acionamento.py). O monitoramento de saúde por fonte
# local não se aplica a elas; sem isto, a varredura de fontes da Home as
# marcaria como "erro" (Sem fonte de dados) e a bolinha do card ficaria
# vermelha. Ponto único de verdade — consumido aqui e em kpis_globais.
FONTES_AO_VIVO: set[str] = {"gs-acionamento"}


def eh_ao_vivo(dashboard_id: str) -> bool:
    """True se a operação é de fonte ao vivo (sem ingestão local)."""
    return dashboard_id in FONTES_AO_VIVO


def carregar_dados_com_erro(
    dashboard_id: str,
    sheet: str | None = None,
) -> tuple["pd.DataFrame | None", "str | None"]:
    """Ordem: banco configurado → arquivo em data/raw/ → mock.

    Erro de banco é mais informativo que do arquivo/mock — geralmente o
    admin configurou mas faltou algo. FileNotFound em arquivo/mock é
    esperado e apenas cai para a próxima fonte.

    `sheet` sobrepõe a aba fixada na operação (`dashboard.aba`) — usado
    pelo seletor de planilha na tela, para o cliente alternar abas sem
    mexer na config. Ignorado por fontes sem abas (CSV/banco).
    """
    # Fonte ao vivo: não tem fonte local pra varrer — não é erro, é por design.
    # Retorna sem dado e SEM marcar saúde (a operação se vira sozinha na API).
    if dashboard_id in FONTES_AO_VIVO:
        return None, None

    dashboard = dashboard_por_id(dashboard_id)
    aba = sheet if sheet else getattr(dashboard, "aba", None)
    kwargs = {"sheet": aba} if aba else {}

    erro_db: str | None = None
    for source in _SOURCES:
        try:
            df = source.ler(dashboard_id, **kwargs)
        except FileNotFoundError:
            # "Não tem dado nessa fonte" é normal — só sinaliza pra tentar
            # a próxima. Não loga (seria spam: toda página testa todas as
            # fontes em sequência).
            continue
        except Exception as exc:
            # Erro real (autenticação, parse, etc.) — sem isto, o fallback
            # silencia o problema e o admin não tem como descobrir por que
            # o dashboard caiu pro mock.
            logger.warning(
                "Fonte %s falhou em dashboard=%s: %s: %s",
                type(source).__name__, dashboard_id, type(exc).__name__, exc,
            )
            if source is DB_SOURCE:
                erro_db = str(exc)
            continue
        if df is not None:
            saude.marcar_sucesso(dashboard_id)
            return limpar_cabecalho_excel(df), None
    # Nenhuma fonte devolveu dado. Se o banco configurado falhou, esse é
    # o sinal acionável (erro_db); senão, é só "operação sem fonte" —
    # marca como erro com mensagem genérica pra o card refletir.
    saude.marcar_erro(dashboard_id, erro_db or "Sem fonte de dados disponível")
    return None, erro_db


def carregar_dados(
    dashboard_id: str, sheet: str | None = None
) -> "pd.DataFrame | None":
    df, _erro = carregar_dados_com_erro(dashboard_id, sheet=sheet)
    return df


# Mesma janela do cache de leitura de arquivo. O parser é amarrado à
# identidade do DataFrame fonte (ver _parsed_datetime), então quando o
# reader troca o df por mtime novo, a chave aqui também muda.
_PARSED_DT_TTL_SEG = 3 * 60 * 60


def _parsed_datetime(df: pd.DataFrame, date_col: str, utc: bool) -> pd.Series:
    """`pd.to_datetime` da coluna de data, cacheada por chamada.

    Cada clique de filtro/dia da semana antes refazia `pd.to_datetime` na
    coluna inteira — em arquivos grandes, segundos de latência por
    interação. Chave amarrada a `id(df)+len(df)`: enquanto o DataFrame
    estiver vivo no cache do reader, a Series é reusada; quando o reader
    recarrega (mtime mudou), o id muda e a Series é reparseada — sem
    invalidação manual.
    """
    # dayfirst=True: as fontes em pt-BR (Excel, CSV) trazem dd/mm/yyyy. Sem
    # esse hint, pandas assume MM/DD/YYYY (US) e parseia "08/05/2026" como
    # 5/ago em vez de 8/mai — o filtro de período passa a recortar a janela
    # errada e ~60% das linhas viram NaT (silenciosamente excluídas). Para
    # fontes ISO (SQLite/Postgres) o hint é inofensivo: ISO não é ambíguo.
    chave = ("parsed_dt", id(df), len(df), date_col, utc)
    return cache.get_or_set(
        chave,
        lambda: pd.to_datetime(df[date_col], errors="coerce", utc=utc, dayfirst=True),
        ttl=_PARSED_DT_TTL_SEG,
    )


def aplicar_filtros(
    df: pd.DataFrame,
    preset,
    start_iso,
    end_iso,
    dias_semana,
    *,
    date_col: str = "Hora de início",
    utc: bool = False,
    placas=None,
    placa_col: str = "Número da placa",
) -> pd.DataFrame:
    """Filtra por período, dias da semana e (opcionalmente) placas.

    - `date_col`: coluna de data usada no recorte de período. Se não
      existir no DataFrame, só o filtro de placas é aplicado.
    - `utc=True`: a coluna vem com timezone (caso da Tags / "Criado em");
      o recorte é feito após `tz_localize(None)`.
    - `placas`: quando informado e `placa_col` existe, mantém só as placas
      selecionadas (caso da JSL).

    Não muta `df`: o parse de data é cacheado fora, e o recorte é feito
    via boolean indexing — o resultado é um DataFrame novo, o original
    (compartilhado com o cache do reader) fica intacto.
    """

    def _filtrar_placas(d: pd.DataFrame) -> pd.DataFrame:
        if placas and placa_col in d.columns:
            alvo = [str(p) for p in placas]
            return d[d[placa_col].astype(str).isin(alvo)]
        return d

    if date_col not in df.columns:
        return _filtrar_placas(df)

    dt = _parsed_datetime(df, date_col, utc)
    inicio, fim = get_date_range(preset, start_iso, end_iso)
    base = dt.dt.tz_localize(None) if utc else dt
    mask = (base.dt.date >= inicio) & (base.dt.date <= fim)
    if dias_semana:
        mask &= dt.dt.dayofweek.isin(dias_semana)
    return _filtrar_placas(df[mask])
