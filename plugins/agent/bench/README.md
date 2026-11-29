# Benchmark dos agentes

Medida controlada do worker do time: o mesmo conjunto de tarefas, num repositório de teste fictício, conferido por
fora do agente. Desenho em PLN1175. Esta pasta é a parte 1: o repositório de teste `tarefinha` e as 10 tarefas. O
harness que roda o worker (`bench.py`, PLN1178) e os gatilhos (PLN1179) vêm depois.

O benchmark **só avisa**: nunca segura o canário nem um release.

## O que tem aqui

```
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
outra branch do lote, e sem a linha a volta reprova. As linhas de formato (`RESULTADO:` das revisões, `Devolvida:` do
INT-1) são exigidas literais, no começo da linha e sem markdown (sem `**`, sem marcador de lista, sem BOM): o harness
da PLN1178 vai gravar a volta do worker como veio, e o conferidor não tira markdown nem BOM.
A rubrica de cada tarefa é para o juiz; a mecânica decide sozinha quando o juiz discorda.

## Testes

```bash
python3 -m unittest plugins/agent/tests/test_bench.py      # da raiz do repositório, ~15 s
```

Para cada tarefa, o teste monta o `tarefinha`, confere que o `check.sh` reprova o checkout intocado (saída 1), aprova
a solução de referência (saída 0) e reprova a errada. Também confere que o `setup.sh` gera os mesmos commits e que
nada do conferidor aparece no checkout.

## Mudar o tarefinha ou uma tarefa

Os patches das branches e das soluções foram gerados contra a `v0.3.0`. Uma mudança em `tarefinha/` nas mesmas linhas
pede gerar de novo o patch afetado (`git format-patch` da branch, ou `git diff v0.3.0` da solução, num checkout do
`setup.sh`); o teste acima acusa quando um deles não aplica mais. Mudar uma tarefa muda o que ela mede: o harness vai gravar
o hash dos arquivos das tarefas em cada rodada para separar "o agente mudou" de "o teste mudou".

Dado só fictício: donos `u1` e `u2`, workspaces `ws-*`, nenhum nome de pessoa ou cliente.
