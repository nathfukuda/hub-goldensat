"""Valida arquivos vindos do upload do admin (CSV/Excel) antes de gravar.

Três camadas, em ordem (a primeira a falhar aborta):

1. **tamanho**: cap em LIMITE_BYTES — protege contra subir um arquivo
   gigante por engano (ou de propósito) que travaria o processo / encheria
   o disco.
2. **magic bytes**: confirma que o conteúdo começa com a assinatura do
   formato declarado pela extensão. A extensão no filename é entrada do
   usuário e pode ser forjada (renomear .exe → .xlsx).
3. **parse smoke**: tenta abrir só os primeiros registros com pandas —
   garante que é parseável; um xlsx "estruturalmente válido" mas corrompido
   ainda quebraria o dashboard depois.

Confiar só na extensão do filename = não confiar em nada.
"""

import io

import pandas as pd

LIMITE_BYTES = 150 * 1024 * 1024  # 150 MB (planilhas grandes, ex.: Sompo ~95 MB)

# Assinaturas: xlsx é zip (PK\x03\x04), xls antigo é OLE2 Compound File.
# CSV é texto puro, sem magic confiável — depende do parse smoke.
_MAGIC_ZIP = b"PK\x03\x04"
_MAGIC_OLE = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"


class ValidationError(ValueError):
    """Erro com mensagem amigável pra mostrar no admin."""


def _checar_tamanho(dados: bytes) -> None:
    if len(dados) > LIMITE_BYTES:
        mb = LIMITE_BYTES // (1024 * 1024)
        raise ValidationError(
            f"Arquivo excede o limite de {mb} MB "
            f"(tamanho: {len(dados) / (1024*1024):.1f} MB)."
        )


def _checar_magic(dados: bytes, ext: str) -> None:
    if ext in (".xlsx", ".xlsm"):   # .xlsm é xlsx com macros — mesmo zip
        if not dados.startswith(_MAGIC_ZIP):
            raise ValidationError(
                f"Conteúdo não parece um {ext} (assinatura inválida)."
            )
    elif ext == ".xls":
        if not dados.startswith(_MAGIC_OLE):
            raise ValidationError(
                "Conteúdo não parece um .xls (assinatura inválida)."
            )
    elif ext == ".csv":
        # CSV legítimo é texto puro — bytes nulos no início indicam binário
        # renomeado (pandas com encoding latin-1 mapearia qualquer byte e
        # não levantaria erro de parse).
        if b"\x00" in dados[:65536]:
            raise ValidationError(
                "CSV contém bytes nulos — provavelmente binário renomeado."
            )


_CSV_TENTATIVAS = (
    {"sep": ",", "encoding": "utf-8"},
    {"sep": ";", "encoding": "utf-8"},
    {"sep": ",", "encoding": "latin-1"},
    {"sep": ";", "encoding": "latin-1"},
)


def _checar_parse(dados: bytes, ext: str) -> None:
    """Lê só nrows=5 — confirma que pandas abre, sem materializar o
    dataset inteiro só pra validar."""
    buf = io.BytesIO(dados)
    if ext in (".xlsx", ".xls", ".xlsm"):
        try:
            pd.read_excel(buf, nrows=5)
        except Exception as e:  # noqa: BLE001 — qualquer erro vira ValidationError amigável
            raise ValidationError(f"Arquivo {ext} ilegível: {e}") from e
        return

    # CSV: tenta combinações comuns de separador/encoding
    ultimo_erro: Exception | None = None
    for cfg in _CSV_TENTATIVAS:
        try:
            buf.seek(0)
            pd.read_csv(buf, nrows=5, **cfg)
            return
        except Exception as e:  # noqa: BLE001
            ultimo_erro = e
    raise ValidationError(
        f"CSV ilegível (testei sep ',' e ';', encoding utf-8 e latin-1): "
        f"{ultimo_erro}"
    )


def validar(dados: bytes, ext: str) -> None:
    """Roda as 3 camadas. Lança ValidationError com mensagem amigável."""
    _checar_tamanho(dados)
    _checar_magic(dados, ext)
    _checar_parse(dados, ext)
