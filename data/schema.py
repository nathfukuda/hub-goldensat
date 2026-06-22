from dataclasses import dataclass, field
from enum import Enum


class DashboardStatus(str, Enum):
    ATIVO = "ativo"
    INATIVO = "inativo"
    MANUTENCAO = "manutencao"


@dataclass
class KPI:
    label: str
    valor: str
    variacao: float | None = None
    icone: str | None = None
    cor: str | None = None
    # Bolinha semântica antes do valor (verde/amarelo/vermelho). Usado
    # quando o card precisa ficar na paleta neutra (manter coesão visual)
    # mas o KPI carrega um sinal de alarme — ex.: "Saúde das Fontes" na
    # Home. Quando None (default), nada é renderizado.
    marker_cor: str | None = None
    # Pulse animation no marker quando o estado é de alarme (erro,
    # atrasado). Desligado por default — só estados acionáveis chamam
    # atenção. Setado em components/kpis_globais.py:_saude_resumo.
    marker_alarm: bool = False
    # Valor exato (sem compactar) pro tooltip — ex.: valor="12,3 mil",
    # valor_titulo="12.300". None quando o display já é o exato.
    valor_titulo: str | None = None
    # Série de tendência (números) pro mini-sparkline dentro do card. None =
    # sem sparkline. Calculada por data/metricas.py quando há coluna de data.
    sparkline: list[float] | None = None


@dataclass
class Dashboard:
    id: str
    titulo: str
    descricao: str
    categoria: str
    url: str
    kpis: list[KPI] = field(default_factory=list)
    status: DashboardStatus = DashboardStatus.ATIVO
    url_externo: str | None = None
    cor: str | None = None
    logo: str | None = None
    # Excel com várias planilhas: nome da aba que alimenta esta operação.
    # None = primeira aba tabular (capas/índices são puladas). Ignorado
    # para CSV e para abas que não existam no arquivo (cai no automático).
    aba: str | None = None
    # Operações custom: configuração declarativa (ver data/metricas.py).
    # metricas → KPI cards do topo; graficos → catálogo de visualizações;
    # graficos_visiveis → ids do catálogo exibidos por padrão (admin).
    metricas: list = field(default_factory=list)
    graficos: list = field(default_factory=list)
    graficos_visiveis: list = field(default_factory=list)
    # Acesso do cliente (operações custom). `token`: id público na URL
    # /acesso/<token>, gerado uma vez e imutável até o admin regerar.
    # `senha_hash`: hash bcrypt da senha definida pelo admin (None = sem
    # senha → link não liberado). `acesso_ativo`: liga/desliga o acesso
    # sem apagar a operação.
    token: str | None = None
    senha_hash: str | None = None
    acesso_ativo: bool = False
    # Grupo de acesso: operações com o MESMO `grupo` (string não-vazia)
    # compartilham um único acesso de cliente — autenticar pelo token de uma
    # libera todas as do grupo, e a home do cliente mostra todas. None/vazio
    # = operação isolada (1 token = 1 operação, comportamento padrão).
    grupo: str | None = None
    # Paginação do modo TV (aba Visualização). None = usa os defaults
    # globais (_TV_POR_PAGINA / _TV_ROTACAO_SEGUNDOS em base_operacao).
    # Configurável por operação direto no operacoes.json: quantos gráficos
    # por "tela" e de quantos em quantos segundos a tela gira sozinha.
    tv_por_pagina: int | None = None
    tv_rotacao_segundos: int | None = None
