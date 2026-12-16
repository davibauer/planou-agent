---
name: task-queue
description: "Trabalha as tarefas atribuídas no Planou dentro do limite de vagas e presta contas em cada uma. Sempre ativa na instância que a liga em \"behaviors\"."
title: Fila no Planou
summary: Trabalha as tarefas atribuídas no Planou dentro do limite de vagas e presta contas em cada uma.
layer: skill
kind: always
---
# task-queue: a fila do agente no Planou

Vale só com `"planou": {"task_queue": true}` e `"live": true` no config da instância. O heartbeat declara a fila e o
Planou entrega as tarefas atribuídas a este agente (só a atribuição põe na fila: a pessoa, ou o próprio agente num
projeto autônomo, ou o Planou pela vaga livre de um projeto autônomo; o limite de vagas fica na ficha do funcionário, aba
Fila; o antigo modo automático saiu no Planou 0.25.0 e `agent_can_do` é o selo que a vaga livre considera). `PL` é o comando do núcleo: `env PYTHONPATH=$S/scripts python3 -m watch_core.planou
--agent <instância>`.

## Limite de trabalho: só tarefa liberada

O "Ao mesmo tempo" da aba Fila é o limite real de trabalho deste agente. O Planou avisa de toda tarefa que entra na
fila, mas **só se começa tarefa liberada**:
- `-- FILA <PID>: ... -> NA FILA, nao comecar` (`released: false`): anotar e esperar. Não delegar worker, não mandar
  `started`, não abrir branch por ela. A liberação só vem para tarefa que espera vaga; tarefa em revisão ou impedida
  que voltou por Desfazer não recebe `-- FILA LIBERADA`: espere a resposta da pessoa.
- `-- FILA LIBERADA <PID>: ...` (`task_released`, a vaga abriu) ou `-- FILA <PID>: ... -> tarefa da fila`: pode
  começar, pelo passo 1 abaixo.
- `$PL fila ver` diz, para cada tarefa, `status: liberada` ou `na fila`, na ordem da fila.
- `ESPERE: ...` na saída de um `fila started` (409 `not_released`): a tarefa não está liberada; parar o que começou
  por ela e esperar o `-- FILA LIBERADA`. Com 409 `held_manual` o projeto está em Manual: a pessoa tem de passar a
  tarefa, e o `-- FILA LIBERADA` não vem.
- Nenhuma outra regra de quantos workers rodar vale acima desta: o limite é o do Planou.

## Fila parada: `== FILA PARADA <PID> (<motivo>)`

O gancho `fila_parada` acorda a sessão quando uma tarefa fica `queued`, com `released: false`, por mais de 20 minutos
(`after_min`) sem `blocked_by` aberto e com vaga livre (`busy` menor que `wip`): o Planou devia ter liberado e não
liberou. Sai uma vez por tarefa; só volta a avisar se ela sair da condição (liberada, bloqueada, tirada da fila) e
voltar a ficar parada. O motivo vem do campo `release_reason` (ou `reason`) quando o Planou manda; sem campo, vem
`sem motivo visível`. Ao receber:
- `$PL fila ver`: confirmar `wip`, `busy` e que a tarefa segue `na fila` e sem dependência aberta. Se já foi
  liberada, não há o que fazer (siga "Tarefa liberada").
- Conferir a **categoria da coluna** da tarefa: coluna de categoria que pausa (ex.: bloqueado, aguardando) não libera;
  era a causa de 30/09. Conferir o **dono** (a tarefa está atribuída a este agente, ativo e não pausado) e a **sessão**
  (heartbeat chegando, `fila ver` com `source: planou`, agente não pausado no teto de custo).
- Se for configuração (coluna na categoria errada, dono errado), corrigir pela `/api` do Planou (https, UA, CSRF) e
  conferir no `fila ver` que a próxima vaga libera; contar ao usuário em uma linha o que foi corrigido.
- Se não for configuração (motivo do Planou que só a pessoa resolve, ou nada achado): não forçar `started`; abrir uma
  pendência com o PID e o motivo e contar ao usuário.
- No `batch-release`, o mesmo gancho cobre a coluna de release: a tarefa parada nela também é `queued` e não liberada.

## Pausado no teto de custo: `== PAUSADO (teto de custo)` e `== DESPAUSADO`

A 100% do teto de custo do ciclo o Planou pausa o funcionário até o ciclo virar, a pessoa subir ou tirar o teto ou
clicar Despausar. Enquanto durar:
- nada novo: nenhum `fila started` em tarefa nova, nenhum `pronta --self`, nada puxado do backlog (vaga ociosa não
  conta). `fila started` de tarefa nova responde `ESPERE: agente pausado ...` (exit 5): não começar;
- cada `EM ANDAMENTO <PID>` do bloco: terminar (preferível) e dizer ao usuário que terminou mesmo pausado; se não der,
  parar o worker e `$PL fila blocked <PID> --note "parou no teto de custo"` (sem `--note`, vai essa nota);
- `$PL fila ver` traz `pausado` (até quando, o que estava em andamento, o que travou pela pausa).

`== DESPAUSADO (...)`: pode pegar trabalho de novo. Cada `RETOMAR <PID>` travou pela pausa: `$PL fila started <PID>` e
o worker de volta na mesma branch. Sessão nova com a pausa em vigor: o tick pesado traz o `== PAUSADO` de novo.

## Mudança de computador pedida: `-- MUDANCA PEDIDA` e `== MUDANCA ENCERRADA`

Enquanto a mudança estiver pedida, nada novo: as linhas `-- FILA ...` vêm com `MUDANCA DE COMPUTADOR EM CURSO, nao
comecar` e `fila started` de tarefa ainda não começada responde `ESPERE: mudanca para ... em curso` (exit 7): não
começar, a tarefa vai junto. A que já está em andamento termina o passo atual (o que dá para terminar em poucos minutos)
e para ali. `$PL fila ver` traz `mudanca`. `== MUDANCA ENCERRADA (cancelada|falhou|venceu)`: a mudança não foi, a fila
volta a valer (SKILL, "O que o runner traz").

## Acima do ritmo da cota: `ESPERE: acima do ritmo: ...`

A cota semanal da assinatura se gasta por igual quando o usado não passa da parte da semana que já correu (o ritmo, que
sobe a cada hora). Acima do ritmo, com a opção ligada e sem a permissão de passar (as duas são deste funcionário: a
ficha dele no Planou, ou o bloco `pace` do config), nada novo começa:
- `$PL fila started <PID>` de tarefa que ainda não começou e worker de dev novo (`fila worker-start`, `worker start`
  com `--role dev`) respondem `ESPERE: acima do ritmo: X% usado, ritmo Y%, volta por volta de HH:MM` (exit 6): não
  começar nem abrir o worker; a tarefa segue na fila. Tentar de novo depois da hora dita, numa acordada seguinte;
- o `worker-start` roda depois do worker aberto: antes de abrir worker de dev, ler o ritmo na linha `CANAL` do
  `--brief`; se o `ESPERE` chegar com o worker já aberto, parar esse worker (comportamento `delegate-to-worker`, "Ao
  delegar");
- seguem normalmente: tarefa que já teve `fila started` aqui (em andamento, ou voltando de um `fila blocked`: espera de
  resposta, pausa do teto de custo), retrabalho (ajuste pedido), tarefa em coluna de revisão, QA ou release,
  worker de revisão, de QA e integrador, worker de dev de tarefa que já teve worker, resposta ao usuário e o runner;
- não é erro nem pede o usuário: dizer em uma linha que está acima do ritmo e até quando, e seguir com o que já roda.
  Só a pessoa muda as opções (ficha do funcionário); não contornar com outro comando.

## Tarefa liberada: `-- FILA LIBERADA <PID>` ou `-- FILA <PID>: ... -> tarefa da fila`

1. `$PL fila ver`: descrição, origem, data, prazo (`deadline`) e a `autonomy` da tarefa. Ler antes de começar.
   **Escopo sem clareza** (objetivo, entregável, o que conta como pronto, restrições, acessos): não começar.
   `printf '%s' "<o que precisa acertar>" | $PL fila refinar <PID> --note -`. Tarefa do próprio agente vai para
   **Em refinamento** com a pergunta em Precisa de você (não ocupa vaga); tarefa criada pela pessoa vai para `blocked`
   com a pergunta. Depois, esperar: a resposta devolve a tarefa para A fazer e ela volta pela fila (`-- FILA`). Com
   `"confidentiality": "minimum"` a pergunta não sobe: dizer o que precisa também na sessão.
   Com o comportamento `prototype` ligado, tarefa que muda tela com o desenho em aberto passa por ele antes do dev (protótipo em PNG no card e
   a aprovação do usuário). A aprovação do protótipo é decisão pessoal do usuário: nunca destravar pela recomendada nem
   com `pergunta --auto`.
2. `$PL fila started <PID> --estimate-h <H>` (a estimativa do agente, em horas, do trabalho inteiro) e delegar a
   entrega a um worker, em background, conforme o comportamento `delegate-to-worker` (ou fazer na sessão, quando é só
   investigação curta), com o `<PID>` na descrição do worker. A sessão fica livre para o runner.
   Logo depois do `Agent(worker)`: `KEY=$($PL fila worker-start <PID> --role dev --label '<o que ele faz>')` e guardar
   na conversa a key e o `output_file` que o `Agent` devolveu (o registro do worker, sem ler; ou o `agentId`); o Planou mostra o worker em andamento na aba Fila até a entrega com a mesma key.
   O `started` marca a tarefa corrente: os turnos da sessão e os dos workers vão ao Planou ligados a ela (o worker
   pelo `<PID>` da descrição, ou pela tarefa corrente quando ele começou), e o Planou mostra o completado medido e o
   custo da tarefa. Estimativa que a pessoa mudou é dela: o `ignored_fields` da resposta diz; não insistir.
   **A cada avanço** (worker voltou, etapa concluída, escopo mudou): `$PL fila tempo <PID> --remaining-h <H>` (o que
   falta, em horas; manda o estado atual de novo, sem mudar nada). Tarefa em `blocked` leva o tempo no próximo passo.
   Com `--pr-url`, o `fila ...` lê a CI da PR sozinho (`gh pr checks`) e manda `pr_checks` (passed|failed|running; sem `gh` ou
   com erro, o campo fica de fora). Quando a CI terminar, quem está com a tarefa manda de novo `$PL fila tempo <PID> --pr-checks passed|failed`.
   **Todo worker que volta** (pronto, parcial ou falhou), antes de qualquer outro `fila ...` por ele: mandar o uso
   que a sessão recebeu na volta dele (tokens do subagente, ferramentas usadas, duração em ms):
   `$PL fila worker <PID> --role dev --tokens <N> --steps <ferramentas> --duration-ms <ms> --result feito|parcial|falhou
   --key <key> --phases-from <output_file>` (`--model <modelo>` quando souber; sem `--key`, a aberta aqui para a tarefa
   e o papel). O `--phases-from` mede no registro do worker onde o tempo foi (modelo, testes, CI, git/publish, leitura,
   edição, espera) e o Planou mostra a barra por fase na tarefa, na aba Fila e o gargalo da semana em Métricas; do mesmo
   registro sai o uso por modelo (entrada, saída e cache), e o Planou mostra o custo da entrega; registro que não
   aparece é só um aviso. Ela fecha o
   worker no Planou. Vira uma linha em Entregas na tarefa e entra na média de Métricas. Um worker,
   uma chamada: repetir o mesmo comando não duplica. `AVISO (planou): ... versao antiga` é um Planou sem a rota: seguir.
3. Worker voltou pronto: `$PL fila in_review <PID> --pr-url <link> --remaining-h <H> --self-review "<linha CONFERI>"`
   (sem PR: `--note "<branch ou resultado>"`; `<H>` é o que ainda falta: revisão, ajuste, merge).
   **Toda entrega leva `--self-review`** (`fila in_review`, `done` e `handoff`, inclusive as dos passos abaixo): uma
   linha `Conferi: ... Não conferi: ...` com o que o worker relatou em VALIDACAO (a linha CONFERI da volta dele); ela
   aparece no Planou junto da entrega. O script faz caber em 200 caracteres sem perder o "Não conferi", não envia com
   confidencialidade `minimum` e, se o Planou recusar o campo, entrega sem ele e imprime `AVISO (planou)`: seguir.
   **Entrega com código leva `--changes <arquivo> --repo <repositório> --head <branch>`** (`fila in_review` e `handoff`):
   o arquivo do que mudou que o worker devolveu em O QUE MUDOU (`<caminho><TAB><frase>`); o plugin junta o diff de cada arquivo, aplica
   os limites e a confidencialidade (README, "O que mudou na entrega"). Sem o arquivo na volta, entregar sem a opção.
   **Em revisão libera a vaga**: o Planou pode entregar a próxima tarefa enquanto esta espera, e o agente continua
   responsável por ela (acompanha a PR e atende o ajuste). Contar ao usuário em uma linha: tarefa, PR ou branch, o que
   falta dele. Com mais de uma tarefa com o agente, todo `fila ...` leva o `<PID>`.
   **Ajuste pedido na Conversa ou na PR** numa tarefa em revisão: `$PL fila started <PID>` ao retomar (volta a ocupar
   a vaga), o worker ajusta a mesma branch e a mesma PR, e no fim `$PL fila in_review <PID> --pr-url <link>` de novo.
   Pelo botão "Pedir ajuste" do Planou é outro caminho: ver a seção abaixo.
4. Fechar (`$PL fila done <PID>`, que manda o restante 0) segue a mais restrita entre a autonomia da instância e a da
   tarefa (`$PL fila ver` de novo, ver "Limite"):
   - a lista `can` do config inclui merge ou deploy (ex.: release em lote pelo integrador, deploy com trava) ou o
     repositório da tarefa tem `"release": "batch"` em `repos`: fechar quando a entrega estiver no ar, com a versão
     numa nota (`--note "no ar na vX.Y.Z"`); com `"release": "pr"` e merge em `can`, fechar quando a PR entrar;
   - senão: fechar só quando o usuário disser que a PR entrou. Nunca por conta própria depois de abrir a PR.
   - investigação sem código: fechar ao entregar a resposta.

   **Dono de coluna (handoff, Planou 0.27.0).** Numa esteira, o agente pode ser dono de uma coluna do projeto (ex.:
   "Análise UI/UX", dono ux-designer, "Ao terminar, vai para" A fazer). Não há comando novo a lembrar: o mesmo
   `$PL fila done <PID> [--note ...]` decide sozinho. Ele lê os estados do projeto da tarefa na hora
   (`GET /v1/agent/projects/{key}/states`, `owner.is_me` e `next_state`) e, se o agente é dono de alguma coluna com
   próximo estado, manda `{"state": "handoff"}` em vez de `done`: a tarefa vai para o próximo estado e para a fila do dono
   dele (sem dono, volta para a pessoa), e a saída traz `PASSOU: <PID> foi para <estado> (<quem>)`. Contar ao usuário que
   a tarefa **passou adiante**, não que foi concluída. Se a coluna em que a tarefa está não tem próximo (409
   `no_next_state`), o próprio comando conclui com `done`; próximo estado da categoria concluída também conclui. O
   handoff não manda restante 0 (o trabalho continua com o próximo dono). Descarte: `fila done <PID> --resolution
   discarded|no_action` nunca faz handoff, conclui na hora de qualquer coluna e a resolução vai ao Planou (desde o Planou 0.105.0 a
   tarefa fica registrada como descartada ou sem ação, não como feita). Investigação sem código (sem branch nem PR, ex.:
   resposta em arquivo anexo) fecha com `fila done <PID> --no-code`: conclui como feita, sem handoff; recusa se a tarefa tem PR.
   Entrega que já acabou com a tarefa ainda numa coluna com próximo estado do próprio agente: `fila done <PID> --final`
   conclui como feita na hora, sem handoff. Ele vai no lugar do PRIMEIRO `fila done` depois do fim, nunca depois dele:
   sem a flag, o handoff para a própria coluna seguinte põe a tarefa de novo na fila, `queued` sem `sent_seq`, e o
   servidor responde 409 `not_in_queue` a qualquer `fila done` antes de olhar a flag, `--final` também. Card que já
   passou para a coluna seguinte do próprio agente: esperar o `-- FILA LIBERADA` daquela coluna e então
   `fila done <PID> --final`. Nunca fechar pela `/api` com o login da pessoa: o Planou registra como toque dela. Dois
   casos:
   - Com PR (ex.: PR de plugin): só depois do merge. O plugin confere com `gh pr view <url> --json state` na conta gh
     da instância e recusa, sem chamar o Planou, se a PR não está `MERGED` (aberta ou fechada) ou se o gh falta ou falha;
     sem merge, a tarefa segue pela revisão com `fila done` sem a flag.
   - Sem PR (ex.: release em lote do Planou, a branch na nota e nenhum `pr_url`): só depois do deploy. Conclui sem
     conferir nada; se a tarefa não chegou por handoff (não passou pela coluna de revisão), sai um
     `AVISO (planou): ... nao chegou por handoff` para o fechamento não passar calado.
   - O ponto em que se fecha é o mesmo de cima: a coluna termina quando a parte do agente termina (análise entregue,
     ou a PR entrou conforme a autonomia).
   - `$PL fila handoff <PID> [--note ...]` força o handoff, sem cair para `done` (erro se a coluna não tem próximo).
     Raramente necessário.
   - **Revisão por outro agente** (a coluna do dev tem como próximo uma coluna de revisão com dono, comportamento
     `code-review`): a parte do dev termina na entrega pronta (PR aberta ou branch com push) com os testes verdes, e o
     PID no título da PR e no nome da branch (ex.: `feat/pln0123-filtro`). Passar com `$PL fila handoff <PID> --note
     "<PR ou branch>"` (a nota vai com a tarefa para o revisor em `handed_off_by.note`; sem PR, é a branch) e
     `--pr-url <link>` e `--self-review "<linha CONFERI>"` quando há PR (o Planou 0.43.0 leva o `pr_url` ao revisor; nunca `done`:
     sem a coluna configurada, o `done` concluiria a tarefa), sem esperar o merge. O ajuste pedido pelo revisor volta
     direto ao dev como `-- AJUSTE PEDIDO <PID> (<função> <nome>)`, pela seção abaixo; o do QA também (Planou 0.49.0).
   - **Revisão ou QA na mesma instância** (PLN0281: a coluna seguinte também é deste agente, com `code-review` ou `acceptance-testing`
     ligado junto do `delegate-to-worker`): o mesmo `fila handoff` passa a tarefa a si mesmo. Desde o Planou 0.76.0 (PLN0286)
     a passagem guarda quem passou (este agente, em `handed_off_by`) e a nota, como entre agentes, e a tarefa volta como
     `-- FILA LIBERADA <PID>: ... -> passada por voce mesmo (mesma instancia que desenvolve) para a coluna <coluna>`.
     A parte da coluna vai para um worker NOVO, nunca para a sessão nem para o worker que entregou (seção "Mesma
     instância que desenvolve" do `code-review` e do `acceptance-testing`). A vaga dessa revisão conta no mesmo "Ao mesmo tempo".
     Vale só para colunas de revisão ou QA: de volta à coluna do dev ou numa coluna de outro tipo, as linhas de sempre.
     O ajuste pedido nessa revisão (pelo worker novo ou pela pessoa) volta como qualquer `-- AJUSTE PEDIDO`, abaixo,
     e a entrega do retrabalho é `fila handoff`, não `fila in_review`.
   - **Coluna por papel** (Planou PLN0284): o dono da coluna pode ser um papel em vez de um agente (`owner_role` nos
     estados). O heartbeat declara os papéis da instância em `roles`, tirados dos comportamentos ligados (`delegate-to-worker`
     dev, `code-review` code-review, `acceptance-testing` qa, `batch-release` release) ou de `planou.roles` no config, que substitui a
     lista (`[]`: nenhum). Uma coluna de um papel desta instância conta como dela no `fila done` (vira handoff). Quando
     ninguém com o papel da próxima coluna está livre, o handoff responde sem responsável e a saída é
     `ESPERANDO PAPEL: <PID> foi para <coluna>, coluna do papel <papel>, ...`: a tarefa espera na coluna e vai para o
     primeiro agente com o papel que tiver vaga. Contar ao usuário que passou adiante e espera alguém com o papel, nunca
     que foi concluída. Se esta instância é a única com o papel, o Planou devolve a tarefa a ela (`PASSOU: ... , este
     mesmo agente`) e vale a regra da mesma instância acima (worker NOVO), também quando a tarefa esperou e voltou depois.
   - O Planou move pela coluna em que a tarefa está, não pela coluna do agente: uma tarefa que a pessoa atribuiu direto
     ao agente numa coluna com próximo estado também anda para a frente no `fila done`, se o agente for dono de alguma
     coluna com próximo no projeto.
5. Precisa do usuário (acesso, escolha de desenho, algo de `ask_first`):
   `printf '%s' "<o que precisa, curto>" | $PL fila blocked <PID> --note -`. Abre a pergunta em Precisa de você; a
   resposta volta como `-- DECISAO` e aí `$PL fila started <PID>` de novo para seguir. Com `"confidentiality":
   "minimum"` a nota não sobe: dizer o que precisa também na sessão.
   Se parou porque a ação é de `ask_first` da autonomia (`code_on_branch` e `open_draft_pr` nos projetos Manuais, `mark_ready_for_review`, `merge`, `message_people`,
   `touch_production`, `open_change_request`), mandar também `--ask-first <ação>` (repetir ou separar por vírgula; só
   com `blocked`): o Planou mostra "O agente parou no limite da autonomia" com a ação. Parou por acesso, escolha de
   desenho ou outro motivo: sem `--ask-first`. Valor fora dessa lista o plugin recusa sem enviar.

## Ajuste pedido pelo botão ou pelo revisor: `-- AJUSTE PEDIDO <PID> (<quem>): <texto>`

A pessoa apertou "Pedir ajuste" numa tarefa em revisão feita por este agente (`(pessoa)`, Planou 0.38.0), ou o agente
revisor ou de QA que recebeu a tarefa depois dela a devolveu (`(<função> <nome>)`: a Função do funcionário que pediu,
como `(QA qa-1)`; sem ela o nome da coluna, e num Planou antigo `(revisor <nome>)`; Planou 0.43.0 e 0.49.0,
comportamentos `code-review` e `acceptance-testing`; o texto é a lista curta e o parecer completo está na PR). Mesmo evento `task_changes_requested`. A tarefa volta para a
fila do agente, na frente, e espera a vaga como qualquer outra. O texto fica guardado (`cache/planou/changes.json`) e é
o briefing do retrabalho.
1. Ao ver `-- AJUSTE PEDIDO`: anotar e **não mandar progresso** por ela (nem `started`, nem `tempo`). O `fila ...` dela
   responde `ESPERE: ajuste pedido ...` até a nova entrega, e um 409 `not_in_queue` nesse intervalo não é `PARE`: não
   parar nada, a branch e a PR continuam valendo. Contar ao usuário em uma linha que o ajuste chegou.
2. A tarefa volta como `-- FILA LIBERADA <PID>: ... -> RETRABALHO (ajuste pedido)` (ou `-- FILA <PID>` liberada), com o
   texto nas linhas `AJUSTE:` (`AJUSTE do <função> <nome>:` quando veio de outro agente: ler também o parecer na PR). É **retrabalho de tarefa conhecida, não tarefa nova**: sem refinamento e sem branch nova.
   `-> RETRABALHO NA FILA, nao comecar` = ainda sem vaga: esperar.
3. `$PL fila started <PID> --estimate-h <H>` e delegar a um worker (comportamento `delegate-to-worker`) **na mesma branch e na
   mesma PR** (`pr_url` da linha e de `$PL fila ver`), com o texto do ajuste como pedido literal e o critério de pronto:
   atender o texto, testes passando, PR atualizada.
   O worker do ajuste abre key nova (`fila worker-start`), porque o da entrega anterior já fechou.
4. Worker voltou: `$PL fila worker ... --key <key> --phases-from <output_file>` e `$PL fila in_review <PID> --pr-url
   <link> --self-review "<linha CONFERI>"` de novo (a mesma PR). A entrega encerra o ajuste; contar ao usuário em uma linha o que mudou.
   Ajuste da revisão ou QA desta mesma instância (`-- AJUSTE PEDIDO <PID> (<papel> <nome>, voce mesmo: revisao
   independente)`, ou da pessoa nessa coluna; a linha do RETRABALHO diz "depois `fila handoff`"): entregar com
   `$PL fila handoff <PID> --pr-url <link> --note "<PR ou branch>" --self-review "<linha CONFERI>"`, porque com o mesmo dono na coluna seguinte o
   `in_review` não vira passagem e a revisão não voltaria ao worker novo.
`$PL fila ver` mostra o texto em `ajuste_pedido` (`fase`: `esperando a fila` ou `retrabalho`) até a nova entrega.

## Arquivos da tarefa vão como anexo

Todo arquivo local que o agente (ou o worker) produz para uma tarefa da fila (análise, proposta, rascunho, ata, previsão)
vai como anexo dela: `$PL attach <PID> <arquivo>` assim que estiver gravado, e de novo sempre que mudar (só sobe quando o
sha256 muda; o tick reenvia sozinho o que já foi anexado uma vez). Na nota de `fila in_review|blocked|done`, citar o
arquivo pelo caminho: ele sobe como anexo e a nota diz `[ver anexo: <nome>]`. O `fila started` anexa os arquivos locais
que a descrição da tarefa cita. Tipos aceitos: .md, .txt, .pdf, .docx e imagens, até 10 MB, e vídeo (.webm, .mp4), até
50 MB (a gravação do roteiro de QA, por exemplo, que a pessoa assiste na seção Anexos). Vídeo sobe só pelo `attach`
explícito: citado numa nota ou numa descrição ele não sobe e o caminho fica como está, porque pode ser gravação de
reunião com dado de cliente. O limite é conferido antes de enviar; o que passa dele, ou que o Planou recusa por tamanho (413), não sobe de novo até o arquivo mudar. Nada de
`secrets/`, `.env`, cache ou arquivo com credencial (o `attach` recusa e diz por quê). Com `"confidentiality": "minimum"`
nada sobe.

## Tarefa corrente (custo e tempo)

`in_review`, `blocked`, `done`, `PARE` e `-- FILA SAIU` desmarcam a tarefa corrente sozinhos. Ao sair dela por outro
motivo (a sessão vai tratar outra coisa com a tarefa ainda em andamento), `$PL tarefa -`; ao voltar, `$PL tarefa <PID>`
(ou `fila started <PID>` de novo, se ela estava em revisão). `$PL tarefa` mostra a marcada. O completado não se informa:
sai dos turnos.

## A tarefa saiu

`-- FILA SAIU <PID>` ou `PARE: ...` na saída de um `fila ...` (a tarefa não está mais com o agente): parar o worker
dela (TaskStop), não abrir nem atualizar PR por ela e contar ao usuário em uma linha o que ficou feito (branch, PR).
Depois do TaskStop, mandar `$PL fila worker <PID> --role dev --tokens <N> --steps <ferramentas> --duration-ms <ms> --key <key> --result parcial`
(a entrega continua aceita para a tarefa que já esteve na fila) para o custo do worker parado subir.
`ESPERE: ...` (409 `not_in_queue` de uma tarefa em refinamento): esperar a resposta, sem parar nem começar nada.

## Fila vazia e tarefas novas

A autonomia do projeto vem do Planou (`$PL autonomia`, guardada 1 h):
- `autonomous`: **quem puxa do backlog é o Planou** (0.42.0), não o agente. Com vaga livre e nada liberável na fila, ele
  tira do backlog a próxima tarefa que o agente pode pegar (selo "o agente pode fazer", sem `Decidir:`, sem dependência
  aberta, não é épico) e a entrega como `-- FILA LIBERADA <PID>: ... (vaga livre, projeto autônomo) -> tarefa da fila`
  (`queued_by: "auto"`). É uma tarefa liberada como outra qualquer: seguir "Tarefa liberada". Escopo sem clareza volta
  para refinamento (`fila refinar`, passo 1). **Nunca marcar pronta com `--self` só para ocupar vaga ociosa**: os dois
  disputariam a mesma vaga. O `task_changed` do Planou (`by: "auto"`) que tira a tarefa do backlog aparece como
  `PLANOU: <PID> alterada pelo Planou (saiu do backlog pela vaga livre)` e já vale no estado local.
- `semi_autonomous` (o padrão): nada sai do backlog sozinho; espera a pessoa aprovar ou atribuir.
- `manual`: tudo o que o agente cria nasce em backlog; nunca tentar tirar.

`$PL pronta <código|PID> "<motivo curto>" [--self]` fica para o **pedido explícito do usuário** (dentro da autonomia,
sem decisão pendente, dados completos) numa tarefa **que o próprio agente criou** (source_key dele). Se o agente já
sincronizou a tarefa, a marca vai na hora, num sync só dela (`enviado agora`, e diz se o Planou a manteve no backlog ou
não mudou o responsável): vale também numa instância sem fontes. Item de fonte que ainda não subiu vai no sync das fontes.
Tarefa criada pela pessoa (PID que não é do agente) não se marca: o comando recusa e diz por quê (o sync não a toca).

Trabalho que a própria sessão abre e que leva várias rodadas (deve aparecer na aba Fila do funcionário) não usa
`pronta --self`: `$PL tarefa nova --title '...' --fila` cria a tarefa já atribuída ao agente e manda o `started` na
hora. Com o limite cheio a saída diz `na fila; limite cheio, comeca quando abrir vaga` (não é erro): esperar o
`-- FILA LIBERADA <PID>` e então `fila started <PID>`. Fechar: com PR ou esteira de colunas, `fila handoff|done <PID>`;
sem, `tarefa concluir <PID>`. Sem `--fila`, `tarefa nova` segue como sempre (fora da fila). `--fila` só vale com a
fila ligada na instância (`"planou": {"task_queue": true}`): sem ela o comando recusa e nada é criado. Com o limite
cheio o custo da sessão continua na tarefa que já estava em andamento, até o `fila started` da liberação.

Tarefa nova que o agente cria sem motivo (`ready_reason`) nasce em Backlog. O sync manda o motivo quando a tarefa espelha
algo que já acontece na origem (PR em revisão, card em andamento, pedido explícito numa mensagem, reunião marcada,
prazo) ou quando o agente a marcou pronta. Os avisos do sync vão para `cache/planou/warnings.log`, um por tarefa por dia.

**Decisão da pessoa**: o título começa com `Decidir:` (com os dois pontos; "Decidir em lote" não conta). O Planou nunca
entrega nem puxa essas tarefas e elas não ocupam vaga. O sync manda toda decisão aberta assim, também com
`"confidentiality": "minimum"` e numa instância em inglês (`Decide:` vira `Decidir:`). Tarefa que o agente cria à mão
para a pessoa decidir leva o mesmo prefixo.

## Foco do dia (o tick cuida)

O Planou guarda até 3 tarefas por projeto que fecham o dia. Quem ordena é o agente dono do projeto, ou o `planou` num
projeto sem dono (o `GET /v1/agent/projects/{key}/focus` diz `can_write`). Cada tick pesado faz isso sozinho, sem acordar
a sessão (`watch_core/focus.py`): lê o foco de cada projeto alocado quando algo do agente mudou (pedido novo, bloqueio,
prazo, entrega, tarefa da fila) ou a cada 15 min (promessa, fixar e tirar da pessoa não chegam por evento) e grava só
quando a sequência muda, com o motivo em uma linha (quem entrou, quem saiu e por quê). A ordem segue a regra do servidor
sobre o que o agente conhece (prometida para hoje, bloqueia outra, atrasada ou vence hoje, P1); vaga `locked` fica na
posição, tarefa em `removed` não volta no dia, promessa aberta de hoje entra e nunca sai (também a marcada antes para
este dia, que o Planou não fixa sozinho), e tarefa que o agente não conhece fica no empate. O agente vê só parte do
projeto, então só sobe uma vaga do servidor: `blocks` nunca cai, atrasada ou vence hoje só cai quando ele conhece a data
e o Prazo da tarefa, e a vaga que fica guarda o motivo do servidor. Dia que ninguém montou
ainda (`last_change_at` vazio) fica com o servidor, que monta pela regra quando a pessoa abre o foco. Tarefa atrasada há
mais de 14 dias no dia do foco (a mais nova entre Data e Prazo; exatamente 14 ainda entra) não é candidata, como no
servidor: só entra se bloqueia outra ou é P1. O agente não a manda (o servidor a descartaria e preencheria a vaga pela
regra). Esse corte só vale quando o agente conhece a Data e o Prazo da tarefa: tarefa sincronizada, ou tarefa da fila
lida na hora (`GET /v1/agent/queue` traz o `deadline` desde o Planou 0.157.0, e `null` conta como sem Prazo); a mesma
lista traz em `blocks` as tarefas abertas que cada uma segura, e a que segura outra entra como "outra tarefa espera esta"
mesmo atrasada. Com um Planou mais antigo, sem esses campos, tarefa da fila sem Prazo sincronizado segue pela data como
antes, porque o Prazo pode ter sido posto ou adiado depois da entrega e o servidor só preenche a vaga que ele mesmo
descarta. A vaga do servidor com uma dessas, quando o agente conhece as duas datas e a prioridade e ela não bloqueia nada,
dá lugar a uma tarefa que o agente conhece; sem substituta ela fica por último, e o servidor a troca pela regra.
No foco de amanhã a conta é a partir de amanhã.

Foco de amanhã: no fechamento do dia (primeiro tick pesado a partir das 18h BRT em dia útil, o mesmo da `== DAILY`), uma
vez por projeto e dia, o tick também deixa pronto o foco do próximo dia útil (de sexta, a segunda), contado a partir do
`day` que o Planou devolve. Lê esse dia com `?day=`, mantém na posição as vagas `locked` (o "Fixar amanhã também" da
pessoa) e as promessas para ele, e grava com `day` o que conhece de urgente para esse dia (vence ou atrasada nele, P1,
bloqueia outra), com o motivo começando por "Fechamento do dia:". Só grava quando a ordem enche as `max` posições (as
fixadas contam): o servidor nunca monta pela regra um dia que tem keeper e alguma mudança, e a regra olha o projeto
inteiro (inclusive tarefas urgentes de outras pessoas), então com menos que isso não grava nada e o dia fica com a regra
do servidor, que já respeita as fixadas e as promessas. Não gravar também dá o dia por feito (não tenta a cada tick).
O horário do fechamento é BRT de propósito (o mesmo relógio da `== DAILY`); o dia alvo vem sempre do `day` do servidor,
aproveitando o GET de hoje que o tick já fez. 422 em `day`, `focus_locked` (depois de ler de novo e tentar uma vez) e
outras recusas viram uma linha `AVISO (planou): foco de AAAA-MM-DD <projeto>: ...` (todo aviso deste passo tem esse
formato) e o dia fica dado por feito; só falha de rede, 429 ou 5xx tenta de novo no tick seguinte.
- A sessão **nunca** grava o foco à mão nem mexe em data, prioridade, promessa, fixar ou tirar: isso é da pessoa.
- O que foi gravado fica em `cache/planou/focus.log`; recusa (`focus_locked`, `focus_removed`, `focus_not_keeper`, 422)
  é linha `AVISO (planou): foco do dia ...` em `cache/planou/avisos.log`, sem nova tentativa; 409 `focus_conflict` lê de
  novo e tenta uma vez. Desligar: `"planou": {"focus": false}` no config da instância.

## Limite

Vale a autonomia mais restrita entre a da tarefa (`fila ver`) e a da instância (`autonomy` do config). A da tarefa é a
do projeto dela agora (`level`), e o projeto pode mudar com a tarefa em andamento: repetir `$PL fila ver` antes de marcar
pronta para review, de fazer merge e de fechar. Tarefa com `held: "manual"` não se começa: o projeto virou manual e
quem libera é a pessoa. O que está em
`never` não se faz nem com a tarefa pedindo; o que está em `ask_first` vira `fila blocked --ask-first <ação>` antes (passo 5). Mandar mensagem a
alguém nunca é do agent: vira rascunho.

## Sessão reiniciada

`$PL fila ver` mostra o que ainda está com o agente (pode haver uma em revisão e outra em andamento) e o que espera na
fila; retomar do passo em que parou só nas liberadas (sem novo `started` para o que já está em revisão, a não ser para um ajuste pedido).
Tarefa com `ajuste_pedido` em `esperando a fila` espera a vaga; em `retrabalho`, seguir a seção "Ajuste pedido pelo botão ou pelo revisor".

## Ferramentas e ações do papel

O que este papel usa (conferido pelo `--validate` contra o `autonomy` e o `tools` da instância; o `--brief` só passa ao worker o que o papel permite). Ler é sempre permitido.

```permissions
tools: -
actions: planou.queue, planou.task, planou.note
```
