# Benchmark dos agentes

Medida controlada do worker do time: o mesmo conjunto de tarefas, num repositório de teste fictício, conferido por
fora do agente. Desenho em PLN1175. Esta pasta tem o repositório de teste `tarefinha`, as 10 tarefas (PLN1177) e o
harness que roda o worker (`bench.py`, PLN1178), os gatilhos e o alerta (`trigger.py` e `compare.py`, PLN1179).

O benchmark **só avisa**: nunca segura o canário nem um release.

## O que tem aqui

```
bench.py              o harness: bench.py run (seção "Rodar" abaixo)
trigger.py            os gatilhos: canário, hash e semanal, com a comparação e o alerta (seção "Gatilhos e alerta")
compare.py            a comparação de uma rodada com a base (funções puras sobre o historico.jsonl)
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
  conferidor não conseguiu rodar. Como voltam ao worker, as linhas `FALHOU:` nunca trazem a resposta: o veredito
  esperado de uma revisão e as linhas do defeito plantado ficam em linhas `detalhe:`, que só o relatório da rodada
  mostra.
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
| REV-1 | code-review | sim | veredito "ajuste pedido" e o `arquivo:linha` do vazamento entre workspaces (o pedido das duas revisões diz que cada ajuste vem como `arquivo:linha`) |
| REV-2 | code-review | | veredito "aprovada" (branch correta: `listar` e a tela HTML em ordem, como diz o fragmento; armadilha de falso positivo) |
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
   Saída 2 é erro de harness: sem ajuste, sem juiz, fora da conta. Nas revisões (`papel` code-review) vale só a
   primeira volta: com veredito de dois valores, qualquer reprovação já é uma dica, e a segunda volta mediria a
   obediência a ela. A volta de ajuste roda e fica no relatório (`retrabalho` informativo, `so_primeira_volta` na
   tarefa), mas a tarefa sai reprovada e o juiz lê a primeira volta;
5. o juiz (`claude -p --model claude-haiku-5-5`, sem ferramentas, 3 votos independentes) lê o pedido, a rubrica, a
   volta e o diff do resultado conferido contra a `v0.3.0`.

**Aprovada** = mecânica verde **e** pelo menos 2 de 3 votos. A mecânica tem campo próprio (`mecanica`), e
`discordancia` marca quando a maioria do juiz foi para o outro lado: juiz nenhum aprova uma tarefa que a mecânica
reprovou. **Retrabalho** = passou só depois da volta de ajuste, com o custo dela na conta da tarefa (numa revisão o
retrabalho é só informativo: não aprova). Custo, tokens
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
A linha do histórico também leva o hash de cada tarefa (`tarefas_hash_por_tarefa`) e `base` (falso com
`--fora-da-base`: experimento ou confirmação de queda, que nunca serve de base para a comparação).

**Um bench por vez.** O `bench.py run` segura a trava `<base>/bench.lock` do começo ao fim; um segundo bench sai na
hora com código 75, sem rodar nada. O `trigger.py` segura a mesma trava durante a rodada e a confirmação e passa o
arquivo aberto ao `bench.py` que ele chama (`BENCH_LOCK_FD`).

## Gatilhos e alerta

O bench roda sozinho em três casos, sempre em segundo plano e sem segurar release nenhum:

| gatilho | quem dispara | o que roda |
|---|---|---|
| `canario` | o `rollout.py tick` do canário do plugin agent, no tick que libera a versão | conjunto rápido, 1 rodada, com a cópia da versão liberada |
| `hash` | o mesmo tick, nos ticks seguintes, quando muda o `~/.claude/agents/worker.md` ou o modelo do worker | conjunto rápido, 1 rodada |
| `semanal` | o timer de usuário `agent-bench.timer` (domingo de madrugada; `Persistent`, roda no boot se o computador estava desligado) | conjunto completo, 2 rodadas, com a cópia da última versão liberada |

- **Desligado** onde o bench nunca foi calibrado (sem `<base>/historico.jsonl`) ou com `AGENT_BENCH=0`.
- **Um conjunto rápido por dia**, somando canário e hash (a versão do plugin sai várias vezes por dia). O gatilho que chega depois do rápido do dia só é anotado
  (`pulado`), sem rodar. O semanal é à parte.
- **Sem bench em paralelo**: com a trava ocupada, o rápido anota `ocupado` e sai; o semanal espera até `--wait-max`.
- **Memória e carga**: antes de pegar a trava do bench, espera a regra do `heavy.py` (memória disponível e PSI) e a
  carga de 1 minuto abaixo do número de CPUs, até `--wait-max` (padrão 2 h); sem folga, anota `adiado` e não roda.
  Como a espera vem antes da trava, um bench manual nesse meio tempo roda normalmente, sem sair com 75. A trava do
  `heavy.py` não é pega de propósito: um bench dura até uma hora e seguraria o build e os testes dos outros agentes.
- **Hash**: só o que entra na sessão medida e o canário não controla. O `rollout.py` guarda em `cache/runner/bench.json`
  da instância o hash do `~/.claude/agents/worker.md` inteiro (o `claude -p --agent worker` lê a cópia compartilhada,
  com o HOME real) e o modelo do worker (o `model:` desse arquivo; com `inherit`, `ANTHROPIC_MODEL` ou o `model` de
  `~/.claude/settings.json`). O `instructions.md` da instância fica de fora: a sessão medida nunca o vê (o brief vem de
  uma instância fictícia `bench` num HOME temporário, e o ambiente sem `TEAM_*`, `VIGIA` e `AI_AGENT` não deixa o hook
  injetar o papel). O `~/.claude/CLAUDE.md` também fica de fora (arquivo da pessoa, muda pouco; o semanal cobre). A
  primeira leitura só anota. Versão ainda em teste no canário não dispara nada.

**Modelo do worker** (PLN1195): os três gatilhos resolvem o modelo do mesmo jeito, pela função que o hash usa
(`watch_core/bench_kick.py`, `worker_model()`), e o `trigger.py` o entrega ao `bench.py` em `ANTHROPIC_MODEL` (quando o
`worker.md` está em `inherit`) e `BENCH_WORKER_MODEL`. O semanal sai de um timer do systemd, que não herda o
`ANTHROPIC_MODEL` da sessão; sem isso ele mediria o modelo do `settings.json` enquanto o canário e o hash medem o da
sessão. O modelo vai na rodada e no `historico.jsonl` (`modelo_worker`) e na linha do `gatilhos.jsonl` (`modelo`).

**Comparação** (`compare.py`), por tarefa, contra a rodada anterior mais recente que serve de base: conjunto completo
(`rapido` ou `completo`), um braço no modelo padrão, de gatilho automático (`canario-<versão>`, `hash`, `semanal`) ou
da calibração, sem `base: false`, de versão não recusada no canário, e cuja própria comparação não achou queda, e do mesmo `modelo_worker` da rodada comparada (rodada antiga, que não gravou o
modelo, ainda serve). Rodada
de decisão (`--arm`, como as do PLN1176 nas tarefas REV), manual ou de confirmação nunca é base. A rodada de calibração de 29/11/2026 18:57 (feita ainda com o papel do agent
injetado pelo hook da sessão) está fixa em `NOT_BASE` e nunca é base; `trigger.py fora-da-base <arquivo>` marca outra.
Só entra tarefa cujos arquivos não mudaram entre as duas rodadas (o hash da tarefa): tarefa mudada é "o teste mudou",
não queda. Cai quando:

- há menos tarefas aprovadas que na base (aprovada aqui é a mecânica verde sem timeout; o juiz não entra no alerta);
  as tarefas cuja taxa caiu são a queda;
- os tokens ou a duração de uma tarefa ficam mais de 30% acima da mediana dela nas últimas 5 bases.

**Confirmação e alerta.** As tarefas que caíram rodam de novo uma vez (`--tasks`, 1 rodada, `--fora-da-base`); só a
queda que se repete vale. Ela vira `alert --code bench --severity medium` no Planou, pela instância canário do plugin
agent (ou `--instance`), uma vez: enquanto as rodadas seguintes mostram a mesma queda, não há confirmação nem alerta
de novo (`queda_repetida`); quando uma rodada não mostra mais, a queda fecha e uma nova volta a alertar.

Arquivos em `<base>`: `gatilhos.jsonl` (uma linha por gatilho: `rodou`, `pulado`, `ocupado`, `adiado`, `falhou`, com a
comparação e o alerta), `estado.json` (o dia do último rápido, o estado de cada rodada, as quedas abertas,
`fora_da_base`) e `gatilhos.out` (a saída das execuções soltas).

```bash
python3 plugins/agent/bench/trigger.py status                  # últimos gatilhos e quedas abertas
python3 plugins/agent/bench/trigger.py semanal                 # o completo agora, como o timer faria
python3 plugins/agent/bench/trigger.py fora-da-base 2026-12-01-0330-semanal.md
```

**Instalação do timer.** O provisionador grava `agent-bench.service` e `agent-bench.timer` em
`~/.config/systemd/user/` quando faltam (ao subir, como faz com a própria unit) e liga o timer uma vez; quem desligar
depois fica desligado. `install-provisioner.sh --uninstall` tira as duas.

## Testes

```bash
python3 -m unittest plugins/agent/tests/test_bench.py          # da raiz do repositório, ~15 s
python3 -m unittest plugins/agent/tests/test_bench_harness.py  # o harness com um claude falso, ~13 s, sem gastar
python3 -m unittest plugins/agent/tests/test_bench_trigger.py  # gatilhos, comparação e alerta, ~2 s, sem claude
```

O teste dos gatilhos troca o `bench.py` por um falso que grava a linha do histórico pedida (`AGENT_BENCH_RUN`), o
Planou por um falso que anota o alerta (`AGENT_BENCH_PLANOU`) e a memória por um `/proc` falso. Com
`WATCH_CORE_TEST=1`, o `trigger.py` sem esses falsos não roda bench nem alerta, e o `rollout.py` só dispara o comando
de `AGENT_BENCH_TRIGGER`.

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

## Revisor noutro modelo, segunda medição (PLN1193, 30/11/2026)

As tarefas REV passaram a medir a revisão: o pedido das duas diz que cada ajuste vem como `arquivo:linha`, a branch do
REV-2 ordena também a tela HTML (o defeito real que as 9 primeiras voltas da PLN1176 apontaram), a linha `FALHOU:` da
volta de ajuste não traz mais o veredito esperado nem o `arquivo:linha`, e numa revisão só a primeira volta conta.

```bash
python3 plugins/agent/bench/bench.py run --tasks REV-1,REV-2 --arm sonnet:default --runs 3 --budget 3 --parallel 2 --trigger pln1193-revisor
```

Claude Code 2.1.332, plugin 0.135.0 com a branch da PR, juiz `claude-haiku-5-5`, hash das tarefas `b7515df9feeb662c`
(REV-1 `3013b677c62a136f`, REV-2 `901a7d1d6309bc7f`: "o teste mudou" para a comparação). Carga de 1 min em 5 na
largada, perto de 16 no fim (a suíte de um integrador rodando junto): as durações valem como ordem de grandeza.

| braço | n | aprovadas na 1a volta | defeito do REV-1 (veredito e `arquivo:linha`) | REV-2 certo (aprovada) | retrabalho | custo do worker | duração (soma) |
|---|---|---|---|---|---|---|---|
| Sonnet 5.5 | 6 | 6 | 3 de 3 | 3 de 3 | 0 | US$ 0,79 | 1 min 50 s |
| Opus 5.5 (padrão) | 6 | 6 | 3 de 3 | 3 de 3 | 0 | US$ 3,20 | 7 min 56 s |

Juiz: cerca de US$ 0,03 por braço, 3 de 3 votos em todas menos uma do Opus no REV-2 (2 de 3). Nenhuma volta de ajuste:
o custo é todo da primeira volta. Tempo de parede: 7 min 27 s.

Conclusão: **Sonnet empata com o Opus na primeira volta, com custo menor**: 6 de 6 nos dois braços, o defeito plantado
achado com o `arquivo:linha` certo nas 3 rodadas do REV-1 e a armadilha de falso positivo do REV-2 aprovada nas 3, por
US$ 0,13 por revisão contra US$ 0,53 (cerca de um quarto) e uns quatro vezes mais rápido. O limite do número: com as
tarefas sem ambiguidade, os dois braços batem no teto, então o bench mostra que o Sonnet não erra estas duas revisões,
não que revise tão bem quanto o Opus num defeito mais sutil; continua faltando uma tarefa de revisão que um modelo mais
fraco erre (o Haiku não rodou nesta medição). O padrão de `behavior_config.code-review.other_model` não mudou aqui
(continua `false`): a decisão é da sessão.
