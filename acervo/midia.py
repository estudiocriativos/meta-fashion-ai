"""Leitura de imagens e vídeos: hash, miniatura, cores, frames."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

try:  # suporte opcional a HEIC/AVIF (fotos de iPhone etc.)
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pass

try:
    import imagehash  # type: ignore
except Exception:  # pragma: no cover
    imagehash = None

TAM_MINIATURA = 640


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def abrir_rgb(caminho: Path) -> Image.Image:
    im = Image.open(caminho)
    try:
        im.seek(0)  # gif animado / webp animado -> primeiro quadro
    except EOFError:
        pass
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        fundo = Image.new("RGB", im.size, (255, 255, 255))
        fundo.paste(im, mask=im.split()[-1])
        return fundo
    return im.convert("RGB")


def phash(im: Image.Image) -> str | None:
    if imagehash is None:
        return None
    return str(imagehash.phash(im))


def distancia_phash(a: str, b: str) -> int:
    if imagehash is None:
        return 64
    return imagehash.hex_to_hash(a) - imagehash.hex_to_hash(b)


def salvar_miniatura(im: Image.Image, destino: Path, tam: int = TAM_MINIATURA) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    copia = im.copy()
    copia.thumbnail((tam, tam), Image.LANCZOS)
    copia.save(destino, "JPEG", quality=85, optimize=True)
    return destino


def cores_dominantes(im: Image.Image, n: int = 5) -> list[str]:
    pequena = im.copy()
    pequena.thumbnail((120, 120))
    q = pequena.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
    paleta = q.getpalette() or []
    contagem = sorted(q.getcolors() or [], reverse=True)
    cores = []
    for _qtd, idx in contagem[:n]:
        r, g, b = paleta[idx * 3: idx * 3 + 3]
        cores.append(f"#{r:02x}{g:02x}{b:02x}")
    return cores


# ── vídeo ────────────────────────────────────────────────────────────────────
def ffmpeg_disponivel() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def sondar_video(caminho: Path) -> dict:
    if not ffmpeg_disponivel():
        return {}
    try:
        saida = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(caminho)],
            capture_output=True, text=True, timeout=60, check=True).stdout
        dados = json.loads(saida)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return {}
    video = next((s for s in dados.get("streams", []) if s.get("codec_type") == "video"), {})
    fmt = dados.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    largura, altura = video.get("width"), video.get("height")
    rot = str((video.get("tags") or {}).get("rotate", ""))
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = str(sd["rotation"])
    if rot.strip("-") in ("90", "270") and largura and altura:
        largura, altura = altura, largura
    return {
        "largura": largura,
        "altura": altura,
        "duracao": float(fmt.get("duration") or video.get("duration") or 0) or None,
        "criado_em": tags.get("creation_time"),
        "texto_meta": json.dumps(tags, ensure_ascii=False),
    }


def extrair_frames(caminho: Path, pasta_destino: Path, duracao: float | None, n: int = 3) -> list[Path]:
    """Extrai n frames (início/meio/fim) em JPEG. Retorna os caminhos."""
    if not ffmpeg_disponivel():
        return []
    pasta_destino.mkdir(parents=True, exist_ok=True)
    dur = duracao or 1.0
    pontos = [dur * f for f in ((0.15, 0.5, 0.85) if n == 3 else [i / (n + 1) for i in range(1, n + 1)])]
    frames = []
    for i, t in enumerate(pontos, start=1):
        destino = pasta_destino / f"frame{i}.jpg"
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(caminho), "-frames:v", "1",
                 "-vf", f"scale='min({TAM_MINIATURA},iw)':-2", "-q:v", "3", str(destino)],
                capture_output=True, timeout=60, check=True)
            if destino.exists() and destino.stat().st_size > 0:
                frames.append(destino)
        except subprocess.SubprocessError:
            continue
    return frames
