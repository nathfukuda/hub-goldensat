"""Limpeza compartilhada dos dados da operação Nestlé (INT + GS Controller).

Confirmado com a usuária: o grid `/nestle/` É a operação Nestlé inteira (a que
aparece na aba "Inteligência → Nestlé" do INT). O campo `cliente` NÃO é uma
empresa externa — é o FORNECEDOR de café dentro da operação Nestlé (NKG,
Cooxupe, Bourbon, Veloso, Carmo…). Portanto "usar só a Nestlé" = usar o grid
inteiro, apenas:

  1) descartando entradas de TESTE / lixo no campo cliente (Teste - Nath,
     TESTE@@, 123, teste IA, e nomes de modelo colocados por engano no cliente);
  2) unificando as variações de grafia do MESMO fornecedor (NKG/Nkg,
     Cooxupe/COOXUPE, VelosoCoffee/Velosocoffe, Bourbon Coffee/BourbonCoffe…).

NÃO remove `Controle`/`Controle/Danificado` nem `Golden` — são categorias reais
da operação, não teste.

Usada por pages/nestle.py e pages/nestle_legado.py no carregamento, então todo
KPI/gráfico já enxerga o dado limpo.
"""

import re
import unicodedata

import pandas as pd


def _key(s) -> str:
    """Chave normalizada: sem acento, minúscula, só alfanumérico."""
    s = str(s or "").strip()
    nfd = unicodedata.normalize("NFD", s)
    base = "".join(c for c in nfd if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]", "", base)


# Fornecedor: chave normalizada → nome canônico de exibição.
_CANON = {
    "nkg": "NKG",
    "cooxupe": "Cooxupe",
    "bourboncoffee": "Bourbon Coffee", "bourboncoffe": "Bourbon Coffee",
    "velosocoffee": "Veloso Coffee", "velosocoffe": "Veloso Coffee",
    "velosogreen": "Veloso Green",
    "carmocoffee": "Carmo Coffee", "carmocoffe": "Carmo Coffee",
    # A Lista de Clientes oficial tem só "Controle" — alinhamos a variante.
    "controle": "Controle", "controledanificado": "Controle",
    "expocaccer": "Expocaccer", "altocafezal": "Alto Cafezal",
    "corteva": "Corteva", "prysmian": "Prysmian", "volcafe": "Volcafe",
    "golden": "Golden", "goldensat": "Golden",
}

# Modelos de equipamento que aparecem por engano no campo cliente.
_MODELO_NO_CLIENTE = {"sensordeporta", "guardian", "tetis"}

# Clientes que NÃO são fazendas/produtores (traders, cabos, agro, interno) —
# confirmado com a usuária. Usados por gráficos "por fazenda" via so_fazendas().
# Nomes CANÔNICOS (como saem de limpar()).
NAO_FAZENDA = {"Corteva", "Prysmian", "Controle", "Golden"}


def so_fazendas(df: "pd.DataFrame | None") -> "pd.DataFrame | None":
    """Mantém só as linhas cujo `cliente` é uma FAZENDA (produtor), tirando os
    não-produtores (Corteva, Prysmian, Controle, Golden). Assume `cliente` já
    canonizado por limpar(). Sem coluna `cliente` devolve intacto."""
    if df is None or "cliente" not in df.columns:
        return df
    return df[~df["cliente"].isin(NAO_FAZENDA)].reset_index(drop=True)


def _e_lixo(key: str) -> bool:
    """True para entradas de teste/lixo a descartar."""
    if not key:
        return True
    if "teste" in key or "test" in key:
        return True
    if key.isdigit():
        return True
    if key in _MODELO_NO_CLIENTE:
        return True
    return False


def limpar(df: "pd.DataFrame | None") -> "pd.DataFrame | None":
    """Descarta linhas de teste e canoniza `cliente`. Sem coluna `cliente`
    (ex.: viagens do GS Controller) devolve o df intacto."""
    if df is None or "cliente" not in df.columns:
        return df
    df = df.copy()
    keys = df["cliente"].map(_key)
    df = df[~keys.map(_e_lixo)].copy()
    keys = df["cliente"].map(_key)
    df["cliente"] = [
        _CANON.get(k, str(c).strip()) for k, c in zip(keys, df["cliente"])
    ]
    return df.reset_index(drop=True)
