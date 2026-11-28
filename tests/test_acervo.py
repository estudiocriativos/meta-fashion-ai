"""Testes do Acervo (rodam sem internet: a IA é simulada por um cliente falso)."""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, PngImagePlugin

from acervo import analisar, exportar, importar, origens, sugerir
from acervo.config import carregar_perfil, pastas
from acervo.db import Banco, json_ou

UUID = "3f2a1b4c-1111-2222-3333-44445555666"


def _img(path: Path, cor, size=(896, 1120), descricao=None, semente=0):
    import random
    rnd = random.Random(semente)
    im = Image.new("RGB", size, cor)
    d = ImageDraw.Draw(im)
    for _ in range(12):
        x, y = rnd.randint(0, size[0]), rnd.randint(0, size[1])
        d.ellipse([x, y, x + rnd.randint(40, 300), y + rnd.randint(40, 300)],
                  fill=tuple(max(0, min(255, c + rnd.randint(-80, 80))) for c in cor))
    path.parent.mkdir(parents=True, exist_ok=True)
    if descricao:
        info = PngImagePlugin.PngInfo()
        info.add_text("Description", descricao)
        im.save(path, pnginfo=info)
    else:
        im.save(path)
    return im


@pytest.fixture
def acervo(tmp_path):
    ps = pastas(tmp_path / "dados")
    ent = ps.entrada
    for i, cor in enumerate([(150, 20, 30), (170, 30, 40), (140, 10, 25), (190, 40, 50)]):
        _img(ent / "midjourney" / f"fran_red_couture_gown_{UUID}{i}_{i}.png", cor, semente=i)
    _img(ent / "Gemini_Generated_Image_x1.png", (20, 60, 140), semente=10)
    im = _img(ent / "solta.png", (230, 220, 200), descricao="beige trench --ar 4:5 --v 7 Job ID: abc", semente=11)
    im.resize((600, 750)).save(ent / "solta_menor.jpg")

    tmp = tmp_path / "export"
    tmp.mkdir()
    conv = [{"title": "Praia", "mapping": {"b": {"message": {
        "author": {"role": "assistant"}, "create_time": 1717000100,
        "content": {"parts": [{"content_type": "image_asset_pointer",
                               "asset_pointer": "file-service://file-ABCDEF1234567890",
                               "metadata": {"dalle": {"prompt": "linen beach outfit"}}}]}}}}}]
    (tmp / "conversations.json").write_text(json.dumps(conv))
    _img(tmp / "file-ABCDEF1234567890-linen.png", (220, 190, 120), semente=20)
    _img(tmp / "DALL·E 2024-01-31 10.20.11 - golden sand dress.png", (200, 170, 100), semente=21)
    with zipfile.ZipFile(ent / "export.zip", "w") as z:
        for f in tmp.iterdir():
            z.write(f, f"pasta/{f.name}")
    (ent / "notas.txt").write_text("x")
    return ps, Banco(ps.banco)


def test_importa_identifica_e_deduplica(acervo):
    ps, banco = acervo
    rel = importar.importar_pasta(banco, ps)
    assert rel.novos == 8 and rel.quase_iguais == 1 and rel.ignorados == 1, rel
    itens = {r["nome_original"]: r for r in banco.itens()}
    assert itens["solta.png"]["origem"] == "midjourney"
    assert itens["solta.png"]["prompt"].startswith("beige trench")
    assert itens["solta_menor.jpg"]["status"] == "duplicado"
    assert itens["file-ABCDEF1234567890-linen.png"]["prompt"] == "linen beach outfit"
    assert itens["DALL·E 2024-01-31 10.20.11 - golden sand dress.png"]["prompt"] == "golden sand dress"
    assert itens["Gemini_Generated_Image_x1.png"]["origem"] == "gemini"
    assert sum(r["origem"] == "midjourney" for r in itens.values()) == 5
    # a entrada fica só com o que não é mídia; reimportar não duplica nada
    assert [p.name for p in ps.entrada.rglob("*") if p.is_file()] == ["notas.txt"]
    shutil.copy(next(ps.importados.rglob("solta.png")), ps.entrada / "de_novo.png")
    assert importar.importar_pasta(banco, ps).repetidos == 1


def test_so_ia_nao_mexe_em_arquivos_comuns(tmp_path):
    ps = pastas(tmp_path / "d")
    downloads = tmp_path / "Downloads"
    _img(downloads / "IMG_2034.png", (10, 10, 10))
    _img(downloads / "Gemini_Generated_Image_z.png", (10, 200, 10))
    rel = importar.importar_pasta(Banco(ps.banco), ps, downloads, so_ia=True)
    assert rel.novos == 1 and rel.ignorados == 1
    assert (downloads / "IMG_2034.png").exists()
    assert not (downloads / "Gemini_Generated_Image_z.png").exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sem ffmpeg")
def test_video_gera_frames(tmp_path):
    ps = pastas(tmp_path / "d")
    v = ps.entrada / "gemini" / "veo.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=720x1280:rate=24",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    banco = Banco(ps.banco)
    importar.importar_pasta(banco, ps)
    it = banco.itens()[0]
    assert it["tipo"] == "video" and it["origem"] == "gemini" and (it["altura"], it["largura"]) == (1280, 720)
    assert len(json_ou(it["frames"], [])) == 3


class ClienteFalso:
    """Imita client.beta.messages.stream(...).get_final_message()."""

    def __init__(self, resposta):
        self.resposta = resposta
        self.chamadas = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw):
        self.chamadas.append(kw)
        texto = json.dumps(self.resposta(kw) if callable(self.resposta) else self.resposta)
        msg = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=texto)])

        class Ctx:
            def __enter__(s):
                return SimpleNamespace(get_final_message=lambda: msg)

            def __exit__(s, *a):
                return False
        return Ctx()


def test_fluxo_com_ia_simulada(acervo):
    ps, banco = acervo
    importar.importar_pasta(banco, ps)
    ficha = {"descricao": "vestido vermelho", "categoria": "editorial", "estetica": ["couture"],
             "pecas": ["vestido"], "mood": "dramático", "tags": ["vermelho"], "qualidade": 8,
             "papel": "capa", "problemas": [], "postavel": True}
    cli = ClienteFalso(ficha)
    r = analisar.analisar_pendentes(banco, usar_ia=True, cli=cli)
    assert r["ok"] == 8 and not r["erros"]
    kw = cli.chamadas[0]
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert any(b["type"] == "image" for b in kw["messages"][0]["content"])

    ids = [it["id"] for it in sugerir.disponiveis(banco)]
    proposta = {"carrosseis": [
        {"titulo": "Red", "conceito": "c", "motivo": "m", "formato": "carrossel",
         "slides": [{"id": i, "nota": ""} for i in ids[:4]] + [{"id": 99999, "nota": ""}],
         "legenda": "Gancho\n\nSalva ✦", "hashtags": ["#modacomia", "fashionai"]},
        {"titulo": "Repete ids", "conceito": "c", "motivo": "m", "formato": "carrossel",
         "slides": [{"id": i, "nota": ""} for i in ids[:3]], "legenda": "x", "hashtags": []},
    ]}
    r = sugerir.sugerir(banco, carregar_perfil(ps), usar_ia=True, cli=ClienteFalso(proposta))
    assert len(r["ids"]) == 1  # o 2º reaproveitava ids e foi descartado; id inexistente filtrado
    slides = banco.slides(r["ids"][0])
    assert [s["id"] for s in slides] == ids[:4]

    z = exportar.exportar(banco, ps, r["ids"][0], "4:5")
    with zipfile.ZipFile(z) as zf:
        nomes = sorted(Path(n).name for n in zf.namelist())
    assert nomes == ["01.jpg", "02.jpg", "03.jpg", "04.jpg", "legenda.txt", "roteiro.txt"]
    pasta = z.with_suffix("")
    assert Image.open(pasta / "01.jpg").size == (1080, 1350)
    assert "#fashionai" in (pasta / "legenda.txt").read_text()

    banco.mudar_status_carrossel(r["ids"][0], "postado")
    assert all(banco.item(i)["status"] == "postado" for i in ids[:4])


def test_sem_ia_sugere_algo(acervo):
    ps, banco = acervo
    importar.importar_pasta(banco, ps)
    analisar.analisar_pendentes(banco, usar_ia=False)
    r = sugerir.sugerir(banco, carregar_perfil(ps), usar_ia=False)
    assert r["modo"] == "heuristica" and r["ids"]


def test_nomes():
    assert origens.origem_por_nome("IMG_2034.JPG") is None
    assert origens.origem_por_nome("ChatGPT Image Jun 3, 2025, 10_15_22 AM.png") == "chatgpt"
    assert origens.data_por_nome("ChatGPT Image Jun 3, 2025, 10_15_22 PM.png") == "2025-06-03T22:15:22"
    assert origens.prompt_por_nome_midjourney(f"fran_red_gown_{UUID}0.png") == "red gown"
