"""Conexão com o banco de grafos e execução segura de consultas Cypher.

O projeto roda no Memgraph (padrão). As poucas diferenças de sintaxe em relação
ao Neo4j ficam concentradas aqui, na variável GRAFO_DIALETO, para que o mesmo
código também funcione num Neo4j (útil para testes).
"""
import os
import re
import unicodedata

from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j.graph import Node, Path, Relationship

load_dotenv()

URI = os.getenv("GRAFO_URI", "bolt://localhost:7687")
USUARIO = os.getenv("GRAFO_USUARIO", "")
SENHA = os.getenv("GRAFO_SENHA", "")
DIALETO = os.getenv("GRAFO_DIALETO", "memgraph").lower()  # "memgraph" ou "neo4j"
BANCO = "memgraph" if DIALETO == "memgraph" else "neo4j"

LIMITE_LINHAS = 50      # máximo de linhas devolvidas ao LLM por consulta
TEMPO_MAXIMO = 10       # segundos


def normalizar(texto):
    """Minúsculas, sem acentos e sem pontuação: usado para buscar nomes e títulos."""
    sem_acento = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).split())


_driver = None


def driver():
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(URI, auth=(USUARIO, SENHA), connection_timeout=5,
                                       max_transaction_retry_time=5)
    return _driver


def fechar():
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None


def executar(cypher, parametros=None):
    """Executa uma consulta (leitura ou escrita) e devolve os registros crus do driver."""
    registros, _, _ = driver().execute_query(cypher, parametros or {}, database_=BANCO)
    return registros


def executar_implicita(cypher):
    """Transação implícita: o Memgraph exige isso para criar índices e restrições."""
    with driver().session(database=BANCO) as sessao:
        return list(sessao.run(cypher))


# --------------------------------------------------------------------------- conversão
def nome_de(propriedades):
    return propriedades.get("titulo") or propriedades.get("nome") or propriedades.get("id")


def no_para_dict(no):
    props = dict(no)
    props.pop("busca", None)
    props["_rotulos"] = sorted(no.labels)
    return props


def resumo_no(no):
    """Forma curta de um nó, usada nas evidências: id, nome e rótulo principal."""
    props = dict(no)
    rotulos = sorted(no.labels)
    principal = next((r for r in ("Filme", "Pessoa", "Genero", "Tema", "Estudio", "Premio")
                      if r in rotulos), rotulos[0] if rotulos else "?")
    return {"id": props.get("id"), "nome": nome_de(props), "rotulo": principal}


def aresta_para_evidencia(rel):
    evidencia = {"de": resumo_no(rel.start_node), "tipo": rel.type, "para": resumo_no(rel.end_node)}
    props = dict(rel)
    if props:
        evidencia["propriedades"] = props
    return evidencia


def texto_do_passo(de, tipo, para):
    """Um passo de caminho no sentido da aresta: 'Stanley Kubrick —INFLUENCIOU→ Christopher Nolan'."""
    return f"{de} —{tipo}→ {para}"


def converter(valor, evidencias):
    """Converte o resultado do driver em JSON simples e recolhe as arestas encontradas."""
    if isinstance(valor, Node):
        return no_para_dict(valor)
    if isinstance(valor, Relationship):
        evidencias.append(aresta_para_evidencia(valor))
        return {"_tipo": valor.type, "_de": dict(valor.start_node).get("id"),
                "_para": dict(valor.end_node).get("id"), **dict(valor)}
    if isinstance(valor, Path):
        # Um caminho percorrido sem direção pode passar por uma aresta "de trás para a
        # frente". Cada passo é escrito no sentido real da aresta (de quem sai para onde
        # chega), para não inverter fatos como "Kubrick influenciou Nolan".
        passos = []
        for rel in valor.relationships:
            evidencias.append(aresta_para_evidencia(rel))
            passos.append(texto_do_passo(nome_de(dict(rel.start_node)), rel.type, nome_de(dict(rel.end_node))))
        return {"caminho": [resumo_no(n) for n in valor.nodes],
                "relacoes": [r.type for r in valor.relationships],
                "passos": passos}
    if isinstance(valor, list):
        return [converter(v, evidencias) for v in valor]
    if isinstance(valor, dict):
        return {k: converter(v, evidencias) for k, v in valor.items()}
    return valor


def consultar(cypher, parametros=None):
    """Executa uma consulta de leitura e devolve (linhas como dicts, evidências)."""
    evidencias = []
    linhas = [{k: converter(v, evidencias) for k, v in r.items()}
              for r in executar(cypher, parametros)]
    return linhas, evidencias


# --------------------------------------------------------------------------- segurança
PROIBIDAS = ("CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "DROP", "LOAD", "CALL",
             "FOREACH", "INDEX", "CONSTRAINT", "TRIGGER", "STORAGE", "ALTER", "GRANT",
             "REVOKE", "DENY", "USER", "ROLE", "IMPORT", "EXPORT", "LOCK", "DATABASE",
             "TERMINATE", "STREAM", "FREE", "ANALYZE", "SHOW", "USING")
INICIOS_VALIDOS = ("MATCH", "OPTIONAL", "WITH", "UNWIND", "RETURN")


class ConsultaRecusada(ValueError):
    """A consulta gerada pelo LLM não passou na verificação de segurança."""


def validar_somente_leitura(cypher):
    """Garante que a consulta só lê o grafo e limita o tamanho do resultado.

    Os textos entre aspas são ignorados na verificação, para que um título como
    "Set It Up" não seja confundido com o comando SET. Devolve a consulta pronta
    para executar, com LIMIT acrescentado se faltar.
    """
    consulta = cypher.strip().rstrip(";").strip()
    if not consulta:
        raise ConsultaRecusada("consulta vazia")
    if ";" in re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "", consulta):
        raise ConsultaRecusada("apenas uma consulta por vez")
    sem_textos = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`", "''", consulta)
    sem_comentarios = re.sub(r"//[^\n]*|/\*.*?\*/", " ", sem_textos, flags=re.S)
    palavras = set(re.findall(r"[A-Za-z_]+", sem_comentarios.upper()))
    proibidas = sorted(palavras & set(PROIBIDAS))
    if proibidas:
        raise ConsultaRecusada(f"a consulta só pode ler o grafo (encontrado: {', '.join(proibidas)})")
    if not sem_comentarios.strip().upper().startswith(INICIOS_VALIDOS):
        raise ConsultaRecusada("a consulta deve começar com MATCH, OPTIONAL MATCH, WITH, UNWIND ou RETURN")
    if "LIMIT" not in palavras:
        consulta += f"\nLIMIT {LIMITE_LINHAS}"
    return consulta


def consultar_seguro(cypher, parametros=None):
    """Valida e executa uma consulta escrita pelo LLM (só leitura, resultado limitado)."""
    consulta = validar_somente_leitura(cypher)
    linhas, evidencias = consultar(consulta, parametros)
    return consulta, linhas[:LIMITE_LINHAS], evidencias


# --------------------------------------------------------------------------- dialeto
def sintaxe_menor_caminho(origem, destino, tipos, maximo):
    """Menor caminho entre dois nós, na sintaxe de cada banco."""
    tipos_txt = "|".join(tipos)
    if DIALETO == "memgraph":
        return (f"MATCH (a {{id: {origem}}}), (b {{id: {destino}}}) "
                f"MATCH p = (a)-[:{tipos_txt} *BFS ..{maximo}]-(b) RETURN p LIMIT 1")
    return (f"MATCH (a {{id: {origem}}}), (b {{id: {destino}}}) "
            f"MATCH p = shortestPath((a)-[:{tipos_txt}*..{maximo}]-(b)) RETURN p LIMIT 1")


def sintaxe_restricao_unica(rotulo):
    if DIALETO == "memgraph":
        return f"CREATE CONSTRAINT ON (n:{rotulo}) ASSERT n.id IS UNIQUE"
    return f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{rotulo}) REQUIRE n.id IS UNIQUE"


def sintaxe_indice(rotulo, propriedade):
    if DIALETO == "memgraph":
        return f"CREATE INDEX ON :{rotulo}({propriedade})"
    return f"CREATE INDEX IF NOT EXISTS FOR (n:{rotulo}) ON (n.{propriedade})"
