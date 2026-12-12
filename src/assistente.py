"""O assistente Cinéfilo: GraphRAG com Gemini e o grafo no Memgraph.

Fluxo (ReAct com uso de ferramentas, como na aula 8):
  1. a pergunta vai ao LLM junto com o esquema do grafo e a lista de ferramentas;
  2. o LLM decide qual ferramenta chamar (busca, ficha, recomendação, caminho ou
     uma consulta Cypher que ele mesmo escreve);
  3. o código executa a ferramenta no grafo e devolve o resultado ao LLM;
  4. os passos 2 e 3 se repetem até o LLM ter os fatos de que precisa;
  5. o LLM redige a resposta usando só esses fatos e citando os caminhos do grafo.

Também há o modo "LLM sozinho", sem acesso ao grafo, usado na comparação.
"""
import json
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

import ferramentas

load_dotenv()

MODELO = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
MAX_PASSOS = 8

INSTRUCOES = f"""Você é o Cinéfilo, um assistente especialista em cinema que responde em português do Brasil.

Seu conhecimento vem de um grafo de conhecimento sobre filmes, consultado pelas ferramentas.
Regras:
1. Antes de responder, consulte o grafo com as ferramentas. Nunca responda de memória.
2. Use apenas os fatos devolvidos pelas ferramentas. Se a informação não estiver na base,
   diga claramente que ela não consta na base do Cinéfilo, em vez de supor.
3. Para pedidos de recomendação ou sugestão, use a ferramenta recomendar.
4. Para fichas de filmes e trabalhos de pessoas, prefira detalhes_filme e filmografia.
5. Para contagens, rankings, filtros e perguntas que ligam várias informações, escreva uma
   consulta Cypher de leitura com consultar_cypher, seguindo exatamente o esquema abaixo.
   Se a consulta der erro ou voltar vazia, corrija e tente de novo (no máximo duas vezes).
   Use busca por texto normalizado (minúsculas, sem acento) com a propriedade 'busca'.
   Sempre que possível, nomeie o padrão como caminho e devolva-o junto, para que a resposta
   mostre o trecho do grafo usado. Exemplo:
     MATCH p = (f:Filme)-[:DIRIGIDO_POR]->(d:Pessoa) WHERE d.busca CONTAINS 'nolan'
     RETURN f.titulo AS filme, p
6. Use o menor número possível de consultas. Quando uma ferramenta já tiver respondido à
   pergunta, responda em seguida: não repita nem "confirme" o resultado com outra consulta.
7. Explique o porquê de cada recomendação ou conclusão citando o caminho no grafo, no formato
   "Filme → dirigido por → Pessoa". Seja direto: use listas curtas quando houver vários itens.
8. Não mostre ids (como Q12345) nem nomes de ferramentas na resposta final.

Esquema do grafo:
{ferramentas.ESQUEMA}"""

INSTRUCOES_SEM_GRAFO = ("Você é um assistente especialista em cinema. Responda em português do Brasil, "
                        "de forma direta, com o que você sabe.")


def cliente():
    if not os.getenv("GEMINI_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Defina GEMINI_API_KEY no arquivo .env (veja .env.example).")
    return genai.Client()


class CotaEsgotada(RuntimeError):
    """A cota diária da API acabou: não adianta tentar de novo agora."""


def _cota_diaria(erro):
    texto = str(erro).lower()
    return "perday" in texto.replace(" ", "").replace("_", "") or "per day" in texto


def _gerar(cli, conteudos, config, tentativas=3):
    """Chama o modelo. Se a cota POR MINUTO estourar, espera e tenta de novo;
    se a cota DIÁRIA acabou, desiste na hora, com uma mensagem clara."""
    for i in range(tentativas):
        try:
            return cli.models.generate_content(model=MODELO, contents=conteudos, config=config)
        except errors.APIError as erro:
            codigo = getattr(erro, "code", None)
            if codigo == 429 and _cota_diaria(erro):
                raise CotaEsgotada(f"A cota diária do modelo {MODELO} acabou. Troque GEMINI_MODEL "
                                   "no .env, use outra chave ou aguarde a cota renovar.") from erro
            if codigo in (429, 500, 503) and i < tentativas - 1:
                time.sleep(10 * (i + 1))
                continue
            raise


def _resumir(resultado, limite=4000):
    """Resultado da ferramenta em JSON compacto para o LLM (sem as evidências)."""
    texto = json.dumps(resultado["dados"], ensure_ascii=False, default=str)
    return texto if len(texto) <= limite else texto[:limite] + "... (resultado truncado)"


def perguntar(pergunta, historico=None, ao_passo=None):
    """Responde com GraphRAG. Devolve um dict com resposta, passos e evidências.

    historico: lista de pares (pergunta, resposta) anteriores, para perguntas de
    continuação como "e qual deles é o mais curto?".
    ao_passo: função opcional chamada a cada consulta ao grafo, para a interface
    mostrar o andamento enquanto a resposta não fica pronta.
    """
    cli = cliente()
    config = types.GenerateContentConfig(
        system_instruction=INSTRUCOES,
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d)
                                                 for d in ferramentas.DECLARACOES])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    conteudos = []
    for p, r in (historico or [])[-3:]:
        conteudos.append(types.Content(role="user", parts=[types.Part(text=p)]))
        conteudos.append(types.Content(role="model", parts=[types.Part(text=r)]))
    conteudos.append(types.Content(role="user", parts=[types.Part(text=pergunta)]))

    passos, evidencias = [], []
    inicio = time.time()
    for _ in range(MAX_PASSOS):
        resposta = _gerar(cli, conteudos, config)
        chamadas = resposta.function_calls or []
        if not chamadas:
            return {"resposta": resposta.text or "(sem resposta)", "passos": passos,
                    "evidencias": _sem_repetir(evidencias), "segundos": round(time.time() - inicio, 1)}
        conteudos.append(resposta.candidates[0].content)  # preserva as assinaturas de raciocínio
        partes = []
        for chamada in chamadas:
            argumentos = dict(chamada.args or {})
            resultado = ferramentas.executar_ferramenta(chamada.name, argumentos)
            evidencias += resultado["evidencias"]
            passos.append({"ferramenta": chamada.name, "argumentos": argumentos,
                           "resultado": resultado["dados"]})
            if ao_passo:
                ao_passo(passos[-1])
            partes.append(types.Part.from_function_response(
                name=chamada.name, response={"resultado": _resumir(resultado)}))
        conteudos.append(types.Content(role="user", parts=partes))
    return {"resposta": "Não consegui concluir a resposta com os passos disponíveis. "
                        "Tente reformular a pergunta.",
            "passos": passos, "evidencias": _sem_repetir(evidencias),
            "segundos": round(time.time() - inicio, 1)}


def perguntar_sem_grafo(pergunta):
    """O mesmo modelo, sem ferramentas: responde só com o que aprendeu no treino."""
    cli = cliente()
    inicio = time.time()
    resposta = _gerar(cli, [types.Content(role="user", parts=[types.Part(text=pergunta)])],
                      types.GenerateContentConfig(system_instruction=INSTRUCOES_SEM_GRAFO))
    return {"resposta": resposta.text or "(sem resposta)", "segundos": round(time.time() - inicio, 1)}


def _sem_repetir(evidencias):
    vistas, unicas = set(), []
    for e in evidencias:
        chave = (e["de"]["id"], e["tipo"], e["para"]["id"])
        if chave not in vistas:
            vistas.add(chave)
            unicas.append(e)
    return unicas


if __name__ == "__main__":
    import sys
    pergunta = " ".join(sys.argv[1:]) or "Gostei de Interestelar. O que mais devo ver, e por quê?"
    saida = perguntar(pergunta)
    for passo in saida["passos"]:
        print(f"[{passo['ferramenta']}] {json.dumps(passo['argumentos'], ensure_ascii=False)}")
    print("\n" + saida["resposta"])
