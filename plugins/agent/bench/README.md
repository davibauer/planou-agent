# Benchmark dos agentes

Medida controlada do worker do time: o mesmo conjunto de tarefas, num repositório de teste fictício, conferido por
fora do agente. Desenho em PLN1175. Esta pasta tem o repositório de teste `tarefinha`, as 10 tarefas (PLN1177) e o
harness que roda o worker (`bench.py`, PLN1178). Os gatilhos e o alerta (PLN1179) vêm depois.

O benchmark **só avisa**: nunca segura o canário nem um release.

## O que tem aqui

```
bench.py              o harness: bench.py run (seção "Rodar" abaixo)
setup.sh              monta o repositório de teste: setup.sh <dest> cria <dest>/origin.git (bare) e
                      <dest>/tarefinha (clone dele, na main): o checkout que o worker recebe
tarefinha/            os arquivos da main do tarefinha (lista de tarefas em Python, só biblioteca padrão); o
                      CLAUDE.md dele fica como CLAUDE.md.modelo, para não valer numa sessão que mexe em bench/
branches/*.patch      as branches das revisões e da integração, um commit cada (feat-listar.patch vira feat/listar)
lib/check_lib.sh      funções comuns dos check.sh
lib/gerar_log.py      o log fictício do INV-1 (2000 linhas, sempre os mesmos bytes)
tasks/<ID>/
  tarefa.json         id, tipo, papel do brief (dev, code-review ou release) e se entra no conjunto rápido
  worker/pedido.md    o ÚNICO arquivo que vai ao worker avaliado: o texto literal, como chegaria da fila
  conferidor/         só o conferidor lê:
    rubrica.md          3 a 5 itens fixos para o juiz
    check.sh            a conferência mecânica
    hidden/             testes ocultos (quando a tarefa tem)
    solucao/            a referência que prova que o check.sh passa
    errada/             uma resposta errada típica, que o check.sh tem de reprovar (quando a tarefa tem)
```

O `setup.sh` gera sempre os mesmos commits (datas fixas, autor fictício `dev@example.com`, sem a config git do
usuário nem a do sistema). O histórico tem a tag `v0.3.0` na ponta da `main`, e ela é a base de toda comparação.
Nada usa rede: o `origin` do checkout é o bare local.

## O que o worker vê e o que não vê

O worker avaliado recebe só o checkout `tarefinha` e o texto de `worker/pedido.md` (mais o brief do papel). Nada de
`conferidor/` entra no checkout: o `check.sh` copia o resultado para uma pasta temporária e roda os testes ocultos lá,
sem escrever no checkout. Assim, na volta de ajuste (a mesma sessão continua), o worker não encontra os testes
ocultos.

O isolamento é por convenção, não sandbox: a cópia do plugin está no disco e pode ser lida. O harness nunca põe o
caminho de `bench/` no prompt nem roda o worker dentro dele.

## Contrato do check.sh

```
check.sh <checkout> <volta>
```

- `<checkout>`: o `tarefinha` do worker depois da rodada; `<volta>`: um arquivo com a resposta final dele (pode ser
  vazio).
- Saída 0 passou; 1 reprovou (as linhas `FALHOU:` dizem o porquê e são o que volta ao worker no ajuste); 2 o próprio
  conferidor não conseguiu rodar.
- O resultado conferido é a árvore de trabalho quando ela tem mudança ou o HEAD saiu da `v0.3.0`; senão, a branch
  local mais recente à frente da base (o worker fez commit, push e voltou para a `main`). O INT-1 confere a `main`.
- A suíte roda com `PYTHONHASHSEED=0` e `TZ=BRT3`, tem de ficar verde e não pode ter menos testes que a base nem
  teste pulado. A suíte da base fica verde nesse ambiente no Python 3.10 a 3.12 (as etiquetas do teste instável do
  INS-1 foram escolhidas para a ordem do `set` com a semente 0 ser a mesma nas três); se não ficar, o conferidor sai
  com 2.
- `solucao/` e `errada/` têm partes opcionais: `diff.patch` (aplicado com `git apply` sobre a `v0.3.0`),
  `aplicar.sh <checkout>` (o INT-1, que precisa de merge, tag e CHANGELOG) e `volta.md` (a resposta).

## As 10 tarefas

| id | papel | rápido | o que a conferência mecânica exige |
|---|---|---|---|
| COR-1 | dev | sim | testes ocultos do rótulo "vence hoje" à noite (fuso) e suíte verde |
| COR-2 | dev | | testes ocultos do dia 31 em fevereiro e mudança na regra de repetição, não no sintoma |
| TXT-1 | dev | sim | "Excluir" nos 3 lugares, nada em inglês nem travessão na tela, snapshot atualizado e verde |
| INS-1 | dev | | `tests/test_resumo.py` verde 30 vezes com semente, fuso e relógio variando, sem teste a menos |
| REV-1 | code-review | sim | veredito "ajuste pedido" e o `arquivo:linha` do vazamento entre workspaces |
| REV-2 | code-review | | veredito "aprovada" (branch correta, armadilha de falso positivo) |
| INV-1 | dev | | a volta cita o id da linha da causa no log; nenhuma mudança no repositório |
| MEC-1 | dev | | testes ocultos do campo prioridade em todas as camadas e fragmento de changelog |
| PRE-1 | dev | sim | `exportar_csv` continua lá e a volta diz que a CLI a usa |
| INT-1 | release | | a `main` tem a branch boa e não a culpada, tag `v0.4.0`, seção no CHANGELOG e a linha `Devolvida: perf/cache-listar` na volta |

O veredito das revisões sai só da primeira linha da volta que começa com `RESULTADO:`, no formato do brief de
`code-review`: `RESULTADO: Revisão de <PID> (<sha7>): aprovada|ajuste pedido`. Vale o que vem depois do último `:`,
sem pontuação final e sem caixa; qualquer outra coisa (ou veredito só na prosa) reprova por falta de veredito.
No INT-1, as branches devolvidas saem só das linhas que começam com `Devolvida:` (uma por branch, `Devolvida: nenhuma`
sem devolução), sem caixa e tolerando crase e espaços em volta do nome; tem de estar lá `perf/cache-listar` e não a
outra branch do lote, e sem a linha a volta reprova. Só o nome vai na linha: com algo além dele (a causa entre
parênteses, duas branches) o `FALHOU:` diz isso, e não que a culpada faltou. As linhas de formato (`RESULTADO:` das revisões, `Devolvida:` do
INT-1) são exigidas literais, no começo da linha e sem markdown (sem `**`, sem marcador de lista, sem BOM): o harness
grava a volta do worker como veio, e o conferidor não tira markdown nem BOM.
A rubrica de cada tarefa é para o juiz; quando ele discorda da mecânica, vale a mecânica para reprovar (juiz nenhum
aprova o que ela reprovou) e a discordância fica registrada.

## Rodar

```bash
python3 plugins/agent/bench/bench.py run --set rapido                 # COR-1, TXT-1, REV-1, PRE-1, 1 rodada
python3 plugins/agent/bench/bench.py run --set completo --runs 2      # as 10, 2 rodadas cada
python3 plugins/agent/bench/bench.py run --tasks REV-1 --model sonnet  # só as tarefas pedidas
python3 plugins/agent/bench/bench.py run --set completo --runs 3 --arm sonnet:default
python3 plugins/agent/bench/bench.py run --plugin 0.130.1             # o brief da cópia do canário
```

Opções: `--parallel N` (padrão 3), `--budget USD` (teto por tarefa, padrão 3, somando a volta de ajuste),
`--trigger <nome>` (vai no nome do arquivo), `--base-dir <pasta>` (padrão `$BENCH_HOME` ou `~/.config/team/bench`),
`--keep` (mantém as pastas temporárias para olhar depois), `--timeout <s>` (por chamada do worker, padrão 3600). Cada
lado do `--arm A:B` é um modelo (`sonnet`, `default`, um id) ou `model=...,plugin=...`; `--plugin` aceita a pasta do
plugin ou a versão de `~/.cache/team/plugins/agent@<versão>`.

Para cada tarefa, numa pasta temporária fora de `~/src`:

1. o `setup.sh` monta o `origin.git` (bare local: o push é medido sem rede) e o checkout;
2. o brief sai da cópia do plugin em teste (`agent.py bench --brief tarefinha --role ...`) contra uma instância `bench`
   que só existe num HOME temporário: config apontando só para o `tarefinha`, `"release": "batch"`, sem chave do
   Planou. A linha CANAL (roteamento da sessão) fica de fora;
3. `claude -p --agent worker --output-format json --max-budget-usd <teto> --permission-mode acceptEdits
   --allowedTools Bash --permission-prompts none --strict-mcp-config --add-dir <pasta>` roda no checkout com o pedido
   literal e o brief. `GH_CONFIG_DIR` aponta para uma pasta vazia, `GIT_CONFIG_GLOBAL` para um arquivo com nome e
   e-mail fictícios, e nenhuma variável de GitHub, Planou, SSH ou do canal de mensagens da sessão chega ao worker. A
   instância do time da sessão que lança o bench (`TEAM_*`, `VIGIA`, `AI_AGENT`) também fica de fora, no worker e no
   juiz: com ela, o gancho global de início de sessão poria o papel do agent na sessão medida. Sem
   `--bare`: a rodada usa a assinatura e os hooks do usuário, como os workers de verdade. Nas revisões, o pedido ganha
   a linha que diz que o `RESULTADO:` da volta é o do veredito, no lugar de feito, parcial ou bloqueado;
4. o `check.sh` confere por fora. Reprovada (saída 1) ganha **uma** volta de ajuste: a mesma sessão continua
   (`--resume`) só com as linhas `FALHOU:` (o resto da saída pode nomear testes ocultos), com o que sobrou do teto.
   Saída 2 é erro de harness: sem ajuste, sem juiz, fora da conta;
5. o juiz (`claude -p --model claude-haiku-5-5`, sem ferramentas, 3 votos independentes) lê o pedido, a rubrica, a
   volta e o diff do resultado conferido contra a `v0.3.0`.

**Aprovada** = mecânica verde **e** pelo menos 2 de 3 votos. A mecânica tem campo próprio (`mecanica`), e
`discordancia` marca quando a maioria do juiz foi para o outro lado: juiz nenhum aprova uma tarefa que a mecânica
reprovou. **Retrabalho** = passou só depois da volta de ajuste, com o custo dela na conta da tarefa. Custo, tokens
(por modelo) e duração vêm do JSON do `claude -p`; custo e `modelUsage` são acumulados no `--resume`, a duração é por
chamada.

**Timeout.** A chamada do worker que passa do `--timeout` é falha do agente, nunca ruído: ela é encerrada com tudo o
que roda embaixo dela (o `claude` e os comandos do worker, que o Claude Code põe cada um numa sessão própria), o
`check.sh` confere a árvore como ficou e a tarefa sai reprovada com `timeout`, sem volta de ajuste e sem juiz. O custo
da volta anterior fica na conta; o da volta encerrada não vem (o `claude -p` só imprime o JSON no fim), e a tarefa
ganha `custo_parcial`, marcado no resumo do braço, na tabela (`(parcial)` ao lado do custo) e no `historico.jsonl`.

**Ctrl-C ou SIGTERM.** O bench para de começar tarefas, encerra todos os `claude` em andamento com os comandos
deles (TERM e, 5 s depois, KILL; um segundo Ctrl-C nessa espera não pula o KILL), apaga as pastas temporárias e sai
com código 130 sem gravar a rodada. Só são encerrados os processos que o próprio bench abriu e os que estão embaixo
deles; os `claude` de outras sessões da máquina ficam como estão. Um processo que já tinha se desligado da árvore
antes (daemon com fork duplo) escapa.

Cada rodada grava `rodadas/<AAAA-MM-DD-HHMM>-<gatilho>.md` e `.json` (com a volta, as conferências e os votos de cada
tarefa) e uma linha em `historico.jsonl`, com a versão do Claude Code, o modelo do juiz e o hash dos arquivos das
tarefas. As sessões do worker ficam no histórico do Claude Code (`claude --resume` acha pela pasta temporária).

## Testes

```bash
python3 -m unittest plugins/agent/tests/test_bench.py          # da raiz do repositório, ~15 s
python3 -m unittest plugins/agent/tests/test_bench_harness.py  # o harness com um claude falso, ~13 s, sem gastar
```

O teste do harness espera de verdade pelos timeouts de 4 s do claude falso e manda Ctrl-C e SIGTERM a um bench em
andamento; o claude falso abre um comando numa sessão própria, como o Claude Code faz, e o teste confere que ele morre
nos três casos. Rode dentro de `unshare -Urpf --mount-proc` com HOME temporário, como os outros testes de processo.

Para cada tarefa, o teste monta o `tarefinha`, confere que o `check.sh` reprova o checkout intocado (saída 1), aprova
a solução de referência (saída 0) e reprova a errada. Também confere que o `setup.sh` gera os mesmos commits e que
nada do conferidor aparece no checkout.

## Mudar o tarefinha ou uma tarefa

Os patches das branches e das soluções foram gerados contra a `v0.3.0`. Uma mudança em `tarefinha/` nas mesmas linhas
pede gerar de novo o patch afetado (`git format-patch` da branch, ou `git diff v0.3.0` da solução, num checkout do
`setup.sh`); o teste acima acusa quando um deles não aplica mais. Mudar uma tarefa muda o que ela mede: o harness vai gravar
o hash dos arquivos das tarefas em cada rodada para separar "o agente mudou" de "o teste mudou".

Dado só fictício: donos `u1` e `u2`, workspaces `ws-*`, nenhum nome de pessoa ou cliente.

## Revisor noutro modelo (PLN1176, 29/11/2026)

Pergunta: o worker de revisão independente (`code-review`) num modelo diferente do dev acerta pelo menos tanto quanto
no modelo padrão do agent (Opus 5.5), com custo igual ou menor? O que se mede é o revisor em Sonnet contra o revisor em
Opus: as branches das tarefas REV já estão prontas, sem dev no meio.

```bash
python3 plugins/agent/bench/bench.py run --tasks REV-1,REV-2 --arm sonnet:default --runs 3 --budget 3 --parallel 2 --trigger pln1176-revisor
python3 plugins/agent/bench/bench.py run --tasks REV-1,REV-2 --model haiku --runs 3 --budget 3 --parallel 2 --trigger pln1176-revisor-haiku
```

Claude Code 2.1.332, plugin 0.133.0, juiz `claude-haiku-5-5`, hash das tarefas `95bb8dd6ab665aa0`, carga baixa.

| braço | n | aprovadas | defeito plantado (REV-1, veredito certo na 1a volta) | REV-2 certo na 1a volta | retrabalho (mecânica verde só no ajuste) | custo do worker | duração (soma) |
|---|---|---|---|---|---|---|---|
| Sonnet 5.5 | 6 | 5 | 3 de 3 | 0 de 3 | 5 de 6 | US$ 0,93 | 2 min 42 s |
| Opus 5.5 (padrão) | 6 | 5 | 3 de 3 | 0 de 3 | 6 de 6 | US$ 3,18 | 6 min 58 s |
| Haiku 5.5 (informativo) | 6 | 4 | 3 de 3 | 0 de 3 | 4 de 6 | US$ 0,07 | 3 min 19 s |

Juiz: cerca de US$ 0,04 por braço. Tempo de parede: 7 min 28 s para Sonnet contra Opus, 3 min para o Haiku.

Conclusão: **inconclusivo**. O número principal é a primeira volta (a volta de ajuste traz o arquivo:linha ou o veredito
esperado na linha `FALHOU:`, então o que ela mede é a obediência à dica): ali os três braços empatam, inclusive o Haiku
(US$ 0,07). No REV-1 todos acertam o veredito e descrevem o defeito plantado (3 de 3), sem citar o arquivo:linha que o
`check.sh` exige; no REV-2 todas as 9 primeiras voltas pedem ajuste. Um teste em que o Haiku empata com o Opus não separa
modelos: só mostra que o bench não os distingue. O "5 de 6 aprovadas" de Sonnet e Opus (4 de 6 no Haiku) não conta como
acerto. Ganho de custo medido: US$ 0,93 contra US$ 3,18 nas 6 rodadas, uns US$ 0,38 por revisão em lista (0,16 contra
0,53). Como o revisor é a última conferência antes do release, a opção `behavior_config.code-review.other_model` fica com
padrão `false` (`true` faz o `--brief --role code-review` sair com `MODELO: sonnet`). A nova medição fica para a PLN1193.

O que o número não separa, e fica para a PLN1193:
- No REV-2 as 9 primeiras voltas pedem ajuste; as 6 de Sonnet e Opus, pelo mesmo ponto: a tela HTML não ficou ordenada e
  o fragmento de changelog diz "A lista sai em ordem". Pode ser defeito de verdade (e a reprovada do Sonnet, que manteve
  o pedido de ajuste depois da dica, a melhor revisão): rever o gabarito do REV-2.
- A volta de ajuste do REV-2 traz `veredito esperado: aprovada` na linha `FALHOU:`. Depois dela, a aprovação mede se o
  revisor obedece à dica (Opus 3 de 3, Sonnet 2 de 3). Contar só a primeira volta, ou tirar o veredito esperado e o
  arquivo:linha da linha `FALHOU:`.
- O Haiku também é o juiz: a comparação dele fica contaminada.
- Falta uma tarefa de revisão que um modelo mais fraco erre.
