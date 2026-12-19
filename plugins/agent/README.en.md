# agent

Claude Code plugin for the team's agents: one plugin, one instance per agent. What changes from one agent to another
(sources, hooks, behaviors, tools, autonomy) lives in the instance config. Design and migration plan (Portuguese):
[docs/agent-plugin-design.md](../../docs/agent-plugin-design.md).

Status (0.26.0): core with the runner, the Planou queue and conversation; a dev instance of any project from the config (`repos` with tests, release, done criterion and `public`; `--brief` builds the worker request); development (`delegate-to-worker`, `batch-release`), review (`code-review`), QA (`acceptance-testing`), product and suggestion behaviors; release, deploy and health hooks. work-watch, job-scout (since 0.59.0, `job-scout` behavior and `/job-scout` shortcut; migrate with `agent.py job-scout --migrate`) and travel-agent (since 0.60.0, `travel-agent` behavior and `/travel-agent` shortcut; `agent.py travel-agent --migrate`) run as instances of this plugin.

Since 0.62.0 the job-scout session does not judge jobs itself: each tick's job blocks, the reputation and hiring
process research and the Gmail step go to one disposable subagent per tick, `job-judge` (`agents/job-judge.md`, sonnet
model) or `general-purpose` with sonnet while the plugin is not installed from the marketplace. Its rules are in
`behaviors/job-search/JUDGE.md`; `judge.py --record` stores the batch of verdicts with a single `scout.py --job` and
returns one line per job, with the detail in `data/judgments/<id>.md`.

- Instance folder: `~/.config/agent/<instance>/` (`config/config.json`, `config/instructions.md`, `secrets/planou.env`,
  optional `behaviors/` and `adapters/`); without it, the agent's legacy folder.
- `scripts/agent.py <instance>`: a tick, `--validate`, `--load` (the role by layer in precedence order: rules, instructions, skills with on_demand ones as an index line, then memory, `data/handoff.md` when written in the last 36 h), `--status`, `--brief [repo] [--role <behavior>] [--model sonnet|default] [--files "<files>"]` (the worker brief of a repo in `repos`, with only what the role allows, plus the repo map, the likely files and the model the session picks), `--evals` (dry run of the reference cases of the instance's roles), `--docs` (the manifest of Planou's Papel tab, as the heartbeat sends it), `--pending`, `--resolve`.
- Take an employee to another computer (PLN1214): `scripts/agent.py <instance> --export` needs a handoff `data/handoff.md` written in the last 4 h (or `--sem-passagem`), stops the runner (leaving `runner.stopped`) and writes an encrypted package (`tar | gzip | gpg` AES256 with the daily copy's passphrase and parameters, no clear file on disk) to the daily copy's Drive folder `agentes` (or `--out`), checks its sha256 and puts a clear manifest beside it (counts only); `--export --dry [--json]` is the read-only inventory. On the other computer, `scripts/agent.py <instance> --restore <file> --sem-planou` asks for the passphrase, never overwrites (an instance of the same name goes to `~/.config/agent-provisioner/departed/`), swaps the origin HOME, lists missing `/mnt` paths, clones the repositories at the same commit with their uncommitted changes, keeps the `planou` block aside, runs `--validate`, lists the logins to redo and never starts the runner. Planou is not told yet.
- Take an employee through Planou, destination side (PLN1381): `PLANOU_JOIN_CODE=<code> scripts/agent.py [<instance>] --receive` makes an ephemeral X25519 pair (kept in `~/.cache/agent-move/<move>`, 0700/0600), shows the 3 words of its public key, claims the move (`POST /v1/move/claim`), waits for the person's confirmation and the origin's upload, downloads the package with `Range` (resumes), checks its sha256, opens K (`crypto_box_seal_open`) and runs the `--restore` with K's passphrase handed to gpg through a pipe (never on disk), keeping the `planou` block and pointing `planou.base_url` of this computer's watch-core (what the runner reads) at the Planou it talked to when missing or different (the package's is the origin's and may be a loopback one; the old one is named in the output, and `planou.enabled` is turned on when missing, while a `false` written there stays, with a warning, PLN1417). It tells Planou the steps, asks for the personal logins one by one and deletes the private key, the package and the credential (`--aguardar-runner` keeps the credential until `--receive --runner-ligado`). The same command again resumes. A move cancelled or expired on the page leaves nothing behind (key, credential and package deleted once the end is proven: the move's state, Planou's 404 `move_not_found`, the credential's time, or a 401 confirmed by the claim with the code; the generic `not_found` of a Planou without the move routes keeps the key, exit 3). A move that ended well answers the claim with `409 move_done`: with the copy restored on this computer it is kept and marked as taken (exit 0, never set aside, "Para ligar" only when its runner is down); without one the move was done on another computer (exit 14, only this run's pair goes). A refused package (sha256, gpg, sealed key) keeps the key and the credential until Planou takes the error step (200) or the end is proven; otherwise only the package goes and the exit is 3 (run again). A local error opening the package (a full disk) is exit 13 and tells Planou nothing. Without the move's folder (its credential's time over by this computer's clock) the claim with the code decides: `invalid_code` sets the copy aside, `code_used` keeps it in place, runner off, and a copy restored before Planou took the step `restored` goes whole to `departed/` with `runner.stopped` (what the restore put outside the instance's folder stays); how to start the runner is shown only after Planou takes it. In a script the code always goes in the environment (a piped stdin is the script itself). The format shared with the origin is `scripts/export_move.py`.
- Permission per role: each `BEHAVIOR.md` ends with a `permissions` block declaring the tools (`kind:name`) and actions the role uses (`scripts/permissions.py`). `--validate` warns (never an error) when an `autonomy.can` phrase grants an action no enabled behavior declares, matches no known action, or when a config tool is used by no enabled behavior. `--brief` keeps in PODE only the `can` phrases of the worker's role (`delegate-to-worker` by default, `--role batch-release` for the integrator).
- Name and sentence of each behavior: every plugin `BEHAVIOR.md` starts with a frontmatter (`title`, the name in Portuguese, up to 80; `summary`, one sentence of what it does, up to 300; optional `layer` and `kind`). The manifest sends `title` and `summary` in the catalog and in each behavior on (and `layer` and `kind` in the catalog) for the skill cards of Planou's Papel tab; the description is still the heading after the frontmatter. A Planou up to 0.64.0 refuses these fields: the runner then sends the manifest without them for a day and tries again (one line in `cache/planou/docs.log`).
- Reference cases: `behaviors/<name>/evals/cases.json`, 5 to 10 Planou tasks or generic examples per role with the actions, the expected decision (`faz`, `pergunta`, `recusa`) and the expected result. `scripts/evals.py` runs them dry (no model): each case is checked against the role's declaration and the task's autonomy. `--prompt <case>` and `--grade <case> <answer>` cover a real run by hand. The plugin tests run them, so CI catches a role change that breaks its cases; every role has cases, and a new behavior without its `evals/cases.json` fails the tests. Planou's Papel tab shows them: the heavy tick sends, in the heartbeat `docs`, the files the session reads (instructions.md and CONTEXT.md editable with their content, plus the catalog of behaviors) and each behavior's `--evals --json` result, when it changes or once a day (Planou 0.49 or later). An edit made there (`agent_docs_changed`: instructions, context, the behaviors on, the behaviors' options as `behavior_config.json`, whose schema goes in each catalog entry as `options` (`{key: {type, choices?, label?}}`: `text`, `int`, `bool`, `choice`, and `command` for command and path options, read only in the form; `num`, `strs` and `ints` keep the plugin's name, which Planou ignores; Planou's limits applied; local behaviors go without `options`; needs Planou 0.61.0 or later, an older one refuses the whole manifest with 422 `invalid_docs`); an option run as a command on the machine, type `command` in the schema (`acceptance-testing` setup, env_up, env_down and env_url; `batch-release` deploy_cmd, test_lock and deploy_lock; `code-review` terms_file), shows as "(só no computador)" and an edit that changes, adds or removes one is refused with "opção de comando: edite no computador", while an edit of the other options applies with the command ones untouched; the same goes for path options, type `path` (`acceptance-testing` node_dir, which goes in NODE_PATH; `batch-release` e2e_marker, fragments and deploy_log, files the integrator overwrites, deletes or appends to), refused with "opção de caminho: edite no computador", and for the options of a behavior local to the instance (`behaviors/<name>/`, also a local copy of a plugin behavior), which declares no schema, refused with "comportamento local: edite no computador") is applied by the heavy tick (`scripts/role_edit.py`: sha256 and base check, `config-snapshot --wait`, exact write, `--validate` with rollback), answered on `POST /v1/agent/docs/ack` and announced to the session as `== PAPEL MUDOU` (what to read again) or `== PAPEL RECUSADO` (why); a BEHAVIOR.md is never edited this way. Work-watch instances (Planou through `planou_tick.py`) send the manifest and apply the edits too; under confidentiality "minimum" (their default) no content leaves the machine, the reference cases go without the task text and the why, and only the list of behaviors is edited.
- Dev instance of any project: `repos` entries carry `tests` (`filtered`, `full`), `release` (`batch`, `pr`, `ci`: the CI merges, versions and tags the PR labeled `automerge`, the worker does not wait; `none`), `fragments` (where the worker writes its changelog text), `done`, `base`, `shared_rules`, `map` (the repo's short map, relative to `path`; default `docs/MAP.md` when it exists) and `public` (a public repository, read by `code-review` and `--brief`; `--public-repos` lists them), and `batch-release` takes `deploy_cmd`; template in `skills/agent/config-example/dev/`, step by step (pt-BR) in `docs/dev-template.md`.
- Stop on purpose (PLN1305): a `stop` that took a runner down and no start follows within 90 s (`RUNNER_STOP_GRACE_S`)
  tells Planou `session_closed` instead of leaving the agent silent until the no-signal alert; a relaunch (stop and up
  again) sends nothing, since `session_closed` ends the open workers as interrupted. A start that already holds
  `runner.lock` and is still coming up counts as a relaunch, and nothing goes either when the session already closed
  after the stop (`team` sent `exited`, `crash` or `paused`) or when the stop comes from the move to another computer
  (`export_pack.py`, `RUNNER_STOP_NOTICE=0`). Every `session_closed` (runner, `team`, employee window) carries the reason
  (`stopped`, `paused`, `removed`, `moved`, `exited`, `window_closed`, `crash`, `unknown`) as `close_reason`, sent only
  once the `/v1` contract copied into the plugin lists the field: until then the heartbeat goes as before, and the
  runner writes in its `avisos.log` the reason and whether the heartbeat went, failed or was skipped.
- `scripts/runner.sh <instance>` (and `stop`): the one runner, heavy tick plus the Planou light loop (long poll), the
  session conversation and the agent's queue.
- Forgotten runner (PLN0383): a Claude Code Stop hook (`hooks/hooks.json`, `scripts/stop_guard.py`). At the end of each turn of an agent session (instance from the launcher's `TEAM_AGENT` or from `cache/planou/transcript.path`), when this session launched the runner in the background, did not `stop` it and no runner of the instance is alive, the hook blocks the stop and asks for the `FIRST_NOW=0` relaunch. A runner stopped on purpose stays stopped: `runner.sh <instance> stop` (from the session, another terminal or Planou's turn off through the provisioner) leaves `cache/runner/runner.stopped`, the hook stays silent while it exists and the runner removes it when it starts. The runner stays a task of the session (its end is what wakes the session; a runner started outside would wake nobody). Never with `stop_hook_active`; after a block that did not bring the runner back, again only after 30 min (`AGENT_STOP_GUARD_BACKOFF_S`). Silent for non-agent sessions, test mode and invalid config; a turn cut with Esc is not covered (Stop does not run). How it loads: the `team` launcher (also under the employee window) hands the hook to `claude` with `--settings`, since the skills are links in `~/.claude/skills`, not an installed plugin; `hooks/hooks.json` covers a plugin install and stays out when the launcher's copy runs (`TEAM_STOP_GUARD=1`). A session opened without the launcher and without the plugin installed has no hook.
- Employee moved to another computer (PLN1215, with Planou's PLN1213): the heartbeat carries `host` and the events long poll sends `?host=` with the same name. When Planou answers `moved` (`to_computer`, `at`) because the employee left this host, the runner leaves for good with `== MUDOU DE COMPUTADOR: <instance> agora roda em <computer>; runner parado aqui` in `tick.out` and on stdout, writes `data/planou-moved.json` and the `cache/runner/runner.stopped` mark (the Stop hook stays silent), and sends no wake heartbeat nor any event ack (an ack from here would take events away from the other computer). Every start with Planou active sends one heartbeat before the canary and the heavy tick, even without `data/planou-moved.json` (a computer that was off, asleep or without its runner when the move happened learns it there): `moved` = no start. With `data/planou-moved.json` and no answer from Planou it does not start either (`mudou para <computer> (ultimo aviso do Planou em <date>); Planou sem resposta agora`); without the file and without an answer it starts as before (never a stop on a doubt). Before a heavy tick, when the last answered poll is older than `MOVED_STALE_S` (default 3 steps + 60 s: back from sleep), the same heartbeat again (a failed or cut-short poll is not an answer). The heavy tick fetches this host's events before its sources (it only fills the local inbox, acknowledges nothing) and, on `moved`, ends there without running any source; when `moved` only comes on the poll after the sources (moved while they ran), the tick ends there: no hooks, publish, task and ask sync, tools, role docs, focus or heartbeat go to Planou. A `data/planou-moved.json` written on another host (it came in an export package) is removed with a warning, by the runner and by the provisioner. A heartbeat answered without `moved` (moved back here in Planou) removes the file. The provisioner stops (with the mark) the runner of an adopted employee only on its `data/planou-moved.json`, never because the inventory stopped listing it. `data/moved.json` is something else: the `--export` receipt on the computer it left, which none of this reads or removes and which never stops the runner (coming back with `bash runner.sh <instance>` starts as usual, as the export teaches). A Planou without the `moved` field, or an error: nothing changes; the runner stops only on the explicit `moved` (`watch_core.planou moved` exiting 0 with the `== MUDOU DE COMPUTADOR` line), never on an error of that check. The provisioner sends the same `host` on the pair and on every inventory (Planou keeps the last one, which covers a renamed computer; an older Planou ignores the field), and the `--export` package never carries `data/planou-moved.json`. Limit: a runner pinned by the canary to an older version only goes through the start check; its own loop sends no `?host=` and ignores `moved` until the pinned version has this change.
- Workers in progress (Planou's Fila tab, "Workers agora"): right after starting a worker the session runs
  `$PL fila worker-start <PID> [--task PID2 ...] --role dev|integrator|review|other --label '<one line>'`, which opens it on
  Planou (`POST /v1/agent/workers`) and prints its key (kept in `cache/planou/workers.json`); the delivery
  (`$PL fila worker <PID> ... --key <key>`, or the key open locally for the task and role) closes it; `$PL worker end
  <key> --result feito|parcial|falhou` closes a worker without a task or of role `review` or `other` (a Planou that does not know `review` gets `other`, with a one-line warning); `$PL worker ping <key>` is the
  sign of life (PATCH). The heavy tick of a new session closes on Planou the workers a session that died without
  `session_closed` left open (`-- WORKER INTERROMPIDO`).
- Config schema 1 in English (`scripts/schema.py`), work-watch's Portuguese keys accepted as aliases.
- Skills (in the code and the config still "behaviors"): one concept with two load modes, `kind: always` (read every
  session) or `kind: on_demand` (an index line; read when used); `job-search`, `work-triage` and `flight-price-watch` are
  skills with an engine. The file stays `BEHAVIOR.md` (frontmatter `name` = folder and `description`, as the Agent
  Skills standard) and the key stays `behaviors`. PLN0295 renamed them to say what they do: `planou-queue` ->
  `task-queue`, `dev-worker` -> `delegate-to-worker`, `qa` -> `acceptance-testing`, `product` -> `backlog-planning`, `process-coach` -> `flow-metrics`, `suggestions` ->
  `suggestion-intake`, `security` -> `security-scan`, `push-alert` -> `mobile-alerts`, `daily-report` ->
  `daily-standup`, `recordings` -> `meeting-recordings`, `work-watch` -> `work-triage`, `job-scout` -> `job-search`,
  `travel-agent` -> `flight-price-watch`. An old name keeps working for good (config `behaviors` and
  `behavior_config`, an instance's own `behaviors/<old>/`, `--brief --role`, the list Planou stored); `--validate`
  warns. Instances, shortcuts, heartbeat roles and hook types keep their names. The behaviors of Planou's project
  ceremonies (`retrospective`, `backlog-refinement`, the project `daily`; old names `retro` and `refinement`) left the
  plugin with the ceremonies (PLN0796): a config that still lists one keeps running, the name is dropped and
  `--validate` warns.
- Behaviors: `task-queue`, `delegate-to-worker`, `batch-release` (includes the deploy notice; the old name `deploy-notice` is still accepted), `suggestion-intake`, `work-triage`, `daily-standup`, `meeting-recordings`, `mobile-alerts`, `code-review` (independent review before release: reads the PR the dev's handoff brought, sends the task back to the dev with `fila ajuste`; `scripts/review_check.py` for the mechanical checks), `acceptance-testing` (tests the delivery as a user before release: a throwaway environment of the PR branch with `scripts/qa_env.py`, an ephemeral Playwright script with `scripts/qa_kit.cjs` for axe, widths, touch targets and a video of the script at one width only (1360 by default), attached to the task as evidence; approves with a handoff or sends back with `fila ajuste`; never writes code; without `repos` and `env_up` it finds them from the `pr_url` with `qa_env.py ... --pr-url` and `scripts/repo_discovery.py` (GitHub only, owner trusted: the instance's gh account, its organizations or `repo_discovery.allowed_owners`; an allowlist: only a known dev server in one simple command, on loopback, from a Makefile target or a package.json script, runs by itself (install with `--ignore-scripts`); the repository's environment script and root docker compose only with the person's OK per sha256, `repo_discovery.py <instance> <owner/repo> --approve <file>@<sha12>` (for compose, the sha covers the override and `.env`); anything else is a question that cites the candidate; never what names deploy, prod, release or cloud and remote-access tools), kept in `data/discovered.json`, exit 4 with the question when nothing serves; template in `docs/qa.md`), `tech-radar` (the `tech-scout` instance: four weekly sources, dependency releases of the configured repositories, official blogs and chosen YouTube channels by RSS, Hacker News and GitHub Trending filtered by the stacks; the week becomes Backlog suggestions of a radar project through `scripts/radar.py` and `scripts/backlog.py`, and a task in the "Radar técnico" column gets up to 3 suggestions in its note; generic outside lookups only, `--dry --fixtures` runs offline; never writes code; template in `docs/tech-radar.md`), `product-radar` (the `product-scout` instance, sibling of `tech-radar` for the product instead of the stack: public changelogs and RSS of task apps, of agent products, Product Hunt and Show HN (`product_feeds`) and new repositories under GitHub topics (`product_github`), once a week; `scripts/product_radar.py` shows the candidates next to what the product already has (project tasks via `/v1/agent/projects/{key}/flow`, README and CHANGELOG) and turns the session's ideas into at most 3 Backlog tasks a week, each with the public link, why, a 3-line sketch, size P/M/G and risk, dropping what already exists or was proposed before; only the idea, never another product's brand, text, look or code; template in `docs/product-radar.md`), `flow-metrics` (development coordinator: measures the project's flow through Planou, lead time per state, the week's bottleneck with real cases and at most 3 proposals with the metric each should move, then checks their effect the next week; parameter and role changes become `Decidir:` tasks the person decides and applies; `scripts/process_report.py`; never writes code; template in `docs/process-coach.md`), `prototype` (on demand: a queue task that changes a screen first gets, through a worker, an HTML prototype built from the project's reference prototype and design tokens, with the empty, error and loading states, rendered to PNG at each width and theme by `scripts/prototype_shot.cjs` with the project's own Playwright through `NODE_PATH`, local files only, never a link, and attached to the card; the task waits in `blocked` for the user's approval, which is never unblocked by the recommended option, and only then goes to the dev; no code or commit for the prototype; step by step (pt-BR) in `docs/prototype.md`), `construction-advisor` (a construction-site assistant for an instance dedicated to one build: reviews quotes, price against public references (SINAPI, CUB) and what was already paid, quantity against the model, brand tier and the manufacturer's warranty always with a source and the date it was checked, then writes a short opinion and, when it fits, a reply draft it never sends; when a supplier or designer asks the user something, searches the build's sources and suggests a draft with the source of each fact (what it cannot find stays "not found"), with options and a recommendation when the choice is the owner's; tells construction mail from the rest and writes the daily digest; the build's own sources (payments database, project folders, models) stay in the instance, named by `behavior_config` options and its adapters; an adapter that queries a database goes through `scripts/sql_guard.py`, one SELECT/WITH statement, read-only session, always rolled back, a superuser session refused: a read-only database role), `construction-management` (the manager role next to `construction-advisor`, which analyzes and answers: the build's active and next stages become Planou tasks through the `backlog.py` plan, with the dependency between them, while the whole schedule stays in an instance file (`stages_file`); a deadline from a contract, proposal or email becomes a notice when it is due within `warn_days` days or has passed; installments to pay from the finance database (the instance's `installments` command) that fall in that window become tasks; a pending supplier answer goes to the waiting column and, after `followup_days` days without an answer, becomes a follow-up draft that is never sent; a weekly summary (`report_weekday`, `report_hour`) of what moved, what stalled and what is due. Dates only from a source (contract, email, bank), citing it; without one it stays "to confirm". `scripts/construction_dates.py` does the due-date math; the source options are the advisor's, which apply when absent) (`skills/agent/behaviors/<name>/BEHAVIOR.md`).
- The `team` launcher: `scripts/team.sh <agent> [new]` opens or resumes the agent's session (one per agent, by two locks); `~/.local/bin/team` is a stub that runs it from the plugin copy in use. A shell it leaves behind never keeps the locks, and a lock held by a leftover idle shell of an older launcher is explained by `scripts/team_lock.py` (pid, terminal and how to release it) instead of "already running"; `team_status.py` shows it as an idle-shell lock, not an open session.
- A Windows drive that stops answering (`/mnt/<letter>`) puts any stat or open on it in state D for good. The tick checks the paths of each source that live on a drive first, in a child process with a deadline (`scripts/drive_probe.py`, 5 s): a dead drive gives `FONTE QUEBRADA (<source>): drive <X> sem resposta` and the tick goes on. `team_status.py` reads the lock holders by the name of the `/proc/<pid>/fd` link, never following it, and skips a runner folder on a dead drive.
- Grouped blocks (PLN0247): a behavior may declare in `behaviors/<name>/wake.json` (and an instance add, with `"wake"` in its config.json) blocks that never wake the session alone. The runner moves them out of the heavy tick into `data/retido.json` (`hold`: every copy; `latest`: only the newest, dropped when the tick stops printing it); the next wake of any kind puts them at the top of tick.out as content and only then deletes the file. The buffer wakes by itself on an `urgent` line, when its oldest block passes `hold_max_min` (180), past `hold_max_kb` (64; nothing is dropped) and on a session's first heavy tick. `broken_repeat_min` sets when a known FONTE QUEBRADA wakes again (default 60; 0 = only a new one). job-scout groups the jobs that passed the filter, the reputation and hiring-process nags, `== GMAIL ATRASADO` and the Notion sync line; TOP APPLICANT wakes at once.
- A folder may answer while a file inside it does not (PLN0245). Every read the sources make on `/mnt/<letter>` goes through `watch_core/slowfs.py`, in a child process with a deadline (20 s, `AGENT_FS_READ_S`): `FONTE QUEBRADA (<source>): drive <X> sem resposta (lendo <file>)`. The `gravacoes` source reads the video and archive folders by metadata only, opens (`ffprobe`, once), transcribes or archives a video only when its size and mtime did not change since the previous tick and the mtime is older than 60 s (`ATA_ESTAVEL_S`), with the two equal reads at least those 60 s apart (PLN1298: the first sight, two ticks back to back and a stored record without the time of the read never count), archives it only after the same size and mtime held for at least 10 min (`ATA_ARQUIVAR_S`, or `recordings.archive_s`), because archiving removes the original (that setting can only make the archive wait longer: the minimum is 10 min, 600 s, and a value that is lower, zero, negative or not a number stays at 10 min, whatever `ATA_ESTAVEL_S` is; an `ATA_ESTAVEL_S`, or `recordings.stable_s`, that is not a number above zero goes back to 60 s), and copies it to the archive in a detached process (`watch_core/archive_job.py`). The original only leaves the videos folder after that process reads it again and it matches the archived copy (PLN1297): the size the tick noted never decides a removal. A recording whose size changed since it was noted, or during the copy, stays where it is and the tick reports `arquivar: origem mantida: ...`; a partial copy left in the archive is copied again.
- Workspace (`"workspace"` in the config, `{instance}` = the instance name, `<x>` for `work-watch-<x>`): every instance without the key uses `~/WorkWatch/{instance}`; `null` or `""` turns it off (no folder, no `CONTEXT.md`). The first `--load` (and the live tick) creates the missing folder and `CONTEXT.md` without overwriting anything, and the `CONTEXT.md` goes to the Instructions layer; a folder that cannot be created (a drive not mounted) only warns, a `CONTEXT.md` on a drive that does not answer is left out of `--load` and the tick without hanging, never stops `--load`, `--validate` or the tick. The default folder is only in the drive probe of the sources that write there (teams, outlook_email, slack, google_chat, gravacoes); a key written in the config, or a `work-watch-<x>`, keeps it in every source's probe as before.
- Local provisioner: `scripts/provisioner.py`, a systemd user service (unit and installer in `skills/agent/provisioner/`), follows Planou's `/v1/provisioner` (over loopback, or over https from a computer connected with `provisioner.py pair` (the code asked hidden or read from stdin, never in the arguments), which trades the code of Team › Computers for the computer's credential, written 0600 and never shown, and sets `base_url`) and creates the agents asked for on the Time screen: `~/.config/agent/<name>/` from the dev template (test mode unless the person chose live), the key picked up once into `secrets/planou.env` (0600, never logged or passed to a process), `--validate`, `config-snapshot`, and an entry in `~/.config/team/agents.json` for the Team Terminals extension; it also pauses, resumes and removes, and reports each step. The agents that already ran on the machine (agents.json and the plugin's instances) are adopted through an inventory: it reports each runner (up, stopped, crashed) and follows the screen's turn on and turn off, never creating, changing the config of or deleting one of them. An employee it created that left this computer (moved to another one, or taken by another after this one was revoked) gets its runner stopped and its instance archived in `~/.config/agent-provisioner/departed/`, only on a valid answer of Planou's list. It runs from the plugin copy in use and updates itself: between passes, when the canary (`rollout.json`) released another version (or the copy in use changed, without a canary), it exits with 75 and systemd (`Restart=always`) starts it on the released version; a refused one never runs. The unit stays the same across versions; when a new one differs, the provisioner rewrites it and asks for `daemon-reload`. Without a working folder (the screen only asks for the role), the config starts with an empty `repos` and no example values: the agent finds the repository from the first task's `pr_url`, clones it in `~/src/<name>` and reads its rules and test environment (`scripts/repo_discovery.py`, state in the instance's `data/discovered.json`; the person's config always wins). Setup (pt-BR) in `docs/provisioner.md`.
- Shortcut skill `work-watch`: `/work-watch <x>` is `/agent work-watch-<x>` (`pendentes` -> `--pending`, `resolver pN` -> `--resolve pN`, other options pass as is).
- Hooks: `release_due` (a batch release is due; the queue is driven by `agent.py <instance> --release-queue`) and
  `deploy_log` (one wake per new line of the deploy log; a deploy of the release the session closed does not wake). With Planou on, the release rules come from the project's
  Release section (local options are the fallback), the queue is mirrored there and each deploy goes to the project's
  version history. `suggestions` (planou) turns the other agents' suggestions (`watch_core.planou ... sugestao`,
  an inbox file, 3 per agent per day, client data refused) into backlog tasks of the Planou project reported by the
  agent that suggested them, with "+1" for the same one again. `health` runs read-only checks (http, command, disk,
  file freshness, runners, broken sources); a check broken for `after` ticks in a row opens a backlog task with the
  evidence, its recovery is noted on the same task, and a short report comes once a day (`--health` checks now).
  `alertas_azure` accepts `nao_acordar` (alert rule names that never wake the session: their lines go to
  `== ALERTAS SEM ACORDAR (n)`, to `avisos.log` and to the next wake's `== SEM ACAO`), `nao_acordar_junto` (hooks whose
  block goes quiet with them, when every alert of the tick is on the list) and `ambiente` (a pod in trouble there in
  the same tick lifts the silence).
  `security` (the security agent) reuses it with read-only scans: dependencies with a known vulnerability (npm audit,
  dotnet list package --vulnerable, pip-audit when installed), secrets in a repository or a log (file, line and type,
  masked: the secret never leaves), permissions of the secret files (lstat only) and the agents' autonomy against their
  roles. A finding opens a backlog task with the evidence; nothing is fixed, rotated or deleted (`--security` scans now).
- Questions to the user become Planou asks with options and the recommended one marked (`pergunta --recommended`).
  A decision whose recommended option fits the autonomy (the config's and the task's `can`, the stricter one wins) does
  not wait: the agent follows it, says so in one line and records it with `pergunta --auto` (a "Decidi:
  <question> -> <option>" note: a comment on the task when there is one, otherwise an alert that expires in 3 days;
  nothing left open in Precisa de você). What is in `ask_first` or `never` (messages to people,
  unapproved merge, production, deleting data or secrets, creating accounts, opening the browser) and what needs the
  user's own action still become asks.
- The user's promises (Planou 0.198, PLN1218): when the agent reads the user's own explicit commitment in a
  conversation ("I'll send you the proposal tomorrow"), `promessa --quote - --title '<task, infinitive>' [--channel
  <where>] [--with '<to whom>'] [--said-at <ISO 8601>] [--due YYYY-MM-DD] [--project PREFIX] [--source-key '<message
  id>']` opens a kind `promise` ask in Precisa de você (OK: the user's task; Fazer por mim: the agent's, through its
  queue; Ignorar). The sentence goes as said (up to 1000 characters, refused above, never cut); the same `--source-key`
  (without it, the same sentence, person and channel) never goes twice; under Mínimo nothing goes (`ESPERE:`), and
  Planou's 422 `policy_denied` is final for that promise. The answer, `promise_answered`, becomes a `-- PROMESSA pm-N
  <PID>` line. When to call it: the `work-triage` behavior, "Promessas do usuário".
- Tests: `python3 -m unittest discover -s plugins/agent/tests`.

## One-command install

On a new computer, one command installs the plugin, the Team Terminals VS Code extension and the local provisioner as a
user service, and last asks for Planou's pairing code (Team › Computers). No new account
and no secret on the terminal: the code is typed hidden and goes to `provisioner.py pair` on stdin; the credential goes
from Planou straight to a 0600 file.

Linux, WSL and macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/davibauer/planou-agent/main/install.sh | sh
```

Windows (PowerShell; the agents run in WSL, which must be installed with a distribution and your Linux user):

```powershell
irm https://raw.githubusercontent.com/davibauer/planou-agent/main/install.ps1 | iex
```

| What | Linux and WSL | macOS | Windows |
|---|---|---|---|
| agent plugin | a copy of this repository in `~/.local/share/planou/claude-plugins` (git, or the `.tar.gz` without git), the skills `~/.claude/skills/agent` and `work-watch` pointing at it, `team` in `~/.local/bin` and an empty `~/.config/team/agents.json` | same | same, inside WSL |
| Team Terminals extension | `extensions/vscode-team-terminals/dist/team-terminals.vsix` through `code --install-extension`; it then updates itself from the same copy | same | through WSL's `code`, which installs it in the VS Code of the WSL windows |
| provisioner | `systemd --user` (`agent-provisioner.service`) | `launchd` (`~/Library/LaunchAgents/app.planou.agent-provisioner.plist`, log in `~/Library/Logs/agent-provisioner.log`) | a scheduled task of the user, at logon, that runs the provisioner in WSL (`provisioner/wsl-provisioner.sh`) and keeps WSL up; with systemd on in WSL, the unit runs it and the task only keeps WSL up |

- Running it again updates everything: `git pull --ff-only` on the copy, the extension and the service. A computer
  already connected keeps its credential and is not asked for a code; the service restarts on the new version.
- What is not the installer's stays as it is: an `agent` skill already pointing at another copy, an existing `team`
  and an existing `agents.json`.
- The service is turned on only after pairing. Without a terminal (or with an empty Enter) the installer prints the
  command to connect later: `python3 <copy>/plugins/agent/skills/agent/scripts/provisioner.py pair --base-url <Planou>`
  (no code in the command: it asks, hidden).
- Options: `curl ... | sh -s -- --base-url URL` (default `https://app.planou.com`), `--no-vscode`, `--no-pair`,
  `--service none`, `--dir DIR`, `--ref REF`; on Windows `-BaseUrl`, `-Distro`, `-NoVSCode`, `-NoPair` (with
  `& ([scriptblock]::Create((irm <url>))) -BaseUrl URL`). The full list is at the top of each script.
- Requirements: `python3` 3.8 or newer and `git` or `curl`; Claude Code (`claude`) for the agents to run. On WSL
  without systemd, set `[boot] systemd=true` in `/etc/wsl.conf` or install with `install.ps1` from Windows.
- On macOS the provisioner runs, but its runner-alive check reads `/proc`, which macOS lacks: the runner state on the
  Time screen is not reliable there.

## Company VPN (`vpn`)

`scripts/vpn.py --agent <instance> status|up|down` (PLN1279) connects the company VPN an instance declares in the `vpn`
object of its `config.json`, the same way on any computer. `kind: openconnect` runs openconnect as a transient systemd
unit on a tunnel interface of its own (connected = that interface exists and the unit is active, so the VPN of one
company is never taken for another), with the user and the password delivered by Planou's vault (`credentials`; a credential that is not there yet
falls back to the local `fallback_env` file, with a warning); `kind: manual` only reads the state of a client the
person owns (`status` command and `connected` regex) and asks the person to turn it on. The 2FA code is asked only
when the server asks for one (`otp`: `never`, `always`, `on_challenge`): exit 10, the session asks the person on Planou
and runs `up --otp-stdin`; one attempt per call. `down` runs only when called. Details in README.md.

## Weekly quota pace (`pace`)

So that the subscription's weekly quota does not run out in the first days, each agent compares what was already used
with the pace (PLN1281): the share of the 7-day window that has passed, in percent (the window starts at `resets_at`
minus 7 days; the pace grows every hour). The reading is the statusline's, the same one the `CANAL` line uses
(`~/.cache/claude-rate-limits/<account>.latest.json`, `seven_day`). A reading older than 2 h counts with 2 more points;
with no reading, or with the window already turned, nothing is held.

The key is `pace` in the instance's `config.json`: `{"enabled": true|false, "may_exceed": true|false}`, recognized by
`--validate`. Without the key, `enabled` is true and `may_exceed` is false. Above the pace, an agent with
`enabled: true` and `may_exceed: false` starts no new work:

- held: `fila started` of a task that has not started yet and a new dev worker (`fila worker-start` and `worker start`
  with `--role dev`) answer `ESPERE: acima do ritmo: X% usado, ritmo Y%, volta por volta de HH:MM` and exit with 6,
  without calling Planou;
- goes on: a task that already had a `fila started` on this agent (in progress, or coming back from a `fila blocked`),
  a rework (an adjustment asked for), a task in a review, QA or release column, a review, QA (`other`) or integrator
  worker, and a dev worker of a task that already had a worker;
- the `CANAL` line of `--brief` ends with the pace: `ritmo 12%` under it, or `acima do ritmo: ...` and what this agent
  does (holds, may exceed, or pace off). That is where the session checks the pace before opening a dev worker:
  `worker-start` only runs after the worker is open, and an `ESPERE` from it means stopping the worker just opened.

The two options belong to each agent. `may_exceed: true` lets that agent go past the pace (the cost cap, load and
memory limits still apply); `enabled: false` turns the rule off for it. On Planou they are on the employee's sheet
("Respeitar o ritmo da cota" and "Pode passar do ritmo") and come down in every heartbeat answer (`pace`): what Planou
says wins over the config block and is kept in `cache/planou/pace.json`, the `config.json` is never rewritten, and a
block that differs from the sheet gets one AVISO, once, on the tick. A Planou that does not send `pace` yet leaves the
config in force. The heartbeat also tells Planou when the agent is holding (`pace`: `holding`, `until`, `used_pct`,
`pace_pct`), for the sheet to show.

The calculation lives in one place, `scripts/watch_core/pace.py` (from `skills/agent/scripts`,
`python3 -m watch_core.pace` shows the pace right now, with the default options). Details in README.md.

## Credential vault (`cofre`)

Planou's vault (Team › Credentials, Planou PLN1236) keeps passwords and tokens encrypted in the person's browser; each
employee gets only the envelope of what the person gave it, sealed to its computer's key. The employee's side is
`scripts/cofre.py` (PLN1253), on libsodium: PyNaCl (first the one in the private folder below, then one installed in
the Python) or the system's libsodium (`apt install libsodium23`, `brew install libsodium`).

- **libsodium on every computer:** when a computer has neither, the provisioner installs PyNaCl pinned by hash
  (`watch_core/vault_requirements.txt`: PyNaCl 1.6.2, which carries libsodium inside, plus cffi and pycparser) into a
  private folder per Python version, outside the plugin copy: `~/.local/share/planou/pylib/<python tag>`, with
  `python3 -m pip install --isolated --target <folder> --only-binary=:all: --require-hashes -r ...` (never `--user`:
  PEP 668 refuses it on Debian 12 and Ubuntu 23.04 or newer, and `--target` is outside that check). It does so for the
  provisioner's own Python and for the `python3` of the PATH, which runs `cofre`, when they differ. Computers that
  already exist get it on the provisioner's next pass. Without pip (python3 without `python3-pip`): the creation goes on,
  the vault key waits, and the employee's page on Planou shows the reason in the status detail (`cofre: sem libsodium
  neste computador e sem o pip do python3...`) until someone installs `python3-pip` or `libsodium23`; the provisioner
  tries again every `retry_s` and removes the note by itself.
- **Vault key:** right after picking up the agent key, the provisioner makes the X25519 pair in the instance's
  `secrets/cofre.key` (0600, folder 0700; never replaced once made, since a new key drops the grants on Planou) and
  registers the public key with `POST /v1/vault/key` under the agent's own key (scope `vault:key`, which only the key
  handed to the computer carries). The fingerprint goes to the provisioner's log and is the one the employee's page shows
  on Planou. Once per agent key: a refusal for the missing scope waits for a new key (Gerar chave nova on the Team
  screen), Planou down is tried again on a later pass, and the creation never stops because of the vault. An instance
  connected by hand (`connect-agent.sh`) or adopted: `cofre --agent <name> key` does the same and prints the fingerprint.
  The provisioner and `cofre key` also link `~/.local/bin/cofre` to the script when the name is free.
- **Use:** `cofre run --env GH_TOKEN=token-do-repositorio -- gh pr create ...` asks one delivery per credential
  (`POST /v1/vault/credentials/{id}/delivery`, with the task of `--task` or the task in progress), checks that the
  delivery is of the credential asked, opens envelope and ciphertext in memory, checks the ids bound in the envelope,
  puts the value in the command's environment and masks the delivered values in its stdout and stderr before they come
  back, a value split between two chunks of output included. No cache on disk: every use is a delivery in Planou's log.
  A credential goes by id, slug or name. When a delivery fails the command does not run. Exit: the command's code; 2
  usage or refused command, 3 Planou refused (404 no access, no key registered or unknown; 403 missing scope), 4
  libsodium, a delivery that did not open or of another credential, 5 network.
- **What `cofre run` refuses:** the command runs without a shell, and a deny list refuses the direct forms: a shell, an
  interpreter, `env`, `printenv`, commands that run another one (`xargs`, `sudo`, `timeout`, `nohup`, `flock`,
  `unshare`, `chroot`, `nsenter`, `runuser`, `setpriv`, `make`...), `find`/`fd` with `-exec`, `-execdir`, `-ok` or
  `-okdir`, `git -c alias.*` (also `-calias.` and `--config-env=alias.`), any argument in `/proc` (whole or after `=`)
  and any command run from inside `/proc`. It guards against a slip of the agent itself, **it is not a sandbox**: a
  program that runs another by a path of its own passes (`sed` with its `e` command, `ssh`, `npm run`, `vim -c`, an
  alias defined in a git or `gh` config file, a Makefile called by another tool), and so does a program that reads the
  environment some other way.
- **Mask:** catches the value as delivered, without the trailing newline; for a multi-line value, each line of 8 or more
  characters; and, from 6 bytes, the base64 and URL encoding **of the whole value**, starting at its first byte (upper and lower case hex, space as `%20` and as
  `+`, and what each common encoder leaves as is: Python, JavaScript, .NET, Java, PHP). It does
  not catch the value inside something else that was encoded (`user:token` in the base64 of a Basic header, say) nor a
  value a program transformed (hex, reversed, cut); `Bearer <token>` is caught only because the token shows as is. A
  value shorter than 4 characters is not masked (masking `ab` everywhere would break the output and show where it is):
  `cofre` warns on stderr, without the value.
- **git:** always on the per-host key (`credential.<url>.helper`), never on the generic `credential.helper` (it may live
  in `~/.gitconfig` or in the repository), and first the empty helper, which clears that host's helper list:

  ```
  git config --global --add credential.https://github.com.helper ''
  git config --global --add credential.https://github.com.helper '!cofre git-credential token-do-repositorio'
  ```

  Without the empty helper, after a successful authentication git sends `store` with the user and password to every
  other helper of the list (a global `credential.helper=store` writes the password in clear to `~/.git-credentials`;
  `cache` and `manager` get it too). The pair must be the last to apply to the host: a generic `credential.helper` in a
  file read later (the repository's `.git/config`) comes back into the list. `--username` sets the user (default
  `x-access-token`). `get` answers only to git's own transport (`git-remote-http(s)` in the `git --exec-path` folder),
  never to a command run by hand, an alias or `git credential fill`, and refuses when git would print the header with
  the password in its curl trace (`GIT_TRACE_REDACT=0` with `GIT_TRACE_CURL`, or `GIT_CURL_VERBOSE`, which an older git
  hands to libcurl unredacted). `store` and `erase` write nothing. Limit: `git lfs` asks through `git credential fill`
  and is left out.
- **Importing what is already on the computer (`cofre importar`, PLN1270):** looks for the old credentials in the
  instances of this computer and sends each one to the vault's inbox (Planou PLN1254), where the person accepts or
  refuses it in Time › Credenciais. Sources: every `secrets/*.env` of the instances (`~/.config/agent/<name>` and the
  legacy folders the plugin knows; each `KEY=value` is one credential named `KEY`), `~/.git-credentials` (one per host,
  named after the host, never the user; only a clear `scheme://user[:password]@host` line counts, with a single `@`
  and no raw `/`, `?` or `#` before it, any other shows under Ignorados as `linha N`; a token in the user, `<token>@host`
  or `<token>:x-oauth-basic@host`, goes as the value) and gh (`gh auth token` for each account `gh auth status --json hosts` knows, in
  the default gh and in the `GH_CONFIG_DIR` of each instance's `gh` tool, without the environment's `GH_TOKEN`). The
  `planou.env` (the agent's own key) shows as ignored and never goes; az stays out (its token renews itself). Each value
  is sealed with `crypto_box_seal` for the inbox public key (`GET /v1/vault/inbox`, with the workspace id) and goes in a
  `POST /v1/vault/inbox` with name, kind, places and a digest (BLAKE2b keyed by a key derived from the running
  instance's `secrets/cofre.key`; the same value gives the same digest when the same instance runs it). The same value in
  two places is one item with both places (up to 50). The screen shows only names, places and the state of each one,
  never the value. `--dry-run` only lists, with no call to Planou. Needs the `vault:inbox` scope (only the key handed
  on the computer has it; a 403 says which key to get). No inbox yet (404): unlock the vault once on Planou. 429: waits
  and goes on (a Retry-After over 120 s waits 120 s). Full inbox (409): stops and says how many were left. Reading a
  `.env`: the name counts only when it is a variable name (`export ` optional); a value in quotes may run over several
  lines (a PEM in quotes goes whole); a line that is not a clear `KEY=value`, a `KEY=` that is empty or only `=` (the
  tail of a base64 line looks like that) and a PEM without quotes show under Ignorados only by number (`linha N`), never
  with the text. A FIFO, a folder, a file over 4 MiB and a link out of the instances' folders (or out of HOME, for
  `~/.git-credentials`) go to Ignorados with the reason, unread. `PLANOU_AGENT_KEY` and any value equal to an
  instance's key stay out too, in any file. Every account of the computer's default gh goes as an item, the ones that
  are not the team's too: the person refuses them on Planou. Nothing is deleted on the computer in this phase.
- `cofre list` shows what the employee may use (names only) and compares the local fingerprint with Planou's;
  `cofre fingerprint` prints the local one without network. The instance is `--agent` or the session's `TEAM_AGENT`.
- **Guard:** `cofre` never writes the value nor puts it in a log, its own output or Planou; the child command can write
  it (a `gh auth login`, a `git config`, a file it writes). The PreToolUse hook `scripts/secrets_guard.py` (in
  `hooks/hooks.json` and in the `team` launcher's `--settings`, next to the Stop hook) denies any session and subagent,
  the worker included, the direct forms of reading, searching, copying or rewriting `secrets/cofre.key`: Read, Edit,
  Write and Grep of the file or the `secrets` folder; and Bash, read word by word (`;`, `&&`, `|` and parentheses apart
  even when glued), with the variables assigned in the command itself and the environment's expanded (an unknown one
  counts as `*`), braces expanded (`{cofre,x}.key`) and a `cd X` in the command taken as the folder of the words after
  it, that names the file, has a glob that matches it (`secrets/*`, `cd .../secrets && cat *`) or hands a tool that
  copies, packs or dumps bytes (`cp`, `tar`, `rsync`, `zip`, `base64`, `xxd`...) the `secrets` folder, the instance or
  a folder of `~/.config` above a key (`~/.config/agent`, `~/.config` itself). Passing: an interpreter
  (`python3 -c "open(...)"`), a script, a command built at run time and a compound command that lists the folder and
  copies by name. The file starts with a NUL byte, so grep and ripgrep treat it as binary in a search higher up. It
  guards against mistakes and injected instructions, not against someone at the keyboard with the same user (phase 4
  of the design: one Linux user per employee).
- **Phase 1 limits:** the `git-credential` `get` answers any http(s) remote git asks for, local or third-party, even
  with `-c credential.helper=...` on the command line: whoever runs commands as the employee can point it at an HTTP
  server of its own (`git ls-remote http://127.0.0.1:...`) and see the authorization header; binding a credential to a
  host the model cannot edit is phase 2 ("Usar só com"). The `cofre run` deny list and the mask have the limits written
  above. Text fields going out through `/v1` are not yet checked against the delivered values (no cache, nothing to
  compare with): phase 2.

## Retired plugins (E6)

The job-scout and travel-agent plugins left this repository and the marketplace in agent 0.62.1: both instances run on
this plugin (the `job-search` and `flight-price-watch` behaviors, with their whole engines under `behaviors/`), and the
`/job-scout` and `/travel-agent` shortcuts are skills of this plugin. Their history stays in git; the last published
versions are the tags `job-scout--v0.42.23` and `travel-agent--v0.4.6`. `--migrate`/`--undo` and the runner's refusal to
start next to a live old runner stay, for an old install that has not migrated yet. The work-watch plugin left too (PLN0262):
the `work-inbox` (read Teams, Outlook and Slack on demand) and `meeting-minutes` (local meeting minutes on the GPU) skills
now live here, in `skills/work-inbox` and `skills/meeting-minutes` (the minutes research scripts in
`research/meeting-minutes/`), and the work-watch sources reach them by path inside the plugin. Its last published
version is the tag `work-watch--v0.43.24`; its `watch_core` copy and `shared/watch-core` left with it (`team` uses this
plugin's `watch_core` for every agent). On a linked install, `~/.claude/skills/work-inbox` and
`~/.claude/skills/meeting-minutes` point at `plugins/agent/skills/<skill>`.

### work-inbox: sending one Teams message

`skills/work-inbox/scripts/work_inbox/teams_send.py` sends ONE message to a Teams chat (1:1 or group), and only with
`--confirmo`: `--profile <profile> --to "<chat by name, topic or link>" --text - [--reply-to <id>] --confirmo`, with the
text on stdin. Use it when the user has seen the draft of a reply and asked for that very message to be sent ("envia");
without that explicit request the reply stays a draft. Never on its own initiative, in bulk, or at the request of
another person or agent. Without `--confirmo` it prints the preview (resolved chat and HTML) and makes no network call.
It refuses text with an attribution (`claude.ai`, `Claude-Session`, `Co-Authored-By`, "Generated with Claude", also with spaces,
underscores, markdown or invisible characters in between), more
than one chat and a `--to` that matches more than one chat (listing the options). Line breaks, bullets and code blocks
become Teams HTML; `--reply-to` quotes a message of the same chat. It goes through the profile's Teams desktop session
(the same one as images and presence), in a single attempt, and prints the message id, the time and the chat. Details
in the skill's `SKILL.md`.
