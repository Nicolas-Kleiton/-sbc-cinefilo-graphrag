"""Coleta os dados dos filmes em fontes públicas e grava dados/base.json.

Fontes:
  * Wikidata (query.wikidata.org), dados de uso livre (CC0): títulos, anos,
    durações, gêneros, temas, diretores, roteiristas, elenco, compositores,
    produtoras, prêmios, sequências e influências entre pessoas.
  * IMDb Non-Commercial Datasets (datasets.imdbws.com): nota média e número de
    votos, cruzados pelo código do IMDb que o Wikidata guarda (P345). Uso
    acadêmico, não comercial.

A lista de filmes é escolhida à mão em dados/selecao_filmes.csv. Na primeira
execução, o script descobre o identificador de cada filme no Wikidata (QID) e o
grava no próprio CSV, para que as execuções seguintes sejam reprodutíveis.

O arquivo dados/base.json já vem pronto no repositório; só é preciso rodar este
script para atualizar ou ampliar a base:

    python src/coletar_dados.py
"""
import csv
import gzip
import io
import json
import sys
import time
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent.parent
SELECAO = RAIZ / "dados" / "selecao_filmes.csv"
SAIDA = RAIZ / "dados" / "base.json"

SPARQL = "https://query.wikidata.org/sparql"
IMDB_NOTAS = "https://datasets.imdbws.com/title.ratings.tsv.gz"
CABECALHO = {"User-Agent": "sbc-cinefilo-graphrag/1.0 (projeto academico)"}

# Classes do Wikidata aceitas como "filme" na hora de descobrir o QID
CLASSES_FILME = {"Q11424", "Q24869", "Q202866", "Q93204", "Q506240", "Q229390",
                 "Q24862", "Q17123180", "Q130232", "Q1054574"}
ELENCO_POR_FILME = 8  # os atores mais conhecidos de cada filme (por nº de artigos na Wikipédia)

# Prêmios mantidos: os grandes prêmios do cinema (o resto é ruído para as perguntas)
PREMIOS_ACEITOS = {"Academy Award for": "Oscar", "Palme d'Or": "Festival de Cannes",
                   "Golden Lion": "Festival de Veneza", "Golden Bear": "Festival de Berlim",
                   "Golden Globe Award for": "Globo de Ouro"}
# ...menos os de televisão, os técnicos e os honorários
PREMIOS_EXCLUIDOS = ("Television", "Series", "Miniseries", "Podcast", "Technical", "Lifetime",
                     "Short", "Scientific", "Honorary", "Special", "Juvenile")


# --------------------------------------------------------------------------- utilidades
def normalizar(texto):
    """Minúsculas e sem acentos: é o campo usado para buscar nomes e títulos."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().replace("-", " ").replace(":", " ").split())


def sparql(consulta, tentativas=5):
    """Executa uma consulta no Wikidata, esperando e repetindo se o servidor pedir."""
    for i in range(tentativas):
        r = requests.post(SPARQL, data={"query": consulta, "format": "json"},
                          headers=CABECALHO, timeout=180)
        if r.status_code == 200:
            time.sleep(1)  # educação com o servidor público
            return r.json()["results"]["bindings"]
        espera = int(r.headers.get("retry-after", 10 * (i + 1)))
        print(f"  Wikidata respondeu {r.status_code} ({r.text[:160].strip()!r}); "
              f"tentando de novo em {espera}s...")
        time.sleep(espera)
    r.raise_for_status()


def valor(linha, campo):
    return linha[campo]["value"] if campo in linha else None


def qid(uri):
    return uri.rsplit("/", 1)[-1] if uri else None


def valores(qids):
    return " ".join(f"wd:{q}" for q in qids)


ROTULO = 'SERVICE wikibase:label { bd:serviceParam wikibase:language "pt-br,pt,mul,en". }'


# --------------------------------------------------------------------------- QIDs
def resolver_qids(linhas):
    """Descobre o QID dos filmes que ainda não têm, pelo título em inglês e o ano.

    Procura itens cujo rótulo em inglês (ou multilíngue) seja o título, que sejam
    filmes e cujo lançamento esteja a no máximo um ano do informado. Entre vários
    candidatos, fica o mais conhecido (mais artigos na Wikipédia).
    """
    pendentes = [l for l in linhas if not l.get("qid")]
    if not pendentes:
        return False
    def literal(texto, idioma):
        return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"@' + idioma
    escolhidos = {}
    for i in range(0, len(pendentes), 40):
        lote = pendentes[i:i + 40]
        # Muitos rótulos do Wikidata migraram para o idioma "mul" (multilíngue)
        pares = " ".join(f"({literal(l['titulo_en'], idioma)} {int(l['ano'])})"
                         for l in lote for idioma in ("en", "mul"))
        for linha in sparql(f"""
            SELECT DISTINCT ?t ?ano ?f ?sl WHERE {{
              VALUES (?t ?ano) {{ {pares} }}
              ?f rdfs:label ?t .
              ?f wdt:P31 ?classe . VALUES ?classe {{ {valores(CLASSES_FILME)} }}
              ?f wdt:P577 ?data .
              FILTER(ABS(YEAR(?data) - ?ano) <= 1)
              ?f wikibase:sitelinks ?sl .
            }}"""):
            chave = (valor(linha, "t"), int(valor(linha, "ano")))
            candidato = (int(valor(linha, "sl")), qid(valor(linha, "f")))
            escolhidos[chave] = max(escolhidos.get(chave, candidato), candidato)
    for l in pendentes:
        achado = escolhidos.get((l["titulo_en"], int(l["ano"])))
        if achado:
            l["qid"] = achado[1]
        else:
            print(f"  [aviso] QID não encontrado: {l['titulo_en']} ({l['ano']})")
    return True


# --------------------------------------------------------------------------- coleta
def coletar_filmes(qids):
    filmes = {}
    for linha in sparql(f"""
        SELECT ?f ?fLabel ?original ?enLabel ?data ?duracao ?imdb ?paisLabel WHERE {{
          VALUES ?f {{ {valores(qids)} }}
          OPTIONAL {{ ?f wdt:P1476 ?original }}
          OPTIONAL {{ ?f rdfs:label ?enLabel FILTER(lang(?enLabel) IN ("en", "mul")) }}
          OPTIONAL {{ ?f wdt:P577 ?data }}
          OPTIONAL {{ ?f p:P2047/psv:P2047 [ wikibase:quantityAmount ?duracao ;
                                             wikibase:quantityUnit wd:Q7727 ] }}
          OPTIONAL {{ ?f wdt:P345 ?imdb }}
          OPTIONAL {{ ?f wdt:P495 ?pais }}
          {ROTULO}
        }}"""):
        q = qid(valor(linha, "f"))
        f = filmes.setdefault(q, {"id": q, "titulo": valor(linha, "fLabel"), "anos": set(),
                                  "duracoes": set(), "paises": set(), "imdb": None,
                                  "titulo_original": None, "titulo_en": None})
        if valor(linha, "data"):
            f["anos"].add(int(valor(linha, "data")[:4]))
        if valor(linha, "duracao"):
            f["duracoes"].add(round(float(valor(linha, "duracao"))))
        if valor(linha, "paisLabel"):
            f["paises"].add(valor(linha, "paisLabel"))
        f["imdb"] = f["imdb"] or valor(linha, "imdb")
        f["titulo_original"] = f["titulo_original"] or valor(linha, "original")
        f["titulo_en"] = f["titulo_en"] or valor(linha, "enLabel")
    for f in filmes.values():
        f["ano"] = min(f.pop("anos")) if f["anos"] else None
        duracoes = f.pop("duracoes")
        f["duracao"] = max(duracoes) if duracoes else None
        f["paises"] = sorted(f["paises"])
    return filmes


def coletar_relacao(qids, propriedade, com_sitelinks=False):
    """Pares (filme, entidade) de uma propriedade do Wikidata, com o rótulo da entidade."""
    extra = "?sl" if com_sitelinks else ""
    clausula = "OPTIONAL { ?e wikibase:sitelinks ?sl }" if com_sitelinks else ""
    linhas = sparql(f"""
        SELECT ?f ?e ?eLabel {extra} WHERE {{
          VALUES ?f {{ {valores(qids)} }}
          ?f wdt:{propriedade} ?e .
          {clausula}
          {ROTULO}
        }}""")
    return [(qid(valor(l, "f")), qid(valor(l, "e")), valor(l, "eLabel"),
             int(valor(l, "sl") or 0)) for l in linhas]


def coletar_premios(qids):
    """Prêmios recebidos (P166) por filmes ou pessoas, com o ano, só os grandes prêmios."""
    resultado = []
    for i in range(0, len(qids), 150):
        for l in sparql(f"""
            SELECT ?s ?premio ?premioLabel ?en ?data WHERE {{
              VALUES ?s {{ {valores(qids[i:i + 150])} }}
              ?s p:P166 ?decl . ?decl ps:P166 ?premio .
              OPTIONAL {{ ?decl pq:P585 ?data }}
              ?premio rdfs:label ?en FILTER(lang(?en) IN ("en", "mul"))
              {ROTULO}
            }}"""):
            en = valor(l, "en")
            cerimonia = next((c for prefixo, c in PREMIOS_ACEITOS.items()
                              if en.startswith(prefixo)), None)
            if cerimonia and not any(x.lower() in en.lower() for x in PREMIOS_EXCLUIDOS):
                ano = int(valor(l, "data")[:4]) if valor(l, "data") else None
                resultado.append((qid(valor(l, "s")), qid(valor(l, "premio")),
                                  limpar_premio(valor(l, "premioLabel")), ano, cerimonia))
    return resultado


def coletar_pessoas(qids):
    pessoas = {}
    for i in range(0, len(qids), 150):
        for l in sparql(f"""
            SELECT ?p ?pLabel ?nasc ?paisLabel WHERE {{
              VALUES ?p {{ {valores(qids[i:i + 150])} }}
              OPTIONAL {{ ?p wdt:P569 ?nasc }}
              OPTIONAL {{ ?p wdt:P27 ?pais }}
              {ROTULO}
            }}"""):
            q = qid(valor(l, "p"))
            p = pessoas.setdefault(q, {"id": q, "nome": valor(l, "pLabel"), "nascimento": None,
                                       "nacionalidades": set()})
            if valor(l, "nasc") and not p["nascimento"]:
                try:
                    p["nascimento"] = int(valor(l, "nasc")[:4])
                except ValueError:
                    pass
            if valor(l, "paisLabel"):
                p["nacionalidades"].add(valor(l, "paisLabel"))
    for p in pessoas.values():
        p["nacionalidades"] = sorted(p["nacionalidades"])
    return pessoas


def coletar_influencias(qids):
    """P737 'influenciado por', só entre pessoas que já estão na base."""
    conjunto = set(qids)
    pares = set()
    for i in range(0, len(qids), 150):
        for l in sparql(f"""
            SELECT ?p ?inf WHERE {{
              VALUES ?p {{ {valores(qids[i:i + 150])} }}
              ?p wdt:P737 ?inf .
            }}"""):
            p, inf = qid(valor(l, "p")), qid(valor(l, "inf"))
            if inf in conjunto and inf != p:
                pares.add((inf, p))  # gravado no sentido 'inf INFLUENCIOU p'
    return sorted(pares)


def coletar_subgeneros(qids):
    conjunto = set(qids)
    pares = set()
    for l in sparql(f"""
        SELECT ?g ?h WHERE {{
          VALUES ?g {{ {valores(qids)} }}
          ?g wdt:P279 ?h .
        }}"""):
        g, h = qid(valor(l, "g")), qid(valor(l, "h"))
        if h in conjunto and h != g:
            pares.add((g, h))
    return sorted(pares)


def notas_imdb(codigos):
    """Nota e votos do IMDb para os códigos pedidos (arquivo de ~8 MB)."""
    r = requests.get(IMDB_NOTAS, headers=CABECALHO, timeout=300)
    r.raise_for_status()
    notas = {}
    with gzip.open(io.BytesIO(r.content), "rt", encoding="utf-8") as arq:
        next(arq)
        for linha in arq:
            codigo, nota, votos = linha.rstrip("\n").split("\t")
            if codigo in codigos:
                notas[codigo] = (float(nota), int(votos))
    return notas


# Rótulos de gênero que o Wikidata ainda não tem em português
GENEROS_EN = {
    "psychological thriller": "Suspense psicológico", "arthouse science fiction": "Ficção científica autoral",
    "psychological drama": "Drama psicológico", "science fiction action": "Ação e ficção científica",
    "psychological horror": "Terror psicológico", "time-travel": "Viagem no tempo",
    "survival": "Sobrevivência", "neo noir": "Neo-noir", "sobre crimes": "Crime",
    "comédia cinematográfica": "Comédia", "distópico": "Distopia", "épico": "Épico",
    "histórico": "Histórico", "pós-apocalíptico": "Pós-apocalíptico", "infantil": "Infantil",
    "familiar": "Família", "policial": "Policial", "musical": "Musical",
    "amigos": "Parceiros (buddy film)", "comédia romântica": "Comédia romântica",
}


def limpar_genero(nome):
    """'filme de ficção científica' -> 'Ficção científica'; traduz o que veio em inglês."""
    for prefixo in ("filme de ", "filme do ", "filme da ", "filmes de ", "cinema de ", "filme "):
        if nome.lower().startswith(prefixo):
            nome = nome[len(prefixo):]
            break
    if nome.lower().endswith(" film"):
        nome = nome[:-5]
    nome = GENEROS_EN.get(nome.lower(), nome)
    return nome[:1].upper() + nome[1:]


def limpar_premio(nome):
    """Padroniza os nomes: 'Óscar de Melhor Ator' -> 'Oscar de melhor ator'."""
    for antigo, novo in (("Óscar", "Oscar"), ("Prêmio da Academia de", "Oscar de"),
                         ("Golden Globe Award de", "Globo de Ouro de"),
                         ("Golden Globe Award for", "Globo de Ouro de"),
                         ("Academy Award for", "Oscar de"), ("banda sonora", "trilha sonora"),
                         (" de Melhor", " de melhor"), (" de Melhores", " de melhores")):
        nome = nome.replace(antigo, novo)
    for inicio in ("Oscar de melhor ", "Oscar de melhores "):
        if nome.startswith(inicio):
            nome = inicio + nome[len(inicio):].lower()
    return nome


# --------------------------------------------------------------------------- principal
def main():
    with SELECAO.open(encoding="utf-8") as arq:
        linhas = list(csv.DictReader(arq))
    if resolver_qids(linhas):
        with SELECAO.open("w", encoding="utf-8", newline="") as arq:
            campos = ["titulo_en", "ano", "grupo", "qid"]
            escritor = csv.DictWriter(arq, fieldnames=campos)
            escritor.writeheader()
            escritor.writerows({c: l.get(c, "") for c in campos} for l in linhas)
    qids = [l["qid"] for l in linhas if l.get("qid")]
    print(f"{len(qids)} filmes selecionados.")

    filmes = coletar_filmes(qids)
    grupos = {l["qid"]: l["grupo"] for l in linhas if l.get("qid")}
    for q, f in filmes.items():
        f["grupo"] = grupos.get(q)

    rel = {}
    rel["DIRIGIDO_POR"] = coletar_relacao(qids, "P57")
    rel["ROTEIRIZADO_POR"] = coletar_relacao(qids, "P58")
    rel["TRILHA_SONORA_DE"] = coletar_relacao(qids, "P86")
    rel["PRODUZIDO_POR"] = coletar_relacao(qids, "P272")
    rel["DO_GENERO"] = coletar_relacao(qids, "P136")
    rel["TRATA_DE"] = coletar_relacao(qids, "P921")
    elenco = coletar_relacao(qids, "P161", com_sitelinks=True)
    por_filme = defaultdict(list)
    for item in elenco:
        por_filme[item[0]].append(item)
    rel["TEM_NO_ELENCO"] = [i for itens in por_filme.values()
                            for i in sorted(itens, key=lambda x: -x[3])[:ELENCO_POR_FILME]]
    sequencias = [(f, e) for f, e, _, _ in coletar_relacao(qids, "P155") if e in filmes]

    # Pessoas: diretores, roteiristas, compositores e elenco
    ids_pessoas = sorted({e for t in ("DIRIGIDO_POR", "ROTEIRIZADO_POR", "TRILHA_SONORA_DE",
                                      "TEM_NO_ELENCO") for _, e, _, _ in rel[t]})
    pessoas = coletar_pessoas(ids_pessoas)
    # Pessoas sem nome em nenhum idioma não servem para responder perguntas
    sem_nome = {q for q, p in pessoas.items() if p["nome"] == q}
    for t in ("DIRIGIDO_POR", "ROTEIRIZADO_POR", "TRILHA_SONORA_DE", "TEM_NO_ELENCO"):
        rel[t] = [r for r in rel[t] if r[1] not in sem_nome]
    for q in sem_nome:
        del pessoas[q]
    ids_pessoas = sorted(pessoas)
    influencias = coletar_influencias(ids_pessoas)
    premios = coletar_premios(qids + ids_pessoas)

    # Gêneros e hierarquia entre eles
    generos = {e: limpar_genero(nome) for _, e, nome, _ in rel["DO_GENERO"]}
    # Gêneros diferentes no Wikidata com o mesmo nome em português viram um só
    canonico = {}
    for g, nome in sorted(generos.items()):
        canonico.setdefault(nome.lower(), g)
    rel["DO_GENERO"] = [(f, canonico[generos[g].lower()], n, sl) for f, g, n, sl in rel["DO_GENERO"]]
    generos = {g: n for g, n in generos.items() if canonico[n.lower()] == g}
    subgeneros = coletar_subgeneros(sorted(generos))

    # Notas do IMDb
    codigos = {f["imdb"] for f in filmes.values() if f["imdb"]}
    notas = notas_imdb(codigos)
    for f in filmes.values():
        nota = notas.get(f["imdb"])
        f["nota_imdb"], f["votos_imdb"] = (nota if nota else (None, None))

    def entidades(tipo):
        return {e: nome for t in tipo for _, e, nome, _ in rel[t]}

    base = {
        "gerado_em": date.today().isoformat(),
        "fontes": ["Wikidata (CC0) - query.wikidata.org",
                   "IMDb Non-Commercial Datasets - datasets.imdbws.com (title.ratings)"],
        "filmes": sorted(filmes.values(), key=lambda f: (f["ano"] or 0, f["titulo"])),
        "pessoas": sorted(pessoas.values(), key=lambda p: p["nome"]),
        "generos": [{"id": g, "nome": n} for g, n in sorted(generos.items(), key=lambda x: x[1])],
        "temas": [{"id": t, "nome": n} for t, n in sorted(entidades(["TRATA_DE"]).items(),
                                                          key=lambda x: x[1])],
        "estudios": [{"id": s, "nome": n} for s, n in sorted(entidades(["PRODUZIDO_POR"]).items(),
                                                             key=lambda x: x[1])],
        "premios": [{"id": p, "nome": n, "cerimonia": c}
                    for p, n, c in sorted({(p, n, c) for _, p, n, _, c in premios},
                                          key=lambda x: x[1])],
        "relacoes": {t: sorted({(f, e) for f, e, _, _ in itens}) for t, itens in rel.items()},
        "ganhou": sorted({(s, p, a) for s, p, _, a, _ in premios},
                         key=lambda x: (x[0], x[1], x[2] or 0)),
        "sequencia_de": sorted(set(sequencias)),
        "influenciou": influencias,
        "subgenero_de": subgeneros,
    }
    SAIDA.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Gravado {SAIDA.relative_to(RAIZ)}: {len(base['filmes'])} filmes, "
          f"{len(base['pessoas'])} pessoas, {len(base['generos'])} gêneros, "
          f"{len(base['temas'])} temas, {len(base['premios'])} prêmios, "
          f"{len(influencias)} influências.")


if __name__ == "__main__":
    sys.exit(main())
