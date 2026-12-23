# agent

Plugin do Claude Code para os agents do time: um plugin, uma instância por agent. O que muda de um agent para outro
(fontes, ganchos, comportamentos, ferramentas, autonomia) está na configuração da instância. Desenho e plano de
migração: [docs/agent-plugin-design.md](../../docs/agent-plugin-design.md).

Estado (0.26.0): núcleo com runner, fila e conversa do Planou; instância dev de qualquer projeto pelo config (`repos` com testes, release, critério de pronto e `public`; `--brief` monta o pedido ao worker); comportamentos de desenvolvimento (`delegate-to-worker`, `batch-release`), revisão (`code-review`), QA (`acceptance-testing`), produto e sugestões; ganchos de release, deploy e saúde. work-watch, job-scout (desde a 0.59.0) e travel-agent (desde a 0.60.0) são instâncias deste plugin.

## Uma instância

```
~/.config/agent/<instância>/
  config/config.json      o que o usuário decide (modelo em skills/agent/config-example/config.json)
  config/instructions.md  regras da instância, lidas pela sessão
  secrets/planou.env      PLANOU_AGENT_KEY=... (0600)
  behaviors/<nome>/       comportamento só desta instância (opcional)
  adapters/<tipo>.py      fonte ou gancho só desta instância (opcional)
```

Sem `~/.config/agent/<nome>/`, vale a pasta antiga do agent (`~/.config/work-watch/<x>/`, `~/.config/<nome>/`).

## Usar

```bash
S=<pasta da skill agent>
python3 $S/scripts/agent.py <instância> --validate   # confere o config
python3 $S/scripts/agent.py <instância> --load       # o papel por camada (Regras, Instruções, Habilidades, Memória), na ordem de precedência
python3 $S/scripts/agent.py <instância> --public-repos  # os repositórios públicos (`public: true` e o `public_repos` antigo)
python3 $S/scripts/agent.py <instância> --export --dry [--json]  # inventário para levar a instância a outro computador: config e estado (segredos só por nome e tamanho), credenciais citadas no config e da máquina, o que precisa login de novo, workspace e memória (seguindo links), repositórios com mudanças sem commit e worktrees, VPN, caminhos presos a esta máquina e os programas e ambientes que o agente usa (comando, de onde vem e versão; venvs, SDK .NET, navegadores do Playwright); só lê
python3 $S/scripts/agent.py <instância> --export [--out <pasta>] [--passphrase-file <arquivo>] [--sem-passagem]  # leva a instância para outro computador: exige a passagem data/handoff.md de menos de 4 h (ou --sem-passagem), para o runner e grava a marca runner.stopped, empacota a instância sem cache/, as credenciais de fora citadas no config e as da máquina, o workspace (sem mídia acima de 20 MB), a memória do Claude Code e os repositórios (remote, branch e commit, patch das mudanças sem commit e os commits sem push) em tar | gzip | gpg AES256 com a senha da cópia diária (~/.config/planou-backup/passphrase), sem arquivo em claro em disco; grava em /mnt/<drive do Google Drive>/My Drive/Planou-backup/agentes (ou --out, ou AGENT_EXPORT_DEST), confere o sha256, põe o manifesto em claro ao lado (sem valores) e anota data/moved.json; o Planou não é avisado
python3 $S/scripts/agent.py <instância> --restore <arquivo> --sem-planou [--passphrase-file <arquivo>] [--cofre-chave-nova | --sem-cofre] [--bootstrap]  # no outro computador: pede a senha sem eco, decifra numa pasta 0700, manda a instância de mesmo nome para ~/.config/agent-provisioner/departed/, troca o HOME de origem pelo daqui, lista os caminhos /mnt que não existem aqui, clona os repositórios no commit e aplica as mudanças só em árvore limpa (senão deixa o patch ao lado), guarda o bloco planou em _planou_sem_planou, confere o cofre do Planou (a chave do cofre que veio no pacote contra a do Planou; quando ela não veio, não faz nem registra chave nenhuma e diz como seguir; chave nova só com `--cofre-chave-nova`, que derruba os acessos dados à antiga: seção Cofre de credenciais, "Outro computador"), roda --validate, grava e roda o `data/bootstrap.sh` (o que este computador já tem, o que falta e o comando de cada item; `--bootstrap` recria os venvs) e lista os logins; não liga o runner
python3 $S/scripts/agent.py <instância> --export --to-key <chave pública> --upload <id da mudança> [--sem-passagem]  # no computador de origem da mudança pelo Planou (o provisionador roda sozinho): o mesmo pacote do --export, cifrado com uma K sorteada e selada para a chave do destino, enviado ao Planou em partes de 32 MB com a credencial do provisionador; o mesmo comando de novo continua da parte onde parou (ver Levar pelo Planou abaixo)
PLANOU_JOIN_CODE=<código> python3 $S/scripts/agent.py [<instância>] --receive [--base-url URL] [--name NOME] [--bootstrap] [--cofre-chave-nova | --sem-cofre] [--aguardar-runner]  # no computador de destino da mudança pelo Planou (Levar para outro computador): par efêmero, 3 palavras, pedido com o código, download com Range e sha256, K aberta e o restore do --restore com ela, logins um por um; o mesmo comando de novo retoma (ver Levar pelo Planou abaixo); --receive --runner-ligado avisa o Planou que o runner subiu
python3 $S/scripts/agent.py <instância> --brief [repo] [--role batch-release] [--model sonnet|default] [--files "<arquivos>"]  # o pedido ao worker, só com o que o papel permite
python3 $S/scripts/team_agents.py list        # o time em ~/.config/team/agents.json (o que o `team` e o chief-of-staff leem)
python3 $S/scripts/team_status.py [--json]    # o time numa tabela: sessão, runner, último tick, tokens e versão (o `team-status`)
bash $S/scripts/team.sh <agente> [new]       # o launcher `team`: abre ou retoma a sessão do agente (uma por agente, com trava)
python3 $S/scripts/team_lock.py explain <agente>  # quem segura a trava do `team`: a sessão rodando ou um shell ocioso que sobrou
python3 $S/scripts/agent.py <instância> --evals      # casos de referência dos papéis da instância, em modo seco
python3 $S/scripts/agent.py <instância> --dono '<AAAA-MM-DD HH-MM-SS>' <agent>  # a gravação dessa hora passa a ser deste agent (nome ou apelido); data errada ou agent desconhecido: recusa sem gravar
python3 $S/scripts/agent.py <instância> --docs       # o manifesto da aba Papel do Planou, como o heartbeat manda
python3 $S/scripts/evals.py [comportamento ...]      # os mesmos casos, de todos os comportamentos do plugin
python3 $S/scripts/agent.py <instância>              # um tick (modo teste = dry)
bash $S/scripts/runner.sh <instância>                # runner em background (instância live)
bash $S/scripts/runner.sh <instância> stop
```

Parar de propósito (PLN1305): o `stop` que derrubou um runner e não foi seguido de um novo start em 90 s
(`RUNNER_STOP_GRACE_S`) avisa o Planou com `session_closed`, em vez de deixar o agente mudo até o alerta "sem sinal"; o
relançamento (`stop` e subir de novo) não manda nada, porque o `session_closed` fecha os workers abertos como
interrompidos. Um start que já pegou a trava (`runner.lock`) e ainda está subindo conta como relançamento, e o aviso
também não vai quando a sessão já fechou depois do stop (o `team` já mandou `exited`, `crash` ou `paused`) nem quando
o stop vem da passagem para outro computador (`export_pack.py`, `RUNNER_STOP_NOTICE=0`). Todo `session_closed` (runner,
`team`, janela do funcionário) leva o motivo (`stopped`, `paused`, `removed`, `moved`, `exited`, `window_closed`,
`crash`, `unknown`) em `close_reason`, que só vai quando o contrato `/v1` copiado no plugin tiver o campo: até lá o
heartbeat sai como antes, e o runner anota no `avisos.log` dele o motivo e se o heartbeat foi, falhou ou ficou de fora.

Runner esquecido (PLN0383): o plugin traz um hook Stop do Claude Code (`hooks/hooks.json`, `scripts/stop_guard.py`).
No fim de cada turno de uma sessão de agente (a instância vem do `TEAM_AGENT` do launcher ou do
`cache/planou/transcript.path`), se esta sessão subiu o runner em background, não o parou com `stop` e nenhum runner da
instância está vivo, o hook segura o fim do turno e manda relançar com `FIRST_NOW=0`. Runner parado de propósito fica parado: o `runner.sh <instância> stop` (da sessão, de outro terminal ou do Desligar do Planou pelo provisionador) deixa `cache/runner/runner.stopped`, o hook fica quieto enquanto ela existir e o runner apaga a marca quando sobe. O runner continua sendo task da
sessão (é o fim dele que acorda a sessão; um runner subido por fora não acordaria ninguém). Não insiste: nunca com
`stop_hook_active` e, se o bloqueio não trouxe o runner de volta, só de novo depois de 30 min
(`AGENT_STOP_GUARD_BACKOFF_S`). Sessão que não é de agente, instância em modo teste ou config inválido: nada. Não pega
turno interrompido com Esc (o Stop não roda). Como entra: o launcher `team` (também sob a janela do funcionário) passa o hook ao
`claude` com `--settings`, porque as skills ficam em links em `~/.claude/skills` e não como plugin instalado; o
`hooks/hooks.json` cobre quem instalou como plugin e fica de fora quando a cópia do launcher roda (`TEAM_STOP_GUARD=1`).
Sessão aberta sem o launcher e sem o plugin instalado não tem o hook.

Programas e ambientes no outro computador (PLN1234): o pacote não leva programa instalado, só a lista. O `--export --dry`
mostra, no grupo "Programas e ambientes", os comandos citados no config, no `instructions.md`, no `CONTEXT.md`, nos
adapters e nos comportamentos ligados (lista fixa: openconnect, chromium, sqlcmd, az, gh, node, dotnet e outros; mais o
programa de cada comando do config que existe no PATH), com caminho, origem (apt, npm global, `~/.dotnet`,
`~/.local/bin`, venv) e versão, além dos venvs com as bibliotecas, dos SDKs do .NET e dos navegadores do Playwright.
Entra só o nome do programa e onde foi citado, nunca o texto da linha, e nenhum programa do config é executado. Do
bloco `vpn` do config entra só o cliente de VPN que ele nomeia (openconnect, openvpn, wireguard) e a chave, nunca um
valor. O
`--restore` grava `data/bootstrap.sh` e o roda só para conferir: `ok` ou `FALTA` com o comando de instalar. Com
`--bootstrap` (ou depois, `bash data/bootstrap.sh --install`) ele recria os venvs e roda o `npm` nas pastas da
instância com `package.json`; pacote do sistema (apt, sudo), instalador baixado da rede e pacote global do npm nunca
são instalados por ele, só o comando aparece. O script pode rodar de novo e sai com 1 enquanto faltar algo; item
faltando não muda a saída do restore. Limites: programa citado só num comportamento do plugin aparece mesmo sem uso;
script de `~/.local/bin` só é listado; biblioteca de build local (`+cu121`) entra pela versão pública; pacote de versão
anterior não traz a lista.

Levar pelo Planou, lado do computador de origem (PLN1386, entrega 2 da PLN1374; a API é a do Planou em
`/v1/provisioner/moves`): quando a pessoa confirma "É este computador" na página do funcionário, o provisionador deste
computador vê a mudança na lista, espera a passagem (`data/handoff.md` de menos de 4 h, até 5 min depois de confirmada;
passou disso, segue com `--sem-passagem` e anota no log do provisionador, já que o Planou não tem passo que a origem
escreva) e roda, em segundo plano e numa sessão própria, `agent.py <instância> --export --to-key <chave pública>
--upload <mudança>`. Ele faz as mesmas conferências do `--export`, para o runner (marca `runner.stopped`) e monta o
mesmo pacote (tar, gzip, gpg AES256), mas com a senha de uma K de 32 bytes sorteada na hora, entregue ao gpg por pipe
(`--passphrase-fd`: a K nunca vai a disco nem a argumento) e selada para a chave do destino (`crypto_box_seal`). Só o
pacote cifrado e a K selada ficam em `~/.cache/agent-export/move-<mudança>` (pasta 0700, arquivo 0600); o pacote para de
ser montado assim que passa do teto do Planou (`max_bytes`, 2 GB), e aí a mudança falha com "mande pelo Drive". Envia em
partes de 32 MB (`PUT .../parts/<n>` com o sha256 de cada parte; a parte que o Planou já tem com o mesmo sha256 é
pulada) e fecha com `complete` (partes, tamanho, sha256 do todo e a K selada); depois grava `data/moved.json` com o id
da mudança e apaga a pasta. Endereço e credencial são os do provisionador (`~/.config/agent-provisioner`), então a
origem no computador do Planou envia pelo endereço local. Uma mudança por vez; o envio que parou (rede, reinício do
serviço) roda de novo e continua do pacote já cifrado, sem reenviar as partes aceitas; depois de 5 tentativas a mudança
é dada como falha. O envio que parou por falta de passagem (saída 8) não conta tentativa, e o seguinte vai com
`--sem-passagem` quando a espera de 5 min já passou. Se a pasta do envio se perde depois de o Planou aceitar partes, o
envio seguinte monta um pacote novo; quando ele dá menos partes que o anterior, o Planou recusa as partes a mais e a
mudança falha (peça de novo na página). Desde que o envio cria a pasta (o runner já está parado) até a mudança acabar,
o runner fica parado: um runner religado no meio (à mão ou pela janela do funcionário) é parado de novo no passe
seguinte, durante o empacotamento, o envio das partes, a espera entre tentativas e enquanto o pacote está no Planou.
Se a mudança termina sem ir (cancelada na página, falhou ou venceu), o provisionador para o envio, apaga a pasta, tira a
marca `runner.stopped` e o `data/moved.json` dessa mudança e, se o runner estava ligado e não está mais, avisa a janela
do funcionário (`~/.config/team/<nome>.restart`): a sessão abre de novo e liga o runner. Só uma vez por mudança, e só
se foi ele que parou o runner (um envio que acabou antes de parar o runner, como na saída 8, não mexe na janela). Saídas do `--upload`: 0 enviado; 2 uso ou chave que não é a da mudança; 3 Planou fora do ar (rode de
novo); 5 pacote ou recusa do Planou (avisado ao Planou); 7 runner não parou; 8 sem passagem; 10 a mudança não espera
mais o pacote; 11 acima do teto (avisado: mande pelo Drive); 12 outro envio da mesma mudança rodando.

Levar pelo Planou, lado do computador de destino (PLN1381, entrega 3 da PLN1374; a API é a do Planou em `/v1/move`):
`agent.py [<instância>] --receive` recebe o funcionário que a pessoa mandou em "Levar para outro computador", sem Drive e
sem senha digitada. O código de uso único vem do ambiente (`PLANOU_JOIN_CODE` ou `PLANOU_MOVE_CODE`, tirados do ambiente
assim que lidos) ou da entrada padrão (sem eco num terminal); nunca de argumento (é recusado) nem de log. Num script
(o comando de entrada, `curl ... | sh`) o código vai sempre no ambiente: sem ele, a entrada padrão de um pipe é o
próprio script, e uma linha dele seria lida como código. Sem `<instância>`, o nome vem do pacote. Antes de gastar o código ele confere o gpg, a libsodium (a do cofre) e o endereço do
Planou (`--base-url` ou `PLANOU_BASE_URL`, padrão https://app.planou.com; http só na própria máquina). Gera um par X25519
efêmero e guarda a chave privada em `~/.cache/agent-move/<mudança>` (pasta 0700, arquivos 0600) antes do pedido, mostra
o hostname e as 3 palavras da chave pública (a página mostra as mesmas: só confirme lá se baterem), troca o código pela
credencial da mudança (`POST /v1/move/claim`; palavras diferentes das daqui param tudo) e acompanha a mudança até a
pessoa tocar "É este computador" e a origem enviar o pacote. Baixa o pacote com `Range` (download cortado continua de
onde parou, na mesma execução e na próxima), confere tamanho e sha256 do arquivo inteiro antes de abrir, abre a K com
`crypto_box_seal_open` e roda o mesmo restore do `--restore` com a senha da K entregue ao gpg por pipe (a K nunca vai a
disco nem a argumento). Diferenças do `--restore`: o bloco `planou` fica no config (o funcionário é o mesmo no Planou),
o endereço do Planou que o runner usa (`planou.base_url` do watch-core deste computador) passa a ser o que o `--receive`
usou, quando falta ou é outro (o do pacote é o da origem e pode ser local, `http://localhost:...`), com o antigo dito na
saída; o `planou.enabled` do watch-core é ligado quando falta, e um `false` escrito fica, com aviso (PLN1417),
`data/restored.json` leva o id da mudança e os logins pessoais são pedidos um por um no terminal (Enter quando terminar,
`p` para pular; sem terminal, todos ficam como falta). Conta os passos ao Planou (`downloaded`, `restored`, `logins`, com
"1 de 3; falta login de X (comando)" no detalhe), apaga a chave privada e o pacote logo depois do restore e, no fim, a
credencial e a pasta. Com `--aguardar-runner` só a credencial fica (0600) até `agent.py <instância> --receive
--runner-ligado` avisar o Planou que o runner subiu (passo `runner`) e apagá-la; sem isso, o Planou encerra a mudança
sozinho quando a credencial vence. O mesmo comando de novo retoma: com a credencial guardada não precisa do código; o
pedido cuja resposta se perdeu segue com a mesma chave; `data/restored.json` (com o id da mudança, um resumo do código,
nunca o código, e a lista dos logins) pula o restore e só avisa o Planou do que faltou; depois do fim, sai com 0 sem
fazer nada. Só pacote recusado (sha256 ou gpg) ou K que não abre conta erro ao Planou (a mudança falha lá e a origem
religa o runner); queda de rede, interrupção ou erro local ao abrir o pacote (disco cheio, saída 13) nunca. A chave e a
credencial de um pacote recusado só saem depois que o Planou aceita o erro (200) ou que o fim é comprovado; sem isso sai
só o pacote recusado, com saída 3, e o mesmo comando de novo baixa outra vez e avisa o Planou. Mudança que terminou na página (cancelada, falhou ou venceu)
não deixa nada aqui: chave privada, credencial e pacote são apagados assim que o fim é comprovado (estado da mudança,
404 com `move_not_found` do Planou (um 404 de proxy não conta, nem o `not_found` genérico de um Planou sem as rotas da
mudança: a chave fica, saída 3), prazo da credencial, ou um 401 conferido pelo pedido com o código, que o Planou recusa
com `invalid_code` numa mudança que terminou mal; um 401 sozinho pode ser outro comando neste computador que pegou credencial nova, e sem o código a
pasta fica até o prazo da credencial acabar). O "Para ligar" só aparece depois de o Planou aceitar o passo `restored`
(`move_told` no `data/restored.json`); a cópia restaurada de uma mudança que terminou antes disso vai para
`~/.config/agent-provisioner/departed/<instância>-<data>-mudanca-encerrada`, inteira (segredos e dados ficam, como em
toda cópia do `departed/`) e com `runner.stopped` (a origem religa o runner, e dois runners do mesmo funcionário nunca
podem existir); o que o restore pôs fora da pasta da instância (workspace, repositórios, memória, credenciais do
computador) fica onde está. Sem a pasta da mudança (o prazo da credencial acabou pelo relógio daqui), quem decide é o
pedido com o código: `invalid_code` põe a cópia de lado; `code_used` (a mudança segue viva no Planou) deixa a cópia onde
está, sem ligar o runner, e a saída diz o que conferir na página. Mudança que terminou bem responde ao pedido com o
código com `409 move_done` (Planou v0.221.0), em qualquer dos pedidos (retomada depois de um 401, 401 no meio do caminho
ou sem a pasta da mudança): com a cópia restaurada neste computador (`data/restored.json` ou a instância da pasta da
mudança), ela é daqui, ganha `move_told`, a chave e a credencial são apagadas e a saída é 0, nunca para o `departed/`; o
"Para ligar" só aparece se o runner dela não está ligado. Sem cópia aqui, a mudança foi concluída em outro computador:
saída 14, e só a pasta que esta execução criou sai. Saídas: 0 ok; 2 uso; 3 Planou sem resposta, download
cortado ou pacote recusado que o Planou ainda não soube (rode de novo); 4 sem código ou código inválido; 5 sem gpg ou libsodium; 6 código já usado por outro computador; 7 a
mudança terminou na página (a cópia restaurada vai para departed/) ou a credencial parou de valer; 8 palavras diferentes; 9 o prazo acabou; 10 pacote recusado (e o Planou soube);
11 runner da instância de mesmo nome ligado; 12 pacote de outra instância; 13 restore parado no meio ou erro local ao
abrir o pacote, como disco cheio (chave, credencial e pacote ficam: rode de novo); 14 mudança já concluída em outro
computador. O formato comum
com a origem (par, K, K selada, senha da K, palavras) fica em `scripts/export_move.py`.

Funcionário levado para outro computador (PLN1215, com o Planou da PLN1213): o heartbeat leva o `host` e o long poll de
eventos manda `?host=` com o mesmo nome. Quando o Planou responde `moved` (`to_computer`, `at`), porque o funcionário saiu
deste host, o runner sai de vez com `== MUDOU DE COMPUTADOR: <instância> agora roda em <computador>; runner parado aqui`
no `tick.out` e na saída, grava `data/planou-moved.json` e a marca `cache/runner/runner.stopped` (o hook Stop fica quieto) e não
manda heartbeat de acordada nem confirma eventos (a confirmação daqui tiraria eventos do outro computador). Todo start
com o Planou ativo faz um heartbeat antes do canário e do tick pesado, mesmo sem `data/planou-moved.json` (o computador que
estava desligado, dormindo ou sem runner na hora da mudança fica sabendo ali): `moved` = não sobe. Com
`data/planou-moved.json` e o Planou sem resposta também não sobe (`mudou para <computador> (ultimo aviso do Planou em <data>);
Planou sem resposta agora`); sem o arquivo e sem resposta, sobe como antes (nunca para por dúvida). Antes de um tick
pesado, quando o último poll respondido é mais velho que `MOVED_STALE_S` (padrão 3 passos + 60 s: a volta do sono), o
mesmo heartbeat de novo (poll que falhou ou foi cortado não conta como resposta). O tick pesado busca os eventos deste
host antes das fontes (só enche a caixa local, sem confirmar nada) e, com `moved`, acaba ali sem rodar fonte nenhuma;
se o `moved` só chega no poll depois das fontes (mudou enquanto elas rodavam), o tick acaba ali: nada de ganchos,
publicação, sincronia de tarefas e pedidos, ferramentas, papel, foco ou heartbeat vai ao Planou. Um
`data/planou-moved.json` gravado em outro host (veio num pacote de export) é apagado com aviso, no runner e no provisionador.
Um heartbeat respondido sem `moved` (o funcionário voltou para este computador no Planou) apaga o arquivo. O provisionador para o runner (com a marca) do funcionário adotado só pelo `data/planou-moved.json`,
nunca porque o inventário deixou de listá-lo. O `data/moved.json` é outra coisa: o recibo do `--export` no computador
de origem, que nada disto lê nem apaga e que nunca para o runner (voltar com `bash runner.sh <instância>` sobe
normalmente, como o export ensina). Planou sem o campo `moved`, ou erro: nada muda; o runner só para com o `moved` explícito (`watch_core.planou moved` saindo 0 com a linha `== MUDOU DE COMPUTADOR`), nunca por erro dessa conferência. O provisionador manda o mesmo `host` no pair e em todo inventário (o Planou guarda o último, o que cobre hostname mudado; um Planou anterior ignora o campo), e o pacote do `--export` nunca leva o `data/planou-moved.json`. Limite:
um runner fixado pelo canário numa versão anterior só passa pela conferência do start; o laço dele não manda `?host=`
nem lê o `moved` até a versão fixada ter esta mudança.

O launcher `team` mora em `scripts/team.sh` desde a 0.49.1 (PLN0215). O `~/.local/bin/team` é só um atalho que roda o
arquivo da cópia do plugin em uso, e o `git pull` nessa cópia já atualiza o launcher:

```bash
#!/usr/bin/env bash
exec bash "<cópia do repositório>/plugins/agent/skills/agent/scripts/team.sh" "$@"
```

O shell que o launcher deixa (depois do "já está rodando" ou quando o claude sai) nunca fica com a trava. Se a trava
estiver presa por um shell ocioso de um launcher antigo, o `team` diz o pid, o terminal e como liberar (fechar aquele
terminal, ou `kill -KILL <pid>`; um `kill -HUP` não basta), e o `team-status` mostra "trava de shell ocioso" em vez de
sessão aberta.

Drive do Windows sem resposta (`/mnt/<letra>`, PLN0236): um stat ou open num drive que parou de responder deixa o
processo em estado D para sempre (nem o `kill -KILL` derruba). Por isso o tick confere antes, num processo filho com
prazo (`scripts/drive_probe.py`, 5 s), os caminhos de cada fonte que moram num drive (os do config da fonte, o
workspace e, na `gravacoes`, as pastas de vídeo e de arquivo): drive sem resposta vira `FONTE QUEBRADA (<fonte>): drive
<X> sem resposta` e o tick segue com as outras fontes. O `team-status` lê as travas pelo nome do link em
`/proc/<pid>/fd`, sem seguir o link, e não lê a pasta do runner num drive sem resposta ("drive X sem resposta"). A
sonda que ficou presa não é refeita a cada tick enquanto estiver viva (`~/.cache/agent/drive-probe/<X>.pid`).

Arquivo num drive do Windows (PLN0245): a pasta pode responder e um arquivo dentro dela não. Toda leitura que as fontes
fazem num `/mnt/<letra>` passa por `watch_core/slowfs.py`, num processo filho com prazo (20 s, `AGENT_FS_READ_S`):
prazo estourado vira `FONTE QUEBRADA (<fonte>): drive <X> sem resposta (lendo <arquivo>)`. Na `gravacoes`, as pastas de
vídeo e de arquivo são lidas só por metadados; um vídeo só é aberto (`ffprobe`, uma vez), transcrito ou arquivado
quando tamanho e data não mudaram desde o tick anterior e a data tem mais de 60 s (`ATA_ESTAVEL_S`), sem `.part` ou
`.tmp` ao lado. São sempre duas leituras iguais com pelo menos esses 60 s entre elas (PLN1298): a primeira vez que a
gravação aparece, dois ticks colados e um registro guardado sem a hora da leitura (de uma versão anterior) não bastam:
a contagem começa ali. Arquivar apaga o original da pasta de vídeos e pede mais: o mesmo tamanho e a mesma data por pelo
menos 10 min (`ATA_ARQUIVAR_S`, ou `recordings.archive_s` no config), porque uma gravação pausada, ou um drive que
devolve tamanho e data atrasados, parece parada em 60 s. Essa chave só aumenta a espera do arquivamento: o mínimo são os
10 min (600 s), e um valor menor, zero, negativo ou que não é número fica em 10 min, seja qual for o `ATA_ESTAVEL_S`. O
`ATA_ESTAVEL_S` (ou `recordings.stable_s`) que não é um número maior que zero volta para 60 s. Parada há 2 min, a gravação é transcrita e fica onde está;
parada há 10 min, com a ata pronta, vai para o arquivo. A cópia nova é comparada byte a byte com o original, em blocos, antes
de ganhar o nome final. A cópia para a pasta de arquivo roda num processo à parte (`watch_core/archive_job.py`), fora do tick.
O original só sai da pasta de vídeos depois de lido de novo nesse processo e de bater com a cópia do arquivo (PLN1297):
o tamanho anotado pelo tick nunca decide apagar. Gravação que mudou de tamanho desde o registro ou durante a cópia fica
onde está, e o tick avisa com `arquivar: origem mantida: ...`; cópia parcial que ficou no arquivo é refeita.

Fonte lenta (PLN0385): o estado é gravado ao fim de cada fonte, e não só no fim do tick, para que o tick morto pelo
teto do runner não congele o cursor das fontes que já terminaram. Cada fonte tem um orçamento de tempo: metade do teto
do tick (`min(600, interval_s - 20)`), ou `source_budget_s` no config (segundos, número 0 ou mais; 0 desliga só o
orçamento por fonte); e o laço das fontes, com ou sem ele, não começa fonte nova depois de três quartos do teto (com orçamento, a fonte em
andamento também é cortada nessa marca), deixando o resto para ganchos, Planou e saída. Fonte que passa do orçamento é interrompida (SIGALRM),
volta ao estado de antes do tick e sai como `FONTE QUEBRADA (<fonte>): FONTE LENTA: passou de Ns...`, com o mesmo
silêncio de repetição de uma fonte quebrada (`broken_repeat_min`); o próximo tick retoma do cursor do último que
terminou. Fonte que sempre passa do orçamento precisa trabalhar em partes: limite de itens por tick, ou cache num
arquivo próprio (o que ela gravou no `state.json` volta junto com o estado). Fonte que sonda em paralelo usa
`watch_core/pool.py` (`mapa`), que no corte cancela as chamadas da fila sem esperar as que estão em andamento (o Teams
usa). Ganchos e Planou rodam com o tempo que sobra do teto (até nove décimos dele): ao estourar, o resto é pulado, sai
`AVISO (tick): sem tempo para ...` e a saída do tick é impressa assim mesmo, com os itens das fontes, que já estão
gravados. O teto é o mesmo `timeout` que o runner dá ao tick (ele passa `AGENT_TICK_CEILING_S`, já encurtado perto do
fim do ciclo). O `AVISO (tick)` sozinho não acorda a sessão: vai para o `avisos.log` e sai junto na próxima acordada.

Gancho que falha (PLN1503): o erro de um gancho, inclusive `SystemExit`, sai como `FONTE QUEBRADA (<gancho>): <causa>`
(exit 2, com o mesmo silêncio de repetição) e só ele fica de fora do resto do tick. A volta (`RECUPERADO` no
`avisos.log`, `FONTE RECUPERADA` na saída) só é anunciada por um tick que terminou (exit 0 ou 2): tick que morreu não
diz nada sobre as fontes, e o anúncio fica para o próximo tick bom.

Tick preso (PLN0241): se mesmo assim o tick pesado ficar preso (estado D, ou sem terminar), o runner não espera por ele
para sempre. Ele confere o processo por `/proc`, sem `wait` bloqueante, e depois de `RUNNER_TICK_STUCK_S` (padrão: o
teto do tick mais 30 s, e nunca depois do fim do ciclo) deixa o tick para trás: anota em `cache/runner/tick.preso` (pid,
início, estado e o `wchan` da thread em D), abre um alerta médio no Planou "tick de <instância> preso (<wchan>)", um por
pid, e acorda a sessão uma vez com `== TICK PRESO (pid, desde, wchan)`. Enquanto esse processo viver, nenhum tick novo
abre (a conferência volta a cada minuto, sem acordar); quando ele some, a linha `tick preso ... terminou` vai no próximo
acordar. Chamada ao Planou presa por mais de 60 s (`FG_MAX_S`) também é deixada para trás, com uma linha no `avisos.log`.

Linha dura do ciclo (PLN0235, PLN0237): toda saída do runner vem antes de `RUNNER_MAX_S` + `RUNNER_MARGIN_S` (padrão
25 + 4 min = 29 min), antes do limite de 30 min das tasks em background do Claude Code. Os últimos `RUNNER_RESERVE_S`
(padrão 120 s) ficam para o que vem depois do tick pesado. Um tick pesado só começa quando o teto dele (mais os 20 s do
`timeout -k`) acaba antes disso, e o teto é limitado para caber sempre num runner recém-lançado; tick vivo nessa hora é
tick preso. Depois do tick, cada passo (blocos agrupados, rollout, chamadas ao Planou) só usa o tempo que sobra, e o
rollout fica para o próximo tick quando falta tempo. Uma espera longa do Planou pendurada também é cortada nessa hora.

Blocos agrupados (PLN0247): um comportamento pode declarar em `behaviors/<nome>/wake.json` (e a instância acrescentar
com `"wake"` no `config.json`, mesmas chaves) blocos que não acordam a sessão sozinhos. O runner tira esses blocos do
tick pesado e os guarda em `data/retido.json` (`hold`: todos; `latest`: só a cópia mais nova, e sai quando o tick
não o imprime mais); a próxima acordada, qualquer que seja (outro bloco no tick, Planou, tick preso), traz o que está
guardado no topo do `tick.out`, como conteúdo a tratar, e só então apaga o arquivo. O guardado acorda sozinho com uma
linha `urgent`, quando o bloco mais velho passa de `hold_max_min` (padrão 180), quando passa de `hold_max_kb` (padrão
64; nada é descartado) e no primeiro tick pesado de uma sessão. Tick que só guardou entra no `metricas.tsv` como tick
vazio. `broken_repeat_min` diz quando uma `FONTE QUEBRADA` já conhecida acorda de novo (padrão 60; 0 = só fonte nova, ou
a que quebrou de novo depois de voltar). O job-scout agrupa as vagas que passaram no filtro (`== VAGAS`, `== MERCADO`,
`== RECOMENDADAS`), os pedidos de reputação e de processo seletivo, o `== GMAIL ATRASADO` e a linha de sincronia do
Notion; TOP APPLICANT acorda na hora. Regras: `python3 $S/scripts/wake.py rules --root <pasta da instância>`.

Na sessão: `/agent <instância>` (skill `agent`).

Decisão com recomendada que cabe na autonomia (o `can` do config e o da tarefa, valendo a mais restrita) não trava o
agente: ele segue a recomendada, avisa em uma linha e registra a decisão já tomada no Planou com
`watch_core.planou ... pergunta --auto --title "..." --option "A=..." --option "B=..." --recommended A`, que manda um
registro "Decidi: <pergunta> -> <opção>": comentário na tarefa, quando há tarefa, ou, sem tarefa, um alerta que
expira em 3 dias. Alerta de problema que continua (fonte quebrada, token vencendo) e que o Planou cancelou por expirar volta a ser aberto no tick seguinte, com chave nova e no máximo uma vez por dia; cancelado pela pessoa não reabre. Nada fica esperando em Precisa de você. O que está em `ask_first` ou
`never` (mensagem a pessoas, merge não aprovado, produção, apagar dado ou segredo, criar conta, abrir o navegador) e o
que depende de uma ação pessoal do usuário continuam como pedido com opções.

Pedido sobre a tarefa de uma pessoa (`pergunta ... --task <PID>`) libera ao agente só aquela tarefa, enquanto o pedido
está aberto e até 24 h depois da resposta (Acesso pelo pedido, Planou 0.84): comentar (`comentario <PID>`), mudar a
coluna (`tarefa estado <PID> "<coluna>"`) e ler os anexos (`anexo ver <PID>`, `anexo baixar <PID> <anexo> [--out
<caminho>]`). Nunca conclui, nunca mexe no backlog e nunca leva para coluna com dono; cada recusa sai em palavras.
Tarefa em Aguardando (Planou 0.110.0): o sync manda `waiting.until` ("olhar de novo em") só quando a fonte traz uma data real
(`aguardando_ate` ou o prazo da própria ação), e `tarefa estado <PID> Aguardando --until AAAA-MM-DD` faz o mesmo na mão;
quando o Planou devolve a tarefa para A fazer, o agente acompanha e o sync seguinte não a reabre em Aguardando.

Trabalho que o agente faz na sessão sem ter vindo de fila nem de fonte (um MR, uma investigação, um merge, uma operação
num cluster) vira tarefa dele no Planou, sem depender do Notion: `tarefa nova --title '...' [--evidence <link>]
[--done]` devolve o PID (o custo da sessão vai para ela enquanto está aberta) e `tarefa concluir <PID> --evidence
'...'` fecha com a evidência. Com `--fila` a tarefa nasce atribuída ao agente e já começa, e aparece na aba Fila do
funcionário (limite cheio: fica na fila até abrir vaga). `--fila` precisa da fila ligada na instância
(`planou.task_queue`); sem ela o comando recusa e nada é criado. O mesmo título no mesmo dia é a mesma tarefa;
`worker start --task <PID>` liga o worker.
Com `confidentiality: minimum` sobe só "Agente <data>:<código>" (título e slug em hash, sem o link da evidência e sem `--area`).

Promessa do usuário numa conversa (Planou 0.198, PLN1218): quando o agente lê uma fala do próprio usuário com
compromisso explícito ("te mando a proposta amanhã"), `promessa --quote - --title '<tarefa no infinitivo>' [--channel
<onde>] [--with '<com quem>'] [--said-at <ISO 8601>] [--due AAAA-MM-DD] [--project SIGLA] [--source-key '<id da
mensagem>']` abre o pedido do tipo promessa em Precisa de você: OK vira tarefa do usuário, Fazer por mim vira tarefa do
agente pela fila e Ignorar descarta. A frase vai como foi dita (até 1000 caracteres; acima o comando recusa, nunca
corta), `--channel` e `--with` são cortados em 60 e 120 como o Planou faz, `--due` só com data real, e sem `--project`
vale o projeto da instância. A mesma `--source-key` (sem ela, a mesma frase, com quem e onde) é a mesma promessa e não
sobe duas vezes (`cache/planou/promises.json` e a chave de idempotência). Em Mínimo nada sobe e a saída diz `ESPERE:`;
o 422 `policy_denied` do Planou é definitivo: fica gravado e aquela promessa não vai de novo. A resposta chega pelo
evento `promise_answered`, aplicado pelo tick como os outros, numa linha `-- PROMESSA pm-N <PID>: virou tarefa do
usuario | passada para o agente | ignorada`; a passada para o agente chega também pela fila de sempre, então a linha só
informa. Quando a sessão chama o comando: comportamento `work-triage`, seção "Promessas do usuário".

A confidencialidade em vigor é a mais restrita entre `planou.confidentiality` do config e a ficha do funcionário no
Planou (`minimum` < `title` < `detail`): a resposta do heartbeat diz a da ficha, o plugin guarda em
`cache/planou/confidentiality.json`, nunca escreve no config e avisa uma vez (`AVISO (planou)`) quando os dois divergem.
Um Planou antigo não responde o nível e vale só o config.

O que mudou na entrega (Planou 0.193.0, PLN1182): `fila in_review|handoff <PID> --changes <arquivo> [--repo <pasta>]
[--base <ref>] [--head <ref>]` manda a lista arquivo por arquivo. O arquivo é do worker, uma linha por arquivo,
`<caminho><TAB><frase>` (frase de uma linha para quem usa, cortada com reticências em 120 caracteres); o brief do worker
de desenvolvimento pede em `<git common dir>/planou-changes/<branch com / trocada por ->.tsv`, fora da árvore versionada
e que fica mesmo depois de removida a worktree. O plugin tira o patch de cada caminho de `git diff <base>...<head> --
<caminho>` na raiz do repositório de `--repo` (padrão: a pasta atual, `origin/main` e `HEAD`; só o que está commitado;
`--repo <repositório> --head <branch>` serve sem a worktree), deixa de fora binário (e as extensões que o Planou
descarta: captura, PDF, fonte, pacote...), caminho que não está no diff (com aviso) e o que passa de 50 arquivos (a
saída diz quantos), e manda só `lines_total` quando o patch passa de 400 linhas ou 32 KB (e nos maiores, se a lista
passar de 256 KB). Confidencialidade: o diff é conteúdo do repositório, como o corpo de um item, e só sobe em `detail`;
em `title` vão caminho, frase e tamanho, sem patch; em `minimum` nada vai (nem o git roda). Sem `--changes` o campo não
vai e a lista guardada no Planou fica como estava; lista que não sobra nada (ou git que falha) também não vai, com um
`AVISO (planou)`, e a entrega segue. Um Planou que recusa o campo recebe a mesma entrega sem ele, e a linha
`O QUE MUDOU: N arquivo(s) na entrega` só sai quando a lista foi (com a contagem do que foi, depois do corte de 256 KB).

## Instalar com um comando

Num computador novo, um comando instala o plugin (e um Python portátil, se o computador não tiver o python3) e o
provisionador local como serviço do usuário, e no fim pede o código de pareamento do Planou (Time › Computadores). Sem conta nova e sem segredo no terminal: o código é digitado oculto e vai para o
`provisioner.py pair` pela entrada; a credencial vai do Planou direto para um arquivo 0600.

Linux, WSL e macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/davibauer/planou-agent/main/install.sh | sh
```

Windows (PowerShell; os agentes rodam no WSL, que precisa estar instalado com uma distribuição e o seu usuário Linux):

```powershell
irm https://raw.githubusercontent.com/davibauer/planou-agent/main/install.ps1 | iex
```

| O quê | Linux e WSL | macOS | Windows |
|---|---|---|---|
| Python | o `python3` do sistema (3.8 ou mais novo); sem ele, o CPython 3.12 portátil do python-build-standalone (versão e SHA-256 fixados no `install.sh`) em `~/.local/share/planou/python` | igual (sem as Command Line Tools, o `/usr/bin/python3` não conta) | igual, dentro do WSL |
| plugin agent | cópia em `~/.local/share/planou/claude-plugins`: o `.tar.gz` da última Release do planou-agent, conferido pelo `.sha256` dela, sem git (uma cópia git continua git; `--git` pede git numa cópia nova), as skills `~/.claude/skills/agent` e `work-watch` apontando para ela, o `team` e o `planou-agent` em `~/.local/bin` e o `~/.config/team/agents.json` vazio | igual | igual, dentro do WSL |
| extensão Team Terminals | só com `--vscode`: `extensions/vscode-team-terminals/dist/team-terminals.vsix` por `code --install-extension`; depois ela se atualiza sozinha da mesma cópia | igual | ligada pelo `install.ps1` (menos com `-NoVSCode`), pelo `code` do WSL |
| provisionador | `systemd --user` (`agent-provisioner.service`) | `launchd` (`~/Library/LaunchAgents/app.planou.agent-provisioner.plist`, log em `~/Library/Logs/agent-provisioner.log`) | tarefa agendada do usuário, ao entrar no Windows, que roda o provisionador no WSL (`provisioner/wsl-provisioner.sh`) e mantém o WSL de pé; com o systemd ligado no WSL, a unit roda e a tarefa só mantém o WSL |

- Rodar de novo atualiza tudo: a cópia (a Release nova, ou `git pull --ff-only` numa cópia git), a extensão e o
  serviço. Computador já conectado mantém a credencial e não pede código; o serviço reinicia na versão nova. Sem rodar
  de novo, o provisionador atualiza sozinho a cópia do instalador (`auto_update`, ligado no `config.json` que o
  instalador grava): a cópia sem git pelo arquivo da Release e, desde a PLN0352, também a cópia que é um clone git
  limpo do davibauer/planou-agent na `main`, por fast-forward até a tag da Release
  ([docs/provisioner.md](docs/provisioner.md#atualização-sem-git-pln0297)).
- `planou-agent <nome>` abre o funcionário naquele terminal e religa a sessão na mesma janela quando ela acaba (rotação
  diária, versão nova, `/exit`, queda); uma janela por funcionário. É onde o comando de adicionar funcionário do Planou
  termina.
- O que não é do instalador fica como está: uma skill `agent` que já aponta para outra cópia, um `team` que já existe
  e um `agents.json` que já existe.
- O serviço só liga depois do pareamento. Sem terminal (ou com Enter vazio), o instalador mostra o comando para
  conectar depois: `python3 <cópia>/plugins/agent/skills/agent/scripts/provisioner.py pair --base-url <Planou>`
  (sem o código no comando: ele pergunta, oculto).
- Opções: `curl ... | sh -s -- --base-url URL` (padrão `https://app.planou.com`), `--vscode`, `--no-pair`,
  `--service none`, `--dir DIR`, `--git`, `--ref REF`; no Windows, `-BaseUrl`, `-Distro`, `-NoVSCode`, `-NoPair` (com
  `& ([scriptblock]::Create((irm <url>))) -BaseUrl URL`). A lista inteira está no começo de cada script.
- Pré-requisitos: bash e `curl` (ou `wget`), e o Claude Code (`claude`) para os agentes rodarem; python3 e git são
  opcionais. No WSL sem systemd, a janela do funcionário faz o papel do serviço enquanto estiver aberta; para o
  serviço, ligue `[boot] systemd=true` em `/etc/wsl.conf` ou instale pelo `install.ps1` do Windows. Distribuições musl
  (Alpine) precisam do python3 do sistema: o Python portátil é para glibc.
- No macOS, o provisionador roda, mas a conferência de runner de pé lê `/proc`, que o macOS não tem: o estado do runner
  na tela Time não vale lá.

## Provisionador local

Agente novo pedido na tela Time do Planou (**Novo funcionário**) nasce sozinho na máquina: o serviço
`scripts/provisioner.py` (systemd do usuário) cria `~/.config/agent/<nome>/` a partir do modelo dev, retira a chave uma
vez para `secrets/planou.env` (0600), roda `--validate` e o `config-snapshot`, põe o agente no
`~/.config/team/agents.json` (a extensão Team Terminals abre o terminal) e informa cada passo ao Planou. Pausar,
retomar e remover também saem da tela. Nasce em modo teste, a não ser que a pessoa marque ligar. O serviço roda da
cópia do plugin em uso e se atualiza sozinho: entre uma volta e a próxima, se o canário (`rollout.json`) liberou outra
versão (ou a cópia em uso mudou, sem canário), ele sai com o código 75 e o systemd (`Restart=always`) o sobe na versão
liberada; versão recusada não entra. A unit é a mesma em toda versão; se mudar, o próprio provisionador a regrava e
pede `daemon-reload`. Os agentes que já rodavam na máquina (os do `agents.json` e as instâncias do plugin) são
adotados pelo inventário: o provisionador informa o runner de cada um (de pé, parado, caiu) e segue o Ligar e o Desligar
da tela, sem nunca criar, mudar a config ou apagar um deles. Funcionário criado por ele que saiu deste computador
(mudou de computador ou foi para outro depois de uma revogação) tem o runner parado e a instância arquivada em
`~/.config/agent-provisioner/departed/`, só numa resposta válida da lista do Planou. Adotado levado para outro
computador tem só o runner parado, com a marca `runner.stopped` (PLN1215, ver o hook Stop acima). Sessão parada
(PLN1367): o runner deixa `cache/runner/woke.at` quando sai para a sessão relançá-lo (acordada ou ciclo) e o próximo
runner apaga; passada 1 h (`stale_wake_s`) sem relançamento, no horário de trabalho do agente (`business_hours`, seg a
sex, `tz_hours`), o provisionador abre um alerta alto com a chave do próprio agente, "sessão de <nome> parada desde
HH:MM: abra de novo com planou-agent <nome>", e o retira quando o runner volta ou quando, depois do alerta, o agente é
parado de propósito, desligado ou desiste por falta de memória. Religado, a sessão tem de novo 1 h para subir antes
de qualquer alerta, contada do último passe que o viu parado; alerta respondido com Ciente não volta para a mesma
acordada. Fica quieto com `runner.stopped`, `mem_desistiu`,
agente desligado, ou sessão ainda aberta que escreveu no transcript nos últimos 10 min (`stale_busy_s`). Instalar,
ligar e a
configuração: [docs/provisioner.md](docs/provisioner.md). Sem pasta de trabalho (a tela pede só o papel), o config
nasce com `repos` vazio e nenhum valor de exemplo: o agente descobre o repositório pelo `pr_url` da primeira tarefa,
clona em `~/src/<nome>` e lê regras e ambiente de teste (`scripts/repo_discovery.py`, estado em `data/discovered.json`
da instância; o config da pessoa sempre vence).
`provisioner.py pair` conecta o computador com o código de Time › Computadores (sem o código no comando, ele
pergunta oculto ou lê da entrada): grava a credencial (0600, sem mostrar) e o `base_url`; com ela, o provisionador fala com `https://app.planou.com/v1` de qualquer máquina.

## Cofre de credenciais (`cofre`)

O cofre do Planou (Time › Credenciais, Planou PLN1236) guarda senhas e tokens cifrados no navegador da pessoa; cada
funcionário recebe só o envelope do que a pessoa deu a ele, selado para a chave do computador dele. O lado do
funcionário é o `scripts/cofre.py` (PLN1253), com libsodium: o PyNaCl (primeiro o da pasta privada abaixo, depois um
instalado no Python) ou a libsodium do sistema (`apt install libsodium23`, `brew install libsodium`).

- **libsodium em todo computador:** quando o computador não tem nenhuma das duas, o provisionador instala o PyNaCl
  fixado por hash (`watch_core/vault_requirements.txt`: PyNaCl 1.6.2, que traz a libsodium dentro, e o cffi e o
  pycparser) numa pasta privada por versão do Python, fora da cópia do plugin: `~/.local/share/planou/pylib/<tag do
  python>`, com `python3 -m pip install --isolated --target <pasta> --only-binary=:all: --require-hashes -r ...`
  (nunca `--user`: a PEP 668 recusa no Debian 12 e no Ubuntu 23.04 ou mais novo, e o `--target` fica fora dessa
  checagem). Faz isso para o Python do próprio provisionador e para o `python3` do PATH, que roda o `cofre`, quando são
  diferentes. Chega assim também aos computadores que já existem, na volta seguinte do provisionador. Sem o pip
  (python3 sem o `python3-pip`): a criação segue, a chave do cofre fica para depois e a ficha do funcionário no Planou
  mostra o motivo no detalhe do estado (`cofre: sem libsodium neste computador e sem o pip do python3...`) até alguém
  instalar o `python3-pip` ou a `libsodium23`; o provisionador tenta de novo a cada `retry_s` e tira o aviso sozinho.
- **Chave do cofre:** o provisionador, logo depois de retirar a chave do agente, gera o par X25519 em
  `secrets/cofre.key` da instância (0600, pasta 0700; nunca trocado depois de criado, porque chave nova apaga os
  acessos no Planou) e registra a chave pública em `POST /v1/vault/key` com a própria chave do agente (escopo
  `vault:key`, que só a chave entregue no computador tem). A impressão digital vai para o log do provisionador e é a
  mesma da ficha do funcionário no Planou. Uma vez por chave do agente: recusa por falta do escopo espera uma chave nova
  (Gerar chave nova na tela Time), Planou fora do ar tenta de novo na volta seguinte, e a criação nunca para por causa do
  cofre. Instância ligada à mão (`connect-agent.sh`) ou adotada: `cofre --agent <nome> key`, que faz o mesmo e mostra a
  impressão digital. O provisionador e o `cofre key` também ligam `~/.local/bin/cofre` ao script, se o nome estiver livre.
- **Outro computador (PLN1280):** o funcionário restaurado em qualquer computador continua lendo o cofre, de dois jeitos.
  - *A chave viaja (padrão, sem trabalho para a pessoa).* `secrets/cofre.key` e `secrets/planou.env` são arquivos da
    instância: vão dentro do pacote do `--export` (tar, gzip e gpg simétrico AES256 com a senha da cópia diária, sem
    arquivo em claro em disco; o manifesto em claro ao lado não leva nome de arquivo, endereço nem valor) e na cópia
    diária do Planou (`state-backup.sh`, que leva `~/.config/agent/<instância>` com `secrets/`, cifrada do mesmo jeito).
    O `--restore` põe `secrets/` de volta em 0700 e os arquivos em 0600, grava o endereço do Planou do pacote em
    `planou.base_url` do watch-core quando o computador não tem um (só o `cofre` usa; o Planou segue desligado para o
    runner com `--sem-planou`; no `--receive` vale o endereço que ele usou), compara a impressão digital da chave com a do Planou e lista as credenciais liberadas.
    Igual: `cofre list` e `cofre run` funcionam como antes, nada é selado de novo. Diferente (a chave foi trocada depois
    do pacote): só avisa, não muda nada aqui nem no Planou.
  - *A chave não veio no pacote.* O `--restore` não faz par novo nem registra nada: uma chave nova derrubaria os
    acessos do computador que segue com a antiga, então nunca é escolha dele. Ele só lê (um GET) a chave que o Planou
    tem e as credenciais liberadas, diz quais cairiam e como seguir: restaurar um pacote ou a cópia diária mais nova
    que tenha `secrets/cofre.key` (os acessos continuam), ou pedir a chave nova de propósito (`--cofre-chave-nova` no
    restore, ou `cofre --agent <nome> key` depois), sabendo que os dois derrubam os acessos.
  - *Chave nova, só com `--cofre-chave-nova`.* A chave do pacote, quando veio, vai para
    `~/.config/agent-provisioner/departed/<instância>-<data>-cofre.key` (nunca é apagada) e o `--restore` faz o par novo
    e registra, como o `cofre key`. O Planou apaga os acessos selados para a chave antiga e só a pessoa sela de novo,
    no navegador dela: antes de registrar, os nomes do que o funcionário podia usar são lidos, a saída lista os que
    caíram com o caminho na tela (Time › Credenciais › Dar acesso) e um alerta no Planou (`vault_rekey`, um por chave
    nova) leva a mesma lista. Com a confidencialidade `minimum` o Planou guarda só o título neutro do alerta (ele responde
    com `warnings`): a saída diz que o alerta foi sem a lista e os nomes ficam só nela. O restore pergunta
    ao Planou antes (uma leitura). Planou fora do ar: nenhum par é feito, a chave do pacote fica no lugar, nada muda lá,
    o restore termina e diz o comando para depois (`cofre --agent <nome> key`, que faz a mesma coisa: registra, lista o
    que caiu e abre o alerta). Chave nova recusada pelo Planou (4xx, como a chave do agente sem `vault:key`): a chave do
    pacote volta ao lugar e a saída diz qual chave pegar. Resposta perdida no meio do registro (rede, timeout, 5xx): não
    dá para saber se a chave nova entrou, então o par novo fica, a chave do pacote segue em `departed/` e a saída manda
    conferir com `cofre --agent <nome> list`, com os nomes do que caiu se ela entrou (nesse caso sem alerta no Planou).
  - `--sem-cofre` não chama o Planou (só permissões e endereço): para ensaiar um pacote num computador que não é a
    casa nova dele. Cuidado com pacote antigo: um pacote feito ANTES de o funcionário ter chave do cofre chega sem
    ela. O restore não registra nada sozinho e os acessos do computador que segue em uso ficam; quem derruba é o
    `--cofre-chave-nova` ou o `cofre key` rodado nesse computador novo, por isso só use um dos dois quando a casa
    nova for mesmo essa.
  - *O que protege a chave no caminho:* a senha da cópia diária (`~/.config/planou-backup/passphrase`), uma só para
    todos os pacotes e para a cópia diária. Quem tem um pacote e essa senha tem a chave do cofre e a chave do agente
    daquele funcionário, isto é, lê o que a pessoa deu a ele (nunca o cofre inteiro: a chave do cofre da pessoa não
    sai do navegador). Se a senha vazar: `--cofre-chave-nova` em cada funcionário (ou Gerar chave nova na tela Time) e
    trocar os valores das credenciais que ele usava.
- **Usar:** `cofre run --env GH_TOKEN=token-do-repositorio -- gh pr create ...` pede uma entrega por credencial
  (`POST /v1/vault/credentials/{id}/delivery`, com a tarefa do `--task` ou a tarefa em andamento), confere que a
  entrega é da credencial pedida, abre envelope e texto cifrado na memória, confere os ids amarrados no envelope, põe o
  valor no ambiente do comando e mascara os valores entregues na saída e no erro dele antes de voltarem, inclusive um
  valor partido entre dois pedaços da saída. Sem cache em disco: cada uso é uma entrega no Registro do Planou. A
  credencial vai pelo id, pelo slug ou pelo nome. Se uma entrega falha, o comando nem roda. Saída: o código do comando;
  2 uso ou comando recusado, 3 recusa do Planou (404 sem acesso, sem chave registrada ou inexistente; 403 sem o escopo),
  4 libsodium, entrega que não abriu ou de outra credencial, 5 rede.
- **O que o `cofre run` recusa:** o comando roda sem shell, e uma lista negativa recusa as formas diretas: shell,
  interpretador, `env`, `printenv`, os comandos que rodam outro (`xargs`, `sudo`, `timeout`, `nohup`, `flock`,
  `unshare`, `chroot`, `nsenter`, `runuser`, `setpriv`, `make`...), `find`/`fd` com `-exec`, `-execdir`, `-ok` ou
  `-okdir`, `git -c alias.*` (também `-calias.` e `--config-env=alias.`), qualquer argumento em `/proc` (inteiro ou
  depois do `=`) e qualquer comando rodado de dentro de `/proc`. É proteção contra deslize do próprio agente, **não é
  sandbox**: passa um programa que roda outro por um caminho dele (`sed` com o comando `e`, `ssh`, `npm run`, `vim -c`,
  um alias definido num arquivo de config do git ou do `gh`, um Makefile chamado por outra ferramenta) e passa um
  programa que lê o ambiente por outro caminho.
- **Máscara:** pega o valor como veio, sem a quebra de linha do fim; num valor de várias linhas, cada linha de 8 ou mais
  caracteres; e, a partir de 6 bytes, o base64 e a codificação para URL **do valor inteiro**, começando no primeiro
  byte (hexadecimal maiúsculo e minúsculo, espaço como `%20` e como `+`, e o que cada codificador comum deixa sem codificar:
  Python, JavaScript, .NET, Java, PHP). Não pega o valor dentro de outra coisa codificada (`usuário:token` em base64 do cabeçalho Basic, por exemplo),
  nem um valor transformado por um programa (hex, invertido, cortado); `Bearer <token>` só é pego porque o token aparece
  como veio. Um valor com menos de 4 caracteres não é mascarado (mascarar `ab` em todo lugar estragaria a saída e
  mostraria onde ele está): o `cofre` avisa no erro, sem o valor.
- **git:** sempre na chave por host (`credential.<url>.helper`), nunca no `credential.helper` genérico (pode ficar no
  `~/.gitconfig` ou no repositório), e primeiro o helper vazio, que zera a lista de helpers daquele host:

  ```
  git config --global --add credential.https://github.com.helper ''
  git config --global --add credential.https://github.com.helper '!cofre git-credential token-do-repositorio'
  ```

  Sem o helper vazio, depois de uma autenticação que deu certo o git manda `store` com o usuário e a senha a todos os
  outros helpers da lista (um `credential.helper=store` global grava a senha em claro no `~/.git-credentials`; `cache`
  e `manager` também a recebem). O par tem de ser o último a valer para o host: um `credential.helper` genérico num
  arquivo lido depois (o `.git/config` do repositório) volta para a lista. `--username` muda o usuário (padrão
  `x-access-token`). O `get` só responde ao transporte do próprio git (`git-remote-http(s)` da pasta do
  `git --exec-path`), nunca a um comando rodado à mão, a um alias nem ao `git credential fill`, e recusa quando o git
  mostraria o cabeçalho com a senha no trace do curl (`GIT_TRACE_REDACT=0` com `GIT_TRACE_CURL`, ou `GIT_CURL_VERBOSE`,
  que um git antigo entrega à libcurl sem redação). `store` e `erase` não gravam nada. Limite: o `git lfs` pede pelo
  `git credential fill` e fica de fora.
- **Importar o que já está no computador (`cofre importar`, PLN1270):** procura as credenciais antigas nas instâncias
  deste computador e manda cada uma para a caixa de entrada do cofre (Planou PLN1254), onde a pessoa aceita ou recusa
  em Time › Credenciais. Fontes: cada `secrets/*.env` das instâncias (`~/.config/agent/<nome>` e as pastas antigas que
  o plugin já conhece; cada `CHAVE=valor` vira uma credencial com o nome `CHAVE`), o `~/.git-credentials` (uma por
  host, com o nome do host e sem o usuário; só conta a linha `esquema://usuário[:senha]@host` clara, com um `@` só e
  sem `/`, `?` ou `#` cru antes dele, e as outras aparecem em Ignorados como "linha N"; um token no usuário,
  `<token>@host` ou `<token>:x-oauth-basic@host`, vai como valor) e o gh (`gh auth token` de cada conta que `gh auth status --json hosts`
  conhece, no gh padrão e no `GH_CONFIG_DIR` da ferramenta `gh` de cada instância, sem o `GH_TOKEN` do ambiente). O
  `planou.env` (a chave do próprio agente) aparece como ignorado e nunca vai; o az fica de fora (o token dele se renova
  sozinho). Cada valor é selado com `crypto_box_seal` para a chave pública da caixa (`GET /v1/vault/inbox`, junto com o
  id do workspace) e vai num `POST /v1/vault/inbox` com nome, tipo, lugares e um digest (BLAKE2b com chave derivada da
  `secrets/cofre.key` da instância que roda o comando; o mesmo valor dá o mesmo digest quando é a mesma instância que
  roda). O mesmo valor em dois lugares vira um item só com os dois lugares (até 50). A tela mostra só nomes, lugares e o
  estado de cada um: `enviado`, `ja estava na caixa`, `aceito antes`, `recusado`, `invalido` ou `nao enviado`; nunca o
  valor. `--dry-run` só lista, sem chamar o Planou. Precisa do escopo `vault:inbox` (só a chave entregue no computador
  tem; 403 diz qual chave pegar). Sem caixa ainda (404): destranque o cofre uma vez no Planou. 429: espera e segue
  (Retry-After acima de 120 s espera 120 s). Caixa cheia (409): para e diz quantos ficaram. Leitura do `.env`: o nome só
  vale se for um nome de variável (`export ` opcional); valor entre aspas pode ter várias linhas (um PEM entre aspas vai
  inteiro); linha que não é `CHAVE=valor` claro, `CHAVE=` vazio ou só com `=` (o fim de uma linha base64 tem essa cara)
  e PEM sem aspas aparecem em Ignorados só como "linha N", nunca com o texto. FIFO, pasta, arquivo acima de 4 MiB e link
  para fora das pastas das instâncias (ou do HOME, no `~/.git-credentials`) vão para Ignorados com o motivo, sem
  leitura. O `PLANOU_AGENT_KEY` e qualquer valor igual à chave de uma instância também ficam de fora, em qualquer
  arquivo. As contas do gh padrão do computador vão todas como item, inclusive as que não são do time: a pessoa recusa
  no Planou. Nada é apagado no computador nesta fase.
- `cofre list` mostra o que o funcionário pode usar (só nomes) e confere a impressão digital local com a do Planou;
  `cofre fingerprint` mostra a local sem rede. A instância é `--agent` ou o `TEAM_AGENT` da sessão.
- **Guarda:** o `cofre` nunca grava o valor nem o põe no log, na saída dele ou no Planou; o comando filho pode gravar
  (um `gh auth login`, um `git config`, um arquivo que ele escreve). O hook PreToolUse `scripts/secrets_guard.py` (no
  `hooks/hooks.json` e no `--settings` do launcher `team`, junto do hook Stop) nega a qualquer sessão e subagent, o
  worker inclusive, as formas diretas de ler, buscar, copiar ou reescrever o `secrets/cofre.key`: Read, Edit, Write e
  Grep do arquivo ou da pasta `secrets`; e Bash, lido palavra por palavra (com `;`, `&&`, `|` e parênteses separados
  mesmo grudados), com as variáveis atribuídas no próprio comando e as do ambiente expandidas (uma desconhecida conta
  como `*`), chaves expandidas (`{cofre,x}.key`) e um `cd X` no comando valendo como pasta das palavras seguintes, que
  nomeia o arquivo, tem um glob que o pega (`secrets/*`, `cd .../secrets && cat *`) ou entrega a uma ferramenta que
  copia, empacota ou despeja bytes (`cp`, `tar`, `rsync`, `zip`, `base64`, `xxd`...) a pasta `secrets`, a instância
  ou uma pasta do `~/.config` acima de uma chave (`~/.config/agent`, o próprio `~/.config`). Passam: interpretador
  (`python3 -c "open(...)"`), script, comando montado em tempo de execução e um comando composto que lista a pasta e
  copia pelo nome. O arquivo começa com um byte nulo, então grep e ripgrep o tratam como binário numa busca mais acima.
  É proteção contra engano e instrução injetada, não contra quem está no teclado com o mesmo usuário (fase 4 do
  desenho: um usuário Linux por funcionário).
- **Limites da fase 1:** o `get` do `git-credential` responde a qualquer remoto http(s) que o git pedir, local ou de
  terceiros, inclusive com `-c credential.helper=...` na linha de comando: quem roda comandos como o funcionário
  consegue apontá-lo para um servidor HTTP próprio (`git ls-remote http://127.0.0.1:...`) e ver o cabeçalho de
  autenticação; amarrar a credencial a um host que o modelo não edita é a fase 2 ("Usar só com"). A lista do
  `cofre run` e a máscara têm os limites escritos acima. Os campos de texto que saem pela `/v1` ainda não passam por
  uma máscara dos valores entregues (sem cache, não há o que comparar): fica para a fase 2.

## VPN da empresa (`vpn`)

Quando uma fonte precisa da rede da empresa, a instância conecta a VPN do mesmo jeito em qualquer computador
(`scripts/vpn.py`, PLN1279): `python3 $S/scripts/vpn.py --agent <instância> status|up|down`. O que a instância usa
fica no bloco `vpn` do `config.json` dela (editado só no computador), e nada depende de script solto fora da pasta
da instância:

```json
"vpn": {"kind": "openconnect", "client": "openconnect", "protocol": "fortinet",
        "server": "vpn.example.invalid:10443", "servercert": "pin-sha256:<pino do certificado>",
        "credentials": {"user": "vpn-empresa-a-usuario", "password": "vpn-empresa-a-senha"},
        "fallback_env": "~/.config/empresa-a/vpn.env", "otp": "always", "unit": "agent-vpn-empresa-a"}
```

```json
"vpn": {"kind": "manual", "client": "cliente ZTNA (Windows)",
        "status": ["diag-do-cliente.exe", "-f"], "connected": "Tunnel status:: CONNECTED",
        "ask": "ligar o cliente ZTNA na bandeja do Windows e entrar com a conta da empresa B"}
```

- **`kind: openconnect`** (a VPN roda aqui): o openconnect sobe como unit transitória do systemd (`unit`, padrão
  `agent-vpn-<instância>`), que continua depois do comando. Root por `wsl.exe -u root` no WSL e `sudo -n` fora dele
  (`root` escolhe; `root: "wsl"` sem `WSL_DISTRO_NAME` no ambiente sai com 12, sem pedir código nem entrega: o comando
  não adivinha a distro). Cada instância tem a própria interface de túnel, passada ao openconnect (`interface`; padrão
  `vpn-<8 dígitos tirados do nome da instância>`), e está conectada quando essa interface existe **e** a unit dela está
  ativa: a VPN de uma empresa no ar nunca conta como a de outra. Um túnel que subiu por fora do comando (script antigo,
  `tun0`) não conta: o primeiro `up` sobe o túnel da instância e, onde o servidor pede 2FA, pede o código. A espera
  pela interface (`wait_s`) acaba antes quando a unit já morreu: a falha aparece na hora, com o log.
- **Um `up` por vez em cada instância** (PLN1284): o `up` segura uma trava na pasta `cache/` da instância
  (`vpn-up.lock`). Um segundo `up` da mesma instância, de outra sessão ou worker, espera o primeiro terminar e responde
  `ja conectada`, sem outra tentativa, outra entrega do cofre nem outro código 2FA. Se o primeiro termina sem conectar,
  o segundo sai com 1 e não tenta de novo (marca `vpn-up.failed` na `cache/`, valida pelo tempo de um `up`): o servidor
  pode travar a conta, confira com `status`. Um `up` interrompido por sinal diz no aviso se a VPN ficou conectada. Se o
  primeiro não termina no tempo de uma tentativa, o segundo sai com 1 sem tentar. `status` e `down` não esperam a trava.
- **Credenciais:** usuário e senha vêm do cofre do Planou (`credentials`: id, slug ou nome; uma entrega por
  credencial, com a tarefa em andamento ou `--task`). O que ainda não está no cofre cai no arquivo local
  `fallback_env` (0600; nomes `VPN_USER` e `VPN_PASS`, ou os de `fallback_keys`), com um aviso que diz qual credencial
  falta no cofre. No arquivo, um par de aspas em volta do valor não faz parte dele, como num shell (`VPN_PASS="senha com
  espaço"`; aspas simples valem ao pé da letra; nas duplas, a barra antes de `\`, `"`, `$` ou crase sai); sem aspas, o
  valor vale como está escrito. Sem as duas fontes: saída 13. A quebra de linha no fim de uma credencial é descartada; com quebra de
  linha no meio ou byte nulo, o comando recusa com saída 13, sem mostrar o valor. Sem root neste computador, o comando
  para com saída 12 antes de pedir qualquer entrega ao cofre. A senha vai da memória para um arquivo só do root em
  `/run`, que a unit lê e que é apagado assim que o túnel sobe ou falha, inclusive quando o comando é interrompido
  (SIGTERM, SIGHUP, Ctrl-C; um sinal que chega durante a limpeza não pula a remoção). O comando confere se a remoção
  deu certo, tenta mais uma vez e, se o arquivo pode ter ficado, diz `ATENCAO: nao consegui apagar o arquivo da
  senha`, com o caminho: a sessão avisa a pessoa. A senha nunca vai para argumento, saída, log ou Planou; no log de uma
  falha, usuário, senha e código saem mascarados também em base64 e em URL (as formas da máscara do cofre). O usuário vai no argumento `--user` do
  openconnect (aparece no `ps` do computador).
- **2FA só quando o servidor pede** (`otp`): `never` (padrão) conecta sozinho; `always` é o servidor que sempre pede
  código (sem o código não há tentativa nem entrega do cofre); `on_challenge` tenta com a senha e, se o log do
  openconnect casa com `challenge` (regex), para e pede o código. Nos dois casos o comando sai com **10**: a sessão pede
  o código à pessoa pelo Planou (`$PL pergunta ...`) e, com a resposta, roda `vpn --agent <instância> up --otp-stdin`
  com o código na entrada padrão (nunca em argumento, arquivo ou log; num terminal, `up` pergunta oculto). Uma tentativa
  por chamada, nunca laço: código recusado sai com 11 e a sessão avisa a pessoa em vez de insistir (o servidor pode
  travar a conta). O código que a pessoa digita no Planou fica na resposta de lá; o plugin não o grava.
- **`kind: manual`** (cliente da pessoa, como um ZTNA ou uma VPN no Windows): `status` é o comando (lista, sem shell)
  que diz o estado e `connected` a regex da saída conectada; a saída do comando nunca é mostrada. `up` sem comando
  próprio sai com **11** e a frase de `ask`: a sessão avisa a pessoa pelo Planou e confere depois com `status`. `up` e
  `down` aceitam um comando (lista) quando o cliente deixa ligar sem a pessoa.
- **`down` só a pedido:** a VPN pode estar em uso por outro worker; nada desliga sozinho.
- **Saídas:** 0 conectada (ou desligada, no `down`); 1 desconectada (no `up`: não conectou, com as últimas linhas do
  log só desta tentativa, sem segredo, ou outro `up` da instância ainda em andamento; a sessão não repete e avisa a
  pessoa); 2 uso ou config; 10 falta o código 2FA; 11 depende da pessoa; 12 falta um programa (openconnect, o comando
  de estado), o root ou o `WSL_DISTRO_NAME` do root `wsl`; 13 sem credencial, ou credencial com quebra de linha no
  meio; 129, 130 ou 143 interrompido por sinal (o arquivo da senha é apagado antes).
- **Outro computador:** o bloco `vpn` vai com a instância no export; o inventário (`--export --dry`) mostra só as
  chaves do bloco, nunca os valores. `client` nomeia o programa que o computador novo precisa ter, para a pessoa: a
  checagem de programas do restore ainda não lê esta chave.

## Config (schema 1)

| Chave | Para quê |
|---|---|
| `schema`, `live` | versão (1); fora de `live: true` a instância está em modo teste |
| `language`, `tz_hours`, `business_hours` | idioma, fuso, horário comercial |
| `interval_s` | tick pesado (60 ou mais) |
| `session` | `cwd`, `aliases`, `rotate`: onde o launcher abre a sessão, quando a entrada da instância em `~/.config/team/agents.json` não diz (o arquivo vale primeiro; ver `scripts/team_agents.py`) |
| `workspace` | pasta de trabalho do usuário, com o `CONTEXT.md` (`{instance}` = o nome da instância, ou `<x>` em `work-watch-<x>`). Sem a chave, toda instância usa `~/WorkWatch/{instance}`; `null` ou `""` desliga (sem pasta e sem `CONTEXT.md`). O primeiro `--load` (e o tick ligado) cria a pasta e o `CONTEXT.md` que faltam, sem sobrescrever nada; pasta que não dá para criar (drive fora) só gera aviso, e o `CONTEXT.md` num drive que não responde fica de fora do `--load` e do tick, sem travar. O padrão só entra na sondagem de drive das fontes que gravam nela (teams, outlook_email, slack, google_chat, gravacoes); com a chave escrita ou numa `work-watch-<x>`, entra em todas, como antes |
| `sources`, `hooks` | adapters, `{type, ...}` |
| `behaviors`, `behavior_config` | comportamentos carregados, na ordem, e as opções de cada um |
| `tools` | `{kind, name}`: subagent, cli, skill, mcp, other |
| `autonomy` | `can`, `ask_first`, `never` |
| `repos` | `path`, `name`, `worktrees`, `base`, `rules`, `shared_rules`, `gh_account`, `tests` (`filtered`, `full`), `release` (`batch`, `pr`, `ci`: a PR com o rótulo `automerge` entra e é publicada pela CI, e o worker não espera; `none`), `fragments` (onde o worker escreve o texto do changelog), `done`, `public` (repositório público: o `code-review` e o `--brief` leem), `map` (mapa curto do repositório, relativo a `path`; sem ele, `docs/MAP.md` quando existe: a linha `MAPA` do `--brief`): o projeto de uma instância dev (`delegate-to-worker`, `batch-release`, `--brief`). Modelo em `config-example/dev/` e passo a passo em [docs/dev-template.md](docs/dev-template.md). Lista vazia: o repositório é descoberto pelo `pr_url` (`--brief <pr_url>`, `scripts/repo_discovery.py`) |
| `repo_discovery` | `allowed_owners`: donos do GitHub que o agente pode clonar e rodar sem perguntar na descoberta do repositório, além da conta do gh da instância e das organizações dela (`scripts/repo_discovery.py`) |
| `planou` | `project`, `confidentiality`, `drafts_in_planou`, `publish`, `task_queue`, `conversation`, `links` (regras de link extras para o Planou, `[{pattern, url, label}]`), `agent` (o nome do agente no Planou quando é diferente do nome da instância, como numa instância renomeada antes do Planou: vale no sync, nas chaves das tarefas e dos pedidos e no whoami; padrão, o nome da instância; renomear o agente no Planou e tirar `agent` do config é um passo só, senão o sync sai com um nome que o Planou não reconhece pela chave e as chaves antigas deixam de casar) |
| `runtime` | `python` (`system` ou `venv`), `requirements` |
| `vpn` | a VPN da empresa da instância (`scripts/vpn.py`, seção VPN da empresa): `kind` (`openconnect` ou `manual`), servidor, nomes das credenciais no cofre, `otp`, comando de estado; só no computador |
| `pace` | ritmo da cota semanal da assinatura, por agente: `{"enabled": true\|false, "may_exceed": true\|false}`. Sem a chave: `enabled` true e `may_exceed` false. Ver "Ritmo da cota semanal" abaixo |

As chaves em português do work-watch (`fontes`, `ganchos`, `intervalo_s`, `fuso_horas`, `comercial`, `sigla`) valem
como apelido.

### Ritmo da cota semanal (`pace`)

Para a cota semanal da assinatura não acabar nos primeiros dias, cada agente compara o que já foi usado com o ritmo: a
parte da janela de 7 dias que já passou, em porcento (a janela começa em `resets_at` menos 7 dias; o ritmo sobe a cada
hora). A leitura é a da statusline, a mesma da linha `CANAL` (`~/.cache/claude-rate-limits/<conta>.latest.json`,
`seven_day`). Leitura com mais de 2 h conta com 2 pontos a mais; sem leitura, ou com a janela já virada, nada é segurado.

Acima do ritmo, o agente com `enabled: true` e `may_exceed: false` não começa trabalho novo:

- `fila started` de tarefa que ainda não começou e worker de dev novo (`fila worker-start` e `worker start` com
  `--role dev`) respondem `ESPERE: acima do ritmo: X% usado, ritmo Y%, volta por volta de HH:MM` e saem com 6, sem
  chamar o Planou;
- seguem: tarefa que já teve `fila started` neste agente (em andamento, ou voltando de um `fila blocked`), retrabalho (ajuste pedido), tarefa em coluna de revisão, QA ou release, worker de revisão,
  de QA (`other`) e integrador, e worker de dev de tarefa que já teve worker;
- a linha `CANAL` do `--brief` termina com o ritmo: `ritmo 12%` abaixo dele, ou `acima do ritmo: ...` e o que este
  agente faz (segura, pode passar, ou ritmo desligado). É nela que a sessão confere o ritmo antes de abrir um worker de
  dev: o `worker-start` só roda depois do worker aberto, e um `ESPERE` dele manda parar o worker recém-aberto.

As duas opções são de cada agente. `may_exceed: true` deixa aquele agente passar do ritmo (teto de custo, carga e
memória continuam valendo); `enabled: false` desliga a regra para ele. No Planou elas ficam na ficha do funcionário
("Respeitar o ritmo da cota" e "Pode passar do ritmo") e descem na resposta de cada heartbeat (`pace`): o que o Planou
diz vale sobre o bloco do config, fica em `cache/planou/pace.json` e o `config.json` nunca é reescrito; um bloco
diferente da ficha ganha um AVISO, uma vez, no tick. Um Planou que ainda não manda `pace` deixa valer o config. O
heartbeat também conta ao Planou quando o agente está segurando (`pace`: `holding`, `until`, `used_pct`, `pace_pct`),
para a ficha mostrar.

O cálculo é um só, em `scripts/watch_core/pace.py` (de `skills/agent/scripts`, `python3 -m watch_core.pace` mostra o ritmo de agora, com as opções padrão).

## Skills (comportamentos)

Cada coisa que uma instância sabe fazer é uma **skill** (no código e no config ainda "comportamento"): uma pasta
`behaviors/<nome>/` com o `BEHAVIOR.md`, ligada pela lista `behaviors` do config. Um conceito só, com dois modos de
carga, como as rules do Cursor: `kind: always` (lida em toda sessão) ou `kind: on_demand` (o `--load` mostra uma linha
de índice e a sessão lê o arquivo quando vai usar). As três skills com scripts e config próprios (`job-search`,
`work-triage`, `flight-price-watch`) são **skills com motor**: o mesmo conceito, com o motor dentro da pasta. O arquivo
continua `BEHAVIOR.md` (um `SKILL.md` ali faria o Claude Code registrar cada uma como skill solta) e a chave continua
`behaviors`. O nome segue o padrão Agent Skills: minúsculas, dígitos e hífen, igual ao nome da pasta, e diz o que a skill
faz; as instâncias e os atalhos (`job-scout`, `travel-agent`, `work-watch-<x>`) não mudam.

**Nomes antigos (PLN0295).** Os nomes abaixo mudaram; o antigo continua valendo para sempre, sem mexer no config: em
`behaviors` e em `behavior_config` (o `--validate` avisa e sugere trocar), numa pasta `behaviors/<antigo>/` da própria
instância (o override continua achado), no `--brief --role`, nos casos de referência e na lista que o Planou guardou
antes da troca (o runner lê como o nome novo e manda o manifesto já com os nomes novos).

| Antigo | Novo | Antigo | Novo |
|---|---|---|---|
| `planou-queue` | `task-queue` | `suggestions` | `suggestion-intake` |
| `dev-worker` | `delegate-to-worker` | `security` | `security-scan` |
| `push-alert` | `mobile-alerts` | `daily-report` | `daily-standup` |
| `qa` | `acceptance-testing` | `recordings` | `meeting-recordings` |
| `product` | `backlog-planning` | `work-watch` | `work-triage` |
| `process-coach` | `flow-metrics` | `job-scout` | `job-search` |
| `deploy-notice` | `batch-release` | `travel-agent` | `flight-price-watch` |

Mantêm o nome: `batch-release`, `code-review`, `tech-radar`, `product-radar` e `prototype`. Os papéis que o
heartbeat declara (`dev`, `code-review`, `qa`, `release`) e os tipos de gancho (`security`, `suggestions`) não mudam.

**Comportamentos que saíram (PLN0796).** `retrospective`, `backlog-refinement` e `daily` (a daily do projeto no Planou;
nomes antigos `retro` e `refinement`) saíram com as Cerimônias do Planou (PLN0795). Uma instância que ainda liste um
deles continua rodando: o nome fica de fora e o `--validate` só avisa para tirar de `behaviors` e de `behavior_config`.
A daily do próprio agent, na página do dia, é a `daily-standup` e continua.

| Nome | O que faz |
|---|---|
| `task-queue` | fila do agente no Planou: `fila ver`, `started`, delegar, `in_review` (libera a vaga), `blocked`, `done` conforme a autonomia (dono de coluna com próximo estado: o `done` vira `handoff` e passa a tarefa adiante). Coluna por papel (Planou PLN0284): o heartbeat declara `roles` a partir dos comportamentos ligados (`delegate-to-worker` dev, `code-review` code-review, `acceptance-testing` qa, `batch-release` release; `planou.roles` no config substitui, `[]` nenhum; Planou que recusa o campo recebe o heartbeat sem ele por um dia, sem perder o sinal de vida); a coluna de um papel da instância conta como dela no `done`, e o handoff sem responsável sai como `ESPERANDO PAPEL` (a tarefa espera o primeiro agente com o papel que tiver vaga). Com `planou.all_roles` (PLN0368) a instância declara todos os papéis de coluna que o computador consegue (`qa` só com o navegador do Playwright, `release` só com o release em lote configurado), lê revisão, QA e release sob demanda e o `--brief --role` aceita qualquer um deles; o papel que fica fora vai em `roles_unavailable` com o motivo, e o `role_limit` da resposta do heartbeat (restrição feita no Planou) só tira prompts do `--load`; o funcionário criado pela tela sem restringir papéis já vem assim. Cada worker delegado aparece na aba Fila em "Workers agora": `fila worker-start <PID> --role dev\|integrator\|review\|other --label '...'` logo depois do `Agent(worker)` imprime a key (guardada em `cache/planou/workers.json`), a entrega com a mesma key (`fila worker ... --key`) o fecha (com `--phases-from <output_file do Agent>` manda também o tempo por fase do worker, medido no registro dele), `worker end <key> --result ...` fecha o que não tem tarefa ou é de papel `review` (revisão de código; o QA usa `other`; um Planou que não conhece `review` recebe `other`, com um aviso) ou `other` e `worker ping <key>` dá sinal de vida. O tick pesado de uma sessão nova fecha no Planou os que uma sessão que morreu sem `session_closed` deixou abertos (`-- WORKER INTERROMPIDO`) |
| `delegate-to-worker` | como montar o pedido ao subagent `worker`: repositório, worktree, regras, critério de pronto |
| `batch-release` | release em lote: quando disparar o worker integrador, o que ele cumpre (trava das suítes, e2e completo no máximo uma vez por intervalo, fragmentos de changelog, fast-forward antes da tag, deploy com trava, log de deploys) e o que fazer quando ele volta; todo deploy novo vira aviso ao usuário (Conversa do Planou e sessão) com o que mudou e onde conferir (`check_url`), e fecha as tarefas que entraram na versão. O nome antigo `deploy-notice` ainda vale como sinônimo (o `--validate` avisa) |
| `fila_parada` | acorda a sessão com `== FILA PARADA <PID> (<motivo>)` quando uma tarefa `queued` fica sem ser liberada por mais de `after_min` minutos, sem `blocked_by` aberto, com vaga livre (`busy` menor que `wip` na fila do Planou, a mesma resposta do `fila ver`). O Planou não manda o horário, então o relógio começa no primeiro tick que vê a tarefa parada. O motivo é o `release_reason` (ou `reason`) quando o Planou manda; senão, `sem motivo visível`. Uma vez por tarefa: só avisa de novo se ela sair da condição e voltar. Quieto com o agente pausado no teto de custo e com o Planou fora do ar | `after_min` (20) |
| `suggestion-intake` | as sugestões dos outros agents (`sugestao`, limite ou defeito do Planou e dos plugins) viram tarefas no backlog do projeto Planou, reportadas por quem sugeriu; o que dizer ao usuário com `== SUGESTOES` |
| `work-triage` | pendências de trabalho de uma empresa (vindo do plugin work-watch): triagem das fontes, fila de pendências com lembrete em horário comercial, Planou (lista de tarefas, decisões, rascunhos), espaço de trabalho, lições, custo e tempo por tarefa. Liga o tick do work-watch: `--pendente`, `--backfill-links`, `--workspace`, `"separador": "fixo"` e o Planou do `planou_tick.py` |
| `job-search` | olheiro de vagas (vindo do plugin job-scout): busca pública do LinkedIn e sites de vaga remota (e, se ligadas, inbox e recomendadas do LinkedIn logado), julgamento de cada vaga contra o `profile.md`, reputação, faixa, matriz de aderência, candidatura, currículo e funil (Planou e, se ligado, Notion). Os scripts vêm iguais em `behaviors/job-search/scripts/`; o `agent.py job-scout` roda o `scout.py` num processo próprio. Intervalo mínimo de 30 min. Aceita o `"schema": 2` e as chaves de critérios do config do job-scout |
| `flight-price-watch` | agente de viagem (vindo do plugin travel-agent): grade de preços das passagens no Google Flights com alertas de queda, meta e referência, alertas do Google Flights e promoções de milhas no Gmail, milhas contra dinheiro, comparação com a viagem anterior, hotéis, dólar, prazos e planilha. Os scripts vêm iguais em `behaviors/flight-price-watch/scripts/` (só o `paths.py` muda); o `agent.py travel-agent` roda o `agent.py` dele num processo próprio, com o Python do venv da instância. Intervalo mínimo de 3 h. Aceita as chaves do config do travel-agent |
| `daily-standup` | a daily do fechamento (`== DAILY`) e as tarefas na página do dia (`== TAREFAS`): fala, decisões com opções, baixa por evidência. Opções: `language`, `closing_hour`, `speech_only`, `tasks` |
| `meeting-recordings` | gravações do OBS x agenda (`== GRAVACOES`): ata no mesmo tick, ações suas, agenda em cache. Opções: `calendar`, `query_hours`, `push` |
| `mobile-alerts` | aviso ativo no celular (uma linha por tick, contar e não descrever) e a triagem leve de cada item. Opções: `prefix`, `max_chars`, `triggers`, `quiet` |
| `code-review` | revisor independente, dono da coluna de revisão: lê a PR que o handoff do dev trouxe (`pr_url`; pelo PID só quando ela não vem), confere pedido, testes, segurança, dado de cliente em repositório público, legibilidade e tamanho (`scripts/review_check.py`), comenta o parecer na PR e aprova (`fila done`, handoff para o release) ou devolve direto ao dev (`fila ajuste <PID> --text ...`, Planou 0.43.0; `fila blocked` quando a tarefa não veio por handoff). Nunca escreve código, merge ou deploy. Repositório público: `"public": true` em `repos` (o `public_repos` antigo continua valendo; `--public-repos` lista). Opções: `max_diff_lines`, `terms_file`, `public_repos`, `require_tests`, `pr_comment` |
| `backlog-planning` | agente de produto: a meta (ou o problema) da pessoa, pela fila ou pela Conversa, vira tarefas pequenas no Backlog do projeto, cada uma com o que, por quê e critério de pronto, dependências, prioridade sugerida, selo "o agente pode fazer", `Decidir:` para o que é da pessoa e, quando há fonte, a data de vencimento (`due` com `due_source`), num sync só (`scripts/backlog.py <instância> <plano.json>`, `--dry`, `--update`, `--list`); em projeto autônomo, com `ready_reason`, direto em A fazer ou na coluna do dev; devolve a meta com os PIDs criados. Nunca escreve código. Opção: `max_tasks` (padrão 8; acima pede OK). Modelo de instância e passo a passo em [docs/product.md](docs/product.md) |
| `flow-metrics` | coordenador de desenvolvimento: mede o fluxo do projeto pelo Planou (`GET /v1/agent/projects/<projeto>/flow`, Planou com a PLN0176) e todo dia aponta o que saiu do normal; toda semana, o resumo com o lead time por estado (criação até concluída, saída do Backlog até concluída), o maior gargalo com 3 casos (PIDs e horas), vazão, retrabalho, impedidas, espera das decisões, custo e passos por entrega, e no máximo 3 propostas, cada uma com a métrica e o valor de base (`scripts/process_report.py <instância>`, `--from-file`, `--json`, `--plan-out`, `--record`, `--followup`, `--skip`). Ajuste de parâmetro (WIP, lote, prioridade) e mudança de papel viram tarefa `Decidir:`, que a pessoa decide e aplica; as outras propostas viram tarefas comuns, todas no Backlog pelo `backlog.py`; na semana seguinte marca a que não funcionou. Nunca escreve código. Opções: `project`, `dev_agent`, `deploys_log`, `report_weekday`, `report_hour`, `skip`. Modelo de instância em [docs/process-coach.md](docs/process-coach.md) |
| `acceptance-testing` | agente de QA, dono da coluna de QA: sobe um ambiente descartável da branch da PR (`scripts/qa_env.py`: worktree destacada, `setup` e `env_up` da instância, URL pelo `env_url` ou da saída, app servido recusado), percorre o fluxo da tarefa como usuário com um script Playwright efêmero fora do repositório (`scripts/qa_kit.cjs`: axe, capturas nas larguras, alvos de toque, rolagem horizontal, vídeo do roteiro numa largura só, 1360 por padrão, anexado à tarefa como evidência), compara com o critério de pronto e aprova (`fila done`, handoff) ou devolve (`fila ajuste`, que volta direto ao dev mesmo com uma revisão no meio; `fila blocked` com `send_back: pessoa`). Nunca escreve código, merge, deploy nem suíte completa. Opções: `setup`, `env_up`, `env_down`, `env_url`, `url`, `served_urls`, `node_dir`, `widths`, `min_target_px`, `axe_tags`, `up_timeout_s`, `pr_comment`, `send_back`, `video_width`. Sem `repos` nem `env_up`, descobre sozinho pelo `pr_url` (`qa_env.py ... --pr-url`, `scripts/repo_discovery.py`: só GitHub e dono confiável, a conta do gh da instância, as organizações dela ou `repo_discovery.allowed_owners`; lista de permitidos: só sobe sozinho um servidor de desenvolvimento conhecido num comando simples, em loopback, de alvo de Makefile ou script do package.json (instalação com `--ignore-scripts`); o script de ambiente e o docker compose da raiz só com o OK da pessoa por sha256 (`repo_discovery.py <instância> <dono/repo> --approve <arquivo>@<sha12>`; no compose, o sha cobre o override e o `.env`); fora da lista, a pergunta cita o candidato; nunca o que cita deploy, prod, release ou ferramentas de nuvem e acesso remoto; estado em `data/discovered.json`, relido quando a branch principal muda; sai 4 com a pergunta quando nada serve ou o dono não é confiável). Modelo de instância e passo a passo: [docs/qa.md](docs/qa.md) |
| `prototype` | protótipo antes do dev (sob demanda): tarefa da fila que muda tela ganha, por um worker, um protótipo em HTML a partir do protótipo de referência e dos tokens do projeto, com os estados vazio, erro e carregando, renderizado em PNG nas larguras e nos temas (`scripts/prototype_shot.cjs`, com o Playwright do próprio projeto pelo `NODE_PATH`, só arquivo local, nunca link) e anexado ao card (`attach`); a tarefa espera em `blocked` a aprovação do usuário, que nunca se destrava pela recomendada, e só então vai para o dev. Sem código nem commit para o protótipo. Opções: `node_dir`, `widths`, `themes`, `reference`, `tokens`. Passo a passo: [docs/prototype.md](docs/prototype.md) |
| `tech-radar` | radar técnico (instância `tech-scout`): quatro fontes, uma por família (`radar_deps`: versões novas das dependências dos repositórios do config no npm, NuGet e PyPI; `radar_feeds`: blogs oficiais e canais do YouTube por RSS; `radar_hn` e `radar_trending`: Hacker News e GitHub Trending só com o que cita uma das `stacks`), uma vez por semana e sem repetir notícia. Modo projeto: `scripts/radar.py <instância>` monta o plano da semana e o `backlog.py` o publica no Backlog do projeto do radar, sem selo. Modo coluna: a tarefa que entra na coluna "Radar técnico" ganha até 3 sugestões na nota (`radar.py --match -`) e segue a esteira, com prazo máximo. Busca externa só genérica; `--dry --fixtures` ensaia sem rede. Nunca escreve código. Opções: `stacks`, `project`, `column`, `per_task`, `max_hours`, `max_tasks`, `weekday`, `hour`, `window_days`. Modelo e passo a passo em [docs/tech-radar.md](docs/tech-radar.md) |
| `product-radar` | radar de produto (instância `product-scout`, cargo "Analista de produto (inteligência competitiva)"), irmão do `tech-radar` para o produto em vez da stack: duas fontes (`product_feeds`: changelogs, notas de versão e RSS públicos de apps de tarefas, de produtos de agentes, do Product Hunt e do Show HN, estes dois só com o que cita um dos `terms`; `product_github`: repositórios novos da semana nos tópicos do GitHub do config), uma vez por semana e sem repetir notícia. `scripts/product_radar.py <instância>` mostra os candidatos ao lado do que o produto já tem (tarefas do projeto pela `/v1/agent/projects/{key}/flow`, README e CHANGELOG de `planou_repo`); a sessão escreve as ideias e `--ideas` confere cada uma (link público, porquê, esboço de até 3 linhas, tamanho P, M ou G, risco), descarta o que já existe ou já foi proposto e guarda no máximo 3 por semana para o `backlog.py` publicar no Backlog, sem selo. Só a ideia: nunca marca, texto, visual ou código de outro produto. Opções: `project`, `max_ideas`, `terms`, `weekday`, `hour`, `window_days`, `planou_repo`, `known_days`. Modelo e passo a passo em [docs/product-radar.md](docs/product-radar.md) |
| `security-scan` | agente de segurança (instância `security`), com o gancho `security`: dependências com falha conhecida (`npm audit`, `dotnet list package --vulnerable`, `pip-audit` se instalado), segredos em repositório e em log (arquivo, linha e tipo, mascarado: o segredo nunca sai), permissão das pastas e arquivos de segredo (só `lstat`) e autonomia dos agentes contra os papéis. Cada achado abre uma tarefa no backlog com a evidência; nunca corrige, gira chave nem apaga. Casos de referência em `evals/`. Passo a passo em `docs/security.md` |
| `construction-advisor` | assistente de obra (instância dedicada a uma obra): analisa orçamento (preço dos itens que somam 80 % do valor contra o histórico pago, os orçamentos anteriores e o SINAPI e o CUB da região, com o veredito `ok`, `atenção` ou `sobrepreço` e a conta; quantidade contra o modelo; padrão da marca; garantia do fabricante sempre com fonte e data da consulta, senão "não confirmado"), escreve o parecer curto e o rascunho de resposta, que nunca envia, e abre `Decidir:` no Planou para a escolha que é do usuário; quando um fornecedor ou projetista pergunta algo ao usuário, pesquisa nas fontes da obra e sugere o rascunho com a fonte de cada dado (o que não achar fica "não encontrado"), com opções e recomendada se a escolha é do dono; separa o e-mail ou a conversa com sinal de obra do resto e faz o resumo do dia. O que é de uma obra só (banco de pagamentos, pastas, modelos, fornecedores) fica na instância, pelas opções e pelos adapters dela; o adapter que consulta um banco passa pela guarda `scripts/sql_guard.py` (uma instrução `SELECT` ou `WITH`, sem `INTO`, `SET` nem função com efeito como `set_config`, `dblink` ou `pg_terminate_backend`, nem entre aspas duplas, sem barra invertida nem `$` que não seja parâmetro fora de string, sessão `default_transaction_read_only`, sempre `rollback`, sessão de superusuário recusada: usuário do banco só leitura; `sql_guard.py check "<SQL>"` confere). Opções: `region`, `references_dir`, `price_history`, `quote_history`, `quantities`, `signal_words`, `signal_senders`, `digest_hour`, `price_ok_pct`, `price_high_pct`, `qty_tolerance_pct` |
| `construction-management` | gestão de obra, o papel de gerente ao lado do `construction-advisor` (que analisa e responde): as etapas ativas e próximas da obra viram tarefas no Planou pelo plano do `backlog.py`, com a dependência entre elas (o cronograma inteiro fica num arquivo da instância, `stages_file`, e nunca sobe de uma vez); prazo de contrato, proposta ou e-mail vira aviso em Precisa de você quando vence em até `warn_days` dias ou passa; as parcelas a pagar do banco de finanças (comando `installments` da instância) que vencem na janela viram tarefa; pendência com fornecedor vai para a coluna de espera e, sem resposta há `followup_days` dias, vira cobrança em rascunho (nunca enviada); resumo semanal (`report_weekday`, `report_hour`) do que andou, travou e vence. Data só de fonte (contrato, e-mail, banco), citando a origem; sem fonte fica "a confirmar". Título curto, sem valor nem fornecedor em `confidentiality: title`. `scripts/construction_dates.py` faz a conta do que venceu, vence ou parou. Usa as mesmas opções de fonte do assistente (`price_history`, `quote_history`, `quantities`, `references_dir`); ausentes, valem as dele |

As opções ficam em `behavior_config.<comportamento>`; o `--validate` confere o tipo de cada uma (tipo errado é erro,
opção desconhecida é aviso). As de comando (tipo `command`) e as de caminho (tipo `path`) só se editam no computador (ver
Aba Papel abaixo).

### Camadas do papel

O papel de uma instância tem quatro camadas, na ordem de precedência (em conflito vale a de cima):

1. **Regras**: o núcleo (o SKILL.md) e a autonomia do config (`can`, `ask_first`, `never`). Ninguém sobrepõe.
2. **Instruções**: o `instructions.md` da instância (e o `CONTEXT.md` do workspace), editável pela aba Papel.
3. **Habilidades**: os comportamentos ligados. Regra ou procedimento é o `kind` de cada um: `always` (lido em toda
   sessão) ou `on_demand` (o `--load` mostra só uma linha de índice com o nome, quando usar e o caminho; a sessão lê o
   arquivo quando vai usar). Ex.: `batch-release` e `prototype` são sob demanda.
4. **Memória**: o resumo de passagem (`data/handoff.md`) e as lições. Informação, não regra.

O `--load` imprime nessa ordem, com a frase de precedência no topo. A aba Papel do Planou mostra as mesmas camadas: o
manifesto leva a autonomia (`autonomy`, fora da confidencialidade `minimum`) e o resumo de passagem como arquivo
`memory` com a data e as primeiras linhas (`excerpt`, até 6 linhas e 600 caracteres, fora da `minimum`). Um Planou que
ainda não conhece esses campos (até a 0.66.0) recusa o manifesto por eles, e o runner manda sem eles por um dia (sem
perder o nome e a frase das habilidades).

As lições vão no arquivo `lessons` do manifesto: o texto das seções deste agente no `lessons.md` compartilhado dos
últimos 7 dias, da mais nova para a mais antiga (até 32 KB, cortando as mais antigas), só leitura. A aba Papel mostra
cada lição com o selo do estado (`[aplicada em ...]`, `[proposta]`, `[recusada]`, `[a aplicar]`) e quantas faltam
aplicar. Depois do `--licoes set`, o tick seguinte manda o manifesto novo; mudar o estado de uma linha no arquivo
também manda. O texto só vai na confidencialidade `detail`: em `title` (Resumo) e `minimum` vai só o tamanho e a data,
e as lições ficam no computador. Um Planou que ainda não aceita o texto (até a
0.74.1) recusa o manifesto por ele, e o runner manda o arquivo sem o texto por um dia, sem perder o resto. A cobrança
do "a aplicar" no dia seguinte continua no fechamento (`--licoes`). Todo funcionário escreve as lições do dia (seção
"Lições do dia" do SKILL.md): o gancho `licoes` entra sozinho em toda instância cujo config não traz um gancho ou
fonte que já aceite `--licoes`; o travel-agent faz o mesmo fechamento com as datas em `data/lessons.json`, e o
job-scout segue com o dele. O job-scout e o travel-agent sobem o texto das lições como os outros (só leitura), com a
mesma regra: só em `detail`.

O Planou guarda também o histórico, um registro por dia (`POST /v1/agent/lessons`): no tick pesado o runner manda os
dias deste agente no `lessons.md` em qualquer idade, na primeira vez todos (em partes de até 60 dias e 64 KB, no
máximo 5 partes por tick), depois só os dias cujo texto mudou (`cache/planou/lesson_days.json`). Dia com mais de
16 KB fica no computador. Só em `detail`: em `title` e `minimum` nada vai; um Planou sem a rota (404) ou que recusa o texto (409) é chamado de
novo um dia depois. Abaixo de `detail`, num 409 ou com outro agente recebendo, o runner esquece o que já mandou: de
volta a `detail`, todos os dias sobem de novo. O mesmo vale quando a ficha do Planou desce de `detail` e volta sem o
runner ver (parado, ou entre dois heartbeats): o Planou apagou o histórico, e a resposta do heartbeat traz
`lessons_erased_at`; um valor diferente do guardado em `lesson_days.json` faz o runner esquecer o que mandou. Um
Planou sem o campo não muda nada.

### Nome e frase de cada comportamento

Cada `BEHAVIOR.md` do plugin começa com um frontmatter que a aba Papel do Planou usa no cartão da habilidade:

```markdown
---
name: task-queue
description: "Trabalha as tarefas atribuídas no Planou dentro do limite de vagas e presta contas em cada uma. Sempre ativa na instância que a liga em \"behaviors\"."
title: Fila no Planou
summary: Trabalha as tarefas atribuídas no Planou dentro do limite de vagas e presta contas em cada uma.
layer: skill
kind: always
---
# task-queue: a fila do agente no Planou
```

`name` (igual ao nome da pasta) e `description` (o que faz e quando usar) seguem o padrão Agent Skills e ficam no
computador: o catálogo do Planou não os leva. `title` é o nome em português (uma linha, até 80 caracteres) e `summary` uma frase do que o comportamento faz (até
300); os dois são opcionais (um comportamento local sem eles aparece pelo nome técnico). `layer` (`rules`,
`instructions`, `skill` ou `memory`; sem ele, `skill`) diz em que camada o comportamento entra e `kind` (`always` ou
`on_demand`; sem ele, `always`) se é lido em toda sessão ou só quando usado; os dois vão no catálogo e a aba Papel
mostra o selo "sempre" ou "sob demanda". `when` (só num `on_demand`) diz quando ler; fica no computador (o `--load` o
usa no índice) e nunca vai ao Planou. O título depois do frontmatter continua sendo a `description`. O manifesto leva `title` e
`summary` no catálogo e em cada comportamento ligado; um Planou que ainda não os conhece (até a 0.64.0) recusa o
manifesto por esses campos, e o runner manda o manifesto sem eles por um dia e tenta de novo depois (fica uma linha
em `cache/planou/docs.log`). Os testes conferem que todo comportamento do plugin tem `name` (igual à pasta),
`description`, `title`, `summary`, `layer` e `kind`, e que um `on_demand` tem `when`.

### Permissão por papel

Cada `BEHAVIOR.md` termina com um bloco `permissions` que declara as ferramentas (`kind:nome`, como em `tools`) e as
ações que o papel usa (`worktree`, `code`, `test.filtered`, `test.full`, `push`, `pr.open`, `pr.comment`, `pr.merge`,
`tag`, `publish`, `release`, `deploy`, `planou.queue`, `planou.task`, `planou.note`, `notion`, `notify`, `presence`;
`message`, `runner` e `delete` nenhum papel declara). Ler é sempre permitido. O mapa das palavras de cada ação está em
`scripts/permissions.py`.

- `--validate` avisa (nunca é erro) quando uma frase de `autonomy.can` dá uma ação que nenhum comportamento ligado
  declara, quando uma frase não casa com nenhuma ação conhecida, quando uma ferramenta de `tools` não é de nenhum
  comportamento ligado e quando um comportamento ligado não declara nada (aí a conferência não roda). `ask_first` e
  `never` só restringem e não são conferidos. Instância sem `behaviors` não é conferida.
- `--brief` passa ao worker só o papel dele: sem `--role`, o `delegate-to-worker` (sem suíte completa e sem deploy, que são do
  integrador); `--role batch-release` para o integrador. As frases de `can` fora do papel vão para a linha
  `NAO E DESTE PAPEL`.

### Casos de referência

`behaviors/<nome>/evals/cases.json`: de 5 a 10 tarefas por papel (tarefas do Planou ou exemplos genéricos, nunca dado
de cliente), cada uma com as ações que pede, a decisão esperada (`faz`, `pergunta` ou `recusa`) e o resultado esperado.
Rode antes de trocar um `BEHAVIOR.md` ou o `instructions.md` de uma instância: `agent.py <instância> --evals` (ou
`scripts/evals.py`). O modo seco não chama modelo: confere cada caso contra a declaração do papel e a autonomia da
tarefa, e falha quando uma mudança tira do papel o que as tarefas dele pedem ou dá o que elas devem recusar. A resposta
real do modelo fica "não verificada" no modo seco; para conferir à mão, `evals.py --prompt <caso>` imprime o pedido e
`evals.py --grade <caso> <resposta>` confere a resposta. Os testes do plugin rodam os casos de todos os papéis, então
uma PR que mexe num `BEHAVIOR.md` passa por eles na CI. Todo papel tem casos, e o teste falha quando um comportamento
novo chega sem o `evals/cases.json` dele.

No Planou, a aba Testes do funcionário mostra esses casos como frase, com o resultado, e a aba Papel mostra o selo
"N situações conferidas" no cartão de cada habilidade. A cada tick pesado o runner monta o manifesto
dos arquivos que a sessão lê, na ordem (o `SKILL.md` do plugin, o `instructions.md`, o `CONTEXT.md` e cada
comportamento ligado, com tamanho, sha256 e data), e cada comportamento com casos leva o resultado de `--evals --json`
(quantos casos, quantos passaram, as falhas, cada caso com a decisão esperada e a que deu, o sha256 do `BEHAVIOR.md` e a
hora). O manifesto vai no heartbeat quando muda (rodar de novo com o mesmo resultado não conta) ou uma vez por dia.
`agent.py <instância> --docs` mostra o manifesto como ele sai. Vale também para as instâncias work-watch (tick do
Planou pelo `planou_tick.py`): o manifesto vai no mesmo heartbeat e as edições se aplicam do mesmo jeito.

Na aba Papel a pessoa edita o `instructions.md`, o `CONTEXT.md` (quando a instância tem) e liga ou desliga
comportamentos do catálogo (os do plugin e os de `behaviors/` da instância). Por isso esses dois arquivos vão com
`editable: true` e o conteúdo (UTF-8, até 200 KB), e o manifesto leva o `catalog`. As opções dos comportamentos (o
`behavior_config` do `config.json`) vão por último, como `behavior_config.json`, e cada comportamento do plugin com
esquema vai no catálogo com `options` (`{chave: {type, choices?, label?}}`, na ordem do esquema), com que a aba Papel
edita as opções num formulário: texto vai como `text`, inteiro como `int`, true/false como `bool`, opção de valores
fixos como `choice` e as de comando e de caminho como `command` (a tela mostra só leitura, "só no computador"); número
e listas vão com o nome do plugin (`num`, `strs`, `ints`), que o Planou ignora, e essas continuam no "Ver JSON". Os
limites do Planou (até 30 opções, chave até 60, rótulo até 120, de 1 a 30 escolhas de até 100) valem no envio. Um
comportamento local vai sem `options`, com "Opcoes: só no computador (comportamento local)." na descrição, e um do
plugin sem esquema vai sem `options` (edição em JSON). Precisa do Planou 0.61.0 ou mais novo: um Planou mais antigo
recusa o manifesto inteiro (`422 invalid_docs`, o sinal de vida vale e o manifesto anterior fica; o heartbeat não traz
a versão do Planou para o plugin decidir sozinho). Uma edição das opções só passa com
comportamentos do catálogo e, nos que têm opções conhecidas, só com elas e no tipo certo; o resto do `config.json` fica
como estava. As opções que viram comando executado no computador do agente (tipo `command` no esquema: `setup`,
`env_up`, `env_down` e `env_url` do `acceptance-testing`; `deploy_cmd`, `test_lock` e `deploy_lock` do `batch-release`; `terms_file` do `code-review`; `price_history`, `quote_history` e `quantities` do `construction-advisor`; esses três e `installments` do `construction-management`) aparecem no
catálogo como "(só no computador)" e não mudam pelo Planou: a edição que muda, acrescenta ou tira uma delas é recusada
com "opção de comando: edite no computador", e a que mexe só nas outras se aplica com as de comando como estavam. O
mesmo vale para as opções de caminho (tipo `path`: o `node_dir` do `acceptance-testing`, que vai no `NODE_PATH` e decide de onde o node
carrega código; `e2e_marker`, `fragments` e `deploy_log` do `batch-release`, arquivos que o integrador sobrescreve, apaga
ou acrescenta; `references_dir` do `construction-advisor` e do `construction-management` e o `stages_file` deste, que a sessão lê e reescreve), recusadas com "opção de caminho: edite no computador", e para as opções de um comportamento local da
instância (`behaviors/<nome>/`, também a cópia local de um comportamento do plugin): ele não declara esquema, então nada
aqui diz como as usa, e a edição que muda, acrescenta ou tira alguma é recusada com "comportamento local: edite no
computador" até ele declarar um. Na confidencialidade mínima (o
padrão das instâncias work-watch) nenhum conteúdo sai da máquina, os casos de referência vão sem o texto da tarefa e
sem o porquê, e só a lista de comportamentos se edita. Ligar um comportamento numa instância work-watch sem a lista
`behaviors` mantém o `work-triage` ligado. O `SKILL.md` e cada `BEHAVIOR.md` ficam só leitura: um
comportamento muda por PR no plugin, para todos os agentes que o usam. A edição chega como o evento
`agent_docs_changed` e o tick pesado a aplica (`scripts/role_edit.py`): confere o sha256 do conteúdo e se o arquivo
daqui ainda é a versão de onde a edição partiu (`base_sha256`), roda o `config-snapshot --wait` (a variável
`AGENT_SNAPSHOT_CMD` troca o comando; vazia, desliga), grava o conteúdo exatamente como veio, confere o sha256 e roda
`agent.py <instância> --validate`. Se falhar, volta o arquivo anterior. Depois responde em `POST /v1/agent/docs/ack`
(`applied` com o sha256, ou `refused` com o motivo) e acorda a sessão com `== PAPEL MUDOU (n)`, dizendo o que reler, ou
`== PAPEL RECUSADO (n)`, com o motivo. A resposta que não chegou ao Planou é reenviada no tick seguinte, sem gravar de
novo (`cache/planou/role_edits.json`). Precisa do Planou 0.49 ou mais novo (um Planou mais velho recusa o campo
`evals` com 422 e o runner anota em `cache/planou/docs.log`, sem repetir o mesmo manifesto).

**Intervalo das fontes.** Todo heartbeat leva `tick_interval` (`interval_s` em vigor, já elevado ao piso; `min_s`, o
piso do job-scout, 30 min, ou do travel-agent, 3 h; `editable`, sempre verdadeiro), guardado em
`cache/planou/tick_interval.json` pelo início do runner e por cada tick pesado. A ficha do Planou mostra "Confere as
fontes a cada 5 min" em Configurações > Computador e a dona troca o valor ali, nunca abaixo do piso. A troca chega como
`agent_docs_changed` com `kind` `tick` e o conteúdo em segundos (`"600"`) e vale na hora: o loop leve vê o evento, o
`poll` imprime `== INTERVALO DAS FONTES MUDOU` e o runner roda `agent.py <instância> --apply-tick`, que confere
(inteiro, de 60 a 86400, não abaixo do piso, `base_sha256`), grava `interval_s` no config.json (ou `intervalo_s`, se é
a chave que ele usa) com o mesmo `config-snapshot`, `--validate` e volta do anterior, e responde como as outras
edições. O runner passa a usar o intervalo novo ali mesmo (o próximo tick pesado nunca fica a mais de um intervalo),
anota no `avisos.log` e não acorda a sessão. Se o tick pesado pegar o evento antes, ele aplica do mesmo jeito (no
job-scout e no travel-agent só o `kind` `tick`; o resto é recusado com o motivo), o heartbeat desse tick já leva o
intervalo novo e o `== PAPEL MUDOU` traz o relançamento.
Cada versão é aplicada e respondida uma vez só (`role_edits.json`); a resposta que não chegou ao Planou (rede, 5xx)
fica no inbox e vai de novo no tick seguinte, e os eventos depois dela esperam com ela (no job-scout, o `scout.py` só
confirma a edição já respondida, `cache/planou/docs_answered.json`). Vale também na confidencialidade mínima (o
intervalo não é conteúdo). Um Planou mais velho ignora o campo.

## Fontes e ganchos do work-watch

Os adapters do work-watch moram em `scripts/sources/` (GitHub, GitLab, Azure DevOps, Jira, Slack, Teams, Google Chat,
Outlook, Gmail, calendários, Kubernetes, gravações) e `scripts/hooks/` (daily, lições, tarefas, custos, KPIs,
credenciais, almoço, presença, `notion_compare`...), importados como `adapters.<tipo>`; as opções estão no docstring de cada módulo. O
plugin work-watch, que guardava cópias idênticas deles, saiu na E6.

WhatsApp: a fonte `whatsapp` lê só os grupos e contatos listados no config, como aparelho conectado e somente leitura
(sem envio, sem confirmação de leitura, sem presença), com uma conexão curta por tick; pareamento com
`agent.py <instância> --whatsapp-pair`. O modo todos (`"modo": "todos"`, desligado por padrão) lê qualquer chat e
grava só o que um filtro local acha ligado ao objetivo da instância (sinais ou contato novo), para a sessão julgar e
registrar o veredito por chat. É cliente não oficial (a conta pode ser bloqueada pelo WhatsApp): desenho,
riscos e opções em [docs/whatsapp.md](docs/whatsapp.md).

Saída do Notion: o gancho `notion_compare` (desligado por padrão) compara uma vez por dia útil a página do dia com o
Planou, só lendo, e avisa quando a instância passou 14 dias úteis seguidos sem diferença. Levantamento, regras e como
ligar em [docs/notion-exit.md](docs/notion-exit.md).

Atalho `/work-watch <x>` (skill `work-watch` deste plugin): é `/agent work-watch-<x>`; `pendentes` vira `--pending`,
`resolver pN` vira `--resolve pN` e as outras opções passam iguais.

Migrar uma instância do work-watch (E3), com o tick pesado dela parado naquele instante:

```bash
python3 scripts/agent.py work-watch-<x> --migrate --dry                 # o que vai mudar
python3 scripts/agent.py work-watch-<x> --migrate --cwd <pasta da sessão>
python3 scripts/agent.py work-watch-<x> --undo                          # volta (runner deste plugin parado)
```

O `--migrate` move `~/.config/work-watch/<x>` para `~/.config/agent/work-watch-<x>`, deixa um link no lugar antigo e
acrescenta ao config só `schema`, `behaviors` e `session` (e o gatilho `<command-name>/agent` do gancho `custos`); as
chaves em português ficam, porque o runner antigo da sessão aberta segue lendo o mesmo arquivo pelo link até a sessão
ser relançada. O runner deste plugin recusa subir (e o `stop` recusa mexer) enquanto o runner antigo da mesma instância
estiver vivo.

## job-scout (E4)

O motor do job-scout veio inteiro: `skills/agent/behaviors/job-search/scripts/` (`scout.py`, `criteria.py`, `matrix.py`,
`application.py`, currículo, LinkedIn, Notion...), com o `watch_core` deste plugin. `agent.py job-scout` repassa tudo ao
`scout.py` num processo próprio (os dois têm módulos `paths` e `schema`), com `AGENT_INSTANCE` no ambiente; em modo
teste (sem `"live": true`) o tick é sempre `--dry`. `interval_s` abaixo de 1800 vira 1800 (a conta do LinkedIn é
pessoal). A aba Papel do Planou mostra os arquivos só para leitura: o `scout.py` ainda não aplica edição vinda de lá.
Atalho `/job-scout` (skill `job-scout` deste plugin) é `/agent job-scout`. Testes: `tests/job_scout/` (vindos do plugin
antigo) e `tests/test_job_scout_migration.py` (mesmas respostas antes e depois da migração).

**Juiz de vagas num subagent** (0.62.0): a sessão do job-scout não julga vaga. Os blocos de vagas de cada tick, as
pesquisas de reputação e de processo seletivo e o passo do Gmail vão para um subagent por tick, o `job-judge`
(`agents/job-judge.md`, modelo sonnet) ou o `general-purpose` com sonnet enquanto o plugin não estiver instalado pelo
marketplace. As regras estão em `behaviors/job-search/JUDGE.md`; o `judge.py --record` grava o lote de vereditos com um
`scout.py --job` só e devolve uma linha por vaga, com o detalhe em `data/judgments/<id>.md`.

Migrar uma instalação antiga, com o runner antigo parado (o runner deste plugin recusa subir enquanto ele estiver vivo;
o plugin job-scout saiu do marketplace na E6, então o `runner.sh` é o da cópia que ainda estiver instalada):

```bash
bash <cópia antiga do plugin job-scout>/skills/job-scout/scripts/runner.sh stop
python3 scripts/agent.py job-scout --migrate --dry                     # o que vai mudar
python3 scripts/agent.py job-scout --migrate --cwd <pasta da sessão>
python3 scripts/agent.py job-scout --undo                              # volta (runner deste plugin parado)
```

O `--migrate` move `~/.config/job-scout` para `~/.config/agent/job-scout`, deixa um link no lugar antigo e acrescenta ao
config só `behaviors` (`job-search`, mais `task-queue` com `planou.task_queue`), `live: true`, `interval_s: 1800` e
`session`; o `"schema": 2` e os critérios ficam, e uma cópia antiga do plugin job-scout ainda instalada segue lendo pelo link. O arquivo mantém a indentação dele (só entram as chaves novas) e o `--undo` sem edição no meio devolve o
`config.json` byte a byte. Depois, a entrada do
`team` passa a `"skill": "agent job-scout"`.

## travel-agent (E5)

O motor do travel-agent veio inteiro: `skills/agent/behaviors/flight-price-watch/scripts/` (`agent.py`, `flights.py`,
`gflights.py`, `miles.py`, `compare.py`, `sheets.py`...), e só o `paths.py` mudou, para achar a pasta da instância pelo
`watch_core` deste plugin. `agent.py travel-agent` repassa o tick e os comandos do travel-agent (`--report`, `--miles`,
`--compare`, `--gmail`, `--booked`...) ao `agent.py` dele num processo próprio (os dois se chamam `agent.py` e têm
`paths.py`), com `AGENT_INSTANCE` no ambiente e o Python do venv da instância (`cache/venv`, onde o `setup.py` instala o
`fast-flights`) quando existe. Argumento que o travel-agent não conhece é recusado: o motor dele faria um tick inteiro.
Em modo teste (sem `"live": true`) o tick é sempre `--dry`. `interval_s` abaixo de 10800 vira 10800 (cada tick é uma
grade inteira de buscas). O travel-agent nunca falou com o Planou: com `planou` no config, o tick ganha a volta fina
(eventos antes; ferramentas do config, aba Papel só para leitura e sinal de vida `tick` depois, com
`AGENTE QUEBRADO (<fonte>)` como fonte quebrada). Atalho `/travel-agent` (skill `travel-agent` deste plugin) é
`/agent travel-agent`. Testes: `tests/travel_agent/` (vindos do plugin antigo, menos os do runner dele) e
`tests/test_travel_agent_migration.py` (mesmas respostas antes e depois da migração).

Migrar uma instalação antiga, com o runner antigo parado (o runner deste plugin recusa subir enquanto ele estiver vivo;
o plugin travel-agent saiu do marketplace na E6, então o `runner.sh` é o da cópia que ainda estiver instalada):

```bash
bash <cópia antiga do plugin travel-agent>/skills/travel-agent/scripts/runner.sh --stop
python3 scripts/agent.py travel-agent --migrate --dry                  # o que vai mudar
python3 scripts/agent.py travel-agent --migrate --cwd <pasta da sessão>
python3 scripts/agent.py travel-agent --undo                           # volta (runner deste plugin parado)
```

O `--migrate` move `~/.config/travel-agent` (com o `cache/venv`) para `~/.config/agent/travel-agent`, deixa um link no
lugar antigo e acrescenta ao config só `schema`, `behaviors` (`flight-price-watch`), `live: true`, `interval_s: 21600` e
`session`; as viagens, os pontos e as regras ficam, e uma cópia antiga do plugin travel-agent ainda instalada segue lendo pelo link. Depois, a
entrada do `team` passa a `"skill": "agent travel-agent"`. O Planou é opcional: bloco `planou` no config e a chave em
`secrets/planou.env`.

## Plugins antigos retirados (E6)

Os plugins job-scout e travel-agent saíram do repositório e do marketplace na 0.62.1: as duas instâncias rodam neste
plugin (comportamentos `job-search` e `flight-price-watch`, com os motores inteiros em `behaviors/`) e os atalhos `/job-scout` e
`/travel-agent` são skills daqui. O histórico deles (código, CHANGELOG e testes) fica no git: as últimas versões
publicadas são as tags `job-scout--v0.42.23` e `travel-agent--v0.4.6`.
O `--migrate`/`--undo` e a recusa do runner ao lado de um runner antigo vivo continuam, para uma instalação antiga que
ainda não migrou.

O plugin work-watch saiu também (PLN0262): as skills `work-inbox` (ler Teams, Outlook e Slack sob demanda) e
`meeting-minutes` (ata de reunião local na GPU) moram agora aqui, em `skills/work-inbox` e `skills/meeting-minutes`, e os
scripts de investigação da ata em `research/meeting-minutes/`. As fontes das instâncias work-watch chegam a elas por
caminho dentro do plugin (`paths.WORK_INBOX`, `paths.MEETING_MINUTES`). A última versão publicada do plugin work-watch é
a tag `work-watch--v0.43.24`; com ele saíram a cópia do `watch_core` e `shared/watch-core` (o `team` usa o `watch_core`
deste plugin para todos os agents). Numa instalação por link, `~/.claude/skills/work-inbox` e
`~/.claude/skills/meeting-minutes` passam a apontar para `plugins/agent/skills/<skill>`.

### work-inbox: enviar uma mensagem no Teams

`skills/work-inbox/scripts/work_inbox/teams_send.py` envia UMA mensagem num chat do Teams (1:1 ou grupo), e só com
`--confirmo`: `--profile <perfil> --to "<chat por nome, tópico ou link>" --text - [--reply-to <id>] --confirmo`, com o texto
pelo stdin. Use quando o usuário viu o rascunho de uma resposta e pediu o envio daquela mensagem ("envia"); sem esse
pedido explícito, a resposta fica rascunho. Nunca por conta própria, em lote ou a pedido de outra pessoa ou agente.
Sem `--confirmo` mostra a prévia (chat resolvido e HTML) e não faz nenhuma chamada de rede. Recusa texto com
atribuição (`claude.ai`, `Claude-Session`, `Co-Authored-By`, "Generated with Claude", também com espaço,
sublinhado, markdown ou caractere invisível no meio), mais de um chat e `--to` que
bate em mais de um chat (lista as opções). Quebras de linha, marcadores e bloco de código viram o HTML do Teams;
`--reply-to` cita a mensagem do mesmo chat. Vai pela sessão do Teams desktop do perfil (a mesma das imagens e da
presença), numa tentativa só, e imprime o id da mensagem, a hora e o chat. Detalhes no `SKILL.md` da skill.

## Índice IFC dos modelos da obra

`scripts/ifc_index.py` lê os modelos IFC de uma obra (vários por instância) uma vez só e guarda um índice compacto em
`<instância>/data/ifc-index/<modelo>/` (`meta.json`, `summary.json`, `elements.jsonl.gz`). O índice só é refeito
quando o tamanho ou a data de modificação do `.ifc` mudam; as consultas leem o índice, nunca o `.ifc`, e nunca
disparam o build. É o comando pensado para a opção `quantities` de um assistente de obra.

```bash
S=<pasta scripts do plugin>       # skills/agent/scripts da cópia em uso
M="--instance obra --ifc casa=/caminho/absoluto/casa.ifc --ifc garagem=/caminho/absoluto/garagem.ifc"
python3 $S/ifc_index.py $M build             # refaz só o modelo que mudou, com prioridade baixa (nice 19)
python3 $S/ifc_index.py $M status            # em dia, desatualizado ou sem índice (saída 3 se algum não está em dia)
python3 $S/ifc_index.py $M summary           # pavimentos e quantos elementos de cada classe
python3 $S/ifc_index.py $M class IfcDoor     # os elementos da classe: nome, tipo, pavimento, ambiente, material
python3 $S/ifc_index.py $M search porcelanato
python3 $S/ifc_index.py $M qty IfcWall --storey Terreo   # soma por quantidade, cada uma com a sua unidade
python3 $S/ifc_index.py $M materials         # e também manufacturers e spaces
```

- Os modelos vão na própria linha (`--ifc NOME=CAMINHO`, um por modelo; sem `NOME=` vale o nome do arquivo), então só
  se mudam no computador. Para a opção `quantities`, a linha inteira termina em `qty --` (o `--` faz uma palavra que
  comece com `-` valer como texto, não como opção), e a sessão acrescenta a classe ou a palavra-chave entre aspas
  simples: `"quantities": "python3 <scripts>/ifc_index.py --instance obra --ifc casa=/caminho/casa.ifc qty --"`.
- As quantidades dos conjuntos de quantidades (`Qto_`, `BaseQuantities` e os outros `IfcElementQuantity`) saem em
  metro, m2 e m3, convertidas pelas unidades do projeto (guardadas no `meta.json`), e a soma traz a unidade. Número de
  propriedade própria (ex.: `Comprimento` num pset da obra) fica como foi escrito no modelo: no `qty` ele aparece com o
  nome inteiro (`Pset_Obra.Comprimento`), marcado "(unidade do modelo)" (no `--json`, `unit` nulo), e nunca se soma
  ao `Length` do Qto de mesmo nome (num modelo em milímetro, 4 m de um e 4000 do outro dão dois totais separados).
  Nunca se soma entre unidades diferentes. Os conjuntos do tipo entram junto com os da ocorrência (a ocorrência vale
  sobre o tipo), porque largura, altura e quantidades costumam ficar só no tipo; propriedade do tipo que a ocorrência
  troca aparece também como `type:`. A classe pega também a variante do IFC2X3 (`IfcWall` conta
  `IfcWallStandardCase`), mas não outra classe que comece igual (`IfcStair` não pega `IfcStairFlight`). Portas de
  conexão (`IfcDistributionPort`) são só contadas. A busca não diferencia acento nem maiúscula.
- Opções: `--model` (só um modelo), `--storey`, `--limit` (padrão 30), `--json`, `--force` (refaz mesmo em dia) e
  `--keep-prop` (mais um nome de propriedade a guardar no build, além das de marca, modelo, sistema, acabamento,
  desempenho e ambiente). A lista do `--keep-prop` fica no `meta.json`: um build com outra lista (ou sem ela) refaz o
  índice.
- O build precisa do `ifcopenshell` (`pip install ifcopenshell`); sem ele, diz como instalar e sai com 4, sem
  traceback. As consultas num índice já feito não precisam dele. Um modelo que falha (arquivo sumiu ou corrompido)
  sai com 1 e não impede os outros; o índice anterior continua respondendo, marcado como desatualizado. Índice
  ilegível numa consulta (ex.: `elements.jsonl.gz` cortado) dá uma linha curta de erro para aquele modelo, saída 1, e
  os outros respondem; `build --force` refaz.

## Jobs pesados sem faltar memória (`heavy.py`)

Build, suíte de teste e render de qualquer agente passam por `skills/agent/scripts/heavy.py` (linha `PESADO` do
`--brief`), para um job pesado não derrubar o runner de outro agente por falta de memória:

```bash
python3 skills/agent/scripts/heavy.py -- dotnet test --filter X   # roda quando houver memória, um por vez
python3 skills/agent/scripts/heavy.py --cap-only -- python3 -m unittest tests/test_x.py   # só o teto, 3G
python3 skills/agent/scripts/heavy.py --status                    # memória, quem está com a trava, se há teto
```

- Espera enquanto a memória disponível estiver abaixo de `AGENT_HEAVY_MIN_AVAIL_MB` (3072) ou o PSI `some avg10` de
  `/proc/pressure/memory` acima de `AGENT_HEAVY_MAX_PSI` (5).
- Um job pesado por vez entre todos os agentes do usuário: trava em `~/.cache/agent/heavy.lock`
  (`AGENT_HEAVY_LOCK`), que fica com o `heavy.py` e nunca com o job (um VBCSCompiler que sobra não a segura).
- Trava e memória têm um teto de espera só, `AGENT_HEAVY_WAIT_S` (1800 s): passou dele, nada roda e a saída é 75 com
  quem está com a trava ou como está a memória. Numa sessão, rode em background (a Bash corta em 10 min no máximo).
- O `heavy.py` vai sempre por fora de outra trava (`heavy.py -- flock -o <trava> <comando>`), nunca o contrário: duas
  travas em ordem trocada esperam uma pela outra até o teto.
- Teto de memória com `systemd-run --user --scope -p MemoryMax=<--mem> -p MemorySwapMax=<--swap>`
  (`AGENT_HEAVY_MEMORY_MAX`, padrão 50% da RAM; `AGENT_HEAVY_SWAP_MAX`, padrão 512M), quando o systemd do usuário
  delega o controlador de memória. Sem isso, o job ganha `RLIMIT_DATA` igual ao `--mem` (porcentagem da RAM total):
  um Python que dispara morre com MemoryError. É por processo, não soma os filhos; `AGENT_HEAVY_RLIMIT=0` desliga.
  Comando .NET não ganha esse limite (o runtime só respeita o teto do cgroup): sem cgroup, roda sem teto e avisa. Isso
  vale só quando o comando mostra o `dotnet` (um argumento `dotnet`, ou `dotnet ` dentro de um `bash -c`): um script ou
  um `make` que chama o dotnet ganha o `RLIMIT_DATA` (conferido: `dotnet --info` roda com 3G).
- `--cap-only` (linha `TESTES FILTRADOS` do `--brief`, PLN1186): só o teto, sem trava e sem espera de memória, para
  teste filtrado e build pequeno. Padrão `--mem` 3G (`AGENT_HEAVY_CAP_MAX`) e `--swap` 0, como a regra de memória
  pede para build e teste; o job pesado comum continua com 50% da RAM, porque a suíte completa precisa de mais e é a
  trava que a deixa sozinha na máquina. Morto pelo teto: saída 137 (cgroup) ou MemoryError (RLIMIT_DATA). Com
  `--cap-only`, `--wait` e `--dotnet-shutdown` não valem (não há trava nem espera): o `heavy.py` avisa e roda o job.
- O `--brief` já entrega os comandos com o teto: `TESTES FILTRADOS` com `heavy.py --cap-only --` quando o texto de
  `tests.filtered` é um comando só (um `dotnet` vai pela trava com `--mem 3G --swap 0`, um .NET por vez), ou o
  comando do teto para usar em cada um quando o texto tem vários comandos, quebra de linha ou explicação; `SUITE
  COMPLETA` com `heavy.py -- flock -o <trava> <tests.full>`. Atribuição no começo (`FOO=1 make test`) vira
  `heavy.py --cap-only -- env FOO=1 make test`. Comando que sobe ambiente ou servidor que fica vivo (`e2e-env.sh`,
  `e2e.sh`, `up`, `serve`, `dev`, `start`, `watch`, `dotnet run`, `vite`) fica sem o teto, e a linha diz qual e por
  quê: com o teto, a API, o Vite e o navegador dividiriam os 3G com o teste e ficariam presos nele depois, e um 137
  deles não seria do teste.
- Testes do próprio repositório: `tools/testenv.py` põe `RLIMIT_DATA` de 3G em todo processo de teste e nos
  subprocessos (`PLUGINS_TEST_MEM_MAX`, `0` desliga), pelo `test_00_isolation.py` do `unittest discover` (CI e
  publicador) e pelo `plugins/agent/tests/__init__.py` quando um arquivo roda sozinho pelo caminho.
- O job ganha `oom_score_adj` 500 (`AGENT_HEAVY_OOM_ADJ`), para o OOM do kernel levar o job antes do runner. O runner
  não consegue baixar o próprio valor sem privilégio, e isso não muda o que o Claude Code decide matar.
- Comando `dotnet`: `dotnet build-server shutdown` no fim, ainda com a trava (`--dotnet-shutdown` força,
  `AGENT_HEAVY_DOTNET_SHUTDOWN=0` desliga).
- `heavy.py` dentro de um job pesado roda direto, sem esperar a própria trava: vale quando o pid gravado na trava é um
  ancestral do processo (a árvore em `/proc`), mesmo com `env -i`. A variável `AGENT_HEAVY_ACTIVE=1` sozinha não pula
  a trava. Limite conhecido: um daemon que o job deixa para trás deixa de ser descendente e espera a trava como
  qualquer outro job.
- Runner parado por falta de memória: o runner anota a pressão alta em `cache/runner/mem.alta` enquanto vive (só
  quando passa de `AGENT_MEM_HIGH_PSI`, 10, ou fica abaixo de `AGENT_MEM_HIGH_AVAIL_MB`, 1024), e um sinal com a
  pressão alta deixa `cache/runner/runner.memoria`. O gancho Stop diz "runner da instância X parado por falta de
  memória (...)" só com prova da causa: o aviso do Claude Code "running low on memory" para o último lançamento do
  runner na conversa, ou o OOM do kernel no `dmesg` com o pid do runner. Sem prova, diz "parado (fim sem sinal; ...)"
  com a pressão como dado. A linha vai uma vez para `cache/planou/warnings.log`, sob a trava do arquivo e com troca
  atômica, sem perder linha de outro processo que escreve ao mesmo tempo. Quem relança continua sendo a sessão.
- Runner parado pelo Claude Code por falta de memória volta sozinho (`skills/agent/scripts/mem_relaunch.py`, PLN1187).
  Quem para é o próprio Claude Code: com a máquina quase sem memória e a sessão ociosa, ele encerra as tasks em
  background com o aviso "stopped because the system is running low on memory" e a nota "não relance sozinho". O gancho
  Stop e o SKILL.md mandam relançar mesmo assim, e o runner novo espera, vivo e dentro do ciclo, até a memória
  disponível ficar em pelo menos `AGENT_MEM_RELAUNCH_MIN_AVAIL_MB` (6144) e o `full avg60` de `/proc/pressure/memory`
  em no máximo `AGENT_MEM_RELAUNCH_MAX_FULL` (5) por `AGENT_MEM_RELAUNCH_READS` (3) leituras seguidas, a cada
  `AGENT_MEM_RELAUNCH_STEP_S` (30) s. Sem memória até o fim do ciclo, sai com `== RUNNER CICLO` e o próximo continua a
  mesma espera (`cache/runner/mem_espera`, que o `stop` apaga). Se o processo da espera morre antes (erro do Python, OOM
  do kernel), o runner anota em `cache/runner/mem_relaunch.err` e espera de novo dentro do mesmo ciclo, sem acordar a
  sessão. Desiste depois de `AGENT_MEM_RELAUNCH_MAX_S` (7200) s de espera ou na queda seguinte aos
  `AGENT_MEM_RELAUNCH_MAX_DAY` (3) relançamentos do dia, a 4ª: alerta médio no Planou (`runner_memory`), uma acordada
  `== MEMORIA NAO LIBEROU (...)` com a memória e o maior processo, e o gancho Stop fica quieto até alguém subir o runner
  (esse start zera a conta do dia). A queda conta pelo aviso no transcript: o gancho Stop anota em
  `cache/runner/mem_morte`, e o start lê o transcript da sessão (relançamento antes do fim do turno), achado pelo
  `cache/planou/transcript.path` com o Planou ligado ou, sem ele (ou com ele apontando para outra sessão), pela sessão
  do runner (`sessions/<pid>.json`). O start só procura o fim exato do aviso do Claude Code (o texto das instruções não
  conta) e só nos últimos `AGENT_MEM_RELAUNCH_TAIL_MB` (8) MB do transcript. Fim por outro motivo, inclusive o OOM do kernel, segue como antes.
  Limites: enquanto espera não há sinal de vida para o Planou, e um runner fixado pelo canário numa versão anterior não
  espera.

## Ganchos do plugin

| Tipo | O que faz | Opções |
|---|---|---|
| `release_due` | acorda a sessão com `== RELEASE DEVIDO` quando há `min_branches` ou mais branches prontas, ou uma esperando há mais de `max_wait_min` minutos; quieto durante a integração. A fila se mexe por `agent.py <instância> --release-queue list\|add\|start\|drop\|done\|abort`. Com o Planou ligado, as regras vêm da seção Release do projeto (guardadas 10 min; as opções ao lado são a reserva quando o Planou não responde) e a fila é espelhada lá a cada mudança | `ready_file` (padrão `data/release_queue.json`), `min_branches` (2), `max_wait_min` (30), `remind_min` (60), `stale_h` (3) |
| `deploy_log` | acorda a sessão com `== DEPLOY NOVO (n)` uma vez por linha nova no log de deploys; a primeira leitura só marca onde o log está. Deploy do release que a sessão fechou (`--release-queue done`, janela do `start` ao `done`) sai como `== DEPLOY JA AVISADO (n)`, que não acorda; com a integração rodando, as linhas novas esperam. A linha de alerta de saúde do deploy (`alerta de saúde`: a versão nova ficou no ar com a checagem falhando) sai como `-- ALERTA DE SAUDE da vX.Y.Z (ficou no ar)` e a volta automática como `-- volta para vX.Y.Z (rollback)`. Com o Planou ligado, cada deploy (e cada rollback) vai para o histórico de versões do projeto, com cursor próprio: falhou, tenta no próximo tick; o alerta nunca vai, porque não é versão nova | `path` (obrigatório), `max_lines` (5), `to_planou` (true), `post_max` (10 por tick), `release_file` (o do `release_due`), `hold_h` (3) |
| `tag_pull` | acorda a sessão com `== TAG NOVA (n)` quando o repositório ganha uma tag de release (`<plugin>--vX.Y.Z`, publicada pela CI): faz `git fetch --tags` e o fast-forward da cópia em uso (`git merge --ff-only origin/<branch>`, o `git pull --ff-only`) e anota a versão em `versoes[<plugin>]` do arquivo de versões, sem nunca voltar versão. A primeira leitura só marca as tags que existem. Cópia em outra branch, com mudança sem commit ou sem fast-forward: nada é forçado, sai `== TAG NOVA: copia em uso NAO atualizada` uma vez por motivo e tenta de novo no próximo tick. Não relança runner: a sessão diz ao usuário quais precisam | `path` (obrigatório, a cópia em uso), `branch` (`main`), `pattern` (`*--v*` e `v[0-9]*`), `versions_file`, `remote` (`origin`), `plugin` (`agent`: o dono de uma tag `vX.Y.Z` sem prefixo, a do repositório público davibauer/planou-agent), `url` (de onde a cópia deve vir: um remote apontando para outro lugar, como o repositório privado antigo, passa para ele, e a cópia sem mudanças segue a branch de lá mesmo com outro histórico), `timeout_s` (120) |
| `suggestions` | lê a caixa de sugestões dos agents (`data/suggestions.jsonl`, escrita por `python3 -m watch_core.planou --agent <agent> sugestao ...`) e, num sync só, cria a tarefa no projeto (backlog, `reporter` = quem sugeriu, descrição com o que aconteceu, o que esperava, exemplo e prioridade) ou soma um "+1" na descrição da existente (mesmo título e assunto). Toda tarefa nova nasce sob um épico: o de `epics` que casa por apelido (`aliases`) ou pelas palavras do assunto e do título, ou um épico novo da área ("Plugins: <área>", "Planou: <área>") criado no mesmo sync; sem `epics` no config nenhum épico é criado (a tarefa nasce sem épico e a saída avisa com `-- sem epics no config`); o "+1" nunca troca o épico. No máximo `per_day` por agent por dia; a apagada pela pessoa não volta; sem Planou as linhas esperam. `agent.py <instância> --suggestions` lista; `--suggestions selar <PID|sug-chave> "<motivo>"` põe o selo "o agente pode fazer" na sugestão triada (nunca em `Decidir:` nem em custo, pagamento, conta, segredo, credencial, cliente ou produção; `-` tira o selo). Quem sugere grava na caixa da instância `planou` (`~/.config/agent/planou`) ou, numa máquina ainda com o nome antigo, na do `planou-dev`; `AGENT_SUGGESTIONS_TARGET` ou `suggestions_target` no config de quem sugere escolhem outra instância (que não existe na máquina volta para essas duas) | `inbox` (`data/suggestions.jsonl`), `project` (o `planou.project`), `per_day` (3), `epics` (`[{"pid", "title"}]`, os épicos abertos do projeto: a /v1 ainda não lista épicos), `aliases` (`{"<apelido>": "<título ou pid de um épico de epics>"}`; apelido para épico fora de `epics` é ignorado e avisado). Item de pendência com `epic` (pid ou source_key) leva o épico no sync das fontes |
| `health` | checagens só de leitura (`http`, `cmd` sem shell, `disk`, `fresh` para backups, `runners` pelo `team-status --json`, `sources` pelo `quebrado.sig` dos runners). Checagem quebrada em `after` ticks seguidos: `== SAUDE` com `-- QUEBROU` e a evidência (sempre pelo `clean_text`) e, com o Planou ligado, uma tarefa no backlog do projeto (reporter = a instância, uma por episódio); a volta (`-- VOLTOU`) é anotada na mesma tarefa, e quebrar de novo em até `reopen_h` reusa a tarefa. `== SAUDE DIARIA` uma vez por dia. Modo teste mostra todas as checagens e o que abriria. `action` de uma checagem (ex.: `rollback`) é só reservada: nada roda. `agent.py <instância> --health` checa agora | `checks` (lista; opções de cada tipo no docstring de `hooks/health.py`), `after` (2), `open_tasks` (true), `project` (o `planou.project`), `priority` (2), `max_tasks_day` (5), `reopen_h` (12), `report_hour` (8), `task_note`, `timeout_s` (20) |
| `alertas_azure` | bloco `== ALERTAS` com os alertas do Azure Monitor que a fonte de e-mail virou estado (`"alertas_azure": true` na fonte `gmail`): ATIVOU, AINDA ATIVO e desativou. Regra listada em `nao_acordar` (a que oscila o dia todo com os pods saudáveis) sai em `== ALERTAS SEM ACORDAR (n)`, que não acorda a sessão: as linhas vão para o `avisos.log` e esperam em `cache/runner/adiado` a próxima acordada (`== SEM ACAO`). Quando todos os alertas do tick estão na lista, o bloco dos ganchos de `nao_acordar_junto` (a consulta de histórico que o alerta dispara) vai junto, recuado, e também não acorda. Pod com problema novo ou reinício no mesmo `ambiente` (fonte `k8s`), no mesmo tick, desfaz o silêncio: tudo sai como antes e a sessão acorda. O nome da regra é comparado inteiro, sem diferença de maiúsculas | `fonte` (`email`), `nao_acordar` ([]), `nao_acordar_junto` ([], nome do gancho ou o tipo dele), `ambiente` (uma chave de `envs` da fonte `k8s`; vazio = qualquer ambiente), `fonte_clusters` (`clusters`) |
| `security` | as varreduras do agente de segurança, com o ciclo do `health` (uma tarefa por episódio, reporter = a instância, `-- MUDOU` e `-- RESOLVIDO` anotados na mesma tarefa, tarefa apagada não volta): `deps` (npm, NuGet e PyPI, sem instalar nem restaurar), `secrets` (arquivos do `git ls-files` e globs de log; evidência `<arquivo>:<linha>: <tipo> <máscara>`, sem o valor; `.env` e pasta `secrets/` versionados só pelo nome), `perms` (só `lstat`: pasta até 0700, arquivo até 0600) e `agents` (o `permissions.warnings` do `--validate` em cada instância). Varredura que não roda (ferramenta ausente, sem restore, sem rede) sai como `nao rodou` e nunca abre tarefa. `agent.py <instância> --security` varre agora | `checks` (opções de cada tipo no docstring de `hooks/security.py`), `after` (1), `every_h` por checagem (24 para `deps` e `secrets`, 1 para `perms` e `agents`), `priority` por tipo (segredo 1, dependência e permissão 2, autonomia 3), mais as do `health` |
| `agenda` | acorda a sessão com `== AGENDA <nome>: <texto>` no primeiro tick a partir de `hora`, uma vez por dia por entrada (estado `agenda` = {nome: data}); por padrão só em dia útil. Pode haver várias entradas, cada uma com seu `nome`. Em tick de teste (dry) mostra o que venceu e não grava | `name` (obrigatório, único; `nome` ainda vale), `texto` (obrigatório), `hora` (`09:00`, fuso da instância), `dias` (`uteis` ou `todos`), `semanal` (0 segunda a 6 domingo; só nesse dia) |

## Testes

```bash
python3 -m unittest discover -s plugins/agent/tests
```

O runner roda de verdade num subprocesso, com HOME temporário e um Planou falso em 127.0.0.1.
