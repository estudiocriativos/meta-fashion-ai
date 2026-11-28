"""Banco SQLite do Acervo."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

ESQUEMA = """
CREATE TABLE IF NOT EXISTS itens (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256        TEXT UNIQUE NOT NULL,
    phash         TEXT,
    origem        TEXT NOT NULL,              -- midjourney | chatgpt | gemini | desconhecida
    tipo          TEXT NOT NULL,              -- imagem | video
    caminho       TEXT NOT NULL,              -- arquivo na biblioteca
    miniatura     TEXT,
    frames        TEXT,                       -- json: lista de frames (vídeos)
    nome_original TEXT,
    largura       INTEGER,
    altura        INTEGER,
    duracao       REAL,
    criado_em     TEXT,                       -- data da geração (melhor estimativa)
    importado_em  TEXT NOT NULL,
    prompt        TEXT,
    cores         TEXT,                       -- json: hex dominantes
    analise       TEXT,                       -- json devolvido pela IA
    descricao     TEXT,
    categoria     TEXT,
    tags          TEXT,                       -- json
    qualidade     INTEGER,
    postavel      INTEGER DEFAULT 1,
    status        TEXT NOT NULL DEFAULT 'novo', -- novo | analisado | duplicado | descartado | postado
    duplicado_de  INTEGER REFERENCES itens(id)
);
CREATE INDEX IF NOT EXISTS idx_itens_status ON itens(status);

CREATE TABLE IF NOT EXISTS carrosseis (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo      TEXT NOT NULL,
    conceito    TEXT,
    motivo      TEXT,
    legenda     TEXT,
    hashtags    TEXT,                          -- json
    capa_id     INTEGER REFERENCES itens(id),
    formato     TEXT DEFAULT 'carrossel',      -- carrossel | reels
    status      TEXT NOT NULL DEFAULT 'sugerido', -- sugerido | aprovado | postado | descartado
    gerado_por  TEXT,                          -- ia | heuristica
    criado_em   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS carrossel_itens (
    carrossel_id INTEGER NOT NULL REFERENCES carrosseis(id) ON DELETE CASCADE,
    item_id      INTEGER NOT NULL REFERENCES itens(id),
    posicao      INTEGER NOT NULL,
    nota         TEXT,
    PRIMARY KEY (carrossel_id, item_id)
);
"""


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Banco:
    def __init__(self, caminho: Path):
        self.caminho = Path(caminho)
        self.con = sqlite3.connect(self.caminho, check_same_thread=False, timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.execute("PRAGMA journal_mode = WAL")  # app e vigia usam o banco ao mesmo tempo
        self.con.executescript(ESQUEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.con
            self.con.commit()
        except Exception:
            self.con.rollback()
            raise

    # ── itens ────────────────────────────────────────────────────────────────
    def item_por_sha(self, sha: str) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM itens WHERE sha256 = ?", (sha,)).fetchone()

    def item(self, item_id: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM itens WHERE id = ?", (item_id,)).fetchone()

    def inserir_item(self, dados: dict) -> int:
        dados = {**dados, "importado_em": dados.get("importado_em") or agora()}
        for k in ("frames", "cores", "tags"):
            if isinstance(dados.get(k), (list, dict)):
                dados[k] = json.dumps(dados[k], ensure_ascii=False)
        cols = ", ".join(dados)
        marc = ", ".join("?" for _ in dados)
        with self.tx() as c:
            cur = c.execute(f"INSERT INTO itens ({cols}) VALUES ({marc})", tuple(dados.values()))
            return int(cur.lastrowid)

    def atualizar_item(self, item_id: int, **campos) -> None:
        for k in ("frames", "cores", "tags", "analise"):
            if isinstance(campos.get(k), (list, dict)):
                campos[k] = json.dumps(campos[k], ensure_ascii=False)
        sets = ", ".join(f"{k} = ?" for k in campos)
        with self.tx() as c:
            c.execute(f"UPDATE itens SET {sets} WHERE id = ?", (*campos.values(), item_id))

    def itens(self, status: list[str] | None = None, origem: str | None = None,
              tipo: str | None = None, limite: int | None = None) -> list[sqlite3.Row]:
        sql, args = "SELECT * FROM itens WHERE 1=1", []
        if status:
            sql += f" AND status IN ({','.join('?' for _ in status)})"
            args += status
        if origem:
            sql += " AND origem = ?"
            args.append(origem)
        if tipo:
            sql += " AND tipo = ?"
            args.append(tipo)
        sql += " ORDER BY COALESCE(criado_em, importado_em) DESC, id DESC"
        if limite:
            sql += f" LIMIT {int(limite)}"
        return self.con.execute(sql, args).fetchall()

    def phashes(self) -> list[tuple[int, str]]:
        return [(r["id"], r["phash"]) for r in self.con.execute(
            "SELECT id, phash FROM itens WHERE phash IS NOT NULL AND status != 'duplicado'")]

    def ids_em_carrosseis_ativos(self) -> set[int]:
        rows = self.con.execute(
            """SELECT ci.item_id FROM carrossel_itens ci JOIN carrosseis c ON c.id = ci.carrossel_id
               WHERE c.status IN ('sugerido', 'aprovado', 'postado')""")
        return {r[0] for r in rows}

    def contagem(self) -> dict:
        def n(sql, *a):
            return self.con.execute(sql, a).fetchone()[0]
        return {
            "total": n("SELECT COUNT(*) FROM itens WHERE status != 'duplicado'"),
            "imagens": n("SELECT COUNT(*) FROM itens WHERE tipo='imagem' AND status != 'duplicado'"),
            "videos": n("SELECT COUNT(*) FROM itens WHERE tipo='video' AND status != 'duplicado'"),
            "sem_analise": n("SELECT COUNT(*) FROM itens WHERE status='novo'"),
            "duplicados": n("SELECT COUNT(*) FROM itens WHERE status='duplicado'"),
            "postados": n("SELECT COUNT(*) FROM itens WHERE status='postado'"),
            "por_origem": {r[0]: r[1] for r in self.con.execute(
                "SELECT origem, COUNT(*) FROM itens WHERE status != 'duplicado' GROUP BY origem")},
            "carrosseis": {r[0]: r[1] for r in self.con.execute(
                "SELECT status, COUNT(*) FROM carrosseis GROUP BY status")},
        }

    def ultima_importacao_por_origem(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.con.execute(
            "SELECT origem, MAX(importado_em) FROM itens GROUP BY origem")}

    # ── carrosséis ───────────────────────────────────────────────────────────
    def inserir_carrossel(self, c: dict, slides: list[dict]) -> int:
        with self.tx() as con:
            cur = con.execute(
                """INSERT INTO carrosseis (titulo, conceito, motivo, legenda, hashtags, capa_id,
                                           formato, status, gerado_por, criado_em)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'sugerido', ?, ?)""",
                (c["titulo"], c.get("conceito"), c.get("motivo"), c.get("legenda"),
                 json.dumps(c.get("hashtags", []), ensure_ascii=False), c.get("capa_id"),
                 c.get("formato", "carrossel"), c.get("gerado_por", "ia"), agora()))
            cid = int(cur.lastrowid)
            con.executemany(
                "INSERT INTO carrossel_itens (carrossel_id, item_id, posicao, nota) VALUES (?, ?, ?, ?)",
                [(cid, s["id"], i, s.get("nota")) for i, s in enumerate(slides, start=1)])
            return cid

    def carrosseis(self, status: list[str] | None = None) -> list[sqlite3.Row]:
        sql, args = "SELECT * FROM carrosseis", []
        if status:
            sql += f" WHERE status IN ({','.join('?' for _ in status)})"
            args = status
        return self.con.execute(sql + " ORDER BY id DESC", args).fetchall()

    def carrossel(self, cid: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM carrosseis WHERE id = ?", (cid,)).fetchone()

    def slides(self, cid: int) -> list[sqlite3.Row]:
        return self.con.execute(
            """SELECT i.*, ci.posicao, ci.nota FROM carrossel_itens ci JOIN itens i ON i.id = ci.item_id
               WHERE ci.carrossel_id = ? ORDER BY ci.posicao""", (cid,)).fetchall()

    def mudar_status_carrossel(self, cid: int, status: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE carrosseis SET status = ? WHERE id = ?", (status, cid))
            if status == "postado":
                c.execute("""UPDATE itens SET status = 'postado'
                             WHERE id IN (SELECT item_id FROM carrossel_itens WHERE carrossel_id = ?)""", (cid,))

    def atualizar_carrossel(self, cid: int, **campos) -> None:
        if isinstance(campos.get("hashtags"), list):
            campos["hashtags"] = json.dumps(campos["hashtags"], ensure_ascii=False)
        sets = ", ".join(f"{k} = ?" for k in campos)
        with self.tx() as c:
            c.execute(f"UPDATE carrosseis SET {sets} WHERE id = ?", (*campos.values(), cid))

    def reordenar_slides(self, cid: int, ids_em_ordem: list[int]) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM carrossel_itens WHERE carrossel_id = ? AND item_id NOT IN (%s)"
                      % ",".join("?" for _ in ids_em_ordem) if ids_em_ordem else
                      "DELETE FROM carrossel_itens WHERE carrossel_id = ?",
                      (cid, *ids_em_ordem))
            for pos, iid in enumerate(ids_em_ordem, start=1):
                c.execute("UPDATE carrossel_itens SET posicao = ? WHERE carrossel_id = ? AND item_id = ?",
                          (pos, cid, iid))


def json_ou(valor, padrao):
    if not valor:
        return padrao
    try:
        return json.loads(valor)
    except (TypeError, json.JSONDecodeError):
        return padrao
