"""Linha de comando:

    python -m acervo importar [--pasta ~/Downloads] [--copiar] [--so-ia]
    python -m acervo vigiar   [--pasta ~/Downloads] [--intervalo 30] [--so-ia]
    python -m acervo analisar [--sem-ia] [--limite 50]
    python -m acervo sugerir  [--quantidade 6] [--sem-ia]
    python -m acervo exportar <id> [--formato 4:5|1:1|9:16] [--encaixar]
    python -m acervo status
    python -m acervo tudo     (importar + analisar + sugerir)

Use --dados <pasta> (ou ACERVO_DIR) para escolher onde o acervo fica.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import analisar, exportar, importar, sugerir
from .config import carregar_perfil, pastas
from .db import Banco, json_ou


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="acervo", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dados", help="pasta do acervo (padrão: ./dados_acervo ou $ACERVO_DIR)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("importar")
    p.add_argument("--pasta", type=Path)
    p.add_argument("--copiar", action="store_true", help="não mover os originais da pasta")
    p.add_argument("--so-ia", action="store_true", help="ignorar arquivos de origem desconhecida")

    p = sub.add_parser("vigiar")
    p.add_argument("--pasta", type=Path)
    p.add_argument("--intervalo", type=int, default=30)
    p.add_argument("--so-ia", action="store_true")
    p.add_argument("--copiar", action="store_true")

    p = sub.add_parser("analisar")
    p.add_argument("--sem-ia", action="store_true")
    p.add_argument("--limite", type=int)

    p = sub.add_parser("sugerir")
    p.add_argument("--quantidade", type=int, default=6)
    p.add_argument("--sem-ia", action="store_true")

    p = sub.add_parser("exportar")
    p.add_argument("id", type=int)
    p.add_argument("--formato", default="4:5", choices=list(exportar.FORMATOS))
    p.add_argument("--encaixar", action="store_true", help="não cortar: fundo desfocado")

    sub.add_parser("status")

    p = sub.add_parser("tudo")
    p.add_argument("--pasta", type=Path)
    p.add_argument("--sem-ia", action="store_true")
    p.add_argument("--quantidade", type=int, default=6)

    a = ap.parse_args(argv)
    ps = pastas(a.dados)
    banco = Banco(ps.banco)
    perfil = carregar_perfil(ps)
    sem_ia = getattr(a, "sem_ia", False)
    usar_ia = False if sem_ia else None

    if a.cmd in ("importar", "tudo"):
        rel = importar.importar_pasta(banco, ps, getattr(a, "pasta", None),
                                      mover=not getattr(a, "copiar", False), so_ia=getattr(a, "so_ia", False),
                                      progresso=lambda n: print("  ·", n))
        print("Importação:", rel)
        for e in rel.erros:
            print("  erro:", e, file=sys.stderr)
    if a.cmd == "vigiar":
        try:
            importar.vigiar(banco, ps, a.pasta, a.intervalo, a.so_ia, mover=not a.copiar)
        except KeyboardInterrupt:
            print("\nParado.")
    if a.cmd in ("analisar", "tudo"):
        r = analisar.analisar_pendentes(banco, usar_ia=usar_ia, limite=getattr(a, "limite", None),
                                        progresso=lambda i, t, n: print(f"  [{i}/{t}] {n}"))
        print(f"Análise ({r['modo']}): {r['ok']} ok, {len(r['erros'])} erros")
        for e in r["erros"]:
            print("  erro:", e, file=sys.stderr)
    if a.cmd in ("sugerir", "tudo"):
        r = sugerir.sugerir(banco, perfil, a.quantidade, usar_ia=usar_ia)
        print(f"Sugestões ({r['modo']}): {len(r['ids'])} carrosséis novos")
        for cid in r["ids"]:
            c = banco.carrossel(cid)
            print(f"  #{cid} {c['titulo']} — {len(banco.slides(cid))} slides")
    if a.cmd == "exportar":
        z = exportar.exportar(banco, ps, a.id, a.formato, "encaixar" if a.encaixar else "cortar")
        print("Exportado:", z)
    if a.cmd == "status":
        s = banco.contagem()
        print(f"Acervo em {ps.raiz}")
        print(f"  {s['total']} itens ({s['imagens']} imagens, {s['videos']} vídeos) · "
              f"{s['sem_analise']} sem análise · {s['duplicados']} duplicados · {s['postados']} postados")
        print("  por origem:", ", ".join(f"{k}: {v}" for k, v in s["por_origem"].items()) or "-")
        print("  carrosséis:", ", ".join(f"{k}: {v}" for k, v in s["carrosseis"].items()) or "-")
        for c in banco.carrosseis(["sugerido", "aprovado"]):
            print(f"  #{c['id']} [{c['status']}] {c['titulo']} · {len(banco.slides(c['id']))} slides · "
                  f"{' '.join(json_ou(c['hashtags'], [])[:3])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
