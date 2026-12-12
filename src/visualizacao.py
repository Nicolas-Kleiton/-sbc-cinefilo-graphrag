"""Desenho interativo das evidências (o trecho do grafo usado na resposta)."""
from html import escape

from pyvis.network import Network

CORES = {"Filme": "#E4572E", "Pessoa": "#2E86AB", "Genero": "#76B041", "Tema": "#9B5DE5",
         "Estudio": "#7A7A7A", "Premio": "#F2A541"}
# Versão para fundo escuro (a interface). Cores conferidas para daltonismo e contraste
# sobre o fundo escuro; cada nó também leva o nome escrito, e os filmes são caixas.
CORES_ESCURO = {"Pessoa": "#338CED", "Filme": "#E76624", "Genero": "#00A888", "Premio": "#D28E05",
                "Tema": "#E24D8B", "Estudio": "#0AAC23"}
FUNDO_ESCURO = "#16161D"
ROTULOS_ARESTA = {
    "DIRIGIDO_POR": "dirigido por", "ROTEIRIZADO_POR": "roteiro de", "TEM_NO_ELENCO": "elenco",
    "TRILHA_SONORA_DE": "trilha de", "PRODUZIDO_POR": "produzido por", "DO_GENERO": "gênero",
    "TRATA_DE": "trata de", "SEQUENCIA_DE": "sequência de", "GANHOU": "ganhou",
    "INFLUENCIOU": "influenciou", "SUBGENERO_DE": "subgênero de",
    "PARCERIA_RECORRENTE": "parceria recorrente",
}


def html_do_grafo(evidencias, altura=480, maximo=120, escuro=False):
    """Gera o HTML do grafo (pyvis) a partir da lista de evidências.

    escuro=True usa as cores da interface (fundo escuro); o padrão é o fundo claro do notebook.
    """
    cores = CORES_ESCURO if escuro else CORES
    texto, linha = ("#E6E4DE", "#55556A") if escuro else ("#222222", "#B0B0B0")
    rede = Network(height=f"{altura}px", width="100%", directed=True,
                   bgcolor=FUNDO_ESCURO if escuro else "#ffffff",
                   font_color=texto, cdn_resources="in_line")
    if escuro:
        # Grafo mais compacto: com muitos nós, o desenho espalhado obriga um zoom pequeno
        # e os nomes deixam de aparecer
        rede.barnes_hut(gravity=-1500, central_gravity=0.8, spring_length=60)
    else:
        rede.barnes_hut(gravity=-6000, central_gravity=0.3, spring_length=140)
    vistos = set()
    for e in evidencias[:maximo]:
        for no in (e["de"], e["para"]):
            if no["id"] not in vistos:
                vistos.add(no["id"])
                # O rótulo é desenhado como texto puro; já a dica (title) vira HTML no
                # navegador, por isso o nome é escapado só nela
                filme = no["rotulo"] == "Filme"
                rede.add_node(no["id"], label=str(no["nome"]),
                              title=f"{no['rotulo']}: {escape(str(no['nome']))}",
                              color=cores.get(no["rotulo"], "#999999"),
                              shape="box" if filme else "dot", size=18,
                              # texto escuro dentro da caixa do filme, para contrastar com a cor
                              font={"color": "#15151B" if escuro and filme else texto,
                                    "size": 16 if escuro else 14})
        rotulo = ROTULOS_ARESTA.get(e["tipo"], e["tipo"].lower())
        ano = (e.get("propriedades") or {}).get("ano")
        fonte_aresta = {"size": 11, "align": "middle"}
        if escuro:  # sem o contorno branco padrão, que fica feio no fundo escuro
            fonte_aresta.update(color="#A3A1B0", strokeWidth=0)
        rede.add_edge(e["de"]["id"], e["para"]["id"], label=f"{rotulo} ({ano})" if ano else rotulo,
                      color=linha, font=fonte_aresta)
    pagina = rede.generate_html()
    if escuro:  # tira a moldura e o fundo branco que o pyvis põe em volta do desenho
        pagina = pagina.replace("</head>", f"<style>html,body{{background:{FUNDO_ESCURO};margin:0}}"
                                           ".card{border:0!important;background:transparent!important}"
                                           "#mynetwork{border:0!important}</style></head>", 1)
    return pagina


def legenda_html(escuro=False):
    cores = CORES_ESCURO if escuro else CORES
    itens = "".join(f'<span style="display:inline-block;margin-right:14px">'
                    f'<span style="display:inline-block;width:12px;height:12px;border-radius:{raio};'
                    f'background:{cor};margin-right:5px;vertical-align:middle"></span>{nome}</span>'
                    for nome, cor, raio in (("Filme", cores["Filme"], "3px"), ("Pessoa", cores["Pessoa"], "6px"),
                                            ("Gênero", cores["Genero"], "6px"), ("Tema", cores["Tema"], "6px"),
                                            ("Produtora", cores["Estudio"], "6px"),
                                            ("Prêmio", cores["Premio"], "6px")))
    return f'<div style="font-size:13px;margin:4px 0 8px">{itens}</div>'


def texto_da_evidencia(e):
    """'Interestelar → dirigido por → Christopher Nolan'."""
    rotulo = ROTULOS_ARESTA.get(e["tipo"], e["tipo"].lower())
    ano = (e.get("propriedades") or {}).get("ano")
    return f"{e['de']['nome']} → {rotulo}{f' ({ano})' if ano else ''} → {e['para']['nome']}"
