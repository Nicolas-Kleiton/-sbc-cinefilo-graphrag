"""Interface do Cinéfilo (Streamlit).

    streamlit run app.py

Quatro páginas, no menu do topo:
  * Conversar: perguntas em linguagem natural ao Cinéfilo (Gemini + grafo);
  * Explorar: fichas de filmes e pessoas e recomendações, direto do grafo (sem gastar cota);
  * Avaliação: o resultado de src/avaliar.py (com o grafo × sem o grafo);
  * Como funciona: a arquitetura, a base e as regras, para quem chega agora.
"""
import base64
import json
import sys
from html import escape
from pathlib import Path

import streamlit as st

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ / "src"))
import assistente  # noqa: E402
import ferramentas  # noqa: E402
import grafo  # noqa: E402
import visualizacao  # noqa: E402

LOGO = RAIZ / "assets" / "logo.svg"
ICONE = RAIZ / "assets" / "icone.svg"
RESULTADOS_AVALIACAO = RAIZ / "avaliacao" / "resultados.json"
AVATAR_USUARIO = "🍿"

# (categoria, pergunta) dos cartões da tela inicial
SUGESTOES = [
    ("🎯 Recomendação", "Gostei de Interestelar e de A Origem, mas quero algo com menos de 2 horas. O que vejo?"),
    ("🤝 Elenco em comum", "Quais atores trabalharam com Christopher Nolan e também com Denis Villeneuve?"),
    ("🧠 Influências", "Quem influenciou Bong Joon-ho, e que filmes desses diretores estão na base?"),
    ("🎞️ Cinema brasileiro", "Quem atuou em O Auto da Compadecida (2000)?"),
    ("🏆 Prêmios", "Quais filmes brasileiros da base ganharam prêmios internacionais?"),
    ("🧭 Conexões", "Como Stanley Kubrick se conecta a Jordan Peele?"),
]

st.set_page_config(page_title="Cinéfilo · recomendação de filmes explicável", page_icon=str(ICONE),
                   layout="wide", initial_sidebar_state="expanded")

ESTILO = """
<style>
.block-container {max-width: 1180px; padding-top: 4rem; padding-bottom: 6rem;}

/* tela inicial */
.hero {text-align: center; margin: 2.2rem auto 1.8rem; max-width: 760px;}
.hero img {width: 88px; height: 88px; margin-bottom: 1.1rem;
           filter: drop-shadow(0 8px 28px rgba(232, 163, 61, .35));}
.hero h1 {font-family: Georgia, 'Times New Roman', serif; font-size: 2.75rem; line-height: 1.15;
          margin: 0 0 .7rem; padding: 0;}
.hero h1 em {font-style: normal; color: #E8A33D;}
.hero p {color: #A9A6B4; font-size: 1.07rem; margin: 0 auto; max-width: 620px;}

/* cartões de sugestão */
.st-key-sugestoes button {min-height: 108px; height: 100%; align-items: flex-start;
    justify-content: flex-start; text-align: left; padding: 14px 16px; background: #17171F;
    border: 1px solid #2C2C38; border-radius: 14px;
    transition: border-color .15s, transform .15s, background .15s;}
.st-key-sugestoes button:hover {border-color: #E8A33D; background: #1D1D27; transform: translateY(-2px);}
.st-key-sugestoes button p {font-size: .95rem; line-height: 1.45; text-align: left;}
.st-key-sugestoes button strong {color: #E8A33D; font-size: .76rem; letter-spacing: .07em;
    text-transform: uppercase;}

/* etiquetas */
.chips {margin: .15rem 0 .5rem;}
.chip {display: inline-block; padding: 3px 11px; margin: 0 6px 6px 0; border-radius: 999px;
       background: #22222C; border: 1px solid #34343F; font-size: .82rem; color: #D6D3DC;}
.chip.ouro {border-color: rgba(232, 163, 61, .55); color: #F0C27A;}

/* fichas de filme e pessoa */
.ficha-titulo {font-family: Georgia, 'Times New Roman', serif; font-size: 2.15rem; font-weight: 700;
               line-height: 1.15;}
.ficha-sub {color: #A9A6B4; margin: .35rem 0 .9rem;}
.nota {display: inline-flex; align-items: baseline; gap: .45rem; background: #1B1B23;
       border: 1px solid #2C2C38; border-radius: 12px; padding: .45rem .85rem; margin-bottom: .6rem;}
.nota b {font-size: 1.45rem; color: #F0C27A;}
.nota span {color: #A9A6B4; font-size: .85rem;}
.secao {color: #8F8C9B; font-size: .74rem; letter-spacing: .09em; text-transform: uppercase;
        margin: 1rem 0 .3rem; font-weight: 600;}
.lista {margin: 0; line-height: 1.6;}
.evidencia {color: #A9A6B4; font-size: .85rem; margin: -.1rem 0 .5rem;}
.cartao-titulo {font-family: Georgia, 'Times New Roman', serif; font-size: 1.12rem; font-weight: 700;
                line-height: 1.25;}
.cartao-meta {color: #A9A6B4; font-size: .84rem; margin: .2rem 0 .5rem;}
.motivo {color: #CFCCD6; font-size: .84rem; line-height: 1.45; margin: 0 0 .3rem;}

/* barra lateral */
.lema {color: #A9A6B4; font-size: .92rem; margin: -.3rem 0 .2rem;}
.estado {display: flex; align-items: center; gap: .5rem; font-size: .9rem; margin: .1rem 0 .5rem;}
.ponto {width: 9px; height: 9px; border-radius: 50%; display: inline-block;}
.numeros {display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: .3rem 0 .4rem;}
.numeros div {background: #17171E; border: 1px solid #262630; border-radius: 10px; padding: 8px 10px;}
.numeros b {display: block; font-size: 1.15rem; color: #ECEAE4;}
.numeros span {color: #8F8C9B; font-size: .74rem; letter-spacing: .05em; text-transform: uppercase;}
.rodape {color: #6F6C7B; font-size: .78rem; line-height: 1.55;}

/* respostas */
.rotulo-resposta {font-size: .74rem; letter-spacing: .08em; text-transform: uppercase; color: #8F8C9B;
                  margin-bottom: .3rem; font-weight: 600;}
.rotulo-resposta.com {color: #E8A33D;}
.cabecalho h2 {font-family: Georgia, 'Times New Roman', serif; margin-bottom: .2rem; padding-bottom: 0;}
.cabecalho p {color: #A9A6B4; margin-top: 0;}
.passo-num {display: inline-block; width: 26px; height: 26px; border-radius: 50%; background: #E8A33D;
            color: #15151B; text-align: center; line-height: 26px; font-weight: 700; margin-bottom: .4rem;}
</style>
"""


# --------------------------------------------------------------------------- utilidades
def svg_em_base64(caminho):
    return "data:image/svg+xml;base64," + base64.b64encode(caminho.read_bytes()).decode()


def html(trecho):
    st.markdown(trecho, unsafe_allow_html=True)


def texto_md(texto):
    """Texto do LLM para st.markdown: o '$' viraria fórmula matemática no Streamlit."""
    return (texto or "").replace("$", "\\$")


def chips(itens, ouro=False):
    if not itens:
        return ""
    classe = "chip ouro" if ouro else "chip"
    return "<div class='chips'>" + "".join(f"<span class='{classe}'>{escape(str(i))}</span>"
                                           for i in itens) + "</div>"


def juntar(nomes):
    nomes = [str(n) for n in (nomes or [])]
    if not nomes:
        return ""
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def cabecalho(titulo, subtitulo):
    html(f"<div class='cabecalho'><h2>{titulo}</h2><p>{subtitulo}</p></div>")


def mostrar_html(conteudo, altura):
    """Mostra o grafo interativo. Usa st.iframe (Streamlit novo) ou components.html (antigo).

    O HTML é gerado pelo nosso código a partir dos dados do grafo (com os textos escapados
    em visualizacao.py), nunca a partir do texto escrito pelo LLM.
    """
    if hasattr(st, "iframe"):
        st.iframe(conteudo, height=altura)
    else:
        import streamlit.components.v1 as components
        components.html(conteudo, height=altura)


def desenhar_grafo(evidencias, altura=460):
    html(visualizacao.legenda_html(escuro=True))
    mostrar_html(visualizacao.html_do_grafo(evidencias, altura=altura, escuro=True), altura=altura + 4)


@st.cache_data(ttl=60)
def estado_do_grafo():
    try:
        grafo.driver().verify_connectivity()
        linhas = grafo.executar("MATCH (n) UNWIND labels(n) AS r RETURN r, count(*) AS n")
        rels = grafo.executar("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        return {l["r"]: l["n"] for l in linhas}, rels, None
    except Exception as erro:  # noqa: BLE001
        return {}, 0, str(erro)


def numero(n):
    return f"{n:,}".replace(",", ".")


def descrever_passo(passo):
    """Uma consulta ao grafo em linguagem simples, para mostrar o andamento."""
    a, nome = passo.get("argumentos", {}), passo.get("ferramenta")
    if nome == "buscar":
        texto = f"Procurando “{a.get('nome', '')}” no grafo"
    elif nome == "detalhes_filme":
        texto = f"Lendo a ficha de {a.get('filme', 'um filme')}"
    elif nome == "filmografia":
        texto = f"Lendo os trabalhos de {a.get('pessoa', 'uma pessoa')}"
    elif nome == "recomendar":
        filtros = []
        if a.get("max_duracao"):
            filtros.append(f"até {a['max_duracao']} min")
        if a.get("genero"):
            filtros.append(f"gênero {a['genero']}")
        if a.get("somente_brasileiros"):
            filtros.append("só brasileiros")
        texto = f"Calculando recomendações a partir de {juntar(a.get('gostei')) or 'filmes da base'}"
        texto += f" ({', '.join(filtros)})" if filtros else ""
    elif nome == "conexao":
        texto = f"Procurando o caminho entre {a.get('origem', '?')} e {a.get('destino', '?')}"
    elif nome == "consultar_cypher":
        texto = "Escrevendo uma consulta Cypher" + (f": {a['objetivo']}" if a.get("objetivo") else "")
    else:
        texto = f"Consultando o grafo ({nome})"
    if isinstance(passo.get("resultado"), dict) and passo["resultado"].get("erro"):
        texto += " — deu erro, corrigindo"
    return texto


# --------------------------------------------------------------------------- barra lateral
nos, total_relacoes, erro_grafo = estado_do_grafo()
st.html(ESTILO)
st.logo(str(LOGO), icon_image=str(ICONE), size="large")

with st.sidebar:
    html("<p class='lema'>Recomendação de filmes explicável, com grafo de conhecimento e IA.</p>")
    if erro_grafo:
        html("<div class='estado'><span class='ponto' style='background:#E5484D'></span>"
             "Grafo desconectado</div>")
        st.caption("Rode `docker compose up -d` e `python src/carregar.py`.")
    else:
        html("<div class='estado'><span class='ponto' style='background:#30A46C'></span>Grafo conectado</div>"
             "<div class='numeros'>"
             f"<div><b>{numero(nos.get('Filme', 0))}</b><span>filmes</span></div>"
             f"<div><b>{numero(nos.get('Pessoa', 0))}</b><span>pessoas</span></div>"
             f"<div><b>{numero(nos.get('Premio', 0))}</b><span>prêmios</span></div>"
             f"<div><b>{numero(total_relacoes)}</b><span>relações</span></div></div>")
    st.divider()
    st.toggle("Comparar com o LLM sem grafo", key="comparar",
              help="Faz a mesma pergunta ao mesmo modelo, mas sem acesso ao grafo, e mostra as "
                   "duas respostas lado a lado.")
    if st.button("Nova conversa", icon=":material/add_comment:", width="stretch"):
        st.session_state.conversa = []
    st.divider()
    html(f"<div class='rodape'>Modelo: {escape(assistente.MODELO)} · grafo no Memgraph<br>"
         "Projeto Final de Sistemas Baseados em Conhecimento · UFPB<br>"
         "Nicolas Kleiton e Rodrigo Monteiro</div>")


# --------------------------------------------------------------------------- página: conversar
def escolher_sugestao(pergunta):
    st.session_state.pergunta_pendente = pergunta


def tela_inicial():
    html(f"<div class='hero'><img src='{svg_em_base64(ICONE)}' alt=''>"
         "<h1>O que vamos <em>assistir</em> hoje?</h1>"
         "<p>Pergunte sobre filmes, diretores e atores, ou peça uma recomendação. "
         "Cada resposta mostra o caminho no grafo de conhecimento que a sustenta.</p></div>")
    if erro_grafo:
        st.warning("O grafo está desconectado: rode `docker compose up -d` e `python src/carregar.py`.",
                   icon=":material/link_off:")
    with st.container(key="sugestoes"):
        for linha in range(0, len(SUGESTOES), 3):
            colunas = st.columns(3, gap="small")
            for coluna, (categoria, pergunta) in zip(colunas, SUGESTOES[linha:linha + 3]):
                coluna.button(f"**{categoria}**\n\n{pergunta}", key=f"sugestao_{pergunta}",
                              width="stretch", on_click=escolher_sugestao, args=(pergunta,))


def mostrar_raciocinio(saida, aberto):
    evidencias, passos = saida.get("evidencias", []), saida.get("passos", [])
    resumo = (f"Por que essa resposta? · {len(passos)} "
              f"{'consulta' if len(passos) == 1 else 'consultas'} ao grafo · "
              f"{len(evidencias)} fatos · {saida.get('segundos', '?')} s")
    with st.expander(resumo, expanded=aberto, icon=":material/account_tree:"):
        aba_grafo, aba_fatos, aba_consultas = st.tabs(["Grafo", "Fatos usados", "Consultas"])
        with aba_grafo:
            if evidencias:
                desenhar_grafo(evidencias)
            else:
                st.caption("Esta resposta não usou arestas do grafo.")
        with aba_fatos:
            if evidencias:
                st.markdown("\n".join(f"- {texto_md(visualizacao.texto_da_evidencia(e))}"
                                      for e in evidencias[:80]))
                if len(evidencias) > 80:
                    st.caption(f"... e mais {len(evidencias) - 80}.")
            else:
                st.caption("Nenhum fato do grafo foi usado.")
        with aba_consultas:
            if not passos:
                st.caption("Nenhuma consulta ao grafo.")
            for i, passo in enumerate(passos, 1):
                st.markdown(f"**{i}. {texto_md(descrever_passo(passo))}**")
                if passo["ferramenta"] == "consultar_cypher":
                    st.code(passo["resultado"].get("consulta_executada")
                            or passo["argumentos"].get("cypher", ""), language="cypher")
                else:
                    st.code(f"{passo['ferramenta']}({json.dumps(passo['argumentos'], ensure_ascii=False)})",
                            language="python")
                with st.popover("Ver o resultado", icon=":material/data_object:"):
                    st.json(passo["resultado"], expanded=True)


def mostrar_item(item, aberto):
    with st.chat_message("user", avatar=AVATAR_USUARIO):
        st.markdown(texto_md(item["pergunta"]))
    with st.chat_message("assistant", avatar=str(ICONE)):
        saida = item["saida"]
        if item.get("sem_grafo"):
            c1, c2 = st.columns(2, gap="medium")
            with c1.container(border=True):
                html("<div class='rotulo-resposta com'>🎬 Cinéfilo · com o grafo</div>")
                st.markdown(texto_md(saida["resposta"]))
            with c2.container(border=True):
                html("<div class='rotulo-resposta'>🤖 LLM sozinho · sem o grafo</div>")
                st.markdown(texto_md(item["sem_grafo"]["resposta"]))
                st.caption("Sem fontes: não dá para conferir de onde veio cada fato.")
        else:
            st.markdown(texto_md(saida["resposta"]))
        mostrar_raciocinio(saida, aberto)


def responder(pergunta):
    conversa = st.session_state.conversa
    with st.chat_message("user", avatar=AVATAR_USUARIO):
        st.markdown(texto_md(pergunta))
    with st.chat_message("assistant", avatar=str(ICONE)):
        if erro_grafo:
            st.error("O grafo está desconectado: rode `docker compose up -d` e `python src/carregar.py`.")
            return
        historico = [(i["pergunta"], i["saida"]["resposta"]) for i in conversa]
        try:
            with st.status("Pensando na pergunta...", expanded=True) as andamento:
                saida = assistente.perguntar(
                    pergunta, historico, ao_passo=lambda p: andamento.write(descrever_passo(p)))
                sem_grafo = None
                if st.session_state.get("comparar"):
                    andamento.update(label="Perguntando ao LLM sem o grafo...")
                    sem_grafo = assistente.perguntar_sem_grafo(pergunta)
                andamento.update(label=f"Resposta pronta em {saida['segundos']} s", state="complete",
                                 expanded=False)
        except assistente.CotaEsgotada:
            st.warning("A cota diária gratuita do Gemini acabou. Ela renova às 5h (horário de Brasília). "
                       "Enquanto isso, a página **Explorar** continua funcionando, porque não usa o LLM.",
                       icon=":material/hourglass_empty:")
            return
        except Exception as erro:  # noqa: BLE001
            st.error(f"Não consegui responder: {erro}")
            return
    conversa.append({"pergunta": pergunta, "saida": saida, "sem_grafo": sem_grafo})
    st.rerun()


def pagina_conversar():
    st.session_state.setdefault("conversa", [])
    conversa = st.session_state.conversa
    digitada = st.chat_input("Pergunte sobre filmes, diretores, atores... ou peça uma recomendação")
    pergunta = digitada or st.session_state.pop("pergunta_pendente", None)
    if not conversa and not pergunta:
        tela_inicial()
        return
    for i, item in enumerate(conversa):
        mostrar_item(item, aberto=(i == len(conversa) - 1 and not pergunta))
    if pergunta:
        responder(pergunta)


# --------------------------------------------------------------------------- página: explorar
def ver_ficha(nome):
    st.session_state.busca_explorar = nome


def conversar_sobre(titulo):
    st.session_state.pergunta_pendente = f"Gostei de {titulo}. O que mais devo ver, e por quê?"


def secao(titulo, itens):
    if itens:
        html(f"<div class='secao'>{titulo}</div><p class='lista'>{escape(juntar(itens))}</p>")


def ficha_filme(fid):
    resultado = ferramentas.detalhes_filme(fid)
    dados = resultado["dados"]
    if dados.get("erro"):
        st.warning(dados["erro"])
        return
    f = dados["filme"]
    meta = [str(f["ano"])] if f.get("ano") else []
    if f.get("duracao"):
        meta.append(f"{f['duracao']} min")
    if f.get("paises"):
        meta.append(juntar(f["paises"]))
    original = f.get("titulo_original")
    if original and grafo.normalizar(original) != grafo.normalizar(f["titulo"]):
        meta.insert(0, f"<i>{escape(original)}</i>")

    col_info, col_grafo = st.columns([5, 6], gap="large")
    with col_info:
        html(f"<div class='ficha-titulo'>{escape(f['titulo'])}</div>"
             f"<div class='ficha-sub'>{' · '.join(m if m.startswith('<i>') else escape(m) for m in meta)}</div>")
        if f.get("nota_imdb"):
            votos = f" · {numero(f['votos_imdb'])} votos" if f.get("votos_imdb") else ""
            html(f"<div class='nota'><b>★ {str(f['nota_imdb']).replace('.', ',')}</b>"
                 f"<span>nota no IMDb{votos}</span></div>")
        html(chips(dados.get("generos")) + chips(dados.get("temas"), ouro=True))
        secao("Direção", dados.get("diretores"))
        secao("Roteiro", dados.get("roteiristas"))
        secao("Elenco principal", dados.get("elenco"))
        secao("Trilha sonora", dados.get("trilha_sonora"))
        secao("Produção", dados.get("produtoras"))
        secao("Prêmios", dados.get("premios"))
        secao("Continuação de", dados.get("continuacao_de"))
        secao("Continuado por", dados.get("continuado_por"))
        st.button("Pedir recomendações ao Cinéfilo", icon=":material/chat:", on_click=conversar_sobre,
                  args=(f["titulo"],), help="Abre a conversa com esta pergunta (usa o Gemini).")
    with col_grafo:
        desenhar_grafo(resultado["evidencias"], altura=520)

    st.divider()
    html(f"<div class='secao' style='font-size:.85rem'>Se você gostou de {escape(f['titulo'])}</div>")
    st.caption("Recomendação calculada direto no grafo, com as regras explicáveis (sem o LLM).")
    recs = ferramentas.recomendar([fid], limite=6)["dados"].get("recomendacoes", [])
    if not recs:
        st.caption("Nenhum filme parecido na base.")
    for linha in range(0, len(recs), 3):
        for coluna, r in zip(st.columns(3, gap="small"), recs[linha:linha + 3]):
            with coluna.container(border=True, height="stretch"):
                meta = " · ".join(x for x in (str(r.get("ano") or ""),
                                              f"{r['duracao']} min" if r.get("duracao") else "",
                                              f"★ {str(r['nota_imdb']).replace('.', ',')}"
                                              if r.get("nota_imdb") else "") if x)
                html(f"<div class='cartao-titulo'>{escape(r['titulo'])}</div>"
                     f"<div class='cartao-meta'>{escape(meta)}</div>"
                     + "".join(f"<p class='motivo'>• {escape(m)}</p>" for m in r["motivos"][:3]))
                st.button("Ver ficha", key=f"ficha_{r['id']}", type="tertiary",
                          icon=":material/arrow_forward:", on_click=ver_ficha, args=(r["titulo"],))


def ficha_pessoa(pid):
    resultado = ferramentas.filmografia(pid)
    dados = resultado["dados"]
    if dados.get("erro"):
        st.warning(dados["erro"])
        return
    p = dados["pessoa"]
    papeis = [nome for chave, nome in (("dirigiu", "Direção"), ("roteirizou", "Roteiro"),
                                       ("atuou_em", "Atuação"), ("compos_trilha_de", "Trilha sonora"))
              if dados.get(chave)]
    meta = []
    if p.get("nascimento"):
        meta.append(f"nascimento em {p['nascimento']}")
    if p.get("nacionalidades"):
        meta.append(juntar(p["nacionalidades"]))

    col_info, col_grafo = st.columns([5, 6], gap="large")
    with col_info:
        html(f"<div class='ficha-titulo'>{escape(p['nome'])}</div>"
             f"<div class='ficha-sub'>{escape(' · '.join(meta))}</div>" + chips(papeis, ouro=True))
        secao("Dirigiu", dados.get("dirigiu"))
        secao("Escreveu", dados.get("roteirizou"))
        secao("Atuou em", dados.get("atuou_em"))
        secao("Compôs a trilha de", dados.get("compos_trilha_de"))
        secao("Prêmios", dados.get("premios"))
        for chave, titulo in (("influenciado_por", "Influenciado por"), ("influenciou", "Influenciou")):
            if dados.get(chave):
                html(f"<div class='secao'>{titulo}</div>")
                for inf in dados[chave]:
                    html(f"<p class='lista'>{escape(inf['nome'])}</p>"
                         + (f"<p class='evidencia'>{escape(inf['evidencia'])}</p>" if inf.get("evidencia") else ""))
        parcerias = dados.get("parcerias_recorrentes")
        if parcerias:
            secao("Parcerias recorrentes", [f"{x['com']} ({x['filmes_juntos']} filmes)" for x in parcerias[:8]])
    with col_grafo:
        desenhar_grafo(resultado["evidencias"], altura=520)


def pagina_explorar():
    cabecalho("Explorar o acervo", "Fichas de filmes e pessoas direto do grafo de conhecimento, "
                                   "sem passar pelo LLM (não gasta cota).")
    if erro_grafo:
        st.warning("Conecte o grafo para explorar: `docker compose up -d` e `python src/carregar.py`.",
                   icon=":material/link_off:")
        return
    st.session_state.setdefault("busca_explorar", "Interestelar")
    termo = st.text_input("Buscar", key="busca_explorar", icon=":material/search:",
                          placeholder="Filme ou pessoa: Bacurau, Nolan, Fernanda Montenegro...",
                          label_visibility="collapsed")
    if not termo.strip():
        return
    achados = [a for a in ferramentas.buscar(termo)["dados"]["encontrados"] if a["tipo"] in ("Filme", "Pessoa")]
    if not achados:
        st.info("Nada encontrado na base. Tente outro nome, sem acento ou em inglês.")
        return
    escolhido = achados[0]
    if len(achados) > 1:
        rotulos = {a["id"]: f"{a['nome']} ({a.get('ano', 'pessoa')})" for a in achados[:8]}
        escolha = st.pills("Resultados", list(rotulos), format_func=rotulos.get, default=achados[0]["id"],
                           key=f"resultados_{termo}", label_visibility="collapsed")
        escolhido = next((a for a in achados if a["id"] == escolha), achados[0])
    st.write("")
    if escolhido["tipo"] == "Filme":
        ficha_filme(escolhido["id"])
    else:
        ficha_pessoa(escolhido["id"])


# --------------------------------------------------------------------------- página: avaliação
NOMES_CATEGORIA = {"fato": ("Fatos de cinema", "perguntas gerais, justas para os dois"),
                   "base": ("Sobre o acervo", "o que está (ou não) na base do Cinéfilo"),
                   "geral": ("Todas as perguntas", "média geral")}


def pagina_avaliacao():
    cabecalho("Avaliação", "O mesmo modelo responde às mesmas perguntas com e sem o grafo. O gabarito "
                           "de cada pergunta é uma consulta Cypher no próprio grafo.")
    dados = (json.loads(RESULTADOS_AVALIACAO.read_text(encoding="utf-8"))
             if RESULTADOS_AVALIACAO.exists() else {})
    # Sem nenhuma pergunta avaliada (ex.: a cota acabou na primeira), não há o que mostrar
    if not dados.get("resultados"):
        st.info("Ainda não há resultados. Rode `python src/avaliar.py`.")
        return
    resumo = dados["resumo"]
    if dados.get("respondidas", 0) < dados.get("total", 0):
        st.warning(f"Avaliação parcial: {dados['respondidas']} de {dados['total']} perguntas. "
                   "Rode `python src/avaliar.py` de novo para continuar.")

    for coluna, (categoria, v) in zip(st.columns(len(resumo), gap="small"), resumo.items()):
        nome, descricao = NOMES_CATEGORIA.get(categoria, (categoria, ""))
        with coluna.container(border=True):
            html(f"<div class='secao' style='margin-top:0'>{nome} · {v['perguntas']} perguntas</div>")
            st.caption(descricao)
            c1, c2 = st.columns(2)
            c1.metric("Com o grafo", f"{v['com_grafo']:.0%}")
            c2.metric("Sem o grafo", f"{v['sem_grafo']:.0%}")

    st.caption("Acerto = fração dos itens do gabarito que aparece na resposta (sem acento e sem "
               "maiúsculas; vale o título em português, o original ou o inglês).")
    st.dataframe(
        [{"Pergunta": r["pergunta"],
          "Tipo": NOMES_CATEGORIA.get(r["categoria"], (r["categoria"],))[0],
          "Com o grafo": round(r["com_grafo"]["acerto"] * 100),
          "Sem o grafo": round(r["sem_grafo"]["acerto"] * 100),
          "Gabarito (do grafo)": ", ".join(map(str, r["gabarito"]))}
         for r in dados["resultados"]],
        hide_index=True, width="stretch",
        column_config={
            "Com o grafo": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
            "Sem o grafo": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
            "Pergunta": st.column_config.TextColumn(width="large")})

    st.divider()
    html("<div class='secao' style='font-size:.85rem'>Respostas lado a lado</div>")
    escolha = st.selectbox("Pergunta", [r["pergunta"] for r in dados["resultados"]],
                           label_visibility="collapsed")
    r = next(r for r in dados["resultados"] if r["pergunta"] == escolha)
    html(f"<p class='evidencia'>Gabarito (do grafo): {escape(', '.join(map(str, r['gabarito'])))}</p>")
    c1, c2 = st.columns(2, gap="medium")
    with c1.container(border=True):
        html(f"<div class='rotulo-resposta com'>🎬 Com o grafo · {r['com_grafo']['acerto']:.0%}</div>")
        st.markdown(texto_md(r["com_grafo"]["resposta"]))
    with c2.container(border=True):
        html(f"<div class='rotulo-resposta'>🤖 Sem o grafo · {r['sem_grafo']['acerto']:.0%}</div>")
        st.markdown(texto_md(r["sem_grafo"]["resposta"]))


# --------------------------------------------------------------------------- página: como funciona
ETAPAS = [
    ("Você pergunta", "Em português, do jeito que falaria com um amigo cinéfilo."),
    ("O Gemini escolhe a ferramenta", "Buscar, ler uma ficha, recomendar, achar um caminho ou "
                                      "escrever uma consulta Cypher."),
    ("O grafo responde", "O código executa a consulta no Memgraph e devolve fatos com as arestas "
                         "que os sustentam."),
    ("Resposta com o caminho", "O Gemini redige usando só esses fatos e cita o caminho: "
                               "Filme → dirigido por → Pessoa."),
]


def pagina_como_funciona():
    cabecalho("Como funciona", "GraphRAG: um grafo de conhecimento sobre cinema, consultado por um "
                               "LLM que explica cada resposta.")
    for coluna, (i, (titulo, texto)) in zip(st.columns(4, gap="small"), enumerate(ETAPAS, 1)):
        with coluna.container(border=True, height="stretch"):
            html(f"<span class='passo-num'>{i}</span><div class='cartao-titulo'>{titulo}</div>"
                 f"<p class='motivo' style='margin-top:.4rem'>{texto}</p>")

    st.write("")
    c1, c2 = st.columns(2, gap="large")
    with c1:
        html("<div class='secao'>O que há no grafo</div>")
        if erro_grafo:
            st.caption("Grafo desconectado.")
        else:
            html("<div class='numeros' style='grid-template-columns:1fr 1fr 1fr'>"
                 + "".join(f"<div><b>{numero(valor)}</b><span>{rotulo}</span></div>"
                           for rotulo, valor in (("filmes", nos.get("Filme", 0)),
                                                 ("pessoas", nos.get("Pessoa", 0)),
                                                 ("gêneros", nos.get("Genero", 0)),
                                                 ("temas", nos.get("Tema", 0)),
                                                 ("prêmios", nos.get("Premio", 0)),
                                                 ("relações", total_relacoes)))
                 + "</div>")
        html("<div class='secao'>De onde vieram os dados</div>")
        st.markdown("- **Wikidata**: títulos, equipe, elenco, gêneros, temas, prêmios e sequências\n"
                    "- **IMDb**: nota e número de votos\n"
                    "- **Curadoria própria**: influências entre diretores e créditos que faltavam, "
                    "cada um com a evidência")
        html("<div class='secao'>Segurança</div>")
        st.markdown("As consultas Cypher escritas pelo LLM passam por uma trava: só leitura, "
                    "uma consulta por vez e no máximo 50 linhas.")
    with c2:
        html("<div class='secao'>Regras de inferência</div>")
        st.markdown("- **R1, papéis:** quem dirigiu vira `:Diretor`, quem atuou vira `:Ator`...\n"
                    "- **R2, parceria recorrente:** diretor e profissional com 2 ou mais filmes juntos\n"
                    "- **R3, gênero herdado:** um subgênero também conta para o gênero acima dele\n"
                    "- **R4, ligação por influência:** diretores ligados por influência direta ou em comum")
        html("<div class='secao'>Recomendação explicável</div>")
        st.markdown("Soma de regras com pesos (mesmo diretor 3,0; mesma série 2,5; mesmo roteirista 2,0; "
                    "mesmo tema 2,0; influência 2,0; mesmo ator 1,5; mesmo compositor 1,0; mesmo gênero "
                    "1,0). Atributos comuns, como \"Drama\", valem menos. No máximo 2 filmes por diretor.")
        html("<div class='secao'>Equipe</div>")
        st.markdown("Nicolas Kleiton da Silva Melo e Rodrigo Monteiro Fortes de Oliveira  \n"
                    "Projeto Final de Sistemas Baseados em Conhecimento · UFPB")


# --------------------------------------------------------------------------- navegação
PAGINA_CONVERSAR = st.Page(pagina_conversar, title="Conversar", icon=":material/forum:", default=True)
navegacao = st.navigation([
    PAGINA_CONVERSAR,
    st.Page(pagina_explorar, title="Explorar", icon=":material/travel_explore:", url_path="explorar"),
    st.Page(pagina_avaliacao, title="Avaliação", icon=":material/analytics:", url_path="avaliacao"),
    st.Page(pagina_como_funciona, title="Como funciona", icon=":material/schema:", url_path="como-funciona"),
], position="top")

# "Pedir recomendações ao Cinéfilo" (na página Explorar) leva a pergunta para a conversa
if st.session_state.get("pergunta_pendente") and navegacao is not PAGINA_CONVERSAR:
    st.switch_page(PAGINA_CONVERSAR)
navegacao.run()
