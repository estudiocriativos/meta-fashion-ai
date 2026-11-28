"""Identifica de qual IA veio cada arquivo e tenta recuperar o prompt.

Heurísticas, em ordem de confiança:
1. Pasta: arquivos dentro de .../midjourney/, .../chatgpt/ (ou gpt, openai, sora),
   .../gemini/ (ou google, veo, flow, imagen).
2. Nome do arquivo (padrões conhecidos de download de cada plataforma).
3. Metadados embutidos (PNG text chunks, XMP, C2PA).
4. Mapa de prompts do export do ChatGPT (conversations.json), quando existir.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from PIL import Image

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)

PASTAS = {
    "midjourney": "midjourney", "mj": "midjourney",
    "chatgpt": "chatgpt", "gpt": "chatgpt", "openai": "chatgpt", "dalle": "chatgpt",
    "dall-e": "chatgpt", "sora": "chatgpt", "dalle-generations": "chatgpt",
    "gemini": "gemini", "google": "gemini", "veo": "gemini", "flow": "gemini",
    "imagen": "gemini", "whisk": "gemini", "nanobanana": "gemini", "nano-banana": "gemini",
}

PADROES_NOME = [
    (re.compile(r"^(chatgpt image|dall[·.\-_ ]?e)", re.I), "chatgpt"),
    (re.compile(r"^file[-_][A-Za-z0-9]{10,}", re.I), "chatgpt"),
    (re.compile(r"^takeout-", re.I), "gemini"),  # zip do Google Takeout (exportar só o Gemini)
    (re.compile(r"sora", re.I), "chatgpt"),
    (re.compile(r"^gemini[_ ]generated[_ ]image", re.I), "gemini"),
    (re.compile(r"(^|[_\- ])(veo|imagen|whisk|gemini)([_\- ]|\d|$)", re.I), "gemini"),
    (re.compile(r"(midjourney|^mj[_\-])", re.I), "midjourney"),
]

# metadados que algumas plataformas gravam
CHAVES_PROMPT = ("Description", "description", "parameters", "prompt", "Prompt", "Comment", "comment",
                 "Title", "UserComment")


def origem_por_caminho(caminho: Path, raiz: Path | None = None) -> str | None:
    partes = caminho.parts
    if raiz is not None:
        try:
            partes = caminho.relative_to(raiz).parts
        except ValueError:
            pass
    for parte in reversed(partes[:-1]):
        chave = parte.lower().strip()
        if chave in PASTAS:
            return PASTAS[chave]
    return None


def origem_por_nome(nome: str) -> str | None:
    base = Path(nome).stem
    for padrao, origem in PADROES_NOME:
        if padrao.search(base):
            return origem
    # padrão do download do Midjourney: usuario_palavras_do_prompt_<uuid>[_N]
    if UUID.search(base) and base.count("_") >= 2:
        return "midjourney"
    return None


def prompt_por_nome_midjourney(nome: str) -> str | None:
    base = Path(nome).stem
    m = UUID.search(base)
    if not m:
        return None
    antes = base[: m.start()].strip("_")
    if "_" not in antes:
        return None
    _usuario, resto = antes.split("_", 1)
    texto = resto.replace("_", " ").strip()
    return texto or None


def prompt_por_nome_dalle(nome: str) -> str | None:
    # "DALL·E 2024-01-31 10.20.11 - a woman in a red coat..."
    m = re.match(r"^dall[·.\-_ ]?e.*?\s-\s(.+)$", Path(nome).stem, re.I)
    return m.group(1).strip() if m else None


def data_por_nome(nome: str) -> str | None:
    base = Path(nome).stem
    m = re.search(r"(20\d\d)[-_.](\d\d)[-_.](\d\d)(?:[ T_](\d\d)[._:](\d\d)[._:](\d\d))?", base)
    if m:
        a, mes, d, h, mi, s = m.groups()
        try:
            return datetime(int(a), int(mes), int(d), int(h or 0), int(mi or 0), int(s or 0)).isoformat()
        except ValueError:
            pass
    # "ChatGPT Image Jun 3, 2025, 10_15_22 AM"
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (20\d\d)(?:, (\d{1,2})_(\d\d)_(\d\d) ?([AP]M))?", base)
    if m:
        try:
            mes, d, a, h, mi, s, ap = m.groups()
            dt = datetime.strptime(f"{mes} {d} {a}", "%b %d %Y")
            if h:
                hh = int(h) % 12 + (12 if ap == "PM" else 0)
                dt = dt.replace(hour=hh, minute=int(mi), second=int(s))
            return dt.isoformat()
        except ValueError:
            pass
    return None


def metadados_imagem(caminho: Path) -> dict:
    """Lê chunks de texto/XMP. Retorna {'texto': str, 'prompt': str|None, 'origem': str|None}."""
    out = {"texto": "", "prompt": None, "origem": None}
    try:
        with Image.open(caminho) as im:
            info = dict(im.info)
            textos = []
            for k, v in info.items():
                if isinstance(v, bytes):
                    v = v.decode("utf-8", "ignore")
                if isinstance(v, str):
                    textos.append(f"{k}={v}")
                    if k in CHAVES_PROMPT and v.strip() and out["prompt"] is None and len(v) < 4000:
                        out["prompt"] = v.strip()
            try:
                xmp = im.getxmp() if hasattr(im, "getxmp") else {}
                if xmp:
                    textos.append(json.dumps(xmp, default=str)[:5000])
            except Exception:
                pass
            out["texto"] = "\n".join(textos)
    except Exception:
        return out
    baixo = out["texto"].lower()
    if "midjourney" in baixo or "job id:" in baixo or re.search(r"--(ar|v|style|stylize|chaos|sref)\b", baixo):
        out["origem"] = "midjourney"
    elif "openai" in baixo or "chatgpt" in baixo or "dall" in baixo:
        out["origem"] = "chatgpt"
    elif "google" in baixo or "gemini" in baixo or "imagen" in baixo:
        out["origem"] = "gemini"
    # Midjourney grava "prompt --ar 4:5 ... Job ID: ..." na Description
    if out["prompt"]:
        out["prompt"] = re.sub(r"\s*Job ID:.*$", "", out["prompt"], flags=re.S).strip()
    return out


def mapa_prompts_chatgpt(conversations_json: Path) -> dict[str, dict]:
    """Do export do ChatGPT (conversations.json) extrai {file_id: {prompt, data, conversa}}.

    O formato é interno e pode mudar; a leitura é tolerante a falhas.
    """
    try:
        dados = json.loads(conversations_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    mapa: dict[str, dict] = {}
    for conversa in dados if isinstance(dados, list) else []:
        titulo = conversa.get("title") or ""
        ultimo_pedido = ""
        nos = (conversa.get("mapping") or {}).values()
        nos = sorted(nos, key=lambda n: ((n.get("message") or {}).get("create_time") or 0))
        for no in nos:
            msg = no.get("message") or {}
            autor = (msg.get("author") or {}).get("role")
            conteudo = msg.get("content") or {}
            partes = conteudo.get("parts") or []
            for parte in partes:
                if isinstance(parte, str) and autor == "user" and parte.strip():
                    ultimo_pedido = parte.strip()
                if isinstance(parte, dict) and parte.get("content_type") == "image_asset_pointer":
                    ptr = parte.get("asset_pointer") or ""
                    fid = ptr.split("://")[-1]
                    meta = parte.get("metadata") or {}
                    prompt = ((meta.get("dalle") or {}).get("prompt")
                              or (meta.get("generation") or {}).get("prompt") or ultimo_pedido)
                    ts = msg.get("create_time")
                    mapa[fid] = {
                        "autor": autor,  # "user" = foto que ela enviou no chat, não é geração
                        "prompt": prompt,
                        "data": datetime.fromtimestamp(ts).isoformat() if ts else None,
                        "conversa": titulo,
                    }
    return mapa


def identificar(caminho: Path, raiz: Path | None = None, mapa_chatgpt: dict | None = None) -> dict:
    """Retorna {'origem', 'prompt', 'criado_em'} para um arquivo."""
    nome = caminho.name
    origem = origem_por_caminho(caminho, raiz) or origem_por_nome(nome)
    meta = metadados_imagem(caminho) if caminho.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else {}
    origem = origem or meta.get("origem") or "desconhecida"

    prompt = meta.get("prompt")
    criado_em = data_por_nome(nome)

    if mapa_chatgpt:
        m = re.match(r"^(file[-_][A-Za-z0-9]+)", nome)
        if m:
            for fid, info in mapa_chatgpt.items():
                if fid.startswith(m.group(1)) or m.group(1).startswith(fid):
                    if info.get("autor") == "user":
                        return {"origem": "envio_usuario", "prompt": None, "criado_em": info.get("data")}
                    prompt = prompt or info.get("prompt")
                    criado_em = criado_em or info.get("data")
                    origem = "chatgpt"
                    break
    if not prompt and origem == "midjourney":
        prompt = prompt_por_nome_midjourney(nome)
    if not prompt and origem == "chatgpt":
        prompt = prompt_por_nome_dalle(nome)
    return {"origem": origem, "prompt": prompt, "criado_em": criado_em}
