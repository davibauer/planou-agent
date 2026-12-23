---
name: agent
description: "agent do time, uma instância por agent (planou, work-watch-<empresa>...): `/agent <instância>` carrega as instruções e os comportamentos da instância, liga o runner em background e trata o que ele traz (tick das fontes, fila e conversa do Planou). Use quando o usuário invocar /agent <instância> ou quando o runner de uma instância do plugin agent acordar a sessão."
---

# agent

Um plugin, uma instância por agent. O nome da instância é o nome do agent (chave no Planou, na sessão fixa do `team`,
nas lições). O que muda de um agent para outro está na configuração da instância: fontes, ganchos, comportamentos,
ferramentas e autonomia. `S` = a pasta desta skill (a que tem este SKILL.md).

## Onde fica

`~/.config/agent/<instância>/` (se não existir, a pasta antiga do agent: `~/.config/work-watch/<x>/` ou `~/.config/<nome>/`):

- `config/config.json` o que o usuário decide (chaves em `scripts/schema.py`); `config/instructions.md` as regras dele;
- `data/` estado; `secrets/` chaves (`planou.env`, 0600); `cache/runner/` saída do runner; `cache/planou/` Planou;
- `behaviors/<nome>/BEHAVIOR.md` e `adapters/<tipo>.py`, opcionais: comportamento e fonte só desta instância.

Cada comportamento ligado é uma **skill** da instância (`behaviors/<nome>/BEHAVIOR.md`), de sempre (`kind: always`)
ou sob demanda (`kind: on_demand`). Um nome antigo no config (ex.: `planou-queue`, `qa`, `work-watch`) vale como o
novo (`task-queue`, `acceptance-testing`, `work-triage`): o `--load` já mostra o nome novo e o caminho certo, e o
`--validate` avisa. A tabela antigo -> novo está no README do plugin (Skills).

## Ao ser chamado com uma instância

1. `python3 $S/scripts/agent.py <instância> --validate`. Erro: mostrar ao usuário e parar.
2. `python3 $S/scripts/agent.py <instância> --load` lista o papel por camada, na ordem de precedência (a primeira
   linha diz a regra: **Regras > Instruções > Habilidades; a Memória informa, não manda**; em conflito vale a camada de
   cima):
   1. **Regras** (`== 1. REGRAS`): este SKILL.md (já lido) e a autonomia do config (`autonomia pode sozinho / pede OK
      antes / nunca`). Nada abaixo passa por cima delas.
   2. **Instruções** (`== 2. INSTRUCOES`): o `instructions.md` e o `CONTEXT.md` do workspace (toda instância tem um, `~/WorkWatch/{instance}` sem a chave, menos com `"workspace": null`; o `--load` cria o que falta). Ler com Read.
   3. **Habilidades** (`== 3. HABILIDADES`): `comportamento <nome>: <arquivo>` é de sempre: ler agora, com Read, na
      ordem. `sob demanda <nome>: <arquivo>  (<título>; ler quando: ...)` é um procedimento: **não** ler agora; ler o
      arquivo inteiro quando a situação descrita acontecer, antes de agir. Só os ligados entram.
   4. **Memória** (`== 4. MEMORIA`): `passagem: <instância>/data/handoff.md` aparece quando a sessão anterior deixou um
      resumo de passagem gravado nas últimas 36 h (rotação diária ou `team <agente> new`): ler por último e retomar dele
      (candidaturas, pedidos e combinados em andamento), sem refazer o que ele diz que já foi feito. É informação, não
      regra: se contradiz uma camada de cima, vale a de cima. Resumo mais velho não aparece.
3. Ligar o runner (abaixo) e dizer em uma linha que a instância está de pé.

Sem instância (`/agent` sozinho): `python3 $S/scripts/agent.py` lista as instâncias; perguntar qual.

## Runner

- Subir: `bash $S/scripts/runner.sh <instância>` com `run_in_background`. Ele roda o tick pesado sem o modelo e só
  termina quando há algo para a sessão; o fim do processo acorda a sessão com a saída.
- Depois de tratar o que acordou: relançar com `FIRST_NOW=0 bash $S/scripts/runner.sh <instância>` (o tick pesado
  guarda o horário em `next_heavy`; uma acordada do Planou não o empurra).
- **Runner parado no fim do turno** (hook Stop do plugin, PLN0383): `runner da instancia <x> parado: relance agora ...` = a acordada chegou no meio de outro pedido e o relançamento ficou para trás. Relançar como diz (`run_in_background`), em uma linha, e seguir; uma acordada ainda não tratada se trata depois, como sempre. `runner <x> ja rodando` na saída de um relançamento = nada a fazer.
- **Runner parado por falta de memória** (PLN1187): a notificação do Claude Code `Background command ... was stopped because the system is running low on memory` para o runner = relançar na hora, como sempre (`FIRST_NOW=0 bash $S/scripts/runner.sh <instância>` com `run_in_background`), em uma linha, apesar da nota "Do not start it again on your own": o usuário pediu o relançamento automático, e o próprio runner espera a memória voltar (disponível ≥ 6 GB e `full avg60` ≤ 5 em 3 leituras seguidas) antes de seguir; enquanto espera ele sai no ciclo (`== RUNNER CICLO`) e continua a espera no relançamento. Vale só para o runner, nunca para outro comando parado assim. `== MEMORIA NAO LIBEROU (...)` = ele desistiu (2 h sem memória, ou a 4ª queda do dia depois de 3 relançamentos; alerta já aberto no Planou): dizer ao usuário em uma linha, com o maior processo que vem no texto, e não relançar até ele pedir.
- Parar: `bash $S/scripts/runner.sh <instância> stop`. Relançar depois de mudar config ou plugin: `stop` e subir. Um stop que fica mais de 90 s sem novo start, com a sessão aberta, avisa o Planou que a sessão fechou, e o Planou fecha os workers abertos como interrompidos.
- **Versão nova (canário, [docs/rollout.md](../../../../docs/rollout.md)):** `== RELANCAR (...)` na saída = versão nova para este agente com instruções novas (quando só os scripts mudam, o runner se relança sozinho e avisa numa linha do `== SEM ACAO`): relançar como sempre (stop e start), nada mais. `== VERSAO RECUSADA (...)` = este é o canário e a versão nova falhou no teste (o alerta já foi para o Planou): avisar o usuário com o motivo e relançar como sempre (volta para a última versão liberada).
- **`== RUNNER CICLO (relancar sem tratar)`** na saída = o runner saiu sozinho antes do limite de tempo das tasks em background do Claude Code (`RUNNER_MAX_S`, padrão 25 min, desde PLN0144) e não trouxe nada: só relançar com `FIRST_NOW=0 bash $S/scripts/runner.sh <instância>`, com resposta de no máximo uma linha e mais nada (não é tick: não ler o `tick.out`, não rodar tick, não avisar ninguém). O estado (`next_heavy`, cursores do Planou) fica guardado.
- O runner recusa instância em modo teste e config inválido. Nunca contornar: dizer ao usuário o que falta.
- A saída da última acordada fica em `cache/runner/tick.out`; `agent.py <instância> --status` mostra o estado.
- **Blocos agrupados** (PLN0247, `wake.json` do comportamento ou `"wake"` do config): blocos que não acordam sozinhos
  esperam a próxima acordada e vêm no topo da saída, às vezes sob `== AGRUPADAS (n blocos desde HH:MM, ...)`: são
  conteúdo deste tick, tratar como os outros blocos (nunca como `== SEM ACAO`).

## O que o runner traz

- **Saída vazia e exit 0** não acontece (o runner não acorda à toa). `== RUNNER CICLO` sozinho não é conteúdo: só relançar (seção Runner). Exit 2 = `FONTE QUEBRADA (<fonte>): <causa>`:
  dizer a causa e o conserto em uma linha; as outras fontes continuam valendo. Um gancho que falhou sai na mesma linha, com o nome dele. `FONTE RECUPERADA` fecha o assunto.
  Fonte sem rede da empresa numa instância com bloco `vpn` no config (PLN1279): `python3 $S/scripts/vpn.py --agent <instância> status`
  e, desconectada, `... up`. Saída 0 = conectou sozinha, seguir. Saída 1 no `up` = não conectou: não repetir o `up`
  (o servidor pode travar a conta); avisar a pessoa pelo Planou com as linhas do log que o comando mostrou (já sem
  segredo) e seguir com as outras fontes. Saída 12 ou 13 = falta programa, root ou credencial neste computador: avisar
  do mesmo jeito, com a frase do comando. Dois `up` da mesma instância ao mesmo tempo viram uma tentativa só: o segundo
  espera o primeiro e responde `ja conectada` (PLN1284); se o primeiro passar do tempo, ou terminar sem conectar, o
  segundo sai com 1 sem tentar: não repetir, conferir depois com `status`. `up` interrompido por sinal diz no aviso se a
  VPN ficou conectada (ou que não deu para conferir). Linha `ATENCAO:` sobre o arquivo da senha (`nao consegui apagar o
  arquivo da senha` ou
  `a gravacao do arquivo da senha ... nao terminou`), com qualquer saída = avisar a pessoa pelo Planou com a frase (ela diz o arquivo e o comando). Saída 10 = o servidor pede o código 2FA: pedir à pessoa
  pelo Planou (`$PL pergunta`, dizendo de qual VPN é o código) e, com a resposta, `printf '%s\n' <código> | python3
  $S/scripts/vpn.py --agent <instância> up --otp-stdin`; o código nunca vai para arquivo, nota, memória nem argumento
  do `vpn`, e não se tenta duas vezes com o mesmo código. Saída 11 = depende da pessoa (cliente dela desligado, ou código
  recusado): avisar pelo Planou com a frase que o comando deu e conferir depois com `status`, sem insistir. `down` só
  quando a pessoa pedir.
- **Blocos das fontes e dos ganchos** (`== ...`): tratar conforme os comportamentos e o `instructions.md`.
- **`== MUDOU DE COMPUTADOR: <instância> agora roda em <computador>; runner parado aqui`** (PLN1215): o funcionário foi
  levado para outro computador no Planou e o runner deste parou de vez (marca `cache/runner/runner.stopped`, destino em
  `data/planou-moved.json`). Dizer ao usuário em uma linha e não relançar o runner, não rodar tick nem tratar fonte aqui (o
  mesmo agente nunca roda em dois computadores). Relançar só se o usuário pedir: o runner pergunta ao Planou antes de
  subir e, se o funcionário ainda está no outro computador, sai de novo com a mesma linha (com o Planou sem resposta
  ela diz `mudou para <computador> (ultimo aviso do Planou em <data>); Planou sem resposta agora`: mesma regra). Para voltar: no Planou, mudar
  o funcionário de volta para este computador e relançar.
- **`== AGENDA <nome>: <texto>`** (gancho `agenda`): lembrete marcado no config; fazer o que o texto diz.
- **`== NOTION x PLANOU (n)`** (gancho `notion_compare`, só leitura): a página do dia e o Planou discordam; mostrar as
  linhas ao usuário e investigar a causa (sync com falha, tarefa que sumiu da lista). **`== NOTION PODE DESLIGAR`**:
  avisar e perguntar; desligar (tirar os ganchos `daily` e `tarefas` do config) é decisão do usuário, nunca sua.
- **`== PLANOU (n)`**, o que a pessoa fez no Planou:
  - `-- MENSAGEM do usuario pelo Planou (HH:MM): <texto>`: é o usuário falando, como se tivesse digitado aqui. Responder
    e agir do mesmo jeito. A resposta volta ao Planou sozinha (a conversa da sessão sobe).
  - `-- DECISAO <código> ...`: a resposta de uma pergunta ou de um bloqueio. Seguir com ela.
  - `-- COMENTARIO <PID> de <autor> (HH:MM[, editado]): <texto>`: a pessoa chamou este agente com @ num comentário da
    tarefa (dele ou de qualquer outra do workspace). Ler a conversa se precisar (`$PL comentario <PID> --ver`) e
    responder pelo próprio comentário, com o comando da linha de baixo, a resposta num heredoc entre aspas (markdown
    com crase, `$` ou aspas passa sem o shell mexer):
    `cat <<'FIM' | $PL comentario <PID> --text - --reply-to <comment_id>`, depois o texto e `FIM` sozinho na última
    linha. Responder é permitido sem rascunho (foi a pessoa que chamou o agente ali), mas segue as regras de sempre: o
    comentário é visível a quem abre a tarefa, então nada de dado de cliente onde não deve, segredo ou atribuição; vale
    o `planou.confidentiality` da instância (com `minimum`, só situação e próximo passo, sem conteúdo das fontes do
    cliente). O comentário sozinho não começa nem pega tarefa: na tarefa de outro, ou fora da fila, nada de `fila`
    nem progresso; a tarefa que já está na fila do agente segue a fila normal. Se o comentário pede trabalho novo,
    dizer na resposta o que vai fazer (ou perguntar) e seguir as regras da fila e da autonomia. `403`/`nao e tarefa
    deste agente`: ninguém o chamou nela, não insistir.
  - `-- FILA <PID>: ...`, `-- FILA LIBERADA <PID>`, `-- FILA SAIU <PID>`, `PARE: ...` e `ESPERE: ...`: fila do agente,
    comportamento `task-queue` (só começar tarefa liberada). `-> passada por voce mesmo (mesma instancia que
    desenvolve) para a coluna <coluna>`: a tarefa que esta instância desenvolveu chegou à coluna de revisão ou de QA,
    que também é dela; a revisão ou o QA vai para um worker NOVO, nunca para a sessão nem para o worker que entregou
    (abaixo, "Mesma instância: dev, revisão e QA"). Com `prototype` ligado, tarefa que muda tela com o desenho em
    aberto passa antes por `behaviors/prototype/BEHAVIOR.md` (sob demanda): PNG no card e aprovação do usuário, nunca
    pela recomendada.
  - `-- AJUSTE PEDIDO <PID> (pessoa|<função> <nome>): <texto>`: a pessoa ou um agente (revisor, QA) pediu ajuste numa tarefa
    em revisão; a tarefa volta pela fila como `-> RETRABALHO` (mesma branch e PR, o texto é o pedido). Comportamento
    `task-queue`, "Ajuste pedido pelo botão ou pelo revisor".
  - `== PAUSADO (teto de custo) ...`: o funcionário chegou a 100% do teto e está pausado; não pegar trabalho novo,
    terminar o que está `EM ANDAMENTO` (ou `fila blocked` com a nota). `== DESPAUSADO (...)`: pode seguir; `RETOMAR
    <PID>` volta com `fila started`. Comportamento `task-queue`, "Pausado no teto de custo". Também vem fora do
    bloco, no tick pesado, quando o runner liga com a pausa em vigor.
  - `-- MUDANCA PEDIDA <mudança> para <computador> (<host>): ...`: a pessoa confirmou no Planou que o funcionário vai
    para outro computador. Terminar o passo em que está (sem começar outro), não pegar tarefa nova (as linhas `-- FILA`
    vêm com `MUDANCA DE COMPUTADOR EM CURSO` e `fila started` de tarefa nova responde `ESPERE`, exit 7) e escrever em
    até 5 min `<instância>/data/handoff.md`, a passagem que o `--export` leva: o que está em andamento (PID, branch,
    PR), o que falta e onde parou. Não rodar `--export` à mão nem parar o runner: o provisionador deste computador
    exporta depois da passagem (sem ela, depois de 5 min, sai sem passagem) e para o runner. Dizer ao usuário em uma
    linha. `== MUDANCA ENCERRADA <mudança> (cancelada|falhou|venceu)`: a mudança não foi; a fila volta a valer e o
    trabalho segue daqui (`fila ver` para as liberadas que esperaram, `fila started`; retrabalho na mesma branch e PR).
  - `PLANOU: <PID> concluida|reaberta pelo usuario`: só registro; mencionar se mudar algo em andamento.
- **`== PAPEL MUDOU (n)`**: a pessoa editou o papel na aba Papel do Planou e o runner já aplicou (gravou, validou e
  respondeu ao Planou). Reler agora o que cada linha `-- ...: aplicada -> reler <arquivo>` diz (o `instructions.md`, o
  `CONTEXT.md`, as opções em `"behavior_config"` do `config.json`, ou `agent.py <instância> --load` e o `BEHAVIOR.md` de
  cada comportamento ligado quando a lista mudou) e
  seguir com as regras novas, sem editar o arquivo de volta. As opções de comando e de caminho (tipos `command` e
  `path` no esquema, "(só no computador)" no catálogo) e as de um comportamento local da instância (`behaviors/<nome>/`)
  nunca mudam pelo Planou: a edição que mexe nelas vem em `== PAPEL RECUSADO` com "opção de comando: edite no
  computador", "opção de caminho: edite no computador" ou "comportamento local: edite no computador"; mudar uma delas é
  pedido do usuário, feito no `config.json`. Não precisa de stop/start (não é `== RELANCAR`): relançar
  como depois de qualquer acordada (`FIRST_NOW=0`). **`== PAPEL RECUSADO (n)`**: a
  edição não foi aplicada e o arquivo ficou como estava; dizer ao usuário o motivo da linha em uma frase (o Planou já
  mostra "Recusado: motivo").
- **`== SEM ACAO (n linhas adiadas: so leitura, nada a fazer)`**, no fim do tick (PLN0155): linhas que não acordam a
  sessão sozinhas e esperaram por este tick, cada uma com a hora em que chegou: `PLANOU: <PID> alterada pelo
  usuario|Planou`, `-- ALERTA VISTO ...` e `== DEPLOY JA AVISADO (n)` (deploy do release que você fechou com
  `--release-queue done` e já avisou) e `== ALERTAS SEM ACORDAR (...)` e `== ENCERRADAS SEM ACORDAR (...)` (volta de vagas encerradas do job-scout sem nenhuma vaga encerrada, PLN0921) (regra de alerta da lista `nao_acordar` do gancho
  `alertas_azure`, e o bloco que só ela disparou). Não responder nem agir por elas; mencionar só se mudarem algo em andamento.

## Mesma instância: dev, revisão e QA

Uma instância só pode fazer o ciclo todo: `delegate-to-worker` com `code-review` e/ou `acceptance-testing` em `behaviors`, dona da coluna do
dev e da coluna de revisão ou de QA (instâncias separadas por papel continuam valendo; o `--validate` avisa quando os
dois estão juntos). Os papéis são comportamentos; o que garante a revisão independente é o contexto:
- quem desenvolve é um worker de dev; quem revisa ou testa é um worker NOVO, com o brief do papel
  (`$A --brief <repo> --role code-review|qa`), só com o pedido, a PR ou a branch e o critério. Nunca o mesmo worker,
  nunca continuação dele por SendMessage, nunca a própria sessão (que viu a volta do dev);
- o parecer registra "revisão independente (worker novo)" ou "QA independente (worker novo)";
- ajuste pedido volta como retrabalho normal (Planou 0.76.0): `fila ajuste` responde `DEVOLVIDA` como entre agentes e
  a tarefa volta à coluna do dev desta instância; chega `-- AJUSTE PEDIDO`, espera a vaga, volta como `RETRABALHO`, um
  worker de dev atende na mesma branch e PR, a entrega é `fila handoff` (não `in_review`) e outro worker NOVO confere o
  que mudou;
- a vaga de revisão ou de QA é uma tarefa da fila como as outras: conta no mesmo "Ao mesmo tempo" da aba Fila.
Detalhe na seção "Mesma instância que desenvolve" do `code-review` e do `acceptance-testing`.

**Todos os papéis de coluna (`planou.all_roles`, PLN0368).** Com `"all_roles": true` no bloco `planou` do config (o
padrão do funcionário criado sem escolher papéis), a instância faz todos os papéis de coluna que este computador
consegue, sem cada comportamento em `behaviors`:
- o heartbeat declara a lista explícita: `dev` e `code-review` sempre, `qa` só com o navegador do Playwright instalado
  (`npx playwright install chromium`) e `release` só com o release em lote configurado
  (`behavior_config.batch-release.repo` apontando um repositório de `repos` com `"release": "batch"`); o papel que
  fica fora vai em `roles_unavailable`, com o motivo e o comando que o traz de volta (a ficha do funcionário mostra), e
  aparece no `--validate`;
- o `delegate-to-worker` continua lido em toda sessão; `code-review`, `acceptance-testing` e `batch-release` vêm no
  `--load` como `sob demanda`. Quando a linha `-- FILA` trouxer `papel da coluna <coluna>: <papel> (comportamento <b>,
  sob demanda ...)`, ler antes o BEHAVIOR.md da linha `sob demanda <b>` do `--load` e abrir o worker com
  `$A --brief <repo> --role <b>` (o `--role` aceita também o nome do papel: `dev`, `code-review`, `qa`, `release`);
- quando a pessoa restringe o funcionário no Planou (`role_limit` na resposta do heartbeat), quem garante é o Planou;
  o `--load` só deixa de listar os comportamentos de papel fora da restrição;
- `planou.roles` no config vale sobre o `all_roles`; sem `all_roles` nada muda (os papéis vêm dos comportamentos
  ligados).

## Planou pela linha de comando

`PL="env PYTHONPATH=$S/scripts python3 -m watch_core.planou --agent <instância>"`

- `$PL status`: chave, projeto, saúde, tarefa atual. `FONTE QUEBRADA (planou)` costuma ser chave ou Planou fora do ar.
  Conflito de versão no sync (409 `sync_conflict`) não conta: repete uma vez e, perdendo de novo, o próximo tick
  reenvia (só `warnings.log`). Num comando sai com 0 e diz o que fazer: `pronta` vai no próximo sync das fontes;
  `tarefa nova|concluir` fica gravada e só sobe repetindo o mesmo comando (não duplica).
- `$PL pergunta ...`: pergunta ao usuário com botões; `--auto` registra a decisão que o agente já tomou pela
  recomendada (seções abaixo).
- `$PL alert --title "<o que houve>" --severity low|medium|high`: aviso sem pergunta.
  O `--context` (de `alert`, `decision`, `approval`, `draft` e `pergunta`) só sobe com `confidentiality: detail`; em
  Resumo (`title`) e Mínimo fica na máquina. Em Resumo sobe o título (nunca o corpo nem o contexto): o que a pessoa
  precisa saber vai nele, com as palavras do agente. Em Mínimo nem o título sobe: o de `alert`, `decision` e
  `approval` vira neutro como o da `pergunta` (e as opções da `decision` viram "Opção A/B"), e a pessoa lê o assunto na
  sessão. O `--subject` do `draft` também só sobe em `detail`. Em Mínimo também ficam na máquina o título, o
  destinatário e o texto do `draft` (o título vira neutro, o destinatário vira "destinatário omitido"), o `--verb` do
  `approval` (vira "executar uma ação") e o `--reason` de `cancel` e de `result`. Rótulos fixos sobem em todos os
  níveis: `--type` do `approval`, `--code` e `--severity` do `alert`, `--channel` do `draft`. Exceção só do runner: `alert --literal-title` sobe o título como foi escrito em todos os níveis, inclusive Mínimo, para o aviso de `tick_stuck` dizer o que fazer (nome da instância, tempo e comando, nunca texto de fonte ou de cliente); no aviso de versão recusada no canário (`--code rollout`) sobe em Mínimo só o começo fixo ("Versao X de P recusada no canario A"), sem o motivo. no aviso de runner parado por falta de memória (`--code runner_memory`) sobe o título fixo "runner de <instância> parado: a memoria nao liberou", sem a memória nem o maior processo (esses ficam no `--context`). A flag só vale para esses três códigos com esse formato de título; com outro código ou título livre ela é ignorada e o Mínimo segue neutro.
- `$PL sugestao ...`: sugestão de melhoria do Planou ou dos plugins (seção abaixo).
- `$PL fila ver | started | in_review | done | blocked`: a fila (comportamento `task-queue`). `$PL fila worker <PID>
  --role dev|integrator --tokens N --steps N --duration-ms N --result feito|parcial|falhou --phases-from <output_file>`:
  o uso de cada worker que volta, o tempo por fase e o uso por modelo (o custo da entrega), medidos no registro dele (o
  `output_file` que o `Agent` devolveu).
- **Workers em andamento** (aba Fila do Planou, "Workers agora"): logo depois de cada `Agent(worker)`, registrar o início
  com `$PL fila worker-start <PID> [--task <PID2> ...] --role dev|integrator|review|other --label '<o que ele faz, uma linha>'`
  (`review`, sinônimo `code-review`, é o worker que revisa a entrega de outro; `other` é o resto; um Planou antigo que não conhece `review` recebe `other`, com um `AVISO` de uma linha; sem tarefa: `$PL worker start --role other --label '...'`). A saída é só a key: guardar na conversa. Quando ele
  volta, a entrega (`$PL fila worker <PID> ... --key <key>`) fecha o worker; sem `--key`, vale a key aberta aqui para
  aquela tarefa e papel. Worker sem tarefa ou de papel `review` ou `other` (a entrega só aceita `dev` e `integrator`) fecha com `$PL worker end <key> --result
  feito|parcial|falhou`. Worker longo: `$PL worker ping <key> [--label '...']` a cada etapa (o rótulo novo vai no PATCH; sem sinal há 2 h o Planou
  mostra "sem notícia"). Retrabalho: o mesmo worker ainda em andamento (continuado por mensagem) reusa a key; um
  worker novo depois da entrega abre outra com `worker-start`. `$PL worker ver` lista os guardados aqui.
  `AVISO (planou): ...` no início não impede nada: a key sai assim mesmo, seguir o trabalho.
  `-- WORKER INTERROMPIDO <key> (<PID>): ...` no tick: a sessão anterior acabou sem fechar esse worker e o runner o
  fechou no Planou; se a tarefa ainda está com o agente, delegar de novo (com `worker-start` novo). Worker de uma
  sessão que nunca foi a deste agente não é fechado pelo tick (só uma linha no `warnings.log`).
- `$PL comentario <PID> --ver`: os comentários da tarefa; `$PL comentario <PID> --text - [--reply-to <comment_id>]`
  (lê do stdin): responde a um `-- COMENTARIO` (seção acima). Só na tarefa do agente, em que a pessoa o chamou com @
  ou liberada por um pedido dele (abaixo).
  Em Mínimo (`confidentiality: minimum`) não envia: imprime `ESPERE:` e a resposta vai pela sessão.
- `$PL referencia ver [--project <sigla>]`: as Referências do projeto (produtos que vale acompanhar), uma por linha
  com nome, link e por quê; a revisão de concorrentes lê a lista daqui. `$PL referencia nova --name '<produto>' [--url
  <link>] [--why '<uma linha>'] [--project <sigla>]` semeia uma: a repetida (mesmo nome ou link) não duplica, e a que a
  pessoa removeu não volta pelo agente (não insistir). Em Mínimo sobem só nome e link; o `--why` fica na máquina.
  Em Mínimo (`confidentiality: minimum`) a referência é só produto público, nunca nome ou link de cliente. Um campo
  que pareça segredo (link com `?token=`, chave, senha) é recusado antes de sair.
- `$PL objetivo [--project <sigla>]`: o Objetivo do projeto (Planou 0.195), o texto curto que a pessoa escreve no menu
  "..." do projeto, ou uma linha dizendo que não há. Quem escolhe o que melhorar (o ciclo diário, a revisão semanal,
  o radar de produto, a quebra de uma meta) lê o objetivo aqui no começo: o que serve a ele vai primeiro, e a escolha
  cita a frase do objetivo que atende. Sem objetivo, nada muda. Planou fora, sem a rota ou recusando: `AVISO (planou)`
  e "siga sem ele", saída 0; o ciclo segue como antes.
- `$PL promessa --quote - --title '<tarefa no infinitivo>' --channel <onde> --with '<com quem>' --said-at <AAAA-MM-DDTHH:MM> --source-key '<id da mensagem>' [--due AAAA-MM-DD] [--project <sigla>]` (frase pelo stdin): promessa do próprio usuário lida numa conversa vira pedido em Precisa de você (OK, Fazer por mim, Ignorar; quando chamar: `work-triage`, "Promessas do usuário"); a mesma `--source-key` não duplica, em Mínimo ou recusada pelo Planou não envia (`ESPERE:`), e a resposta volta como `-- PROMESSA pm-N ...`.
- Acesso pelo pedido (Planou 0.84): um pedido aberto pelo agente com `--task <PID>` sobre a tarefa de uma pessoa
  libera só aquela tarefa, enquanto o pedido está aberto e até 24 h depois da resposta, para fechar o ciclo:
  comentar (`$PL comentario`), mudar a coluna com `$PL tarefa estado <PID> "<coluna>"` e ler os anexos com
  `$PL anexo ver <PID>` (id, nome, tamanho) e `$PL anexo baixar <PID> <id|source_key> [--out <pasta|arquivo>]` (sem
  `--out`, em `cache/planou/downloads/<PID>/`). `tarefa estado` nunca conclui nem reabre (tarefa da fila: `fila done`),
  nunca põe nem tira do backlog (é da pessoa) e, com o acesso do pedido, nunca leva para coluna com dono; na tarefa da
  fila do próprio agente o Planou recusa (`in_queue`): mude pelo `fila`. A saída diz o motivo de cada recusa em
  palavras; não insistir. Em Aguardando, `--until AAAA-MM-DD` (só data real, nunca chute) diz o dia em que a tarefa
  volta sozinha para A fazer; sem data o Planou deixa 7 dias, e a volta ("Voltou de Aguardando") não é desfeita pelo
  sync seguinte.
- **Trabalho da sessão vira tarefa** (sem fila nem fonte: um MR, uma investigação, um merge, uma operação num cluster,
  uma limpeza): ao começar, `$PL tarefa nova --title '<o que está fazendo, uma linha>' [--project <sigla>] [--evidence
  <link>]`; a saída traz o PID, e o custo da sessão vai para ela até concluir. Ao terminar, `$PL tarefa concluir <PID>
  --evidence '<link do MR ou resultado, uma linha>' [--note '...'] [--resolution done|no_action|discarded]`. Já feito
  antes de registrar: `$PL tarefa nova --title '...' --done --evidence '...'`; feito em outro dia, com o dia real:
  `--completed-at AAAA-MM-DD` (ou um instante ISO 8601; vale `--done`, até 30 dias para trás, nunca no futuro), e
  `$PL tarefa concluir <PID> --completed-at ...` corrige a data de uma que o agente já fechou. Mesmo título (ou `--slug`) no mesmo dia é
  a mesma tarefa, sem duplicar (chave `act:<data>:<slug>`). Worker para ela: `$PL worker start --task <PID> --role
  dev|other --label '...'` e o PID na descrição do `Agent` (o custo dele vai para a tarefa); fecha com `$PL worker end
  <key> --result ...`. Trabalho de várias rodadas que deve aparecer na aba Fila do funcionário: `--fila` no `tarefa
  nova` (nunca com `--done`): a tarefa nasce atribuída ao agente e já começa (`em andamento na fila do agente`), sem
  `pronta --self` nem `fila started`. Limite "Ao mesmo tempo" cheio: sai com 0 e `na fila; limite cheio, comeca quando
  abrir vaga`; esperar o `-- FILA LIBERADA <PID>` e mandar `fila started <PID>`. `fora da fila: ...` diz que o Planou
  não passou a tarefa ao agente (projeto manual, backlog; em tarefa que já existe, só projeto autônomo): ela segue como
  tarefa da sessão. Fechar a aberta com `--fila`: com PR ou esteira de colunas, `fila handoff|done <PID>`; sem, `tarefa
  concluir <PID>`. A linha `-- FILA <PID> ... (o agente se atribuiu)` dela no tick não pede worker novo. `--fila`
  precisa da fila ligada na instância (`"planou": {"task_queue": true}`): sem ela o comando recusa antes de criar
  qualquer coisa (usar sem `--fila`, ou ligar a fila). O custo da sessão só passa para a tarefa quando o `started` é
  aceito; com limite cheio, pausa ou `fora da fila`, a tarefa que estava em andamento segue como a atual.
  `tarefa nova|concluir` é só para o que não veio de fila nem de fonte: tarefa da fila fecha com `fila done`, tarefa de fonte
  fecha na origem. Concluir pelo slug acha a de hoje ou a ainda aberta de um dia anterior; aberta em mais de um dia,
  diga o PID. Concluída ou reaberta pela pessoa no Planou, o próximo tick traz a mudança (a concluída sai do custo). Com
  `confidentiality: minimum`, o Planou mostra só "Agente <data>:<código>": título e `--slug` viram um hash curto, o
  link da evidência não sobe (fica só no agente) e `--area` é recusado (viraria nome de épico). A ficha do Planou pode
  ser mais restrita que o config, e vale a mais restrita: `AVISO (planou): confidencialidade diverge` diz qual.
- Chave nova: `$PL key set` (lê do stdin; grava `secrets/planou.env` com 0600). Nunca imprimir a chave.

## Decisão com recomendada: seguir sem esperar

Pedido do usuário (30/09): pergunta com resposta recomendada não trava o trabalho. Quando a decisão tem uma opção
recomendada e ela cabe na autonomia (o `can` do config e o da tarefa, valendo a mais restrita), o agente **segue a
recomendada sem abrir pedido pendente**, avisa em uma linha na sessão o que decidiu e deixa o rastro no Planou:

`$PL pergunta --auto --title "<a pergunta, uma linha>" --option "A=<opção>" --option "B=<opção>" --recommended <letra>
[--task <PID ou código>] [--context "<por quê>"]`

- `--auto` não abre decisão: registra a já tomada como "Decidi: <pergunta> -> <opção>" (comentário na tarefa, se há
  tarefa; sem tarefa, alerta que expira em 3 dias); o `/v1` não deixa o agente responder o próprio pedido. A
  confidencialidade vale como no pedido. Sem `--option`, `--recommended S|N`.
- Sem recomendada: formar a própria (a mais reversível e mais barata de desfazer) e seguir do mesmo jeito.
- Falhou ao registrar (Planou fora, `policy_denied`): a decisão continua valendo; dizer na sessão, sem virar pergunta.
- **Continua pedindo OK** (pedido com opções, abaixo, e esperar): o que está em `ask_first` ou `never` da autonomia,
  como mensagem a pessoas (vira rascunho), merge onde não está aprovado, produção, apagar dado ou segredo, criar conta e
  abrir o navegador; e o que depende de uma ação pessoal do usuário (login, código, pagamento, assinatura).
- Pergunta ao usuário só em último caso: sem como formar uma recomendada que caiba na autonomia.

## Pergunta ao usuário vira pedido com opções

Quando a decisão precisa mesmo do usuário (seção acima: fora da autonomia, ação pessoal dele ou sem recomendada possível),
além do texto na sessão, abrir o pedido no Planou, para os botões aparecerem na Conversa e em Precisa de você:

`$PL pergunta --title "<a pergunta, uma linha>" --option "A=<opção>" --option "B=<opção>" [--option "C=..."]
--recommended <letra> [--task <PID ou código da tarefa>] [--context "<por quê>"] [--assunto <assunto>] [--ref <chave>]`

- Opções curtas e acionáveis, a recomendada marcada com `--recommended` (e dita no texto da sessão). Exemplo: "Quer que
  eu faça agora a proposta de horas do item 123?" com `A=Faça agora` (recomendada), `B=Deixa para amanhã`,
  `C=Não precisa`. Sem `--option` vira Sim/Não. Resposta livre sempre aceita.
- `--task` liga o pedido à tarefa quando a pergunta é sobre uma (o PID do Planou ou o código da pendência).
- O título nomeia o item de que a pergunta trata (a tarefa, a PR ou o assunto), não um título genérico como "Posso
  seguir?": é o que a pessoa lê em Precisa de você (com a confidencialidade `minimum` o título sai neutro).
  `--assunto` serve à pergunta que volta (parágrafo abaixo). `--ref <chave>` é a chave própria do agente: a mesma chave
  devolve o pedido que já existe (mesmo respondido, mesmo em outro dia), então só serve para a pergunta que não volta;
  para a que volta, use `--assunto`.
- O código do pedido sai no stderr. A resposta volta como `-- DECISAO <código> ... (pergunta da sessao)`: seguir como se
  ele tivesse respondido aqui. **Respondeu no terminal antes:** `$PL cancel <código> --reason "respondida no terminal"`.
- A mesma pergunta no mesmo dia não abre outro pedido. Bloqueio de tarefa da fila continua sendo `fila blocked`.
- **Pergunta que volta** (o mesmo assunto em outro dia, mesmo com outro texto ou outros números: limpeza do funil,
  publicação do plugin, uma credencial): `--assunto <rótulo curto e fixo>` (ex.: `funil-limpeza`, `plugin-publish`),
  sempre o mesmo rótulo para o mesmo assunto, sem data nem número. O pedido novo substitui o que ainda estava aberto
  com o mesmo assunto (o respondido não muda), e Precisa de você fica com um só. Vale também em `draft` (versão nova do
  mesmo rascunho), `decision`, `approval` e `alert`. Sem assunto em comum, não use.
  Sem `--assunto` (e sem `--ref` ou `--task`), o plugin deriva o assunto do título tirando só datas, horas e códigos de
  pedido (`d-40`, `ap-7`, `r-3`, `al-12`); números, versões, hashes, chaves e PIDs ficam. A mesma pergunta repetida em
  outro dia já substitui a aberta e perguntas sobre itens diferentes não se substituem; contagem no título (`109 vagas`)
  impede a substituição, então tire a contagem do título ou use `--assunto` quando o texto muda de verdade.

## Sugestões para o Planou e os plugins

Esbarrou num limite ou defeito do Planou ou dos plugins do time (falta um campo, uma rota recusa, um comando confunde):
registrar uma sugestão. O planou a transforma em tarefa no backlog do projeto Planou, reportada por esta instância.

`$PL sugestao --title "<o que falta, uma linha>" --subject "<área: planou pedidos, plugin agent runner...>"
--what "<o que aconteceu>" --expected "<o que esperava>" --example "<exemplo sem dado de cliente>" --priority P1..P4`

- **Nada de dado de cliente**: sem nome de empresa, pessoa, e-mail, link de conversa, id de card ou texto de mensagem.
  Generalize ("um card do quadro do cliente", "uma pergunta sobre horas"). O comando recusa o que reconhece.
- No máximo 3 por dia por instância; a mesma (mesmo título e assunto) vinda de outro agent vira um "+1" na existente.
- **Toda tarefa nova de agente nasce sob um épico** (PLN0250). Na sugestão, o `--subject` diz a área e escolhe o
  épico: o planou põe a tarefa no épico aberto do projeto que casa com a área e, se nenhum serve, cria um épico
  novo da área ("Plugins: <área>", "Planou: <área>"). Sem `epics` no config do gancho, nenhum épico é criado: a tarefa
  nasce sem épico e a saída avisa. Escreva o assunto como área ("plugin agent runner", "planou: pedidos"), nunca
  vazio.
- Uma linha ao usuário dizendo o que foi sugerido. Não precisa de chave do projeto Planou.

## Rascunhos e o que nunca fazer sozinho

- Mensagem para uma pessoa (Slack, Teams, e-mail, comentário): o agent nunca envia. Exceção: a resposta a um
  `-- COMENTARIO` do Planou (a pessoa chamou o agente com @ na tarefa) vai direto, com `$PL comentario`. Escrever a resposta abaixo de uma
  linha `Rascunho:` em texto puro e, com o Planou ligado, subir também:
  `printf '%s' "<texto>" | $PL draft --channel slack|teams|email|chat --to "<quem>" --title "<uma linha>" --task pN --ref pN --text -`
  (`pN` é a pendência que o rascunho responde: com ela, o rascunho fecha quando a pendência fecha; sem pendência, tire
  `--task` e `--ref`). Numa instância work-watch, rascunho sem `--task` nem `--assunto` só é ligado sozinho quando o
  `--ref` nomeia uma pendência aberta (o `pN` ou a referência da fonte), nunca pelo destinatário; senão ele sobe assim
  mesmo e a saída traz um `AVISO` com o comando certo para o próximo.
  Versão nova de um rascunho ainda aberto (o mesmo recado reescrito): o mesmo `--assunto <rótulo>` nas duas, para a nova
  substituir a anterior.
- **Autonomia**: o `autonomy` do config diz o que a instância pode sozinha (`can`), o que pergunta antes (`ask_first`)
  e o que nunca faz (`never`). Esse `can` foi escrito uma vez, ao criar a instância; quem manda agora é o projeto:
  o `--load` e o `--brief` já mostram as listas pela autonomia de agora do projeto padrão (config intocado, igual à
  tabela do nível com que a instância nasceu, gravado no instructions.md, segue o projeto, para mais ou para menos;
  config editado, ou sem esse nível gravado, só fica mais restrito; o que está em `never` nunca aparece em `can` nem em
  `ask_first`), a `autonomy` que `$PL fila ver` mostra é a
  da tarefa agora (`level`), e o `release_due` confere a do projeto de cada branch. Quando divergem, vale a mais restrita. Algo fora de `can`: perguntar (`$PL pergunta` ou
  `fila blocked`) e esperar.
- Nada de gravar credencial em log, em commit ou no Planou.

## Lições do dia (`== LICOES`)

Todo funcionário fecha o dia útil com as lições, no mesmo histórico (`~/.config/watch-core/data/lessons.md`, uma seção
`## dd/mm/aaaa · <agente>`), que a aba Papel do Planou mostra em Memória. No primeiro tick a partir das 18h de dia útil
o bloco `== LICOES` traz a lição do dia útil anterior (conferir se foi aplicada) e as pistas do dia. Reler o dia na
sessão e escrever **uma** retrospectiva: de 1 a 5 lições reais, cada uma `[aplicada em <onde>]`, `[proposta] <regra,
limite e critério de segurança>` (amplia a autonomia: espera o OK), `[a aplicar]` (dívida que o fechamento seguinte
cobra) ou `[recusada]`, seguida de `o que o usuário teve de pedir ou corrigir → o que muda`. Nada de lição inventada:
dia sem fricção é uma linha `[aplicada em nada] dia sem correção → nada a mudar`. Gravar com
`python3 $S/scripts/agent.py <instância> --licoes set "<itens, um por linha>"` (o bloco para de aparecer; o job-scout
usa o `--lessons set` dele) e mostrar em até 10 linhas. `--licoes propostas` lista as propostas abertas, que voltam na
lição seguinte até virarem aplicada ou recusada. Regra que vale para todos vai em `~/.config/watch-core/data/rules.md`.

## Modo teste

Config sem `"live": true` = modo teste (toda instância nova nasce assim): o tick é sempre dry, nada sobe para o Planou,
ganchos com efeito fora da pasta recusam e o runner não sobe. Serve para montar o config e conferir alguns ticks
(`python3 $S/scripts/agent.py <instância>`). Ligar é decisão do usuário: `"live": true` no config.

## Outros comandos

```bash
python3 $S/scripts/agent.py <instância> --dry           # tick sem gravar nada
python3 $S/scripts/agent.py <instância> --since 4h      # janela fixa nas fontes; nunca grava
python3 $S/scripts/agent.py <instância> --pending       # fila de pendências das fontes
python3 $S/scripts/agent.py <instância> --resolve pN    # tira um item da fila
python3 $S/scripts/agent.py <instância> --top <SIGLA>-N ... # Top do dia (até 3, na ordem; instância com code); --top - limpa
python3 $S/scripts/agent.py <instância> --migrate --dry # instância antiga (work-watch-<x>, job-scout, travel-agent) para ~/.config/agent; --undo volta
python3 $S/scripts/agent.py <instância> --export --dry  # o que levar a instância para outro computador exige (config, credenciais, logins, workspace, memória, repositórios, VPN, caminhos presos); não grava nada nem mostra segredo; --json para máquina
python3 $S/scripts/agent.py <instância> --export       # leva para outro computador: antes, escreva data/handoff.md (passagem de menos de 4 h; senão --sem-passagem); para o runner, grava o pacote cifrado no Drive (--out <pasta>); o Planou não é avisado
python3 $S/scripts/agent.py <instância> --restore <arquivo> --sem-planou [--bootstrap]  # no outro computador: pede a senha, nunca sobrescreve (departed/), troca o HOME, clona os repositórios com as mudanças, valida, confere os programas e ambientes que o agente usava (grava data/bootstrap.sh e mostra ok ou FALTA com o comando de instalar; com --bootstrap, ou depois com bash data/bootstrap.sh --install, recria os venvs e os node_modules da instância; pacote do sistema nunca: só o comando) e lista os logins; não liga o runner
```

## Sessão reiniciada

Rodar os passos de "Ao ser chamado" de novo (validar, ler, subir o runner). Com a fila ligada, `$PL fila ver` mostra o
que ainda está com o agente; retomar do passo em que parou.
