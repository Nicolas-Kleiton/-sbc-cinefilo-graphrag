"""Ferramentas que o LLM pode chamar para consultar o grafo.

Seguindo o princípio da aula 8, as operações determinísticas ficam no código: as
buscas, o cálculo das recomendações e a execução das consultas. Ao LLM cabe
entender a pergunta, escolher a ferramenta e redigir a resposta.

Cada ferramenta devolve um dicionário com:
  * "dados": o que foi encontrado, em JSON simples, para o LLM ler;
  * "evidencias": as arestas do grafo que sustentam a resposta, para a interface
    desenhar e para o LLM citar.
"""
import math
from collections import defaultdict

import grafo

# --------------------------------------------------------------------------- esquema
ESQUEMA = """
Nós (rótulo e propriedades):
  (:Filme {id, titulo, titulo_original, titulo_en, ano, duracao (minutos), nota_imdb (0 a 10),
           votos_imdb, paises (lista de nomes, ex.: 'Brasil', 'Estados Unidos'), grupo, busca})
  (:Pessoa {id, nome, nascimento (ano), nacionalidades (lista), busca})
      rótulos extras inferidos pelo papel: :Diretor, :Ator, :Roteirista, :Compositor
  (:Genero {id, nome})   ex.: 'Drama', 'Ficção científica', 'Terror', 'Comédia'
  (:Tema {id, nome})     ex.: 'inteligência artificial', 'viagem no tempo', 'racismo'
  (:Estudio {id, nome})
  (:Premio {id, nome, cerimonia})  cerimonia: 'Oscar', 'Globo de Ouro', 'Festival de Cannes',
                                   'Festival de Veneza', 'Festival de Berlim'
                                   ex. de nome: 'Oscar de melhor filme', 'Oscar de melhor diretor',
                                   'Palma de Ouro', 'Urso de Ouro', 'Leão de Ouro'

Relacionamentos:
  (:Filme)-[:DIRIGIDO_POR]->(:Pessoa)
  (:Filme)-[:ROTEIRIZADO_POR]->(:Pessoa)
  (:Filme)-[:TEM_NO_ELENCO]->(:Pessoa)
  (:Filme)-[:TRILHA_SONORA_DE]->(:Pessoa)
  (:Filme)-[:PRODUZIDO_POR]->(:Estudio)
  (:Filme)-[:DO_GENERO]->(:Genero)
  (:Filme)-[:TRATA_DE]->(:Tema)
  (:Filme)-[:SEQUENCIA_DE]->(:Filme)              o primeiro é a continuação do segundo
  (:Filme)-[:GANHOU {ano}]->(:Premio)
  (:Pessoa)-[:GANHOU {ano}]->(:Premio)
  (:Pessoa)-[:INFLUENCIOU {fonte, evidencia}]->(:Pessoa)
  (:Genero)-[:SUBGENERO_DE]->(:Genero)
  (:Pessoa)-[:PARCERIA_RECORRENTE {filmes, titulos, inferido}]->(:Pessoa)
      inferida: um diretor e um profissional que trabalharam juntos em 2 ou mais filmes

Dicas:
  * Para comparar textos, use a propriedade 'busca' (minúsculas, sem acentos):
    WHERE f.busca CONTAINS 'cidade de deus'
  * Os prêmios de um filme e os de uma pessoa são arestas diferentes
    (o Oscar de melhor diretor costuma estar na Pessoa).
  * Filmes brasileiros: WHERE 'Brasil' IN f.paises
  * Para a resposta mostrar o grafo, devolva também o caminho: MATCH p = (...) RETURN ..., p
"""

# Pesos das regras de recomendação (cada regra é um motivo que pode ser explicado)
PESOS = {
    "DIRIGIDO_POR": 3.0,      # mesmo diretor
    "ROTEIRIZADO_POR": 2.0,   # mesmo roteirista
    "TRATA_DE": 2.0,          # mesmo tema
    "TEM_NO_ELENCO": 1.5,     # mesmo ator
    "TRILHA_SONORA_DE": 1.0,  # mesmo compositor
    "DO_GENERO": 1.0,         # mesmo gênero
    "PRODUZIDO_POR": 0.5,     # mesma produtora
    "INFLUENCIA": 2.0,        # diretores ligados por influência
    "SEQUENCIA": 2.5,         # continuação ou filme anterior
}
MOTIVOS = {
    "DIRIGIDO_POR": "mesmo diretor", "ROTEIRIZADO_POR": "mesmo roteirista",
    "TRATA_DE": "mesmo tema", "TEM_NO_ELENCO": "mesmo ator ou atriz",
    "TRILHA_SONORA_DE": "mesmo compositor", "DO_GENERO": "mesmo gênero",
    "PRODUZIDO_POR": "mesma produtora",
}


def _resultado(dados, evidencias=None):
    vistas, unicas = set(), []
    for e in evidencias or []:
        chave = (e["de"]["id"], e["tipo"], e["para"]["id"])
        if chave not in vistas:
            vistas.add(chave)
            unicas.append(e)
    return {"dados": dados, "evidencias": unicas}


def _evidencia(de, tipo, para, **propriedades):
    e = {"de": de, "tipo": tipo, "para": para}
    if propriedades:
        e["propriedades"] = propriedades
    return e


def _no(id_, nome, rotulo):
    return {"id": id_, "nome": nome, "rotulo": rotulo}


# --------------------------------------------------------------------------- busca
def buscar(nome, tipo=None):
    """Encontra filmes, pessoas, gêneros, temas, estúdios ou prêmios pelo nome.

    Aceita nomes parciais, sem acento e em português, inglês ou no idioma original.
    """
    termo = grafo.normalizar(nome)
    if not termo:
        return _resultado({"encontrados": []})
    rotulos = [tipo] if tipo else ["Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio"]
    palavras = termo.split()
    linhas = grafo.executar("""
        MATCH (n) WHERE any(r IN labels(n) WHERE r IN $rotulos)
          AND n.busca IS NOT NULL
          AND all(p IN $palavras WHERE n.busca CONTAINS p)
        WITH n LIMIT 200
        OPTIONAL MATCH (n)--(vizinho)
        WITH n, count(vizinho) AS conexoes
        RETURN n.id AS id, coalesce(n.titulo, n.nome) AS nome, labels(n) AS rotulos,
               n.ano AS ano, n.busca AS busca, conexoes""", {"rotulos": rotulos, "palavras": palavras})

    def relevancia(linha):
        nomes = linha["busca"].split(" | ")
        exato = any(n == termo for n in nomes)
        comeca = any(n.startswith(termo) for n in nomes)
        return (not exato, not comeca, -linha["conexoes"])

    encontrados = []
    for l in sorted(linhas, key=relevancia)[:10]:
        principal = next(r for r in ("Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio")
                         if r in l["rotulos"])
        item = {"id": l["id"], "nome": l["nome"], "tipo": principal}
        papeis = [r for r in l["rotulos"] if r in ("Diretor", "Ator", "Roteirista", "Compositor")]
        if papeis:
            item["papeis"] = papeis
        if l["ano"]:
            item["ano"] = l["ano"]
        encontrados.append(item)
    return _resultado({"termo": nome, "encontrados": encontrados})


def _resolver(nome_ou_id, rotulo):
    """Devolve o id do nó mais provável para um nome (ou o próprio id, se já for um)."""
    if nome_ou_id and nome_ou_id.startswith("Q") and nome_ou_id[1:].isdigit():
        return nome_ou_id
    achados = buscar(nome_ou_id, rotulo)["dados"]["encontrados"]
    return achados[0]["id"] if achados else None


# --------------------------------------------------------------------------- filmes
def detalhes_filme(filme):
    """Ficha completa de um filme: dados, equipe, elenco, gêneros, temas e prêmios."""
    fid = _resolver(filme, "Filme")
    if not fid:
        return _resultado({"erro": f"Filme '{filme}' não encontrado na base."})
    linhas = grafo.executar("""
        MATCH (f:Filme {id: $id})
        OPTIONAL MATCH (f)-[r]->(x)
        RETURN f, type(r) AS tipo, x.id AS xid, coalesce(x.nome, x.titulo) AS xnome,
               labels(x) AS xrotulos,
               CASE WHEN r IS NULL THEN {} ELSE properties(r) END AS props""", {"id": fid})
    if not linhas:
        return _resultado({"erro": f"Filme '{filme}' não encontrado na base."})
    props = dict(linhas[0]["f"])
    props.pop("busca", None)
    no_filme = _no(fid, props["titulo"], "Filme")
    rotulo_de = {"DIRIGIDO_POR": "diretores", "ROTEIRIZADO_POR": "roteiristas",
                 "TEM_NO_ELENCO": "elenco", "TRILHA_SONORA_DE": "trilha_sonora",
                 "PRODUZIDO_POR": "produtoras", "DO_GENERO": "generos", "TRATA_DE": "temas",
                 "GANHOU": "premios", "SEQUENCIA_DE": "continuacao_de"}
    ficha = {"filme": props}
    evidencias = []
    for l in linhas:
        if not l["tipo"]:
            continue
        chave = rotulo_de.get(l["tipo"], l["tipo"].lower())
        valor = l["xnome"]
        if l["tipo"] == "GANHOU" and l["props"].get("ano"):
            valor = f"{l['xnome']} ({l['props']['ano']})"
        ficha.setdefault(chave, []).append(valor)
        rotulo = next((r for r in ("Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio")
                       if r in l["xrotulos"]), "?")
        evidencias.append(_evidencia(no_filme, l["tipo"], _no(l["xid"], l["xnome"], rotulo),
                                     **(l["props"] or {})))
    continuacoes = grafo.executar("""
        MATCH (c:Filme)-[:SEQUENCIA_DE]->(f:Filme {id: $id}) RETURN c.id AS id, c.titulo AS titulo""",
                                  {"id": fid})
    for c in continuacoes:
        ficha.setdefault("continuado_por", []).append(c["titulo"])
        evidencias.append(_evidencia(_no(c["id"], c["titulo"], "Filme"), "SEQUENCIA_DE", no_filme))
    return _resultado(ficha, evidencias)


def filmografia(pessoa):
    """Trabalhos de uma pessoa na base: filmes por função, prêmios e influências."""
    pid = _resolver(pessoa, "Pessoa")
    if not pid:
        return _resultado({"erro": f"Pessoa '{pessoa}' não encontrada na base."})
    linhas = grafo.executar("""
        MATCH (p:Pessoa {id: $id})
        OPTIONAL MATCH (f:Filme)-[r]->(p)
        RETURN p, type(r) AS tipo, f.id AS fid, f.titulo AS titulo, f.ano AS ano
        ORDER BY ano""", {"id": pid})
    if not linhas:
        return _resultado({"erro": f"Pessoa '{pessoa}' não encontrada na base."})
    props = dict(linhas[0]["p"])
    props.pop("busca", None)
    no_pessoa = _no(pid, props["nome"], "Pessoa")
    funcoes = {"DIRIGIDO_POR": "dirigiu", "ROTEIRIZADO_POR": "roteirizou",
               "TEM_NO_ELENCO": "atuou_em", "TRILHA_SONORA_DE": "compos_trilha_de"}
    ficha = {"pessoa": props}
    evidencias = []
    for l in linhas:
        if l["tipo"] in funcoes:
            ficha.setdefault(funcoes[l["tipo"]], []).append(f"{l['titulo']} ({l['ano']})")
            evidencias.append(_evidencia(_no(l["fid"], l["titulo"], "Filme"), l["tipo"], no_pessoa))
    for l in grafo.executar("""
        MATCH (p:Pessoa {id: $id})-[g:GANHOU]->(pr:Premio)
        RETURN pr.id AS id, pr.nome AS nome, g.ano AS ano ORDER BY ano""", {"id": pid}):
        ficha.setdefault("premios", []).append(f"{l['nome']} ({l['ano']})" if l["ano"] else l["nome"])
        evidencias.append(_evidencia(no_pessoa, "GANHOU", _no(l["id"], l["nome"], "Premio"),
                                     **({"ano": l["ano"]} if l["ano"] else {})))
    for sentido, padrao in (("influenciado_por", "(o:Pessoa)-[i:INFLUENCIOU]->(p:Pessoa {id: $id})"),
                            ("influenciou", "(p:Pessoa {id: $id})-[i:INFLUENCIOU]->(o:Pessoa)")):
        for l in grafo.executar(f"""
            MATCH {padrao}
            RETURN o.id AS id, o.nome AS nome, i.fonte AS fonte, i.evidencia AS evidencia""",
                                {"id": pid}):
            ficha.setdefault(sentido, []).append(
                {"nome": l["nome"], "fonte": l["fonte"], **({"evidencia": l["evidencia"]} if l["evidencia"] else {})})
            outro = _no(l["id"], l["nome"], "Pessoa")
            de, para = (outro, no_pessoa) if sentido == "influenciado_por" else (no_pessoa, outro)
            evidencias.append(_evidencia(de, "INFLUENCIOU", para, fonte=l["fonte"]))
    for l in grafo.executar("""
        MATCH (p:Pessoa {id: $id})-[r:PARCERIA_RECORRENTE]-(o:Pessoa)
        RETURN o.id AS id, o.nome AS nome, r.filmes AS filmes, r.titulos AS titulos""", {"id": pid}):
        ficha.setdefault("parcerias_recorrentes", []).append(
            {"com": l["nome"], "filmes_juntos": l["filmes"], "titulos": l["titulos"]})
        evidencias.append(_evidencia(no_pessoa, "PARCERIA_RECORRENTE", _no(l["id"], l["nome"], "Pessoa"),
                                     filmes=l["filmes"]))
    return _resultado(ficha, evidencias)


# --------------------------------------------------------------------------- recomendação
def recomendar(gostei, max_duracao=None, genero=None, ano_min=None, ano_max=None,
               somente_brasileiros=False, limite=5):
    """Recomenda filmes parecidos com os que a pessoa gostou, explicando cada motivo.

    A pontuação soma regras explícitas (mesmo diretor, mesmo tema, mesmo ator...).
    Os gêneros, temas e produtoras muito comuns valem menos, como no TF-IDF: ter
    'Drama' em comum diz pouco; ter 'viagem no tempo' em comum diz muito.
    """
    if isinstance(gostei, str):
        gostei = [gostei]
    sementes, nao_achados = [], []
    for titulo in gostei:
        fid = _resolver(titulo, "Filme")
        (sementes.append(fid) if fid else nao_achados.append(titulo))
    if not sementes:
        return _resultado({"erro": "Nenhum dos filmes citados está na base.", "nao_encontrados": nao_achados})

    total = grafo.executar("MATCH (f:Filme) RETURN count(f) AS n")[0]["n"]
    pontos = defaultdict(float)
    motivos = defaultdict(dict)  # filme -> {chave do motivo: motivo}; ver _anotar_motivo
    evidencias = defaultdict(list)
    info = {}

    # Regras 1 a 7: características em comum (diretor, roteirista, tema, ator...)
    for l in grafo.executar("""
        MATCH (s:Filme)-[r1]->(x)<-[r2]-(c:Filme)
        WHERE s.id IN $sementes AND NOT c.id IN $sementes AND type(r1) = type(r2)
          AND type(r1) IN $tipos
        MATCH (x)<-[r3]-(qualquer:Filme) WHERE type(r3) = type(r1)
        WITH s, c, x, type(r1) AS tipo, count(DISTINCT qualquer) AS frequencia
        RETURN s.id AS sid, s.titulo AS stitulo, c.id AS cid, c.titulo AS ctitulo, c.ano AS ano,
               c.duracao AS duracao, c.nota_imdb AS nota, c.paises AS paises,
               tipo, x.id AS xid, coalesce(x.nome, x.titulo) AS xnome, labels(x) AS xrotulos,
               frequencia""", {"sementes": sementes, "tipos": list(MOTIVOS)}):
        cid = l["cid"]
        info[cid] = {"id": cid, "titulo": l["ctitulo"], "ano": l["ano"], "duracao": l["duracao"],
                     "nota_imdb": l["nota"], "paises": l["paises"] or []}
        peso = PESOS[l["tipo"]]
        if l["tipo"] in ("DO_GENERO", "TRATA_DE", "PRODUZIDO_POR"):
            raridade = math.log((total + 1) / (l["frequencia"] + 1)) / math.log(total + 1)
            peso *= 0.3 + 0.7 * raridade
        pontos[cid] += peso
        _anotar_motivo(motivos[cid], (l["tipo"], l["xid"]), f"{MOTIVOS[l['tipo']]}: {l['xnome']}",
                       "como em {}", l["stitulo"], peso)
        rotulo = next((r for r in ("Pessoa", "Genero", "Tema", "Estudio") if r in l["xrotulos"]), "?")
        x = _no(l["xid"], l["xnome"], rotulo)
        evidencias[cid] += [_evidencia(_no(l["sid"], l["stitulo"], "Filme"), l["tipo"], x),
                            _evidencia(_no(cid, l["ctitulo"], "Filme"), l["tipo"], x)]

    # Regra 8 (R4, ligação por influência): o diretor do filme de partida e o do candidato
    # estão a até dois passos de INFLUENCIOU, em qualquer sentido. Isso cobre a influência
    # direta (Kubrick -> Nolan), a cadeia (A -> B -> C) e a influência em comum (Kubrick
    # influenciou Nolan e também Cuarón). O motivo descreve as arestas reais, com o sentido certo.
    arestas_entre = {}
    for l in grafo.executar("""
        MATCH (s:Filme)-[:DIRIGIDO_POR]->(d1:Pessoa)-[:INFLUENCIOU *1..2]-(d2:Pessoa)<-[:DIRIGIDO_POR]-(c:Filme)
        WHERE s.id IN $sementes AND NOT c.id IN $sementes AND d1 <> d2
        RETURN DISTINCT s.id AS sid, s.titulo AS stitulo, d1.id AS d1id, d1.nome AS d1nome,
               d2.id AS d2id, d2.nome AS d2nome, c.id AS cid, c.titulo AS ctitulo, c.ano AS ano,
               c.duracao AS duracao, c.nota_imdb AS nota, c.paises AS paises""",
                            {"sementes": sementes}):
        cid = l["cid"]
        info.setdefault(cid, {"id": cid, "titulo": l["ctitulo"], "ano": l["ano"],
                              "duracao": l["duracao"], "nota_imdb": l["nota"], "paises": l["paises"] or []})
        par = (l["d1id"], l["d2id"])
        if par not in arestas_entre:
            arestas_entre[par] = [(e["de"], e["denome"], e["para"], e["paranome"]) for e in grafo.executar("""
                MATCH p = (a:Pessoa {id: $a})-[:INFLUENCIOU *1..2]-(b:Pessoa {id: $b})
                UNWIND relationships(p) AS r
                RETURN DISTINCT startNode(r).id AS de, startNode(r).nome AS denome,
                       endNode(r).id AS para, endNode(r).nome AS paranome
                ORDER BY denome, paranome""", {"a": par[0], "b": par[1]})]
        arestas = arestas_entre[par]
        chave = ("INFLUENCIA", l["d1id"], l["d2id"])
        if l["stitulo"] not in motivos[cid].get(chave, {}).get("partidas", []):
            pontos[cid] += PESOS["INFLUENCIA"]
        _anotar_motivo(motivos[cid], chave, texto_influencia([(de, para) for _, de, _, para in arestas]),
                       l["d1nome"] + " dirigiu {}", l["stitulo"], PESOS["INFLUENCIA"])
        s, c = _no(l["sid"], l["stitulo"], "Filme"), _no(cid, l["ctitulo"], "Filme")
        d1, d2 = _no(l["d1id"], l["d1nome"], "Pessoa"), _no(l["d2id"], l["d2nome"], "Pessoa")
        evidencias[cid] += [_evidencia(s, "DIRIGIDO_POR", d1), _evidencia(c, "DIRIGIDO_POR", d2)]
        evidencias[cid] += [_evidencia(_no(de, denome, "Pessoa"), "INFLUENCIOU", _no(para, paranome, "Pessoa"))
                            for de, denome, para, paranome in arestas]

    # Regra 9: continuações e filmes anteriores da mesma série
    for l in grafo.executar("""
        MATCH (s:Filme)-[:SEQUENCIA_DE]-(c:Filme)
        WHERE s.id IN $sementes AND NOT c.id IN $sementes
        MATCH (a:Filme)-[:SEQUENCIA_DE]->(b:Filme) WHERE (a = s AND b = c) OR (a = c AND b = s)
        RETURN s.titulo AS stitulo, c.id AS cid, c.titulo AS ctitulo, c.ano AS ano,
               c.duracao AS duracao, c.nota_imdb AS nota, c.paises AS paises,
               a.id AS aid, a.titulo AS atitulo, b.id AS bid, b.titulo AS btitulo""",
                            {"sementes": sementes}):
        cid = l["cid"]
        info.setdefault(cid, {"id": cid, "titulo": l["ctitulo"], "ano": l["ano"],
                              "duracao": l["duracao"], "nota_imdb": l["nota"], "paises": l["paises"] or []})
        pontos[cid] += PESOS["SEQUENCIA"]
        _anotar_motivo(motivos[cid], ("SEQUENCIA",), "mesma série", "de {}", l["stitulo"], PESOS["SEQUENCIA"])
        evidencias[cid].append(_evidencia(_no(l["aid"], l["atitulo"], "Filme"), "SEQUENCIA_DE",
                                          _no(l["bid"], l["btitulo"], "Filme")))

    # Filtros pedidos pela pessoa
    generos_ok = None
    if genero:
        # O gênero vale também pelos subgêneros (regra R3: gênero herdado)
        generos_ok = {l["id"] for l in grafo.executar("""
            MATCH (f:Filme)-[:DO_GENERO]->(g0:Genero)
            OPTIONAL MATCH (g0)-[:SUBGENERO_DE *1..3]->(g:Genero)
            WITH f, g0, g
            WHERE g0.busca CONTAINS $g OR (g IS NOT NULL AND g.busca CONTAINS $g)
            RETURN DISTINCT f.id AS id""", {"g": grafo.normalizar(genero)})}

    def passa(c):
        return ((not max_duracao or (c["duracao"] and c["duracao"] <= max_duracao))
                and (not ano_min or (c["ano"] and c["ano"] >= ano_min))
                and (not ano_max or (c["ano"] and c["ano"] <= ano_max))
                and (not somente_brasileiros or "Brasil" in c["paises"])
                and (generos_ok is None or c["id"] in generos_ok))

    candidatos = sorted((c for c in info.values() if passa(c)),
                        key=lambda c: (-pontos[c["id"]], -(c["nota_imdb"] or 0)))
    escolhidos = _diversificar(candidatos, max(1, min(int(limite or 5), 10)))
    recomendacoes, todas_evidencias = [], []
    for c in escolhidos:
        recomendacoes.append({**{k: v for k, v in c.items() if k != "paises"},
                              "pontuacao": round(pontos[c["id"]], 2),
                              "motivos": textos_dos_motivos(motivos[c["id"]])[:6]})
        todas_evidencias += evidencias[c["id"]]
    return _resultado({"filmes_de_partida": sementes, "nao_encontrados": nao_achados,
                       "recomendacoes": recomendacoes,
                       "regras": "pontuação = soma dos pesos dos motivos; atributos comuns pesam menos"},
                      todas_evidencias)


MAXIMO_POR_DIRETOR = 2


def _diversificar(candidatos, limite):
    """Escolhe os mais pontuados, mas no máximo 2 filmes do mesmo diretor.

    Sem isso, "Gostei de Interestelar" devolveria só filmes do Nolan: corretos, mas
    óbvios. Os filmes que sobram completam a lista se faltarem candidatos.
    """
    diretores = {l["id"]: l["diretores"] for l in grafo.executar("""
        MATCH (f:Filme)-[:DIRIGIDO_POR]->(d:Pessoa) WHERE f.id IN $ids
        RETURN f.id AS id, collect(d.id) AS diretores""", {"ids": [c["id"] for c in candidatos]})}
    contagem = defaultdict(int)
    escolhidos, reserva = [], []
    for c in candidatos:
        dirs = diretores.get(c["id"], [])
        if all(contagem[d] < MAXIMO_POR_DIRETOR for d in dirs):
            escolhidos.append(c)
            for d in dirs:
                contagem[d] += 1
        else:
            reserva.append(c)
        if len(escolhidos) == limite:
            return escolhidos
    return escolhidos + reserva[:limite - len(escolhidos)]


def _juntar(nomes):
    """['A'] -> 'A'; ['A', 'B', 'C'] -> 'A, B e C'."""
    nomes = list(nomes)
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def _anotar_motivo(motivos, chave, texto, sufixo, partida, peso):
    """Registra um motivo uma vez só, juntando os filmes de partida em que ele aparece.

    Assim "mesmo diretor: Nolan (como em Interestelar)" e "(como em A Origem)" viram um
    único motivo: "mesmo diretor: Nolan (como em Interestelar e A Origem)".
    """
    m = motivos.setdefault(chave, {"texto": texto, "sufixo": sufixo, "partidas": [], "peso": 0.0})
    if partida not in m["partidas"]:
        m["partidas"].append(partida)
    m["peso"] = max(m["peso"], peso)


def textos_dos_motivos(motivos):
    """Os motivos em texto, do mais forte para o mais fraco."""
    ordenados = sorted(motivos.values(), key=lambda m: -m["peso"])
    return [f"{m['texto']} ({m['sufixo'].format(_juntar(sorted(m['partidas'])))})" for m in ordenados]


def texto_influencia(arestas):
    """Descreve as arestas INFLUENCIOU no sentido certo, agrupando por quem influenciou.

    [('Kubrick', 'Nolan'), ('Kubrick', 'Cuarón')] -> 'influência: Kubrick influenciou Nolan e Cuarón'
    """
    por_autor = {}
    for de, para in arestas:
        por_autor.setdefault(de, [])
        if para not in por_autor[de]:
            por_autor[de].append(para)
    return "influência: " + "; ".join(f"{de} influenciou {_juntar(paras)}" for de, paras in por_autor.items())


# --------------------------------------------------------------------------- caminhos
TIPOS_CAMINHO = ["DIRIGIDO_POR", "ROTEIRIZADO_POR", "TEM_NO_ELENCO", "TRILHA_SONORA_DE",
                 "INFLUENCIOU", "SEQUENCIA_DE"]


def conexao(origem, destino):
    """Menor caminho entre dois filmes ou pessoas, passando por equipes e influências."""
    ids = []
    for nome in (origem, destino):
        achados = buscar(nome, None)["dados"]["encontrados"]
        achados = [a for a in achados if a["tipo"] in ("Filme", "Pessoa")]
        if not achados:
            return _resultado({"erro": f"'{nome}' não foi encontrado na base."})
        ids.append(achados[0]["id"])
    if ids[0] == ids[1]:
        return _resultado({"erro": "Origem e destino são o mesmo."})
    linhas, evidencias = grafo.consultar(
        grafo.sintaxe_menor_caminho("$a", "$b", TIPOS_CAMINHO, 8), {"a": ids[0], "b": ids[1]})
    if not linhas:
        return _resultado({"erro": "Não há ligação entre os dois na base (até 8 passos)."})
    caminho = linhas[0]["p"]
    # Cada passo vem no sentido real da aresta (grafo.converter): o caminho é percorrido
    # sem direção, mas "Nolan —INFLUENCIOU— Kubrick" inverteria quem influenciou quem.
    passos = caminho["passos"]
    return _resultado({"de": caminho["caminho"][0]["nome"], "ate": caminho["caminho"][-1]["nome"],
                       "numero_de_passos": len(passos), "passos": passos,
                       "como_ler": "cada passo está no sentido da aresta: 'A —INFLUENCIOU→ B' quer dizer "
                                   "que A influenciou B"}, evidencias)


# --------------------------------------------------------------------------- Cypher livre
def consultar_cypher(cypher, objetivo=""):
    """Executa uma consulta Cypher de leitura escrita pelo LLM (Text-to-Cypher)."""
    try:
        consulta, linhas, evidencias = grafo.consultar_seguro(cypher)
    except grafo.ConsultaRecusada as erro:
        return _resultado({"erro": f"Consulta recusada: {erro}. Reescreva a consulta só com leitura."})
    except Exception as erro:  # noqa: BLE001 - o erro volta para o LLM corrigir a consulta
        return _resultado({"erro": f"Erro ao executar a consulta: {erro}"})
    return _resultado({"consulta_executada": consulta, "linhas": linhas,
                       "numero_de_linhas": len(linhas)}, evidencias)


# --------------------------------------------------------------------------- registro
FERRAMENTAS = {
    "buscar": buscar,
    "detalhes_filme": detalhes_filme,
    "filmografia": filmografia,
    "recomendar": recomendar,
    "conexao": conexao,
    "consultar_cypher": consultar_cypher,
}

DECLARACOES = [
    {"name": "buscar",
     "description": "Procura filmes, pessoas, gêneros, temas, estúdios ou prêmios pelo nome (aceita nome "
                    "parcial, sem acento, em português, inglês ou no idioma original). Use para descobrir "
                    "se algo está na base e qual é o seu id.",
     "parameters": {"type": "OBJECT", "properties": {
         "nome": {"type": "STRING", "description": "Nome ou parte do nome."},
         "tipo": {"type": "STRING", "enum": ["Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio"],
                  "description": "Opcional: restringe a um tipo de nó."}},
                    "required": ["nome"]}},
    {"name": "detalhes_filme",
     "description": "Ficha completa de um filme: ano, duração, nota no IMDb, países, diretores, "
                    "roteiristas, elenco principal, trilha sonora, produtoras, gêneros, temas, prêmios e sequências.",
     "parameters": {"type": "OBJECT", "properties": {
         "filme": {"type": "STRING", "description": "Título (em qualquer idioma) ou id do filme."}},
                    "required": ["filme"]}},
    {"name": "filmografia",
     "description": "Trabalhos de uma pessoa na base (filmes que dirigiu, roteirizou, atuou ou compôs), "
                    "prêmios, quem a influenciou, quem ela influenciou e parcerias recorrentes.",
     "parameters": {"type": "OBJECT", "properties": {
         "pessoa": {"type": "STRING", "description": "Nome ou id da pessoa."}},
                    "required": ["pessoa"]}},
    {"name": "recomendar",
     "description": "Recomenda filmes da base parecidos com os que a pessoa gostou, com os motivos de cada "
                    "recomendação (mesmo diretor, tema, ator, influência entre diretores, mesma série...). "
                    "Use sempre que pedirem sugestões ou recomendações.",
     "parameters": {"type": "OBJECT", "properties": {
         "gostei": {"type": "ARRAY", "items": {"type": "STRING"},
                    "description": "Títulos dos filmes de que a pessoa gostou."},
         "max_duracao": {"type": "INTEGER", "description": "Duração máxima em minutos (opcional)."},
         "genero": {"type": "STRING", "description": "Gênero desejado, ex.: 'terror' (opcional)."},
         "ano_min": {"type": "INTEGER", "description": "Ano mínimo de lançamento (opcional)."},
         "ano_max": {"type": "INTEGER", "description": "Ano máximo de lançamento (opcional)."},
         "somente_brasileiros": {"type": "BOOLEAN", "description": "Só filmes brasileiros (opcional)."},
         "limite": {"type": "INTEGER", "description": "Quantos filmes recomendar (padrão 5, máximo 10)."}},
                    "required": ["gostei"]}},
    {"name": "conexao",
     "description": "Encontra a menor ligação entre dois filmes ou pessoas no grafo, passando por "
                    "diretores, roteiristas, elenco, trilha sonora, influências e sequências.",
     "parameters": {"type": "OBJECT", "properties": {
         "origem": {"type": "STRING", "description": "Filme ou pessoa de partida."},
         "destino": {"type": "STRING", "description": "Filme ou pessoa de chegada."}},
                    "required": ["origem", "destino"]}},
    {"name": "consultar_cypher",
     "description": "Executa uma consulta Cypher SOMENTE DE LEITURA no grafo. Use para perguntas que as "
                    "outras ferramentas não cobrem: contagens, listas com filtros, rankings, comparações e "
                    "perguntas que ligam várias informações. Consultas que alteram o grafo são recusadas.",
     "parameters": {"type": "OBJECT", "properties": {
         "cypher": {"type": "STRING", "description": "A consulta Cypher, seguindo o esquema do grafo."},
         "objetivo": {"type": "STRING", "description": "O que a consulta pretende responder."}},
                    "required": ["cypher"]}},
]


def executar_ferramenta(nome, argumentos):
    """Chama a ferramenta pelo nome; erros viram mensagens que o LLM pode ler."""
    funcao = FERRAMENTAS.get(nome)
    if not funcao:
        return _resultado({"erro": f"Ferramenta desconhecida: {nome}"})
    try:
        return funcao(**argumentos)
    except TypeError as erro:
        return _resultado({"erro": f"Argumentos inválidos para {nome}: {erro}"})
    except Exception as erro:  # noqa: BLE001
        return _resultado({"erro": f"Falha em {nome}: {erro}"})
