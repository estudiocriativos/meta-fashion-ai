"""Exporta um carrossel pronto para postar: slides no tamanho do Instagram + legenda + zip."""

from __future__ import annotations

import re
import shutil
import unicodedata
import zipfile
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import midia
from .config import Pastas
from .db import Banco, json_ou

FORMATOS = {"4:5": (1080, 1350), "1:1": (1080, 1080), "9:16": (1080, 1920)}


def _slug(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", txt.lower()).strip("-")[:50] or "carrossel"


def enquadrar(im: Image.Image, tamanho: tuple[int, int], modo: str = "cortar") -> Image.Image:
    """modo='cortar' preenche o quadro cortando as sobras (centro levemente acima, bom p/ rostos);
    modo='encaixar' mostra a imagem inteira sobre um fundo desfocado da própria imagem."""
    if modo == "encaixar":
        fundo = ImageOps.fit(im, tamanho, Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
        frente = im.copy()
        frente.thumbnail(tamanho, Image.LANCZOS)
        fundo.paste(frente, ((tamanho[0] - frente.width) // 2, (tamanho[1] - frente.height) // 2))
        return fundo
    return ImageOps.fit(im, tamanho, Image.LANCZOS, centering=(0.5, 0.4))


def texto_legenda(c, perfil: dict | None = None) -> str:
    hashtags = " ".join(h if h.startswith("#") else f"#{h}" for h in json_ou(c["hashtags"], []))
    return f"{(c['legenda'] or '').strip()}\n\n{hashtags}".strip() + "\n"


def exportar(banco: Banco, pastas: Pastas, cid: int, formato: str = "4:5", modo: str = "cortar") -> Path:
    c = banco.carrossel(cid)
    if c is None:
        raise ValueError(f"Carrossel {cid} não existe")
    tamanho = FORMATOS.get(formato, FORMATOS["4:5"])
    destino = pastas.exportados / f"{cid:04d}-{_slug(c['titulo'])}"
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)

    roteiro = [f"# {c['titulo']}", "", c["conceito"] or "", ""]
    for s in banco.slides(cid):
        n = f"{s['posicao']:02d}"
        if s["tipo"] == "imagem":
            im = enquadrar(midia.abrir_rgb(Path(s["caminho"])), tamanho, modo)
            im.save(destino / f"{n}.jpg", "JPEG", quality=95, subsampling=0)
        else:
            shutil.copy2(s["caminho"], destino / f"{n}{Path(s['caminho']).suffix.lower()}")
        linha = f"{n}. {s['descricao'] or s['nome_original']}"
        if s["nota"]:
            linha += f"\n    texto no slide: {s['nota']}"
        roteiro.append(linha)

    (destino / "legenda.txt").write_text(texto_legenda(c), encoding="utf-8")
    (destino / "roteiro.txt").write_text("\n".join(roteiro) + "\n", encoding="utf-8")

    zip_path = destino.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(destino.iterdir()):
            z.write(f, f"{destino.name}/{f.name}")
    return zip_path
