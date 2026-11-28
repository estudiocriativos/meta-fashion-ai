"""Análise de cada imagem/vídeo: descrição, categoria, estética, qualidade e problemas."""

from __future__ import annotations

import base64
import colorsys
import io
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from PIL import Image

from . import ia, midia
from .db import Banco, json_ou

CATEGORIAS = ["editorial", "look", "produto", "detalhe", "beleza", "conceito", "ambiente", "bastidores", "outro"]
PAPEIS = ["capa", "miolo", "fechamento", "qualquer"]

SCHEMA = {
    "type": "object",
    "properties": {
        "descricao": {"type": "string", "description": "1-2 frases em português descrevendo a imagem"},
        "categoria": {"type": "string", "enum": CATEGORIAS},
        "estetica": {"type": "array", "items": {"type": "string"},
                     "description": "2-4 rótulos de estética (ex.: quiet luxury, y2k, dark romance)"},
        "pecas": {"type": "array", "items": {"type": "string"}, "description": "peças/acessórios visíveis"},
        "mood": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}, "description": "5-10 tags curtas em português"},
        "qualidade": {"type": "integer", "description": "1 a 10: quão pronta para postar está"},
        "papel": {"type": "string", "enum": PAPEIS},
        "problemas": {"type": "array", "items": {"type": "string"},
                      "description": "defeitos típicos de IA: mãos/dedos, rosto deformado, texto ilegível, "
                                     "marca d'água, artefatos, anatomia, tecido derretendo"},
        "postavel": {"type": "boolean"},
    },
    "required": ["descricao", "categoria", "estetica", "pecas", "mood", "tags", "qualidade", "papel",
                 "problemas", "postavel"],
    "additionalProperties": False,
}

SISTEMA = """Você é diretora de arte e curadora de conteúdo de moda para Instagram.
Você recebe uma imagem (ou frames de um vídeo) gerada por IA e faz a ficha técnica dela
para um acervo. Seja honesta sobre a qualidade: 9-10 só para material de capa de revista,
5-6 para material ok que precisa de contexto, abaixo de 4 para o que não deve ir ao ar.
Marque postavel=false se houver defeito visível que um seguidor notaria (mãos, rosto,
texto deformado, marca d'água). papel="capa" só para imagens que param o scroll."""


def _b64_jpeg(caminho: str | Path, lado: int = 1024) -> str:
    im = midia.abrir_rgb(Path(caminho))
    im.thumbnail((lado, lado), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode()


def _conteudo(item) -> list[dict]:
    if item["tipo"] == "video":
        imagens = json_ou(item["frames"], []) or ([item["miniatura"]] if item["miniatura"] else [])
        cabecalho = f"Vídeo de {item['duracao'] or '?'}s. Frames do início, meio e fim:"
    else:
        imagens = [item["caminho"]]
        cabecalho = "Imagem:"
    blocos: list[dict] = [{"type": "text", "text": cabecalho}]
    for img in imagens[:4]:
        blocos.append({"type": "image",
                       "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64_jpeg(img)}})
    extra = f"Origem: {item['origem']}. Proporção: {item['largura']}x{item['altura']}."
    if item["prompt"]:
        extra += f"\nPrompt usado na geração (pode ajudar): {item['prompt'][:800]}"
    blocos.append({"type": "text", "text": extra})
    return blocos


def analisar_com_ia(item, cli=None) -> dict:
    return ia.json_estruturado(SISTEMA, _conteudo(item), SCHEMA, esforco="low", cli=cli)


# ── modo sem IA ──────────────────────────────────────────────────────────────
def _nome_cor(hexa: str) -> str:
    r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if l < 0.15:
        return "preto"
    if l > 0.88:
        return "branco"
    if s < 0.15:
        return "cinza" if l < 0.6 else "off-white"
    graus = h * 360
    for limite, nome in ((15, "vermelho"), (40, "laranja"), (65, "dourado"), (160, "verde"),
                         (200, "azul-petróleo"), (255, "azul"), (290, "roxo"), (335, "rosa"), (360, "vermelho")):
        if graus <= limite:
            return nome
    return "cor"


def analisar_heuristica(item) -> dict:
    cores = json_ou(item["cores"], [])
    nomes = list(dict.fromkeys(_nome_cor(c) for c in cores))
    prompt = (item["prompt"] or "").lower()
    tags = nomes[:3]
    for palavra in ("editorial", "runway", "street", "couture", "minimal", "vintage", "beauty",
                    "jewelry", "bag", "dress", "vestido", "bolsa", "joia", "campanha", "lookbook"):
        if palavra in prompt:
            tags.append(palavra)
    orient = "vertical" if (item["altura"] or 0) > (item["largura"] or 0) else "horizontal/quadrada"
    return {
        "descricao": (item["prompt"] or item["nome_original"] or "")[:200],
        "categoria": "outro",
        "estetica": [],
        "pecas": [],
        "mood": nomes[0] if nomes else "",
        "tags": tags + [orient, item["tipo"]],
        "qualidade": 6,
        "papel": "qualquer",
        "problemas": [],
        "postavel": True,
    }


def _gravar(banco: Banco, item_id: int, analise: dict) -> None:
    banco.atualizar_item(
        item_id,
        analise=analise,
        descricao=analise.get("descricao"),
        categoria=analise.get("categoria"),
        tags=analise.get("tags", []),
        qualidade=int(analise.get("qualidade") or 0),
        postavel=1 if analise.get("postavel", True) else 0,
        status="analisado",
    )


def analisar_pendentes(banco: Banco, usar_ia: bool | None = None, limite: int | None = None,
                       paralelo: int = 4, progresso: Callable[[int, int, str], None] | None = None,
                       cli=None) -> dict:
    """Analisa itens com status 'novo'. Retorna {'ok': n, 'erros': [...], 'modo': 'ia'|'heuristica'}."""
    usar_ia = ia.disponivel() if usar_ia is None else usar_ia
    pendentes = banco.itens(status=["novo"], limite=limite)
    total, feitos, erros = len(pendentes), 0, []
    if not usar_ia:
        for it in pendentes:
            _gravar(banco, it["id"], {**analisar_heuristica(it), "_modo": "heuristica"})
            feitos += 1
            if progresso:
                progresso(feitos, total, it["nome_original"])
        return {"ok": feitos, "erros": erros, "modo": "heuristica"}

    with ThreadPoolExecutor(max_workers=paralelo) as ex:
        futuros = {ex.submit(analisar_com_ia, it, cli): it for it in pendentes}
        for fut in as_completed(futuros):
            it = futuros[fut]
            try:
                _gravar(banco, it["id"], {**fut.result(), "_modo": "ia"})
            except Exception as e:  # um arquivo ruim não pode derrubar o lote inteiro
                erros.append(f"{it['nome_original']}: {e}")
            feitos += 1
            if progresso:
                progresso(feitos, total, it["nome_original"])
    return {"ok": feitos - len(erros), "erros": erros, "modo": "ia"}
