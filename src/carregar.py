"""Cria o grafo do Cinéfilo no Memgraph a partir de dados/base.json e dados/curadoria.json.

Etapas:
  1. apaga o banco e cria as restrições de unicidade e os índices;
  2. carrega os nós e os relacionamentos (fatos das fontes públicas e da curadoria);
  3. aplica as regras de inferência, que acrescentam conhecimento novo ao grafo;
  4. confere as contagens.

Uso (com o Memgraph rodando via `docker compose up -d`):

    python src/carregar.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grafo  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
BASE = RAIZ / "dados" / "base.json"
CURADORIA = RAIZ / "dados" / "curadoria.json"

ROTULOS = ("Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio")

# Relacionamento -> rótulo do nó de destino (a origem é sempre um Filme)
RELACOES_FILME = {
    "DIRIGIDO_POR": "Pessoa", "ROTEIRIZADO_POR": "Pessoa", "TEM_NO_ELENCO": "Pessoa",
    "TRILHA_SONORA_DE": "Pessoa", "PRODUZIDO_POR": "Estudio", "DO_GENERO": "Genero",
    "TRATA_DE": "Tema",
}

# Regra de inferência R1: o papel de cada pessoa sai dos filmes em que ela trabalhou
PAPEIS = {"DIRIGIDO_POR": "Diretor", "ROTEIRIZADO_POR": "Roteirista",
          "TEM_NO_ELENCO": "Ator", "TRILHA_SONORA_DE": "Compositor"}


def lotes(itens, tamanho=500):
    for i in range(0, len(itens), tamanho):
        yield itens[i:i + tamanho]


def carregar_nos(rotulo, itens, campo_nome):
    for lote in lotes(itens):
        for item in lote:
            textos = [item.get(campo_nome)] + [item.get(c) for c in ("titulo_original", "titulo_en")]
            item["busca"] = " | ".join(grafo.normalizar(t) for t in dict.fromkeys(textos) if t)
        grafo.executar(f"UNWIND $itens AS item CREATE (n:{rotulo}) SET n = item", {"itens": lote})


def carregar_arestas(tipo, rotulo_de, rotulo_para, pares, propriedades=None):
    """Cria arestas a partir de pares [id_de, id_para] (e propriedades opcionais)."""
    itens = [{"de": p[0], "para": p[1], "props": (propriedades[i] if propriedades else {})}
             for i, p in enumerate(pares)]
    for lote in lotes(itens):
        grafo.executar(f"""
            UNWIND $itens AS item
            MATCH (a:{rotulo_de} {{id: item.de}}), (b:{rotulo_para} {{id: item.para}})
            CREATE (a)-[r:{tipo}]->(b) SET r = item.props""", {"itens": lote})


def carregar():
    base = json.loads(BASE.read_text(encoding="utf-8"))
    curadoria = json.loads(CURADORIA.read_text(encoding="utf-8"))
    acrescentar_curadoria(base, curadoria)

    print("1. Limpando o banco e criando restrições e índices...")
    grafo.executar("MATCH (n) DETACH DELETE n")
    for rotulo in ROTULOS:
        grafo.executar_implicita(grafo.sintaxe_restricao_unica(rotulo))
    for rotulo in ("Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio"):
        grafo.executar_implicita(grafo.sintaxe_indice(rotulo, "busca"))

    print("2. Carregando nós e relacionamentos...")
    filmes = [{k: v for k, v in f.items() if v is not None and v != []} for f in base["filmes"]]
    for f in filmes:  # título usado no Brasil, quando o Wikidata só tem o original
        if f["id"] in curadoria["titulos_pt"]:
            f.setdefault("titulo_original", f["titulo"])
            f["titulo"] = curadoria["titulos_pt"][f["id"]]
    carregar_nos("Filme", filmes, "titulo")
    pessoas = [{k: v for k, v in p.items() if v is not None and v != []} for p in base["pessoas"]]
    carregar_nos("Pessoa", pessoas, "nome")
    carregar_nos("Genero", base["generos"], "nome")
    carregar_nos("Tema", base["temas"], "nome")
    carregar_nos("Estudio", base["estudios"], "nome")
    carregar_nos("Premio", base["premios"], "nome")

    for tipo, destino in RELACOES_FILME.items():
        carregar_arestas(tipo, "Filme", destino, base["relacoes"][tipo])
    sequencias = {tuple(p) for p in base["sequencia_de"]}
    sequencias |= {(s["filme"], s["anterior"]) for s in curadoria["sequencia_de"]}
    carregar_arestas("SEQUENCIA_DE", "Filme", "Filme", sorted(sequencias))
    carregar_arestas("SUBGENERO_DE", "Genero", "Genero", base["subgenero_de"])

    # Prêmios: de filmes e de pessoas, com o ano na aresta
    for rotulo in ("Filme", "Pessoa"):
        ganhos = [g for g in base["ganhou"]]
        carregar_arestas("GANHOU", rotulo, "Premio", [(g[0], g[1]) for g in ganhos],
                         [({"ano": g[2]} if g[2] else {}) for g in ganhos])

    # Influências: as do Wikidata e as da curadoria (com a evidência na aresta)
    influencias = {(a, b): {"fonte": "Wikidata"} for a, b in base["influenciou"]}
    for inf in curadoria["influenciou"]:
        influencias[(inf["de"], inf["para"])] = {"fonte": "curadoria", "evidencia": inf["evidencia"]}
    pares = sorted(influencias)
    carregar_arestas("INFLUENCIOU", "Pessoa", "Pessoa", pares, [influencias[p] for p in pares])

    print("3. Aplicando as regras de inferência...")
    inferir()
    return conferir(base)


def acrescentar_curadoria(base, curadoria):
    """Junta à base as pessoas e os créditos que faltavam no Wikidata (ex.: codiretores)."""
    existentes = {p["id"] for p in base["pessoas"]}
    base["pessoas"] += [p for p in curadoria.get("pessoas", []) if p["id"] not in existentes]
    for credito in curadoria.get("creditos", []):
        par = [credito["filme"], credito["pessoa"]]
        if par not in base["relacoes"][credito["tipo"]]:
            base["relacoes"][credito["tipo"]].append(par)


def inferir():
    """Regras que derivam conhecimento novo a partir dos fatos carregados.

    R1 (papéis): quem dirigiu um filme recebe o rótulo Diretor; quem atuou, Ator;
       quem roteirizou, Roteirista; quem compôs a trilha, Compositor.
    R2 (parceria recorrente): um diretor e outro profissional que trabalharam juntos
       em pelo menos dois filmes da base ganham a aresta PARCERIA_RECORRENTE, com o
       número de filmes e os títulos. É o que permite perguntar por "colaboradores
       frequentes" sem que alguém tenha anotado isso à mão.
    R3 (gênero herdado) e R4 (ligação por influência: direta, em cadeia ou em comum)
       não são gravadas: ficam nas consultas, que percorrem SUBGENERO_DE e INFLUENCIOU
       em mais de um passo.
    """
    for relacao, papel in PAPEIS.items():
        grafo.executar(f"MATCH (:Filme)-[:{relacao}]->(p:Pessoa) SET p:{papel}")
    grafo.executar("""
        MATCH (d:Pessoa)<-[:DIRIGIDO_POR]-(f:Filme)-[r]->(p:Pessoa)
        WHERE d <> p AND type(r) IN ['TEM_NO_ELENCO', 'TRILHA_SONORA_DE', 'ROTEIRIZADO_POR']
        WITH d, p, collect(DISTINCT f.titulo) AS titulos
        WHERE size(titulos) >= 2
        CREATE (d)-[:PARCERIA_RECORRENTE {filmes: size(titulos), titulos: titulos, inferido: true}]->(p)
    """)


def contagens():
    nos = {r["rotulo"]: r["n"] for r in grafo.executar(
        "MATCH (n) UNWIND labels(n) AS rotulo RETURN rotulo, count(*) AS n")}
    rels = {r["tipo"]: r["n"] for r in grafo.executar(
        "MATCH ()-[r]->() RETURN type(r) AS tipo, count(*) AS n")}
    return nos, rels


def conferir(base):
    """Compara o que entrou no banco com o que havia nos arquivos."""
    nos, rels = contagens()
    esperado_nos = {"Filme": len(base["filmes"]), "Pessoa": len(base["pessoas"]),
                    "Genero": len(base["generos"]), "Tema": len(base["temas"]),
                    "Estudio": len(base["estudios"]), "Premio": len(base["premios"])}
    ok = True
    print(f"\n  {'rótulo':<22}{'no banco':>9}{'esperado':>10}")
    for rotulo, n in esperado_nos.items():
        ok &= nos.get(rotulo, 0) == n
        print(f"  {rotulo:<22}{nos.get(rotulo, 0):>9}{n:>10}  {'ok' if nos.get(rotulo, 0) == n else 'DIFERENTE'}")
    for papel in PAPEIS.values():
        print(f"  {papel + ' (inferido)':<22}{nos.get(papel, 0):>9}")
    print(f"\n  {'relacionamento':<22}{'no banco':>9}{'no arquivo':>11}")
    for tipo in RELACOES_FILME:
        n = len(base["relacoes"][tipo])
        ok &= rels.get(tipo, 0) == n
        print(f"  {tipo:<22}{rels.get(tipo, 0):>9}{n:>11}  {'ok' if rels.get(tipo, 0) == n else 'DIFERENTE'}")
    for tipo in ("GANHOU", "SEQUENCIA_DE", "SUBGENERO_DE", "INFLUENCIOU", "PARCERIA_RECORRENTE"):
        print(f"  {tipo:<22}{rels.get(tipo, 0):>9}")
    total_nos, total_rels = sum(v for k, v in nos.items() if k in ROTULOS), sum(rels.values())
    print(f"\n  Total: {total_nos} nós e {total_rels} relacionamentos.")
    print("  Base completa." if ok else "  ATENÇÃO: a base difere dos arquivos.")
    return ok


if __name__ == "__main__":
    try:
        grafo.driver().verify_connectivity()
    except Exception as erro:  # noqa: BLE001
        sys.exit(f"Não foi possível conectar em {grafo.URI}: {erro}\n"
                 "O Memgraph está rodando? Use: docker compose up -d")
    print(f"Carregando a base em {grafo.URI} ({grafo.DIALETO})...\n")
    resultado = carregar()
    grafo.fechar()
    sys.exit(0 if resultado else 1)
