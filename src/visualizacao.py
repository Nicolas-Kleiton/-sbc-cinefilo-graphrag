"""Desenho interativo das evidências (o trecho do grafo usado na resposta)."""
from html import escape

from pyvis.network import Network

CORES = {"Filme": "#E4572E", "Pessoa": "#2E86AB", "Genero": "#76B041", "Tema": "#9B5DE5",
         "Estudio": "#7A7A7A", "Premio": "#F2A541"}
ROTULOS_ARESTA = {
    "DIRIGIDO_POR": "dirigido por", "ROTEIRIZADO_POR": "roteiro de", "TEM_NO_ELENCO": "elenco",
    "TRILHA_SONORA_DE": "trilha de", "PRODUZIDO_POR": "produzido por", "DO_GENERO": "gênero",
    "TRATA_DE": "trata de", "SEQUENCIA_DE": "sequência de", "GANHOU": "ganhou",
    "INFLUENCIOU": "influenciou", "SUBGENERO_DE": "subgênero de",
    "PARCERIA_RECORRENTE": "parceria recorrente",
}


def html_do_grafo(evidencias, altura=480, maximo=120):
    """Gera o HTML do grafo (pyvis) a partir da lista de evidências."""
    rede = Network(height=f"{altura}px", width="100%", directed=True, bgcolor="#ffffff",
                   font_color="#222222", cdn_resources="in_line")
    rede.barnes_hut(gravity=-6000, central_gravity=0.3, spring_length=140)
    vistos = set()
    for e in evidencias[:maximo]:
        for no in (e["de"], e["para"]):
            if no["id"] not in vistos:
                vistos.add(no["id"])
                # O rótulo é desenhado como texto puro; já a dica (title) vira HTML no
                # navegador, por isso o nome é escapado só nela
                rede.add_node(no["id"], label=str(no["nome"]),
                              title=f"{no['rotulo']}: {escape(str(no['nome']))}",
                              color=CORES.get(no["rotulo"], "#999999"),
                              shape="box" if no["rotulo"] == "Filme" else "dot", size=18)
        rotulo = ROTULOS_ARESTA.get(e["tipo"], e["tipo"].lower())
        ano = (e.get("propriedades") or {}).get("ano")
        rede.add_edge(e["de"]["id"], e["para"]["id"], label=f"{rotulo} ({ano})" if ano else rotulo,
                      color="#B0B0B0", font={"size": 11, "align": "middle"})
    return rede.generate_html()


def legenda_html():
    itens = "".join(f'<span style="display:inline-block;margin-right:14px">'
                    f'<span style="display:inline-block;width:12px;height:12px;border-radius:6px;'
                    f'background:{cor};margin-right:5px;vertical-align:middle"></span>{nome}</span>'
                    for nome, cor in (("Filme", CORES["Filme"]), ("Pessoa", CORES["Pessoa"]),
                                      ("Gênero", CORES["Genero"]), ("Tema", CORES["Tema"]),
                                      ("Produtora", CORES["Estudio"]), ("Prêmio", CORES["Premio"])))
    return f'<div style="font-size:13px;margin:4px 0 8px">{itens}</div>'


def texto_da_evidencia(e):
    """'Interestelar → dirigido por → Christopher Nolan'."""
    rotulo = ROTULOS_ARESTA.get(e["tipo"], e["tipo"].lower())
    ano = (e.get("propriedades") or {}).get("ano")
    return f"{e['de']['nome']} → {rotulo}{f' ({ano})' if ano else ''} → {e['para']['nome']}"
