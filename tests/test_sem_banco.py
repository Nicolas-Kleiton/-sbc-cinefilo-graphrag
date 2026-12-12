"""Testes que rodam sem o Memgraph e sem chave de API.

    python -m pytest -q
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import assistente  # noqa: E402
import avaliar  # noqa: E402
import ferramentas  # noqa: E402
import grafo  # noqa: E402
import visualizacao  # noqa: E402


# --------------------------------------------------------------------------- trava de leitura
@pytest.mark.parametrize("consulta", [
    "MATCH (f:Filme) RETURN f.titulo",
    "MATCH (f:Filme) WHERE f.titulo = 'Set It Up' RETURN f",          # 'Set' dentro de texto
    "MATCH (f:Filme {titulo: 'Delete'}) RETURN f LIMIT 5",
    "OPTIONAL MATCH (p:Pessoa) RETURN count(p)",
    "WITH 1 AS x RETURN x",
    "MATCH (f:Filme)-[:DIRIGIDO_POR]->(p) RETURN p.nome, count(f) AS n ORDER BY n DESC",
])
def test_aceita_leitura(consulta):
    assert grafo.validar_somente_leitura(consulta)


@pytest.mark.parametrize("consulta", [
    "MATCH (n) DETACH DELETE n",
    "CREATE (:Filme {titulo: 'x'})",
    "MATCH (f:Filme) SET f.nota = 10 RETURN f",
    "MERGE (p:Pessoa {nome: 'x'})",
    "MATCH (f) RETURN f; MATCH (n) DELETE n",
    "CALL mg.procedures() YIELD name RETURN name",
    "DROP INDEX ON :Filme(busca)",
    "MATCH (f) REMOVE f.titulo RETURN f",
    "LOAD CSV FROM 'x' AS l RETURN l",
    "SHOW INDEX INFO",
    "",
])
def test_recusa_escrita(consulta):
    with pytest.raises(grafo.ConsultaRecusada):
        grafo.validar_somente_leitura(consulta)


def test_acrescenta_limit():
    assert grafo.validar_somente_leitura("MATCH (f:Filme) RETURN f").endswith(f"LIMIT {grafo.LIMITE_LINHAS}")
    assert grafo.validar_somente_leitura("MATCH (f:Filme) RETURN f LIMIT 3").endswith("LIMIT 3")


def test_normalizar():
    assert grafo.normalizar("Tropa de Elite 2: o Inimigo agora É Outro") == "tropa de elite 2 o inimigo agora e outro"
    assert grafo.normalizar("Bong Joon-ho") == "bong joon ho"


# --------------------------------------------------------------------------- avaliação
def test_acerto_lista_e_variantes():
    variantes = {"Interestelar": {"interestelar", "interstellar"}}
    assert avaliar.acerto("Recomendo Interstellar e Duna.", ["Interestelar", "Duna"], None, variantes) == 1.0
    assert avaliar.acerto("Só Duna.", ["Interestelar", "Duna"], None, variantes) == 0.5


def test_acerto_numero():
    assert avaliar.acerto("A base tem 8 filmes dele.", [8], "numero", {}) == 1.0
    assert avaliar.acerto("São oito filmes.", [8], "numero", {}) == 1.0
    assert avaliar.acerto("São 18 filmes.", [8], "numero", {}) == 0.0


# --------------------------------------------------------------------------- dados
def test_base_coerente():
    base = json.loads((RAIZ / "dados" / "base.json").read_text(encoding="utf-8"))
    filmes = {f["id"] for f in base["filmes"]}
    pessoas = {p["id"] for p in base["pessoas"]}
    assert len(filmes) >= 100
    for tipo in ("DIRIGIDO_POR", "ROTEIRIZADO_POR", "TEM_NO_ELENCO", "TRILHA_SONORA_DE"):
        for f, p in base["relacoes"][tipo]:
            assert f in filmes and p in pessoas, (tipo, f, p)
    curadoria = json.loads((RAIZ / "dados" / "curadoria.json").read_text(encoding="utf-8"))
    for inf in curadoria["influenciou"]:
        assert inf["de"] in pessoas and inf["para"] in pessoas and inf["evidencia"]
    assert set(curadoria["titulos_pt"]) <= filmes
    pessoas |= {p["id"] for p in curadoria["pessoas"]}
    for credito in curadoria["creditos"]:
        assert credito["filme"] in filmes and credito["pessoa"] in pessoas and credito["evidencia"]
        assert credito["tipo"] in base["relacoes"]


def test_perguntas_de_avaliacao_sao_leitura():
    perguntas = json.loads((RAIZ / "avaliacao" / "perguntas.json").read_text(encoding="utf-8"))["perguntas"]
    assert len(perguntas) >= 10
    assert {p["categoria"] for p in perguntas} == {"fato", "base"}
    for p in perguntas:
        grafo.validar_somente_leitura(p["gabarito_cypher"])
        assert p["categoria"] in ("fato", "base")


# --------------------------------------------------------------------------- ferramentas
def test_declaracoes_validas_para_o_gemini():
    from google.genai import types
    nomes = {d["name"] for d in ferramentas.DECLARACOES}
    assert nomes == set(ferramentas.FERRAMENTAS)
    for d in ferramentas.DECLARACOES:
        types.FunctionDeclaration(**d)


def test_ferramenta_desconhecida_vira_erro():
    assert "erro" in ferramentas.executar_ferramenta("apagar_tudo", {})["dados"]


def test_consulta_recusada_volta_para_o_llm():
    saida = ferramentas.consultar_cypher("MATCH (n) DETACH DELETE n")
    assert "recusada" in saida["dados"]["erro"]


def test_visualizacao():
    e = {"de": {"id": "Q1", "nome": "Interestelar", "rotulo": "Filme"}, "tipo": "DIRIGIDO_POR",
         "para": {"id": "Q2", "nome": "Christopher Nolan", "rotulo": "Pessoa"}}
    assert "Christopher Nolan" in visualizacao.html_do_grafo([e])
    assert visualizacao.texto_da_evidencia(e) == "Interestelar → dirigido por → Christopher Nolan"


def test_visualizacao_escura_sem_fundo_branco():
    e = {"de": {"id": "Q1", "nome": "Interestelar", "rotulo": "Filme"}, "tipo": "DIRIGIDO_POR",
         "para": {"id": "Q2", "nome": "Christopher Nolan", "rotulo": "Pessoa"}}
    pagina = visualizacao.html_do_grafo([e], escuro=True)
    assert "Christopher Nolan" in pagina
    assert visualizacao.FUNDO_ESCURO in pagina and visualizacao.CORES_ESCURO["Filme"] in pagina
    assert visualizacao.CORES_ESCURO["Pessoa"] in visualizacao.legenda_html(escuro=True)


# --------------------------------------------------------------------------- laço do agente
class ClienteFalso:
    """Imita o Gemini: na 1ª chamada pede uma ferramenta; na 2ª, responde em texto."""

    def __init__(self):
        self.chamadas = 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.chamadas += 1
        if self.chamadas == 1:
            chamada = SimpleNamespace(name="buscar", args={"nome": "Interestelar"})
            return SimpleNamespace(function_calls=[chamada], text=None,
                                   candidates=[SimpleNamespace(content=assistente.types.Content(
                                       role="model", parts=[assistente.types.Part(text="...")]))])
        # a resposta da ferramenta precisa ter chegado ao modelo
        assert contents[-1].parts[0].function_response.name == "buscar"
        return SimpleNamespace(function_calls=None, text="Interestelar está na base.", candidates=[])


def test_laco_do_agente(monkeypatch):
    falso = ClienteFalso()
    monkeypatch.setattr(assistente, "cliente", lambda: falso)
    monkeypatch.setattr(ferramentas, "FERRAMENTAS", {**ferramentas.FERRAMENTAS, "buscar": lambda nome, tipo=None: {
        "dados": {"encontrados": [{"id": "Q13417189", "nome": "Interestelar", "tipo": "Filme"}]},
        "evidencias": [{"de": {"id": "Q13417189", "nome": "Interestelar", "rotulo": "Filme"},
                        "tipo": "DIRIGIDO_POR", "para": {"id": "Q25191", "nome": "Christopher Nolan",
                                                         "rotulo": "Pessoa"}}]}})
    andamento = []
    saida = assistente.perguntar("Interestelar está na base?", ao_passo=andamento.append)
    assert saida["resposta"] == "Interestelar está na base."
    assert [p["ferramenta"] for p in andamento] == ["buscar"]  # a interface vê cada consulta
    assert [p["ferramenta"] for p in saida["passos"]] == ["buscar"]
    assert len(saida["evidencias"]) == 1


def test_diversificar_limita_filmes_do_mesmo_diretor(monkeypatch):
    monkeypatch.setattr(grafo, "executar", lambda *a, **k: [
        {"id": "a", "diretores": ["nolan"]}, {"id": "b", "diretores": ["nolan"]},
        {"id": "c", "diretores": ["nolan"]}, {"id": "d", "diretores": ["cuaron"]}])
    candidatos = [{"id": x} for x in "abcd"]
    assert [c["id"] for c in ferramentas._diversificar(candidatos, 3)] == ["a", "b", "d"]
    assert [c["id"] for c in ferramentas._diversificar(candidatos, 4)] == ["a", "b", "d", "c"]


def test_cota_diaria_nao_tenta_de_novo(monkeypatch):
    from google.genai import errors

    class Cliente:
        chamadas = 0

        class models:  # noqa: N801
            @staticmethod
            def generate_content(**_):
                Cliente.chamadas += 1
                raise errors.ClientError(429, {"error": {"message":
                    "Quota exceeded for metric: generate_content_free_tier_requests, "
                    "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier"}})

    with pytest.raises(assistente.CotaEsgotada):
        assistente._gerar(Cliente, [], None)
    assert Cliente.chamadas == 1


def test_avaliacao_continua_de_onde_parou(monkeypatch, tmp_path):
    perguntas = tmp_path / "perguntas.json"
    perguntas.write_text(json.dumps({"perguntas": [
        {"pergunta": f"P{i}", "categoria": "fato", "gabarito_cypher": "RETURN 1"} for i in range(3)]}),
        encoding="utf-8")
    monkeypatch.setattr(avaliar, "PERGUNTAS", perguntas)
    monkeypatch.setattr(avaliar, "SAIDA", tmp_path / "resultados.json")
    monkeypatch.setattr(avaliar, "RAIZ", tmp_path)
    monkeypatch.setattr(avaliar, "PAUSA", 0)
    monkeypatch.setattr(avaliar, "variantes_de_titulos", lambda: {})
    monkeypatch.setattr(avaliar.grafo, "executar", lambda *a, **k: [{"item": "Nolan"}])
    monkeypatch.setattr(sys, "argv", ["avaliar.py"])
    chamadas = {"n": 0}

    def perguntar(pergunta, historico=None):
        chamadas["n"] += 1
        if chamadas["n"] == 2:  # a cota acaba na 2ª pergunta
            raise assistente.CotaEsgotada("acabou")
        return {"resposta": "Nolan", "passos": [], "segundos": 0}

    monkeypatch.setattr(assistente, "perguntar", perguntar)
    monkeypatch.setattr(assistente, "perguntar_sem_grafo", lambda p: {"resposta": "?", "segundos": 0})
    avaliar.main()
    salvo = json.loads((tmp_path / "resultados.json").read_text(encoding="utf-8"))
    assert salvo["respondidas"] == 1 and salvo["total"] == 3
    avaliar.main()  # no dia seguinte: continua sem refazer a P0
    salvo = json.loads((tmp_path / "resultados.json").read_text(encoding="utf-8"))
    assert [r["pergunta"] for r in salvo["resultados"]] == ["P0", "P1", "P2"]
    assert chamadas["n"] == 4
    assert salvo["resumo"]["geral"]["com_grafo"] == 1.0


def test_avaliacao_sem_nenhuma_resposta_nao_grava(monkeypatch, tmp_path):
    """Se a cota acaba já na 1ª pergunta, não fica um arquivo vazio (que quebrava a interface)."""
    perguntas = tmp_path / "perguntas.json"
    perguntas.write_text(json.dumps({"perguntas": [
        {"pergunta": "P0", "categoria": "fato", "gabarito_cypher": "RETURN 1"}]}), encoding="utf-8")
    monkeypatch.setattr(avaliar, "PERGUNTAS", perguntas)
    monkeypatch.setattr(avaliar, "SAIDA", tmp_path / "resultados.json")
    monkeypatch.setattr(avaliar, "RAIZ", tmp_path)
    monkeypatch.setattr(avaliar, "variantes_de_titulos", lambda: {})
    monkeypatch.setattr(avaliar.grafo, "executar", lambda *a, **k: [{"item": "Nolan"}])
    monkeypatch.setattr(sys, "argv", ["avaliar.py"])

    def sem_cota(*_a, **_k):
        raise assistente.CotaEsgotada("acabou")

    monkeypatch.setattr(assistente, "perguntar", sem_cota)
    avaliar.main()
    assert not (tmp_path / "resultados.json").exists()


# --------------------------------------------------------------------------- textos explicativos
def test_texto_influencia_respeita_o_sentido():
    # Nolan e Cuarón ligados por uma influência em comum (Kubrick)
    assert ferramentas.texto_influencia([("Stanley Kubrick", "Christopher Nolan"),
                                         ("Stanley Kubrick", "Alfonso Cuarón")]) == \
        "influência: Stanley Kubrick influenciou Christopher Nolan e Alfonso Cuarón"
    # cadeia A -> B -> C
    assert ferramentas.texto_influencia([("A", "B"), ("B", "C")]) == "influência: A influenciou B; B influenciou C"


def test_motivos_repetidos_viram_um_so():
    motivos = {}
    ferramentas._anotar_motivo(motivos, ("DIRIGIDO_POR", "Q1"), "mesmo diretor: Nolan", "como em {}",
                               "Interestelar", 3.0)
    ferramentas._anotar_motivo(motivos, ("DIRIGIDO_POR", "Q1"), "mesmo diretor: Nolan", "como em {}",
                               "A Origem", 3.0)
    ferramentas._anotar_motivo(motivos, ("DO_GENERO", "Q2"), "mesmo gênero: Drama", "como em {}",
                               "Interestelar", 0.4)
    assert ferramentas.textos_dos_motivos(motivos) == [
        "mesmo diretor: Nolan (como em A Origem e Interestelar)",
        "mesmo gênero: Drama (como em Interestelar)"]


def test_passo_no_sentido_da_aresta():
    assert grafo.texto_do_passo("Stanley Kubrick", "INFLUENCIOU", "Christopher Nolan") == \
        "Stanley Kubrick —INFLUENCIOU→ Christopher Nolan"


# --------------------------------------------------------------------------- interface
def _grafo_conectado(monkeypatch):
    class Motorista:
        def verify_connectivity(self):
            pass

    monkeypatch.setattr(grafo, "driver", lambda: Motorista())
    monkeypatch.setattr(grafo, "executar", lambda c, p=None: [{"n": 0}] if "count(r)" in c else [])


def _app():
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_data.clear()  # o estado do grafo fica em cache entre execuções
    return AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30)


def test_interface_abre_na_tela_inicial(monkeypatch):
    _grafo_conectado(monkeypatch)
    at = _app()
    at.run()
    assert not at.exception
    assert any("O que vamos" in m.value for m in at.markdown)
    assert len([b for b in at.button if b.key and b.key.startswith("sugestao_")]) == 6


def test_interface_avisa_quando_a_cota_acaba(monkeypatch):
    _grafo_conectado(monkeypatch)

    def sem_cota(*args, **kwargs):
        raise assistente.CotaEsgotada("acabou")

    monkeypatch.setattr(assistente, "perguntar", sem_cota)
    at = _app()
    at.session_state["pergunta_pendente"] = "Quem dirigiu Bacurau?"
    at.run()
    assert not at.exception
    assert any("cota diária" in w.value for w in at.warning)


def test_interface_mostra_resposta_e_andamento(monkeypatch):
    _grafo_conectado(monkeypatch)
    passo = {"ferramenta": "detalhes_filme", "argumentos": {"filme": "Bacurau"}, "resultado": {}}

    def perguntar(pergunta, historico=None, ao_passo=None):
        ao_passo(passo)
        return {"resposta": "Bacurau foi dirigido por Kleber Mendonça Filho.", "passos": [passo],
                "evidencias": [], "segundos": 1.0}

    monkeypatch.setattr(assistente, "perguntar", perguntar)
    at = _app()
    at.session_state["pergunta_pendente"] = "Quem dirigiu Bacurau?"
    at.run()
    assert not at.exception
    assert any("Kleber Mendonça Filho" in m.value for m in at.markdown)
