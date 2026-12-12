"""Avalia o Cinéfilo (com o grafo) contra o mesmo LLM sem o grafo.

Para cada pergunta de avaliacao/perguntas.json:
  1. o gabarito é obtido por uma consulta Cypher no grafo (a resposta certa);
  2. a pergunta é feita aos dois sistemas;
  3. o acerto é a fração dos itens do gabarito que aparecem na resposta
     (nomes e títulos comparados sem acento e sem maiúsculas; para filmes, vale
     também o título original ou em inglês).

Os resultados vão para avaliacao/resultados.json e aparecem na aba "Avaliação"
da interface. Uso:

    python src/avaliar.py            # avalia as perguntas que faltam
    python src/avaliar.py 5          # avalia só as próximas 5 que faltam
    python src/avaliar.py --do-zero  # descarta os resultados anteriores e recomeça

Os resultados são gravados depois de cada pergunta. Se a cota diária do Gemini
acabar no meio, o progresso fica guardado e a próxima execução continua de onde parou.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistente  # noqa: E402
import grafo  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PERGUNTAS = RAIZ / "avaliacao" / "perguntas.json"
SAIDA = RAIZ / "avaliacao" / "resultados.json"
PAUSA = 4  # segundos entre chamadas, para respeitar a cota gratuita da API

NUMEROS = {0: "zero", 1: "um", 2: "dois", 3: "tres", 4: "quatro", 5: "cinco", 6: "seis",
           7: "sete", 8: "oito", 9: "nove", 10: "dez", 11: "onze", 12: "doze", 13: "treze",
           14: "catorze", 15: "quinze", 16: "dezesseis", 17: "dezessete", 18: "dezoito",
           19: "dezenove", 20: "vinte", 21: "vinte e um", 22: "vinte e dois", 23: "vinte e tres",
           24: "vinte e quatro", 25: "vinte e cinco"}


def variantes_de_titulos():
    """Para cada título, as outras formas aceitas (original, inglês, antes dos dois-pontos)."""
    variantes = {}
    for l in grafo.executar("MATCH (f:Filme) RETURN f.titulo AS t, f.titulo_original AS o, f.titulo_en AS e"):
        formas = {x for x in (l["t"], l["o"], l["e"]) if x}
        formas |= {x.split(":")[0] for x in formas if ":" in x and len(x.split(":")[0]) > 6}
        variantes[l["t"]] = {grafo.normalizar(x) for x in formas}
    return variantes


def contem(texto, item, variantes):
    alvo = grafo.normalizar(texto)
    formas = variantes.get(item, {grafo.normalizar(item)})
    return any(re.search(rf"\b{re.escape(f)}\b", alvo) for f in formas if f)


def acerto(resposta, gabarito, tipo, variantes):
    if not gabarito:
        return 1.0
    if tipo == "numero":
        n = int(gabarito[0])
        alvo = grafo.normalizar(resposta)
        return 1.0 if re.search(rf"\b{n}\b", alvo) or re.search(rf"\b{NUMEROS.get(n, '#')}\b", alvo) else 0.0
    return sum(contem(resposta, str(item), variantes) for item in gabarito) / len(gabarito)


def resumir(resultados):
    resumo = {}
    for categoria in ("fato", "base", "geral"):
        itens = [r for r in resultados if categoria == "geral" or r["categoria"] == categoria]
        if itens:
            resumo[categoria] = {
                "perguntas": len(itens),
                "com_grafo": sum(r["com_grafo"]["acerto"] for r in itens) / len(itens),
                "sem_grafo": sum(r["sem_grafo"]["acerto"] for r in itens) / len(itens)}
    return resumo


def gravar(resultados, total):
    """Grava o progresso. Chamado depois de cada pergunta, para nada se perder."""
    SAIDA.write_text(json.dumps({"modelo": assistente.MODELO, "respondidas": len(resultados),
                                 "total": total, "resumo": resumir(resultados),
                                 "resultados": resultados}, ensure_ascii=False, indent=1),
                     encoding="utf-8")


def main():
    argumentos = [a for a in sys.argv[1:] if not a.startswith("--")]
    perguntas = json.loads(PERGUNTAS.read_text(encoding="utf-8"))["perguntas"]
    textos = {p["pergunta"] for p in perguntas}

    # Retoma de onde parou: as perguntas já respondidas (e ainda existentes) são mantidas
    resultados = []
    if SAIDA.exists() and "--do-zero" not in sys.argv:
        anteriores = json.loads(SAIDA.read_text(encoding="utf-8"))
        if anteriores.get("modelo") == assistente.MODELO:
            resultados = [r for r in anteriores["resultados"] if r["pergunta"] in textos]
    feitas = {r["pergunta"] for r in resultados}
    pendentes = [p for p in perguntas if p["pergunta"] not in feitas]
    if argumentos:
        pendentes = pendentes[:int(argumentos[0])]
    print(f"{len(feitas)} de {len(perguntas)} perguntas já avaliadas; "
          f"{len(pendentes)} para avaliar agora.\n")

    variantes = variantes_de_titulos()
    for p in pendentes:
        gabarito = [l["item"] for l in grafo.executar(p["gabarito_cypher"])]
        print(f"[{len(resultados) + 1}/{len(perguntas)}] {p['pergunta']}\n    gabarito: {gabarito}")
        try:
            com = assistente.perguntar(p["pergunta"])
            time.sleep(PAUSA)
            sem = assistente.perguntar_sem_grafo(p["pergunta"])
            time.sleep(PAUSA)
        except assistente.CotaEsgotada as erro:
            print(f"\n{erro}\nProgresso guardado: {len(resultados)} de {len(perguntas)} perguntas. "
                  "Rode o mesmo comando depois que a cota renovar para continuar.")
            break
        r = {"pergunta": p["pergunta"], "categoria": p["categoria"], "gabarito": gabarito,
             "com_grafo": {"resposta": com["resposta"],
                           "acerto": acerto(com["resposta"], gabarito, p.get("tipo"), variantes),
                           "ferramentas": [s["ferramenta"] for s in com["passos"]],
                           "segundos": com["segundos"]},
             "sem_grafo": {"resposta": sem["resposta"],
                           "acerto": acerto(sem["resposta"], gabarito, p.get("tipo"), variantes),
                           "segundos": sem["segundos"]}}
        print(f"    com grafo: {r['com_grafo']['acerto']:.0%}   sem grafo: {r['sem_grafo']['acerto']:.0%}")
        resultados.append(r)
        gravar(resultados, len(perguntas))

    if not resultados:
        print("\nNenhuma pergunta avaliada; nada foi gravado.")
        return

    # mantém a ordem do arquivo de perguntas
    ordem = {p["pergunta"]: i for i, p in enumerate(perguntas)}
    resultados.sort(key=lambda r: ordem[r["pergunta"]])
    gravar(resultados, len(perguntas))
    print(f"\nAvaliadas: {len(resultados)} de {len(perguntas)} perguntas. Resumo (acerto médio):")
    for categoria, v in resumir(resultados).items():
        print(f"  {categoria:<6} ({v['perguntas']:>2} perguntas)  com grafo: {v['com_grafo']:.0%}"
              f"   sem grafo: {v['sem_grafo']:.0%}")
    print(f"\nResultados gravados em {SAIDA.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
