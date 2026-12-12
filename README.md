# Cinéfilo: recomendação de filmes explicável com GraphRAG

Projeto Final de **Sistemas Baseados em Conhecimento** (UFPB, Prof. Daniel Faustino).
Integrantes: **Nicolas Kleiton da Silva Melo** e **Rodrigo Monteiro Fortes de Oliveira**.

O Cinéfilo é um sistema especialista em cinema. A pessoa pergunta em linguagem natural
("Gostei de Interestelar, o que mais devo ver?"), o sistema busca os fatos num **grafo de
conhecimento** e um **LLM** redige a resposta, citando o caminho do grafo que a justifica.
Na demonstração, a mesma pergunta pode ser feita ao mesmo LLM **sem** o grafo, para comparar.

---

## Como rodar

Pré-requisitos: **Python 3.10+** e **Docker Desktop** (para o Memgraph).

```bash
# 1. Dependências, num ambiente virtual (evita conflito com outros projetos)
python -m venv .venv
.venv\Scripts\activate          # no Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. Chave do Gemini (gratuita em https://aistudio.google.com/apikey)
cp .env.example .env        # no Windows: copy .env.example .env
#    abra o .env e preencha GEMINI_API_KEY=...

# 3. Banco de grafos (Memgraph + Memgraph Lab)
docker compose up -d

# 4. Carga do grafo (cerca de 10 segundos)
python src/carregar.py

# 5. Interface
streamlit run app.py        # abre em http://localhost:8501
```

O Memgraph Lab, para ver o grafo inteiro e rodar Cypher à mão, fica em http://localhost:3000.

### A interface

Quatro páginas, no menu do topo:

- **Conversar:** perguntas em linguagem natural. Enquanto o Cinéfilo pensa, a tela mostra cada
  consulta ao grafo; depois, em "Por que essa resposta?", aparecem o trecho do grafo, os fatos
  usados e as consultas feitas. A opção **Comparar com o LLM sem grafo**, na barra lateral, mostra
  a resposta do mesmo modelo sem o grafo, lado a lado.
- **Explorar:** ficha de um filme ou de uma pessoa, com o desenho do grafo e, para filmes,
  recomendações calculadas direto no grafo. Não usa o LLM, então não gasta cota.
- **Avaliação:** o resultado de `python src/avaliar.py`, com as respostas lado a lado.
- **Como funciona:** a arquitetura, a base, as regras e as fontes, para quem chega agora.

Se a cota diária do Gemini acabar, a conversa avisa e a página Explorar continua funcionando.

Outros comandos:

| Comando | O que faz |
|---|---|
| `Cinefilo_GraphRAG.ipynb` | Notebook da apresentação: grafo, regras, ferramentas, GraphRAG, comparação e avaliação. Guarda as respostas do Gemini em `avaliacao/respostas_notebook.json` para não gastar cota de novo |
| `python src/assistente.py "sua pergunta"` | Pergunta pelo terminal e mostra as ferramentas usadas |
| `python src/avaliar.py` | Roda a avaliação (com grafo × sem grafo) e grava `avaliacao/resultados.json`; se a cota acabar, a próxima execução continua de onde parou |
| `python src/avaliar.py 3` | Avalia só as próximas 3 perguntas que faltam |
| `python src/avaliar.py --do-zero` | Descarta os resultados anteriores e recomeça |
| `python -m pytest -q` | Testes que não precisam do banco nem da chave |
| `python src/coletar_dados.py` | Baixa de novo os dados das fontes públicas (só para atualizar ou ampliar a base) |

---

## Arquitetura

```
 Pergunta em linguagem natural
            │
            ▼
 ┌─────────────────────────┐   esquema do grafo + 6 ferramentas
 │  LLM (Gemini)           │◄──────────────────────────────────┐
 │  entende a pergunta e   │                                   │
 │  escolhe a ferramenta   │── chamada de ferramenta ──┐       │
 └─────────────────────────┘                           ▼       │
            ▲                              ┌───────────────────┴──┐
            │  fatos + caminhos            │ Código Python        │
            └──────────────────────────────│ (src/ferramentas.py) │
                                           │ executa no grafo     │
 Resposta em português,                    └──────────┬───────────┘
 com o caminho no grafo                               │ Cypher
 que justifica cada fato                              ▼
                                           ┌──────────────────────┐
                                           │ Memgraph (grafo)     │
                                           └──────────────────────┘
```

É um laço **ReAct com uso de ferramentas** (aula 8): o LLM pode consultar o grafo várias
vezes antes de responder (até 8 passos). Segue o princípio de que **as operações
determinísticas ficam no código** (buscas, cálculo das recomendações, execução das
consultas) e **ao modelo cabem a interpretação da pergunta e a redação da resposta**.

### As ferramentas (`src/ferramentas.py`)

| Ferramenta | Para quê |
|---|---|
| `buscar` | Encontra filmes, pessoas, gêneros, temas, estúdios e prêmios pelo nome (sem acento, em português, inglês ou no idioma original) |
| `detalhes_filme` | Ficha completa de um filme |
| `filmografia` | Trabalhos, prêmios, influências e parcerias de uma pessoa |
| `recomendar` | Recomendação explicável (ver abaixo) |
| `conexao` | Menor caminho entre dois filmes ou pessoas (ex.: Kubrick → Jordan Peele) |
| `consultar_cypher` | **Text-to-Cypher**: o LLM escreve uma consulta para perguntas abertas (contagens, rankings, filtros, várias etapas) |

### Recomendação explicável

A ferramenta `recomendar` soma **regras explícitas**. Cada regra que dispara vira um motivo
que o sistema mostra ao usuário:

| Regra | Peso |
|---|---|
| mesmo diretor | 3,0 |
| mesma série (continuação ou filme anterior) | 2,5 |
| mesmo roteirista | 2,0 |
| mesmo tema (ex.: inteligência artificial) | 2,0 × raridade |
| diretores ligados por influência (direta ou em comum, até dois passos) | 2,0 |
| mesmo ator ou atriz | 1,5 |
| mesmo compositor | 1,0 |
| mesmo gênero | 1,0 × raridade |
| mesma produtora | 0,5 × raridade |

A **raridade** funciona como no TF-IDF: ter "Drama" em comum (gênero de 87 filmes) diz pouco;
ter "viagem no tempo" em comum diz muito. Para a lista não ficar óbvia, entram no máximo
**dois filmes do mesmo diretor**. A pessoa também pode filtrar por duração, gênero
(incluindo os subgêneros), ano e filmes brasileiros.

### Segurança (guardrails)

As consultas escritas pelo LLM passam por `grafo.validar_somente_leitura` antes de rodar:

- só são aceitas consultas que começam com `MATCH`, `OPTIONAL MATCH`, `WITH`, `UNWIND` ou `RETURN`;
- qualquer comando de escrita ou administração (`CREATE`, `MERGE`, `DELETE`, `SET`, `REMOVE`,
  `DROP`, `CALL`, `LOAD CSV`...) é recusado, mesmo escondido no meio da consulta; textos entre
  aspas são ignorados na verificação, para não confundir um título com um comando;
- apenas uma consulta por vez, e no máximo 50 linhas no resultado.

Se a consulta é recusada ou dá erro, a mensagem volta para o LLM, que corrige e tenta de novo.

---

## Modelagem do conhecimento

### Esquema

```
(:Filme)-[:DIRIGIDO_POR]->(:Pessoa)            (:Filme)-[:PRODUZIDO_POR]->(:Estudio)
(:Filme)-[:ROTEIRIZADO_POR]->(:Pessoa)         (:Filme)-[:DO_GENERO]->(:Genero)
(:Filme)-[:TEM_NO_ELENCO]->(:Pessoa)           (:Filme)-[:TRATA_DE]->(:Tema)
(:Filme)-[:TRILHA_SONORA_DE]->(:Pessoa)        (:Filme)-[:SEQUENCIA_DE]->(:Filme)
(:Filme)-[:GANHOU {ano}]->(:Premio)            (:Pessoa)-[:GANHOU {ano}]->(:Premio)
(:Pessoa)-[:INFLUENCIOU {fonte, evidencia}]->(:Pessoa)
(:Genero)-[:SUBGENERO_DE]->(:Genero)
(:Pessoa)-[:PARCERIA_RECORRENTE {filmes, titulos, inferido}]->(:Pessoa)   ← inferida
```

Propriedades principais: `Filme {titulo, titulo_original, titulo_en, ano, duracao, nota_imdb,
votos_imdb, paises}`, `Pessoa {nome, nascimento, nacionalidades}`, `Premio {nome, cerimonia}`.
Todo nó tem `id` (o identificador do Wikidata, com restrição de unicidade) e `busca` (o nome
normalizado, com índice, para encontrar "cidade de deus" ou "Bong Joon ho").

### Regras de inferência (`src/carregar.py`, função `inferir`)

O grafo não só guarda fatos: ele deriva conhecimento novo.

- **R1, papéis:** quem dirigiu um filme recebe o rótulo `:Diretor`; quem atuou, `:Ator`;
  quem roteirizou, `:Roteirista`; quem compôs, `:Compositor`.
- **R2, parceria recorrente:** um diretor e um profissional que trabalharam juntos em pelo
  menos dois filmes ganham a aresta `PARCERIA_RECORRENTE` (ex.: Christopher Nolan e Hans Zimmer).
- **R3, gênero herdado:** um filme de um subgênero também conta para o gênero acima dele,
  percorrendo `SUBGENERO_DE` na consulta (usado no filtro de gênero da recomendação).
- **R4, ligação por influência:** dois diretores estão ligados se um influenciou o outro ou se
  estão a dois passos de `INFLUENCIOU`, em qualquer sentido: uma cadeia (A → B → C) ou uma
  influência em comum (Kubrick influenciou Nolan e também Cuarón, então Nolan e Cuarón estão
  ligados). Na base atual, as ligações em dois passos entre diretores são todas do segundo tipo.
  A recomendação usa essa regra, e o motivo mostra as arestas no sentido real
  ("influência: Stanley Kubrick influenciou Christopher Nolan e Alfonso Cuarón").

### A base

| | Quantidade |
|---|---|
| Filmes | 116 (23 brasileiros) |
| Pessoas | 862 |
| Gêneros / temas / produtoras / prêmios | 109 / 264 / 98 / 43 |
| Relacionamentos | 3.171 |

A seleção de filmes (`dados/selecao_filmes.csv`) amplia os 17 filmes do Mini-Projeto 4 com
filmografias completas de alguns diretores (Nolan, Villeneuve, Kubrick, Bong Joon-ho, Kleber
Mendonça Filho), clássicos, animações, ficção científica e **filmes brasileiros**. Os brasileiros
são menos conhecidos internacionalmente, e é justamente sobre eles que um LLM sozinho mais erra.

### Fontes dos dados

- **Wikidata** (query.wikidata.org), dados de uso livre (CC0): títulos, anos, durações,
  países, gêneros, temas, equipe, elenco, produtoras, prêmios, sequências e influências.
- **IMDb Non-Commercial Datasets** (datasets.imdbws.com, arquivo `title.ratings`): nota e
  número de votos, cruzados pelo código do IMDb que o Wikidata guarda. Uso acadêmico.
- **Curadoria própria** (`dados/curadoria.json`): seis influências entre diretores, cada uma
  com a evidência que a justifica; créditos que faltavam (Juliano Dornelles, codiretor e
  corroteirista de Bacurau); uma sequência que faltava (Duna → Duna: Parte Dois); e os
  títulos usados no Brasil quando o Wikidata só tinha o título original.

Os dados já vêm prontos em `dados/base.json` (coletados em 10/12/2026). O script
`src/coletar_dados.py` refaz a coleta do zero.

---

## Avaliação

`avaliacao/perguntas.json` tem 10 perguntas. O **gabarito de cada uma é uma consulta Cypher**
no próprio grafo. O script `src/avaliar.py` faz cada pergunta ao Cinéfilo e ao mesmo LLM sem o
grafo e mede a fração dos itens do gabarito que aparece em cada resposta.

- **fato** (6 perguntas): perguntas gerais sobre cinema, justas para os dois sistemas
  (ex.: "Quem dirigiu Cinema, Aspirinas e Urubus?").
- **base** (4 perguntas): perguntas sobre o acervo do Cinéfilo (ex.: "Quantos filmes
  brasileiros há na base?"). O LLM sozinho não tem como saber o acervo, então essa categoria
  mostra o que só o grafo responde, e não deve ser lida como "o LLM erra".

Os resultados aparecem na página **Avaliação** da interface.

---

## Estrutura

```
app.py                     interface Streamlit (conversar, explorar, avaliação, como funciona)
assets/                    logo do Cinéfilo
.streamlit/config.toml     tema visual da interface
Cinefilo_GraphRAG.ipynb    notebook da apresentação, com as saídas salvas
src/
  coletar_dados.py         coleta no Wikidata e no IMDb → dados/base.json
  carregar.py              carga no Memgraph + regras de inferência + conferência
  grafo.py                 conexão, conversão dos resultados e trava de leitura
  ferramentas.py           as 6 ferramentas, o esquema e a recomendação explicável
  assistente.py            laço ReAct com o Gemini e o modo "LLM sozinho"
  visualizacao.py          desenho do trecho do grafo usado na resposta
  avaliar.py               avaliação com grafo × sem grafo
dados/
  selecao_filmes.csv       os filmes escolhidos (com o id do Wikidata)
  base.json                os dados coletados
  curadoria.json           fatos acrescentados à mão
avaliacao/perguntas.json   perguntas com gabarito em Cypher
tests/test_sem_banco.py    testes sem banco e sem chave
docker-compose.yml         Memgraph 3.14 + Memgraph Lab
```

---

## Limitações

- A base cobre 116 filmes e, de cada um, os 8 atores mais conhecidos. O que não está na base,
  o sistema diz que não sabe.
- Os filmes brasileiros quase não têm equipe em comum com os internacionais. Por isso a
  ferramenta `conexao` às vezes não encontra ligação (por exemplo, entre Cidade de Deus e
  Interestelar), e as recomendações a partir de um filme brasileiro tendem a trazer outros
  brasileiros.
- Os dados do Wikidata são colaborativos e podem ter lacunas (por exemplo, alguns filmes
  brasileiros não têm trilha sonora registrada).
- As influências do Wikidata são esparsas e às vezes curiosas (atores influenciando atores);
  por isso as influências entre diretores usadas nas recomendações foram curadas à mão.
- O Text-to-Cypher pode gerar consultas erradas; a trava impede danos ao grafo, e o LLM
  recebe o erro para corrigir, mas uma consulta válida e mal formulada ainda pode trazer
  uma resposta incompleta. As ferramentas prontas reduzem esse risco nas perguntas mais comuns.
- O plano gratuito do Gemini limita as chamadas por minuto e por dia, e cada pergunta usa
  de 2 a 6 chamadas (uma por consulta ao grafo). Quando a cota diária acaba, o sistema avisa
  em vez de insistir, e a avaliação (cerca de 40 chamadas) pode ser feita em partes,
  continuando de onde parou. Por isso a avaliação tem só 10 perguntas.

## Licença

[MIT](LICENSE)
