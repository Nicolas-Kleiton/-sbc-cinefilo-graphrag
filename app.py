"""Interface do Cinéfilo (Streamlit).

    streamlit run app.py
"""
import json
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import assistente  # noqa: E402
import ferramentas  # noqa: E402
import grafo  # noqa: E402
import visualizacao  # noqa: E402

RESULTADOS_AVALIACAO = Path(__file__).resolve().parent / "avaliacao" / "resultados.json"

EXEMPLOS = [
    "Gostei de Interestelar e de A Origem, mas quero algo com menos de 2 horas. O que vejo?",
    "Quais atores trabalharam com Christopher Nolan e com Denis Villeneuve?",
    "Quem influenciou Bong Joon-ho, e quais filmes desses diretores estão na base?",
    "Quem atuou em O Auto da Compadecida?",
    "Quais filmes brasileiros da base ganharam prêmios internacionais?",
    "Como Stanley Kubrick se conecta a Jordan Peele?",
]

st.set_page_config(page_title="Cinéfilo · GraphRAG", page_icon="🎬", layout="wide")


def mostrar_html(html, altura):
    """Mostra o grafo interativo. Usa st.iframe (Streamlit novo) ou components.html (antigo).

    O HTML é gerado pelo nosso código a partir dos dados do grafo (com os textos escapados
    em visualizacao.py), nunca a partir do texto escrito pelo LLM.
    """
    if hasattr(st, "iframe"):
        st.iframe(html, height=altura)
    else:
        import streamlit.components.v1 as components
        components.html(html, height=altura)


@st.cache_data(ttl=60)
def estado_do_grafo():
    try:
        grafo.driver().verify_connectivity()
        linhas = grafo.executar("MATCH (n) UNWIND labels(n) AS r RETURN r, count(*) AS n")
        rels = grafo.executar("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        return {l["r"]: l["n"] for l in linhas}, rels, None
    except Exception as erro:  # noqa: BLE001
        return {}, 0, str(erro)


# --------------------------------------------------------------------------- barra lateral
with st.sidebar:
    st.title("🎬 Cinéfilo")
    st.caption("Recomendação de filmes explicável com GraphRAG")
    nos, rels, erro = estado_do_grafo()
    if erro:
        st.error("Sem conexão com o grafo. Rode `docker compose up -d` e `python src/carregar.py`.")
    else:
        st.success("Grafo conectado")
        c1, c2 = st.columns(2)
        c1.metric("Filmes", nos.get("Filme", 0))
        c2.metric("Pessoas", nos.get("Pessoa", 0))
        c1.metric("Gêneros", nos.get("Genero", 0))
        c2.metric("Relações", rels)
    st.caption(f"Modelo: `{assistente.MODELO}`")
    comparar = st.toggle("Comparar com o LLM sem grafo", value=False,
                         help="Faz a mesma pergunta ao mesmo modelo, mas sem acesso ao grafo.")
    st.divider()
    st.markdown("**Perguntas de exemplo**")
    for exemplo in EXEMPLOS:
        if st.button(exemplo, width="stretch"):
            st.session_state.pergunta_pendente = exemplo
    if st.button("Limpar conversa", type="secondary"):
        st.session_state.conversa = []

aba_chat, aba_explorar, aba_avaliacao = st.tabs(["💬 Perguntar", "🔎 Explorar o grafo", "📊 Avaliação"])


def mostrar_raciocinio(saida):
    if saida.get("evidencias"):
        st.markdown("**Trecho do grafo que sustenta a resposta**")
        st.markdown(visualizacao.legenda_html(), unsafe_allow_html=True)
        mostrar_html(visualizacao.html_do_grafo(saida["evidencias"]), altura=500)
        with st.expander(f"Fatos usados ({len(saida['evidencias'])})"):
            for e in saida["evidencias"][:80]:
                st.markdown(f"- {visualizacao.texto_da_evidencia(e)}")
    with st.expander(f"Como cheguei à resposta ({len(saida.get('passos', []))} consultas ao grafo, "
                     f"{saida.get('segundos', '?')} s)"):
        for i, passo in enumerate(saida.get("passos", []), 1):
            st.markdown(f"**{i}. `{passo['ferramenta']}`**")
            if passo["ferramenta"] == "consultar_cypher":
                st.code(passo["resultado"].get("consulta_executada") or passo["argumentos"].get("cypher", ""),
                        language="cypher")
            else:
                st.json(passo["argumentos"], expanded=False)
            st.json(passo["resultado"], expanded=False)


# --------------------------------------------------------------------------- aba: perguntar
with aba_chat:
    st.session_state.setdefault("conversa", [])
    for item in st.session_state.conversa:
        with st.chat_message("user"):
            st.markdown(item["pergunta"])
        with st.chat_message("assistant"):
            if item.get("sem_grafo"):
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown("##### Cinéfilo (com o grafo)")
                    st.markdown(item["saida"]["resposta"])
                with c2:
                    st.markdown("##### LLM sozinho (sem o grafo)")
                    st.markdown(item["sem_grafo"]["resposta"])
            else:
                st.markdown(item["saida"]["resposta"])
            mostrar_raciocinio(item["saida"])

    pergunta = st.chat_input("Pergunte sobre filmes, diretores, atores ou peça uma recomendação...")
    pergunta = pergunta or st.session_state.pop("pergunta_pendente", None)
    if pergunta:
        with st.chat_message("user"):
            st.markdown(pergunta)
        with st.chat_message("assistant"):
            historico = [(i["pergunta"], i["saida"]["resposta"]) for i in st.session_state.conversa]
            try:
                with st.spinner("Consultando o grafo..."):
                    saida = assistente.perguntar(pergunta, historico)
                sem_grafo = None
                if comparar:
                    with st.spinner("Perguntando ao LLM sem o grafo..."):
                        sem_grafo = assistente.perguntar_sem_grafo(pergunta)
            except Exception as erro:  # noqa: BLE001
                st.error(f"Erro: {erro}")
                st.stop()
            st.session_state.conversa.append({"pergunta": pergunta, "saida": saida, "sem_grafo": sem_grafo})
            st.rerun()

# --------------------------------------------------------------------------- aba: explorar
with aba_explorar:
    st.markdown("Veja a vizinhança de um filme ou pessoa no grafo, sem passar pelo LLM.")
    termo = st.text_input("Filme ou pessoa", value="Interestelar")
    if termo and erro:
        st.warning("Conecte o grafo para explorar.")
    elif termo:
        achados = [a for a in ferramentas.buscar(termo)["dados"]["encontrados"]
                   if a["tipo"] in ("Filme", "Pessoa")]
        if not achados:
            st.warning("Nada encontrado na base.")
        else:
            opcoes = {f"{a['nome']} ({a.get('ano', a['tipo'])})": a for a in achados}
            escolha = opcoes[st.selectbox("Resultado", list(opcoes))]
            if escolha["tipo"] == "Filme":
                resultado = ferramentas.detalhes_filme(escolha["id"])
            else:
                resultado = ferramentas.filmografia(escolha["id"])
            c1, c2 = st.columns([3, 2])
            with c1:
                st.markdown(visualizacao.legenda_html(), unsafe_allow_html=True)
                mostrar_html(visualizacao.html_do_grafo(resultado["evidencias"], altura=560), altura=580)
            with c2:
                st.json(resultado["dados"], expanded=True)

# --------------------------------------------------------------------------- aba: avaliação
with aba_avaliacao:
    st.markdown("Comparação entre o Cinéfilo (com o grafo) e o mesmo LLM sem o grafo, "
                "nas perguntas de `avaliacao/perguntas.json`. Gere com `python src/avaliar.py`.")
    dados = (json.loads(RESULTADOS_AVALIACAO.read_text(encoding="utf-8"))
             if RESULTADOS_AVALIACAO.exists() else {})
    # Sem nenhuma pergunta avaliada (ex.: a cota acabou na primeira), não há o que mostrar
    if not dados.get("resultados"):
        st.info("Ainda não há resultados. Rode `python src/avaliar.py`.")
    else:
        resumo = dados["resumo"]
        if dados.get("respondidas", 0) < dados.get("total", 0):
            st.warning(f"Avaliação parcial: {dados['respondidas']} de {dados['total']} perguntas. "
                       "Rode `python src/avaliar.py` de novo para continuar.")
        cols = st.columns(len(resumo))
        for col, (categoria, valores) in zip(cols, resumo.items()):
            col.metric(f"{categoria} · com grafo", f"{valores['com_grafo']:.0%}")
            col.metric(f"{categoria} · sem grafo", f"{valores['sem_grafo']:.0%}")
        st.dataframe([{"pergunta": r["pergunta"], "categoria": r["categoria"],
                       "com grafo": f"{r['com_grafo']['acerto']:.0%}",
                       "sem grafo": f"{r['sem_grafo']['acerto']:.0%}",
                       "esperado": ", ".join(map(str, r["gabarito"]))[:120]}
                      for r in dados["resultados"]], width="stretch")
        escolha = st.selectbox("Ver respostas", [r["pergunta"] for r in dados["resultados"]])
        r = next(r for r in dados["resultados"] if r["pergunta"] == escolha)
        c1, c2 = st.columns(2)
        c1.markdown("##### Com o grafo")
        c1.markdown(r["com_grafo"]["resposta"])
        c2.markdown("##### Sem o grafo")
        c2.markdown(r["sem_grafo"]["resposta"])
