#!/usr/bin/env python3
"""The worker brief of a dev instance, from the config: `agent.py <instance> --brief [repo]`.

A dev instance is a repository + its rules file + its release rules. What changes from one project to another lives in
the `repos` entry (schema.py) and in `behavior_config.batch-release`, never in the behaviors: the session prints this
brief and pastes it into the worker request (delegate-to-worker), with the literal request and the task on top.

`repo` picks the entry by `name`, by the last folder of `path` or by `path`; without it, the first entry. The done
criterion comes from `done`; without it, a default by `release` (a repo without `release` that is the
`batch-release.repo` counts as "batch"; any other one says nothing about release). The instance's instructions.md still wins over it
(delegate-to-worker says so), which keeps an instance that wrote its criterion there working unchanged.

`--role <behavior>` (default `delegate-to-worker` when it is enabled) is the worker's role (PLN0119): PODE keeps only the
"can" phrases whose actions the role declares (permissions.py), the others go to "NAO E DESTE PAPEL", FERRAMENTAS lists
the config tools the role uses, and the full suite and the deploy lines only show for a role that declares them
(`batch-release`, the integrator). A role without a declaration keeps the whole autonomy, as before.

PLN0259: release "ci" is a PR the CI merges and publishes (label automerge): the worker opens it and comes back without
waiting; `fragments` of the repo says where its changelog text goes.

PLN0260: MAPA points at the repo's short map (`map`, relative to path; without it, `docs/MAP.md` when the repo has
one), ARQUIVOS PROVAVEIS and MODELO are filled by the session (`--files`, `--model sonnet|default`; without them, a
placeholder the session replaces) and ECONOMIA tells the worker to batch commands and never read a large file whole.

PLN0281: `--role code-review` or `--role qa` is the brief of an independent review or QA worker (one instance that does
the whole cycle): a read-only worktree, no RELEASE line, the verdict as the done criterion and an INDEPENDENCIA line
(a new worker, not the one that delivered; the session sends `fila done` or `fila ajuste`, never the worker).
PLN0345: without `repos` in the config, the discovered repositories count (repo_discovery.py, data/discovered.json of
the instance; the person's `repos` always win), and `repo` may be a pr_url or a repository URL: when no repository
has it yet, it is cloned in ~/src/<name> and read first. A discovered repository gets a DESCOBERTO line, and the QA
role an AMBIENTE DE QA line with each environment command and where it came from.
PLN1027: PESADO tells the worker to run builds, test suites and renders through heavy.py (absolute path: the worker
works in another repository) and never two .NET builds or tests at once.
PLN1186: the memory ceiling goes in the commands themselves, not in the model's memory. TESTES FILTRADOS comes ready
with heavy.py --cap-only (3G, no swap, no lock, no wait) when the config's text is one command, or a .NET one through
the heavy lock with --mem 3G; a compound or written-out text gets the wrapper to use for each command. SUITE COMPLETA
goes through heavy.py (outside the flock -o, never inside it). A command that brings up an environment or a server
that stays alive (e2e-env.sh, e2e.sh, up, serve, dev, start, watch, dotnet run, vite) is never wrapped: the brief names
it and says it runs as it is. A leading FOO=1 becomes `env FOO=1 ...`; a newline counts as a compound text.
PLN1176: behavior_config.code-review.other_model true (default false) makes the code-review worker run on a model other
than the dev's: without `--model`, its MODELO is sonnet (the dev's default is the agent's model). Off by default: the
benchmark's review tasks did not separate the models (inconclusive, bench/README.md; new measurement in PLN1193); with
it off the MODELO is left to the session. An explicit `--model` always wins, and the CANAL line gets the same model.
PLN0054: `--role prototype` is the brief of a worker whose output never enters the repository (SCRATCH_ROLES): no
worktree (the scratchpad), no release, the PNGs as the done criterion.
PLN1032: the CANAL line on top (cli only, brief() stays pure): Agent(worker) or claude-api, decided by
watch_core.api_channel from the weekly quota and the API credit, with the ready command when it is claude-api.
PLN1182: the dev worker (not review, QA or prototype) writes the list of what changed, one "<path><TAB><sentence>" line
per file, in the repository's common git dir (outside the versioned tree, and it outlives the worktree; `.git` is a
file in a worktree), and returns its path; the session delivers it with `fila in_review|handoff --changes <file> --repo
<repository> --head <branch>`, and the plugin reads each patch from the local diff (watch_core/delivery_changes.py).
"""
import os, re, shlex, subprocess

import permissions, schema
from watch_core import column_roles

DEV = 'delegate-to-worker'               # the dev worker's behavior (old name: dev-worker)
RELEASE_ACTIONS = {'release', 'deploy'}  # what only goes alone in an autonomous project (project_autonomy.RELEASE_CAN, PLN0566)
RETURN = 'RESULTADO, O QUE MUDOU, LINKS, VALIDACAO, CONFERI (uma linha: "Conferi: ... Não conferi: ..."), PENDENTE DO USUARIO, RASCUNHOS, ESTADO SUGERIDO'
# the independent review and QA workers (PLN0281): their worktree, their done criterion and the independence rule
REVIEW_ROLES = {
    'code-review': {
        'worktree': '{wt}/review-<pid>, destacada da branch da entrega (git worktree add --detach), so para ler e rodar um '
                    'teste filtrado; remover no fim; nunca direto em {path}',
        'done': 'o parecer do code-review (Revisao de <PID> (<sha7>): aprovada | ajuste pedido, com os criterios do '
                'BEHAVIOR), comentado na PR quando pr_comment; sem commit, sem push, sem merge',
        'what': 'revisao'},
    'acceptance-testing': {
        'worktree': 'a do qa_env.py (<worktrees>/qa-<pid>, destacada da branch), que ele cria e remove; nunca direto em {path}',
        'done': 'o parecer do qa (qa-<pid>.md: casos, axe, larguras) com as capturas e o video do roteiro '
                '(roteiro-<largura>.webm, ou o motivo de nao ter), os caminhos na volta, comentado na PR quando pr_comment; '
                'ambiente derrubado (qa_env.py down); sem commit, sem push',
        'what': 'QA'},
}
# workers whose output never enters the repository (PLN0054): the prototype is PNGs in the scratchpad, read-only repo
SCRATCH_ROLES = {
    'prototype': {
        'worktree': 'nenhuma: o HTML e os PNGs ficam numa subpasta do scratchpad (<scratchpad>/<PID>-prototipo/); {path} '
                    'so para ler (regras, referencia, tokens, node_modules do node_dir)',
        'done': 'os PNGs do prototipo (prototype_shot.cjs, um por largura e tema) conferidos um a um, com os caminhos e o '
                'que cada um mostra na volta; sem codigo, sem commit, sem push, sem PR',
        'release': 'nenhum: o prototipo nao entra no repositorio; o dev so comeca depois da aprovacao do usuario'},
}
INDEPENDENT = ('{what} independente: este worker e NOVO, nao e o que entregou nem continuacao dele, e nao recebe o '
               'transcript nem o resumo de quem desenvolveu (so o pedido, a PR ou a branch e o criterio); o parecer diz '
               '"{what} independente (worker novo)"; quem manda fila done ou fila ajuste e a sessao, nunca o worker')
MODELS = ('sonnet', 'default')
MAP_DEFAULT = 'docs/MAP.md'
FILES_TODO = '(a sessao preenche: arquivos e funcoes que a mudanca toca, do mapa ou de uma busca)'
MODEL_TODO = '(a sessao escolhe sonnet ou default pela regra do delegate-to-worker; na duvida, default)'
REVIEW_MODEL = 'sonnet'          # PLN1176: the reviewer on a model other than the dev's default
REVIEW_MODEL_NOTE = (' (revisor noutro modelo que o dev, PLN1176; se o dev rodou em sonnet, a sessao passa --model default; '
                     'opcao behavior_config.code-review.other_model)')
ECONOMY = ('comece pelos ARQUIVOS PROVAVEIS e pelo mapa, sem busca exploratoria de uma linha por vez; junte leituras e '
           'comandos independentes na mesma rodada; arquivo grande nunca inteiro (grep -n e sed -n do trecho); saida '
           'de teste e build resumida (| tail -n 20)')
# PLN1027: heavy jobs of every worker go through one wrapper (heavy.py beside this file): wait for memory, one at a time
HEAVY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'heavy.py')
HEAVY_TEXT = ('build, suite de teste e render so por `python3 {heavy} -- <comando>` (espera memoria, um job pesado por vez '
              'entre os agentes, teto de memoria; dotnet build-server shutdown sozinho no fim de um comando dotnet); '
              'o heavy.py sempre por fora de qualquer outra trava (heavy.py -- flock -o ... <comando>); pode esperar ate '
              '30 min: rode com run_in_background ou timeout 600000; saida 75 = esperou demais, tente depois; nunca '
              'dois builds ou testes .NET em paralelo')
CHANGES_FILE = '$(git -C <worktree> rev-parse --path-format=absolute --git-common-dir)/planou-changes/<branch com / trocada por ->.tsv'
CHANGES_TEXT = ('antes de voltar, crie a pasta (mkdir -p "$(git -C <worktree> rev-parse --path-format=absolute '
                '--git-common-dir)/planou-changes") e escreva ' + CHANGES_FILE + ' (fora da arvore versionada; fica mesmo '
                'sem a worktree), '
                'uma linha por arquivo da entrega: <caminho a partir da raiz><TAB><frase de uma linha em pt-BR, para '
                'quem usa, ate 120 caracteres>; so conta o que esta commitado (diff origin/{base}...<branch>); devolva o '
                'caminho absoluto em O QUE MUDOU (a sessao manda com `fila in_review|handoff --changes <arquivo> --repo '
                '{path} --head <branch>{opt}`)')
CAP_MEM = '3G'           # PLN1186: the build/test ceiling of the memory rule, for filtered tests
COMPOUND_RE = re.compile(r';|&&|\|\||[()\n]|:\s')   # more than one command, a subshell or prose: no ready prefix
SEGMENT_RE = re.compile(r';|&&|\|\||\n')
ENV_RE = re.compile(r'^\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+')   # FOO=1 BAR=2 cmd: heavy.py runs `env FOO=1 ... cmd`
# a command that brings up an environment or a server that stays alive (PLN1186 review): never under the ceiling, or
# the API, the Vite and the browser share it with the test, stay in it after the command, and their 137 is not the test's
SERVER_SCRIPT_RE = re.compile(r'^e2e(-env)?(\.sh)?$')
SERVER_WORDS = {'up', 'serve', 'dev', 'start', 'watch', 'preview'}
SERVER_NOTE = ('sobe ambiente ou servidor que fica vivo (API, Vite, banco): roda como esta, sem o heavy.py, porque o '
               'teto prenderia o servidor depois do comando e um 137 dele nao seria do teste')


def starts_server(cmd):
    """Whether one command (a segment of the TESTES FILTRADOS text) brings up an environment or a long-lived server."""
    try: toks = shlex.split(cmd.replace('(', ' ').replace(')', ' '))
    except ValueError: toks = cmd.replace('(', ' ').replace(')', ' ').split()
    toks = [t for t in toks if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', t)]
    names = [os.path.basename(t) for t in toks]
    for i, n in enumerate(names):
        nxt = names[i + 1] if i + 1 < len(names) else ''
        if SERVER_SCRIPT_RE.match(n) or toks[i] in SERVER_WORDS: return True   # a word, never a path ending in dev
        if n == 'dotnet' and nxt in ('run', 'watch'): return True
        if n == 'vite' and (nxt in ('', 'dev', 'serve', 'preview') or nxt.startswith('-')): return True
    return False


def _shown(seg):
    """The command of a segment, without the prose before a colon, a trailing comment in parentheses or a loose paren."""
    seg = re.sub(r'^\s*[^\W\d][\w ]*:\s+', '', seg)
    seg = re.sub(r'\s+\([^()]*\)\s*$', '', seg)
    return seg.strip(' ()\t')


def filtered_line(text):
    """The TESTES FILTRADOS text with the memory ceiling in the command (PLN1186); a command that brings up an
    environment or a server stays as it is (starts_server), and says why."""
    if not text:
        return (f'os do arquivo de regras, cada comando por `python3 {HEAVY} --cap-only -- <comando>`, menos o que '
                f'{SERVER_NOTE} (e2e-env.sh, up, serve, dev)') + CAP_NOTE
    import heavy
    if not COMPOUND_RE.search(text):
        if starts_server(text): return f'{text} ({SERVER_NOTE})'
        cmd = 'env ' + text.lstrip() if ENV_RE.match(text) else text
        return (f'python3 {HEAVY} --mem {CAP_MEM} --swap 0 -- {cmd}' if heavy.is_dotnet([text])
                else f'python3 {HEAVY} --cap-only -- {cmd}') + CAP_NOTE
    servers = [_shown(s) for s in SEGMENT_RE.split(text) if starts_server(s)]
    out = (f'{text}; cada comando com teto de memoria: `python3 {HEAVY} --cap-only -- <comando>` (.NET: '
           f'`python3 {HEAVY} --mem {CAP_MEM} --swap 0 -- <comando>`, um por vez; atribuicao no comeco, FOO=1 cmd: '
           f'`-- env FOO=1 cmd`)')
    if servers: out += '; menos ' + ', '.join(f'`{s}`' for s in servers) + f', que {SERVER_NOTE}'
    return out + CAP_NOTE


CAP_NOTE = (f' (teto de {CAP_MEM} sem swap: morto pelo teto = saida 137 ou MemoryError, o teste estourou; nunca tire o '
            'teto de um comando que o leva nem suba o teto para um laco sem fim)')
RELEASE_TEXT = {
    'batch': 'em lote: o worker de desenvolvimento termina numa branch pronta; suite completa, versao, tag e deploy sao '
             'so do integrador (comportamento batch-release)',
    'pr': 'por PR: merge (squash) so com a CI verde e se a autonomia deixar',
    'ci': 'pela CI: o worker abre a PR com o rotulo automerge e volta na hora, sem esperar a CI; quando a CI fica verde '
          'ela faz o merge (squash), a versao (feat = minor, o resto = patch), o CHANGELOG, a tag e a publicacao. A PR '
          'nao mexe em versao nem em secao de versao do CHANGELOG',
    'none': 'a pessoa faz o merge: o worker deixa a PR pronta',
}


def pick(cfg, key=None):
    """The repos entry for `key` (name, folder name or path); the first one without key. None when there is none."""
    repos = [e for e in cfg.get('repos') or [] if isinstance(e, dict) and isinstance(e.get('path'), str)]
    if not key: return repos[0] if repos else None
    for e in repos:
        if key in (schema.repo_name(e), e['path'], os.path.basename(os.path.normpath(e['path'])), e.get('slug')): return e
    return None


def release_mode(repo, release_opts):
    """The repo's "release"; without it, "batch" when it is the repo batch-release publishes, else None (not said in
    the config: the instance's instructions.md says it)."""
    if repo.get('release'): return repo['release']
    if schema._same_path(release_opts.get('repo'), repo.get('path')): return 'batch'
    return None


def default_done(repo, release_opts):
    base = repo.get('base') or 'main'
    mode = release_mode(repo, release_opts)
    if mode == 'batch':
        frag = release_opts.get('fragments')
        extra = f', texto de changelog em {frag}/<branch>.md' if frag else ''
        return (f'branch propria com rebase na {base} e push, testes filtrados verdes{extra}; '
                f'voltar com "PRONTA PARA RELEASE: <branch>"')
    if mode == 'pr':
        return f'PR aberta contra a {base} com a CI verde e os testes filtrados verdes; merge (squash) so se a autonomia deixar'
    if mode == 'ci':
        frag = repo.get('fragments')
        extra = f', texto de changelog em {frag}' if frag else ''
        return (f'PR aberta contra a {base} com o rotulo automerge (gh pr create --label automerge), titulo em '
                f'Conventional Commits (feat/fix/chore/docs: define a versao) e os testes filtrados verdes{extra}; '
                f'voltar logo depois de abrir a PR, sem esperar a CI e sem merge, tag ou publish (a CI faz)')
    if mode is None: return 'o do instructions.md da instancia; sem ele, PR em rascunho com os testes filtrados verdes'
    return 'PR em rascunho com os testes filtrados verdes'


def map_of(repo):
    """The repo's short map as a path to print: `map` (relative to path), else docs/MAP.md when the repo has one."""
    m = repo.get('map')
    if not m:
        if not os.path.isfile(os.path.join(os.path.expanduser(repo['path']), MAP_DEFAULT)): return None
        m = MAP_DEFAULT
    return m if os.path.isabs(m) or m.startswith('~') else os.path.join(repo['path'], m)


def review_model(cfg, perms, model):
    """The model of the brief: `model` when the session chose one; for the code-review role without it, REVIEW_MODEL
    only when behavior_config.code-review.other_model is true (PLN1176, default false); otherwise None (the session
    fills it)."""
    if model is not None or (perms or {}).get('role') != 'code-review': return model
    bc = cfg.get('behavior_config') if isinstance(cfg.get('behavior_config'), dict) else {}
    cr = bc.get('code-review') if isinstance(bc.get('code-review'), dict) else {}
    return REVIEW_MODEL if cr.get('other_model') is True else None


def brief(cfg, key=None, perms=None, model=None, files=None):
    """The brief as a list of lines, or None when the repo is not in the config. `perms` is the role's declaration
    ({'tools', 'actions'}, permissions.role); None keeps everything. `model` (sonnet|default) and `files` fill MODELO
    and ARQUIVOS PROVAVEIS; without them the lines carry what the session must fill."""
    repo = pick(cfg, key)
    if repo is None: return None
    bc = cfg.get('behavior_config') if isinstance(cfg.get('behavior_config'), dict) else {}
    rel = bc.get('batch-release') if isinstance(bc.get('batch-release'), dict) else {}
    path, base, mode = repo['path'], repo.get('base') or 'main', release_mode(repo, rel)
    wt = repo.get('worktrees') or os.path.join(os.path.dirname(os.path.normpath(path)) or '.', 'wt')
    review = REVIEW_ROLES.get((perms or {}).get('role'))
    scratch = SCRATCH_ROLES.get((perms or {}).get('role'))
    own = review or scratch
    out = [f'REPOSITORIO: {schema.repo_name(repo)} ({path})',
           'WORKTREE: ' + (own['worktree'].format(wt=wt, path=path) if own
                           else f'{wt}/<nome-curto>, branch propria a partir de origin/{base}; nunca direto em {path}')]
    gh = [t for t in cfg.get('tools') or [] if isinstance(t, dict) and t.get('kind') == 'cli' and t.get('name') == 'gh']
    if repo.get('gh_account'):
        env = ' '.join(f'{k}={v}' for k, v in sorted(((gh[0].get('env') or {}) if gh else {}).items()))
        out.append(f'CONTA GITHUB: {repo["gh_account"]}' + (f' (gh com {env})' if env else ''))
    rules = []
    if repo.get('rules'): rules.append(repo['rules'] if os.path.isabs(repo['rules']) or repo['rules'].startswith('~')
                                       else os.path.join(path, repo['rules']))
    rules += repo.get('shared_rules') or []
    if repo.get('discovered'):
        out.append(f'DESCOBERTO: {repo.get("slug")} clonado em {path} ({repo.get("discovered_at")}), sem "repos" no '
                   'config; regras e ambiente lidos do repositorio (data/discovered.json da instancia)')
    out.append('REGRAS: ' + ('; '.join(rules) if rules else '(nenhum arquivo no config: README e CONTRIBUTING do repositorio)'))
    mp = map_of(repo)
    if mp: out.append(f'MAPA: {mp} (o que fica em cada pasta; leia antes de buscar)')
    out.append('ARQUIVOS PROVAVEIS: ' + (files or FILES_TODO))
    chosen = review_model(cfg, perms, model)
    out.append('MODELO: ' + ((chosen + (REVIEW_MODEL_NOTE if model is None else '')) if chosen else MODEL_TODO))
    out.append('ECONOMIA: ' + ECONOMY)
    out.append('PESADO: ' + HEAVY_TEXT.format(heavy=HEAVY))
    if schema.is_public(cfg, repo):
        out.append('PUBLICO: sim; nenhum nome de cliente ou de pessoa, id real ou captura com dado real (o code-review reprova)')
    tests = repo.get('tests') or {}
    out.append('TESTES FILTRADOS (so o que a mudanca afeta): ' + filtered_line(tests.get('filtered')))
    if (perms or {}).get('role') == schema.QA:
        import repo_discovery
        o, src = repo_discovery.qa_options(cfg, repo)
        env = [f'{k}={o[k]} ({src.get(k)})' for k in repo_discovery.ENV_KEYS + ('node_dir',) if o.get(k)]
        out.append('AMBIENTE DE QA: ' + ('; '.join(env) if env else 'nada no config nem descoberto (qa_env.py sai 4 com a '
                                                                   'pergunta para a pessoa)'))
    if review: out.append('INDEPENDENCIA: ' + INDEPENDENT.format(what=review['what']))
    elif scratch: out.append('RELEASE: ' + scratch['release'])
    elif mode in RELEASE_TEXT: out.append(f'RELEASE: {mode}, {RELEASE_TEXT[mode]}')
    else: out.append('RELEASE: (nao definido no config: ver o instructions.md da instancia)')
    allowed = (lambda a: a in perms['actions']) if perms else (lambda a: True)
    if mode == 'batch' and (allowed('test.full') or allowed('deploy')):
        lock = rel.get('test_lock')
        full = tests.get('full')
        hv = f'python3 {HEAVY} --'
        if not lock: suite = f'{hv} {full}' if full else f'as do arquivo de regras, sob {hv}'
        elif full: suite = f'{hv} flock -o {lock} {full}'
        else: suite = f'as do arquivo de regras, sob {hv} flock -o {lock}'
        if allowed('test.full'): out.append('SUITE COMPLETA (so o integrador): ' + suite)
        if allowed('deploy') and (rel.get('deploy_cmd') or rel.get('deploy_lock')):
            cmd, lk = rel.get('deploy_cmd'), rel.get('deploy_lock')
            out.append('DEPLOY (so o integrador): ' + (f'flock -o {lk} {cmd}' if cmd and lk else cmd if cmd
                                                      else f'o do arquivo de regras, sob flock -o {lk}')
                       + (f'; uma linha por deploy em {rel["deploy_log"]}' if rel.get('deploy_log') else ''))
    out.append('CRITERIO DE PRONTO: ' + (own['done'] if own else (repo.get('done') or default_done(repo, rel))
                                          + ' (o instructions.md da instancia vale sobre este, quando diz outra coisa)'))
    import project_autonomy          # the project's autonomy now, not the one of the day the instance was created
    a = project_autonomy.current(cfg) or {}
    can, other = list(a.get('can') or []), []
    if perms:
        tools = [f'{t["kind"]}:{t["name"]}' for t in cfg.get('tools') or [] if isinstance(t, dict)
                 and t.get('kind') != 'subagent' and f'{t.get("kind")}:{t.get("name")}' in perms['tools']]
        if tools: out.append('FERRAMENTAS: ' + ', '.join(tools))
        other = [x for x in can if not permissions.role_allows(x, perms['actions'])]
        can = [x for x in can if x not in other]
    ask = list(a.get('ask_first') or [])
    is_release = lambda x: bool(permissions.classify(x) & RELEASE_ACTIONS) and (
        not perms or permissions.role_allows(x, perms['actions']))
    moved = [x for x in can if is_release(x)]
    # the config gave release alone and the project's autonomy now took it back: the same note, with the reason
    written = [x for x in (cfg.get('autonomy') or {}).get('can') or [] if isinstance(x, str) and is_release(x)]
    held = release_limit() if moved or written else None
    if held:                                 # the project in force, not the config of the day the instance was created
        can = [x for x in can if x not in moved]
        ask += [x for x in moved if x not in ask]
        out.append(f'AUTONOMIA DO PROJETO: {held}: release e deploy so com o OK da pessoa, dito neste pedido')
    for k, label, v in (('can', 'PODE', can), ('ask_first', 'PERGUNTAR ANTES', ask),
                        ('never', 'NUNCA', a.get('never'))):
        if v: out.append(f'{label}: ' + '; '.join(v))
    if other: out.append(f'NAO E DESTE PAPEL ({perms["role"]}), nao fazer: ' + '; '.join(other))
    out.append('AUTONOMIA DA TAREFA: a mais restrita entre a de cima e a da tarefa do Planou')
    if not own:
        out.append('ARQUIVO DO QUE MUDOU: ' + CHANGES_TEXT.format(base=base, path=path,
                                                                 opt='' if base == 'main' else f' --base origin/{base}'))
    out.append('VOLTA: ' + RETURN + ('; no RESULTADO, o veredito (aprovada | ajuste pedido) e o sha7 revisado' if review else ''))
    return out


def release_limit():
    """The project that holds a release back now, in words (planou_release.limit), or None. Stricter on a failure."""
    try:
        import planou_release
        return planou_release.limit_text(planou_release.limit())
    except Exception as e:
        return f'nao conferida ({type(e).__name__})'


def role_of(cfg, rest, behavior_file):
    """(rest without --role, the role's declaration or None). --role takes a behavior or the role a column calls for
    (dev, code-review, qa, release: watch_core.column_roles) and must be an enabled behavior, or, with
    "planou.all_roles" (PLN0368), any column role's behavior; without it, delegate-to-worker when enabled (or under
    all_roles)."""
    rest, name = list(rest), None
    on = cfg.get('behaviors') or []
    every = column_roles.all_roles(cfg)
    if '--role' in rest:
        i = rest.index('--role')
        if i + 1 >= len(rest): raise SystemExit('uso: --brief [repo] [--role <comportamento>]')
        raw = rest[i + 1]; del rest[i:i + 2]
        name = column_roles.behavior_of(raw) or schema.behavior_name(raw)    # --role qa still means acceptance-testing
        if name not in on and not (every and name in column_roles.ROLE_OF):
            raise SystemExit(f'papel {name!r} nao esta em "behaviors" (tem: {", ".join(cfg.get("behaviors") or []) or "(nenhum)"})')
    elif DEV in on or every: name = DEV
    p = permissions.role(name, behavior_file) if name else None
    if p is not None: p = {**p, 'role': name}
    return rest, p


def take(rest, flag):
    """(rest without `flag <value>`, the value or None)."""
    rest = list(rest)
    if flag not in rest: return rest, None
    i = rest.index(flag)
    if i + 1 >= len(rest): raise SystemExit(f'uso: --brief [repo] [--role <comportamento>] [--model sonnet|default] [--files "<arquivos>"]')
    v = rest[i + 1]; del rest[i:i + 2]
    return rest, v


def cli(cfg, rest, behavior_file=None):
    rest, perms = role_of(cfg, rest, behavior_file)
    rest, model = take(rest, '--model')
    rest, files = take(rest, '--files')
    if model is not None and model not in MODELS: raise SystemExit(f'--model: {model!r} ({", ".join(MODELS)})')
    key = rest[0] if rest else None
    import repo_discovery
    cfg = repo_discovery.with_discovered(cfg)
    if key and pick(cfg, key) is None:
        try: repo_discovery.parse(key)
        except repo_discovery.Failed: pass
        else:                                # a pr_url / repository URL: the repository it names, cloned when needed
            r = repo_discovery.find(cfg, key)
            if r is None or r.get('discovered'):   # owner checked, fetched, read again when the default branch moved
                try: r = repo_discovery.as_repo(repo_discovery.resolve(cfg, key))
                except repo_discovery.Failed as e: raise SystemExit(f'descoberta: {e}')
            if r.get('discovered') and repo_discovery.own_repos(cfg):
                cfg = {**cfg, 'repos': repo_discovery.own_repos(cfg) + [r]}
            key = r['path']
    lines = brief(cfg, key, perms, model, files)
    if lines is None:
        names = ', '.join(schema.repo_name(e) for e in cfg.get('repos') or [] if isinstance(e, dict)) or '(nenhum)'
        raise SystemExit(f'sem repositorio {key!r} em "repos" (tem: {names})' if key else
                         'sem "repos" no config nem descoberto: passe o link da PR (--brief <pr_url>); o repositorio e '
                         'clonado em ~/src/<nome> e lido (repo_discovery.py)')
    print('\n'.join(channel(cfg, pick(cfg, key), review_model(cfg, perms, model)) + lines))


def channel(cfg, repo, model=None):
    """PLN1032: the CANAL line on top of the brief (watch_core.api_channel): Agent(worker) or claude-api, decided from
    the weekly quota and the API credit, with the ready command; the --add-dir are the instance's workspace and, for a
    dev repo, its worktrees folder and its path (the ones that exist). Any failure is the agent channel, said so."""
    from watch_core import api_channel, pace
    try:
        import paths
        d = api_channel.decide()
        d = api_channel.with_pace(d, pace.in_force(paths.ROOT, (cfg or {}).get('pace')))   # PLN1281: on the same line
    except Exception as e:
        return [f'CANAL: agent (cota nao conferida: {type(e).__name__}): Agent(worker) pela assinatura']
    if d['channel'] != 'claude-api': return api_channel.lines(d)
    import paths
    dirs = []
    try: dirs.append(paths.WORKSPACE or paths.workspace_for(cfg, paths.NAME))
    except (ValueError, TypeError): pass
    if repo:
        path = repo['path']
        dirs += [repo.get('worktrees') or os.path.join(os.path.dirname(os.path.normpath(path)) or '.', 'wt'), path]
    seen = []
    for x in dirs:
        x = os.path.normpath(os.path.expanduser(x)) if x else None
        if x and os.path.isdir(x) and x not in seen: seen.append(x)
    return api_channel.lines(d, seen, 'sonnet' if model == 'sonnet' else None)


def slug(path):
    """owner/name of a GitHub repository, from its origin remote; None when there is none."""
    try:
        url = subprocess.run(['git', '-C', os.path.expanduser(path), 'remote', 'get-url', 'origin'],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$', url)
    return m.group(1) if m else None


def public(cfg):
    """The public repositories as rows (name, path, owner/name), '-' when unknown: the `repos` entries of
    schema.public_repos() with the GitHub name of their origin, then the old public_repos items that are none of them."""
    repos = [e for e in cfg.get('repos') or [] if isinstance(e, dict) and isinstance(e.get('path'), str)]
    rows, known = [], set()
    for x in schema.public_repos(cfg):
        e = next((r for r in repos if x == schema.repo_name(r) or schema._same_path(x, r['path'])), None)
        if e is not None:
            s = slug(e['path'])
            row = (schema.repo_name(e), e['path'], s or '-')
        elif x in known:
            continue
        else:
            row = ('-', '-', x) if '/' in x and not x.startswith(('~', '/', '.')) else ('-', x, '-')
        if row in rows: continue
        rows.append(row); known.update(v for v in row if v != '-')
    return rows


def public_cli(cfg):
    rows = public(cfg)
    if not rows: print('(nenhum repositorio publico: "public": true em "repos")'); return
    for r in rows: print('\t'.join(r))
