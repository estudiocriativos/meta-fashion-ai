"""Página "Acervo" do app Streamlit."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from . import analisar, exportar, ia, importar, sugerir
from .config import EXT_IMAGEM, EXT_VIDEO, carregar_perfil, pastas, salvar_perfil
from .db import Banco, json_ou

ROTULO_ORIGEM = {"midjourney": "Midjourney", "chatgpt": "ChatGPT", "gemini": "Gemini", "desconhecida": "Outra"}
ROTULO_STATUS = {"sugerido": "Sugerido", "aprovado": "Aprovado", "postado": "Postado", "descartado": "Descartado"}
POR_PAGINA = 40


@st.cache_resource
def _banco(raiz: str) -> Banco:
    return Banco(pastas(raiz).banco)


def _ctx():
    ps = pastas()
    return ps, _banco(str(ps.raiz))


def _cartao_metrica(rotulo: str, valor) -> str:
    return f"""<div style="background:#F3F2EF;border:1px solid #EBEBEB;border-radius:12px;padding:1rem 1.2rem;">
        <div style="font-family:'Cormorant Garamond',serif;font-size:2rem;color:#1A1A1A;line-height:1;">{valor}</div>
        <div style="font-size:0.62rem;color:#8A8A8A;letter-spacing:0.14em;text-transform:uppercase;margin-top:.4rem;">{rotulo}</div>
    </div>"""


def _miniatura(it, legenda: str | None = None):
    img = it["miniatura"] or (it["caminho"] if it["tipo"] == "imagem" else None)
    if img and Path(img).exists():
        st.image(img, width="stretch")
    else:
        st.markdown("<div style='height:120px;background:#EBEBEB;border-radius:8px'></div>", unsafe_allow_html=True)
    if legenda:
        st.caption(legenda)


def _processar(ps, banco, analisar_depois: bool):
    with st.status("Importando…", expanded=True) as s:
        rel = importar.importar_pasta(banco, ps, progresso=lambda n: s.write(f"· {n}"))
        s.write(f"**{rel}**")
        for e in rel.erros:
            s.write(f"⚠ {e}")
        if analisar_depois and banco.contagem()["sem_analise"]:
            s.update(label="Analisando imagens…")
            barra = st.progress(0.0)
            r = analisar.analisar_pendentes(
                banco, progresso=lambda i, t, n: barra.progress(i / max(t, 1), text=f"{i}/{t} · {n}"))
            s.write(f"Análise ({'IA' if r['modo'] == 'ia' else 'sem IA'}): {r['ok']} prontas")
            for e in r["erros"][:10]:
                s.write(f"⚠ {e}")
        s.update(label="Pronto", state="complete")


# ── abas ─────────────────────────────────────────────────────────────────────
def _aba_importar(ps, banco):
    c = banco.contagem()
    cols = st.columns(5)
    for col, (rot, val) in zip(cols, [("no acervo", c["total"]), ("imagens", c["imagens"]), ("vídeos", c["videos"]),
                                      ("sem análise", c["sem_analise"]), ("já postados", c["postados"])]):
        col.markdown(_cartao_metrica(rot, val), unsafe_allow_html=True)
    st.markdown("<div style='height:1.5rem'></div>", unsafe_allow_html=True)

    esq, dir_ = st.columns([3, 2], gap="large")
    with esq:
        st.markdown("#### Enviar arquivos")
        origem = st.radio("De onde vieram?", ["Detectar sozinho", "Midjourney", "ChatGPT", "Gemini"],
                          horizontal=True)
        arquivos = st.file_uploader(
            "Imagens, vídeos ou .zip (export do ChatGPT, download em lote do Midjourney, Google Takeout)",
            type=[e.strip(".") for e in EXT_IMAGEM | EXT_VIDEO | {".zip"}], accept_multiple_files=True)
        auto = st.checkbox("Analisar automaticamente depois de importar", value=True)
        # importa assim que os arquivos terminam de subir (uma vez por seleção)
        if arquivos and st.session_state.get("_ultimo_envio") != [f.file_id for f in arquivos]:
            st.session_state["_ultimo_envio"] = [f.file_id for f in arquivos]
            sub = {"Midjourney": "midjourney", "ChatGPT": "chatgpt", "Gemini": "gemini"}.get(origem, "")
            destino = ps.entrada / sub if sub else ps.entrada
            destino.mkdir(parents=True, exist_ok=True)
            for f in arquivos:
                (destino / Path(f.name).name).write_bytes(f.getbuffer())
            _processar(ps, banco, auto)

        st.markdown("#### Ou importar a pasta de entrada")
        st.code(str(ps.entrada), language=None)
        st.caption("Tudo que cair nessa pasta (ou nas subpastas midjourney/, chatgpt/, gemini/) é importado. "
                   "Dá para apontar a pasta para o Google Drive/Dropbox do celular.")
        if st.button("Importar pasta agora"):
            _processar(ps, banco, auto)
        if c["sem_analise"] and st.button(f"Analisar {c['sem_analise']} pendentes"):
            _processar(ps, banco, True)

    with dir_:
        st.markdown("#### Como tirar os arquivos de cada IA")
        with st.expander("Midjourney", expanded=True):
            st.markdown("No site, abra **Organize/Archive**, selecione várias imagens (Shift+clique ou arrastar) "
                        "e clique em **Download**. Jogue o .zip aqui. O nome do arquivo já traz o prompt.")
        with st.expander("ChatGPT (imagens e Sora)"):
            st.markdown("**Configurações → Controles de dados → Exportar dados.** Chega um e-mail com um .zip; "
                        "envie o zip inteiro: o sistema lê o `conversations.json` e recupera o prompt de cada "
                        "imagem. Para poucas imagens, baixe pela **Biblioteca** do ChatGPT.")
        with st.expander("Gemini (imagens e vídeos Veo)"):
            st.markdown("Baixe pelo botão de download de cada imagem/vídeo, ou em lote pelo **Google Takeout** "
                        "(takeout.google.com). Os arquivos `Gemini_Generated_Image_…` são reconhecidos sozinhos.")
        with st.expander("Automático no computador"):
            st.markdown("Deixe rodando no computador da Fran e tudo que ela baixar de IA entra sozinho:")
            st.code("python -m acervo vigiar --pasta ~/Downloads --so-ia", language="bash")


def _aba_acervo(ps, banco):
    f1, f2, f3, f4, f5 = st.columns(5)
    origem = f1.selectbox("Origem", ["todas", *ROTULO_ORIGEM], format_func=lambda o: ROTULO_ORIGEM.get(o, "Todas"))
    tipo = f2.selectbox("Tipo", ["todos", "imagem", "video"], format_func=str.capitalize)
    status = f3.selectbox("Situação", ["disponíveis", "postados", "descartados", "duplicados", "todos"])
    qmin = f4.slider("Qualidade mínima", 0, 10, 0)
    busca = f5.text_input("Buscar (tag, prompt, descrição)")
    mapa_status = {"disponíveis": ["novo", "analisado"], "postados": ["postado"], "descartados": ["descartado"],
                   "duplicados": ["duplicado"], "todos": None}
    itens = banco.itens(status=mapa_status[status], origem=None if origem == "todas" else origem,
                        tipo=None if tipo == "todos" else tipo)
    if qmin:
        itens = [i for i in itens if (i["qualidade"] or 0) >= qmin]
    if busca:
        b = busca.lower()
        itens = [i for i in itens if b in " ".join(str(i[k] or "") for k in ("tags", "prompt", "descricao",
                                                                             "categoria", "nome_original")).lower()]
    st.caption(f"{len(itens)} itens")
    paginas = max(1, -(-len(itens) // POR_PAGINA))
    pagina = st.number_input("Página", 1, paginas, 1) if paginas > 1 else 1
    trecho = itens[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]
    cols = st.columns(5, gap="small")
    for n, it in enumerate(trecho):
        with cols[n % 5]:
            nota = f"★ {it['qualidade']}" if it["qualidade"] else "sem análise"
            icone = "▶ " if it["tipo"] == "video" else ""
            _miniatura(it, f"{icone}{ROTULO_ORIGEM.get(it['origem'], it['origem'])} · {nota}")
            with st.popover("detalhes", width="stretch"):
                if it["tipo"] == "video":
                    st.video(it["caminho"])
                st.write(it["descricao"] or "—")
                a = json_ou(it["analise"], {})
                if a.get("problemas"):
                    st.warning("Problemas: " + ", ".join(a["problemas"]))
                st.caption(" ".join(f"#{t}" for t in json_ou(it["tags"], [])))
                if it["prompt"]:
                    st.code(it["prompt"], language=None)
                st.caption(f"{it['nome_original']} · {it['largura']}×{it['altura']} · {(it['criado_em'] or '')[:10]}")
                if it["status"] in ("novo", "analisado") and st.button("Descartar", key=f"desc{it['id']}"):
                    banco.atualizar_item(it["id"], status="descartado")
                    st.rerun()
                if it["status"] == "descartado" and st.button("Restaurar", key=f"rest{it['id']}"):
                    banco.atualizar_item(it["id"], status="analisado" if it["analise"] else "novo")
                    st.rerun()


def _aba_carrosseis(ps, banco, perfil):
    livres = len(sugerir.disponiveis(banco))
    a, b, c = st.columns([2, 1, 1])
    a.markdown(f"**{livres}** imagens/vídeos analisados ainda sem carrossel.")
    qtd = b.number_input("Quantos sugerir", 1, 20, 6)
    if c.button("✦ Gerar sugestões", disabled=livres < 1, width="stretch"):
        with st.spinner("Montando carrosséis…" + (" (a IA está olhando o acervo inteiro)" if ia.disponivel() else "")):
            try:
                r = sugerir.sugerir(banco, perfil, int(qtd))
                st.success(f"{len(r['ids'])} carrosséis novos ({'IA' if r['modo'] == 'ia' else 'sem IA'}).")
            except ia.ErroIA as e:
                st.error(str(e))

    filtro = st.radio("Mostrar", ["sugerido", "aprovado", "postado", "descartado"], horizontal=True,
                      format_func=ROTULO_STATUS.get)
    lista = banco.carrosseis([filtro])
    if not lista:
        st.info("Nada aqui ainda.")
    for car in lista:
        slides = banco.slides(car["id"])
        with st.container(border=True):
            topo, leg = st.columns([3, 2], gap="large")
            topo.markdown(f"<div style=\"font-family:'Cormorant Garamond',serif;font-size:1.6rem;color:#1A1A1A\">"
                          f"{car['titulo']}</div><div style='font-size:.7rem;color:#B8972A;letter-spacing:.12em;"
                          f"text-transform:uppercase'>{car['formato']} · {len(slides)} slides · "
                          f"{'IA' if car['gerado_por'] == 'ia' else 'automático'}</div>", unsafe_allow_html=True)
            if car["conceito"]:
                topo.write(car["conceito"])
            if car["motivo"]:
                topo.caption(car["motivo"])
            leg.code(exportar.texto_legenda(car), language=None, wrap_lines=True)

            cols = st.columns(max(len(slides), 6))
            for col, s in zip(cols, slides):
                with col:
                    _miniatura(s, f"{s['posicao']}" + (" · capa" if s["posicao"] == 1 else ""))
                    if s["nota"]:
                        st.caption(f"“{s['nota']}”")

            with st.expander("Editar legenda e ordem"):
                legenda = st.text_area("Legenda", car["legenda"] or "", height=160, key=f"leg{car['id']}")
                tags = st.text_input("Hashtags", " ".join(json_ou(car["hashtags"], [])), key=f"tag{car['id']}")
                ordem = st.multiselect("Ordem dos slides (desmarque para tirar; marque de novo para mandar pro fim)",
                                       [s["id"] for s in slides], default=[s["id"] for s in slides],
                                       format_func=lambda i: f"#{i}", key=f"ord{car['id']}")
                if st.button("Salvar", key=f"salv{car['id']}"):
                    banco.atualizar_carrossel(car["id"], legenda=legenda, hashtags=tags.split(),
                                              capa_id=ordem[0] if ordem else None)
                    banco.reordenar_slides(car["id"], ordem)
                    st.rerun()

            b1, b2, b3, b4, b5, b6 = st.columns([1, 1, 1, 1, 1.4, 1.4], vertical_alignment="bottom")
            if car["status"] == "sugerido" and b1.button("Aprovar", key=f"ap{car['id']}", width="stretch"):
                banco.mudar_status_carrossel(car["id"], "aprovado")
                st.rerun()
            if car["status"] in ("sugerido", "aprovado") and b2.button("Postei", key=f"po{car['id']}",
                                                                       width="stretch"):
                banco.mudar_status_carrossel(car["id"], "postado")
                st.rerun()
            if car["status"] != "descartado" and b3.button("Descartar", key=f"de{car['id']}", width="stretch"):
                banco.mudar_status_carrossel(car["id"], "descartado")
                st.rerun()
            if car["status"] == "descartado" and b3.button("Recuperar", key=f"re{car['id']}", width="stretch"):
                banco.mudar_status_carrossel(car["id"], "sugerido")
                st.rerun()
            fmt = b4.selectbox("Formato", list(exportar.FORMATOS), key=f"fm{car['id']}",
                               index=list(exportar.FORMATOS).index(perfil.get("formato", "4:5")))
            modo = b5.selectbox("Enquadrar", ["cortar", "encaixar"], key=f"mo{car['id']}",
                                help="cortar: preenche o quadro · encaixar: imagem inteira com fundo desfocado")
            zp = st.session_state.get(f"zip{car['id']}")
            if zp and Path(zp).exists() and st.session_state.get(f"zipcfg{car['id']}") == (fmt, modo):
                b6.download_button("⬇ Baixar .zip", Path(zp).read_bytes(), file_name=Path(zp).name,
                                   key=f"dl{car['id']}", width="stretch")
            elif b6.button("Preparar download", key=f"ex{car['id']}", width="stretch"):
                z = exportar.exportar(banco, ps, car["id"], fmt, modo)
                st.session_state[f"zip{car['id']}"] = str(z)
                st.session_state[f"zipcfg{car['id']}"] = (fmt, modo)
                st.rerun()


def _aba_perfil(ps, perfil):
    st.caption("Usado pela IA para escrever legendas no jeito da Fran.")
    with st.form("perfil"):
        novo = dict(perfil)
        a, b = st.columns(2)
        novo["nome"] = a.text_input("Nome", perfil["nome"])
        novo["arroba"] = b.text_input("@ do Instagram", perfil["arroba"])
        novo["nicho"] = st.text_input("Nicho", perfil["nicho"])
        novo["publico"] = st.text_input("Público", perfil["publico"])
        novo["tom_de_voz"] = st.text_area("Tom de voz", perfil["tom_de_voz"])
        novo["cta_padrao"] = st.text_input("Chamada padrão (CTA)", perfil["cta_padrao"])
        novo["hashtags_fixas"] = st.text_input("Hashtags fixas", " ".join(perfil["hashtags_fixas"])).split()
        novo["formato"] = st.selectbox("Formato padrão", list(exportar.FORMATOS),
                                       index=list(exportar.FORMATOS).index(perfil.get("formato", "4:5")))
        if st.form_submit_button("Salvar perfil"):
            salvar_perfil(ps, novo)
            st.success("Perfil salvo.")


def render():
    ps, banco = _ctx()
    perfil = carregar_perfil(ps)
    st.markdown("""
    <div class="section-title">Acervo & Carrosséis</div>
    <div class="gold-rule"></div>
    <div class="section-sub">Tudo o que você gera no Midjourney, ChatGPT e Gemini, organizado e pronto para postar</div>
    """, unsafe_allow_html=True)
    if not ia.disponivel():
        st.warning("Modo sem IA: defina a variável ANTHROPIC_API_KEY para ter descrição, nota de qualidade, "
                   "detecção de defeitos e legendas escritas pela IA. Sem ela, o agrupamento é por cor e data.")
    t1, t2, t3, t4 = st.tabs(["Importar", "Acervo", "Carrosséis", "Perfil"])
    with t1:
        _aba_importar(ps, banco)
    with t2:
        _aba_acervo(ps, banco)
    with t3:
        _aba_carrosseis(ps, banco, perfil)
    with t4:
        _aba_perfil(ps, perfil)
