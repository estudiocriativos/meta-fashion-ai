"""Monta sugestões de carrosséis a partir do acervo analisado."""

from __future__ import annotations

import colorsys
import json
from collections import defaultdict

from . import ia
from .db import Banco, json_ou

MIN_SLIDES, MAX_SLIDES = 3, 10
LOTE_CATALOGO = 220  # itens por chamada (o catálogo vai só como texto)

SCHEMA = {
    "type": "object",
    "properties": {
        "carrosseis": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string", "description": "nome interno curto do post"},
                    "conceito": {"type": "string", "description": "a ideia/narrativa do carrossel"},
                    "motivo": {"type": "string", "description": "por que essas imagens funcionam juntas"},
                    "formato": {"type": "string", "enum": ["carrossel", "reels"]},
                    "slides": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "integer"},
                                "nota": {"type": "string", "description": "texto opcional para sobrepor no slide"},
                            },
                            "required": ["id", "nota"],
                            "additionalProperties": False,
                        },
                    },
                    "legenda": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["titulo", "conceito", "motivo", "formato", "slides", "legenda", "hashtags"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["carrosseis"],
    "additionalProperties": False,
}


def _sistema(perfil: dict) -> str:
    return f"""Você é estrategista de conteúdo e editora de moda de {perfil['nome']} ({perfil['arroba']}).
Ela gera muito material com IA (Midjourney, ChatGPT, Gemini) e quase não posta.
Seu trabalho: transformar o acervo dela em carrosséis de Instagram prontos para publicar.

Perfil:
- Nicho: {perfil['nicho']}
- Público: {perfil['publico']}
- Tom de voz: {perfil['tom_de_voz']}
- Idioma das legendas: {perfil['idioma']}
- CTA padrão: {perfil['cta_padrao']}

Regras para montar cada carrossel:
- {MIN_SLIDES} a {MAX_SLIDES} slides, usando só ids do catálogo; nenhum id em dois carrosséis.
- Coerência visual: mesma estética/paleta/história. Misturar origens é ok se combinar.
- O slide 1 é a capa: a imagem mais forte, que para o scroll (papel=capa, qualidade alta).
- Sequência com ritmo: capa -> desenvolvimento (looks, detalhes, variações) -> fechamento.
- Evite itens com postavel=false ou qualidade < 5.
- Vídeos podem virar Reels (formato=reels, 1 a 3 itens) ou entrar num carrossel.
- Legenda: gancho forte na 1ª linha, 2-5 linhas curtas, termina com CTA. Sem prometer coisas falsas.
- Se a imagem foi feita com IA, a legenda não deve fingir que é foto real.
- "nota" é um texto curto opcional para escrever sobre o slide (pode ficar vazio).
- 5 a 12 hashtags relevantes, incluindo: {' '.join(perfil.get('hashtags_fixas', []))}.
Prefira menos carrosséis e excelentes a muitos fracos."""


def _linha_catalogo(it) -> dict:
    a = json_ou(it["analise"], {})
    return {
        "id": it["id"],
        "tipo": it["tipo"],
        "origem": it["origem"],
        "data": (it["criado_em"] or "")[:10],
        "proporcao": f"{it['largura']}x{it['altura']}",
        "categoria": it["categoria"],
        "descricao": (it["descricao"] or "")[:220],
        "estetica": a.get("estetica", []),
        "pecas": a.get("pecas", [])[:6],
        "mood": a.get("mood"),
        "cores": json_ou(it["cores"], [])[:4],
        "tags": json_ou(it["tags"], [])[:8],
        "qualidade": it["qualidade"],
        "papel": a.get("papel"),
        "postavel": bool(it["postavel"]),
        "prompt": (it["prompt"] or "")[:160],
    }


def disponiveis(banco: Banco) -> list:
    usados = banco.ids_em_carrosseis_ativos()
    return [it for it in banco.itens(status=["analisado"]) if it["id"] not in usados]


def _validar(banco: Banco, propostos: list[dict], validos: set[int]) -> list[tuple[dict, list[dict]]]:
    usados: set[int] = set()
    out = []
    for c in propostos:
        slides = []
        for s in c.get("slides", []):
            iid = s.get("id")
            if iid in validos and iid not in usados and iid not in {x["id"] for x in slides}:
                slides.append(s)
        minimo = 1 if c.get("formato") == "reels" else MIN_SLIDES
        if len(slides) < minimo:
            continue
        slides = slides[:MAX_SLIDES]
        usados.update(s["id"] for s in slides)
        c["capa_id"] = slides[0]["id"]
        out.append((c, slides))
    return out


def sugerir_com_ia(banco: Banco, perfil: dict, quantidade: int = 6, cli=None) -> list[int]:
    itens = disponiveis(banco)
    if not itens:
        return []
    criados: list[int] = []
    lotes = [itens[i:i + LOTE_CATALOGO] for i in range(0, len(itens), LOTE_CATALOGO)]
    por_lote = max(1, round(quantidade / len(lotes)))
    for lote in lotes:
        catalogo = "\n".join(json.dumps(_linha_catalogo(it), ensure_ascii=False) for it in lote)
        pedido = (f"Catálogo ({len(lote)} itens, um JSON por linha):\n{catalogo}\n\n"
                  f"Monte até {por_lote} carrosséis. Se o material não render tudo isso com qualidade, monte menos.")
        resp = ia.json_estruturado(_sistema(perfil), [{"type": "text", "text": pedido}], SCHEMA,
                                   esforco="high", max_tokens=32000, cli=cli)
        validos = {it["id"] for it in lote} - banco.ids_em_carrosseis_ativos()
        for c, slides in _validar(banco, resp.get("carrosseis", []), validos):
            c["gerado_por"] = "ia"
            criados.append(banco.inserir_carrossel(c, slides))
    return criados


# ── modo sem IA: agrupa por mês + família de cor ─────────────────────────────
def _familia_cor(hexa: str | None) -> str:
    if not hexa:
        return "neutro"
    r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if s < 0.18 or l < 0.12 or l > 0.9:
        return "neutros" if l > 0.5 else "escuros"
    return ["quentes", "quentes", "terrosos", "verdes", "frios", "frios", "roxos/rosas", "quentes"][int(h * 8) % 8]


def sugerir_heuristica(banco: Banco, perfil: dict, quantidade: int = 6) -> list[int]:
    grupos: dict[tuple, list] = defaultdict(list)
    for it in disponiveis(banco):
        if not it["postavel"]:
            continue
        cor = (json_ou(it["cores"], []) or [None])[0]
        grupos[((it["criado_em"] or "")[:7], _familia_cor(cor), it["tipo"])].append(it)
    ordenados = sorted(grupos.items(), key=lambda kv: -len(kv[1]))
    criados = []
    for (mes, familia, tipo), itens in ordenados:
        if len(criados) >= quantidade:
            break
        itens = sorted(itens, key=lambda i: -(i["qualidade"] or 0))
        if tipo == "video":
            for it in itens[:3]:
                c = {"titulo": f"Reels · {familia} · {mes}", "formato": "reels", "gerado_por": "heuristica",
                     "conceito": "Vídeo do acervo pronto para Reels.", "motivo": "Agrupado por paleta e data.",
                     "legenda": f"{(it['descricao'] or '').strip()}\n\n{perfil['cta_padrao']}",
                     "hashtags": perfil.get("hashtags_fixas", []), "capa_id": it["id"]}
                criados.append(banco.inserir_carrossel(c, [{"id": it["id"], "nota": ""}]))
            continue
        for i in range(0, len(itens), MAX_SLIDES):
            bloco = itens[i:i + MAX_SLIDES]
            if len(bloco) < MIN_SLIDES or len(criados) >= quantidade:
                break
            c = {"titulo": f"Paleta {familia} · {mes}", "formato": "carrossel", "gerado_por": "heuristica",
                 "conceito": f"Seleção em tons {familia} criada em {mes}.",
                 "motivo": "Agrupado automaticamente por paleta de cor e período (modo sem IA).",
                 "legenda": f"Uma seleção em tons {familia} ✦\n\nQual é a sua favorita? Comenta o número.\n\n"
                            f"{perfil['cta_padrao']}",
                 "hashtags": perfil.get("hashtags_fixas", []), "capa_id": bloco[0]["id"]}
            criados.append(banco.inserir_carrossel(c, [{"id": x["id"], "nota": ""} for x in bloco]))
    return criados


def sugerir(banco: Banco, perfil: dict, quantidade: int = 6, usar_ia: bool | None = None, cli=None) -> dict:
    usar_ia = ia.disponivel() if usar_ia is None else usar_ia
    if usar_ia:
        return {"ids": sugerir_com_ia(banco, perfil, quantidade, cli=cli), "modo": "ia"}
    return {"ids": sugerir_heuristica(banco, perfil, quantidade), "modo": "heuristica"}
