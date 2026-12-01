---
name: code-review
description: "Revisa a PR antes do release e aprova ou devolve com o que precisa mudar. Sempre ativa na instância que a liga em \"behaviors\"."
title: Revisão de código
summary: Revisa a PR antes do release e aprova ou devolve com o que precisa mudar.
layer: skill
kind: always
---
# code-review: revisão independente antes do release

**Sob demanda (`planou.all_roles`, PLN0368).** Numa instância com `"all_roles": true` no bloco `planou`, este comportamento não precisa estar em `behaviors` e não é lido em toda sessão: o `--load` o lista como `sob demanda` e a sessão lê este arquivo quando a linha `-- FILA` traz `papel da coluna <coluna>: ...` com ele; o worker leva o bloco de `$A --brief <repo> --role code-review`.

O agente revisor é dono de uma coluna do projeto no Planou (ex.: "Revisão de código", "Ao terminar, vai para" o estado
de release). O dev passa a tarefa para essa coluna quando a PR está aberta com os testes; a tarefa chega na fila do
revisor como qualquer outra (`task-queue`) e ele confere a entrega com um contexto que não é o do dev. Vale com
`task-queue` ligado. `PL` é o do `task-queue`; `S` é a pasta da skill.

**Autonomia fixa do revisor:** lê, confere e comenta. Nunca escreve código, nunca faz commit ou push numa branch, nunca
faz merge, nunca roda deploy, nunca aprova pelo botão do GitHub no lugar da pessoa. Achou o conserto: descreve no
pedido de ajuste; quem conserta é o dev.

Opções em `behavior_config.code-review`:
- `max_diff_lines`: acima disso (linhas somadas e tiradas) o diff é grande demais para uma revisão só (padrão 600).
  Não é reprovação automática: é um ponto do parecer (pedir para dividir, ou dizer por que não dá).
- `terms_file` (opção de comando: só se edita no computador, nunca pela aba Papel do Planou): arquivo **privado**, fora de qualquer repositório, com os nomes que não podem aparecer num repositório
  público (clientes, pessoas), um por linha. Sem ele, a checagem de nome é só a leitura do revisor.
- `public_repos`: formato antigo da lista de repositórios públicos (caminho de `repos` ou `dono/nome`); continua
  valendo. O novo é `"public": true` na entrada de `repos`. `python3 $S/scripts/agent.py <instância> --public-repos`
  lista os dois juntos, sem repetir (nome, caminho e `dono/nome` do `origin`). Neles, nome de cliente ou de pessoa, dado
  real em fixture e captura com dado real reprovam.
- `require_tests`: `true` (padrão) = mudança de código sem teste que a prove é ponto de ajuste.
- `pr_comment`: `true` (padrão) = o parecer vai como comentário na PR (`gh pr comment`), que é o registro que fica; o
  comentário na PR precisa estar em `can` da instância.
- `other_model`: `false` (padrão) = a sessão escolhe o modelo do revisor como no dev. `true` = o worker de revisão roda
  num modelo diferente do dev (PLN1176): o `--brief --role code-review` sem `--model` sai com `MODELO: sonnet` (o dev
  roda no modelo padrão do agent), e a linha `CANAL` leva o mesmo modelo. Se o dev daquela entrega rodou em `sonnet`, a
  sessão passa `--model default` ao brief do revisor; ela sabe disso só quando foi ela que escolheu o `MODELO` do brief
  do dev (a sessão do dev e a do revisor são a mesma instância); numa instância de revisor separada ela não sabe, e
  fica em `sonnet`. Desligada por padrão: o benchmark (`bench/README.md`, seção "Revisor noutro modelo") ficou
  inconclusivo, porque nas tarefas de revisão os três modelos testados deram o mesmo resultado na primeira volta; nova
  medição na PLN1193.

## Tarefa liberada na coluna do revisor

1. `$PL fila ver`: título, descrição (o pedido e o critério de pronto), autonomia da tarefa. `$PL fila started <PID>
   --estimate-h <H>` (uma revisão leva pouco: 0.3 a 1 h).
2. **Achar a PR.** Desde o Planou 0.43.0 o handoff do dev leva a PR: ela vem na própria linha da fila
   (`-- FILA LIBERADA <PID>: ... com a PR: <link>`) e em `pr_url` de `$PL fila ver`. Com ela, não procurar pelo PID.
   Sem PR (release em lote), a linha diz quem passou, a coluna e a nota da passagem, que é a branch
   (`-- FILA LIBERADA <PID>: ... -> passada por <função> <dev> para a coluna <coluna>; nota: <branch>`; em `fila ver`,
   `handed_off_by.note`, desde o PLN0106). Com a branch na nota, revisar a branch contra a `main`, sem procurar.
   Só quando não vier nem PR nem nota (Planou antigo, tarefa que a pessoa passou direto):
   - um link `.../pull/N` na descrição ou na origem da tarefa;
   - senão, em cada repositório de `repos`, com o `env` da ferramenta `gh` de `tools`:
     `gh pr list -R <dono/nome> --state open --search "<PID> in:title" --json number,url,headRefName,baseRefName`
     (o dev põe o PID no título da PR);
   - senão, a branch pelo nome (o dev põe o PID nele): `git -C <path> ls-remote --heads origin | grep -i <pid>`. Sem
     PR (ex.: release em lote, que integra a branch direto), a revisão é da branch contra a `main`, e o parecer vai
     só na nota e na sessão.
   Nenhuma ou mais de uma: não adivinhar. `printf '%s' "Não achei a PR de <PID>: qual é?" | $PL fila blocked <PID> --note -`.
3. **Ler a entrega**, sem mexer na cópia de trabalho de ninguém:
   - `gh pr view <N> --json title,body,files,additions,deletions,headRefOid,commits` e `gh pr diff <N>` (em partes, com
     `sed -n`, nunca o diff inteiro de uma vez);
   - `git -C <path> fetch origin <branch>` e as checagens mecânicas:
     `python3 $S/scripts/review_check.py --repo <path> --base origin/<base> --head origin/<branch> --max-lines
     <max_diff_lines> [--terms-file <terms_file>] [--no-require-tests]`. Cada linha `SEGREDO?`, `NOME?`, `RISCO?` é um
     lugar para olhar, não um veredito; o valor nunca é impresso;
   - os testes: o que mudou nos arquivos de teste e o placar registrado (checks da PR com `gh pr checks <N>`, ou o
     comentário com o placar da CI local). Não roda suíte. Dúvida sobre um teste: rodar só aquele arquivo numa worktree
     própria destacada (`git worktree add --detach <worktrees>/review-<pid> origin/<branch>`), sem editar nada, e
     remover a worktree no fim;
   - as capturas: anexos da tarefa e imagens da PR, quando a entrega muda tela.
4. **Critérios** (todos, nesta ordem):
   1. **Pedido atendido**: cada ponto do pedido e do critério de pronto tem onde está no diff. Faltou um: ajuste.
   2. **Testes que provam**: o comportamento novo tem teste que falharia sem ele; o placar está verde. Teste que só
      exercita sem conferir nada não conta.
   3. **Segurança**: segredo no código, em log ou em fixture; injeção (SQL, shell, HTML, caminho de arquivo);
      permissão (rota sem autorização, escopo, dado de outro dono); teste que toca o `~/.config` real.
   4. **Dado de cliente** em repositório público (`--public-repos`): nome de cliente ou de pessoa, id real, captura com dado real.
      Sempre reprova, mesmo com o resto perfeito.
   5. **Legibilidade**: nomes, comentário que explica o porquê, código morto, duplicação óbvia, convenções do arquivo
      `rules` do repositório.
   6. **Tamanho**: acima de `max_diff_lines`, ou misturando assuntos que não se tocam: pedir para dividir (ou dizer por
      que aceita).
   Estilo que o linter pega e gosto pessoal não são motivo de ajuste: vão como sugestão opcional, no fim.
5. **Parecer**, curto, em pt-BR, com o commit revisado (`headRefOid`, 7 caracteres):
   ```
   Revisão de <PID> (<sha7>): aprovada | ajuste pedido
   Conferi: pedido x diff, testes (<placar>), segurança, dado de cliente, legibilidade, tamanho (+A -D).
   Ajustes: 1. <arquivo:linha> <o quê e por quê> ...        (só quando devolve)
   Sugestões opcionais: ...                                  (se houver)
   ```
   Com `pr_comment`: `gh pr comment <N> -R <dono/nome> --body-file <arquivo>` (o comentário é o registro; a nota do
   Planou some no handoff). Nunca `gh pr review --approve` nem `--request-changes`: a conta que abre a PR é a mesma e o
   GitHub recusa; e aprovar a PR é da pessoa.

## Aprovar

`$PL fila done <PID> --note "revisão aprovada (<sha7>): <uma linha do que conferiu>"`. O revisor é dono da coluna com
próximo estado, então o `done` vira handoff: a tarefa vai para o estado de release e para o dono dele (`PASSOU: <PID> foi
para <estado> (<quem>)`). Contar ao usuário em uma linha: tarefa, PR, "passou para o release". Se a coluna não tiver
próximo, o `done` conclui a tarefa: isso é erro de configuração do projeto; avisar o usuário.

## Devolver com pedido de ajuste

O revisor devolve direto ao dev que passou a tarefa (Planou 0.43.0, rota `POST /v1/agent/tasks/{id}/request-changes`),
sem passar pela pessoa:
1. O parecer com os ajustes na PR (acima).
2. `printf '%s' "Ajuste pedido na revisão de <PID> (<sha7>): <lista curta>. Parecer na PR: <link>" | $PL fila ajuste
   <PID> --text - [--pr-url <link>]` (até 2000 caracteres: a lista curta, o detalhe fica na PR; sem `--pr-url` vale a
   PR que a tarefa já tem). A tarefa volta para a coluna do dev e para a frente da fila dele como retrabalho, na mesma
   branch e PR; o dev recebe `-- AJUSTE PEDIDO <PID> (<função do revisor> <nome>): ...` (a Função do funcionário no
   Planou; sem ela, o nome da coluna, e num Planou antigo `revisor`). A saída traz `DEVOLVIDA: <PID> voltou para
   <coluna> (<dev>)`: a tarefa sai da fila do revisor e a vaga dele libera (não vem `-- FILA SAIU`). Com
   `"confidentiality": "minimum"` o texto não sobe: vai só "o parecer está na PR" (sem PR, "o parecer está na sessão
   do agente"). Nesse nível a nota do handoff também não sobe: na revisão própria sem PR a branch fica guardada só na
   instância (`data/planou_own_branches.json`) e volta na linha da fila, em `fila ver` e no retrabalho.
3. Contar ao usuário em uma linha: tarefa, o ajuste em poucas palavras, o link do parecer.
4. Saídas que não devolvem:
   - `SEM DEV: ...` (409 `no_previous_owner`): a tarefa não chegou pelo handoff de outro agente (a pessoa a pôs na
     coluna). Pedir à pessoa: `printf '%s' "Ajuste pedido na revisão de <PID> (<sha7>): <lista curta>. Para voltar ao
     dev: mover a tarefa para a coluna do dev (ou atribuir ao dev). Parecer na PR: <link>" | $PL fila blocked <PID>
     --note -`;
   - `ESPERE: ...` (409 `not_released`): a tarefa ainda não foi liberada para o revisor; esperar o `-- FILA LIBERADA`;
   - `ESPERE: ...` (409 `held_manual`): o projeto está em Manual; a pessoa tem de passar a tarefa, não esperar `-- FILA LIBERADA`;
   - `PARE: ...` (409 `not_in_queue`): a tarefa não está mais com o revisor; não devolver nada.
Quando o dev entrega de novo, a tarefa volta para esta coluna (com a PR na linha da fila): revisar só o que mudou desde o
`sha7` do último parecer (`git diff <sha7>...origin/<branch>`), conferindo que cada ajuste foi atendido. Isso vale
também quando quem pediu o ajuste foi o QA, numa coluna depois desta (Planou 0.49.0: o ajuste do QA vai direto ao dev,
não passa pelo revisor): a tarefa volta com a PR que o revisor já aprovou e os casos do QA no parecer da PR; revisar
o que mudou desde a aprovação e aprovar de novo (`fila done`) ou pedir ajuste, sem refazer a revisão inteira.

## Ajuste do QA que chega ao revisor: repassar ao dev

Desde o Planou 0.49.0 o ajuste pedido no QA volta direto ao dev e o revisor não recebe nada. Ainda pode chegar aqui
quando o QA roda um plugin antigo ou usou `fila ajuste --to previous`: vem `-- AJUSTE PEDIDO <PID> (QA <nome>): ...`,
com a Função do QA (`requested_by_role`; sem ela, o nome da coluna do QA). O revisor não escreve código e já aprovou
essa PR: **repassar ao dev sem rever de novo**.
1. Não mandar progresso por ela; esperar a tarefa voltar como `-- FILA LIBERADA <PID>: ... -> RETRABALHO`, com as linhas
   `AJUSTE do QA <nome>: ...` (o texto também está em `$PL fila ver`, `ajuste_pedido.textos`).
2. Sem `fila started`, sem checagens e sem parecer novo: `printf '%s' "Ajuste pedido no QA de <PID>, repassado pela
   revisão: <texto do QA>" | $PL fila ajuste <PID> --text -`, sem `--to` (o padrão devolve a quem fez o trabalho, o
   dev). A saída traz `DEVOLVIDA: <PID> voltou para <coluna> (<dev>)`; `SEM DEV`, `ESPERE` e `PARE` como acima.
3. Contar ao usuário em uma linha: tarefa, "ajuste do QA repassado ao dev".
Quando o dev entregar de novo, a tarefa volta para esta coluna e vale o parágrafo acima: revisar só o que mudou.

## Mesma instância que desenvolve

Quando esta instância também tem `delegate-to-worker` e é dona da coluna do dev e da coluna de revisão (PLN0281: uma instância
faz o ciclo todo; instâncias separadas por papel continuam valendo), ou é a única no ar com o papel da coluna de revisão
(coluna por papel, PLN0284: o Planou devolve a tarefa a quem a desenvolveu quando não há outra instância com o papel),
a tarefa que ela mesma desenvolveu chega aqui como
`-- FILA LIBERADA <PID>: ... -> passada por voce mesmo (mesma instancia que desenvolve) para a coluna <coluna>[, com a
PR: <link>][; nota: <branch>]`. Desde o Planou 0.76.0 (PLN0286) a passagem para si mesmo guarda quem passou (o
próprio agente, em `handed_off_by`) e a nota, como entre agentes; o plugin reconhece pelo nome (o da config ou o do
`whoami`) e `$PL fila ver` mostra em `mesma_instancia` (coluna, papel e nota com a branch). Sem `handed_off_by` (coluna
por papel que esperou vaga e voltou a esta instância), a tarefa que chegou pela coluna numa coluna de revisão desta
instância conta igual quando ela também faz o dev (dona da coluna anterior ou com o papel dev); revisor puro com card
arrastado pela pessoa segue as linhas de sempre. A sessão viu a volta do dev, então **não faz revisão: delega**. Contra a autoaprovação, o
worker de revisão nunca é o worker que entregou, nem continuação dele por SendMessage.
1. `$PL fila ver` e `$PL fila started <PID> --estimate-h <H>`.
2. Um `Agent(worker)` NOVO, com:
   - o pedido literal da tarefa (título e descrição de `fila ver`), a PR ou a branch e o critério de pronto; nada do
     transcript, do resumo nem da volta do worker de dev;
   - o modelo da linha `MODELO` do bloco abaixo: `sonnet` vai no `Agent(worker, model: "sonnet")`, `default` não passa `model` (só com a opção `other_model` ligada; desligada, a linha diz para a sessão escolher);
   - o bloco de `$A --brief <repo> --role code-review` (`A="python3 $S/scripts/agent.py <instância>"`): worktree destacada só para ler, a linha INDEPENDENCIA e o parecer como critério de pronto; os passos 2 a 5 de "Tarefa liberada na coluna do revisor" (achar a PR, ler a entrega, critérios, parecer) vão no pedido;
   - as opções de `behavior_config.code-review`.
   Logo depois: `KEY=$($PL fila worker-start <PID> --role review --label 'revisão independente de <PID>')` e, quando ele voltar,
   `$PL worker end <key> --result feito|parcial|falhou` (o `fila worker` de entregas só aceita `dev` e `integrator`; `review` fecha com `worker end`). Contra um Planou antigo que não conhece `review`, o próprio comando abre como `other` e avisa numa linha (`AVISO (planou)`): seguir o trabalho.
3. O parecer começa com `Revisão independente (worker novo) de <PID> (<sha7>): aprovada | ajuste pedido`. Com `pr_comment`, quem comenta na PR é o worker; `fila ...` é só da sessão.
4. Aprovado: `$PL fila done <PID> --note "revisão independente aprovada (<sha7>): <uma linha do que conferiu>"` (handoff para a próxima coluna, como em Aprovar). Sem `fila worker-start <PID> --role review` aberto depois do
   a tarefa chegar na coluna, o `fila done` avisa (`AVISO`, não recusa): a aprovação tem de ser do worker novo.
5. Ajuste pedido: o mesmo `fila ajuste <PID> --text -` de "Devolver com pedido de ajuste", e o Planou devolve como
   entre agentes: a saída é `DEVOLVIDA: <PID> voltou para <coluna do dev> (<esta instância>, este mesmo agente)` (exit 0)
   e a entrada da revisão termina. Daí em diante é o retrabalho normal: chega `-- AJUSTE PEDIDO <PID> (<papel> <nome>,
   voce mesmo: revisao independente)` (também quando a pessoa usa "Pedir ajuste" nesta coluna), espera a vaga e volta
   como `-- FILA LIBERADA <PID>: ... -> RETRABALHO (ajuste pedido)`: worker de dev (`delegate-to-worker`) na mesma branch e na
   mesma PR atendendo o parecer e, na volta dele, **`fila handoff <PID>`** (não `fila in_review`: com o mesmo dono na
   coluna seguinte o `in_review` não vira passagem). A tarefa volta a esta coluna pela fila e outro worker NOVO de revisão
   confere só o que mudou desde o `sha7` do parecer, e o passo 4 ou 5 de novo.
6. `SEM DEV` continua querendo dizer que a tarefa não veio por passagem (a pessoa a pôs direto na coluna, ou a coluna
   por papel esperou vaga e o Planou não guardou quem passou): pedir à pessoa como acima. Mesmo assim, a revisão é de um worker novo.
A vaga de revisão é uma tarefa da fila como as outras: conta no mesmo "Ao mesmo tempo" da aba Fila, junto com as de dev.

## O que o revisor não faz

- Não usa worker de código. Instância só de revisão: a revisão é da sessão (lê, roda as checagens e escreve o
  parecer). Na mesma instância que desenvolve, é de um worker NOVO (seção acima), que também só lê e comenta. Em
  nenhum dos dois manda `fila worker` (o Planou só aceita `dev` e `integrator` como papel da entrega).
- Não revisa tarefa sem PR nem branch achada: pede (`fila blocked`) em vez de revisar o que achar.
- Não reescreve a descrição da PR, não fecha a PR, não muda label, não roda deploy nem release.
- Não imprime segredo para provar que achou: cita o arquivo e a linha.

## Ferramentas e ações do papel

O que este papel usa (conferido pelo `--validate` contra o `autonomy` e o `tools` da instância; o `--brief` só passa ao worker o que o papel permite). Ler é sempre permitido.

```permissions
tools: cli:gh
actions: worktree, test.filtered, pr.comment, planou.queue
```
