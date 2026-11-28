"""Caminhos e configurações do Acervo.

Tudo fica dentro de uma pasta de dados (padrão: ./dados_acervo, ou a variável
de ambiente ACERVO_DIR). Estrutura:

    dados_acervo/
        entrada/            <- onde a Fran joga os downloads (ou aponte para o Drive)
            midjourney/     <- subpastas opcionais ajudam a identificar a origem
            chatgpt/
            gemini/
        importados/         <- originais já processados saem da entrada e vêm pra cá
        biblioteca/         <- cópia organizada por AAAA-MM/origem/
        miniaturas/         <- thumbs e frames de vídeo
        exportados/         <- carrosséis prontos para postar (jpg + legenda + zip)
        acervo.db           <- banco SQLite
        perfil.json         <- tom de voz / nicho usados nas legendas
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

MODELO = os.environ.get("ACERVO_MODELO", "claude-opus-5-5")

EXT_IMAGEM = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".avif", ".bmp", ".tif", ".tiff"}
EXT_VIDEO = {".mp4", ".mov", ".webm", ".m4v", ".avi", ".mkv"}
EXT_ZIP = {".zip"}

PERFIL_PADRAO = {
    "nome": "Fran",
    "arroba": "@fran",
    "nicho": "moda e direção criativa com IA",
    "publico": "mulheres apaixonadas por moda, criadoras e marcas",
    "tom_de_voz": "elegante, próximo e inspirador; frases curtas; sem exagero de emojis",
    "idioma": "português do Brasil",
    "cta_padrao": "Salva pra se inspirar depois ✦",
    "hashtags_fixas": ["#modacomia", "#fashionai"],
    "formato": "4:5",
}


@dataclass(frozen=True)
class Pastas:
    raiz: Path

    @property
    def entrada(self) -> Path:
        return self.raiz / "entrada"

    @property
    def importados(self) -> Path:
        return self.raiz / "importados"

    @property
    def biblioteca(self) -> Path:
        return self.raiz / "biblioteca"

    @property
    def miniaturas(self) -> Path:
        return self.raiz / "miniaturas"

    @property
    def exportados(self) -> Path:
        return self.raiz / "exportados"

    @property
    def banco(self) -> Path:
        return self.raiz / "acervo.db"

    @property
    def perfil(self) -> Path:
        return self.raiz / "perfil.json"

    def criar(self) -> "Pastas":
        for p in (self.entrada, self.importados, self.biblioteca, self.miniaturas, self.exportados):
            p.mkdir(parents=True, exist_ok=True)
        for origem in ("midjourney", "chatgpt", "gemini"):
            (self.entrada / origem).mkdir(exist_ok=True)
        return self


def pastas(raiz: str | Path | None = None) -> Pastas:
    raiz = Path(raiz or os.environ.get("ACERVO_DIR", "dados_acervo")).expanduser().resolve()
    return Pastas(raiz).criar()


def carregar_perfil(p: Pastas) -> dict:
    if p.perfil.exists():
        try:
            dados = json.loads(p.perfil.read_text(encoding="utf-8"))
            return {**PERFIL_PADRAO, **dados}
        except (json.JSONDecodeError, OSError):
            pass
    return dict(PERFIL_PADRAO)


def salvar_perfil(p: Pastas, perfil: dict) -> None:
    p.perfil.write_text(json.dumps(perfil, ensure_ascii=False, indent=2), encoding="utf-8")
