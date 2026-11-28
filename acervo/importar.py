"""Importação: varre a pasta de entrada, desempacota zips, remove duplicados e organiza."""

from __future__ import annotations

import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import midia, origens
from .config import EXT_IMAGEM, EXT_VIDEO, EXT_ZIP, Pastas
from .db import Banco

LIMIAR_QUASE_IGUAL = 4  # distância de phash: <= isso é a mesma imagem (re-salva/redimensionada)


@dataclass
class Relatorio:
    novos: int = 0
    repetidos: int = 0
    quase_iguais: int = 0
    ignorados: int = 0
    erros: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        s = (f"{self.novos} novos · {self.repetidos} já existiam · "
             f"{self.quase_iguais} quase iguais · {self.ignorados} ignorados")
        if self.erros:
            s += f" · {len(self.erros)} erros"
        return s


def _arquivos(pasta: Path) -> Iterable[Path]:
    for p in sorted(pasta.rglob("*")):
        if p.is_file() and not p.name.startswith(".") and "__MACOSX" not in p.parts:
            yield p


def _destino_unico(pasta: Path, nome: str) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / nome
    i = 1
    while alvo.exists():
        alvo = pasta / f"{Path(nome).stem}_{i}{Path(nome).suffix}"
        i += 1
    return alvo


def _extrair_zip(zip_path: Path, pasta_tmp: Path) -> Path:
    destino = pasta_tmp / zip_path.stem
    destino.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        base = destino.resolve()
        for info in z.infolist():
            alvo = (destino / info.filename).resolve()
            if not str(alvo).startswith(str(base)):  # proteção contra zip-slip
                continue
            ext = Path(info.filename).suffix.lower()
            if info.is_dir() or not (ext in EXT_IMAGEM | EXT_VIDEO | EXT_ZIP or
                                     Path(info.filename).name == "conversations.json"):
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(alvo, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return destino


def importar_arquivo(banco: Banco, pastas: Pastas, caminho: Path, raiz: Path | None,
                     mapa_chatgpt: dict | None, rel: Relatorio, origem_forcada: str | None = None,
                     so_ia: bool = False, origem_dica: str | None = None) -> int | None:
    ext = caminho.suffix.lower()
    if ext in EXT_IMAGEM:
        tipo = "imagem"
    elif ext in EXT_VIDEO:
        tipo = "video"
    else:
        rel.ignorados += 1
        return None

    info = origens.identificar(caminho, raiz, mapa_chatgpt)
    if origem_forcada:
        info["origem"] = origem_forcada
    elif info["origem"] == "desconhecida" and origem_dica:
        info["origem"] = origem_dica
    if info["origem"] == "envio_usuario":  # foto que ela mesma subiu no ChatGPT: não entra no acervo
        rel.ignorados += 1
        return None
    if so_ia and info["origem"] == "desconhecida":
        rel.ignorados += 1
        return None

    sha = midia.sha256(caminho)
    if banco.item_por_sha(sha):
        rel.repetidos += 1
        return None

    dados: dict = {"sha256": sha, "tipo": tipo, "nome_original": caminho.name, **info}

    try:
        if tipo == "imagem":
            im = midia.abrir_rgb(caminho)
            dados.update(largura=im.width, altura=im.height, phash=midia.phash(im),
                         cores=midia.cores_dominantes(im))
        else:
            sonda = midia.sondar_video(caminho)
            dados.update(largura=sonda.get("largura"), altura=sonda.get("altura"),
                         duracao=sonda.get("duracao"))
            dados["criado_em"] = dados.get("criado_em") or sonda.get("criado_em")
            if dados["origem"] == "desconhecida":
                meta = (sonda.get("texto_meta") or "").lower()
                if "google" in meta or "veo" in meta:
                    dados["origem"] = "gemini"
                elif "openai" in meta or "sora" in meta:
                    dados["origem"] = "chatgpt"
            im = None
    except Exception as e:  # arquivo corrompido / formato não suportado
        rel.erros.append(f"{caminho.name}: {e}")
        return None

    if not dados.get("criado_em"):
        dados["criado_em"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(caminho.stat().st_mtime))

    # quase-duplicado (mesma imagem salva de novo, upscale, outro formato)
    duplicado_de = None
    if dados.get("phash"):
        for iid, ph in banco.phashes():
            if midia.distancia_phash(dados["phash"], ph) <= LIMIAR_QUASE_IGUAL:
                duplicado_de = iid
                break

    mes = (dados["criado_em"] or "")[:7] or "sem-data"
    destino = _destino_unico(pastas.biblioteca / mes / dados["origem"], caminho.name)
    shutil.copy2(caminho, destino)
    dados["caminho"] = str(destino)
    if duplicado_de:
        dados["status"] = "duplicado"
        dados["duplicado_de"] = duplicado_de
        rel.quase_iguais += 1
    else:
        rel.novos += 1

    iid = banco.inserir_item(dados)

    pasta_thumb = pastas.miniaturas / str(iid)
    if tipo == "imagem" and im is not None:
        thumb = midia.salvar_miniatura(im, pasta_thumb / "thumb.jpg")
        banco.atualizar_item(iid, miniatura=str(thumb))
    elif tipo == "video":
        frames = midia.extrair_frames(destino, pasta_thumb, dados.get("duracao"))
        campos = {"frames": [str(f) for f in frames]}
        if frames:
            campos["miniatura"] = str(frames[len(frames) // 2])
            fim = midia.abrir_rgb(frames[len(frames) // 2])
            campos["cores"] = midia.cores_dominantes(fim)
        banco.atualizar_item(iid, **campos)
    return iid


def importar_pasta(banco: Banco, pastas: Pastas, pasta: Path | None = None, mover: bool = True,
                   so_ia: bool = False, progresso: Callable[[str], None] | None = None,
                   somente: set[Path] | None = None) -> Relatorio:
    """Importa tudo que estiver na pasta (padrão: entrada/).

    mover=True tira os originais da entrada e guarda em importados/ (assim a entrada
    fica vazia e nada é processado duas vezes). so_ia=True ignora arquivos cuja origem
    não for reconhecida (útil para vigiar a pasta Downloads).
    """
    pasta = Path(pasta or pastas.entrada).resolve()
    rel = Relatorio()
    with tempfile.TemporaryDirectory(prefix="acervo_") as tmp:
        tmp = Path(tmp)
        # cada original da entrada vira uma lista de arquivos de mídia + uma dica de origem
        lotes: list[tuple[Path, list[Path], str | None]] = []
        mapa: dict = {}
        for arq in _arquivos(pasta):
            if pastas.importados in arq.parents or (somente is not None and arq not in somente):
                continue
            dica = origens.origem_por_caminho(arq, pasta) or origens.origem_por_nome(arq.name)
            if arq.suffix.lower() in EXT_ZIP:
                try:
                    pendentes, internos = [_extrair_zip(arq, tmp)], []
                    while pendentes:
                        for interno in _arquivos(pendentes.pop()):
                            if interno.suffix.lower() in EXT_ZIP:
                                pendentes.append(_extrair_zip(interno, tmp))
                            elif interno.name == "conversations.json":
                                # export do ChatGPT: traz os prompts de cada imagem
                                mapa.update(origens.mapa_prompts_chatgpt(interno))
                                dica = dica or "chatgpt"
                            else:
                                internos.append(interno)
                    lotes.append((arq, internos, dica))
                except zipfile.BadZipFile as e:
                    rel.erros.append(f"{arq.name}: zip inválido ({e})")
            elif arq.name == "conversations.json":
                mapa.update(origens.mapa_prompts_chatgpt(arq))
            else:
                lotes.append((arq, [arq], dica))

        for original, arquivos, dica in lotes:
            aceitos = 0
            for arq in arquivos:
                if progresso:
                    progresso(arq.name)
                antes = (rel.novos, rel.repetidos, rel.quase_iguais)
                raiz = pasta if arq == original else tmp
                try:
                    importar_arquivo(banco, pastas, arq, raiz, mapa, rel, None, so_ia, dica)
                except Exception as e:
                    rel.erros.append(f"{arq.name}: {e}")
                    continue
                if (rel.novos, rel.repetidos, rel.quase_iguais) != antes:
                    aceitos += 1
            # só tira da entrada o que foi de fato reconhecido/importado
            if mover and aceitos and original.exists():
                rel_path = original.relative_to(pasta)
                alvo = _destino_unico(pastas.importados / rel_path.parent, original.name)
                shutil.move(str(original), alvo)
    return rel


def vigiar(banco: Banco, pastas: Pastas, pasta: Path | None = None, intervalo: int = 30,
           so_ia: bool = False, mover: bool = True, depois: Callable[[Relatorio], None] | None = None,
           parar: Callable[[], bool] | None = None) -> None:
    """Fica de olho na pasta e importa o que chegar.

    Cada arquivo é olhado uma vez só (por caminho+tamanho+data): o que não for de IA
    fica onde está e não é reprocessado. `depois` roda após cada importação com novidades.
    """
    pasta = Path(pasta or pastas.entrada).resolve()
    print(f"Vigiando {pasta} a cada {intervalo}s…", flush=True)
    tamanhos: dict[Path, int] = {}
    vistos: set[tuple] = set()
    while not (parar and parar()):
        prontos: set[Path] = set()
        try:
            for arq in _arquivos(pasta):
                if arq.suffix.lower() not in EXT_IMAGEM | EXT_VIDEO | EXT_ZIP | {".json"}:
                    continue
                st_ = arq.stat()
                assinatura = (arq, st_.st_size, st_.st_mtime)
                if assinatura in vistos:
                    continue
                # só importa quando o download terminou (tamanho estável entre duas leituras)
                if tamanhos.get(arq) == st_.st_size:
                    prontos.add(arq)
                    vistos.add(assinatura)
                tamanhos[arq] = st_.st_size
        except OSError as e:
            print("erro lendo a pasta:", e, flush=True)
        if prontos:
            rel = importar_pasta(banco, pastas, pasta, mover=mover, so_ia=so_ia, somente=prontos)
            if rel.novos or rel.erros:
                print(time.strftime("%H:%M:%S"), rel, flush=True)
                for e in rel.erros:
                    print("  erro:", e, flush=True)
            if rel.novos and depois:
                depois(rel)
            tamanhos = {p: t for p, t in tamanhos.items() if p.exists()}
        time.sleep(intervalo)
