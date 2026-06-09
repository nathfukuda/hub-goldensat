"""Processamento de logo enviado pelo usuário.

Salva a imagem em assets/logos/ e extrai a cor dominante para usar como cor
de destaque da operação.
"""

import base64
from collections import Counter
from io import BytesIO
from pathlib import Path

from PIL import Image


LOGOS_DIR = Path(__file__).resolve().parent.parent / "assets" / "logos"


def _decode_data_url(data_url: str) -> tuple[bytes, str]:
    """Decodifica um data-URL do dcc.Upload (base64) e devolve (bytes, ext)."""
    cabecalho, _, base64_str = data_url.partition(",")
    mime = cabecalho.split(";")[0].split(":")[-1] if ":" in cabecalho else "image/png"
    ext_map = {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/webp": "webp",
        "image/gif": "gif",
        "image/svg+xml": "svg",
    }
    ext = ext_map.get(mime.lower(), "png")
    return base64.b64decode(base64_str), ext


def salvar_logo(operacao_id: str, data_url: str) -> str:
    """Salva a logo no disco e retorna o path relativo (ex: /assets/logos/jsl.png)."""
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    raw_bytes, ext = _decode_data_url(data_url)
    arquivo = LOGOS_DIR / f"{operacao_id}.{ext}"
    arquivo.write_bytes(raw_bytes)
    return f"/assets/logos/{arquivo.name}"


def _is_neutral(r: int, g: int, b: int) -> bool:
    """Filtra brancos, pretos e cinzas — não servem como cor de destaque."""
    if max(r, g, b) > 240 and min(r, g, b) > 230:
        return True  # quase branco
    if max(r, g, b) < 35:
        return True  # quase preto
    if abs(r - g) < 15 and abs(g - b) < 15 and abs(r - b) < 15:
        return True  # cinza (canais muito próximos)
    return False


def cor_dominante(data_url: str, fallback: str = "#F5C518") -> str:
    """Extrai a cor não-neutra mais frequente da imagem (hex #RRGGBB).

    Estratégia: redimensiona pra 64x64 (rápido), itera pixels, conta os que
    não são branco/preto/cinza, devolve o mais comum. Se não houver cor
    significativa, retorna o fallback (amarelo Goldensat).
    """
    try:
        raw_bytes, _ext = _decode_data_url(data_url)
        img = Image.open(BytesIO(raw_bytes)).convert("RGBA")
    except Exception:
        return fallback

    img = img.resize((64, 64))
    contador: Counter = Counter()
    for r, g, b, a in img.getdata():
        if a < 100:
            continue  # ignora pixels transparentes
        if _is_neutral(r, g, b):
            continue
        # Agrupa em buckets de 16 pra evitar fragmentação por ruído jpeg
        bucket = (r & 0xF0, g & 0xF0, b & 0xF0)
        contador[bucket] += 1

    if not contador:
        return fallback

    (r, g, b), _ = contador.most_common(1)[0]
    return f"#{r:02X}{g:02X}{b:02X}"
