# Provisionador local: o agente nasce pelo Planou

O provisionador é um serviço do usuário (systemd, no WSL ou no Linux) que cria na máquina os agentes pedidos na tela
Time do Planou (**Novo funcionário**). Ele acompanha o Planou por `/v1/provisioner`, cria a instância, guarda a
chave e informa cada passo, que aparece no cartão do funcionário: **Criando, Validado, Terminal aberto, Funcionário no ar**,
ou **Erro** com a mensagem.

Com dois ou mais computadores conectados ao workspace, o Novo funcionário pergunta em qual deles criar o agente, e o
Planou só mostra o pedido ao provisionador daquele computador. A cada início, o provisionador informa a versão do
plugin (`POST /v1/provisioner/computer`), que a tela Time mostra ao lado do computador, no ar ou fora.

## O que ele faz com cada pedido

1. Informa `creating` e cria `~/.config/agent/<nome>/` a partir do modelo `config-example/dev/`:
   - `config/config.json` com os papéis como `behaviors` (sempre com `task-queue`; sem papel, `delegate-to-worker`), a pasta
     de trabalho em `session.cwd` e `repos`, o primeiro projeto em `planou.project`, a autonomia e `"live": false`,
     a não ser que a pessoa tenha marcado **ligar**;
   - sem pasta de trabalho (a tela Time pede só o papel), nada do projeto de exemplo do modelo entra como se fosse real
     (PLN0344): `repos` fica vazio (`[]`, que quer dizer "descobrir"), sem `path` `~`, nome inventado, testes do
     modelo, conta do GitHub nem `batch-release.repo`; `session.cwd` é `~`. O `--validate` só avisa, e o agente pode
     nascer ligado: na primeira tarefa ele tira o repositório do `pr_url`, clona em `~/src/<nome>` e descobre regras e
     ambiente (`scripts/repo_discovery.py`, estado em `data/discovered.json`; [qa.md](qa.md) e o `delegate-to-worker`);
   - `config/instructions.md` com os marcadores trocados e uma seção com papéis, autonomia e projetos;
   - `data/provisioned.json`, a marca de que a pasta é dele (só remove pasta com essa marca).
   - com pasta de trabalho (o `"workspace"` do config que sai do modelo, com `{instance}` trocado pelo nome curto; sem
     ele, toda instância usa `~/WorkWatch/{instance}`, a mesma regra do `paths.workspace_for`; `null` ou `""` desliga),
     o que a pessoa edita nasce lá dentro (o `CONTEXT.md` vem no primeiro `--load`), com link no lugar
     de origem (PLN0410): `config/` (link de pasta, para a escrita atômica da aba Papel, arquivo temporário e troca de
     nome dentro de `config/`, continuar funcionando), `handoff.md` (link em `data/handoff.md`) e `memory/` (link na
     pasta de memória do Claude Code da sessão, `~/.claude/projects/<pasta da sessão>/memory`). O estado
     (`data/state.json`), os segredos e o cache continuam na instância. Nunca sobrescreve: um `config/` que já tem
     `config.json` ou `instructions.md` na pasta de trabalho (um funcionário de mesmo nome removido antes) fica como
     está e o config nasce na instância; `memory/` e `handoff.md` que já existem são ligados como estão. A memória só
     vai quando a sessão abre numa pasta só dela: na pasta pessoal (`~`), numa pasta de outro agente da lista do time,
     numa pasta onde o Claude Code já abriu sessão (`projects/<pasta da sessão>/` já existe, com ou sem memória) ou
     num caminho tão longo que o Claude Code encurta o nome da pasta (mais de 200 caracteres), ela fica onde está. Pasta de trabalho que não dá para gravar (disco não montado):
     tudo fica na instância, como antes. Sem pasta de trabalho, nada muda.
   - papel que não é de desenvolvimento e tem modelo próprio (`behaviors/<papel>/instance.json`, com
     `{"example": "<pasta de config-example>"}`, hoje o `product-radar`): as fontes e as opções do papel vêm desse
     modelo; sem `delegate-to-worker` nem `batch-release`, a autonomia e o `instructions.md` também (o `never` do modelo dev
     continua).
2. Roda `agent.py <nome> --validate` antes de retirar a chave: config quebrado nunca gasta a chave.
3. Retira a chave uma vez e grava em `secrets/planou.env` (`PLANOU_AGENT_KEY=...`, arquivo 0600 e pasta 0700).
   Informa `validated`.
4. Roda o `config-snapshot` (quando existe; falha não segura o fluxo).
5. Põe o agente em `~/.config/team/agents.json` pelo `team_agents.upsert` (PLN0112: trava e troca atômica, os outros
   agentes e os campos deles ficam como estão), com `cwd`, `skill` (`agent <nome>`) e `rotate`, e informa
   `terminal_open`; a sessão abre na janela do funcionário (`planou-agent <nome>`, onde o comando de adicionar
   funcionário termina) ou, com a extensão Team Terminals, num terminal do VS Code. Sem o arquivo, é erro até alguém rodar
   `team --list` uma vez (ele cria a lista a partir da tabela do launcher; criar aqui deixaria de fora os agentes que
   só a tabela conhece, e a extensão fecharia os terminais deles). Arquivo quebrado nunca é regravado: vira `error`.
6. Informa `runner_up` quando `cache/runner/runner.pid` aponta um runner vivo da instância. Em modo teste o runner
   não sobe (o `runner.sh` recusa), então o cartão fica em Terminal aberto com o aviso de modo teste.
7. A janela do funcionário (PLN0297): `planou-agent <nome>` (`scripts/employee.sh`) abre o Claude Code ali como o
   funcionário e religa a sessão na mesma janela quando ela acaba (rotação diária e versão nova só com a sessão parada,
   `/exit` em 10 s, queda com espera crescente, 5 quedas em 10 min param o laço). Ela segura a trava do `team <nome>`
   enquanto estiver aberta: uma segunda janela diz onde ele está e não abre outra. Pausar, remover e arquivar um
   funcionário com a janela aberta gravam `~/.config/team/<nome>.restart` com o motivo ("pausado pelo Planou",
   "removido pelo Planou", "saiu deste computador"): a janela fecha a sessão e sai. Sem o serviço (WSL sem systemd), a
   janela roda `provisioner.py once` a cada 60 s enquanto estiver aberta.
   Opcional, desligado por padrão desde a PLN0297 (`"session_fallback": "tmux"`, PLN0296): terminal pedido em modo ligado, nenhum runner depois de `session_fallback_s` (60 s) e ninguém
   com a trava do `team <nome>` (a extensão não abriu o terminal): o provisionador sobe a sessão sozinho, `team <nome>`
   num tmux destacado (soquete `agent-<nome>`; sob systemd num escopo próprio, `systemd-run --user --scope`, para que o
   reinício do serviço não derrube a sessão) e informa `terminal_open` com "sem VS Code: subi a sessao pelo terminal
   (tmux). Para ver: tmux -L agent-<nome> attach -t <nome>". Pausar, remover e arquivar fecham essa sessão. Um VS Code
   aberto depois encontra a trava e diz que o agente já está rodando.
   Reinício do computador: o tmux e o runner morrem com ele. Na volta (outro boot id: `/proc/sys/kernel/random/boot_id`
   no Linux e no WSL, `kern.boottime` no macOS), o funcionário cuja sessão o provisionador abriu pelo tmux, sem runner,
   sem trava e sem tmux, recebe `terminal_open` de novo, com o relógio zerado: o VS Code tem os 60 s dele e depois o tmux
   sobe outra vez, como da primeira vez. Isso vale também para quem estava em Runner no ar. Uma vez por boot: uma sessão
   que cai de novo no mesmo boot (ou que a pessoa fechou à mão) fica fechada até o próximo reinício; para parar de vez,
   Pausar. Sem como saber o boot (nenhuma das duas fontes), a sessão não volta sozinha: rode `team <nome>`.
8. Nenhum runner depois de `session_timeout_s` (2 min, PLN0217), contados da sessão pelo tmux ou, sem ela (sem tmux, ou
   a trava já tomada), do terminal pedido: informa `terminal_open` de novo, uma vez, com o que fazer, que o cartão e o
   comando de Outro computador mostram: "nenhuma sessao subiu: abra o funcionario num terminal do computador com:
   planou-agent <nome>"; quando a sessão do tmux subiu e o runner não, o motivo
   diz também como ver aquele terminal (o Claude Code pode estar esperando uma resposta, como a confiança na pasta).
   Vale para o terminal que o provisionador pediu em modo ligado (criar, Retomar e o Ligar de um agente adotado, este
   sem o tmux); o modo teste fica com o aviso dele.

**Pausar** para o runner, desliga a entrada no `agents.json` (`"enabled": false`, pelo `upsert`) e informa `paused`; **Retomar** liga
de novo e informa `terminal_open`. **Remover** para o runner, tira a entrada do `agents.json` (`team_agents.remove`), apaga os segredos, move a
pasta da instância (e o `.session` do `team`, se houver) para `~/.config/agent-provisioner/removed/<nome>-<hora>/` e
informa `removed`.

**Saiu deste computador.** Quando o funcionário muda de computador, ou quando este computador é revogado e o
funcionário vai para outro (PLN0203 do Planou), ele some da lista deste provisionador e a chave antiga é revogada. Numa
resposta válida da lista, cada instância com a marca `data/provisioned.json` cujo funcionário a lista não tem mais é
arquivada: o runner para, a entrada sai do `agents.json` (`team_agents.remove`), os segredos (a chave já revogada) são
apagados e a pasta, com o `.session` do `team`, vai para `~/.config/agent-provisioner/departed/<nome>-<hora>/`, com
config, dados e cache. Nada é informado ao Planou: o funcionário agora é do outro computador. Se ele voltar para este
computador, nasce de novo pela chave nova, e o arquivo fica onde está.

- Só a resposta válida da lista conta (um objeto com `agents` numa lista, cada item com `agent_id`). Falha de rede,
  Planou fora do ar, credencial recusada (401, 403) ou resposta fora do formato não arquivam nada.
- Instância sem a marca (um agente adotado, como o `planou`, ou feito à mão) nunca é parada nem arquivada, mesmo
  com a lista vazia.
- Runner que não para ou `agents.json` quebrado: a instância fica como está, o log diz por quê, e a próxima volta
  tenta de novo; as outras seguem.

## Agentes que já existiam (adotados)

Os agentes que já rodavam na máquina antes do Novo funcionário (planou, work-watch-*, tech-scout, job-scout,
travel-agent...) entram pelo **inventário**. A cada volta o provisionador manda ao Planou
(`POST /v1/provisioner/inventory`) cada agente do `~/.config/team/agents.json`, mais as instâncias do plugin agent que
ainda não estão nele, com `enabled`, a pasta (`work_dir`) e o estado do runner:

- `up`: o `runner.pid` aponta um `runner.sh` vivo;
- `stopped`: a entrada está desligada (instância que não está no `agents.json` conta como desligada: a extensão não
  abre o terminal dela), ou o agente não tem runner conhecido;
- `crashed`: a entrada está ligada e o runner não está de pé em duas voltas seguidas (uma volta só pode ser o
  relançamento depois de um tick; nela vale o último estado informado).

O nome que bate com um funcionário do workspace liga os dois, e o cartão da tela Time ganha **Ligar** e **Desligar**.
O runner de cada um sai do `team_agents.resolve`: instância do plugin agent usa o `runner.sh` dele (`runner.sh <nome>
stop`); quem tem plugin próprio usa `~/.claude/skills/<skill>/scripts/runner.sh`, com o verbo de parada que o `case
"$1"` do script aceita (`stop` no job-scout, `--stop` no travel-agent, onde um `stop` subiria outro runner). A pasta do
`runner.pid` é a do `team-status` (`runner_dir` da entrada, `~/.config/agent/<nome>/cache/runner`,
`~/.config/<nome>/cache/runner` ou `~/.config/<nome>/runner`).

- **Desligar** (`desired: "paused"`): para o runner, põe `"enabled": false` no `agents.json` (a extensão fecha o
  terminal) e informa `paused`, uma vez. Um runner que a pessoa suba à mão depois (`team <nome>`) fica.
- **Ligar** (`desired: "run"` depois de `paused`): põe `"enabled": true` (a extensão abre `team <nome>`) e informa
  `terminal_open`; `runner_up` (**Funcionário no ar**) quando o runner sobe.
- Instância do plugin que não estava no `agents.json` (tech-scout, por exemplo) é adotada desligada, a não ser que o
  runner esteja de pé; no Ligar ela ganha uma entrada só com `name`, `enabled` e `order`.
- Agente sem verbo de parada conhecido no `runner.sh` (chief-of-staff) tem o runner visto, mas Desligar vira erro
  ("pare pela sessão dele") e nada é desligado pela metade.

O provisionador **nunca** cria, muda a config ou apaga um agente adotado: o Planou não oferece Remover para ele, e o
remover dos criados só apaga pasta com a marca `data/provisioned.json` do mesmo funcionário. `agents.json` ilegível não
manda inventário (um vazio faria o Planou achar que todos saíram da máquina); um Planou sem a rota (antes da PLN0188)
responde 404 e o provisionador segue como antes.

**Gerar chave nova** na tela põe outra chave no cofre: o provisionador retira e grava por cima da antiga, e um pedido
em Erro é tentado de novo com ela. Um Erro sem chave nova é tentado de novo a cada `retry_s` (10 min).

Nome já usado na máquina (pasta em `~/.config/agent/`, pasta antiga do agent, `.session` do `team` ou entrada no
`agents.json`) vira Erro sem tocar em nada e sem retirar a chave.

## Segredos

- A chave do agente vai da resposta HTTP direto para o arquivo 0600. Nunca vai para log, saída, argumento de
  processo ou variável de ambiente; os processos filhos (`--validate`, `config-snapshot`, `runner.sh stop`) não a
  recebem.
- A credencial do provisionador (`PLANOU_PROVISIONER_KEY=pl_pv_...`) fica em
  `~/.config/agent-provisioner/secrets/planou.env`. Ele recusa o arquivo se não estiver 0600 e a guarda só na memória.
- O `base_url` precisa ser `https` (um computador conectado pelo `pair`, por exemplo `https://app.planou.com/v1`) ou
  `http` só em `127.0.0.1`, `localhost` ou `::1`: fora da máquina, a credencial nunca vai sem criptografia. O proxy
  HTTP do ambiente é ignorado (o Planou recusa a credencial do `connect-provisioner.sh` quando chega por proxy).
- Os logs passam por um filtro que mascara qualquer `pl_xx_...`.

## Instalar e ligar

O jeito curto é o instalador de um comando (PLN0192), que faz os passos abaixo sozinho e pede o código no fim, oculto:
`curl -fsSL https://raw.githubusercontent.com/davibauer/planou-agent/main/install.sh | sh` no Linux, no WSL e no
macOS (launchd, em `~/Library/LaunchAgents/app.planou.agent-provisioner.plist`) e
`irm https://raw.githubusercontent.com/davibauer/planou-agent/main/install.ps1 | iex` no Windows (tarefa agendada
que roda o provisionador no WSL, `provisioner/wsl-provisioner.sh`). Detalhes no
[README do plugin](../README.md#instalar-com-um-comando). O passo a passo à mão:

Pré-requisitos: o Planou com a PLN0110 no ar (versão com **Novo funcionário**; para os adotados, a PLN0188) e o plugin
agent instalado.

1. Credencial: conecte este computador (abaixo, em **Conectar este computador**) com o código da tela
   Time › Computadores:
   ```bash
   python3 $S/scripts/provisioner.py pair --base-url https://app.planou.com    # pergunta o código, oculto
   ```
   Na máquina em que o Planou roda, também vale o comando local do repositório do Planou (grava o arquivo 0600 sem
   mostrar; essa credencial só funciona nessa máquina, com `base_url` `http://127.0.0.1:5068/v1`):
   ```bash
   ./scripts/connect-provisioner.sh <seu e-mail> ~/.config/agent-provisioner/secrets/planou.env
   ```
2. Unit do systemd (`S` é a pasta da skill agent; grava `~/.config/systemd/user/agent-provisioner.service`, que roda
   `~/.claude/skills/agent/scripts/provisioner.py`, e `~/.config/agent-provisioner/config.json`, sem ligar nada):
   ```bash
   bash $S/provisioner/install-provisioner.sh
   ```
3. Conferir a credencial e a conversa com o Planou, e ver os pedidos:
   ```bash
   python3 $S/scripts/provisioner.py check
   python3 $S/scripts/provisioner.py status
   ```
4. Ligar (o WSL precisa do systemd ligado em `/etc/wsl.conf`):
   ```bash
   systemctl --user daemon-reload && systemctl --user enable --now agent-provisioner.service
   journalctl --user -u agent-provisioner -f
   ```
   O `install-provisioner.sh --enable` faz os passos 2 e 4 juntos; `--uninstall` desliga e tira a unit.

## Conectar este computador

Em **Time › Computadores**, o botão **Conectar este computador** mostra um código de uso único (`ABCD-EFGH`,
vale 10 minutos). No computador:

```bash
python3 $S/scripts/provisioner.py pair [--base-url URL]
```

- Sem o código no comando (PLN0192), ele pergunta com a digitação oculta; sem terminal, lê a primeira linha da entrada
  (`printf '%s\n' "$codigo" | provisioner.py pair`, como o instalador faz). Assim o código nunca aparece na lista de
  processos nem no histórico do shell. O `pair <código>` de antes continua valendo.

- Manda o código, o nome do computador (hostname, até 80 caracteres) e o sistema (o `PRETTY_NAME` do
  `/etc/os-release`, ou sistema e versão, até 40) para `POST /v1/provisioner/pair`. A chamada é pública: o código é a
  única prova, e não vai credencial nenhuma.
- A credencial volta uma vez só. Ela vai direto para `~/.config/agent-provisioner/secrets/planou.env`
  (`PLANOU_PROVISIONER_KEY=...`, arquivo 0600, pasta 0700), por cima da anterior, e as outras linhas do arquivo ficam.
  Nunca aparece na saída: ela mostra só o nome do computador e o prefixo da credencial, como a tela.
- Grava o `base_url` no `config.json` (as outras chaves ficam). `--base-url` aceita com ou sem o `/v1`
  (`https://app.planou.com` vira `https://app.planou.com/v1`). Sem ele, vale o `base_url` que já está no
  `config.json` e, sem nenhum, `https://app.planou.com/v1`.
- Antes de chamar o Planou, confere se consegue gravar na pasta e se o `config.json` é legível: a troca gasta o
  código, então nada que dependa do disco fica para depois.
- Código errado, expirado ou já usado: `codigo invalido, expirado ou ja usado`, e é gerar outro na tela. Muitas
  tentativas do mesmo endereço (429): esperar um minuto. Nos dois casos os arquivos ficam como estavam.
- Se o serviço já roda, reinicie para ele ler a credencial nova: `systemctl --user restart agent-provisioner`.

Cada computador tem a sua credencial, com o seu limite de chamadas e o seu último contato na tela, e **Revogar** a
corta na hora. Pela internet (`https://app.planou.com/v1`), a credencial pareada funciona a partir da versão do
Planou com a PLN0191; antes dela, o Planou só aceita qualquer credencial na própria máquina (`base_url` local).

## Atualização sozinho

O serviço roda o `provisioner.py` da cópia do plugin em uso (`~/.claude/skills/agent`, a mesma do runner), nunca uma
cópia instalada à parte, e segue o canário do time ([rollout](../../../docs/rollout.md)) como qualquer agente que não
é o canário:

- **Ao subir**, ele escolhe a versão pelo `~/.config/team/rollout.json` (só lê o arquivo; quem escreve é o canário):
  sem canário para o plugin agent, a versão em disco; com canário, a versão em disco só quando ela está liberada,
  senão a última liberada, rodada de uma cópia em `~/.cache/team/plugins/agent@<versão>/` (a mesma dos runners).
  Versão recusada nunca entra; sem nenhuma liberada, ele espera.
- **Versão liberada anterior ao provisionador** (PLN0186: a 0.31.0 liberada não tem `scripts/provisioner.py`): ele
  roda a versão mais nova que tem o script, desde que liberada ou em canário (nunca uma recusada nem uma que o canário
  ainda não viu), e fica nela até a nova ser liberada. Sem nenhuma, escreve no journal por que espera, confere a cada
  30 s por até 5 min e sai com o código 75: o systemd sobe de novo, sem loop rápido.
- **Entre uma volta e a próxima** (nunca no meio de um pedido), ele confere a versão de novo. Mudou (um `git pull` na
  cópia em uso sem canário, ou a versão nova liberada pelo canário), ele sai com o código 75 e o systemd
  (`Restart=always`) sobe de novo, já na versão escolhida.
- **A unit não muda a cada versão**: ela sempre roda o caminho da cópia em uso. Se uma versão nova do plugin trouxer
  outra unit, o provisionador regrava `~/.config/systemd/user/agent-provisioner.service` ao subir e pede
  `systemctl --user daemon-reload` (vale na próxima partida). Só mexe na unit que o instalador pôs (a primeira linha
  dela é a marca).
- **Benchmark semanal (PLN1179)**: junto com a própria unit, o provisionador grava `agent-bench.service` e
  `agent-bench.timer` quando faltam e liga o timer uma vez (quem desligar depois fica desligado: com os arquivos no
  lugar ele não liga de novo); uma versão nova dessas units que ele mesmo gravou é regravada pelo modelo. O timer não
  gasta nada num computador onde o bench nunca foi calibrado (`plugins/agent/bench/README.md`, seção "Gatilhos e
  alerta"). O `install-provisioner.sh --uninstall` tira as duas quando são dele (as alheias ficam).
- **A cópia escolhida fica**: o `ExecStart` padrão passa pelo link `~/.claude/skills/agent`, que o `install.sh` (e o
  `join.sh`, que roda o `install.sh`) não troca quando aponta para um clone com trabalho local. Enquanto essa cópia é
  mais antiga que a instalada ou não tem o `provisioner.py` (PLN0336), o `install.sh` grava o `ExecStart` (e o plist
  do launchd) pela cópia instalada, com `PROVISIONER_SCRIPT` no `install-provisioner.sh`, e diz como voltar; na
  próxima instalação com a skill em dia, a unit volta ao modelo (esse `ExecStart` da própria cópia nunca conta como
  escolha). Quem mudou o `ExecStart` para outra
  cópia do plugin que existe (um clone de desenvolvimento, por exemplo) mantém essa linha: o `install-provisioner.sh` e
  o provisionador regravam o resto da unit pelo modelo e deixam o `ExecStart`. Se aquela cópia não existe mais, volta o
  `ExecStart` do modelo.

## Atualização sem git (PLN0297)

Na cópia que o instalador baixou como arquivo (`.planou-install` na raiz, sem `.git`), o provisionador mantém o plugin
na versão publicada, sem git e sem a API do GitHub: a cada `update_every_s` (30 min), e também no `once` da janela do
funcionário, ele lê a versão de `releases/latest` do davibauer/planou-agent (pelo redirecionamento para a tag) e, se
for maior que a em disco, baixa o `planou-agent-vX.Y.Z.tar.gz` e o `.sha256` da mesma Release, confere, extrai ao lado
(só arquivos e pastas comuns, nada fora da pasta) e troca a pasta inteira, como o `install.sh`. Depois, o serviço
reinicia na versão nova (75) e as janelas abrem a sessão seguinte nela quando a atual estiver parada. Falha (rede,
conferência) fica no log e tenta de novo na volta seguinte; a cópia não muda.

**Clone git na pasta do instalador (PLN0352).** Computadores instalados antes do instalador por arquivo têm em
`~/.local/share/planou/claude-plugins` um clone git do davibauer/planou-agent, e ficavam parados na versão do dia da
instalação. Com o mesmo `auto_update`, o mesmo `update_every_s` e a mesma leitura de `releases/latest`, o
provisionador também avança esse clone: `git fetch --tags origin` e `git merge --ff-only <tag da Release>`. Só vai até
a tag publicada (nunca a ponta da `main`) e nunca reescreve nada. Ele só mexe no clone quando tudo vale:

- é a pasta do instalador (`PLANOU_INSTALL_DIR`, padrão `~/.local/share/planou/claude-plugins`) e é um repositório
  próprio (o git não sobe para uma pasta acima);
- o remote `origin` é o davibauer/planou-agent (https ou ssh);
- a branch atual é a `main`;
- não há mudança em arquivo rastreado nem commit que o `origin` não tenha (arquivo não rastreado, como `__pycache__`
  ou a pasta de uma instância, não conta);
- nenhum arquivo não rastreado está no lugar de um que a `main` do `origin` (a última buscada) traz: o `git merge`
  recusaria sobrescrevê-lo (PLN0353).

**O Planou sabe se a cópia atualiza sozinha (PLN0353).** A regra acima mora em `watch_core/self_update.py`, e o
provisionador decide por ela. O runner manda no heartbeat a resposta da mesma função, em `plugin_self_update`: `auto`, ou
o motivo (`no_provisioner`, sem a credencial do provisionador neste computador; `disabled`, `auto_update` desligado;
`development`, cópia fora da pasta do instalador; `no_git`, `not_own_repo`, `other_remote`, `other_branch`,
`local_changes`, `local_commits` ou `untracked_conflict`). Só leitura local, com `GIT_OPTIONAL_LOCKS=0` (nunca segura o
`index.lock` enquanto o provisionador avança o clone), fora do poll leve e no máximo a cada 10 min; numa cópia fixada
pelo canário, ou quando o git não responde, o campo não vai. Com `auto`, a ficha do funcionário diz "Atualiza sozinho em
até 30 min" e não mostra comando; com motivo, mostra o motivo e o comando.

Qualquer outro clone (um de desenvolvimento, como `~/src/claude-plugins`, outra branch, outro remote, trabalho local)
fica como está, com uma linha no log dizendo o motivo, uma vez por motivo (o motivo fica em `data/update.json`). Os
testes e o `git status` são locais: o clone não elegível nem lê a Release. Depois do avanço, é igual ao arquivo: o
serviço reinicia na versão nova (75), o canário testa e libera, os outros seguem a liberada. Outra cópia git segue com
`git pull` ou com o gancho `tag_pull`. O `.sha256` vem da mesma Release: confere que o arquivo
chegou inteiro e certo, não quem o publicou.

**Atualização parada vira alerta no Planou (PLN0452).** De 20/10 a 02/11/2026 o clone do instalador ficou 13 dias sem
avançar por uma mudança local num arquivo rastreado, e ninguém viu: o motivo só estava no log do provisionador e no
heartbeat. Agora, quando a cópia do instalador não avança (um dos motivos acima, ou o avanço recusado: tag fora do
`origin`, fast-forward impossível, `.sha256` que não confere) há mais de 24 h e existe versão nova publicada, o
provisionador manda **um** alerta ao Planou (severidade média) com o motivo, os arquivos (até 5, caminho dentro do
repositório), a pasta da cópia (com `~`), a versão em uso e a disponível, e como destravar. Enquanto durar, repete no
máximo uma vez a cada 24 h. Quando volta a andar (atualizou, ou não há mais versão parada), manda um alerta baixo
"atualização voltou", só se o médio tinha saído. Sem versão nova, nada. Durante as primeiras 24 h o clone parado
continua sem ler a Release; depois disso ela é lida a cada `update_every_s` para saber se há versão parada.

O provisionador não tem rota de alerta com a credencial dele: o alerta sai pelo `watch_core.planou.raise_alert`, com
a chave de um agente deste computador: a instância `planou` se existir e estiver ligada; senão, primeiro as que o
provisionador criou, depois as outras, nunca uma `work-watch-*` nem uma com `planou.confidentiality` = `"minimum"` (o
alerta sairia com a identidade de um agente de empresa). Uma chave recusada (401/403) passa para a próxima elegível.
Sem nenhuma, ou com o Planou fora do ar, tenta de novo na volta seguinte. O envio nunca derruba a atualização nem o
provisionador (qualquer erro vira uma linha no log, sem o conteúdo), e o registro da atualização (`updated` e o log)
é gravado antes do alerta "voltou". O motivo vai com a home trocada por `~`, também quando é a saída do git. O estado fica em
`data/update.json` (`stuck`: desde quando, motivo, arquivos, versões e quando alertou). Nada de dado de cliente vai no
alerta: só caminhos do repositório do plugin, versões e o nome do computador.

## Configuração

`~/.config/agent-provisioner/config.json` (todas as chaves são opcionais):

| Chave | Padrão | O que é |
|---|---|---|
| `base_url` | `http://127.0.0.1:5068/v1` | o `/v1` do Planou: `https://app.planou.com/v1` num computador conectado pelo `pair` (que grava esta chave), o local na máquina do Planou; em desenvolvimento, a porta da API |
| `interval_s` | 30 | segundos entre uma volta e a próxima (o Planou aceita 60 chamadas por minuto) |
| `retry_s` | 600 | espera antes de tentar de novo um pedido em Erro sem chave nova |
| `session_timeout_s` | 120 | espera pelo runner depois do `terminal_open`; passou dela, o motivo vai para o cartão |
| `session_fallback` | `off` | `tmux`: sem janela nem VS Code, sobe a sessão num tmux destacado (o caminho da PLN0296) |
| `session_fallback_s` | 60 | espera por um terminal antes de subir a sessão pelo tmux |
| `stale_wake_s` | 3600 | runner sem relançamento depois de uma acordada por este tempo, no horário de trabalho do agente: alerta "sessão de <nome> parada" (PLN1367); depois de religado, o mesmo tempo contado do religamento |
| `stale_busy_s` | 600 | sessão ainda aberta que escreveu no transcript dentro deste tempo está num turno longo: sem alerta ainda |
| `auto_update` | `true` | atualização sozinha da cópia do instalador (acima: o arquivo da Release, ou o clone git limpo na `main` por fast-forward até a tag); `false` desliga |
| `update_every_s` | 1800 | intervalo entre duas leituras da versão publicada |
| `releases_url` | `https://github.com/davibauer/planou-agent/releases` | de onde vem a versão publicada |
| `template` | `config-example/dev` do plugin | pasta com `config.json` e `instructions.md` do modelo |
| `agents_file` | `~/.config/team/agents.json` | a lista do time (precisa ser a do `team_agents.py`) |
| `snapshot_cmd` | `config-snapshot` | rodado depois de criar; vazio desliga |
| `runner` | o `runner.sh` ao lado | usado só para parar o runner (pausar e remover) |

Comandos: `provisioner.py run` (o serviço), `once` (uma volta), `status`, `check` e `pair [<código>]`. Estado das tentativas em
`data/state.json` (sem chave nenhuma) e trava em `provisioner.lock`: um provisionador por vez.

## Limites de hoje

- Computador revogado que continua ligado recebe 401 em toda chamada e nunca vê uma lista válida: as instâncias dele
  ficam como estão (o runner delas também recebe 401, com a chave revogada) até ele ser conectado de novo pelo `pair`;
  aí a primeira volta arquiva as que foram para outro computador. Parar à mão: `runner.sh <nome> stop`.

- O `config.json` nasce do modelo dev: repositório, testes e conta do GitHub ficam para a pessoa revisar antes de
  ligar (a seção "Criado pelo provisionador" do `instructions.md` lembra isso).
- Só o primeiro projeto vai para `planou.project`; os outros ficam listados no `instructions.md`.
- O pedido da tela Time não traz pasta de trabalho: ela vem do `"workspace"` do modelo (`template` no `config.json`
  do provisionador) ou do padrão `~/WorkWatch/{instance}` de toda instância (PLN0982; antes só das `work-watch-<x>`).
  Um modelo com `"workspace": null` mantém tudo na pasta da instância. Instância que já existia não ganha
  os links sozinha (mudar a pasta à mão, como antes); a memória fica presa à pasta da sessão: trocar o `cwd` depois
  deixa o link antigo para trás.
- A autonomia do Planou (`autonomous`, `semi_autonomous`, `manual`) vira o bloco `autonomy` por um mapeamento fixo e
  conservador (semiautônomo: pode branch, testes filtrados e push; pergunta antes de abrir PR).
