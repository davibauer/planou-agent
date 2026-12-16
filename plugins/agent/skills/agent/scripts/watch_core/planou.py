"""Planou client: an agent reports its tasks to Planou and learns what the person did there.

Planou (app.planou.com) is the to-do app where the team's agents are employees. This module is the agent side of the
agent API (/v1): a small REST client, standard library only, that runs inside the heavy tick without the model.

  sync(items)        full-state upsert of the agent's task list (the same list that renders the Notion section);
                     whatever is missing from a batch is never deleted on the server
  heartbeat(phase)   sign of life (poll, tick, woke, working, turn_end, session_open, session_closed, session_restart), with the session
                     id and its Remote Control link when the runner found them (watch_core.transcript)
  poll()             events waiting for this agent (the person completed, reopened, changed, deleted, restored or
                     assigned a task, wrote to
                     the agent in the Conversa tab, handed a task to the agent's queue)
  progress()         the agent's work on a task of its queue: started, in_review (draft PR), done, blocked
  apply_events()     applies those events to the agent state through a callback, then acknowledges them; an event with
                     `changed` applies only those fields, and a local value that did not go up yet wins (resent)
  project_states()   the states of a project (GET /agent/projects/{key}/states), cached for an hour: a task may carry the
                     item's `project_state` (a state name of its project) next to `state` (its category)
  autonomy()         the project's autonomy (autonomous, semi_autonomous, manual), from the same cached answer

Ready or backlog (Planou 0.25.0): a new task without `ready_reason` is born in backlog. payload() sends the reason only
when the item mirrors something already happening at the source (the item's `ready_reason`, set by the source: a PR
waiting for review, a card in progress, a meeting booked...), when it has a due date, is in the plan of the day or waits
on someone, or when the agent marked it ready (`pronta CODE "motivo"`, cache/planou/ready.json: the user asked for it,
within the autonomy, nothing to decide, complete data). Under "minimum" the reason is a neutral one (no names, no
subject). A manual project never gets a reason. A task Planou keeps in backlog (the sync said so) goes without `state`
from then on, so the tick does not ask again on every run; in an autonomous project a reason takes it out. Warnings and
reasons of the sync go to cache/planou/warnings.log once per task, text and day. `pronta` on a task this agent already
synced also sends the mark right away (ready_now, a one-task sync): an instance with no sources has no full sync. On a
task the person created it marks nothing (the sync never touches those). An open decision goes up titled "Decidir: ..."
(also under minimum), Planou's mark of a person's decision: it never takes a slot nor leaves the backlog by itself.

Where things live (the agent passes its own root, e.g. ~/.config/job-scout):

  ~/.config/watch-core/config.json   "planou": {"enabled": true, "base_url": "https://app.planou.com/v1"}
  <agent config>                     "planou": {"project": "CAR", "confidentiality": "title", "publish": true,
                                                "drafts_in_planou": true}
  <root>/secrets/planou.env          PLANOU_AGENT_KEY=pl_ag_...   (0600; `key set` writes it from stdin)
  <root>/cache/planou/               state.json (pid, version and what was last sent per task code), health.json
                                     (last failure), open_asks.json (asks the tick keeps open, by the agent's ref)

Confidentiality (spec 9.6), applied here before anything leaves the machine: "minimum" sends a neutral title
(origin + id), "title" the short title, which may carry the source's subject (an e-mail's, for instance), never the
body nor the context (neutral like minimum when the item has no short title), "detail" the short title plus the
context of the asks. The draft text goes
up only with "drafts_in_planou": true (default true for job-scout, false for work-watch). The asks the session opens
from the command line follow the same rule (PLN0741, PLN0743, PLN0759): under "minimum" no free text of the session goes
up (the title of pergunta, decision, approval, alert and draft is neutral, options are "Opção A/B", an approval's verb
is "executar uma ação", a draft's recipient "destinatário omitido" and its text stays here, and the --reason of cancel
and result stays here); fixed labels go up (approval --type, alert --code and --severity, draft --channel). Only
`alert --literal-title` keeps a title the plugin writes itself: tick_stuck and runner_memory as written, a rollout
alert's fixed head.
A work-watch instance
without "live": true in its config is in test mode: nothing is sent.

Missing config or key means the module does nothing and never breaks the tick. A failure prints one
`AVISO (planou): ...` line; failures for more than 60 minutes print `FONTE QUEBRADA (planou)` instead, the line the
runners already know.
A 409 sync_conflict of the sync (a task changed at the same moment) is not a failure: it goes once more right away
and, losing again, waits for the next tick with only a line in warnings.log (SYNC_CONFLICT).

Light loop (spec 6.2): between heavy ticks the runner calls `poll --wait 50 --next-heavy EPOCH --poll-s 90` in a
continuous loop. With --wait the server holds the request until an event for this agent comes (a person's message right
when its 5 s undo window closes) or the time is up, so a message reaches the session in seconds; the call exits 0 when
the server honoured the wait (answer header Planou-Wait; poll again right away), 3 when it did not (a Planou without long
polling: the runner sleeps its short interval, 90 s, as before) and 4 on failure (the runner backs off, never wakes the
session). Without --wait it is the old short poll, exit always 0 (runners up to 0.26 call it that way). It
prints a `== PLANOU (n)` block only for answers and hand-overs never printed before, keeps the events in
cache/planou/inbox.json and never acknowledges: the heavy tick applies them to the state and acknowledges
(apply_events). `cursor-commit` marks the printed block as delivered once it is in tick.out.

Messages from the person (spec 6.4, event `user_message`): the heartbeat declares `"capabilities": ["user_message"]`
(CAPABILITIES, from the EVENTS registry). Only the light loop delivers them: `-- MENSAGEM do usuario pelo Planou (HH:MM):
<text>` in the `== PLANOU (n)` block (continuation lines indented), which wakes the session like a line typed in the
terminal. `cursor-commit` records the message_id as delivered (cache/planou/messages.json) and `ack-delivered`, which the
runner calls only after printing tick.out, acknowledges it, never past a task event the heavy tick has not applied yet
(the cursor is cumulative; PLN1224: an event acknowledged unapplied would be lost when the employee moves to another
computer), so a message after one waits for the heavy tick's ack. The same message_id again (at-least-once delivery) is
never printed twice, only acknowledged. The heavy tick never prints a message and never acknowledges past one not
delivered yet: it stops right before it and applies the rest on a later tick. Nothing mirrors the line to /agent/messages (the
runner's pump sends typed prompts only); a mirror would use source_key `planou:<message_id>`.

The agent's work queue (Planou "Fila do agente", event `task_queued_for_agent`): only an agent whose own config says
`"planou": {"task_queue": true}` declares the `task_queue` capability (and only work-watch-* and job-scout, whose runner
delivers events); without it Planou hands nothing out. Only an assignment puts a task in the queue (the person, or the
agent itself with `"assignee": "self"` in an autonomous project); the WIP limit (1) lives in Planou, on the agent's Fila
tab. The event is delivered like a person's message: the light loop prints
`-- FILA <pid>: <title> ...`, the runner acknowledges it only after printing tick.out and the heavy tick never
acknowledges past one not delivered yet (a task handed out and never seen would hold the only WIP slot). The whole
payload (description, origin, autonomy) stays in cache/planou/queue.json (`fila ver`). `task_dequeued` prints
`-- FILA SAIU <pid>: ...` and drops the task locally. The session reports its work with `fila started|in_review|done|
blocked` (POST /agent/tasks/{task_id}/progress); a 409 not_in_queue drops the task locally and prints `PARE: ...`.
`fila refinar [PID] --note TEXT` asks the person about the scope before starting: the agent's own task goes to the
project state "Em refinamento" with the question as an ask tied to it (it frees the slot; the answer brings the task back
to A fazer and to the queue); a task the person created goes `blocked` with the question as its note. A 409 not_in_queue
on a task in refinement means wait for the answer (`ESPERE: ...`), not stop.
The limit "Ao mesmo tempo" of the Fila tab is the agent's real limit of work: with the queue on, the heartbeat also
declares `task_release`, and Planou announces every task that enters the queue (`task_queued_for_agent` with
`released: false` = it waits, printed `-- FILA <pid>: ... NA FILA, nao comecar`) and sends `task_released` when its slot
comes (`-- FILA LIBERADA <pid>: ...`). Only a released task is started (`released` absent = an older Planou: released).
`fila ver` asks Planou (GET /agent/queue) and marks each task `liberada` or `na fila`; `fila started` on a task not
released gets 409 not_released and prints `ESPERE: ...`; 409 held_manual (project in Manual) prints `ESPERE: ...` too,
without waiting for the release.
Idle pull (Planou 0.42.0): in an autonomous project Planou itself fills a free slot from the backlog (`queued_by: "auto"`,
`reason: "vaga livre, projeto autonomo"`), with a task_changed `by: "auto"` that takes the task out of the backlog; the
agent never pulls by itself. The queue line shows the reason and it is a released task like any other (unclear scope:
`fila refinar`); the task_changed clears the local backlog flag, so the next sync sends the state again.
"Pedir ajuste" (Planou 0.38.0, event `task_changes_requested`): the person asks for an adjustment on a task in review
the agent did; the task goes back to the agent's queue and waits for a slot. The text is kept by task_id in
cache/planou/changes.json (the brief of the rework: same branch, same PR in `pr_url`) and the tick prints
`-- AJUSTE PEDIDO <PID>: <text>`; queue.json and, for the agent's own task, state.json take the event's version, state
and project state (the next sync neither conflicts nor puts the task back in review). The task_queued_for_agent or
task_released that hands it out again is rework, not a new task: `-- FILA LIBERADA <PID>: ... -> RETRABALHO` with the
text. Until then no progress goes up (`fila started|tempo|...` prints `ESPERE: ...`), and a 409 not_in_queue in that
interval is not a `PARE`. `fila ver` shows the text under `ajuste_pedido`; in_review, done or handoff answers it. An
event type this runner does not know, about one of its tasks and with `changed`, is applied as a task_changed.
Reviewer (Planou 0.43.0, PLN0139): the dev's handoff carries the PR, so the reviewer's task_queued_for_agent (and a
rework's task_released) comes with `pr_url`, printed on the queue line (`PR: <url>`) and kept in queue.json. The reviewer
sends the task back with `fila ajuste <PID> --text TEXT [--pr-url URL]` (POST /agent/tasks/{id}/request-changes): the
task returns to the dev's column and queue as rework and the reviewer's entry ends (done, no task_dequeued), so it is
dropped locally (`DEVOLVIDA: ...`). The dev gets task_changes_requested with `requested_by.kind: "agent"` and
`comment_id: null` (the text is no comment): the line says who asked (`-- AJUSTE PEDIDO <PID> (<role> <name>): ...` or
`(pessoa)`). Since Planou 0.49.0 (PLN0164) the event carries `requested_by_role` (the Funcao of the agent that asked,
null for the person) and `requested_in` ({id, name} of the column where it was asked); the line uses the role, else the
column name, else `revisor` (an older Planou). In a dev -> review -> QA flow the QA's ask goes straight back to the dev
(`to: "author"`, the server's default); `fila ajuste --to previous` sends it to whoever passed the task to the current
column (the old behavior). 409 no_previous_owner (the task did not come by another agent's handoff) prints
`SEM DEV: ...`: the reviewer falls back to `fila blocked`.
Time and cost of a queue task (Planou 0.26.0): `fila started <PID> --estimate-h H` sends the estimate and marks the task
as the current one (current_task, cache/planou/current_task.jsonl): from then on the session's cost turns and its
workers' (watch_core.turns, `task` and `subagent`) go to Planou tied to it, and Planou shows the measured completed time
and the task's cost. `fila tempo <PID> --remaining-h H` updates what is left on every step (it resends the current
state); `done` sends remaining 0. in_review, blocked, done, a 409 not_in_queue and `-- FILA SAIU` close the marker.
Handoff (Planou 0.27.0, owners of columns): when the agent owns a column with a next state in the task's project
(GET /agent/projects/{key}/states, `owner.is_me` and `next_state`, read fresh), `fila done` sends `handoff` instead: the
task goes to the next column and to its owner (`PASSOU: ...`), and a 409 no_next_state falls back to done. `fila handoff`
asks for it explicitly, without the fallback. `fila done --final` (PLN1199) concludes at once instead, when the delivery
is over: with a PR only once `gh pr view` says MERGED (else it refuses, before any call); without one (a batch release,
after the deploy) it goes, with an AVISO when the task did not come by a handoff.
One instance, the whole cycle (PLN0281, Planou 0.76.0 PLN0286): when the next column is this same agent's (dev, then
review or QA), Planou queues the task to it again with `handed_off_by` naming this agent and the note (the branch), like
between agents. Nothing is kept locally (except under "minimum", where the note never goes up: the branch of a
handoff to itself stays in data/planou_own_branches.json, see keep_own_branch): own_handoff() reads it from the entry (the name against the configured one and
GET /agent/whoami), the queue line says `passada por voce mesmo ...` and sends the review or QA to a NEW worker (never
the one that delivered), `fila ver` shows `mesma_instancia`. `fila ajuste` on such a task answers 200 like between
agents (`DEVOLVIDA`, back to this agent's dev column); the `-- AJUSTE PEDIDO <PID>` that follows (`requested_by` is this
agent, or the person in its review column) waits for the slot like any ask, comes back as `-> RETRABALHO (ajuste
pedido)` and is delivered with `fila handoff` (an in_review to a next column of the same owner is no handoff), so the
review comes again to a new worker. `fila done` of such a task warns (stderr, not a refusal) when no worker of role
review (`fila worker-start --role review`, the code review) or other (the QA) was opened for it after it reached the column.
Owner by role (Planou PLN0284): a column may be owned by a role (`owner_role` in the project's states) instead of an
agent. The heartbeat declares the agent's `roles` with the capabilities: the roles of its behaviors (ROLE_OF_BEHAVIOR:
delegate-to-worker dev, code-review code-review, qa qa, batch-release release) or "planou.roles" of its config, which replaces
them (`[]` clears); a Planou that refuses the field (400/422 naming `roles`) gets the same heartbeat again without them
at once, and without them for a day (cache/planou/roles_sent.json, roles.log). A column of one of its roles counts as
its own for `fila done` (handoff). A handoff answer without `assignee` means nobody with the role was free: the task
waits in the column and goes to the first agent with the role that has a slot (`ESPERANDO PAPEL: ...`, never
"concluida"). When the agent is the only one with the role, Planou hands the task back to it (assignee is this agent,
by GET /agent/whoami): the PLN0281 rule above applies (a NEW worker). A task that waited for a role and came back to
this agent has no `handed_off_by` (Planou keeps it only between different agents): it counts as its own review or QA
when it came by the column into a review or QA column of its own, and `fila ajuste` there answers `SEM DEV`.
The Prazo (`deadline`) goes in the sync when the source states one (watch_core.deadlines): absent keeps Planou's.
Worker deliveries (Planou "Entregas", PLN0045): `fila worker <PID> --role dev|integrator --tokens N --steps N
--duration-ms N --result feito|parcial|falhou [--model M]` reports a worker (subagent) that came back, with the usage the
session got (subagent tokens, tool uses, duration): POST /agent/tasks/{id}/deliveries, for any task of the agent (not
only the queue). The key is derived from the values, so running the same command again is `unchanged`. A 404 without an
error body is an older Planou without the route: a warning, not an error (exit 0). `--phases-from <output_file of the
Agent tool, or the agent id>` also sends where the worker's time went (`phases`, seconds per phase, PLN0261), measured
from the subagent's transcript by watch_core.phases; a transcript not found or unreadable is a warning and the delivery
goes without phases. The phases stay out of the derived key, so a repeat with them is still `unchanged`. The same
transcript gives the worker's usage per model (`usage`, PLN0101: input, output, cache writes and reads, once per message
id), so Planou shows the delivery's real API price; it also stays out of the key, and an older Planou ignores the field.
Comment with @ (Planou PLN0240, event `task_comment_mentioned`): a person calls the agent with @name in a task comment,
on its own task or on any task of the workspace. Planou sends the event only to an agent that declares the
`task_comment` capability (declared by every agent of this plugin with Planou on, AGENT_ONLY), so it is delivered like a
person's message (`deliver`: acknowledged only after the runner printed it, never acknowledged unread):
`-- COMENTARIO <pid> de <author> (HH:MM): <text>` with an indented line that tells the session how to answer. The
session answers by comment, `comentario PID --text - [--reply-to COMMENT_ID]` (POST /agent/tasks/{id}/comments), and
reads the thread with `comentario PID --ver` (GET); answering is not taking the task. 403 not_your_task: the task is
not the agent's and nobody called it there.
Workers in progress (Planou "Workers agora", PLN0220): `fila worker-start <PID> [--task PID2 ...] --role
dev|integrator|review|other --label TEXT` registers a worker right after the session starts it (POST /agent/workers) and prints
its key (kept in cache/planou/workers.json); `fila worker` with the same key (`--key`, or the one open here for the task
and role) closes it with the delivery; `worker end KEY --result ...` closes one without a delivery (no task, role review or other);
`worker ping KEY [--label ...]` is the PATCH (sign of life). The heavy tick of a new session closes the ones left open by
a session that died without session_closed (`-- WORKER INTERROMPIDO`).

Asks ("Precisa de você"): request_decision, request_approval, submit_draft, raise_alert, cancel_ask, report_result. In
this phase an approval only records the person's OK: nothing is sent because of it. reconcile_asks(desired) keeps the
asks that come from the agent state (decisions, what the agent needs) in step with it: opens the missing ones, withdraws
the ones that no longer apply and never reopens one the person already answered.

CLI (the agent's config is read from its own folder; without a "planou" block nothing is sent):
  python3 -m watch_core.planou --agent job-scout key set | status | active |
      heartbeat PHASE [--next-heavy EPOCH] [--session-id ID] |
      poll [--next-heavy EPOCH] [--poll-s 90] [--wait 50] | moved [--unconfirmed] (exit 1: not moved off this computer) | cursor-commit | ack-delivered | events | ack SEQ | tarefa [PID | -] |
      fila ver | fila started|in_review|done|blocked|handoff [PID] [--pr-url URL] [--no-code] [--final] [--note TEXT|-] [--ask-first ACTION[,ACTION]] [--estimate-h H] [--remaining-h H] [--pr-checks passed|failed|running] [--self-review TEXT|-] [--changes ARQ [--repo DIR] [--base REF] [--head REF]] |
      fila tempo [PID] --remaining-h H [--estimate-h H] | fila refinar [PID] --note TEXT|- |
      fila worker PID --role dev|integrator --tokens N --steps N --duration-ms N --result feito|parcial|falhou [--model M] [--key K] [--phases-from ARQ] |
      fila worker-start PID [--task PID2 ...] --role dev|integrator|review|other --label TEXT |
      worker start [PID ...] --role R --label TEXT | worker ping KEY [--label TEXT] [--task PID ...] |
      worker end KEY --result feito|parcial|falhou | worker ver |
      pronta CODE|PID "motivo" [--self] | pronta CODE|PID - | autonomia |
      draft --channel linkedin --to "..." --title "..." --text - [--task m12] [--context ...] [--ref ...] |
      approval --type send_application --verb "enviar a candidatura" --title "..." [--task a44] [--ref ...] |
      decision --title "..." [--option "A=..." --option "B=..." [--recommended A]] [--no-free-text] | alert --title "..." |
      pergunta --title "Quer que eu ...?" [--option "A=..." --option "B=..." --recommended A] [--auto] [--task a12] [--context ...] [--ref ...] |
      cancel CODE [--reason ...] | result CODE executed|failed [--reason ...] |
      comentario PID --text - [--reply-to COMMENT_ID] | comentario PID --ver |
      referencia ver [--project P] | referencia nova --name N [--url URL] [--why TEXT|-] [--project P] |
      objetivo [--project P] |
      tools | anexo CODE SOURCE_KEY FILE [--name NAME] | attach TASK FILE [--name NAME] |
      sugestao --title "..." --what "..." --expected "..." --example "..." [--subject "..."] [--priority P1..P4]

`status` (PLN0077) also shows what the next heartbeat declares ("heartbeat": the capabilities, and how many tools and
link rules are saved to go with it) and, with the queue on, the limit "Ao mesmo tempo" as Planou has it ("queue": wip and
busy from GET /agent/queue, the same numbers as `fila ver`; source "cache" and nulls when Planou does not answer).

Suggestions (PLN0007, watch_core.suggestions): `sugestao` leaves a suggestion about a limit or a defect of Planou or of
the plugins in the inbox of the planou instance (planou-dev on a machine not yet renamed; no Planou key needed; 3 per
agent per day; client data refused); planou turns it into a backlog task of the Planou project reported by this agent.

Tools (Planou "Ferramentas do agente"): the heavy tick calls set_tools(list) with one entry per source (source_tools
builds them from the config, the broken sources of the state and how to fix each one); the list waits in
cache/planou/tools.json and goes with the next heartbeat of any phase when it changed or an hour went by (a list older than
3 h is not sent: the heavy tick stopped and Planou shows it stale). `last_error`, `label` and `fix` are cleaned with the
same patterns Planou uses to refuse a credential; a credential goes only as its type and a known expiry. A 422
(secret_refused, invalid_tools) is logged in cache/planou/tools.log with the field paths and the same list is not sent
again until it changes; the sign of life counted anyway. Failure and expiry alerts are Planou's (tool_failing,
tool_expiring): the agent raises none.

Autolinks (Planou "Links automáticos do agente", the Planou version that brings "links"): the heavy tick calls set_links(rules) with the instance's link
rules ([{pattern, url, label?}]: a regex with 1 to 3 groups, an http(s) url with {1}..{3}); they wait in
cache/planou/links.json and go with the next heartbeat when they changed or a day went by, in the "links" field (an older
Planou ignores it). Planou then turns the ids the agent writes into links on its screens. A 422 invalid_links is logged in
cache/planou/links.log with the field paths and the same rules are not sent again until they change.

Role (Planou "Papel do agente"): the agent plugin's heavy tick calls set_docs(manifest) with the files its session reads,
in order (core SKILL.md, instructions.md, CONTEXT.md, each behavior on), each with size, sha256 and date; instructions.md
and CONTEXT.md go editable with their content, next to the catalog of behaviors the agent can turn on. The person's edit
comes back as `agent_docs_changed`: apply_events hands it to the handler of set_docs_handler() (the agent plugin's
role_edit.py writes, validates, rolls back) before it acknowledges the cursor, and docs_ack() answers
POST /v1/agent/docs/ack (applied with the sha256, or refused with the reason). Each behavior with reference cases carries
"evals", the result of `agent.py <instance> --evals --json` for it (cases, passed, failures, results, problems, the sha256
of the BEHAVIOR.md and ran_at; Planou 0.49 or later). The manifest waits in cache/planou/docs.json and goes with the next
heartbeat when it changed (ran_at does not count) or a day went by. A 422 invalid_docs / secret_refused on it is logged in
cache/planou/docs.log with the field paths and the same manifest is not sent again until it changes.

Attachments (Planou "Anexos da tarefa"): attach(code, source_key, path|data, name) sends a file to the agent's task in
multipart, only when its sha256 or name changed (cache/planou/attachments.json); 404 (task not synced yet) is retried on a
later tick; nothing is sent under "minimum". The task may be a code of the agent's sync, its pid or a task of the queue.
An attachment the person deleted in Planou comes back as 202 `result: ignored` (PLN0175): the key is marked ignored in
the cache and that key of that task is never sent again, even when the file changes.
Files of a task (PLN0052): every local file the agent produces for a task, or that its text cites, goes as an attachment.
attach_file(task, path) (CLI `attach TASK FILE`) sends it under `file:<name>` and registers it in
cache/planou/attach_files.json, so the tick retries it and sends each new version (flush_attachments, from the sync and
the tick heartbeat). The sync attaches the files a task description cites (never a video: that goes only by an
explicit `attach`, it may be a meeting recording) and sends the description with
"[ver anexo: <name>]" in place of the local path; a `fila` note does the same, and `fila started` attaches the files the
queue task's description cites. Only what passes attachable() goes: a type Planou accepts, 1 byte to the limit of its
type (50 MB for a video, .webm or .mp4; 10 MB for the rest; a 413 too_large is final until the file changes), outside
secrets/, .ssh, caches and git, no credential-looking name, no credential in a text file.

Allocation (Planou 0.63.0, PLN0227/PLN0234): an employee creates tasks only in the projects it is allocated to. Before the
sync, allocation() reads GET /v1/agent/projects (default_project and the allocated keys), cached 5 min in
cache/planou/projects.json (a failure, an older Planou without the route or an empty list is cached as unknown: nothing
is filtered, as before). A new item (no pid known here) of a project not allocated stays out of the batch, and
`AVISO (planou): projeto X não alocado: aloque o funcionário no Planou` goes to the tick output once per project and day
(cache/planou/not_allocated_seen.json, also in warnings.log). A task Planou already has goes in any project (updates are
allowed). A new item without a project goes to the configured project, else to Planou's default_project, never to a
fixed one (the work-watch `sigla` is no longer a fallback). When Planou still answers 403 project_not_allocated (the
cache was stale), the same batch goes once more without the `fields.source_keys` it named, the cache is dropped and the
projects of `fields.projects` are warned; a second refusal is a normal failure, never a loop.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import behavior_names
from . import column_roles
from . import config
from . import deadlines as _deadlines
from . import delivery_changes
from . import fileio
from . import pace
from . import procgroup

VERSION = '0.26.0'
TIMEOUT_S = 10
MAX_WAIT_S = 55                            # long poll: the server caps it there (Cloudflare cuts a request at ~100 s)
WAIT_HEADER = 'Planou-Wait'                # sent only by a server that honoured ?wait= (an older one ignores it)
POLL_LONG, POLL_SHORT, POLL_FAILED = 0, 3, 4   # exit codes of `poll --wait`
BROKEN_AFTER = timedelta(minutes=60)
CLOSED_WINDOW = timedelta(days=2)          # closed older than this: sent only while Planou still has it open (the server does not create it)
# session_restart (PLN0297): the window loop closed the session on purpose and opens the next one right away (daily
# rotation, new version); Planou keeps the employee up and its workers open. A Planou that does not know the phase yet
# (422) gets session_closed instead.
PHASES = ('poll', 'tick', 'woke', 'working', 'turn_end', 'session_open', 'session_closed', 'session_restart')
# Why a session closed (PLN1305), for Planou to tell a stop on purpose from a fall: today a session_closed with an empty
# queue raises nothing. stopped: `runner.sh <inst> stop` and no start after it; paused / removed / moved: the
# provisioner's marker (~/.config/team/<inst>.restart: "pausado", "removido", "saiu deste computador"); exited: claude
# left with code 0 (/exit); window_closed: the employee's window closed, or Ctrl+C in its countdown; crash: claude left
# with an error code (the window loop gives up after 5 in 10 min); unknown: the runner saw the session process vanish or
# got a signal (a closed terminal, a shutdown and a kill look alike from here, so never "crash"). The two launchers read
# an exit by signal apart: `team` alone calls it unknown, while the employee's window calls its 5th non-zero exit in
# 10 min a crash whatever the code, signals included (5 falls in a row are a crash enough).
CLOSE_REASONS = ('stopped', 'paused', 'removed', 'moved', 'exited', 'window_closed', 'crash', 'unknown')
CLOSE_REASON_FIELD = 'close_reason'

# Status labels produced by watch_core.tasks (data values of the task engine) -> Planou state and resolution.
STATE_OF = {
    'A fazer': ('todo', None), 'Fazendo': ('in_progress', None), 'Aguardando': ('waiting', None),
    'Impedimento': ('blocked', None), 'Decisão': ('todo', None),
    'Feito': ('closed', 'done'), 'Sem ação': ('closed', 'no_action'), 'Descartada': ('closed', 'discarded'),
}
# Planou events -> the status label the agent's "box ticked" handler understands.
STATUS_OF_RESOLUTION = {'done': 'Feito', 'no_action': 'Sem ação', 'discarded': 'Descartada'}
# A reopened task goes back to the state Planou says (PLN0554: Em andamento, Aguardando, Impedida...), not always to A fazer.
# No state in the payload (older Planou), backlog or anything else: A fazer, as before.
REOPEN_LABEL_OF = {'todo': 'A fazer', 'in_progress': 'Fazendo', 'waiting': 'Aguardando', 'blocked': 'Impedimento'}
REOPEN_LABELS = tuple(REOPEN_LABEL_OF.values())

_S = {'agent': None, 'instance': None, 'root': None, 'project': None, 'confidentiality': 'title', 'local_confidentiality': 'title',
      'publish': True, 'live': True,
      'base_url': None, 'plugin_version': None, 'drafts_text': True, 'warnings': [], 'cited': {}}


# 409 held_manual (Planou PLN0588): the project is Manual, so a person has to pass the task on; no -- FILA LIBERADA comes.
# An older Planou never sends the code: it falls into the generic warning.
HELD_MANUAL_MSG = 'o projeto da tarefa esta em Manual: a pessoa tem de passar a tarefa; nao espere -- FILA LIBERADA'

# 409 sync_conflict (Planou PLN0700): a task of the batch changed at the same moment and the server already ran the batch
# twice. Passing: the batch goes once more right away (_post_sync); losing again, the next tick sends it again, so it is
# never a failure of the source (no failing_since, no FONTE QUEBRADA), only a line in warnings.log.
SYNC_CONFLICT = 'sync_conflict'

def _sync_conflict(e):
    """True for the passing 409 sync_conflict of POST /agent/sync (the one place that says what it looks like)."""
    return isinstance(e, PlanouError) and e.status == 409 and e.code == SYNC_CONFLICT

class PlanouError(Exception):
    def __init__(self, status, code, message, fields=None):
        super().__init__(f'{status} {code}: {message}')
        self.status, self.code, self.message = status, code, message
        self.fields = list(fields or ())          # the paths the server named (never the values)
        self.detail = dict(fields) if isinstance(fields, dict) else {}   # {path: [values]} (project_not_allocated)


# ---------------------------------------------------------------- configuration

def _plugin_manifest(start=None):
    """The first `.claude-plugin/plugin.json` above the real path of `start` (this file by default), as a dict; {} when
    there is none (the shared source belongs to no plugin) or it cannot be read. A skill installed as a symlink resolves
    to the plugin folder."""
    d = os.path.dirname(os.path.realpath(start or __file__))
    for _ in range(8):
        f = os.path.join(d, '.claude-plugin', 'plugin.json')
        if os.path.isfile(f):
            try:
                m = json.load(open(f))
            except (OSError, ValueError):
                return {}
            return m if isinstance(m, dict) else {}
        up = os.path.dirname(d)
        if up == d: break
        d = up
    return {}


def find_plugin_version(start=None):
    """Version of the plugin this copy of watch_core ships in. None for the shared source, which belongs to no plugin."""
    v = _plugin_manifest(start).get('version')
    return str(v) if v else None


def find_plugin_name(start=None):
    """Name of the plugin this copy of watch_core ships in; 'watch-core' for the shared source."""
    n = _plugin_manifest(start).get('name')
    return str(n) if n else 'watch-core'


def user_agent(plugin=None):
    """User-Agent of every call to the Planou: `planou-agent/<watch_core version> (+<plugin>)`. The Cloudflare in front
    of app.planou.com answers 403 "error code: 1010" to urllib's default (Python-urllib/3.x)."""
    return f'planou-agent/{VERSION} (+{plugin or _own_name()})'


# Strictest first. Planou's agent screen is the ceiling (PLN0611): `_S['confidentiality']` is the strictest of the level in
# the agent's config (`local_confidentiality`) and the one the last heartbeat answered, kept in cache/planou. The config
# file is never written; an older Planou answers no level and the config alone counts.
CONFIDENTIALITY = ('minimum', 'title', 'detail')
CONFIDENTIALITY_FILE = 'confidentiality.json'


def strictest(*levels):
    """The strictest of the known levels, None when none is known."""
    known = [x for x in levels if x in CONFIDENTIALITY]
    return min(known, key=CONFIDENTIALITY.index) if known else None


def server_confidentiality(root):
    """The level Planou last answered for the instance in `root`, None when it never did."""
    try:
        with open(os.path.join(root, 'cache', 'planou', CONFIDENTIALITY_FILE)) as f:
            level = json.load(f).get('server')
    except (OSError, TypeError, ValueError, AttributeError):
        return None
    return level if level in CONFIDENTIALITY else None


def in_effect(root, local):
    """The level in force for the instance in `root`, whose config says `local`: for whoever reads the config directly."""
    return strictest(local, server_confidentiality(root)) or local


def confidentiality_from(res, phase, now=None):
    """Takes the level of a heartbeat answer, in force right away and for the next configure(). A level that differs from
    the config gives one AVISO per instance and pair of levels, on a `tick` only: the other phases may drop what they
    return (turns.py does), and a warning marked as seen there would never reach the person."""
    server = res.get('confidentiality') if isinstance(res, dict) else None
    if server not in CONFIDENTIALITY: return []
    local = _S['local_confidentiality']
    _S['confidentiality'] = strictest(local, server)
    line = None
    with _locked(CONFIDENTIALITY_FILE):
        seen = _load(CONFIDENTIALITY_FILE, {})
        if not isinstance(seen, dict): seen = {}
        pair = f'{local}>{server}' if local != server else None
        warned = seen.get('warned') if pair else None
        if pair and pair != warned and phase == 'tick':
            warned = pair
            line = (f'AVISO (planou): confidencialidade diverge: config "{local}", ficha do Planou "{server}"; '
                    f'vale "{_S["confidentiality"]}", o mais restrito. Ajuste um dos dois para alinhar.')
        state = {'server': server, 'warned': warned}
        if state != seen: _save(CONFIDENTIALITY_FILE, state)
    if not line: return []
    _log('warnings.log', line, now or datetime.now(timezone.utc))
    return [line]


def configure(agent, root, project=None, confidentiality='title', publish=True, live=True, base_url=None, plugin_version=None,
              drafts_text=True, instance=None):
    """Called once per tick by the plugin. `publish=False` turns this agent off; `live=False` (test mode) sends nothing;
    `drafts_text=False` keeps the text of the drafts on this machine (the ask goes up without it). Without
    `plugin_version`, the version of the plugin this copy ships in (the runner, the CLI and job-scout pass none).
    `agent` is the name in Planou (sync, source keys, idempotency keys, whoami fallback); `instance` the local instance
    when it differs ("planou.agent" in its config, PLN0282), used only for what is read on this machine.
    `confidentiality` is the config's: the level in force may be stricter (PLN0611)."""
    root, local = os.path.expanduser(root), confidentiality or 'title'
    _S.update(agent=agent, instance=instance or agent, root=root, project=project, confidentiality=in_effect(root, local), local_confidentiality=local,
              publish=publish is not False, live=live is not False,
              base_url=(base_url or config.get('planou.base_url') or '').rstrip('/') or None,
              plugin_version=plugin_version or _own_version(), drafts_text=drafts_text is not False)


_VERSION_CACHE = []


def _own_version():
    if not _VERSION_CACHE: _VERSION_CACHE.append(find_plugin_version())
    return _VERSION_CACHE[0]


_COPY_CACHE = []


def plugin_copy(start=None):
    """(kind, path) of the copy of the plugin this watch_core runs from, for the heartbeat (PLN0332): 'snapshot' under
    the rollout cache (~/.cache/team/plugins), 'clone' inside a git checkout (the path is the repo root; the search
    stops below the home folder), 'installed' under the folder with `.planou-install` and no `.git` (install.sh, the
    same rule as the provisioner), 'other' otherwise (the plugin folder). The home prefix becomes `~`. (None, None) for the shared source, which belongs to no plugin."""
    d = os.path.dirname(os.path.realpath(start or __file__))
    plugin = None
    for _ in range(8):
        if os.path.isfile(os.path.join(d, '.claude-plugin', 'plugin.json')):
            plugin = d
            break
        up = os.path.dirname(d)
        if up == d: break
        d = up
    if not plugin: return None, None
    home = os.path.realpath(os.path.expanduser('~'))

    def short(p):
        return '~' + p[len(home):] if p == home or p.startswith(home + os.sep) else p

    cache = os.path.realpath(os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.join(home, '.cache'), 'team', 'plugins'))
    if plugin.startswith(cache + os.sep): return 'snapshot', short(plugin)
    d = plugin
    for _ in range(8):
        if d == home: break                    # a dotfiles repo at ~/.git would turn the command into `git -C ~ pull`
        if os.path.exists(os.path.join(d, '.git')): return 'clone', short(d)
        if os.path.exists(os.path.join(d, '.planou-install')): return 'installed', short(d)   # the provisioner's rule: marker, no .git
        up = os.path.dirname(d)
        if up == d: break
        d = up
    return 'other', short(plugin)


def _own_copy():
    if not _COPY_CACHE: _COPY_CACHE.append(plugin_copy())
    return _COPY_CACHE[0]


_SELF_UPDATE = []                    # [(monotonic time, plugin dir, value)] of the last answer
SELF_UPDATE_EVERY_S = 600


def _plugin_dir(start=None):
    d = os.path.dirname(os.path.realpath(start or __file__))
    for _ in range(8):
        if os.path.isfile(os.path.join(d, '.claude-plugin', 'plugin.json')): return d
        up = os.path.dirname(d)
        if up == d: break
        d = up
    return None


def self_update(kind, phase, start=None):
    """plugin_self_update for the heartbeat (PLN0353): 'auto' when the provisioner updates this copy by itself, else
    why not; the rule is the provisioner's own (watch_core.self_update). None (the field is left out, Planou keeps what
    it had) on the light poll, for a snapshot (the rollout canary decides) and when git does not answer. Read at most
    every SELF_UPDATE_EVERY_S in a long process."""
    if phase == 'poll' or kind in (None, 'snapshot'): return None
    from . import self_update as su
    plugin = _plugin_dir(start)
    now = time.monotonic()
    if _SELF_UPDATE and _SELF_UPDATE[0][1] == plugin and now - _SELF_UPDATE[0][0] < SELF_UPDATE_EVERY_S:
        return _SELF_UPDATE[0][2]
    try:
        value = su.report(plugin)
    except Exception:                    # never let it break the heartbeat
        value = None
    _SELF_UPDATE[:] = [(now, plugin, value)]
    return value


_NAME_CACHE = []


def _own_name():
    if not _NAME_CACHE: _NAME_CACHE.append(find_plugin_name())
    return _NAME_CACHE[0]


def name():
    """The name of this agent in Planou (after configure): "planou.agent" of the instance, else the instance name."""
    return _S['agent']


def _key_file():
    return os.path.join(_S['root'], 'secrets', 'planou.env')


def _cache_dir():
    return os.path.join(_S['root'], 'cache', 'planou')


def _key():
    try:
        with open(_key_file()) as f:
            for line in f:
                line = line.strip()
                if line.startswith('PLANOU_AGENT_KEY='):
                    return line.split('=', 1)[1].strip().strip('"\'') or None
    except OSError:
        return None
    return None


def active():
    """True when watch_core has Planou enabled, this agent publishes, it is live, and a key and a base URL exist."""
    if not _S['agent'] or not _S['root']: return False
    if not config.get('planou.enabled'): return False
    if config.get('planou.publish.planou') is False: return False
    return bool(_S['publish'] and _S['live'] and _S['base_url'] and _key())


# ---------------------------------------------------------------- HTTP

def _request(method, path, body=None, timeout=None, headers=None, raw=None, content_type=None, binary=False):
    """(status, json). `headers`, a dict, receives the response headers (the long poll reads Planou-Wait). `raw` (bytes)
    with its `content_type` goes instead of a JSON body (the multipart of an attachment). `binary`: (status, bytes) of a
    file (the content of an attachment); an error still comes as JSON."""
    url = _S['base_url'] + path
    data = raw if raw is not None else None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        'Authorization': f'Bearer {_key()}',
        'Content-Type': content_type or 'application/json',
        'Accept': '*/*' if binary else 'application/json',
        'User-Agent': user_agent(),
        'X-Planou-Client': f'watch_core/{VERSION} {_S["agent"]}/{_S["plugin_version"] or "?"}',
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT_S) as r:
            raw = r.read()
            if headers is not None: headers.update({k.lower(): v for k, v in r.headers.items()})
            if binary: return r.status, raw
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        try:
            err = (json.loads(e.read() or b'{}') or {}).get('error') or {}
        except ValueError:
            err = {}
        fields = err.get('fields') if isinstance(err.get('fields'), dict) else {}
        raise PlanouError(e.code, err.get('code') or 'http', err.get('message') or e.reason, fields) from None


def _load(name, default):
    try:
        with open(os.path.join(_cache_dir(), name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name, value):
    # a unique temporary file: the runner and the CLI may save the same file at the same moment
    fileio.write_json(os.path.join(_cache_dir(), name), value, ensure_ascii=False, indent=1)


def _locked(name):
    """Exclusive lock (cross-process, reentrant) for a load, change, save of cache/planou/<name> (queue.json,
    state.json). Order when both are held: state.json first, then queue.json."""
    return fileio.locked(os.path.join(_cache_dir(), name))


def _holding(name):
    return fileio.holding(lambda: os.path.join(_cache_dir(), name))


def _ok():
    h = _load('health.json', {})
    if h.get('failing_since'): _save('health.json', {})


def _failed(err, now=None):
    """Records the failure and returns the line for the tick output."""
    now = now or datetime.now(timezone.utc)
    h = _load('health.json', {})
    since = h.get('failing_since') or now.isoformat()
    _save('health.json', {'failing_since': since, 'last_error': str(err)[:300]})
    if now - datetime.fromisoformat(since) > BROKEN_AFTER:
        return f'FONTE QUEBRADA (planou): {err}'
    return f'AVISO (planou): {err}'


def _call(method, path, body=None, **kw):
    """(status, json) or raises PlanouError; network problems become PlanouError too."""
    try:
        return _request(method, path, body, **kw)
    except PlanouError:
        raise
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
        raise PlanouError(0, 'network', str(getattr(e, 'reason', e))) from None


# ---------------------------------------------------------------- sync

def _date(v):
    if not v: return None
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        return None


def _completed_at(v):
    """completed_at for the sync: the real instant (ISO 8601 with its offset) when the agent knows the time (it closed
    the task itself, or the origin gave it: PR merged_at, issue closed); a bare date (aaaa-mm-dd) is still sent as that
    day at 12:00Z, as before."""
    d = _date(v)
    if not d: return None
    s = str(v).strip()
    t = _date_time(s) if len(s) > 10 else None
    return t.isoformat() if t else d + 'T12:00:00Z'


def _priority(prio, due, today):
    """Spec table: prio 0 and 1 -> 1; 2 -> 2 when due today, else 3; 3 or more -> 4."""
    p = 3 if prio is None else int(prio)
    if p <= 1: return 1
    if p == 2: return 2 if due == today else 3
    return 4


# Planou's mark of a person's decision (BacklogPull.cs, PersonDecisions): a title starting with "Decidir:" (case ignored,
# the colon counts) never takes a slot and is never pulled from the backlog
DECISION_PREFIX = 'Decidir: '
_DECISION_HEAD = re.compile(r'^\s*(decidir|decide)\b\s*:?\s*', re.I)


def _neutral_task_title(code, it):
    """Origin + id, no third-party text: the title of a task under minimum, and under title when the item has no short one."""
    return f'{(it.get("origem") or "Tarefa").capitalize()} {it.get("uid") or code}'


def _title(code, it):
    """minimum: origin + id, no third-party text; title: the short title of the daily page (`curto`, which the source
    or the agent writes and may carry the source's subject, an e-mail's for instance: under title the title goes up,
    never the body nor the context), and without it the same neutral title as minimum, never the full `titulo`
    (PLN0743); detail: the short title, else the full one. An open decision
    ("Decisão") always goes as "Decidir: ...", also under minimum and in an English instance ("Decide: ..."), so Planou
    never hands it to an agent's slot."""
    conf = _S['confidentiality']
    short = str(it.get('curto') or '').strip()
    if conf == 'minimum':
        t = _neutral_task_title(code, it)
    elif conf == 'detail':
        t = (short or str(it.get('titulo') or '').strip() or code).strip()
    else:
        t = short or _neutral_task_title(code, it)
    if it.get('status') == 'Decisão' and not t.lower().startswith(DECISION_PREFIX.strip().lower()):
        t = DECISION_PREFIX + (_DECISION_HEAD.sub('', t) or t)
    return t[:200]


# origin of a task: the item's "origem" (the source of a pending item, 'ação', 'extra', ...) -> Planou origin type
ORIGIN_TYPE = {'slack': 'slack', 'teams': 'teams', 'chat': 'chat', 'google_chat': 'chat', 'email': 'email', 'gmail': 'email',
               'outlook_email': 'email', 'reuniao': 'meeting', 'gravacoes': 'meeting', 'calendar': 'calendar',
               'google_calendar': 'calendar', 'outlook_calendar': 'calendar', 'jira': 'jira', 'ado': 'ado',
               'ado_workitems': 'ado', 'ado_prs': 'ado', 'pipelines': 'pipeline', 'ado_pipelines': 'pipeline',
               'github': 'github', 'gitlab': 'gitlab', 'ação': 'daily', 'linkedin': 'linkedin', 'mensagens': 'linkedin'}
ORIGIN_NAME = {'slack': 'Slack', 'teams': 'Teams', 'chat': 'Google Chat', 'email': 'E-mail', 'meeting': 'Ata', 'calendar': 'Convite',
               'jira': 'Jira', 'ado': 'Azure DevOps', 'github': 'GitHub', 'gitlab': 'GitLab', 'pipeline': 'Pipeline',
               'daily': 'Página do dia', 'linkedin': 'LinkedIn', 'job_board': 'Site de vagas', 'other': 'Origem'}


def when_label(iso):
    """'28/09 09:40' in local time, or ''."""
    if not iso: return ''
    try:
        d = datetime.fromisoformat(re.sub(r'(\.\d{6})\d+', r'\1', str(iso).replace('Z', '+00:00')))
        return (d.astimezone() if d.tzinfo else d).strftime('%d/%m %H:%M')
    except ValueError:
        return ''


def default_origin(code, it):
    """The origin of an item from the generic fields every agent fills (origem, quem, entrou, link). Agents may pass
    their own as it['planou_origin'] (same shape)."""
    kind = ORIGIN_TYPE.get(str(it.get('origem') or '').lower(), 'other')
    who = (it.get('autor') or it.get('quem') or '').strip() or None
    at = it.get('entrou')
    label = ' · '.join(x for x in (ORIGIN_NAME[kind], who, when_label(at)) if x)
    link = it.get('link') or ''
    return {'type': kind, 'label': label, 'url': link if link.startswith(('http://', 'https://')) else None, 'author': who, 'at': at}


def default_description(code, it, origin):
    """Where it came from, the text that started it and what the agent understood must be done. Never empty; says so when
    the state does not know the origin."""
    lines = [f'De onde veio: {origin["label"]}.' if origin.get('type') != 'other' or origin.get('author')
             else 'De onde veio: o estado do agente não guarda a origem desta tarefa.']
    trecho = ' '.join(str(it.get('trecho') or '').split())
    if trecho: lines.append(f'Trecho: "{trecho[:600]}"')
    fazer = ' '.join(str(it.get('titulo') or it.get('curto') or code).split())
    lines.append(f'O que fazer: {fazer[:1500]}')
    if it.get('status') == 'Aguardando' and it.get('quem'): lines.append(f'Aguardando: {it["quem"]}.')
    if it.get('evidencia'): lines.append(f'Evidência: {it["evidencia"]}')
    return '\n'.join(lines)


def _origin_and_description(code, it):
    """Confidentiality applied here: minimum = type and date only; title = who and when, no third-party text;
    detail = everything, with the excerpt."""
    origin = dict(it.get('planou_origin') or default_origin(code, it))
    conf = _S['confidentiality']
    name = ORIGIN_NAME.get(origin.get('type'), 'Origem')
    if conf == 'minimum':
        origin = {'type': origin.get('type') or 'other', 'label': ' · '.join(x for x in (name, when_label(origin.get('at'))) if x),
                  'url': origin.get('url'), 'author': None, 'at': origin.get('at')}
        return origin, f'De onde veio: {origin["label"]}. Tarefa {it.get("uid") or code}.'
    desc = it.get('planou_description') or default_description(code, it, origin)
    if conf != 'detail':
        desc = default_description(code, {k: v for k, v in it.items() if k not in ('trecho', 'titulo')}, origin)
    return origin, desc


def waiting(it, now=None):
    """"Aguardando por" of a waiting or blocked task: {"who", "since", "until"} (spec: aguardando {quem, desde}). The item may
    say it explicitly (aguardando_quem, aguardando_desde: job-scout's company and application date); otherwise who is the
    item's `quem` and since the day it entered (`entrou`), as on the daily page. `who` is `title` level (spec 9.6):
    "minimum" sends only since. A since in the future is dropped (the server would ignore it). `until` ("olhar de novo
    em", Planou 0.110.0, PLN0494) is the day the task comes back to A fazer by itself: only a real date the item carries
    (`aguardando_ate`, else the source's own `deadline`), in the future, and only for a waiting task (a blocked one has
    no such date); without it the key is left out and Planou keeps 7 days. None when there is nothing to say."""
    now = now or datetime.now(timezone.utc)
    who = ' '.join(str(it.get('aguardando_quem') or it.get('quem') or '').split())[:120] or None
    if _S['confidentiality'] == 'minimum': who = None
    since = _date(it.get('aguardando_desde') or it.get('entrou'))
    today = now.astimezone().date().isoformat()
    if since and since > today: since = None
    until = None
    if it.get('status') == 'Aguardando':
        until = _deadlines.valid(it.get('aguardando_ate') or it.get('deadline'))
        if until and until <= today: until = None
    w = {'who': who, 'since': since} if who or since else None
    if until: w = {**(w or {'who': None, 'since': None}), 'until': until}
    return w


READY_MAX = 200
REFINEMENT = 'Em refinamento'               # the built-in project state for "working out the scope with the person"
AUTONOMIES = ('autonomous', 'semi_autonomous', 'manual')
# neutral reasons for "minimum" (no names, no subject, no numbers of the source)
READY_USER_MIN = 'pedido explícito do usuário, dentro da autonomia, sem decisão pendente'
READY_GENERIC_MIN = 'espelha um item ativo na origem'
# what Planou says when it keeps a task in backlog (warnings of a creation, `reason` of an update)
BACKLOG_NOTES = ('created in backlog', 'in or out of backlog', 'out of backlog', 'back to backlog')


def _one(text, limit=READY_MAX):
    return ' '.join(str(text or '').split())[:limit].strip()


def ready_reason(code, it, state, due=None, marked=None):
    """Why the agent puts this task outside backlog by itself (Planou "o agente começou porque ..."), or None (it is born
    in backlog: a suggestion). In order: the agent marked it ready (`marked`, from ready.json: the user asked for it), the
    source said so (the item's `ready_reason`/`ready_reason_min`: something already happening there), the plan of the day
    ("Fazendo"), a waiting task with someone to wait on, a due date. Closed and backlog tasks need none. Under "minimum"
    the neutral variant goes up; a text that looks like a secret never goes."""
    if state in ('closed', 'backlog'): return None
    minimum = _S['confidentiality'] == 'minimum'
    if marked and marked.get('reason'):
        full, short = marked['reason'], READY_USER_MIN
    elif it.get('ready_reason'):
        full, short = it['ready_reason'], it.get('ready_reason_min') or READY_GENERIC_MIN
    elif it.get('status') == 'Fazendo':
        full = short = 'em andamento: está no plano do dia'
    elif state in ('waiting', 'blocked') and (it.get('aguardando_quem') or it.get('quem')):
        full = f'aguardando {it.get("aguardando_quem") or it.get("quem")}'
        short = 'aguardando resposta de outra pessoa' if state == 'waiting' else 'impedida por outra pessoa'
    elif due:
        full = short = f'prazo definido: {due[8:10]}/{due[5:7]}'
    else:
        return None
    text = _one(short if minimum else full)
    if not text or looks_secret(text): text = _one(short)
    return text or None


def _still_open(entry):
    return bool(entry and entry.get('pid') and entry.get('state') != 'closed')


def open_codes(root=None):
    """Codes Planou has and did not confirm closed (state.json): a close for them goes whatever its age (CLOSED_WINDOW
    only bounds a task Planou never had). A source that drops old closed items keeps these. Empty when not configured.
    `root`: that instance's folder, read without configuring this module (a source during the tick, PLN0391)."""
    if root:
        try:
            with open(os.path.join(root, 'cache', 'planou', 'state.json')) as f: tasks = (json.load(f) or {}).get('tasks') or {}
        except (OSError, ValueError, AttributeError):
            return set()
    elif not _S['root']:
        return set()
    else:
        tasks = _load('state.json', {}).get('tasks') or {}
    return {c for c, e in tasks.items() if isinstance(e, dict) and _still_open(e)}


def _task_known(code):
    """PLN0755: Planou has the task (state.json) even if it is closed there; with open_codes it tells "closed" from
    "never a task"."""
    try:
        return isinstance((_load('state.json', {}).get('tasks') or {}).get(code), dict)
    except (AttributeError, TypeError):
        return False


def read_origin_urls(root):
    """{code: [origin urls]} of the task bodies last sent (sent.json) in that instance's folder, read without configuring
    this module (a source during the tick). None when it cannot be read, so "not read" never passes for "no links"."""
    try:
        with open(os.path.join(root, 'cache', 'planou', 'sent.json')) as f: sent = json.load(f)
        if not isinstance(sent, dict): return None
        return {c: [o.get('url') for o in b.get('origins') or [] if isinstance(o, dict) and isinstance(o.get('url'), str)]
                for c, b in sent.items() if isinstance(b, dict)}
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def origin_urls(root):
    """read_origin_urls, empty when it cannot be read."""
    return read_origin_urls(root) or {}


def closing_task(code, it, kt, sent):
    """The sync row that closes a task the agent's list no longer shows (an item a source confirmed closed at the origin,
    `it['fecha_na_origem']`, PLN0391): the body last sent (sent.json) with the close, never a new title or description
    (absent = Planou keeps its own). None when the agent never sent it (the regular row is built instead)."""
    state, resolution = STATE_OF.get(it.get('status'), ('closed', 'done'))
    if state != 'closed' or not kt.get('pid'): return None
    body = sent.get(code) if isinstance(sent.get(code), dict) else {}
    title = body.get('title') or kt.get('title')
    if not title: return None
    t = {k: v for k, v in body.items() if k not in ('state', 'resolution', 'completed_at', 'waiting', 'ready_reason',
                                                    'project_state', 'assignee', 'description')}
    t.setdefault('source_id', it.get('uid') or code)
    t.update({'source_key': f'{_S["agent"]}:{code}', 'title': title, 'state': 'closed', 'resolution': resolution,
              'completed_at': _completed_at(it.get('concluida')), 'base_version': kt.get('version')})
    return t


def payload(items, now=None, autonomy=None, default_project=None, take=()):
    """The sync batch for {code: item} from watch_core.tasks.itens(). Pure: reads only local files (the version map,
    ready.json, cache/planou/epics.json; once the /v1 contract lists a project's epics, that GET too, once per process:
    watch_core.epics). `autonomy` is the project's (sync() reads it): manual never sends a reason; a task Planou keeps in
    backlog goes without state (autonomous: with a reason, the state goes and takes it out). `take`: codes the agent
    takes in this batch (`tarefa nova --fila`), like a `pronta --self` mark but without ready.json."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone().date().isoformat()
    known = _load('state.json', {}).get('tasks') or {}
    marked = _load('ready.json', {})
    _S['cited'] = {}
    _S['epic_picker'] = None
    out, picker, new_epics = [], None, []
    sent, held = None, set()
    _S['returned_held'] = held
    for code, it in items.items():
        state, resolution = STATE_OF.get(it.get('status'), ('todo', None))
        completed = _date(it.get('concluida'))
        kt = known.get(code) or {}
        ret = kt.get('returned') if isinstance(kt.get('returned'), dict) else None
        if ret and state == 'waiting':
            # Planou took it out of Aguardando (the look-again date came, or the person moved it) while the item still
            # says Aguardando at the source: the task stays where Planou put it (PLN0494). The flag goes when the item
            # stops waiting (sync()), so a new wait is sent as usual. A look-again date the source changed since the
            # return (PLN0502) is a new wait: the flag goes and Aguardando is sent with the new until. A mark without
            # the `until` key (older state) means "unknown date": it holds, so the update does not reopen everything
            new_until = (waiting(it, now) or {}).get('until')
            if 'until' in ret and new_until and new_until != ret['until']:
                kt = {k: v for k, v in kt.items() if k != 'returned'}
            else:
                state = ret.get('to') if ret.get('to') in ('todo', 'in_progress') else 'todo'
                held.add(code)
        if it.get('fecha_na_origem'):
            if sent is None: sent = _load('sent.json', {})
            task = closing_task(code, it, kt, sent)
            if task:
                out.append(task)
                continue
        backfill = state == 'closed' and bool(completed) and bool(it.get('backfill'))
        if (state == 'closed' and completed and date.fromisoformat(completed) < (now - CLOSED_WINDOW).date()
                and not _still_open(kt) and not backfill):
            # closed long ago: Planou does not create it, and one it already has closed needs nothing. One it still has
            # open (the runner stopped past the window) goes whatever its age, until an answer confirms the close
            continue
        due = _date(it.get('prazo'))
        link = it.get('link') or ''
        task = {
            'source_key': f'{_S["agent"]}:{code}',
            'source_id': it.get('uid') or code,
            'title': _title(code, it),
            'state': state,
            'resolution': resolution,
            'priority': _priority(it.get('prio'), due, today),
            'due': due,
            'completed_at': _completed_at(it.get('concluida')) if state == 'closed' and completed else None,
            **({'backfill': True} if backfill else {}),
            'origins': [{'system': it.get('origem') or None, 'url': link}] if link.startswith(('http://', 'https://')) else [],
            'base_version': kt.get('version'),
        }
        task['origin'], task['description'] = _origin_and_description(code, it)
        if _S['confidentiality'] != 'minimum':
            # a local file the description cites goes as an attachment; the text says "ver anexo" (PLN0052)
            task['description'], files = without_paths(task['description'])
            if files: _S['cited'][code] = files
        if state in ('waiting', 'blocked'):
            w = waiting(it, now)
            if w: task['waiting'] = w
        if task['origin'].get('at'):
            try:
                a = datetime.fromisoformat(str(task['origin']['at']).replace('Z', '+00:00'))
                task['origin']['at'] = (a if a.tzinfo else a.astimezone()).isoformat()
            except ValueError:
                task['origin']['at'] = None
        dl = _deadlines.valid(it.get('deadline'))
        if dl: task['deadline'] = dl          # absent keeps Planou's (never null: a missing one is not "erase")
        # the item's project, else the configured one; a new item without either goes to Planou's default (allocation)
        proj = it.get('project') or _S['project'] or (default_project if not kt.get('pid') else None)
        if proj: task['project'] = str(proj)
        if it.get('project_state'): task['project_state'] = str(it['project_state'])[:200]
        # the epic of the item (pid or source key, PLN0250): absent keeps Planou's (never null: that would take it out)
        if it.get('epic'): task['epic'] = str(it['epic'])[:200]
        elif not kt.get('pid') and proj and proj == _S['project']:
            # a new task of the instance's project is born under an epic (PLN0275, watch_core.epics): the area is
            # the source (never the item's text: a new epic is named after it), the title only picks an existing one
            from . import epics as E
            if picker is None:
                ep, al, _ = E.settings(_S['root'], P=sys.modules[__name__], project=proj)
                picker = E.Picker(_S['agent'], ep, al, E.load_own(sys.modules[__name__]))
            hit = picker.place(it.get('area') or it.get('origem') or 'fontes', it.get('titulo') or code, code)
            if hit['epic']:
                task['epic'] = hit['epic']
                if hit['own']: new_epics.append((hit['own'], proj))
            elif hit['no_epics']:
                _S.setdefault('no_epics', []).append(code)
        mk = marked.get(code) if isinstance(marked.get(code), dict) else None
        reason = None if autonomy == 'manual' else ready_reason(code, it, state, due, mk)
        if reason: task['ready_reason'] = reason
        if state == 'todo' and kt.get('reopened') and not kt.get('refining'):
            # reopened in Planou into another state (PLN0558): the source still says A fazer; the task stays where Planou put it
            for k in ('state', 'resolution'): task.pop(k, None)
            held.add(code)
        if kt.get('refining') and state != 'closed':
            # scope being worked out with the person: the task sits in "Em refinamento" until she answers or moves it
            for k in ('state', 'resolution', 'completed_at', 'waiting'): task.pop(k, None)
            task['project_state'] = REFINEMENT
        elif kt.get('backlog') and state != 'closed' and not (autonomy == 'autonomous' and reason):
            # Planou keeps it in backlog (only the person takes it out here): no state, so no warning on every tick. A
            # close always goes: at worst one logged reason a day, and an accepted close tells the flag was stale
            for k in ('state', 'resolution', 'completed_at', 'waiting', 'project_state'): task.pop(k, None)
        if (((mk and mk.get('self') and not kt.get('self_sent')) or code in take) and reason and autonomy != 'manual'
                and (not kt.get('pid') or autonomy == 'autonomous')):
            task['assignee'] = 'self'           # the agent takes it: at creation, or on an update in an autonomous project
        out.append(task)
    if picker is not None:
        # the new epics go first in the same batch (Planou resolves `epic` after the whole batch)
        rows = [r for slug, proj in new_epics for r in picker.rows([slug], proj)]
        seen = set()
        rows = [r for r in rows if not (r['source_key'] in seen or seen.add(r['source_key']))]
        out = rows + out
        _S['epic_picker'] = picker
    return {'agent': _S['agent'], 'generated_at': now.isoformat(), 'tasks': out}


def _in_backlog(notes):
    return any(n and any(b in str(n) for b in BACKLOG_NOTES) for n in notes)


def note_warnings(code, notes, now=None):
    """Logs each warning or reason of a task in cache/planou/warnings.log once per task, text and day (a task kept in
    backlog would repeat the same line on every tick). Returns the lines that were new today."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone().date().isoformat()
    seen = _load('warnings_seen.json', {})
    if seen.get('day') != day: seen = {'day': day, 'keys': []}
    new = []
    for n in notes:
        if not n: continue
        k = hashlib.sha256(f'{code}|{" ".join(str(n).lower().split())}'.encode()).hexdigest()[:16]
        if k in seen['keys']: continue
        seen['keys'].append(k)
        new.append(f'{code}: {_one(n, 300)}')
    if new:
        for ln in new: _log('warnings.log', ln, now)
        _save('warnings_seen.json', seen)
    return new


def _post_sync(body):
    """POST /agent/sync, once more right away on a 409 sync_conflict (never more: a second one is raised)."""
    try:
        return _call('POST', '/agent/sync', body)
    except PlanouError as e:
        if not _sync_conflict(e): raise
    return _call('POST', '/agent/sync', body)


def sync(items, now=None, only=False, take=()):
    """Sends the whole list. Returns lines for the tick output (empty when all went well and nothing needs attention).
    `only`: a partial batch (`tarefa nova|concluir`): Planou never erases what a batch leaves out, and neither does this
    side (the `pronta` marks of the other tasks stay). The rows Planou answered stay in sync_results(). `take`: see
    payload()."""
    _S['warnings'], _S['no_epics'], _S['results'], _S['sync_conflict'] = [], [], {}, None
    if not active(): return []
    alloc = allocation(now)
    aut = autonomy(_S['project'] or (alloc or {}).get('default'), now)
    body = payload(items, now, aut, (alloc or {}).get('default'), take)
    body['tasks'], lines = not_allocated(body['tasks'], alloc, now)
    for attempt in (1, 2):
        try:
            _, res = _post_sync(body)
            break
        except PlanouError as e:
            drop = set(e.detail.get('source_keys') or []) if e.code == NOT_ALLOCATED else set()
            if attempt == 1 and e.status == 403 and drop:
                # the cached allocation was stale: the same batch once more without the refused new items, never a loop
                forget_allocation()
                lines += not_allocated_warning(e.detail.get('projects') or [], now)
                body['tasks'] = [t for t in body['tasks'] if t.get('source_key') not in drop]
                continue
            if _sync_conflict(e):
                # lost twice. Neither _ok() nor _failed(), on purpose: Planou answered, but the batch did not go in, so
                # health.json stays as it was (an earlier failing_since is neither cleared nor restarted). The caller
                # of a partial batch reads _S['sync_conflict'] to say so (_act_send).
                _S['sync_conflict'] = e.message
                _log('warnings.log', f'sync: conflito de versao no Planou duas vezes; o proximo tick reenvia o lote ({e.message})', now)
                return lines
            return lines + [_failed(e.message if e.status else e, now)]
    _ok()
    _S['results'] = {r.get('source_key'): r for r in (res or {}).get('tasks') or [] if r.get('source_key')}
    picker = _S.get('epic_picker')
    epic_rows = {t['source_key'] for t in body['tasks'] if t.get('kind') == 'epic'}
    if picker is not None:
        from . import epics as E
        for r in (res or {}).get('tasks') or []:
            if r.get('source_key') in epic_rows: picker.result(r)
        E.save_own(sys.modules[__name__], picker.own)
    with _locked('state.json'):     # the answer is in: state.json is loaded, changed and saved under its lock
        st = _load('state.json', {})
        tasks = st.setdefault('tasks', {})
        prefix = _S['agent'] + ':'
        sent = {t['source_key']: t for t in body['tasks']}
        kept = _load('sent.json', {})
        for r in (res or {}).get('tasks') or []:
            if r.get('source_key') in epic_rows: continue        # an epic created here: watch_core.epics keeps it
            code = (r.get('source_key') or '')[len(prefix):]
            t = sent.get(r.get('source_key')) or {}
            warnings = list(r.get('warnings') or [])
            notes = warnings + ([r['reason']] if r.get('reason') and r.get('result') != 'error' else [])
            if r.get('result') in ('created', 'updated', 'unchanged') and r.get('pid'):
                prev = tasks.get(code) or {}
                # what was sent tells a person's edit (task_changed) apart from the agent's own values
                entry = {'pid': r['pid'], 'version': r.get('version'), 'title': t.get('title'), 'due': t.get('due'),
                         'state': t.get('state') or prev.get('state'),
                         'project_state': t.get('project_state') if 'state' in t else prev.get('project_state')}
                # the Prazo, only when the agent knows it (watch_core.focus lowers a dated slot only then): the one it
                # sent, the one it knew, or none for a task it just created; a sync without one keeps Planou's (unknown)
                if 'deadline' in t: entry['deadline'] = t['deadline']
                elif 'deadline' in prev: entry['deadline'] = prev['deadline']
                elif r.get('result') == 'created': entry['deadline'] = None
                for k in ('refining', 'backlog', 'self_sent'):
                    if prev.get(k): entry[k] = prev[k]
                if prev.get('returned') and code in (_S.get('returned_held') or ()): entry['returned'] = prev['returned']
                if prev.get('reopened') and code in (_S.get('returned_held') or ()): entry['reopened'] = prev['reopened']
                if _in_backlog(notes): entry['backlog'] = True
                elif t.get('state') and 'state' not in (r.get('ignored_fields') or []): entry.pop('backlog', None)
                if t.get('assignee') == 'self': entry['self_sent'] = True
                tasks[code] = entry
                # the full body without the description (absent = left as it is), for a one-task sync (fila refinar)
                kept[code] = {k: v for k, v in t.items() if k not in ('description', 'base_version', 'assignee')}
            elif r.get('result') == 'conflict' and code in tasks:
                # what the agent wanted and did not go up: the local value an event's `changed` is compared with
                kept[code] = {k: v for k, v in t.items() if k not in ('description', 'base_version', 'assignee')}
            elif r.get('result') == 'ignored' and t.get('state') == 'closed' and code in tasks:
                # a close Planou ignores (the person deleted the task) is not sent again on every tick
                tasks[code]['state'] = 'closed'
            elif r.get('result') == 'error':
                lines.append(f'AVISO (planou): {code} recusada: {r.get("reason")}')
            # conflict: the version is NOT stored; the event carries it once the agent applied the person's change
            if code in (_S.get('no_epics') or []) and r.get('result') == 'created':
                from .epics import NO_EPICS_HINT
                notes = notes + [f'sem epics no config: ficou sem epico; {NO_EPICS_HINT}']
            note_warnings(code, notes, now)
            for w in warnings:
                _S['warnings'].append(f'{code}: {w}')
                # a project_state the project no longer has: the cached states are stale, the next tick asks again
                if 'project_state' in str(w): forget_project_states()
        _save('state.json', st)
        _save('sent.json', {k: v for k, v in kept.items() if k in tasks})
        marks = _load('ready.json', {})      # ready.json too: mark_ready writes it under the same lock
        if not only and any(c not in items for c in marks): _save('ready.json', {c: m for c, m in marks.items() if c in items})
    for code, files in (_S.get('cited') or {}).items():      # outside the lock: the attachments go over the network
        if code in tasks: register_files(code, files, now)
    lines += flush_attachments(now)
    return lines


def sync_warnings():
    """The warnings of the last sync (["<code>: project_state \"X\" not found in project CAR; ..."]), for the agent to
    report in its own way (the sync itself prints none: a name the project lost would print on every tick; every
    warning also goes to cache/planou/warnings.log once a day, note_warnings)."""
    return list(_S['warnings'])


@_holding('state.json')
def mark_ready(ref, reason=None, take=False, now=None):
    """The agent marks a task ready by itself (rule b: the user asked for it, within the autonomy, nothing to decide,
    complete data): cache/planou/ready.json {code: {reason, self, at}}; the next sync sends the reason (and
    `"assignee": "self"` once with `take`). `ref`: the task code or its pid. reason None or '-' drops the mark.
    Returns the code."""
    known = _load('state.json', {}).get('tasks') or {}
    r = str(ref or '').strip()
    code = next((c for c, v in known.items() if str(v.get('pid') or '').upper() == r.upper()), r)
    if not code: raise PlanouError(0, 'which_task', 'diga o código ou o PID da tarefa')
    marks = _load('ready.json', {})
    if not reason or reason == '-':
        marks.pop(code, None)
    else:
        text = _one(reason)
        if looks_secret(text): raise PlanouError(0, 'secret', 'o motivo parece ter um segredo: reescreva sem ele')
        marks[code] = {'reason': text, 'self': bool(take), 'at': (now or datetime.now(timezone.utc)).isoformat()}
        if take and code in known: known[code].pop('self_sent', None)
    _save('ready.json', marks)
    if take and code in known:
        st = _load('state.json', {}); st.setdefault('tasks', {})[code] = known[code]; _save('state.json', st)
    return code


_PID = re.compile(r'^[A-Z]{2,6}\d{3,}$')


def ready_now(code, now=None):
    """Sends a `pronta` mark right away, in a one-task sync of the agent's own task (its source_key): the kept body (the
    last one the full sync sent, as `fila refinar` does) with `state: todo`, the mark's `ready_reason` and, with
    --self, `"assignee": "self"`. An instance with no sources has no full sync, so the mark would never go otherwise.
    Returns {"result", "pid", "state_ignored", "assignee_ignored", "notes"}, or None when there is nothing to send here:
    no mark, Planou off, or a task this agent never synced (a new source item goes on the next full sync; a task the
    person created is never touched by the sync)."""
    if not active(): return None
    mk = _load('ready.json', {}).get(code)
    entry = (_load('state.json', {}).get('tasks') or {}).get(code)
    if not isinstance(mk, dict) or not mk.get('reason') or not entry or not entry.get('pid'): return None
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    body = _load('sent.json', {}).get(code) or {}
    t = {k: v for k, v in body.items() if k not in ('state', 'resolution', 'completed_at', 'waiting', 'ready_reason',
                                                    'project_state', 'assignee')}
    t.update({'source_key': f'{_S["agent"]}:{code}', 'state': 'todo', 'ready_reason': mk['reason'],
              'base_version': entry.get('version')})
    if not t.get('title') and entry.get('title'): t['title'] = entry['title']
    if _S['project'] and not t.get('project'): t['project'] = _S['project']
    if mk.get('self'): t['assignee'] = 'self'
    _, res = _post_sync({'agent': _S['agent'], 'generated_at': stamp, 'tasks': [t]})
    r = next((x for x in (res or {}).get('tasks') or [] if x.get('source_key') == t['source_key']), None) or {}
    ignored = r.get('ignored_fields') or []
    notes = list(r.get('warnings') or []) + ([r['reason']] if r.get('reason') else [])
    out = {'result': r.get('result'), 'pid': r.get('pid') or entry.get('pid'), 'notes': notes,
           'state_ignored': 'state' in ignored or _in_backlog(notes),
           'assignee_ignored': bool(mk.get('self')) and ('assignee' in ignored or not (r.get('assignee') or {}).get('self'))}
    if r.get('result') in ('created', 'updated', 'unchanged') and r.get('pid'):
        with _locked('state.json'):
            st = _load('state.json', {})
            e = (st.get('tasks') or {}).get(code)
            if e is not None:
                e.update(pid=r['pid'], version=r.get('version'))
                if not out['state_ignored']: e.pop('backlog', None); e['state'] = 'todo'
                if mk.get('self') and not out['assignee_ignored']: e['self_sent'] = True
                _save('state.json', st)
        if notes: note_warnings(code, notes, now)
    return out


# ---------------------------------------------------------------- allocation (Planou 0.63.0)

PROJECTS_TTL = timedelta(minutes=5)
NOT_ALLOCATED = 'project_not_allocated'
NOT_ALLOCATED_LINE = 'AVISO (planou): projeto {p} não alocado: aloque o funcionário no Planou'


def allocation(now=None, ttl=PROJECTS_TTL):
    """{'default': 'PLN', 'keys': ['PLN', ...]}: the projects this employee is allocated to (GET /agent/projects), from
    cache/planou/projects.json while younger than `ttl`. None when unknown (Planou off, the call failed, an older Planou
    without the route, an empty list): the caller then filters nothing. A failure is cached too."""
    if not active(): return None
    now = now or datetime.now(timezone.utc)
    hit = _load('projects.json', {})
    try: fresh = now - datetime.fromisoformat(hit.get('fetched_at')) < ttl
    except (TypeError, ValueError): fresh = False
    if not fresh:
        try:
            _, data = _call('GET', '/agent/projects')
        except PlanouError:
            data = None
        hit = {'fetched_at': now.isoformat(), 'data': data if isinstance(data, dict) else None}
        _save('projects.json', hit)
    data = hit.get('data') or {}
    projects = [p for p in data.get('projects') or [] if isinstance(p, dict) and p.get('key')]
    if not projects: return None
    default = (data.get('default_project') or next((p['key'] for p in projects if p.get('is_default')), None)
               or projects[0]['key'])
    return {'default': str(default), 'keys': [str(p['key']) for p in projects]}


def forget_allocation():
    """Drops the cached allocation: the next allocation() asks Planou."""
    _save('projects.json', {})


def allocated(project, alloc):
    """False only when the allocation is known and `project` (a key, any case) is not in it."""
    return not alloc or not project or state_key(project) in {state_key(k) for k in alloc['keys']}


def not_allocated_warning(projects, now=None):
    """One line per project not allocated, once per project and day (also in warnings.log)."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone().date().isoformat()
    seen = _load('not_allocated_seen.json', {})
    if seen.get('day') != day: seen = {'day': day, 'projects': []}
    lines = []
    for p in projects:
        if not p or state_key(p) in seen['projects']: continue
        seen['projects'].append(state_key(p))
        lines.append(NOT_ALLOCATED_LINE.format(p=one_line(p, 40)))
        _log('warnings.log', lines[-1], now)
    if lines: _save('not_allocated_seen.json', seen)
    return lines


def not_allocated(tasks, alloc, now=None):
    """(tasks to send, warning lines): a new task (no pid known here) of a project not allocated stays out; a task Planou
    already has goes in any project."""
    if not alloc: return tasks, []
    known = _load('state.json', {}).get('tasks') or {}
    prefix = _S['agent'] + ':'
    keep, out = [], []
    for t in tasks:
        code = (t.get('source_key') or '')[len(prefix):]
        if allocated(t.get('project'), alloc) or (known.get(code) or {}).get('pid'):
            keep.append(t)
        elif t['project'] not in out:
            out.append(t['project'])
    return keep, not_allocated_warning(out, now)


# ---------------------------------------------------------------- project states

STATES_TTL = timedelta(hours=1)
STATE_CATEGORIES = ('backlog', 'todo', 'in_progress', 'waiting', 'blocked', 'closed')


def state_key(name):
    """A state name as Planou compares it: no case, no accents, single spaces."""
    n = unicodedata.normalize('NFKD', str(name or ''))
    return ' '.join(''.join(c for c in n if not unicodedata.combining(c)).casefold().split())


def project_states(project=None, now=None, ttl=STATES_TTL):
    """{project, project_id, customized, states: [{name, category, is_default, color}]} of the project (the configured one
    by default), from cache/planou/project_states.json while younger than `ttl`, else from Planou. None when there is no
    project, Planou is off or the call failed (an older Planou has no such route): the caller sends only `state`. A
    failure is cached too, so a missing route is not asked again on every tick."""
    project = project or _S['project']
    if not project or not active(): return None
    now = now or datetime.now(timezone.utc)
    cache = _load('project_states.json', {})
    hit = cache.get(project) or {}
    try: fresh = now - datetime.fromisoformat(hit.get('fetched_at')) < ttl
    except (TypeError, ValueError): fresh = False
    if fresh: return hit.get('data')
    try:
        _, data = _call('GET', f'/agent/projects/{urllib.parse.quote(project)}/states')
        if not isinstance(data, dict) or not isinstance(data.get('states'), list): data = None
    except PlanouError:
        data = None
    cache[project] = {'fetched_at': now.isoformat(), 'data': data}
    _save('project_states.json', cache)
    return data


def forget_project_states(project=None):
    """Drops the cached states (all projects by default): the next project_states() asks Planou."""
    cache = _load('project_states.json', {})
    if project: cache.pop(project, None)
    else: cache = {}
    _save('project_states.json', cache)


def autonomy(project=None, now=None):
    """The project's autonomy ('autonomous', 'semi_autonomous' or 'manual'), from the cached project_states() answer (one
    call an hour). None when it is unknown (no project, Planou off, an older Planou): the sync then acts as in a
    semi-autonomous project (a reason only when creating; nothing leaves backlog by itself)."""
    data = project_states(project, now)
    a = (data or {}).get('autonomy')
    return a if a in AUTONOMIES else ('semi_autonomous' if data else None)


# ---------------------------------------------------------------- heartbeat and events

# Agents whose runner delivers the `deliver` events (runner.sh of work-watch and job-scout: light loop + ack-delivered).
# Every agent of the agent plugin (its folder under ~/.config/agent, watch_core.config.agent_root) delivers too: the
# plugin has one runner. Any other agent (the `team` launcher sends session_closed for all of them) declares nothing, so Planou never offers
# the reply box to an agent that would leave the message unread.
DELIVERING_RUNNERS = ('work-watch-', 'job-scout')


# Capabilities an agent declares only when its own config turns the feature on: capability -> key of the "planou" block.
OPT_IN = {'task_queue': 'task_queue', 'task_release': 'task_queue'}

# Capabilities only an agent of the agent plugin declares: how to answer a comment with @ (`task_comment`, PLN0240) is in
# the agent plugin's SKILL.md, and Planou calls only the agents that declare it, so a mention is never dropped unread.
AGENT_ONLY = ('task_comment',)


def _opted_in(key):
    """True when the agent's own config says "planou": {<key>: true}. Read here (not in configure) so the three paths
    that send a heartbeat (the runner's CLI, work-watch's and job-scout's heavy tick) always agree: the server replaces
    the capability list on every heartbeat."""
    if not _S['root'] or not _S['agent']: return False
    pc = agent_settings(_S['root'], _S['instance'] or _S['agent'])
    return bool(pc) and pc.get(key) is True


def queue_enabled():
    return _opted_in(OPT_IN['task_queue'])


def capabilities():
    agent = str(_S['instance'] or _S['agent'] or '')
    legacy = any(agent == r or (r.endswith('-') and agent.startswith(r)) for r in DELIVERING_RUNNERS)
    agent_layout = config.is_agent_layout(_S['root'])
    if not legacy and not agent_layout: return []
    return [c for c in CAPABILITIES if (c not in OPT_IN or _opted_in(OPT_IN[c])) and (c not in AGENT_ONLY or agent_layout)]


# ---------------------------------------------------------------- roles (Planou PLN0284, "Dono por papel")
# A column of a project may be owned by a role instead of a fixed agent: the task that enters it goes to an agent that
# declares the role in the heartbeat (`roles`). The roles come from the behaviors on in the instance (ROLE_OF_BEHAVIOR:
# the behavior that does the part of a column in a dev -> review -> QA -> release flow), or from "planou.roles" in its
# config, which replaces them (`[]`: none). They go with the capabilities: never in the launcher's session_closed nor
# from a runner of another plugin (no capabilities), so those never clear the roles.
# The keys are behavior names (an old one is read as the new one: behavior_names), the values the roles Planou keeps as
# a column's owner_role, which never change.
ROLE_OF_BEHAVIOR = {'delegate-to-worker': 'dev', 'code-review': 'code-review', 'acceptance-testing': 'qa',
                    'batch-release': 'release'}
# the behavior whose column part a role is (the PLN0281 rule of an own review or QA reads it); dev is plain work
BEHAVIOR_OF_ROLE = {'code-review': 'code-review', 'qa': 'acceptance-testing', 'release': 'batch-release'}
ROLES_MAX, ROLE_LEN = 10, 40
ROLE_RX = re.compile(r'^[a-z0-9][a-z0-9_-]{0,39}$')
ROLES_EVERY = timedelta(days=1)          # a Planou that refused `roles` gets the heartbeat without them this long


def role_name(r):
    """A role as Planou stores it (trimmed, lower case, spaces as "-"), or None when it does not fit."""
    r = re.sub(r'\s+', '-', str(r or '').strip().lower()) if isinstance(r, str) else ''
    return r if ROLE_RX.fullmatch(r) else None


def _agent_config():
    """The agent's own config (config/config.json or config.json in its folder), {} when there is none."""
    for rel in ('config/config.json', 'config.json'):
        try:
            with open(os.path.join(_S['root'] or '', rel)) as f:
                c = json.load(f)
        except (OSError, ValueError):
            continue
        return c if isinstance(c, dict) else {}
    return {}


def roles():
    """The roles this agent plays: "planou.roles" of its config when present (replaces the derived list), else with
    "planou.all_roles" the column roles this computer can run (column_roles.available: QA without a Playwright browser
    and release without the batch release configured stay out), else the roles of its behaviors (ROLE_OF_BEHAVIOR);
    normalized, without repeats, at most ROLES_MAX. None outside the agent plugin's layout (a runner of another plugin
    declares no roles)."""
    if not _S['root'] or not config.is_agent_layout(_S['root']): return None
    c = _agent_config()
    pc = c.get('planou') if isinstance(c.get('planou'), dict) else {}
    if isinstance(pc.get('roles'), list): raw = pc['roles']
    elif column_roles.all_roles(c):        # PLN0368: every column role this computer can run, as an explicit list
        raw = column_roles.available(c)
    else: raw = [ROLE_OF_BEHAVIOR.get(b) for b in behavior_names.current(c.get('behaviors'))]
    return list(dict.fromkeys(r for r in map(role_name, raw) if r))[:ROLES_MAX]


def roles_unavailable():
    """The column roles left out of `roles` and why (Planou PLN0368 `roles_unavailable`): under "planou.all_roles" (and
    no "planou.roles") [{role, reason, fix}] of the catalog roles this computer cannot run (column_roles.gaps), else []
    (clears what an all_roles config left in Planou). None outside the agent plugin's layout."""
    if not _S['root'] or not config.is_agent_layout(_S['root']): return None
    c = _agent_config()
    pc = c.get('planou') if isinstance(c.get('planou'), dict) else {}
    if isinstance(pc.get('roles'), list) or not column_roles.all_roles(c): return []
    return [{'role': r, 'reason': why[:200], 'fix': column_roles.FIX_CMD.get(r)} for r, (why, _) in column_roles.gaps(c).items()][:10]


def role_limit():
    """The roles the person restricted this agent to in Planou (`role_limit` of the last heartbeat answer, PLN0368), or
    None without a restriction (or from an older Planou). Planou enforces it; the plugin only loads fewer prompts."""
    v = _load('role_limit.json', {}).get('role_limit') if _S['root'] else None
    return [r for r in v if isinstance(r, str)] if isinstance(v, list) else None


def _role_limit_from(res):
    """Keeps the heartbeat answer's role_limit (absent = no restriction) in cache/planou/role_limit.json."""
    v = res.get('role_limit') if isinstance(res, dict) else None
    _save('role_limit.json', {'role_limit': [role_name(r) for r in v if role_name(r)] if isinstance(v, list) else None})


def _roles_held(now):
    """True while a Planou that refused `roles` gets the heartbeat without them (cache/planou/roles_sent.json)."""
    until = _date_time(_load('roles_sent.json', {}).get('plain_until'))
    return bool(until and now < until)


def _roles_refused(e):
    """The refusal is about `roles` (a Planou that does not know the field, or refuses its value)."""
    if e.status not in (400, 422): return False
    fields = list(e.fields or [])
    if fields: return all(f in ('roles', 'roles_unavailable') or f.startswith(('roles[', 'roles.', 'roles_unavailable'))
                          for f in fields)
    return 'roles' in str(e.code or '') or bool(re.search(r'\broles(_unavailable)?\b', str(e.message or '')))


def session_fields(session_id=None):
    """session_id and remote_control_url of the agent's session, as the runner last found them
    (cache/planou/session.json, written by watch_core.transcript). A different session_id passed in (the launcher
    closing a session) goes alone: the cached link belongs to another session."""
    info = _load('session.json', {})
    if session_id and session_id != info.get('session_id'):
        return {'session_id': session_id}
    return {k: info[k] for k in ('session_id', 'remote_control_url') if info.get(k)}


_CLOSE_REASON_OK = []


def close_reason_accepted():
    """True when the /v1 contract bundled here (planou_v1.openapi.json, synced from Planou) lists close_reason in the
    heartbeat. Planou ignores an unknown field today, but the contract is closed: the field goes only once Planou
    documents it, and the copy synced with it turns it on with no other change here (PLN1305)."""
    if not _CLOSE_REASON_OK:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'planou_v1.openapi.json'), encoding='utf-8') as f:
                doc = json.load(f)
            sch = doc['paths']['/v1/agent/heartbeat']['post']['requestBody']['content']['application/json']['schema']
            ref = sch.get('$ref', '')
            if ref.startswith('#/components/schemas/'): sch = doc['components']['schemas'][ref.rsplit('/', 1)[1]]
            _CLOSE_REASON_OK.append(CLOSE_REASON_FIELD in (sch.get('properties') or {}))
        except (OSError, ValueError, KeyError, TypeError):
            _CLOSE_REASON_OK.append(False)
    return _CLOSE_REASON_OK[0]


SESSION_CLOSED_FILE = 'session_closed.json'   # the last session_closed Planou took: {at, session_id, close_reason}
CLOSED_ALREADY = 'ja fechada: o Planou ja recebeu session_closed depois do stop; nada enviado'


def closed_since(epoch):
    """True when a session_closed reached Planou at or after epoch (seconds): the launcher's exited, crash or paused
    came after a stop, and the stop's delayed "stopped" must not replace it nor end the workers again (PLN1305)."""
    try:
        at = datetime.fromisoformat(_load(SESSION_CLOSED_FILE, {}).get('at') or '')
        return at.timestamp() >= float(epoch)
    except (TypeError, ValueError):
        return False


def heartbeat(phase, next_tick=None, broken_sources=(), session_id=None, now=None, close_reason=None,
              unless_closed_since=None):
    if not active() or phase not in PHASES: return []
    if phase == 'session_closed' and unless_closed_since is not None and closed_since(unless_closed_since):
        return [CLOSED_ALREADY]
    now = now or datetime.now(timezone.utc)
    reaped = reap_workers(now) if phase == 'tick' else []
    body = {'phase': phase, 'broken_sources': list(broken_sources), 'host': socket.gethostname(), 'plugin_version': _S['plugin_version']}
    if _S['local_confidentiality'] in CONFIDENTIALITY: body['confidentiality_local'] = _S['local_confidentiality']
    kind, where = _own_copy()
    if kind: body.update(plugin_kind=kind, plugin_path=where)    # which copy to update (PLN0332)
    su = self_update(kind, phase)
    if su: body['plugin_self_update'] = su    # whether it updates by itself, or why not (PLN0353)
    caps = capabilities()
    if caps: body['capabilities'] = caps       # absent = the server keeps what it had (the launcher's session_closed)
    rs = roles() if caps and not _roles_held(now) else None
    if rs is not None: body['roles'] = rs       # [] clears; absent keeps (PLN0284)
    ru = roles_unavailable() if rs is not None else None
    if ru is not None: body['roles_unavailable'] = ru     # why a column role is out (PLN0368); [] clears
    if next_tick: body['next_tick_at'] = next_tick.isoformat() if hasattr(next_tick, 'isoformat') else str(next_tick)
    body.update(session_fields(session_id))
    if phase == 'session_closed' and close_reason in CLOSE_REASONS and close_reason_accepted():
        body[CLOSE_REASON_FIELD] = close_reason
    due = _tools_due(now)
    if due: body['tools'] = due[1]            # absent = the server keeps the list (a `tick` also confirms it)
    links = _links_due(now)
    if links: body['links'] = links[1]        # absent = the server keeps the rules
    docs = _docs_due(now)
    if docs: body['docs'] = docs[1]           # absent = the server keeps the manifest
    tick = tick_interval()
    if tick: body['tick_interval'] = tick     # absent = the server keeps it; an older Planou ignores it (PLN0989)
    held = _pace_report(now)
    if held: body['pace'] = held              # absent = the server keeps it; an older Planou ignores it (PLN1281)
    try:
        try:
            _, res = _call('POST', '/agent/heartbeat', body)
        except PlanouError as e:
            if 'roles' not in body or not _roles_refused(e): raise
            # a Planou older than the roles (or that refuses them): the sign of life goes again without them, now, and
            # without them for a day; the refusal is logged with the field paths only
            body.pop('roles'); body.pop('roles_unavailable', None)
            _save('roles_sent.json', {'plain_until': (now + ROLES_EVERY).isoformat(), 'refused': e.code or str(e.status)})
            _log('roles.log', f'AVISO (planou): o Planou nao aceita os papeis ({e.status} {e.code}: '
                              f'{", ".join(e.fields) or "sem campo"}); o heartbeat vai sem eles por um dia', now)
            _, res = _call('POST', '/agent/heartbeat', body)
    except PlanouError as e:
        if docs and e.status == 422 and e.code in DOCS_REFUSED and all(f.startswith('docs') for f in e.fields or ['docs']):
            # Planou answers the tools and the links refusals first: here both were taken.
            if due: _save('tools_sent.json', {'sig': due[0], 'at': now.isoformat()})
            if links: _save('links_sent.json', {'sig': links[0], 'at': now.isoformat()})
            return reaped + _docs_refused(e, docs[0], now)
        if due and e.status == 422 and e.code in ('secret_refused', 'invalid_tools'):
            return reaped + _tools_refused(e, due[0], now)       # the sign of life counted: Planou is fine, the list is not
        if links and e.status == 422 and e.code == LINKS_REFUSED:
            if due: _save('tools_sent.json', {'sig': due[0], 'at': now.isoformat()})   # checked first: it was taken
            return reaped + _links_refused(e, links[0], now)
        if phase == 'session_restart' and e.status == 422 and 'phase' in (e.fields or {}):
            return reaped + heartbeat('session_closed', next_tick, broken_sources, session_id, now)
        return reaped + [_failed(e.message if e.status else e)]
    # PLN1215: Planou recorded nothing of a heartbeat from the host the employee left; its bare answer must not read as
    # "no pause", "no role limit" or "tools taken" here either
    moved = _moved_from(res, now)
    if moved: return reaped + [moved]
    _moved_cleared(now)
    _ok()
    if phase == 'session_closed':
        _workers_session_closed(session_id or _session_now(), now)
        _save(SESSION_CLOSED_FILE, {'at': now.isoformat(), 'session_id': body.get('session_id'),
                                    'close_reason': close_reason if close_reason in CLOSE_REASONS else None})
    if due: _save('tools_sent.json', {'sig': due[0], 'at': now.isoformat()})
    if links: _save('links_sent.json', {'sig': links[0], 'at': now.isoformat()})
    if docs: _docs_taken(docs[0], now)
    if 'roles' in body: _role_limit_from(res)
    told = (pause_from_heartbeat(res, phase, now) + move_from_heartbeat(phase, now) + confidentiality_from(res, phase, now)
            + pace_from(res, phase, now))
    lessons_erased_from(res)
    return reaped + told + (flush_attachments(now) if phase == 'tick' else [])


# ---------------------------------------------------------------- moved to another computer (PLN1215)
# Planou (PLN1213) answers a heartbeat or a poll (`?host=`) from the host an employee was moved off with
# "moved": {to_computer, at} and records nothing of it (no sign of life, no event handed out): the same agent key may
# still run here, and the agent must never run on two computers. Kept in data/planou-moved.json (where it went, when, seen
# when) with the cache/runner/runner.stopped mark, so the session's Stop hook (stop_guard.py) and the provisioner never
# bring the runner back; runner.sh leaves with the MOVED_PREFIX line and refuses to start while the file says moved
# (it asks Planou once first). While planou-moved.json exists nothing is acknowledged from here: an ack carries no host and
# would take events away from the new computer. A heartbeat answered without "moved" (moved back here in Planou)
# removes the file. An older Planou never answers "moved": nothing changes.
MOVED_FILE = 'planou-moved.json'
MOVED_PREFIX = '== MUDOU DE COMPUTADOR'


def _moved_path():
    return os.path.join(_S['root'], 'data', MOVED_FILE)


def moved_info():
    """The kept move ({to_computer, at, host, seen_at}), {} when the file exists but cannot be read (still moved), or
    None when this agent was not moved off this computer. A file written on another host (it came in an export package:
    the move was about that computer, never this one) is removed and counts as None, like the provisioner does."""
    if not _S['root'] or not os.path.exists(_moved_path()): return None
    try:
        with open(_moved_path()) as f: m = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(m, dict): return {}
    host = m.get('host')
    if isinstance(host, str) and host.strip() and host.strip().lower() != socket.gethostname().lower():
        try:
            os.remove(_moved_path())
            _log('warnings.log', f'AVISO (planou): data/planou-moved.json de outro computador ({one_line(host, 80)}), veio num '
                                 'pacote; ignorado e apagado')
        except OSError:
            pass
        return None
    return m


def moved_lines(m=None, unconfirmed=False):
    """The session's lines for a move: where the employee runs now, and what not to do here. unconfirmed: Planou did not
    answer now (runner.sh's start check), so the line tells the last "moved" it said and when, never "agora roda em"."""
    m = moved_info() if m is None else m
    to = one_line((m or {}).get('to_computer'), 80)
    if unconfirmed:
        at = str((m or {}).get('at') or '')
        try:
            at = datetime.fromisoformat(re.sub(r'(\.\d{6})\d+', r'\1', at.replace('Z', '+00:00'))).astimezone().strftime('%d/%m %H:%M')
        except ValueError:
            at = one_line(at, 40) or '?'
        where = f'mudou para {to or "outro computador"} (ultimo aviso do Planou em {at}); Planou sem resposta agora'
    else:
        where = f'agora roda em {to}' if to else 'agora roda em outro computador (ainda sem nome no Planou)'
    return [f'{MOVED_PREFIX}: {_S["instance"] or _S["agent"]} {where}; runner parado aqui',
            '-- nao relance o runner nem rode tick aqui. Para voltar: no Planou, mude o funcionario de volta para este '
            'computador e relance o runner']


def _moved_from(res, now=None):
    """Planou's "moved" in a heartbeat or events answer: keeps it (data/planou-moved.json and the runner.stopped mark) and
    returns the session's line; None when the answer has no "moved" (an older Planou, or the employee's own host)."""
    mv = res.get('moved') if isinstance(res, dict) else None
    if not isinstance(mv, dict) or not _S['root']: return None
    now = now or datetime.now(timezone.utc)
    old = moved_info() or {}
    to = mv.get('to_computer') if isinstance(mv.get('to_computer'), str) else None
    new = {'to_computer': to, 'at': str(mv.get('at') or ''), 'host': socket.gethostname(),
           'seen_at': old.get('seen_at') or now.isoformat(timespec='seconds')}
    try:
        if old != new:
            fileio.write_json(_moved_path(), new, ensure_ascii=False, indent=1)
            _log('warnings.log', f'AVISO (planou): funcionario levado para {to or "outro computador"} ({new["at"]}); '
                                 f'o runner deste computador ({new["host"]}) para', now)
        stopped = os.path.join(_S['root'], 'cache', 'runner', 'runner.stopped')
        if not os.path.exists(stopped): fileio.write(stopped, now.astimezone().strftime('%Y-%m-%dT%H:%M:%S') + '\n')
    except OSError:
        pass
    return moved_lines(new)[0]


def _moved_cleared(now=None):
    """A heartbeat answered without "moved": this computer is the employee's again, the kept move goes."""
    if moved_info() is None: return
    try:
        os.remove(_moved_path())
        _log('warnings.log', 'AVISO (planou): o Planou nao diz mais que o funcionario mudou de computador; '
                             'data/planou-moved.json apagado', now)
    except OSError:
        pass


# What the agent does with each event type (one entry per type; a new type from Planou is one more entry):
#   wake        the light loop prints it in `== PLANOU (n)` and wakes the session (the person answered something, handed
#               a task over or wrote to the agent). The person's edits to the agent's tasks (completed, reopened,
#               changed, deleted) wait for the heavy tick, which applies them to the state anyway (spec 13.2: waking for
#               every edit would cost tokens).
#   deliver     only the light loop delivers it, and it is acknowledged only after the runner printed it (ack-delivered);
#               the heavy tick never acknowledges past one not delivered yet
#   capability  the capability declared in the heartbeat: without it Planou does not offer the feature (a runner that does
#               not know the event would acknowledge it unread); OPT_IN ones also need the agent's config
EVENTS = {
    'decision_answered': {'wake': True}, 'approved': {'wake': True}, 'rejected': {'wake': True},
    'draft_sent': {'wake': True}, 'draft_discarded': {'wake': True}, 'alert_acknowledged': {'wake': True},
    'task_assigned': {'wake': True}, 'notify_agent': {'wake': True}, 'comment': {'wake': True},
    'user_message': {'wake': True, 'deliver': True, 'capability': 'user_message'},
    'task_queued_for_agent': {'wake': True, 'deliver': True, 'capability': 'task_queue'},
    'task_released': {'wake': True, 'deliver': True, 'capability': 'task_release'},
    'task_dequeued': {'wake': True},
    # the person answered a promise this agent brought (Planou PLN1218): OK, Fazer por mim or Ignorar (promise_line)
    'promise_answered': {'wake': True},
    # "Pedir ajuste" (Planou 0.38.0): wakes the session with the person's text; not `deliver`: the text is kept in
    # cache/planou/changes.json and printed again with the redelivery, so the heavy tick may apply and print it too
    'task_changes_requested': {'wake': True},
    # cost-cap pause (Planou 0.42.0): wakes the session with `== PAUSADO` / `== DESPAUSADO`; the state is kept in
    # cache/planou/pause.json (pause_note), so the heavy tick may print it too when the light loop did not
    'agent_paused': {'wake': True}, 'agent_resumed': {'wake': True},
    # a person called this agent with @name in a task comment (Planou PLN0240): delivered like a message, acknowledged
    # only after the session saw it (Planou calls only agents with `task_comment`, so a mention is never dropped unread);
    # the session answers by comment (`comentario PID --text -`), which is not taking the task
    'task_comment_mentioned': {'wake': True, 'deliver': True, 'capability': 'task_comment'},
    # an edit of the Papel tab (instructions, context, the behaviors on): not a wake type, the light loop never prints it
    # unapplied; the heavy tick hands it to the handler of set_docs_handler() (docs_ack answers Planou), which prints
    # `== PAPEL MUDOU` for the session. Without a handler (a plugin whose manifest is read only) it is acknowledged unread
    # (a change of the interval, kind "tick", is applied by the runner right after the light loop sees it: TICK_CHANGED)
    'agent_docs_changed': {},
    # the person confirmed the move to another computer (Planou PLN1389): wakes the session with `-- MUDANCA PEDIDA`; the
    # move is kept in cache/planou/move-requested.json (move_note) and holds new queue work until it ends (move_gate)
    'move_requested': {'wake': True},
    'task_completed': {}, 'task_reopened': {}, 'task_changed': {}, 'task_deleted': {}, 'task_restored': {},
}
WAKE_TYPES = tuple(k for k, v in EVENTS.items() if v.get('wake'))
DELIVER_TYPES = tuple(k for k, v in EVENTS.items() if v.get('deliver'))
CAPABILITIES = tuple(dict.fromkeys(v['capability'] for v in EVENTS.values() if v.get('capability')))
QUEUE_EVENTS = ('task_queued_for_agent', 'task_released', 'task_dequeued')
QUEUE_IN = ('task_queued_for_agent', 'task_released')
TASK_EVENTS = ('task_completed', 'task_reopened', 'task_changed', 'task_deleted', 'task_restored')
# the task fields a `changed` may carry ({field: {from, to}}, same format as the payload); the rest of the payload is the
# whole task as Planou has it
CHANGED_FIELDS = ('state', 'project_state', 'resolution', 'title', 'priority', 'due', 'deadline', 'estimate_h',
                  'remaining_h', 'assignee')
SEEN_DAYS = 7
MESSAGE_PREFIX = '-- MENSAGEM do usuario pelo Planou'
QUEUE_PREFIX = '-- FILA'
CHANGES_EVENT = 'task_changes_requested'
CHANGES_PREFIX = '-- AJUSTE PEDIDO'
COMMENT_EVENT = 'task_comment_mentioned'
COMMENT_PREFIX = '-- COMENTARIO'
COMMENT_TEXT_MAX = 10000


def _inbox():
    ib = _load('inbox.json', {})
    ib.setdefault('events', {}); ib.setdefault('printed', {}); ib.setdefault('pending_print', [])
    return ib


def _messages():
    """cache/planou/messages.json: the person's messages already delivered to the session ({message_id: {seq, at}}, kept
    SEEN_DAYS) and the seqs still to acknowledge (to_ack: printed, ack not confirmed yet)."""
    m = _load('messages.json', {})
    if not isinstance(m.get('delivered'), dict): m['delivered'] = {}
    if not isinstance(m.get('to_ack'), list): m['to_ack'] = []
    return m


def _message_id(ev):
    mid = (ev.get('payload') or {}).get('message_id')
    return str(mid) if mid not in (None, '') else f'seq-{ev.get("seq")}'


def delivered(ev):
    """True for a `deliver` event (a person's message) whose message_id already reached the session."""
    return ev.get('type') in DELIVER_TYPES and _message_id(ev) in _messages()['delivered']


def fetch(next_tick=None, poll_s=None, wait=None, info=None):
    """Brings the events not acknowledged yet into the local inbox (cache/planou/inbox.json) and returns the inbox.
    Raises PlanouError. The server keeps handing out an event until the heavy tick acknowledges it after applying it;
    the inbox (seq -> event) makes the light loop and the heavy tick see the same thing.

    wait=N (long poll): the server holds the request until an event comes or N seconds pass. `info`, a dict, gets
    'waited': the seconds the server honoured, or None when it ignored ?wait= (a Planou without long polling)."""
    ib = _inbox()
    known = [int(k) for k in ib['events']] + [int(k) for k in ib['printed']]
    q = []
    if known: q.append(f'after={max(known)}')
    if poll_s: q.append(f'poll_s={int(poll_s)}')
    q.append('host=' + urllib.parse.quote(socket.gethostname(), safe=''))   # PLN1215: Planou's lock by host
    wait = max(0, min(int(wait), MAX_WAIT_S)) if wait else 0
    if wait: q.append(f'wait={wait}')
    if next_tick:
        nt = datetime.fromtimestamp(int(next_tick), timezone.utc) if str(next_tick).isdigit() else next_tick
        q.append('next_tick_at=' + urllib.parse.quote(nt.isoformat() if hasattr(nt, 'isoformat') else str(nt)))
    headers = {}
    status, res = _call('GET', '/agent/events' + ('?' + '&'.join(q) if q else ''), timeout=(wait + 15) if wait else None,
                        headers=headers)
    if info is not None:
        raw = headers.get(WAIT_HEADER.lower())
        info['waited'] = int(raw) if raw is not None and str(raw).isdigit() else None
    if status != 204 and _moved_from(res): return ib     # PLN1215: moved off this computer, nothing handed out
    for ev in ([] if status == 204 or not res else res.get('events') or []):
        ib['events'].setdefault(str(ev['seq']), ev)
    _save('inbox.json', ib)
    return ib


def poll():
    """Events waiting for this agent, oldest first ([] when there are none or on failure). Also the "poll" sign of life."""
    if not active(): return []
    try:
        ib = fetch()
    except PlanouError:
        return []
    if moved_info() is not None: return []   # PLN1215: what came before the move is the new computer's to apply
    return [ib['events'][k] for k in sorted(ib['events'], key=int)]


def _when(p):
    """HH:MM of the answer. .NET sends 7 fractional digits, which fromisoformat (3.10) does not take: cut to 6."""
    raw = str(p.get('at') or p.get('effective_at') or p.get('ts') or '').replace('Z', '+00:00')
    raw = re.sub(r'(\.\d{6})\d+', r'\1', raw)
    try:
        return datetime.fromisoformat(raw).astimezone().strftime('%H:%M')
    except ValueError:
        return '?'


_CONTROL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')


def message_text(text):
    """The person's text for the session: control characters out, the first line after the prefix and every other line
    indented, so no line of it starts like a runner token (`== PLANOU (`, `FONTE QUEBRADA`, `EXIT=`)."""
    lines = _CONTROL.sub('', str(text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\t', '    ')).strip().split('\n')
    return '\n'.join([lines[0].strip()] + ['    ' + ln.rstrip() for ln in lines[1:]])


def one_line(text, limit=200):
    """Free text from the person (a task title) on a single line, control characters out."""
    return ' '.join(_CONTROL.sub(' ', str(text or '')).split())[:limit]


DEQUEUE_REASON = {'person': 'tirada da fila pelo usuario', 'closed': 'concluida', 'deleted': 'apagada',
                  'reassigned': 'passada a outro agente'}


QUEUED_BY = {'auto': 'vaga livre, projeto autonomo', 'agent': 'o agente se atribuiu', 'state': 'veio pela coluna do projeto'}


def queued_by(p):
    """Who put the task in the queue, for the queue line: the person (also when absent, an older Planou), the idle pull
    of an autonomous project (`auto`, with Planou's `reason`), the agent itself or a column owner (`state`)."""
    by = p.get('queued_by')
    if by == 'auto': return one_line(p.get('reason'), 80) or QUEUED_BY['auto']
    return QUEUED_BY.get(by, 'passada pelo usuario')


def _by_agent(who):
    return isinstance(who, dict) and who.get('kind') == 'agent'


def _requested_in_name(v):
    return one_line(v.get('name') if isinstance(v, dict) else v, 60) or None


def requested_by(who, kind=None, role=None, where=None):
    """Who asked for an adjustment, for the lines: `<role> <name>` when an agent sent the task back (Planou 0.43.0), the
    role being the event's `requested_by_role` (the agent's Funcao, Planou 0.49.0), else the column where it was asked
    (`requested_in.name`), else `revisor` (an older Planou); `pessoa` for the person's button (also when absent)."""
    if isinstance(who, dict): kind, name = who.get('kind'), one_line(who.get('name'), 80)
    else: name = one_line(who, 80)
    if kind == 'agent':
        label = one_line(role, 60) or _requested_in_name(where) or 'revisor'
        return f'{label} {name}' if name else label
    return 'pessoa'


def handoff_line(p, pr=None):
    """The tail of a released task that came by another agent's handoff (Planou PLN0106: `handed_off_by` {name, role,
    note} and `project_state` in the queue payload), or '' without it (the person or Planou queued it, or an older
    Planou). The part of this agent is the column's, not new work: a reviewer reviews (code-review), the owner of the
    release column after the review puts the branch in the release queue (batch-release). The note of the handoff is the
    branch when there is no PR (batch release)."""
    own = own_handoff(p)
    if own: return own_handoff_line(own, pr)
    by = p.get('handed_off_by')
    if not isinstance(by, dict) or not one_line(by.get('name'), 80):
        return ''
    who = ' '.join(x for x in (one_line(by.get('role'), 60), one_line(by.get('name'), 80)) if x)
    column = one_line(p.get('project_state'), 60)
    note = one_line(by.get('note'), 300)
    return (f'passada por {who}' + (f' para a coluna {column}' if column else '') + (f', com a PR: {pr}' if pr else '')
            + (f'; nota: {note}' if note else '')
            + ' -> nao e tarefa nova e nao pede worker de codigo: `fila ver` e seguir o comportamento da coluna (revisao:'
            + ' code-review, sem procurar a PR pelo PID; release: batch-release, `--release-queue add <branch> <PID>` e'
            + ' `fila in_review`)')


# ---------------------------------------------------------------- one instance does the whole cycle (PLN0281)
# The same agent may own the dev column and the review or QA column after it. Planou then hands the task to itself; since
# Planou 0.76.0 (PLN0286) the entry keeps who handed it off (this agent) and the note, like between agents, and
# request-changes sends it back to the dev column with the usual task_changes_requested (`requested_by` is this agent).
# The queue line tells the column's part from new work and the review or QA goes to a NEW worker, never the one that
# delivered (no self-approval); the rework goes back with `fila handoff` (an in_review to a next column of the same owner
# is no handoff). Nothing is kept locally: the queue entry says it.
INDEPENDENT_ROLES = {'code-review': 'revisao', 'acceptance-testing': 'QA'}


def column_role(name):
    """The behavior a column calls for, by its name: 'acceptance-testing' (QA, teste, homologacao, qualidade), 'code-review' (revisao,
    review), 'batch-release' (release, publicacao, deploy), or None when the name says none of them."""
    n = state_key(name)
    if not n: return None
    if re.search(r'\bqa\b|\btest|homolog|qualidade|quality', n): return 'acceptance-testing'
    if 'revis' in n or 'review' in n: return 'code-review'
    if 'release' in n or 'publica' in n or 'deploy' in n: return 'batch-release'
    return None


def mine(s, my_roles=None):
    """True when a project state (GET /agent/projects/{key}/states) is this agent's column: its owner is this agent
    (`owner.is_me`) or its owner is a role this agent declares (`owner_role`, PLN0284)."""
    if not isinstance(s, dict): return False
    if (s.get('owner') or {}).get('is_me') is True: return True
    r = role_name(s.get('owner_role'))
    return bool(r) and r in ((roles() or []) if my_roles is None else my_roles)


def _state_of(entry, name, now=None):
    """The state named `name` in the task's project (cached states, fresh for a handoff), or None."""
    data = project_states((entry or {}).get('project') or _S['project'], now, ttl=HANDOFF_STATES_TTL)
    col = state_key(name)
    return next((s for s in (data or {}).get('states') or [] if isinstance(s, dict) and col and state_key(s.get('name')) == col), None)


WHOAMI_TTL = timedelta(days=1)


def my_name(now=None):
    """This agent's name in Planou (GET /agent/whoami, cached a day in cache/planou/whoami.json), else the configured
    one: the assignee of a handoff to a role column names the agent that got it."""
    now = now or datetime.now(timezone.utc)
    hit = _load('whoami.json', {})
    at = _date_time(hit.get('at'))
    if hit.get('agent') and at and now - at < WHOAMI_TTL: return hit['agent']
    try:
        _, res = _call('GET', '/agent/whoami')
        name = one_line((res or {}).get('agent'), 80)
    except PlanouError:
        name = None
    if name: _save('whoami.json', {'agent': name, 'at': now.isoformat()})
    return name or hit.get('agent') or _S['agent']


def _handed_to_me(entry, res, now=None):
    """True when the handoff answer gives the task back to this same agent: the assignee is the owner marked `is_me` in
    the project's states, or the new column is one this agent owns; in a column owned by a role of this agent (PLN0284)
    the assignee is this agent itself (by its name in Planou)."""
    who = res.get('assignee') if isinstance(res.get('assignee'), dict) else {}
    if who.get('kind') != 'agent': return False
    data = project_states((entry or {}).get('project') or _S['project'], now, ttl=HANDOFF_STATES_TTL)
    col = state_key(res.get('project_state'))
    for s in (data or {}).get('states') or []:
        o = (s.get('owner') or {}) if isinstance(s, dict) else {}
        if o.get('is_me') is not True: continue
        if (who.get('id') and o.get('id') == who.get('id')) or (col and state_key(s.get('name')) == col): return True
    st = _state_of(entry, res.get('project_state'), now)
    if st and not st.get('owner') and mine(st):
        return bool(who.get('name')) and state_key(who.get('name')) == state_key(my_name(now))
    return False


def waiting_for_role(entry, res, now=None):
    """The role the task waits for after a handoff with no assignee (PLN0284: nobody with the column's role was free),
    or None when the answer has an assignee or the column is not owned by a role."""
    if not isinstance(res, dict) or res.get('state') != 'handoff' or res.get('assignee'): return None
    st = _state_of(entry, res.get('project_state'), now)
    return role_name((st or {}).get('owner_role'))


def is_me(name, now=None):
    """True when a name from Planou (handed_off_by, requested_by, an assignee) is this agent: the configured name, else
    its name in Planou (my_name, GET /agent/whoami cached a day)."""
    n = state_key(name)
    return bool(n) and (n == state_key(_S['agent']) or n == state_key(my_name(now)))


def _column_state(project, name, now=None):
    """The state named `name` in the project (cached states, STATES_TTL), or None."""
    col = state_key(name.get('name') if isinstance(name, dict) else name)
    if not col: return None
    data = project_states(project or _S['project'], now)
    return next((s for s in (data or {}).get('states') or [] if isinstance(s, dict) and state_key(s.get('name')) == col), None)


def _also_dev(project, column, now=None):
    """True when this agent also does the work before `column`: it owns a column whose "Ao terminar, vai para" is it, or
    it plays the dev role. A pure reviewer that gets a card the person dragged into its column is not reviewing its own
    work."""
    if 'dev' in (roles() or []): return True
    col = state_key(column)
    data = project_states(project or _S['project'], now)
    return any(mine(s) and col and state_key(s.get('next_state')) == col for s in (data or {}).get('states') or [])


def own_handoff(p, now=None):
    """{column, role, note, named} when the task (queue payload or entry) reached a review or QA column of this same agent
    by its own handoff, else None. Since Planou 0.76.0 (PLN0286) the entry says so: `handed_off_by` names this agent and
    carries the note (the branch). A column of a role that waited for a free agent and came back to this one has no
    `handed_off_by` (Planou keeps it only between different agents): a task that came by the column (`queued_by:
    "state"`) into a review or QA column of its own counts too, when this agent also does the work before it
    (_also_dev), so its review still goes to a new worker; a pure reviewer keeps the usual lines."""
    by = p.get('handed_off_by') if isinstance(p.get('handed_off_by'), dict) else None
    named = bool(by and one_line(by.get('name'), 80))
    if named and not is_me(by.get('name'), now): return None
    if not named and p.get('queued_by') != 'state': return None
    ps = p.get('project_state')
    column = one_line(ps.get('name') if isinstance(ps, dict) else ps, 60) or None
    st = _column_state(p.get('project'), column, now)
    role = BEHAVIOR_OF_ROLE.get(role_name((st or {}).get('owner_role'))) or column_role(column)
    if not named and not (role in INDEPENDENT_ROLES and mine(st) and _also_dev(p.get('project'), column, now)): return None
    note = (one_line(by.get('note'), 300) if named else None) or own_branch(p)
    return {'column': column, 'role': role, 'note': note or None, 'named': named}


def column_hint(p, now=None):
    """Under "planou.all_roles" (PLN0368): the tail that names the role of the column a released task came to, when its
    behavior is read on demand (code-review, acceptance-testing, batch-release), so the session reads that BEHAVIOR.md
    and opens the worker with the right brief; '' otherwise (an instance without all_roles keeps its lines as they were;
    a dev column is plain work, its behavior is read every session)."""
    if not _S['root'] or not column_roles.all_roles(_agent_config()): return ''
    ps = p.get('project_state')
    column = one_line(ps.get('name') if isinstance(ps, dict) else ps, 60) or None
    if not column: return ''
    st = _column_state(p.get('project'), column, now)
    r = role_name((st or {}).get('owner_role'))
    b = BEHAVIOR_OF_ROLE.get(r) if r else column_role(column)     # an explicit role (dev) wins over the column's name
    if b not in column_roles.ON_DEMAND: return ''
    who = 'o integrador leva' if b == 'batch-release' else 'o worker NOVO leva'
    return (f'; papel da coluna {column}: {column_roles.ROLE_OF[b]} (comportamento {b}, sob demanda: ler antes o '
            f'BEHAVIOR.md da linha "sob demanda {b}" do --load; {who} o bloco de `$A --brief <repo> --role {b}`)')


def own_handoff_line(own, pr=None):
    """The tail of a released task that this same agent handed to itself (another column of its own), or ''."""
    column, note, role = own.get('column'), own.get('note'), own.get('role')
    head = ('passada por voce mesmo (mesma instancia que desenvolve)' + (f' para a coluna {column}' if column else '')
            + (f', com a PR: {pr}' if pr else '') + (f'; nota: {note}' if note else ''))
    if role in INDEPENDENT_ROLES:
        what = INDEPENDENT_ROLES[role]
        ask = ('`fila ajuste` devolve a coluna do dev (DEVOLVIDA) e o retrabalho volta como -- AJUSTE PEDIDO' if own.get('named')
               else '`fila ajuste` responde SEM DEV (o Planou nao guardou a passagem): `fila blocked` com o ajuste')
        return (f'{head} -> nao e tarefa nova: `fila ver`, `fila started` e delegar a {what} a um worker NOVO ({role}, '
                f'`--brief --role {role}`; contexto limpo: so o pedido, a PR ou a branch e o criterio; nunca o worker que '
                f'entregou nem SendMessage a ele; a sessao nao faz a {what}); o parecer registra "{what} independente '
                f'(worker novo)"; ajuste pedido: {ask}')
    if role == 'batch-release':
        return (f'{head} -> nao e tarefa nova e nao pede worker de codigo: `fila ver` e seguir o batch-release '
                '(`--release-queue add <branch> <PID>` e `fila in_review`)')
    return ''          # any other own column (an analysis before A fazer, the dev's own): the usual lines, it is work


# Under "minimum" the note of a handoff never goes up (it is free text: a branch name may carry a client's name), so
# Planou's handed_off_by comes back without it. In a batch release with no PR the branch is all the new review worker
# has: the plugin keeps only that note, by task, in the instance's data/ (never sent), when the handoff gives the task
# back to this same agent, and reads it again in own_handoff, in the rework line and in `fila ajuste`. It goes away when
# the task is concluded or passed to someone else, and after OWN_BRANCH_DAYS.
OWN_BRANCH_FILE = 'planou_own_branches.json'
OWN_BRANCH_DAYS = 60


def _own_branch_path():
    return os.path.join(_S['root'], 'data', OWN_BRANCH_FILE)


def _own_branches():
    try:
        with open(_own_branch_path()) as f: d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return d.get('tasks') if isinstance(d, dict) and isinstance(d.get('tasks'), dict) else {}


def keep_own_branch(tid, pid, note, now=None):
    """Keeps the note of a handoff to this same agent (the branch) under "minimum", locally only."""
    note = one_line(note, 300)
    if not (tid or pid) or not note: return
    stamp = (now or datetime.now(timezone.utc))
    cut = (stamp - timedelta(days=OWN_BRANCH_DAYS)).isoformat()
    with fileio.locked(_own_branch_path()):
        tasks = {k: v for k, v in _own_branches().items() if isinstance(v, dict) and (v.get('at') or '') >= cut}
        tasks[tid or pid] = {'pid': pid, 'note': note, 'at': stamp.isoformat()}
        fileio.write_json(_own_branch_path(), {'tasks': tasks}, ensure_ascii=False, indent=1)


def forget_own_branch(tid, pid=None):
    if not os.path.exists(_own_branch_path()): return
    with fileio.locked(_own_branch_path()):
        tasks = _own_branches()
        keep = {k: v for k, v in tasks.items() if k != tid and not (pid and isinstance(v, dict) and v.get('pid') == pid)}
        if keep != tasks: fileio.write_json(_own_branch_path(), {'tasks': keep}, ensure_ascii=False, indent=1)


def own_branch(p):
    """The branch kept locally for a task (queue payload or entry) by keep_own_branch, or None."""
    if not _S['root'] or not isinstance(p, dict): return None
    tasks = _own_branches()
    tid, pid = p.get('task_id'), p.get('pid')
    rec = tasks.get(tid) if tid else None
    if not rec and pid: rec = next((v for v in tasks.values() if isinstance(v, dict) and v.get('pid') == pid), None)
    return one_line((rec or {}).get('note'), 300) or None


def own_cycle_ask(a, project=None, now=None):
    """True when an adjustment asked (a changes.json ask) came from this agent's own review or QA: asked by this same
    agent, or asked by the person in a review or QA column of this agent (Planou 0.76.0 sends both back to the dev column). The
    rework then goes back with `fila handoff`: an in_review to a next column of the same owner is no handoff."""
    if a.get('by_kind') == 'agent' and is_me(a.get('by'), now): return True
    st = _column_state(project, a.get('in'), now)
    role = BEHAVIOR_OF_ROLE.get(role_name((st or {}).get('owner_role'))) or column_role(a.get('in'))
    return role in INDEPENDENT_ROLES and mine(st)       # a plain own column with no next keeps in_review


def review_worker_after(ref, since):
    """True when a worker of role review (or other, the old way) was opened for this task (`fila worker-start --role review`) after `since` (when
    the task reached the own review or QA column): the independent worker that `fila done` stands for."""
    refs = {_norm_ref(x) for x in ref if x}
    for v in _workers()['workers'].values():
        if (isinstance(v, dict) and v.get('role') in ('other', 'review') and (v.get('started_at') or '') >= (since or '')
                and refs & {_norm_ref(t) for t in v.get('tasks') or []}):
            return True
    return False


def _author(a):
    """The name of a comment's author ({kind, id, name, display_name?}): the name given, else the canonical one."""
    a = a if isinstance(a, dict) else {}
    return one_line(a.get('display_name') or a.get('name'), 80) or ('agente' if a.get('kind') == 'agent' else 'pessoa')


def comment_line(p):
    """The lines of a comment with @ to this agent (task_comment_mentioned): the person's text and how to answer."""
    pid, cid = one_line(p.get('pid'), 20), one_line(p.get('comment_id'), 40)
    ps = p.get('project_state')
    col = one_line(ps.get('name') if isinstance(ps, dict) else ps, 60)
    title = one_line(p.get('title'))
    return (f'{COMMENT_PREFIX} {pid} de {_author(p.get("author"))} ({_when(p)}{", editado" if p.get("edited") else ""}): '
            f'{message_text(p.get("text"))}\n    -> chamado com @ na tarefa {pid} "{title}"' + (f' ({col})' if col else '')
            + f": responder pelo comentario: `cat <<'FIM' | $PL comentario {pid} --text -"
            + (f' --reply-to {cid}' if cid else '') + f'`, a resposta nas linhas seguintes e `FIM` sozinho no fim (a conversa:'
            f' `$PL comentario {pid} --ver`); o comentario sozinho nao comeca nem pega tarefa (a que ja esta na fila do'
            ' agente segue a fila normal); visivel a pessoas: sem dado de cliente nem atribuicao')


# `released: false` (PLN0579): not a promise of a release. The `-- FILA LIBERADA` only comes for a task that waits for a slot;
# a task in review or blocked that came back by Desfazer (PLN0573) gets none, so the line says what to do in both cases.
WAITING_TEXT = ('NA FILA, nao comecar: sem `fila started`; espere a vaga (-- FILA LIBERADA) ou a resposta da pessoa '
                '(tarefa em revisao ou impedida que voltou por Desfazer nao recebe a liberacao)')


def line(ev):
    """One line of the `== PLANOU` block for an event (the same in the light loop and in the heavy tick)."""
    p, kind = ev.get('payload') or {}, ev.get('type')
    if kind == 'user_message':
        return f'{MESSAGE_PREFIX} ({_when(p)}): {message_text(p.get("text"))}'
    if kind in QUEUE_IN:
        extra = ', '.join(x for x in (queued_by(p),
                                      f'P{p.get("priority")}' if p.get('priority') else '',
                                      f'data {_date(p.get("due"))}' if _date(p.get('due')) else '',
                                      f'prazo {_date(p.get("deadline"))}' if _date(p.get('deadline')) else '') if x)
        head = f'{QUEUE_PREFIX}{" LIBERADA" if kind == "task_released" else ""} {one_line(p.get("pid"), 20)}: {one_line(p.get("title"))} ({extra})'
        if move_requested() or _S.get('move_in_block'):
            return f'{head} -> {MOVING_TEXT}'
        chg = rework_for(p, ev.get('seq'))
        if chg:
            # the task comes back after "Pedir ajuste": the same branch and PR, with the person's text as the brief
            asks = ''.join(f'\n    AJUSTE{" do " + requested_by(a.get("by"), a.get("by_kind"), a.get("by_role"), a.get("in")) if a.get("by_kind") == "agent" else ""}: '
                           f'{message_text(a.get("text"))}' for a in chg.get('asks') or [])
            if not released(p):
                return f'{head} -> RETRABALHO NA FILA, nao comecar: espera a vaga (vem -- FILA LIBERADA){asks}'
            pr = one_line(chg.get('pr_url') or p.get('pr_url'), 300)
            br = None if pr else own_branch(p)
            # an ask of this agent's own review or QA (PLN0286): an in_review to a next column of the same owner is no
            # handoff, so the rework goes back with `fila handoff` and the review is again a new worker's
            back = ('`fila handoff` (a revisao propria volta pela fila para um worker NOVO)'
                    if any(own_cycle_ask(a, p.get('project')) for a in chg.get('asks') or []) else '`fila in_review` de novo')
            return (f'{head} -> RETRABALHO (ajuste pedido), nao e tarefa nova: `fila started`, worker na mesma branch'
                    f'{f" ({br})" if br else ""} e na mesma PR{f" ({pr})" if pr else ""} atendendo o ajuste, depois {back}{asks}')
        pr = one_line(p.get('pr_url'), 300)
        if not released(p):
            return f'{head} -> {WAITING_TEXT}' + (f'; PR: {pr}' if pr else '')
        handed = handoff_line(p, pr)
        if handed:
            return f'{head} -> {handed}{column_hint(p)}'
        if p.get('queued_by') == 'agent' and act_queued(p.get('pid')):
            # `tarefa nova --fila` (PLN0726): the session opened it and already works on it; no worker for it
            return (f'{head} -> tarefa que a propria sessao abriu (`tarefa nova --fila`), nao e tarefa nova: sem worker '
                    f'novo; seguir o trabalho na sessao (`fila started {one_line(p.get("pid"), 20)}` se ainda nao mandou)')
        if pr:
            # a handoff brought the PR (Planou 0.43.0): the next owner (a reviewer) works on it, no search by the PID
            return (f'{head} -> tarefa da fila, com a PR: {pr}; `fila ver` para o detalhe e seguir o comportamento da '
                    f'coluna (revisao: code-review, sem procurar a PR pelo PID){column_hint(p)}')
        hint = column_hint(p) if p.get('queued_by') == 'state' else ''
        if hint:    # a task that waited in a review, QA or release column for a free agent: the column's part
            return f'{head} -> tarefa da coluna, nao e tarefa nova: `fila ver` para o detalhe{hint}'
        return (f'{head} -> tarefa da fila: `fila ver` para o detalhe; worker, PR em rascunho e parar ali (SKILL, Fila do agente)'
                + ('; o Planou tirou do backlog pela vaga livre: escopo sem clareza volta com `fila refinar`'
                   if p.get('queued_by') == 'auto' else ''))
    if kind == CHANGES_EVENT:
        pid, pr = one_line(p.get('pid'), 20), one_line(p.get('pr_url'), 300)
        by = requested_by(p.get('requested_by'), role=p.get('requested_by_role'), where=p.get('requested_in'))
        if _by_agent(p.get('requested_by')) and is_me(p['requested_by'].get('name')):
            by += ', voce mesmo: revisao independente'          # PLN0286: the own review or QA asked, the usual rework
        return (f'{CHANGES_PREFIX} {pid} ({by}): {message_text(p.get("text"))}\n    -> retrabalho de {pid}: nao mandar '
                f'progresso agora; quando vier -- FILA LIBERADA {pid}, retomar na mesma branch'
                + (f' e na mesma PR ({pr})' if pr else '') + ' atendendo este texto'
                + ('; o parecer completo esta na PR' if _by_agent(p.get('requested_by')) else ''))

    if kind == COMMENT_EVENT:
        return comment_line(p)
    if kind == MOVE_EVENT:
        return move_line(p)
    if kind == 'agent_paused':
        return pause_lines(p, p.get('in_progress'))
    if kind == 'agent_resumed':
        return resume_lines(p, _pause()['held'])
    if kind == 'task_dequeued':
        why = DEQUEUE_REASON.get(p.get('reason'), one_line(p.get('reason'), 40) or 'saiu')
        return f'{QUEUE_PREFIX} SAIU {one_line(p.get("pid"), 20)}: {one_line(p.get("title"))} ({why}) -> parar o trabalho nela'
    ref = ' '.join(x for x in (p.get('code'), p.get('task_pid')) if x)
    who = f'(voce, {_when(p)}' + (', confirmado)' if p.get('confirmed') else ')')
    if kind == 'decision_answered':
        # a question the session asked (pergunta): not an action of the daily page, nothing to close with --acao
        if ask_ref(ev).startswith('q-'): who += ' (pergunta da sessao)'
        if p.get('value') == 'other':          # free answer, in the person's own words
            return f'-- DECISAO {ref}: resposta livre "{p.get("note") or ""}" {who}'
        opt = f'opcao {p.get("value")}' + (f' "{p.get("option_text")}"' if p.get('option_text') else '')
        return f'-- DECISAO {ref}: {opt} {who}' + (f' nota: {p.get("note")}' if p.get('note') else '')
    if kind == PROMISE_EVENT:
        return promise_line(p, who)
    if kind == 'approved':
        # Phase 3 hard rule: the approval only records the OK; nothing is sent because of it.
        return (f'-- APROVADO {ref}: {p.get("title")} {who} -> OK registrado; nada foi enviado. '
                f'O envio segue pelo fluxo de hoje, com o usuario')
    if kind == 'rejected':
        return f'-- RECUSADO {ref}: {p.get("title")} {who} -> nao executar'
    if kind == 'draft_sent':
        final = p.get('final_text')
        return f'-- ENVIEI {ref}: rascunho enviado pelo usuario {who}' + (f'; texto final: {final}' if final else '')
    if kind == 'draft_discarded':
        return f'-- DESCARTADO {ref}: rascunho descartado pelo usuario {who}'
    if kind == 'alert_acknowledged':
        return f'-- ALERTA VISTO {ref}: {p.get("title")} {who}'
    if kind == 'notify_agent':
        return f'-- AVISAR AGENTE {p.get("about_agent")}: {p.get("title")} ({p.get("code")}) -> SendMessage para a sessao dele'
    if kind == 'task_assigned':
        return f'-- ATRIBUIDA {p.get("pid")}: {p.get("title")} (pelo usuario)'
    return f'-- {str(kind).upper()} {p.get("pid") or ref}'


def poll_block(next_tick=None, poll_s=None):
    """The light loop's block (see poll_wait); '' when there is nothing new or on failure."""
    return poll_wait(next_tick, poll_s)[0]


def poll_wait(next_tick=None, poll_s=None, wait=None):
    """The light loop (spec 6.2): events that deserve waking the session and were never printed, as a `== PLANOU (n)`
    block, or ''. Never applies anything to the agent state; a failure goes to health.json and returns '' (the heavy tick
    reports a failure that lasts, with the runner's 60-minute rule), so a Planou outage does not wake the session every
    90 s. The printed seqs become final with cursor_commit(), once the block is in tick.out.

    The only acknowledgement here is for the person's messages: a message_id already delivered that comes again (at least
    once delivery) is not printed, only acknowledged, and an ack that failed after a delivery is retried. Never past a
    task event not applied yet (ack_delivered, PLN1224).

    Returns (block, how): POLL_LONG when the server honoured `wait` (the runner polls again right away), POLL_SHORT when
    it did not or no wait was asked (the runner sleeps its short interval), POLL_FAILED on failure (the runner backs off)."""
    if not active(): return '', POLL_SHORT
    info = {}
    try:
        ib = fetch(next_tick, poll_s, wait, info)
    except PlanouError as e:
        print(_failed(e.message if e.status else e), file=sys.stderr)
        return '', POLL_FAILED
    _ok()
    how = POLL_LONG if wait and info.get('waited') else POLL_SHORT
    if moved_info() is not None: return '', how     # PLN1215: runner.sh leaves on data/planou-moved.json
    msgs = _messages()
    new = []
    for k in sorted(ib['events'], key=int):
        # an adjustment is kept before any line is built: a redelivery in the same block is told apart as rework
        if ib['events'][k].get('type') == CHANGES_EVENT: changes_note(ib['events'][k])
    for k in sorted(ib['events'], key=int):
        ev = ib['events'][k]
        if k in ib['printed'] or ev.get('type') not in WAKE_TYPES: continue
        if move_known(ev):
            ib['printed'][k] = datetime.now(timezone.utc).isoformat()      # the same move again: told once
            continue
        if ev.get('type') in DELIVER_TYPES and _message_id(ev) in msgs['delivered']:
            ib['printed'][k] = datetime.now(timezone.utc).isoformat()      # the repeated one: never twice in the session
            if int(k) not in msgs['to_ack']: msgs['to_ack'].append(int(k))
            continue
        new.append(ev)
    ib['pending_print'] = [str(e['seq']) for e in new]
    _save('inbox.json', ib)
    _save('messages.json', msgs)
    if msgs['to_ack'] and not new: ack_delivered()
    if not new: return '', how
    # a move among the new events: the queue lines of the same block already say it (the note is written only when the
    # block reaches the session, in cursor_commit)
    _S['move_in_block'] = any(e.get('type') == MOVE_EVENT for e in new)
    try:
        return '\n'.join([f'== PLANOU ({len(new)})'] + [line(e) for e in new]), how
    finally:
        _S.pop('move_in_block', None)


def cursor_commit(now=None):
    """The block of the last poll_block() reached tick.out: those events never wake the session again. A person's message
    in it is delivered from now on (its message_id is never printed again) and waits for ack_delivered()."""
    ib = _inbox()
    msgs = _messages()
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    for k in ib['pending_print']:
        ib['printed'][k] = stamp
        ev = ib['events'].get(k) or {}
        queue_note(ev)
        changes_note(ev)
        pause_note(ev)
        move_note(ev)
        if ev.get('type') in DELIVER_TYPES:
            msgs['delivered'][_message_id(ev)] = {'seq': int(k), 'at': stamp}
            if int(k) not in msgs['to_ack']: msgs['to_ack'].append(int(k))
    ib['pending_print'] = []
    cut = ((now or datetime.now(timezone.utc)) - timedelta(days=SEEN_DAYS)).isoformat()
    msgs['delivered'] = {m: v for m, v in msgs['delivered'].items() if (v or {}).get('at', '') >= cut}
    _save('inbox.json', ib)
    _save('messages.json', msgs)


def ack_ceiling(ib=None):
    """The highest seq the light loop may acknowledge (PLN1224), or None when nothing in the inbox holds it back. The
    cursor is cumulative: an ack covers every event before it, and a task event the light loop only read waits for the
    heavy tick to apply it. Acknowledging past it would lose it when the employee moves to another computer (the old one
    stops before its heavy tick and the new one starts after the cursor; cache/ never travels). So the ceiling is the seq
    right before the first event of the inbox that is not a `deliver` event already delivered to the session. The heavy
    tick prunes what it applied and acknowledged, so whatever else is left in the inbox is still to apply."""
    ib = _inbox() if ib is None else ib
    for k in sorted(ib['events'], key=int):
        ev = ib['events'][k]
        if ev.get('type') in DELIVER_TYPES and delivered(ev): continue
        return int(k) - 1
    return None


def ack_delivered():
    """The runner printed tick.out: acknowledges the person's messages delivered in it, but never past an event not
    applied yet (ack_ceiling, PLN1224): a message after a task event waits for the heavy tick, which acknowledges both
    once it applied the task event. A seq the heavy tick already acknowledged (pruned from the inbox) leaves to_ack with
    no call. True when nothing failed (also when everything left waits for the heavy tick); False when the ack failed
    (retried on the next light loop)."""
    msgs = _messages()
    if not msgs['to_ack']: return True
    ib = _inbox()
    left = sorted(s for s in msgs['to_ack'] if str(s) in ib['events'])
    if left != sorted(msgs['to_ack']):
        msgs['to_ack'] = left
        _save('messages.json', msgs)
    if not left: return True
    top = ack_ceiling(ib)
    ready = [s for s in left if top is None or s <= top]
    if not ready: return True
    upto = max(ready)
    if not ack(upto): return False
    msgs['to_ack'] = [s for s in left if s > upto]
    _save('messages.json', msgs)
    return True


def ack(seq):
    if not active() or moved_info() is not None: return False      # PLN1215: the new computer's events stay there
    try:
        _call('POST', '/agent/events/ack', {'seq': int(seq)})
        return True
    except PlanouError:
        return False


def _prune(ib, upto, now=None):
    cut = ((now or datetime.now(timezone.utc)) - timedelta(days=SEEN_DAYS)).isoformat()
    ib['events'] = {k: v for k, v in ib['events'].items() if int(k) > upto}
    # printed seqs stay 7 days (a fetch after an ack never brings them back, but a lost ack would)
    ib['printed'] = {k: t for k, t in ib['printed'].items() if t >= cut or int(k) > upto}


def _norm(field, v):
    """A task field in a comparable form: dates as YYYY-MM-DD, a project state by its name as Planou compares it, an
    assignee by (kind, id), numbers as float."""
    if field in ('due', 'deadline'): return _date(v)
    if field == 'project_state': return state_key(v.get('name') if isinstance(v, dict) else v) or None
    if field == 'assignee':
        return (v.get('kind'), v.get('id')) if isinstance(v, dict) else (v or None)
    if field in ('priority', 'estimate_h', 'remaining_h') and v is not None:
        try: return float(v)
        except (TypeError, ValueError): return v
    return v


def _local_value(field, v):
    """The person's value as the agent keeps it (state.json, sent.json): dates as YYYY-MM-DD, a project state by name."""
    if field in ('due', 'deadline'): return _date(v)
    if field == 'project_state': return v.get('name') if isinstance(v, dict) else v
    return v


def local_values(entry, body):
    """The values the next sync will send for a task, the ones an event's `changed` is compared with (a field missing
    here always applies): the last body the agent tried to send (sent.json, conflicts included), else the known values
    of state.json that are not empty. A task Planou holds in backlog or in "Em refinamento" sends no state of its own."""
    if body is not None:
        local = {k: body[k] for k in CHANGED_FIELDS if k in body}
    else:
        local = {k: v for k, v in (entry or {}).items() if k in CHANGED_FIELDS and v is not None}
    if not local.get('project_state'): local.pop('project_state', None)
    if (entry or {}).get('backlog') or (entry or {}).get('refining'):
        for k in ('state', 'resolution', 'project_state'): local.pop(k, None)
    return local


def split_changed(p, local):
    """(applied, kept) of an event's `changed` ({field: {from, to}}): a field applies when the agent has no local value
    for it or its local value is the `from`; otherwise the local value did not go up yet and wins (the next sync resends
    it over the person's, with the event's version as base). A local value that already is the `to` agrees with the
    person (an adjustment asked, task_changes_requested, may have written it first). `applied` is {field: to}; `kept`
    lists the fields."""
    applied, kept = {}, []
    for field, ch in (p.get('changed') or {}).items():
        if field not in CHANGED_FIELDS or not isinstance(ch, dict): continue
        mine = _norm(field, local.get(field))
        if field in local and mine != _norm(field, ch.get('from')) and mine != _norm(field, ch.get('to')):
            kept.append(field)
        else:
            applied[field] = ch.get('to')
    return applied, kept


@_holding('state.json')
def apply_events(events, apply, on_ask=None, on_change=None, on_state=None):
    """Heavy tick: applies the person's changes to the agent state, prints what was not printed yet and acknowledges.

    Events are applied in `seq` order. `apply(code, status_label)` is the agent's "box ticked" handler (the same one the
    Notion page uses); it returns True when the agent state changed. Only then the event version is stored, so the next
    sync confirms the person's change; otherwise the server keeps what the person did (conflict) until the agent catches
    up. A reopened task comes as the label 'A fazer'.

    Fields changed (Planou `changed`, PLN0072): a task event that carries `changed` ({field: {from, to}}, `{}` for a new
    task or a change of section or tag only) applies only those fields; the rest of its payload is the whole task as
    Planou has it and would erase local values that did not go up yet (a local due becoming null). A field whose local
    value (what the agent last tried to send, sent.json, else state.json) is not the `from` keeps the local value: it
    is not applied, and the event version is stored so the next sync resends it. Without `changed` (older Planou) the
    whole payload applies, as before.

    `on_ask(event) -> bool` handles answers to asks (draft sent, approval, decision) in the agent state; optional.

    `on_change(code, payload, sent) -> bool` takes an edit (title, due date, state) into the agent state; `sent` is what
    the agent last sent for that task ({'title', 'due', 'state'}), so the handler can tell what the person changed. With
    `changed`, `payload` carries only the fields that apply (their `to`) besides pid, source_key, version, by and the
    like, and the handler is not called when none applies. Optional: without it the server keeps the person's values for
    good and the version is simply acknowledged.

    `on_state(code, name, sent) -> bool` takes a move to another state of the project (the event's `project_state` name,
    on a completed, reopened or changed task) when that name is not the one the agent last sent; optional. A deleted
    task is forgotten locally; the server never recreates it. A restored one (task_restored, from the Lixeira) is known
    again from its payload and otherwise handled as a changed task. Events already printed by the light loop are applied
    silently. A person's message (user_message) is never printed here: one already delivered by the light loop is only
    acknowledged; one not delivered yet stops the loop right before it (the ack goes up to the event before it, the rest
    waits for a later tick), since the cursor is cumulative and a message is acknowledged only after it reached the
    session. An `agent_docs_changed` goes to the handler of set_docs_handler() first; when it says its answer did not
    reach Planou, the loop stops right before it, as for a message not delivered yet. Returns lines for the tick output.
    """
    if not events: return []
    events = sorted(events, key=lambda e: int(e.get('seq') or 0))
    prefix = _S['agent'] + ':'
    st = _load('state.json', {})
    tasks = st.setdefault('tasks', {})
    kept_bodies = _load('sent.json', {})
    ib = _inbox()
    lines, last = [], None
    for ev in events:
        kind = ev.get('type')
        if kind in DELIVER_TYPES:
            if not delivered(ev): break       # the light loop delivers it; nothing from here on is applied or acknowledged
            last = ev.get('seq'); ib['printed'][str(last)] = datetime.now(timezone.utc).isoformat()
            queue_note(ev)
            changes_note(ev)
            continue
        if kind == DOCS_EVENT and _docs_handler[0] and not _docs_handler[0](ev):
            break                             # its answer did not reach Planou: it waits for a later tick (idempotent)
        last = ev.get('seq')
        queue_note(ev)
        changes_note(ev)
        printed = str(last) in ib['printed']
        p = ev.get('payload') or {}
        key = p.get('source_key') or ''
        if kind == CHANGES_EVENT:
            code = key[len(prefix):] if key.startswith(prefix) else None
            if code in tasks: _changes_to_state(code, p, tasks, kept_bodies, on_state)
            if not printed: lines.append(line(ev))
            ib['printed'][str(last)] = datetime.now(timezone.utc).isoformat()
            continue
        if kind not in EVENTS and key.startswith(prefix) and isinstance(p.get('changed'), dict):
            # a type this runner does not know yet, about one of its tasks: a task_changed (Planou's rule for older
            # runners), with only the fields of its `changed` (the rest of the payload would erase local values)
            kind = 'task_changed'
        if kind not in TASK_EVENTS:
            handled = bool(on_ask and on_ask(ev))
            if kind in ASK_ANSWERS:
                _answered(p.get('code'))
                if kind == PROMISE_EVENT: _promise_answered(p)
                # the answer to a refinement ask: Planou brings the task back to A fazer; the sync stops holding it
                for v in tasks.values():
                    if (v.get('refining') or {}).get('ask') == p.get('code'): v.pop('refining', None)
            if not printed:
                if kind == 'task_assigned' and not key.startswith(prefix):
                    lines.append(f'PLANOU: {p.get("pid")} atribuida a voce pelo usuario: {p.get("title")}')
                elif kind in WAKE_TYPES and not move_known(ev):
                    lines.append(line(ev) + (' -> aplicado' if handled else ''))
            pause_note(ev)              # after its line: the resume line reads the tasks held by the pause
            move_note(ev)
            ib['printed'][str(last)] = datetime.now(timezone.utc).isoformat()
            continue
        if not key.startswith(prefix): continue
        code = key[len(prefix):]
        restored = kind == 'task_restored'
        edit = kind in ('task_changed', 'task_restored')
        if restored:
            # back from the Lixeira: the agent knows the task again (the delete forgot it), with Planou's values as sent
            ps0 = p.get('project_state')
            tasks[code] = {**(tasks.get(code) or {}), 'pid': p.get('pid'), 'version': p.get('version'),
                           'title': p.get('title'), 'due': _date(p.get('due')), 'state': p.get('state'),
                           'project_state': ps0.get('name') if isinstance(ps0, dict) else ps0}
            if 'deadline' in p: tasks[code]['deadline'] = _date(p.get('deadline'))
        sent = tasks.get(code) or {}
        partial = 'changed' in p and kind != 'task_deleted'
        if partial:
            local = local_values(sent, kept_bodies.get(code))
            applied, held = split_changed(p, local)
            if 'state' in held and 'project_state' in local and 'project_state' not in held:
                # Planou derives the category from the named project state: a state the agent never really sent
                held.remove('state'); applied['state'] = p['changed']['state'].get('to')
            view = {k: v for k, v in p.items() if k not in CHANGED_FIELDS and k != 'changed'}
            view.update(applied)
        else:
            applied, held, view = None, [], p
        label = (STATUS_OF_RESOLUTION.get(p.get('resolution')) if kind == 'task_completed'
                 else REOPEN_LABEL_OF.get(p.get('state'), 'A fazer') if kind == 'task_reopened' else None)
        if 'state' in held: label = None          # the agent moved it meanwhile: its state goes up again
        if label and code.startswith(ACT_PREFIX):
            # the agent's own task (`tarefa nova`, PLN0396): no agent handler knows it; applied here for every agent
            act_state = _act_person(code, label, p.get('pid'))
            changed = act_state is not None
        else:
            act_state = None
            changed = bool(label) and bool(apply(code, label))
        if edit and on_change and (not partial or applied):
            changed = bool(on_change(code, view, sent))
        pv = view.get('project_state')
        ps = pv.get('name') if isinstance(pv, dict) else None
        if on_state and ps and kind != 'task_deleted' and state_key(ps) != state_key(sent.get('project_state')):
            changed = bool(on_state(code, ps, sent)) or changed
        if changed or edit or held:
            # from now on the person's values are what the agent "sent": the next edit is told apart from them. A field
            # the local value kept is not written: the stored version makes the next sync resend it over the person's
            tasks[code] = {**sent, 'pid': p.get('pid'), 'version': p.get('version')}
            if edit and not partial:
                tasks[code].update(title=p.get('title'), due=_date(p.get('due')), state=p.get('state'))
                if 'deadline' in p: tasks[code]['deadline'] = _date(p.get('deadline'))
            elif partial:
                for f in ('title', 'due', 'deadline', 'state'):
                    if f in applied: tasks[code][f] = _local_value(f, applied[f])
            if ps and on_state: tasks[code]['project_state'] = ps
            if act_state: tasks[code]['state'] = act_state
            if partial and code in kept_bodies:
                for f, v in applied.items():
                    if f in kept_bodies[code]: kept_bodies[code][f] = _local_value(f, v)
        if code in tasks and (kind in ('task_completed', 'task_reopened', 'task_deleted') or (kind == 'task_changed' and view.get('state'))):
            tasks[code].pop('reopened', None)
            if kind == 'task_reopened' and changed and label != 'A fazer':
                # the source only knows "open": the sync keeps the state Planou gave (no state in the body) while the item says A fazer
                tasks[code]['reopened'] = p.get('state')
        returned_at = None
        if code in tasks and kind == 'task_changed' and view.get('state') and 'state' not in held:
            # Aguardando -> A fazer (PLN0494): the look-again date came ("Voltou de Aguardando") or the person moved it.
            # The source may still say Aguardando; the sync follows Planou (payload) and goes on from this event's version
            was = ((p.get('changed') or {}).get('state') or {}).get('from') if partial else sent.get('state')
            if was == 'waiting' and view['state'] in ('todo', 'in_progress'):
                returned_at = datetime.now(timezone.utc).isoformat()
                # `until`: the look-again date the source had when it went back (what the agent last sent, else what
                # Planou had), so a different date later is told apart as a new wait (PLN0502)
                was_until = (sent.get('waiting') or {}).get('until') or ((p.get('changed') or {}).get('waiting_until') or {}).get('from')
                tasks[code]['returned'] = {'to': view['state'], 'at': returned_at, 'until': _date(was_until)}
            elif view['state'] == 'waiting': tasks[code].pop('returned', None)     # back in Aguardando: the item rules again
        if code in tasks and kind != 'task_deleted' and view.get('state'):
            # the person moved it: in or out of backlog, out of "Em refinamento"
            if view['state'] == 'backlog': tasks[code]['backlog'] = True
            else: tasks[code].pop('backlog', None)
            if view['state'] != 'waiting' or (ps and state_key(ps) != state_key(REFINEMENT)): tasks[code].pop('refining', None)
        elif kind == 'task_deleted':
            tasks.pop(code, None)
            if code.startswith(ACT_PREFIX) and p.get('pid') and (current_task() or '') == str(p['pid']).upper():
                current_task('-')       # the agent's own task, deleted by the person: the cost stops going to it
        what = {'task_completed': 'concluida', 'task_reopened': 'reaberta', 'task_changed': 'alterada', 'task_deleted': 'apagada',
                'task_restored': 'restaurada'}.get(kind, kind)
        if code in tasks and kind != 'task_deleted' and (p.get('assignee') or {}).get('self'):
            tasks[code]['self_sent'] = True     # already the agent's: a "pronta --self" mark sends no assignee again
        back = returned_at is not None
        who = ('pelo Planou (voltou de Aguardando)' if back and p.get('by') == 'auto'
               else 'pelo Planou (saiu do backlog pela vaga livre)' if (kind == 'task_changed' and p.get('by') == 'auto'
                                                                  and view.get('state') not in (None, 'backlog'))
               else 'pelo Planou' if p.get('by') == 'auto' else 'pelo usuario')
        if not printed:
            lines.append(f'PLANOU: {p.get("pid")} {what} {who}' + (' -> aplicado' if changed else '')
                         + (f' (mantido o valor local: {", ".join(held)})' if held else ''))
        ib['printed'][str(last)] = datetime.now(timezone.utc).isoformat()
    _save('state.json', st)
    if kept_bodies: _save('sent.json', kept_bodies)
    if last is not None and ack(last):
        _prune(ib, int(last))
    _save('inbox.json', ib)
    return lines


# ---------------------------------------------------------------- the agent's work queue ("Fila do agente")

def _queue():
    """cache/planou/queue.json: {"tasks": {task_id: payload + seq, received_at, state, pr_url}}. A task that left (dequeued,
    done, not_in_queue) stays as a tombstone ({"left": reason, "seq"}) so an older event applied later never brings it
    back."""
    q = _load('queue.json', {})
    if not isinstance(q.get('tasks'), dict): q['tasks'] = {}
    return q


def released(p):
    """A queue task the agent may start: released true, or absent (a Planou before task_release sends only those)."""
    return (p or {}).get('released') is not False


@_holding('queue.json')
def queue_note(ev, now=None):
    """Keeps queue.json in step with a queue event (idempotent: the light loop and the heavy tick may both see it)."""
    kind = ev.get('type')
    if kind not in QUEUE_EVENTS: return
    p = ev.get('payload') or {}
    tid = str(p.get('task_id') or p.get('pid') or '')
    if not tid: return
    seq = int(ev.get('seq') or 0)
    q = _queue()
    cur = q['tasks'].get(tid)
    if cur and int(cur.get('seq') or 0) >= seq and (cur.get('left') or kind in QUEUE_IN): return
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    if kind in QUEUE_IN:
        # task_released carries the whole payload too: it also stands in for an announcement the agent missed
        rel = kind == 'task_released' or released(p)
        q['tasks'][tid] = {**({} if cur is None or cur.get('left') else cur), **p, 'seq': seq, 'received_at': stamp,
                           'released': rel, 'state': 'sent' if rel else 'queued'}
    else:
        q['tasks'][tid] = {'pid': p.get('pid'), 'title': p.get('title'), 'left': p.get('reason') or 'dequeued', 'seq': seq, 'at': stamp}
        _stop_marker(p.get('pid'), now)          # the turns after this are no longer this task's
    cut = ((now or datetime.now(timezone.utc)) - timedelta(days=SEEN_DAYS)).isoformat()
    q['tasks'] = {k: v for k, v in q['tasks'].items() if not v.get('left') or (v.get('at') or '') >= cut}
    _save('queue.json', q)


def queue_tasks():
    """The queue tasks with this agent right now (oldest first), with the whole payload."""
    return sorted((v for v in _queue()['tasks'].values() if not v.get('left')), key=lambda v: int(v.get('seq') or 0))


# ---------------------------------------------------------------- cost-cap pause (agent_paused / agent_resumed, Planou 0.42.0)
#
# At 100% of its cost cap the agent is paused until the cycle turns, the person raises or removes the cap, or clicks
# Despausar. Planou hands out nothing new meanwhile; the runner prints `== PAUSADO (teto de custo)` and the session takes
# nothing new (no `fila started` on a new task, no pull from the backlog) and finishes what is in progress, or blocks it
# with a note (`fila blocked PID`, the task is then "held by the pause"). `agent_resumed` prints `== DESPAUSADO` with a
# `fila started` for each held task Planou still lists as blocked. A runner that starts while paused learns it from the
# heartbeat answer (`paused`) and prints the same banner on the next heavy tick.
#
# cache/planou/pause.json: {"paused": {reason, label, since, until, cap_usd, used_usd, percent, in_progress} or null,
# "seq": the last pause event noted, "held": [{task_id, pid, title}], "told": {since, session}: the pause the session
# was shown (the banner is printed again only for a new pause or a new session, never on every tick: each wake costs)}.

PAUSE_EVENTS = ('agent_paused', 'agent_resumed')
PAUSED_PREFIX = '== PAUSADO'
RESUMED_PREFIX = '== DESPAUSADO'
PAUSE_NOTE = 'parou no teto de custo'
PAUSED_EXIT = 5
RESUMED_HOW = {'cycle': 'o ciclo virou', 'cap': 'o usuario subiu ou tirou o teto', 'person': 'o usuario despausou'}


def _pause():
    st = _load('pause.json', {})
    if not isinstance(st, dict): st = {}
    if not isinstance(st.get('held'), list): st['held'] = []
    return st


def paused():
    """The pause in force ({reason, label, since, until, ...}) or None."""
    return _pause().get('paused') or None


def _refs(items):
    return [{'task_id': r.get('task_id'), 'pid': r.get('pid'), 'title': r.get('title')} for r in items or [] if isinstance(r, dict)]


def _instant(v):
    """A datetime for an ISO value (7 fractional digits and Z taken), or None."""
    try:
        return datetime.fromisoformat(re.sub(r'(\.\d{6})\d+', r'\1', str(v or '').replace('Z', '+00:00')))
    except ValueError:
        return None


def _same_instant(a, b):
    da, db = _instant(a), _instant(b)
    if da is None or db is None: return str(a or '') == str(b or '')
    if (da.tzinfo is None) != (db.tzinfo is None): return False
    return abs((da - db).total_seconds()) < 1


def _session_now():
    return _load('session.json', {}).get('session_id')


def _usd(v):
    try: return f'US$ {float(v):.2f}'
    except (TypeError, ValueError): return ''


def pause_lines(p, in_progress=None):
    """The `== PAUSADO (teto de custo)` banner with what to do, one line per task in progress."""
    label = one_line(p.get('label') or 'teto de custo', 40)
    cost = f'{_usd(p.get("used_usd"))} de {_usd(p.get("cap_usd"))}' if _usd(p.get('used_usd')) and _usd(p.get('cap_usd')) else ''
    if p.get('percent') is not None: cost = f'{cost} ({p.get("percent")}%)'.strip()
    until = when_label(p.get('until'))
    head = (f'{PAUSED_PREFIX} ({label})' + (f': {cost}' if cost else '') + (f', desde {when_label(p.get("since"))}' if when_label(p.get('since')) else '')
            + f'; volta sozinho {f"em {until} (fim do ciclo)" if until else "no fim do ciclo"}, antes se o usuario subir ou tirar o teto ou clicar Despausar')
    out = [head, '    -> nao pegar trabalho novo: nada de `fila started` em tarefa nova, `pronta --self` nem puxar do backlog '
                 '(as fontes seguem so registrando). Dizer ao usuario que o agente pausou no teto']
    refs = _refs(in_progress)
    for r in refs:
        pid = one_line(r.get('pid'), 20)
        out.append(f'    EM ANDAMENTO {pid}: {one_line(r.get("title"))} -> terminar (preferivel) e dizer que terminou mesmo '
                   f'pausado; se nao der para terminar, parar o worker e `fila blocked {pid} --note "{PAUSE_NOTE}"`')
    if not refs: out.append('    nenhuma tarefa da fila em andamento')
    return '\n'.join(out)


def _held_ids(items):
    return {str(x) for r in items or [] if isinstance(r, dict) for x in (r.get('task_id'), str(r.get('pid') or '').upper()) if x}


def resume_lines(p, held=()):
    """The `== DESPAUSADO` banner: a `fila started` for each task held by the pause that Planou still lists as blocked."""
    how = RESUMED_HOW.get(p.get('how')) or one_line(p.get('how'), 40) or 'fim da pausa'
    if p.get('how') == 'person' and when_label(p.get('until')): how += f', vale ate {when_label(p.get("until"))}'
    label = one_line(p.get('label') or 'teto de custo', 40) if p.get('reason') not in (None, 'cost_cap') else 'teto de custo'
    blocked = _held_ids(p.get('blocked'))
    retake = [h for h in held if isinstance(h, dict) and _held_ids([h]) & blocked]
    out = [f'{RESUMED_PREFIX} ({label}, {how}): pode pegar trabalho de novo; a fila volta a liberar']
    for h in retake:
        pid = one_line(h.get('pid'), 20)
        out.append(f'    RETOMAR {pid}: {one_line(h.get("title"))} -> travada pela pausa: `fila started {pid}` e o worker de '
                   f'volta na mesma branch')
    return '\n'.join(out)


@_holding('pause.json')
def pause_note(ev, now=None):
    """Keeps pause.json in step with agent_paused / agent_resumed (idempotent by seq). Called where the event reaches the
    session (cursor_commit, apply_events), so the pause it notes counts as told."""
    kind = ev.get('type')
    if kind not in PAUSE_EVENTS: return
    seq = int(ev.get('seq') or 0)
    st = _pause()
    if seq and seq <= int(st.get('seq') or 0): return
    p = ev.get('payload') or {}
    st['seq'] = seq
    if kind == 'agent_paused':
        st['paused'] = {**{k: p.get(k) for k in ('reason', 'label', 'since', 'until', 'cap_usd', 'used_usd', 'percent')},
                        'in_progress': _refs(p.get('in_progress'))}
        st['held'] = []
        st['told'] = {'since': p.get('since'), 'session': _session_now()}
    else:
        st['paused'], st['held'] = None, []
        st.pop('told', None)
        st['resumed'] = {'how': p.get('how'), 'at': (now or datetime.now(timezone.utc)).isoformat()}
    _save('pause.json', st)


@_holding('pause.json')
def pause_from_heartbeat(res, phase, now=None):
    """The heartbeat answer's `paused` (Planou 0.42.0): a pause not known here starts (a runner that starts while paused),
    none ends the local one silently (agent_resumed prints `== DESPAUSADO`; the held tasks wait for it). On the heavy
    tick (the only heartbeat whose lines reach the session) the banner is printed once per pause and session."""
    if not isinstance(res, dict): return []
    hb = res.get('paused') if isinstance(res.get('paused'), dict) else None
    st = _pause()
    cur = st.get('paused')
    changed = False
    if hb and not (cur and _same_instant(cur.get('since'), hb.get('since'))):
        mine = [v for v in queue_tasks() if released(v) and v.get('state') in ('sent', 'started')]
        st['paused'] = {**{k: hb.get(k) for k in ('reason', 'label', 'since', 'until')}, 'in_progress': _refs(mine)}
        changed = True
    elif not hb and cur:
        st['paused'] = None
        changed = True
    if phase == 'session_closed' and st.get('told'):
        # the session is gone (the runner stops or relaunches): the next one is told again, even before the transcript
        # pump rewrites session.json (the first heavy tick of a new runner runs right away)
        st.pop('told')
        changed = True
    out = []
    p, told, sid = st.get('paused'), st.get('told') or {}, _session_now()
    if phase == 'tick' and p and not (_same_instant(told.get('since'), p.get('since')) and (not sid or told.get('session') == sid)):
        out = [pause_lines(p, p.get('in_progress'))]
        st['told'] = {'since': p.get('since'), 'session': sid}
        changed = True
    if changed: _save('pause.json', st)
    return out


def _pause_gate(ref):
    """While paused: None when `fila started` may go (a task in progress when the pause came, not held by it, or one
    already started here), else the ESPERE line."""
    p = paused()
    if not p: return None
    try:
        tid, entry = _queue_entry(ref)
    except PlanouError:
        tid, entry = str(ref or ''), None
    ids = _held_ids([{'task_id': tid, 'pid': (entry or {}).get('pid') or ref}])
    held = ids & _held_ids(_pause()['held'])
    if not held and (ids & _held_ids(p.get('in_progress')) or (entry or {}).get('state') == 'started'): return None
    until = when_label(p.get('until'))
    return (f'ESPERE: agente pausado pelo teto de custo{f" ate {until}" if until else ""}. Nao comece tarefa nova'
            + (' nem retome a que travou pela pausa' if held else '') + '; ela segue na fila e volta quando vier == DESPAUSADO.')


# ---------------------------------------------------------------- move requested (move_requested, Planou PLN1389)
#
# The person confirmed that the employee goes to another computer. The runner wakes the session once with
# `-- MUDANCA PEDIDA <move> para <computer> (<host>)`: it finishes the step it is on, takes no new task and writes
# data/handoff.md; the provisioner of this computer (move_origin.py) exports the instance once the handoff is there (or
# after its wait) and stops the runner itself. Until the move ends, no new queue work: a `-- FILA ...` line says the move
# is in course and `fila started` of a task not started yet answers ESPERE (exit MOVING_EXIT).
#
# cache/planou/move-requested.json: {move_id, computer, host (the destination's), confirmed_at, seq, seen_at, here (this
# computer's hostname)}; cache/ never goes in the export package. A move that ends without going (cancelled, failed,
# expired) is marked "ended" by the provisioner (move_origin.end_request); the next heavy tick prints
# `== MUDANCA ENCERRADA` once and marks it "told". The ended note stays as a tombstone of that move (an event of it that
# comes again, its ack lost, never holds the queue again, and the provisioner never marks it twice) until a new move
# replaces it or MOVE_KEEP_H (Planou's Moves:KeepHours) pass; after that no note holds anything (a move that went
# stops this runner long before).
MOVE_EVENT = 'move_requested'
MOVE_FILE = 'move-requested.json'
MOVE_PREFIX = '-- MUDANCA PEDIDA'
MOVE_ENDED_PREFIX = '== MUDANCA ENCERRADA'
MOVE_KEEP_H = 24
MOVING_EXIT = 7
MOVING_TEXT = ('MUDANCA DE COMPUTADOR EM CURSO, nao comecar: sem `fila started`; a tarefa segue na fila e vai junto para o '
               'outro computador')
MOVE_ENDED_HOW = {'cancelled': 'cancelada', 'failed': 'falhou', 'expired': 'venceu'}


def _move_state():
    st = _load(MOVE_FILE, None) if _S['root'] else None
    return st if isinstance(st, dict) and isinstance(st.get('move_id'), str) and st['move_id'] else None


def _move_drop(why=None, now=None):
    try:
        os.remove(os.path.join(_cache_dir(), MOVE_FILE))
    except OSError:
        return
    if why: _log('warnings.log', f'AVISO (planou): {why}', now)


def move_requested(now=None):
    """The move in course ({move_id, computer, host, confirmed_at, ...}) or None: none noted, one the provisioner marked
    as ended, one noted on another computer (removed) or one older than MOVE_KEEP_H."""
    st = _move_state()
    if not st or st.get('ended'): return None
    here = st.get('here')
    if isinstance(here, str) and here and here.lower() != socket.gethostname().lower():
        _move_drop(f'{MOVE_FILE} de outro computador ({one_line(here, 80)}); ignorado e apagado', now)
        return None
    seen = _instant(st.get('seen_at'))
    if seen and seen.tzinfo and (now or datetime.now(timezone.utc)) - seen > timedelta(hours=MOVE_KEEP_H):
        return None
    return st


def move_settled(ev):
    """True for a move_requested this computer is the destination of: the move restored here (data/restored.json, written
    by --receive, has its move_id) or, failing that, the event's host (the destination's) is this computer. The origin
    may stop before its heavy tick acknowledged the event, and the destination reads from Planou's cursor with an empty
    cache/: the same event comes again there, and must neither wake the session nor hold its queue."""
    if ev.get('type') != MOVE_EVENT or not _S['root']: return False
    p = ev.get('payload') or {}
    mid = str(p.get('move_id') or '')
    try:
        with open(os.path.join(_S['root'], 'data', 'restored.json'), encoding='utf-8') as f: mark = json.load(f)
    except (OSError, ValueError):
        mark = None
    if mid and isinstance(mark, dict) and mark.get('move_id') == mid: return True
    host = p.get('host')
    return isinstance(host, str) and bool(host.strip()) and host.strip().lower() == socket.gethostname().lower()


def move_known(ev):
    """True for a move_requested already handled: its move is noted (a repeated event never wakes the session twice) or
    this computer is its destination (move_settled)."""
    if ev.get('type') != MOVE_EVENT: return False
    st = _move_state()
    if st and st.get('move_id') == str((ev.get('payload') or {}).get('move_id') or ''): return True
    return move_settled(ev)


def _move_where(p):
    computer, host = one_line(p.get('computer'), 80), one_line(p.get('host'), 80)
    if computer and host and computer.lower() != host.lower(): return f'{computer} ({host})'
    return computer or host or 'outro computador'


def move_line(p):
    """The `-- MUDANCA PEDIDA` line: what the session does while the provisioner waits for the handoff."""
    mid = one_line(p.get('move_id'), 40)[:8] or '?'
    return (f'{MOVE_PREFIX} {mid} para {_move_where(p)}: termine o passo atual, nao pegue tarefa nova (`fila started` '
            f'responde ESPERE), escreva data/handoff.md (o que esta em andamento, o que falta, onde parou) em ate 5 min; '
            f'o provisionador exporta sozinho depois dela: nao rode --export a mao')


def move_note(ev, now=None):
    """Keeps move-requested.json for a move_requested (idempotent by move_id). Called where the event reaches the session
    (cursor_commit, apply_events)."""
    if ev.get('type') != MOVE_EVENT or not _S['root']: return
    p = ev.get('payload') or {}
    mid = str(p.get('move_id') or '')
    if not mid or move_known(ev): return
    now = now or datetime.now(timezone.utc)
    _save(MOVE_FILE, {'move_id': mid, 'computer': p.get('computer'), 'host': p.get('host'),
                      'confirmed_at': p.get('confirmed_at'), 'seq': ev.get('seq'),
                      'seen_at': now.isoformat(timespec='seconds'), 'here': socket.gethostname()})


def move_from_heartbeat(phase, now=None):
    """On the heavy tick: a move the provisioner marked as ended (it did not go) prints `== MUDANCA ENCERRADA` once (the
    note stays, "told", as the tombstone of that move); a note older than MOVE_KEEP_H goes (a warning in warnings.log when
    it still held the queue)."""
    if phase != 'tick': return []
    st = _move_state()
    if not st: return []
    mid = one_line(st.get('move_id'), 40)[:8]
    seen = _instant(st.get('seen_at'))
    if seen and seen.tzinfo and (now or datetime.now(timezone.utc)) - seen > timedelta(hours=MOVE_KEEP_H):
        _move_drop(None if st.get('ended') else f'mudanca {mid} sem fim visto em {MOVE_KEEP_H} h; a fila volta a valer', now)
        return []
    if st.get('ended'):
        if st.get('told'): return []
        _save(MOVE_FILE, {**st, 'told': (now or datetime.now(timezone.utc)).isoformat(timespec='seconds')})
        how = MOVE_ENDED_HOW.get(st.get('ended')) or one_line(st.get('ended'), 40)
        return [f'{MOVE_ENDED_PREFIX} {mid} ({how}): o funcionario segue neste computador; a fila volta a valer: `fila ver` '
                f'para as liberadas que esperaram (retrabalho: mesma branch e PR) e `fila started`; a passagem '
                f'data/handoff.md fica como esta']
    move_requested(now)                 # a note written on another computer goes here
    return []


def move_gate(ref):
    """While a move is requested: None when `fila started` may go (a task already started here), else the ESPERE line."""
    st = move_requested()
    if not st: return None
    try:
        _tid, entry = _queue_entry(ref)
    except PlanouError:
        entry = None
    if (entry or {}).get('state') == 'started': return None
    return (f'ESPERE: mudanca para {_move_where(st)} em curso. Nao comece tarefa nova: ela segue na fila e vai junto; '
            'termine o passo atual e escreva data/handoff.md.')


# ---------------------------------------------------------------- weekly quota pace (PLN1281)
# The pace of the subscription's week (watch_core/pace.py): while the week is used above the share of it that passed,
# an agent with the gate on ("pace": {"enabled": true}, the default) and without the permission to exceed
# ("may_exceed": false, the default) starts no new work. The two options are the agent's own: the "pace" block of its
# config, or the employee's sheet in Planou, which wins: every heartbeat answer carries them ("pace") and they are kept
# in cache/planou/pace.json (the config file is never rewritten; a block that differs gets one AVISO on a tick).
# New work is `fila started` of a task that had not started and a new dev worker (`fila worker-start`, `worker start`
# with --role dev): both answer `ESPERE: acima do ritmo: ...` with exit PACE_EXIT. What is not new goes on: a task
# that already had a `started` accepted here (cache/planou/began.json, by task_id and pid, whatever the local queue
# says now: a task that comes back from `fila blocked`, a wait or the cost pause, is not new, and neither is one born
# started by `tarefa nova --fila` before the runner noted it), a rework (ajuste pedido), a task in a review, QA or release column, a review, integrator or other
# worker, and a dev worker of a task that already had one. The heartbeat tells Planou when the agent is holding
# ("pace": {"holding", "until", "used_pct", "pace_pct"}), for the employee's sheet.
PACE_EXIT = 6
BEGAN, BEGAN_DAYS = 'began.json', 60     # {TASK_ID or PID: when its first `started` was accepted here}, kept 60 days
HAD_WORKER = 'worker:'                   # same file, {worker:REF: when its first worker was registered here}: workers.json
                                         # forgets a closed worker in 7 days, and a task stopped longer is still not new


def pace_options():
    """The pace options in force for this agent: Planou's when it answered them, else the config's, else the defaults."""
    return pace.in_force(_S['root'], _agent_config().get('pace'))


def _pace_words(o):
    return f'enabled {str(o["enabled"]).lower()}, may_exceed {str(o["may_exceed"]).lower()}'


def pace_from(res, phase, now=None):
    """Takes the pace options of a heartbeat answer, in force right away. A "pace" block in the config that says
    otherwise gets one AVISO per pair of values, on a `tick` only (the other phases may drop their lines)."""
    got = res.get('pace') if isinstance(res, dict) else None
    if not (isinstance(got, dict) and all(isinstance(got.get(k), bool) for k in pace.KEYS)): return []
    server = pace.settings(got)
    block = _agent_config().get('pace')
    local = pace.settings(block) if isinstance(block, dict) else None
    line = None
    with _locked(pace.STATE):
        seen = _load(pace.STATE, {})
        if not isinstance(seen, dict): seen = {}
        pair = f'{_pace_words(local)}>{_pace_words(server)}' if local is not None and local != server else None
        warned = seen.get('warned') if pair else None
        if pair and pair != warned and phase == 'tick':
            warned = pair
            line = (f'AVISO (planou): ritmo da cota diverge: config "pace" diz {_pace_words(local)}; a ficha do Planou diz '
                    f'{_pace_words(server)}. Vale a ficha do Planou: mude la (ficha do funcionario) ou tire o bloco do config.')
        state = {'server': server, 'warned': warned}
        if state != seen: _save(pace.STATE, state)
    if not line: return []
    _log('warnings.log', line, now or datetime.now(timezone.utc))
    return [line]


def _pace_report(now):
    """The heartbeat's "pace": whether this agent is holding new work now; None without a reading of the quota."""
    try: return pace.report(pace_options(), now=now.timestamp())
    except Exception: return None


def _pace_delivered(tid, entry, now=None):
    """True when the queue task is work on a delivery already made: a rework (ajuste pedido), or a task that sits in a
    review, QA or release column."""
    if _change_of(tid, entry)[1]: return True
    ps = entry.get('project_state')
    column = one_line(ps.get('name') if isinstance(ps, dict) else ps, 60) or None
    if not column: return False
    try:
        st = _column_state(entry.get('project'), column, now)
    except PlanouError:
        st = None
    return (BEHAVIOR_OF_ROLE.get(role_name((st or {}).get('owner_role'))) or column_role(column)) in BEHAVIOR_OF_ROLE.values()


def _pace_entry(ref):
    try:
        tid, entry = _queue_entry(ref)
    except PlanouError:
        return None, None
    return tid, entry


def _pace_had_worker(ref):
    """True when a worker was already registered here for the task (the new one goes on with work in progress)."""
    r = _norm_ref(ref)
    if any(r in {_norm_ref(t) for t in v.get('tasks') or []} for v in _workers()['workers'].values() if isinstance(v, dict)):
        return True
    seen = _load(BEGAN, {})
    return isinstance(seen, dict) and _norm_ref(HAD_WORKER + r) in seen


def _pace_began_mark(refs, stamp):
    """An accepted `started`: the task began here (kept under its task_id and its pid; the first time stays)."""
    keys = {_norm_ref(r) for r in refs} - {''}
    with _locked(BEGAN):
        seen = _load(BEGAN, {})
        if not isinstance(seen, dict): seen = {}
        if keys <= set(seen): return
        cut = (datetime.now(timezone.utc) - timedelta(days=BEGAN_DAYS)).isoformat()
        seen = {k: v for k, v in seen.items() if isinstance(v, str) and v >= cut}
        for k in keys: seen.setdefault(k, stamp)
        _save(BEGAN, seen)


def _pace_began(ref, tid, entry):
    """True when a `started` of this task was already accepted here."""
    seen = _load(BEGAN, {})
    if not isinstance(seen, dict): return False
    return any(_norm_ref(r) in seen for r in (ref, tid, (entry or {}).get('pid'), (entry or {}).get('task_id')) if r)


def _pace_line(v):
    return (f'ESPERE: {v["line"]}. Nao comece tarefa nova nem abra worker novo ate la; o que ja esta em andamento, '
            'retrabalho, revisao, QA e integrador de entrega feita seguem.')


def pace_gate_started(ref, now=None):
    """None when `fila started` may go, else the ESPERE line (above the pace, gate on, no permission, new task). Not
    new: a task that already had a `started` here (in progress now, or coming back from `fila blocked`: a wait, the
    cost pause), or work on a delivery already made (_pace_delivered)."""
    v = pace.verdict(pace_options())
    if v['open']: return None
    tid, entry = _pace_entry(ref)
    if _pace_began(ref, tid, entry): return None
    if entry and (entry.get('state') == 'started' or _pace_delivered(tid, entry, now)): return None
    return _pace_line(v)


def pace_gate_worker(tasks, role, now=None):
    """None when the worker may be opened, else the ESPERE line: only a dev worker is new work, and not when one of
    its tasks already had a worker here or is work on a delivery already made (_pace_delivered). A task only marked
    started (`tarefa nova --fila`, or a `fila started` from before the pace was crossed) is still a new worker."""
    if WORKER_ROLES.get(str(role or '').strip().lower()) != 'dev': return None
    v = pace.verdict(pace_options())
    if v['open']: return None
    for t in tasks or []:
        t = str(t or '').strip()
        if not t: continue
        if _pace_had_worker(t): return None
        tid, entry = _pace_entry(t)
        if entry and _pace_delivered(tid, entry, now): return None
    return _pace_line(v)


@_holding('pause.json')
def pause_hold(tid, pid, title=None):
    """`fila blocked` while paused: the task is held by the pause and comes back with `fila started` on the resume."""
    st = _pause()
    if not st.get('paused'): return
    if _held_ids([{'task_id': tid, 'pid': pid}]) & _held_ids(st['held']): return
    st['held'].append({'task_id': tid, 'pid': pid, 'title': title})
    _save('pause.json', st)


# ---------------------------------------------------------------- "Pedir ajuste" (task_changes_requested, Planou 0.38.0)
#
# The person asks for an adjustment on a task in review that the agent did: the task goes back to the agent's queue
# (in front, within its priority) and waits for a slot like any other; meanwhile progress answers 409 not_in_queue. The
# text is kept in cache/planou/changes.json by task_id (the brief of the rework: same branch, same PR) through three
# phases: `pending` from the event until the queue releases the task again (task_queued_for_agent released or
# task_released with a higher seq), `rework` while the agent works on it, and a `cleared` tombstone (so a late copy of
# the event never brings it back) once the agent delivers again (in_review, done, handoff), the task leaves the queue
# (task_dequeued) or a 409 not_in_queue comes after the redelivery. The tombstones the agent's own actions leave (here and
# in queue.json) take the highest event seq already here (_high_water(), local files only, PLN0925), and `fila ver` ends
# the adjustment of a task Planou's queue no longer lists (events not fetched yet when the agent acted).

def _changes():
    c = _load('changes.json', {})
    if not isinstance(c.get('tasks'), dict): c['tasks'] = {}
    return c


def _project_state_name(v):
    return v.get('name') if isinstance(v, dict) else v


def _newer(version, known):
    """True when an event's version is not older than the known one (a version never goes back)."""
    try: return known is None or int(version) >= int(known)
    except (TypeError, ValueError): return False


def _queue_changes(tid, p, seq, now=None):
    """queue.json follows the adjustment: the task waits in the queue again (not released, local state
    `changes_requested`, so `fila ver` shows it and no progress is sent), with Planou's version and states."""
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    with _locked('queue.json'):
        q = _queue()
        cur = q['tasks'].get(tid)
        if cur and int(cur.get('seq') or 0) >= seq: return
        keep = {} if cur is None or cur.get('left') else cur
        entry = {**keep, **{k: p.get(k) for k in ('task_id', 'pid', 'source_key', 'title', 'progress_url') if p.get(k)},
                 'seq': seq, 'received_at': stamp, 'released': False, 'state': 'changes_requested',
                 'planou_state': p.get('state'), 'project_state': _project_state_name(p.get('project_state'))}
        if p.get('version') is not None and _newer(p.get('version'), keep.get('version')): entry['version'] = p['version']
        if p.get('pr_url'): entry['pr_url'] = p['pr_url']
        q['tasks'][tid] = entry
        _save('queue.json', q)


def changes_note(ev, now=None):
    """Keeps changes.json in step with an adjustment asked and with the queue events that end its wait (idempotent: the
    light loop, the heavy tick and `fila` may all see the same event). queue.json first, then changes.json (lock order)."""
    kind = ev.get('type')
    if kind != CHANGES_EVENT and kind not in QUEUE_EVENTS: return
    p = ev.get('payload') or {}
    tid = str(p.get('task_id') or p.get('pid') or '')
    if not tid: return
    seq = int(ev.get('seq') or 0)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    if kind == CHANGES_EVENT:
        c = _changes()['tasks'].get(tid)
        if c and c.get('phase') == 'cleared' and int(c.get('seq') or 0) >= seq: return
        _queue_changes(tid, p, seq, now)
    with _locked('changes.json'):
        c = _changes()
        cur = c['tasks'].get(tid)
        if kind == CHANGES_EVENT:
            if cur and cur.get('phase') == 'cleared' and int(cur.get('seq') or 0) >= seq: return
            if cur is None or cur.get('phase') == 'cleared': cur = {'asks': []}
            who = p.get('requested_by') if isinstance(p.get('requested_by'), dict) else {}
            # comment_id is null when an agent (a reviewer) asked: the text is no comment; dedup by seq then
            ask = {'text': str(p.get('text') or '')[:4000], 'comment_id': p.get('comment_id'), 'at': p.get('at'),
                   'by': one_line(who.get('name'), 80) or None, 'by_kind': who.get('kind') or 'person', 'seq': seq,
                   'by_role': one_line(p.get('requested_by_role'), 60) or None, 'in': _requested_in_name(p.get('requested_in'))}
            if not any(a.get('seq') == seq or (ask['comment_id'] and a.get('comment_id') == ask['comment_id'])
                       for a in cur['asks']):
                cur['asks'].append(ask)
            if cur.get('seq') is None or seq > int(cur['seq']):      # the same event again never undoes the rework
                cur.update(pid=p.get('pid'), title=p.get('title'), source_key=p.get('source_key'), seq=seq,
                           phase='pending', version=p.get('version'), state=p.get('state'),
                           project_state=_project_state_name(p.get('project_state')), noted_at=stamp)
                cur.pop('released_seq', None)
                if p.get('pr_url'): cur['pr_url'] = p['pr_url']
            c['tasks'][tid] = cur
        elif not cur or cur.get('phase') == 'cleared' or seq <= int(cur.get('seq') or 0):
            return
        elif kind == 'task_dequeued':
            c['tasks'][tid] = {'pid': cur.get('pid'), 'phase': 'cleared', 'why': 'dequeued', 'seq': seq, 'at': stamp}
        elif cur.get('phase') == 'pending' and (kind == 'task_released' or released(p)):
            cur.update(phase='rework', released_seq=seq)
        else:
            return
        cut = ((now or datetime.now(timezone.utc)) - timedelta(days=SEEN_DAYS)).isoformat()
        c['tasks'] = {k: v for k, v in c['tasks'].items() if v.get('phase') != 'cleared' or (v.get('at') or '') >= cut}
        _save('changes.json', c)


def _change_of(ref, entry=None):
    """(task_id, record) of the adjustment open (pending or rework) for a task_id, pid or the queue entry; (None, None)."""
    r = str(ref or '').strip().upper()
    pid = str((entry or {}).get('pid') or '').upper()
    for tid, v in _changes()['tasks'].items():
        if v.get('phase') not in ('pending', 'rework'): continue
        if r and r in (tid.upper(), str(v.get('pid') or '').upper()) or pid and pid == str(v.get('pid') or '').upper():
            return tid, v
    return None, None


def rework_for(p, seq):
    """The adjustment a queue event (re)delivers: an open one for the same task noted before the event. None for a new task."""
    tid, v = _change_of(p.get('task_id') or p.get('pid'))
    return v if v and int(v.get('seq') or 0) < int(seq or 0) else None


def changes_open():
    """The adjustments asked and not delivered again yet ({task_id: record}), for `fila ver`."""
    return {k: v for k, v in _changes()['tasks'].items() if v.get('phase') in ('pending', 'rework')}


def _clear_change(tid, why, now=None, seq=None, pid=None, upto=None):
    """Ends the adjustment of a task with a `cleared` tombstone. `seq` (the high water of _high_water(), read before the
    action) raises the tombstone's seq, and with it a tombstone is written even when no adjustment was noted here yet, so
    an older task_changes_requested applied late never reopens it (PLN0925). `upto` is a ceiling: an open adjustment
    noted (or released) above it is a newer round the runner noted after the caller looked, and stays as it is."""
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    with _locked('changes.json'):
        c = _changes()
        cur = c['tasks'].get(tid)
        top = max(int((cur or {}).get('seq') or 0), int((cur or {}).get('released_seq') or 0), int(seq or 0))
        if cur is None and not seq: return
        if (upto is not None and cur and cur.get('phase') != 'cleared'
                and max(int(cur.get('seq') or 0), int(cur.get('released_seq') or 0)) > int(upto)): return
        if cur and cur.get('phase') == 'cleared' and int(cur.get('seq') or 0) >= top: return
        c['tasks'][tid] = {'pid': (cur or {}).get('pid') or pid, 'phase': 'cleared',
                           'why': cur.get('why') if cur and cur.get('phase') == 'cleared' else why, 'seq': top, 'at': stamp}
        _save('changes.json', c)


def _high_water():
    """The highest event seq this agent already has here, read from local files only: the inbox (events and printed),
    the seqs of queue.json and changes.json and the person's messages delivered (messages.json). The inbox drops the
    acknowledged events, so the caches keep the high water after an ack.

    The agent's own marks (a task it delivered, concluded or saw leave the queue) take it as their seq. Planou sends no
    event when the agent concludes a task itself, so the mark is what stops an older event the heavy tick applies late
    (the light loop already brought it here, the heavy tick is behind) from bringing the task back; the seq of the local
    entry alone is not enough, since those events came after it (PLN0925). Read before the call that acts: what Planou
    sends because of the action itself (a handoff to this same agent) comes with a higher seq and still applies.

    Never a GET /agent/events: in Planou that read is a sign of life and a delivery (it marks the events delivered, pumps
    the queue as if the runner were alive and ends the silence alert), wrong precisely when the runner is down. Events
    the agent has not fetched yet (the runner down) are above it and still apply when the runner comes back; `fila ver`
    then drops what Planou's queue no longer lists (_forget_gone)."""
    ib = _inbox()
    seqs = [int(k) for k in ib['events']] + [int(k) for k in ib['printed']]
    for v in _queue()['tasks'].values(): seqs.append(int(v.get('seq') or 0))
    for v in _changes()['tasks'].values(): seqs += [int(v.get('seq') or 0), int(v.get('released_seq') or 0)]
    for v in _messages()['delivered'].values():
        if isinstance(v, dict): seqs.append(int(v.get('seq') or 0))
    return max(seqs, default=0)


def _left_entry(old, left, stamp, seq=None, pid=None):
    """The tombstone of a local queue entry: its seq is the entry's or the high water, the higher one."""
    old = old or {}
    return {'pid': pid or old.get('pid'), 'title': old.get('title'), 'left': left,
            'seq': max(int(old.get('seq') or 0), int(seq or 0)), 'at': stamp}


def _changes_to_state(code, p, tasks, kept_bodies, on_state=None):
    """The agent's own task (state.json) takes the adjustment's version, state and project state, so the next sync
    neither conflicts nor puts the task back in review. A version older than the known one changes nothing."""
    sent = tasks.get(code) or {}
    if not _newer(p.get('version'), sent.get('version')): return
    ps = _project_state_name(p.get('project_state'))
    if on_state and ps and state_key(ps) != state_key(sent.get('project_state')): on_state(code, ps, sent)
    entry = {**sent, 'pid': p.get('pid') or sent.get('pid'), 'version': p.get('version')}
    if p.get('state'): entry['state'] = p['state']
    if ps: entry['project_state'] = ps
    if p.get('state') and p['state'] != 'backlog': entry.pop('backlog', None)
    entry.pop('refining', None)
    tasks[code] = entry
    if code in kept_bodies:
        if p.get('state'): kept_bodies[code]['state'] = p['state']
        if ps: kept_bodies[code]['project_state'] = ps


def _wait_changes(tid, entry, ref=None):
    """Raises PlanouError changes_pending while an adjustment waits for the queue: no progress before the redelivery."""
    _, chg = _change_of(ref or tid, entry)
    if chg and chg.get('phase') == 'pending':
        pid = chg.get('pid') or ref or tid
        raise PlanouError(409, 'changes_pending', f'ajuste pedido em {pid}: a tarefa voltou para a fila e nada vai ao '
                          f'Planou por ela ate a nova entrega (-- FILA LIBERADA {pid})')


def _changes_arrived(tid, entry, ref=None):
    """After a 409 not_in_queue: an adjustment the runner has not noted yet may be why. Reads the local inbox and asks
    Planou for the events after it (best effort), noting only the adjustments among them. Read only: inbox.json is the
    runner's (a save from here could undo what its light loop printed), and nothing is acknowledged. True when one
    waits for this task."""
    ib = _inbox()
    evs = list(ib['events'].values())
    known = [int(k) for k in ib['events']] + [int(k) for k in ib['printed']]
    try:
        q = ([f'after={max(known)}'] if known else []) + ['host=' + urllib.parse.quote(socket.gethostname(), safe='')]
        _, res = _call('GET', '/agent/events?' + '&'.join(q))
        if not _moved_from(res): evs += (res or {}).get('events') or []
    except PlanouError:
        pass
    for ev in sorted(evs, key=lambda e: int(e.get('seq') or 0)):
        if ev.get('type') == CHANGES_EVENT: changes_note(ev)
    _, chg = _change_of(ref or tid, entry)
    return bool(chg and chg.get('phase') == 'pending')


def _queue_entry(ref):
    """(task_id, entry) of the local queue for a pid, task_id or source_key; the only task when ref is empty."""
    tasks = queue_tasks()
    if not ref:
        free = [v for v in tasks if released(v)] if len(tasks) > 1 else tasks
        if len(free) == 1: return str(free[0].get('task_id') or free[0].get('pid')), free[0]
        raise PlanouError(0, 'which_task', 'nenhuma tarefa da fila com o agente' if not tasks else
                          'mais de uma tarefa da fila com o agente: diga qual (PID)')
    r = str(ref).strip()
    for v in tasks:
        if r.upper() == str(v.get('pid') or '').upper() or r in (str(v.get('task_id')), v.get('source_key')):
            return str(v.get('task_id') or v.get('pid')), v
    return r, None


PROGRESS_STATES = ('started', 'in_review', 'done', 'blocked', 'handoff')
DONE_RESOLUTIONS = ('done', 'no_action', 'discarded')

# How old the project states may be when `fila done` decides between done and handoff: fresh, so an owner the person
# just set on a column is not missed (a missed one would close the task instead of passing it on).
HANDOFF_STATES_TTL = timedelta(minutes=2)


def owns_a_column(entry=None, now=None):
    """True when the task's project (the queue payload's `project`, else the configured one) has a state whose owner is
    this agent (`owner.is_me`, or `owner_role` a role it declares: mine()) and that has a `next_state` (Planou 0.27.0, "Dono da coluna e esteira"). The queue payload
    does not say the task's column, so this only gates the try: Planou moves the task by the column it is in, and answers
    409 no_next_state when that column has no next. False when unknown (no project, an older Planou, the route failed)."""
    data = project_states((entry or {}).get('project') or _S['project'], now, ttl=HANDOFF_STATES_TTL)
    my_roles = roles() or []
    return any(mine(s, my_roles) and s.get('next_state') for s in (data or {}).get('states') or [] if isinstance(s, dict))


MAX_HOURS = 100000


def _hours(name, value):
    if value is None or value == '': return None
    try: h = round(float(str(value).replace(',', '.')), 2)
    except ValueError: raise PlanouError(0, 'hours', f'{name}: numero de horas (ex.: 2.5)') from None
    if not 0 <= h <= MAX_HOURS: raise PlanouError(0, 'hours', f'{name}: de 0 a {MAX_HOURS} horas')
    return h


# The autonomy actions Planou accepts in `ask_first` of a blocked progress (AgentQueue.AutonomyAskFirst on the server).
ASK_FIRST_ACTIONS = ('code_on_branch', 'open_draft_pr', 'mark_ready_for_review', 'merge', 'message_people', 'touch_production', 'open_change_request')


def _ask_first(values):
    """`--ask-first` (repeatable, or comma separated) -> the validated list, in order and without repeats; None when empty."""
    out = []
    for v in values or ():
        for a in str(v).split(','):
            a = a.strip()
            if not a: continue
            if a not in ASK_FIRST_ACTIONS:
                raise PlanouError(0, 'ask_first', f'--ask-first: {a} nao existe; use {", ".join(ASK_FIRST_ACTIONS)}')
            if a not in out: out.append(a)
    return out or None


# The states a delivery goes up with: `self_review` (Planou PLN0542) only makes sense on them.
SELF_REVIEW_STATES = ('in_review', 'done', 'handoff')
SELF_REVIEW_MAX = 200           # Planou's limit, in UTF-16 units (C# string.Length): over it the whole progress is a 422
NOT_CHECKED = re.compile(r'n[ãa]o\s+conferi', re.I)


def _utf16(text):
    return sum(2 if ord(c) > 0xFFFF else 1 for c in text)


def _clip(text, limit):
    """`text` in at most `limit` UTF-16 units, with an ellipsis when something was cut."""
    if _utf16(text) <= limit: return text
    cut = text[:limit - 1]
    while _utf16(cut) > limit - 1: cut = cut[:-1]
    return cut.rstrip() + '…'


def _self_review(text):
    """One line within Planou's limit, or None when empty. Over the limit "Não conferi" is what must survive: the
    "Conferi" before it gives way; when "Não conferi" alone does not fit, its own end does."""
    text = ' '.join(str(text or '').split())
    if not text: return None
    if _utf16(text) <= SELF_REVIEW_MAX: return text
    found = NOT_CHECKED.search(text)
    if not found: return _clip(text, SELF_REVIEW_MAX)
    head, tail = text[:found.start()].rstrip(), text[found.start():]
    room = SELF_REVIEW_MAX - _utf16(tail) - 1              # the space between the two parts
    if room < 2: return _clip(tail, SELF_REVIEW_MAX)
    return f'{_clip(head, room)} {tail}' if head else _clip(tail, SELF_REVIEW_MAX)


def _self_review_refused(e):
    """A Planou older than the field that validates what it does not know (400/422 naming it, or naming nothing). A
    refusal of another field is not about this one: resending would only repeat it."""
    return e.status in (400, 422) and (not e.fields or 'self_review' in e.fields)


PR_CHECKS = ('passed', 'failed', 'running')


def _pr_checks(value):
    """The CI state of the PR as Planou takes it (0.114.1, PLN0475), or None when not given."""
    if value is None or value == '': return None
    v = str(value).strip().lower()
    if v not in PR_CHECKS: raise PlanouError(0, 'pr_checks', f'--pr-checks: {", ".join(PR_CHECKS)}')
    return v


def discover_pr_checks(pr_url, timeout=20):
    """The CI state of a PR read with `gh pr checks <url> --json bucket,state`: any fail/cancel -> failed, else any
    pending -> running, else (all pass or skipping) -> passed. None when there is no gh, no checks, a timeout or any
    error: the field is then simply not sent and the command goes on. gh exits non-zero while checks fail or pend but
    still prints the JSON, so the output is read whatever the exit code."""
    if not pr_url: return None
    try:
        try:
            import repo_discovery
        except ImportError:     # run as a module from elsewhere: the skill's scripts folder is the parent of watch_core
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            import repo_discovery
        env = repo_discovery.gh_env(_agent_config())    # the instance's gh account (its GH_CONFIG_DIR), not ours
    except ImportError: return None
    if not shutil.which('gh', path=env.get('PATH')): return None
    try:
        r = procgroup.run(['gh', 'pr', 'checks', str(pr_url), '--json', 'bucket,state'], timeout, text=True, env=env,
                          stdin=subprocess.DEVNULL)     # a timeout stops the children of gh too
        rows = json.loads(r.stdout or '[]')
    except (OSError, subprocess.SubprocessError, ValueError): return None
    if not isinstance(rows, list) or not rows: return None
    buckets = [str((x or {}).get('bucket') or '').lower() for x in rows if isinstance(x, dict)]
    if not buckets: return None
    if any(b in ('fail', 'cancel') for b in buckets): return 'failed'
    if any(b == 'pending' or not b for b in buckets): return 'running'
    return 'passed'


def pr_state(pr_url, timeout=20):
    """(state, None) with the PR's state read by `gh pr view <url> --json state` on the instance's gh account (MERGED,
    OPEN, CLOSED), or (None, reason) when it could not be read: no gh, no repo_discovery, a non-zero exit (gh pr view,
    unlike gh pr checks, prints no JSON then), a timeout or an answer that is no state. `fila done --final` reads it
    (PLN1199): only a PR seen MERGED concludes; anything else refuses."""
    try:
        try:
            import repo_discovery
        except ImportError:     # run as a module from elsewhere: the skill's scripts folder is the parent of watch_core
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            import repo_discovery
        env = repo_discovery.gh_env(_agent_config())    # the instance's gh account (its GH_CONFIG_DIR), not ours
    except ImportError: return None, 'sem o repo_discovery do plugin'
    if not shutil.which('gh', path=env.get('PATH')): return None, 'gh nao encontrado no PATH'
    try:
        r = procgroup.run(['gh', 'pr', 'view', str(pr_url), '--json', 'state'], timeout, text=True, env=env,
                          stdin=subprocess.DEVNULL)     # a timeout stops the children of gh too
    except (OSError, subprocess.SubprocessError) as e: return None, f'gh falhou ({one_line(str(e), 120) or type(e).__name__})'
    if r.returncode != 0:
        return None, f'gh falhou (saida {r.returncode}: {one_line(r.stderr or r.stdout, 160) or "sem mensagem"})'
    try: st = json.loads(r.stdout or '{}').get('state')
    except (ValueError, AttributeError): st = None
    if not isinstance(st, str) or not st.strip(): return None, 'gh nao disse o estado da PR'
    return st.strip().upper(), None


_CHANGES_SENT = {'list': None}          # the `changes` the last progress delivered (None: the field did not go)


def changes_sent():
    """The `changes` list the last progress() delivered, as it went (after the confidentiality and the 256 KB cut); None
    when the field did not go (no list, "minimum", a Planou that refused it, or a fall back to done)."""
    return _CHANGES_SENT['list']


def progress(state, ref=None, pr_url=None, note=None, now=None, estimate_h=None, remaining_h=None, ask_first=None,
             resolution=None, pr_checks=None, self_review=None, no_code=False, changes=None, final=False):
    """POST /agent/tasks/{id}/progress for a task of the agent's queue (ref: pid, task_id or source_key; empty = the only
    one). started when the work begins; in_review with the draft PR (pr_url); done concludes the task; blocked with a
    note opens a decision in "Precisa de você" (the note never goes up under "minimum"). Returns the server answer.

    Handoff (Planou 0.27.0): when the agent owns a column with a next state in the task's project (owns_a_column), done
    is sent as `handoff`: Planou moves the task to the column's "Ao terminar, vai para" and to that column's owner (the
    answer has `state: "handoff"`, `project_state` and `assignee`), or concludes it when the next state is closed (the
    answer says `done`). A 409 no_next_state (the task sits in a column with no next) falls back to done. `handoff`
    asked explicitly never falls back. A 409 not_in_queue (the task left the queue)
    drops it locally and raises PlanouError with code not_in_queue: stop the work.

    Time (Planou 0.26.0, "Tempo no sync"): `estimate_h` (the agent's estimate, sent with started) and `remaining_h`
    (what is left, on every step); done without hours sends remaining_h 0. completed_h is never sent: Planou measures it
    from the cost turns tied to the task (watch_core.turns, through the current-task marker set here). An hour the
    person changed stays hers (`ignored_fields` in the answer).

    Resolution (PLN0434, PLN0445): `resolution` discarded or no_action on a done never becomes a handoff: the task concludes
    at once, from whatever column it sits in, instead of walking the review and release columns. Planou 0.105.0 accepts
    `resolution` (done|no_action|discarded) in the progress body only with state done (other state or a bad value is a
    422), so it goes up only when the request sent is `done`, never on a handoff. Without it the server closes as done.

    No code (PLN0693, `fila done --no-code`): a task delivered without branch or PR (an investigation, a file attached)
    concludes at once as done, resolution done, never a handoff to the review and release columns. It refuses (PlanouError
    no_code) with a `pr_url` given or already on the queue entry: a task with a PR walks the review.

    Final (PLN1199, `fila done --final`): the delivery is over (the PR went in after its review, or the release is out)
    and the agent owns the next column: concludes at once as done, resolution done, never a handoff. With a PR (given or
    on the entry) it goes only when pr_state() reads MERGED; an open or closed PR, no gh or a gh failure refuses
    (PlanouError final) before any call. Without a PR (a batch release closes after the deploy) it goes, with an AVISO on
    stderr when the task did not come by a handoff (no `handed_off_by`, no own_handoff). Without the flag the handoff to
    the agent's own next column queues the task again, and a second `fila done` gets 409 not_in_queue until Planou sends
    it back with a free slot, so the card ended up closed through the person's /api instead.

    `ask_first` (blocked only): the autonomy actions that made the agent stop (ASK_FIRST_ACTIONS); Planou then shows
    "O agente parou no limite da autonomia". An action name is no free text, so it goes up under "minimum" too.

    `self_review` (Planou PLN0542; in_review, done and handoff): what the delivery checked and did not, one line with
    "Conferi: ... Não conferi: ...". Free text, so it never goes up under "minimum". The delivery matters more than the
    line: a Planou that refuses the field gets the same progress again without it, and an AVISO goes to stderr.

    `changes` (Planou PLN1181; in_review and handoff): what changed, file by file, as delivery_changes.build makes it
    from the worker's list and the local diff. It goes only on a request sent as in_review or handoff (a done, or the
    fall back to done, never carries it: Planou refuses it there), shaped by the level in force (delivery_changes.
    for_level: nothing under "minimum", no patch under "title"). None sends no field (the list Planou keeps stays). A
    Planou that refuses it gets the same delivery without it, like the self_review. changes_sent() says what went."""
    _CHANGES_SENT['list'] = None
    pr_checks = _pr_checks(pr_checks)       # any state (Planou 0.114.1): the CI state shown on the delivery line
    ask_first = _ask_first([ask_first] if isinstance(ask_first, str) else ask_first)
    if ask_first and state != 'blocked': raise PlanouError(0, 'ask_first', '--ask-first so vale com `fila blocked`')
    if state not in PROGRESS_STATES: raise PlanouError(0, 'state', f'estado {state}: use {", ".join(PROGRESS_STATES)}')
    if self_review and state not in SELF_REVIEW_STATES:
        raise PlanouError(0, 'self_review', '--self-review so vale com `fila in_review|done|handoff`')
    if changes and state not in delivery_changes.STATES:
        raise PlanouError(0, 'changes', '--changes so vale com `fila in_review|handoff`')
    estimate_h, remaining_h = _hours('estimate_h', estimate_h), _hours('remaining_h', remaining_h)
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid, entry = _queue_entry(ref)
    _wait_changes(tid, entry, ref)
    # the note is free text the server shows as it came: under "minimum" it stays in the session (Planou then shows its
    # neutral "O agente parou e precisa de você para seguir."); the PR link goes up like any origin URL
    minimum = _S['confidentiality'] == 'minimum'
    local_note = note if minimum else None      # the branch of a handoff to itself stays here (keep_own_branch)
    if minimum: note = None
    review = None if minimum else _self_review(self_review)
    changed = delivery_changes.for_level(changes, _S['confidentiality'])
    files = []
    if note: note, files = without_paths(note)       # a file the note cites goes as an attachment (PLN0052)
    if state == 'started' and _S['confidentiality'] != 'minimum':
        files += [f for _, f in cited_files((entry or {}).get('description')) if f not in files]
    path = f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/progress'

    def body(sent):
        # done sends remaining 0; a handoff does not: the task goes on with the next owner
        rem = 0 if sent == 'done' and remaining_h is None else remaining_h
        b = {k: v for k, v in {'state': sent, 'pr_url': pr_url, 'note': note}.items() if v}
        b.update({k: v for k, v in {'estimate_h': estimate_h, 'remaining_h': rem}.items() if v is not None})
        if ask_first: b['ask_first'] = ask_first
        if pr_checks: b['pr_checks'] = pr_checks
        if resolution and sent == 'done': b['resolution'] = resolution
        if review: b['self_review'] = review
        if changed and sent in delivery_changes.STATES: b['changes'] = changed
        return b

    def send(sent):
        nonlocal review, changed
        refusals = []
        while True:
            try:
                answer = _call('POST', path, body(sent))
                break
            except PlanouError as e:
                if changed and sent in delivery_changes.STATES and delivery_changes.refused(e):
                    changed = None
                    refusals.append(f'o Planou recusou o O que mudou (changes, {e.status} {e.code}); a entrega foi sem ele')
                elif review and _self_review_refused(e):
                    review = None
                    refusals.append(f'o Planou recusou o self_review ({e.status} {e.code}); a entrega foi sem ele')
                else: raise
        for r in refusals: print(f'AVISO (planou): {r}', file=sys.stderr)
        _CHANGES_SENT['list'] = changed if changed and sent in delivery_changes.STATES else None
        return answer

    if resolution is not None and resolution not in DONE_RESOLUTIONS:
        raise PlanouError(0, 'resolution', f'--resolution: {", ".join(DONE_RESOLUTIONS)}')
    if resolution and state != 'done': raise PlanouError(0, 'resolution', '--resolution so vale com `fila done`')
    if no_code:
        if state != 'done': raise PlanouError(0, 'no_code', '--no-code so vale com `fila done`')
        if pr_url or (entry or {}).get('pr_url'):
            raise PlanouError(0, 'no_code', '--no-code recusado: a tarefa tem PR; ela segue pela revisao (`fila done` sem a flag)')
        resolution = resolution or 'done'
    if final:
        if state != 'done': raise PlanouError(0, 'final', '--final so vale com `fila done`')
        pr = pr_url or (entry or {}).get('pr_url')
        if pr:      # with a PR, only after its merge: the review is never skipped by the flag
            st, why = pr_state(pr)
            if why:
                raise PlanouError(0, 'final', f'--final recusado: nao deu para conferir o merge da PR ({why}). Confira '
                                              f'`gh pr view {pr} --json state` na conta gh da instancia e repita; sem '
                                              'merge, a tarefa segue pela revisao (`fila done` sem a flag)')
            if st != 'MERGED':
                raise PlanouError(0, 'final', f'--final recusado: a PR ainda nao entrou (estado {st}); a tarefa segue '
                                              'pela revisao (`fila done` sem a flag)')
        elif not (entry or {}).get('handed_off_by') and not own_handoff(entry or {}, now):
            # no PR (a batch release closes after the deploy): allowed, but a card that never passed a review column
            # must not close quietly
            print(f'AVISO (planou): {(entry or {}).get("pid") or ref or "a tarefa"} nao chegou por handoff (nao passou '
                  'pela revisao); `--final` conclui sem PR. Use so depois do release ou do deploy da entrega', file=sys.stderr)
        resolution = resolution or 'done'
    discarding = state == 'done' and (no_code or final or resolution in ('discarded', 'no_action'))
    sent = 'handoff' if state == 'done' and not discarding and owns_a_column(entry, now) else state
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    # a delivery, a conclusion or a 409 not_in_queue leaves marks that older events must not undo: the high water (local
    # files only) is read before the call, so what Planou sends because of it still applies
    hw = _high_water()
    # queue.json is read under its lock only after the answer: the runner may note events meanwhile (no lock over HTTP)
    try:
        try:
            _, res = send(sent)
        except PlanouError as e:
            if not (state == 'done' and sent == 'handoff' and e.status == 409 and e.code == 'no_next_state'): raise
            sent = 'done'                                           # the task's column has no next: conclude it
            _, res = send(sent)
    except PlanouError as e:
        if e.status == 409 and e.code == 'not_in_queue':
            if (entry or {}).get('refining'):
                # in "Em refinamento" the task waits for the person's answer; it comes back through the queue
                raise PlanouError(409, 'refining', 'a tarefa esta em refinamento: espere a resposta do pedido') from None
            if _changes_arrived(tid, entry, ref):
                # an adjustment asked: the task waits in the queue again, it did not leave
                _wait_changes(tid, entry, ref)
            ctid, _ = _change_of(ref or tid, entry)
            if ctid: _clear_change(ctid, 'not_in_queue', now, seq=hw)
            with _locked('queue.json'):
                q = _queue()
                if entry is not None or tid in q['tasks']:
                    q['tasks'][tid] = _left_entry(q['tasks'].get(tid), 'not_in_queue', stamp, seq=hw)
                    _save('queue.json', q)
            _stop_marker((entry or {}).get('pid'), now)
        elif e.status == 409 and e.code == 'not_released':
            with _locked('queue.json'):
                q = _queue()
                if tid in q['tasks']:
                    q['tasks'][tid].update(released=False, state='queued')
                    _save('queue.json', q)
        raise
    res = res or {}
    pid = res.get('pid') or (entry or {}).get('pid')
    # a rework sent as in_review whose column flows to another owner or to a role (Planou PLN0269/PLN0284) comes back
    # as a handoff: the task left this agent like any other handoff
    if sent == 'in_review' and res.get('state') == 'handoff': sent = 'handoff'
    # the key of the local queue and of changes.json is the task_id: a `fila done PID` with no local entry (the runner
    # had not noted the task yet) still leaves its marks under it
    key = str(res.get('task_id') or (entry or {}).get('task_id') or tid)
    if sent in ('in_review', 'done', 'handoff'):
        ctid, _ = _change_of(ref or tid, entry)          # delivered again: the adjustment is answered
        if ctid or hw: _clear_change(ctid or key, sent, now, seq=hw, pid=pid)
    with _locked('queue.json'):
        q = _queue()
        if sent in ('done', 'handoff'):
            left = 'handoff' if res.get('state') == 'handoff' else 'done'
            for k in dict.fromkeys((tid, key)):
                if k in q['tasks'] or (k == key and hw): q['tasks'][k] = _left_entry(q['tasks'].get(k), left, stamp, seq=hw, pid=pid)
        elif tid in q['tasks']:
            q['tasks'][tid].update(state=res.get('state') or state, pr_url=res.get('pr_url') or pr_url or q['tasks'][tid].get('pr_url'),
                                   progress_at=stamp)
            for k, v in (('estimate_h', estimate_h), ('remaining_h', remaining_h)):
                if v is not None: q['tasks'][tid][k] = v
        _save('queue.json', q)
    if sent == 'started': _pace_began_mark((tid, key, pid), stamp)      # PLN1281: from now on the task is not new work
    if minimum and sent in ('done', 'handoff'):
        back = res.get('state') == 'handoff' and (_handed_to_me(entry, res, now) or bool(
            waiting_for_role(entry, res, now) and mine(_state_of(entry, res.get('project_state'), now))))
        if back and local_note: keep_own_branch(res.get('task_id') or tid, pid, local_note, now)
        elif not back: forget_own_branch(res.get('task_id') or tid, pid)     # concluded, or with someone else
    if state == 'started' and pid: current_task(pid, now=now)
    elif state != 'started': _stop_marker(pid, now)
    if sent == 'done' and res.get('state') != 'handoff': _act_queue_done(pid, resolution, now)
    if files:
        attached = {os.path.basename(f): attach_file(pid or tid, f, now=now)[0] for f in files}
        res = {**res, 'anexos': attached} if isinstance(res, dict) else res
    return res


CHANGES_TEXT_MAX = 2000
# under "minimum" the reviewer's findings stay on the PR and in the session: Planou gets only this neutral text
CHANGES_MINIMUM_TEXT = 'Ajuste pedido na revisao: o parecer esta na PR.'
# without a PR (a batch release delivers only a branch) the findings are only in the agent's session
CHANGES_MINIMUM_NO_PR_TEXT = 'Ajuste pedido na revisao: o parecer esta na sessao do agente (entrega sem PR).'
# `to` of request-changes (Planou 0.49.0, PLN0164): author = whoever did the work (the first agent of the handoffs, the
# server's default), previous = whoever passed the task to the current column (the old behavior)
CHANGES_TO = ('author', 'previous')


def request_changes(text, ref=None, pr_url=None, now=None, to=None):
    """`fila ajuste` (Planou 0.43.0, PLN0139): the owner of a review column sends a task that came by another agent's
    handoff back to that agent (POST /agent/tasks/{id}/request-changes {"text", "pr_url"?}). The task goes back to the
    dev's column and to the front of the dev's queue as rework (same branch and PR); the reviewer's entry ends (done, no
    task_dequeued), so it is dropped here. pr_url absent keeps the task's. `to` (CHANGES_TO) goes only when given:
    absent, the server sends it to the author (Planou 0.49.0). Returns the server answer.
    Errors (PlanouError): 422 text empty or over 2000, pr_url not http(s) (checked here first); 409 not_in_queue (the
    task is not with the agent: dropped locally), not_released (wait), no_previous_owner (it did not come by a handoff)."""
    text = str(text or '').strip()
    if not text: raise PlanouError(0, 'text', 'diga o que ajustar (--text, ou --text - para ler do stdin)')
    if len(text) > CHANGES_TEXT_MAX: raise PlanouError(0, 'text', f'texto do ajuste acima de {CHANGES_TEXT_MAX} caracteres: resuma e deixe o parecer na PR')
    if pr_url and not re.match(r'https?://\S+$', str(pr_url).strip()): raise PlanouError(0, 'pr_url', '--pr-url: link http(s) da PR')
    if to is not None and to not in CHANGES_TO: raise PlanouError(0, 'to', f'--to: {" ou ".join(CHANGES_TO)}')
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid, entry = _queue_entry(ref)
    if _S['confidentiality'] == 'minimum':
        text = CHANGES_MINIMUM_TEXT if (pr_url or (entry or {}).get('pr_url')) else CHANGES_MINIMUM_NO_PR_TEXT
    body = {'text': text, **({'pr_url': str(pr_url).strip()} if pr_url else {}), **({'to': to} if to else {})}
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    # read before the call: the adjustment Planou sends back to this same agent (its own dev column) comes after it
    hw = _high_water()

    def drop(left, pid=None):
        with _locked('queue.json'):
            q = _queue()
            if entry is not None or tid in q['tasks']:
                q['tasks'][tid] = _left_entry(q['tasks'].get(tid), left, stamp, seq=hw, pid=pid)
                _save('queue.json', q)
        _stop_marker(pid or (entry or {}).get('pid'), now)

    try:
        _, res = _call('POST', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/request-changes', body)
    except PlanouError as e:
        if e.status == 409 and e.code == 'not_in_queue': drop('not_in_queue')
        raise
    res = res or {}
    drop('changes_requested', res.get('pid'))
    return res


TIME_STATES = ('started', 'in_review')


def update_time(ref=None, remaining_h=None, estimate_h=None, now=None, pr_checks=None):
    """`fila tempo`: sends the hours of a task without changing its state (the progress route needs one, so it resends
    the task's current state: started or in_review; a blocked task would rewrite its question, a task not started yet
    has no work to count). Returns the server answer."""
    pr_checks = _pr_checks(pr_checks)
    if remaining_h is None and estimate_h is None and not pr_checks:
        raise PlanouError(0, 'hours', 'diga --remaining-h e/ou --estimate-h (ou --pr-checks)')
    tid, entry = _queue_entry(ref)
    _wait_changes(tid, entry, ref)
    st = (entry or {}).get('state') or 'started'
    if st not in TIME_STATES:
        raise PlanouError(0, 'state', f'a tarefa esta em {st}: o tempo vai com o proximo passo (fila started|in_review|done)')
    return progress(st, ref, now=now, estimate_h=estimate_h, remaining_h=remaining_h, pr_checks=pr_checks)


DELIVERY_ROLES = {'dev': 'dev', 'integrator': 'integrator', 'integrador': 'integrator'}
DELIVERY_RESULTS = {'feito': 'done', 'parcial': 'partial', 'falhou': 'failed', 'done': 'done', 'partial': 'partial', 'failed': 'failed'}


def _count(name, value, limit):
    try: n = int(str(value).strip())
    except (TypeError, ValueError): raise PlanouError(0, name, f'--{name.replace("_", "-")}: numero inteiro') from None
    if not 0 <= n <= limit: raise PlanouError(0, name, f'--{name.replace("_", "-")}: de 0 a {limit}')
    return n


USAGE_KEYS = ('calls', 'input', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'output')


def _delivery_usage(usage):
    """The usage as Planou takes it: up to 20 models (names up to 80 characters), each with the known counters as
    non-negative integers; models with no tokens are left out."""
    out = {}
    for model, c in (usage or {}).items():
        name = str(model or '').strip()[:80]
        if not name or not isinstance(c, dict): continue
        counters = {}
        for k in USAGE_KEYS:
            try: n = int(c.get(k) or 0)
            except (TypeError, ValueError): n = 0
            counters[k] = min(max(n, 0), 10 ** 12)
        if any(counters[k] for k in USAGE_KEYS if k != 'calls'): out[name] = counters
    return dict(sorted(out.items(), key=lambda x: -sum(v for k, v in x[1].items() if k != 'calls'))[:20])


def worker_delivery(ref, role, tokens, steps, duration_ms, result, model=None, now=None, key=None, phases=None, usage=None):
    """`fila worker`: POST /agent/tasks/{id}/deliveries, one worker (subagent) that came back for the task (ref: pid,
    task_id or source_key), with what the session got from it: tokens, steps (tool uses), duration in ms, the result
    (feito, parcial, falhou) and the role (dev or integrator). Returns the server answer, or None when this Planou has
    no such route yet (404 without an error body: an older Planou; nothing is stored).
    The key of the worker opened by `fila worker-start` (PLN0220) goes as the delivery's key, and Planou closes that
    worker with the delivery: `key` given, else the one open here for the task and role (cache/planou/workers.json),
    else the one a delivery with these same values already closed (a repeat stays `unchanged`), else a key derived from
    the values (a worker never registered).
    phases (PLN0261): seconds per phase ({'model': 540.2, ...}, watch_core.phases), sent as `phases` and scaled down to the
    duration when they add up to more; they stay out of the derived key (the same worker measured again is the same).
    usage (PLN0101): the worker's raw usage per model (watch_core.phases.usage), sent as `usage` for Planou to price;
    also out of the key. A Planou without the field ignores it (unknown JSON members are skipped)."""
    if not ref: raise PlanouError(0, 'which_task', 'diga a tarefa (PID)')
    r = DELIVERY_ROLES.get(str(role or '').strip().lower())
    if not r:
        if WORKER_ROLES.get(str(role or '').strip().lower()):
            raise PlanouError(0, 'role', f'--role {role}: a entrega so aceita dev ou integrator; feche este worker com `worker end KEY --result ...`')
        raise PlanouError(0, 'role', '--role: dev ou integrator')
    res = DELIVERY_RESULTS.get(str(result or '').strip().lower())
    if not res: raise PlanouError(0, 'result', '--result: feito, parcial ou falhou')
    body = {'role': r, 'result': res, 'tokens': _count('tokens', tokens, 10 ** 12), 'steps': _count('steps', steps, 10 ** 6),
            'duration_ms': _count('duration_ms', duration_ms, 7 * 24 * 3600 * 1000)}
    m = clean_text(model or '', 80)
    if m: body['model'] = m
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid, entry = _queue_entry(ref)
    pid = (entry or {}).get('pid') or str(ref).strip()
    # the same report sent twice (a retry, the session repeating itself) finds the same row
    sig = hashlib.sha256(json.dumps([pid.upper(), body], sort_keys=True).encode()).hexdigest()[:32]
    if key is not None:
        key = str(key).strip()
        if not WORKER_KEY.match(key): raise PlanouError(0, 'key', '--key: de 1 a 200 caracteres, so letras, numeros e . _ : -')
    else:
        key = _worker_key_for({str(ref).strip(), pid, tid}, r, sig)
    body['key'] = key or 'worker:' + sig
    if now is not None: body['finished_at'] = now.isoformat()
    if phases:
        from . import phases as _phases
        fitted = _phases.fit({k: float(v) for k, v in phases.items() if k in _phases.KEYS and float(v) > 0}, body['duration_ms'])
        if fitted: body['phases'] = fitted
    if usage:
        sent = _delivery_usage(usage)
        if sent: body['usage'] = sent
    try:
        _, out = _call('POST', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/deliveries', body)
    except PlanouError as e:
        if e.status == 404 and e.code == 'http': return None
        raise
    if key: _worker_closed(key, res, sig=sig, now=now)
    return out or {}


# ---------------------------------------------------------------- workers in progress (Planou "Workers agora", PLN0219)
#
# The session registers each worker (subagent) it starts and closes it when it comes back, so the Fila tab shows who is
# working on what. `fila worker-start` (or `worker start`) generates the key, keeps it in cache/planou/workers.json with
# the session it came from and opens it on Planou (POST /agent/workers, idempotent by the key); the delivery with the same
# key (`fila worker`) closes it, and `worker end` closes one that has no delivery (no task, or role `other`). `worker
# ping` is the PATCH (label, tasks, sign of life: without a sign for 2 h Planou shows "sem noticia"). A terminal that
# dies without session_closed leaves its workers open on Planou until a delivery or an /end: the heavy tick of the next
# session closes the ones this cache still has open from a session that is gone (reap_workers). Planou's /end takes only
# done, partial or failed ("interrupted" is set by session_closed alone), so they go as failed and are kept here as
# interrupted. Closed entries stay WORKERS_KEEP (a repeated delivery without --key finds its key again).
# The worker's session is the caller's CLAUDE_CODE_SESSION_ID (the sessions/<pid>.json of an ancestor only without it):
# a stale session file of a reused pid once gave workers the session of another transcript, and the next tick closed
# them while they ran (PLN0917). So the reap closes only a worker whose session was once this agent's current session
# (cache/planou/sessions_seen.json, kept by the runner's transcript pump and by the reap); any other session gets one
# line in warnings.log and the worker stays open.

WORKER_ROLES = {'dev': 'dev', 'integrator': 'integrator', 'integrador': 'integrator', 'review': 'review',
                'code-review': 'review', 'revisao': 'review', 'other': 'other', 'outro': 'other'}
# The roles with no delivery route (POST /agent/tasks/{id}/deliveries takes dev and integrator only): they close with
# `worker end`.
WORKER_KEY = re.compile(r'^[A-Za-z0-9._:-]{1,200}$')
WORKER_TASKS_MAX = 20
WORKERS_KEEP = timedelta(days=7)
WORKER_LABELS = {'done': 'feito', 'partial': 'parcial', 'failed': 'falhou', 'interrupted': 'interrompido'}
SESSIONS_SEEN_MAX = 50


def _workers():
    w = _load('workers.json', {})
    if not isinstance(w, dict) or not isinstance(w.get('workers'), dict): w = {'workers': {}}
    return w


def _workers_save(w, now=None):
    cut = ((now or datetime.now(timezone.utc)) - WORKERS_KEEP).isoformat()
    w['workers'] = {k: v for k, v in w['workers'].items()
                    if isinstance(v, dict) and (v.get('state') == 'running' or (v.get('ended_at') or '') >= cut)}
    _save('workers.json', w)


def session_seen(sid, now=None):
    """Records sid as a session that was this agent's current one (cache/planou/sessions_seen.json, the last
    SESSIONS_SEEN_MAX): only a worker of one of these is closed by the reap."""
    sid = str(sid or '').strip()
    if not sid: return
    try:
        with _locked('sessions_seen.json'):
            seen = _load('sessions_seen.json', {})
            if not isinstance(seen, dict): seen = {}
            if sid in seen: return
            seen[sid] = (now or datetime.now(timezone.utc)).isoformat()
            _save('sessions_seen.json', dict(sorted(seen.items(), key=lambda kv: str(kv[1]))[-SESSIONS_SEEN_MAX:]))
    except OSError:
        pass


def _sessions_seen():
    seen = _load('sessions_seen.json', {})
    return set(seen) if isinstance(seen, dict) else set()


def _caller_session():
    """The Claude Code session running this command: CLAUDE_CODE_SESSION_ID (Claude Code sets it in the commands it
    runs); without it, the sessions/<pid>.json among the ancestors that still belongs to the process under that pid
    (transcript.find_session); else the one the runner last saw (cache/planou/session.json). None outside a session."""
    env = str(os.environ.get('CLAUDE_CODE_SESSION_ID') or '').strip()
    if env: return env[:200]
    try:
        from . import transcript
        d = transcript.find_session()
        if d and d.get('sessionId'): return str(d['sessionId'])
    except Exception:
        pass
    return _session_now()


def _norm_ref(x):
    return str(x or '').strip().upper()


def _worker_key_for(refs, role, sig):
    """The key of the local worker a delivery without --key belongs to: the one open for the task and role; else the one
    a delivery with the same values (sig) already closed. Two or more open: PlanouError (say --key)."""
    refs = {_norm_ref(x) for x in refs if x}
    ws = _workers()['workers']
    mine = [(k, v) for k, v in ws.items() if v.get('role') == role and refs & {_norm_ref(t) for t in v.get('tasks') or []}]
    running = [k for k, v in mine if v.get('state') == 'running']
    if len(running) > 1:
        raise PlanouError(0, 'key', f'{len(running)} workers abertos nesta tarefa e papel ({", ".join(sorted(running))}): diga --key')
    if running: return running[0]
    again = [k for k, v in mine if v.get('delivery_sig') == sig]
    return again[0] if again else None


def _worker_closed(key, result, sig=None, now=None):
    now = now or datetime.now(timezone.utc)
    with _locked('workers.json'):
        w = _workers()
        v = w['workers'].get(key)
        if v is None: return
        if v.get('state') == 'running': v.update(state='ended', result=result, ended_at=now.isoformat())
        if sig: v['delivery_sig'] = sig
        _workers_save(w, now)


def _worker_label(v):
    """The label that leaves the machine: under "minimum" only the role (the server shows "Worker <role>" anyway); the
    real label stays in workers.json."""
    return f'Worker {v["role"]}' if _S['confidentiality'] == 'minimum' else v['label']


def _worker_body(v, with_key=True):
    body = {'role': v['role'], 'tasks': list(v.get('tasks') or []), 'label': _worker_label(v), 'started_at': v['started_at']}
    if with_key: body['key'] = v['key']
    return body


def _new_worker_key(sid, tasks):
    head = re.sub(r'[^A-Za-z0-9]', '', str(sid or ''))[:8] or 'local'
    task = re.sub(r'[^A-Za-z0-9._-]', '-', str(tasks[0]))[:40] if tasks else 'w'
    return f'{head}:{task}:{secrets.token_hex(3)}'


def _role_refused(e):
    """The refusal (400/422) is about the worker's `role`: a Planou older than the review role."""
    if e.status not in (400, 422): return False
    fields = list(e.fields or [])
    if fields: return all(f == 'role' or f.startswith(('role[', 'role.')) for f in fields)
    return 'role' in str(e.code or '') or bool(re.search(r'\brole\b', str(e.message or '')))


def _worker_open(v):
    """POST /agent/workers for the local worker v. A Planou that refuses the role review (400/422 about `role`) gets the
    same worker as role other (v['role'] changes here too, so the reads of "other" keep working); returns the warning
    line of that fallback, else None. Any other refusal raises."""
    try:
        _call('POST', '/agent/workers', _worker_body(v))
        return None
    except PlanouError as e:
        if v.get('role') != 'review' or not _role_refused(e): raise
    v['role'] = 'other'
    _call('POST', '/agent/workers', _worker_body(v))
    return 'este Planou ainda nao tem o papel review: worker aberto como other'


def worker_start(tasks, role, label, now=None):
    """`fila worker-start` / `worker start`: registers a worker the session just started (tasks: pid, task_id or
    source_key, 0 to 20; role dev, integrator, review or other; label: what it is doing, one line). Returns (key, warning):
    the key is always kept here, so the delivery or `worker end` finds it even when Planou is off, old or down (the
    warning says so). A refusal by Planou (422: a task that is not the agent's, a bad label) raises PlanouError and
    keeps nothing."""
    r = WORKER_ROLES.get(str(role or '').strip().lower())
    if not r: raise PlanouError(0, 'role', '--role: dev, integrator, review ou other')
    lab = clean_text(label or '', 200)
    if not lab: raise PlanouError(0, 'label', '--label: o que o worker esta fazendo, numa linha')
    refs, seen = [], set()
    for t in tasks or []:
        t = str(t or '').strip()
        if t and _norm_ref(t) not in seen:
            seen.add(_norm_ref(t)); refs.append(t)
    if len(refs) > WORKER_TASKS_MAX: raise PlanouError(0, 'tasks', f'no maximo {WORKER_TASKS_MAX} tarefas por worker')
    now = now or datetime.now(timezone.utc)
    sid = _caller_session()
    key = _new_worker_key(sid, refs)
    v = {'key': key, 'role': r, 'tasks': refs, 'label': lab, 'session': sid, 'started_at': now.isoformat(),
         'state': 'running', 'sent': False}
    warning = None
    if not active():
        warning = 'Planou desligado para este agente: worker guardado so aqui'
    else:
        try:
            warning = _worker_open(v)
            v['sent'] = True
        except PlanouError as e:
            if e.status == 422 or (e.status == 404 and e.code != 'http'): raise
            warning = ('este Planou ainda nao tem a rota de workers (versao antiga)' if e.status == 404 else
                       f'Planou nao respondeu ({e.message}): worker guardado aqui, o `worker ping` tenta de novo')
    with _locked('workers.json'):
        w = _workers()
        w['workers'][key] = v
        _workers_save(w, now)
    if refs: _pace_began_mark([HAD_WORKER + x for x in refs], now.isoformat())   # PLN1281: outlives the 7 days above
    return key, warning


def _worker_local(key):
    key = str(key or '').strip()
    if not WORKER_KEY.match(key): raise PlanouError(0, 'key', 'key: de 1 a 200 caracteres, so letras, numeros e . _ : -')
    return key, _workers()['workers'].get(key)


def worker_ping(key, label=None, tasks=None, now=None, warnings=None):
    """`worker ping`: PATCH /agent/workers/{key} (label and tasks when given; the call is the worker's sign of life). A
    worker Planou never got (it was down at the start) is opened now instead (the fallback warning of an older Planou goes
    to the `warnings` list when given). Returns the server answer (None: Planou off)."""
    key, v = _worker_local(key)
    lab = None
    if label is not None:
        lab = clean_text(label, 200)
        if not lab: raise PlanouError(0, 'label', '--label: o que o worker esta fazendo, numa linha')
    refs = [str(t).strip() for t in tasks or [] if str(t or '').strip()] if tasks else None
    if refs is not None and len(refs) > WORKER_TASKS_MAX: raise PlanouError(0, 'tasks', f'no maximo {WORKER_TASKS_MAX} tarefas por worker')
    if v and v.get('state') != 'running': raise PlanouError(0, 'ended', f'worker {key} ja fechado ({WORKER_LABELS.get(v.get("result"), v.get("result"))})')
    if v:
        with _locked('workers.json'):
            w = _workers()
            cur = w['workers'].get(key) or v
            if lab: cur['label'] = lab
            if refs is not None: cur['tasks'] = refs
            _workers_save(w, now)
            v = cur
    if not active(): return None
    if v and not v.get('sent'):
        warn = _worker_open(v)
        if warn and warnings is not None: warnings.append(warn)
        out = {}
        with _locked('workers.json'):
            w = _workers()
            if key in w['workers']: w['workers'][key].update(sent=True, role=v['role'])
            _workers_save(w, now)
        return out or {}
    body = {}
    if lab and _S['confidentiality'] != 'minimum': body['label'] = lab        # minimum: the role only, no label
    if refs is not None: body['tasks'] = refs
    _, out = _call('PATCH', f'/agent/workers/{urllib.parse.quote(key, safe=":")}', body)
    return out or {}


def worker_end(key, result, now=None):
    """`worker end`: POST /agent/workers/{key}/end with done, partial or failed (feito, parcial, falhou): the way out
    of a worker without a delivery (no task, or role other). Returns the server answer (None: Planou off, or a worker
    Planou never got; closed here all the same)."""
    res = DELIVERY_RESULTS.get(str(result or '').strip().lower())
    if not res: raise PlanouError(0, 'result', '--result: feito, parcial ou falhou')
    key, v = _worker_local(key)
    out = None
    if active() and (v is None or v.get('sent')):
        _, out = _call('POST', f'/agent/workers/{urllib.parse.quote(key, safe=":")}/end', {'result': res})
        out = out or {}
    _worker_closed(key, res, now=now)
    return out


def workers_view():
    """`worker ver`: the workers kept here (open first), as the session registered them."""
    ws = sorted(_workers()['workers'].values(), key=lambda v: (v.get('state') != 'running', v.get('started_at') or ''))
    return [{k: v.get(k) for k in ('key', 'state', 'role', 'tasks', 'label', 'session', 'started_at', 'ended_at', 'result')
             if v.get(k) is not None} for v in ws]


def _session_gone(sid):
    try:
        from . import transcript
        return not transcript.session_alive(sid)
    except Exception:
        return False


def reap_workers(now=None):
    """The heavy tick of a new session: the workers this cache still has open from a session that is gone (its terminal
    died without session_closed) are closed on Planou (/end failed: the route has no interrupted) and kept here as
    interrupted. Only when the current session is known, differs from the worker's, the worker's was once this agent's
    current session (sessions_seen.json) and is not alive. A worker of a session never seen as current (a session file
    of another transcript, PLN0917) stays open, with one line in warnings.log. Returns lines for the tick output."""
    cur = _session_now()
    if not cur: return []
    session_seen(cur, now)
    seen = _sessions_seen()
    running = [v for v in _workers()['workers'].values()
               if v.get('state') == 'running' and v.get('session') and v['session'] != cur]
    stale = [v for v in running if v['session'] in seen and _session_gone(v['session'])]
    _warn_foreign_workers([v for v in running if v['session'] not in seen and not v.get('foreign_warned')], now)
    out = []
    for v in stale:
        if v.get('sent') and active():
            try:
                _call('POST', f'/agent/workers/{urllib.parse.quote(v["key"], safe=":")}/end', {'result': 'failed'})
            except PlanouError as e:
                if not (e.status == 404 and e.code != 'http'):
                    continue                    # Planou down: next tick
        _worker_closed(v['key'], 'interrupted', now=now)
        tasks = ', '.join(v.get('tasks') or []) or 'sem tarefa'
        out.append(f'-- WORKER INTERROMPIDO {v["key"]} ({tasks}): {one_line(v.get("label"), 120)} -> a sessao anterior acabou '
                   'sem fechar este worker; fechado no Planou. Se a tarefa segue com o agente, delegar de novo (worker-start novo)')
    return out


def _warn_foreign_workers(workers, now=None):
    """One line per worker in warnings.log, once: its session was never this agent's current one, so the reap leaves it
    open (closed by its delivery or `worker end`)."""
    if not workers: return
    with _locked('workers.json'):
        w = _workers()
        for v in workers:
            cur = w['workers'].get(v['key'])
            if not cur or cur.get('foreign_warned'): continue
            cur['foreign_warned'] = True
            tasks = ', '.join(cur.get('tasks') or []) or 'sem tarefa'
            _log('warnings.log', f'worker {cur["key"]} ({tasks}): a sessao dele ({str(cur.get("session"))[:12]}) nunca foi a '
                                 'sessao atual deste agente; nao fechado pelo tick. Se acabou, fechar com a entrega ou '
                                 '`worker end`', now)
        _workers_save(w, now)


def _workers_session_closed(session_id=None, now=None):
    """session_closed reached Planou, which ended the open workers as interrupted: the same here (those of that session,
    or all without one)."""
    now = now or datetime.now(timezone.utc)
    with _locked('workers.json'):
        w = _workers()
        changed = False
        for v in w['workers'].values():
            if v.get('state') == 'running' and (not session_id or not v.get('session') or v['session'] == session_id):
                v.update(state='ended', result='interrupted', ended_at=now.isoformat())
                changed = True
        if changed: _workers_save(w, now)


def _stop_marker(pid, now=None):
    """Closes the current-task marker (cost attribution) when it points at this task."""
    if pid and current_task(now=now) == str(pid).upper(): current_task('-', now=now)


def refine(question, ref=None, options=(), now=None):
    """Before starting a queue task whose scope is not clear (goal, deliverable, done, constraints, access): asks the
    person. The agent's own task (its source_key) goes to the project state "Em refinamento" (a one-task sync now; the
    heavy tick keeps it there until the answer) with the question as a decision tied to it: it frees the slot, and the
    answer brings the task back to A fazer and to the queue. A task the person created cannot take a project state from
    the agent: it goes `blocked` with the question as its note (the same "Precisa de você" ask). Returns
    {"mode": "refining"|"blocked", "pid", "ask"}."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    q = ' '.join(str(question or '').split())
    if not q: raise PlanouError(0, 'question', 'diga o que precisa acertar (--note)')
    tid, entry = _queue_entry(ref)
    if entry is None: raise PlanouError(0, 'which_task', f'{ref}: nao esta na fila local (fila ver)')
    pid = entry.get('pid')
    prefix = _S['agent'] + ':'
    sk = entry.get('source_key') or ''
    st = _load('state.json', {})
    code = sk[len(prefix):] if sk.startswith(prefix) else None
    if not code or code not in (st.get('tasks') or {}):
        res = progress('blocked', tid, note=q, now=now)     # opens the decision (under "minimum" without the note)
        return {'mode': 'blocked', 'pid': pid, 'ask': res.get('ask') or res.get('code')}
    ask = ask_question(q, options, task=pid, now=now)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    with _locked('state.json'):
        st = _load('state.json', {})
        if code in (st.get('tasks') or {}):
            st['tasks'][code]['refining'] = {'ask': ask.get('code'), 'since': stamp}
            _save('state.json', st)
    with _locked('queue.json'):
        qq = _queue()
        if tid in qq['tasks']: qq['tasks'][tid].update(refining=True, state='refining', progress_at=stamp); _save('queue.json', qq)
    _stop_marker(pid, now)
    body = _load('sent.json', {}).get(code)
    if body:
        t = {k: v for k, v in body.items() if k not in ('state', 'resolution', 'completed_at', 'waiting', 'ready_reason')}
        t.update(project_state=REFINEMENT, base_version=((st.get('tasks') or {}).get(code) or {}).get('version'))
        try:
            _, res = _post_sync({'agent': _S['agent'], 'generated_at': stamp, 'tasks': [t]})
            for r in (res or {}).get('tasks') or []:
                if r.get('pid') and r.get('result') in ('created', 'updated', 'unchanged'):
                    with _locked('state.json'):
                        st = _load('state.json', {})
                        if code in (st.get('tasks') or {}):
                            st['tasks'][code].update(version=r.get('version'), project_state=REFINEMENT)
                            _save('state.json', st)
                note_warnings(code, list(r.get('warnings') or []) + ([r['reason']] if r.get('reason') else []), now)
        except PlanouError as e:
            _log('warnings.log', f'{code}: refinamento fica para o proximo tick: {e.message}', now)
    return {'mode': 'refining', 'pid': pid, 'ask': ask.get('code')}


# ---------------------------------------------------------------- asks ("Precisa de você", spec 5.2)

def _input_hash(*parts):
    """128-bit hash of the normalized input of an ask (spaces collapsed, case ignored): the key part of _idem."""
    norm = '|'.join(' '.join(str(x or '').split()).lower() for x in parts)
    return hashlib.sha256(norm.encode()).hexdigest()[:32]


def _idem(kind, ref, *parts):
    """Idempotency key: the agent's own reference when it has one, else a hash of the normalized input."""
    if ref: return f'{_S["agent"]}:{kind}:{ref}'[:128]
    return f'{_S["agent"]}:{kind}:' + _input_hash(*parts)


SUBJECT_MAX = 80          # Planou's limit for the subject of an ask (PLN0506)


def ask_subject(subject):
    """The subject an ask goes with (PLN0506): a short stable label of what it is about ("plugin-publish",
    "funil-limpeza", "credencial:<tool>"), the same when the same question comes back on another day, so Planou keeps one
    open ask per agent, kind and subject (the new one replaces the open one; answered ones are never touched). Spaces
    collapse to "-" and case is folded; under "minimum" confidentiality only a hash leaves (still stable, so the match
    holds without saying what it is about); a label over the limit keeps a hash of the whole at its end. None: no subject.
    A Planou older than 0.122 ignores the field (one ask per key, as before)."""
    t = '-'.join(str(subject or '').split()).lower()
    if not t: return None
    h = hashlib.sha256(t.encode()).hexdigest()
    if _S.get('confidentiality') == 'minimum': return 's-' + h[:16]
    return t if len(t) <= SUBJECT_MAX else t[:SUBJECT_MAX - 17] + '#' + h[:16]


DERIVED_PREFIX = 't:'     # prefix of the subjects derived from the title (PLN0694)
# What changes between two asks of the same question and is dropped from the derived subject; nothing else is (numbers,
# versions, hashes, keys and PIDs stay: two questions about two of them are two things to decide).
_ASK_CODE = re.compile(r'\b(?:d|ap|r|al|pm)-\d+\b')     # the code Planou gives an ask (AskRules.Prefix), always lower case
_MONTHS = 'janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro'
_DATE_HOUR = re.compile(
    r'(?<![\w.])(?:\d{4}-\d{1,2}-\d{1,2}'                   # 2026-11-09
    r'|\d{1,2}([.-])\d{1,2}\1\d{4}'                         # 09.11.2026, 09-11-2026
    r'|\d{1,2}/\d{1,2}(?:/\d{2}(?:\d{2})?)?'                 # 09/11/2026, 09/11/26, 09/11
    r'|\d{1,2}:\d{2}(?::\d{2})?'                             # 14:30, 14:30:05
    r'|\d{1,2}h(?:\d{2})?'                                    # 14h30, 14h
    rf'|\d{{1,2}} de (?:{_MONTHS})(?: de \d{{4}})?'           # 9 de novembro (de 2026)
    r')(?![\w]|\.\w)')


def derive_subject(title, *extra):
    """A subject derived from the title of an ask the agent opened without one (PLN0694), so the same question on
    another day replaces the open one instead of piling up. Only what surely changes between the two goes: dates, hours
    and ask codes (d-40, ap-7, r-3, al-12); the rest of the title is folded (no accents, lower case) and joined with "-"
    behind the prefix "t:". Every other number stays (a count, a version, a short hash, a PR number, a key): erring to
    the safe side, a title with a count that changes does not replace the open ask. `extra` keeps apart asks whose titles
    match but whose target differs (the recipient of a draft, the action type, the alert code); it goes as a short hash,
    never as text. A title too generic to tell two questions apart (under 2 words or 8 letters: empty, only numbers,
    "Aviso") derives nothing (None, no subject, as before). The result goes through ask_subject like any subject: cut
    with a hash over the limit, and only a hash under "minimum" confidentiality."""
    n = _ASK_CODE.sub(' ', str(title or ''))
    n = ''.join(c for c in unicodedata.normalize('NFKD', n) if not unicodedata.combining(c)).casefold()
    toks = re.findall(r'[a-z0-9]+(?:\.[a-z0-9]+)*', _DATE_HOUR.sub(' ', n))
    words = [t for t in toks if t.isalpha()]
    if len(words) < 2 or sum(len(w) for w in words) < 8: return None
    tag = ''
    if any(x for x in extra):
        norm = '|'.join(' '.join(str(x or '').split()).casefold() for x in extra)
        tag = hashlib.sha256(norm.encode()).hexdigest()[:6] + ':'
    return DERIVED_PREFIX + tag + '-'.join(toks)


def _ask(kind, body, ref, *parts, subject=None):
    """POST /asks; records the code locally (cache/planou/asks.json) so the answer can be matched later. `subject`: see
    ask_subject (never part of the idempotency key, which stays per question and day)."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    body = {k: v for k, v in {**body, 'kind': kind, 'idempotency_key': _idem(kind, ref, *parts),
                              'subject': ask_subject(subject)}.items() if v is not None}
    _, res = _call('POST', '/asks', body)
    asks = _load('asks.json', {})
    asks[res['code']] = {'kind': kind, 'ref': ref, 'task': body.get('task'), 'title': body.get('title'),
                         'subject': body.get('subject'), 'created': datetime.now(timezone.utc).isoformat()}
    _save('asks.json', asks)
    return res


def request_decision(title, options, context=None, task=None, ref=None, free_text=False, due=None, subject=None):
    """options: [(key, text, recommended), ...] or [{"key","text","recommended"}]. subject: see ask_subject."""
    opts = [o if isinstance(o, dict) else {'key': o[0], 'text': o[1], 'recommended': bool(o[2]) if len(o) > 2 else False} for o in options]
    return _ask('decision', {'title': title, 'context': context, 'task': task, 'options': opts,
                             'accepts_free_text': bool(free_text), 'due_at': due}, ref, title, task, *[o['text'] for o in opts],
                subject=subject)


def request_approval(action_type, verb, title, context=None, task=None, ref=None, description=None, irreversible=True,
                     subject=None):
    """Asks the person's OK for an action the agent would execute. In this phase the answer only records the OK:
    the agent sends nothing because of it. subject: see ask_subject."""
    return _ask('approval', {'title': title, 'context': context, 'task': task,
                             'action': {'type': action_type, 'verb': verb, 'description': description, 'irreversible': bool(irreversible)}},
                ref, title, task, action_type, subject=subject)


def submit_draft(channel, to, text, title, context=None, task=None, subject=None, ref=None, ask_subject=None):
    """A draft for the person to send. The agent never sends it. Without drafts_text (config "drafts_in_planou") the text
    stays on this machine: the ask says who and where, and the person reads the text in the session. `subject` is the
    message's own subject (e-mail); `ask_subject` is the subject of the ask (see the function ask_subject): a new draft
    of the same message (a "v2") replaces the open one."""
    # PLN0759: under "minimum" neither the text nor the recipient leaves (the idempotency key still hashes the real ones)
    minimum = _S['confidentiality'] == 'minimum'
    up = text if _S['drafts_text'] and not minimum else None
    shown_to = MINIMUM_DRAFT_TO if minimum and to else to
    return _ask('draft', {'title': title, 'context': context, 'task': task,
                          'draft': {'channel': channel, 'to': shown_to, 'subject': subject, 'text': up}}, ref, title, task, to, text,
                subject=ask_subject)


def draft_pending(ref):
    """PLN0752: the open pendência (pN) of the agent state a draft answers, for a work-watch draft sent without --task
    nor --assunto (nothing closes a draft with no task: the person sends it outside). Read-only, from data/state.json
    of the agent folder. Only by --ref: the pendência's code (pN, or pN-2 of an older v2) or its source reference (`ref`
    or `fonte:ref`). Never by the recipient or the source alone: a name is a guess, and since Planou replaces the open
    draft of the same task, a draft linked to the wrong pendência would replace the right one. Linked only when exactly
    one open pendência matches and Planou already has it as an open task (open_codes), so the ask never fails with
    "task not found". Returns (code, None) or (None, candidates): the codes that matched (several: ambiguous; one: not
    a task in Planou yet; empty: none or no --ref)."""
    r = str(ref or '').strip()
    if not r: return None, []
    try:
        with open(os.path.join(_S['root'] or '', 'data', 'state.json')) as f: s = json.load(f)
        pend = [p for p in (s.get('pendencias') or []) if isinstance(p, dict) and p.get('status') == 'aberta' and p.get('chave')]
    except (OSError, ValueError, AttributeError, TypeError):
        return None, []
    base = re.sub(r'-\d+$', '', r)
    codes = [p['chave'] for p in pend if r == p['chave'] or base == p['chave'] or
             (p.get('ref') and r in (str(p['ref']), f"{p.get('fonte')}:{p['ref']}"))]
    if len(codes) == 1 and codes[0] in open_codes(): return codes[0], None
    return None, codes


YES_NO = [('S', 'Sim', False), ('N', 'Não', False)]
QUESTION_LABEL = 'Pergunta do agente'


# PLN0747: the only title --literal-title keeps under "minimum": the runner's tick_stuck alert (instance, minutes, command)
LITERAL_TITLE = re.compile(r'^tick de [A-Za-z0-9._-]+ preso \([0-9]+ min\): relance com runner\.sh [A-Za-z0-9._-]+ stop e depois start$')
# PLN1187: and the runner's give-up on the memory (runner_memory), instance only
MEMORY_TITLE = re.compile(r'^runner de [A-Za-z0-9._-]+ parado: a memoria nao liberou$')


# PLN0759: the canary's refused-version alert (rollout): under "minimum" only its fixed head goes up (version, plugin,
# instance); the reasons after ":" stay in the session (== VERSAO RECUSADA block)
ROLLOUT_TITLE = re.compile(r'^(Versao [0-9A-Za-z.+-]+ de [A-Za-z0-9._-]+ recusada no canario [A-Za-z0-9._-]+)(?:: .*)?$', re.S)

# PLN0759: what "minimum" sends in place of the session's free text, the same verb and recipient Planou itself writes under
# minimum (MinimumContent.cs). Planou still swaps the neutral titles other than "Pergunta do agente (hex)" for its own and
# notes the title as dropped; what matters here is that none of the session's text leaves
MINIMUM_VERB = 'executar uma ação'
MINIMUM_DRAFT_TO = 'destinatário omitido'


def _literal_title(code, title):
    """The title `alert --literal-title` sends under "minimum": the runner's own tick_stuck title as written, the fixed
    head of a rollout alert; None for anything else (the neutral title then)."""
    t = str(title or '')
    if code == 'tick_stuck' and LITERAL_TITLE.fullmatch(t): return t
    if code == 'runner_memory' and MEMORY_TITLE.fullmatch(t): return t
    m = ROLLOUT_TITLE.fullmatch(t) if code == 'rollout' else None
    return m.group(1) if m else None


def neutral_title(seed, label=QUESTION_LABEL):
    """The title of an ask under "minimum": a fixed label and a short hash of `seed` (the real question, or the agent's
    key), so two asks never share a neutral title and nothing of the real text leaves. ask_question and the CLI's
    decision, approval and alert use it (PLN0743)."""
    return f'{label} ({hashlib.sha256(str(seed).encode()).hexdigest()[:6]})'


def ask_question(question, options=(), context=None, task=None, ref=None, now=None, subject=None):
    """A direct question the session asks the person ("Quer que eu ...?", "Posso ...?", a choice) as a Planou decision:
    Sim/Não without options, the options otherwise, always with a free answer. The confidentiality applies: "minimum"
    sends a neutral title and "Opção A/B" (Sim/Não stay), "detail" also sends the context. The ref (idempotency key) is
    a hash of the real question, kept on this machine, so the same question is never opened twice and two questions
    never collide under the same neutral title. The local date is part of it: the same question asked on another day is
    a new ask (Planou answers an idempotency key it knows with the old ask, answered or not). `ref` overrides it. A
    question that comes back (the same subject on another day, in other words) goes with a stable `subject` (see
    ask_subject): the new ask replaces the one still open. The answer comes back as
    `-- DECISAO <code> ... (pergunta da sessao)`."""
    q = ' '.join(str(question or '').split())
    opts = [(str(o['key']), str(o['text']), bool(o.get('recommended'))) if isinstance(o, dict)
            else (str(o[0]), str(o[1]), bool(o[2]) if len(o) > 2 else False) for o in options]
    opts = opts[:8] if len(opts) >= 2 else YES_NO
    day = (now or datetime.now(timezone.utc)).astimezone().date().isoformat()
    ref = 'q-' + (re.sub(r'[^A-Za-z0-9_.-]', '-', ref)[:60] if ref else
                  hashlib.sha256(json.dumps([q, [o[:2] for o in opts], task, day], ensure_ascii=False).encode()).hexdigest()[:16])
    conf = _S['confidentiality']
    if conf == 'minimum':
        title = neutral_title(ref)
        if opts != YES_NO: opts = [(k, f'Opção {k}', r) for k, _t, r in opts]
    else:
        title = q[:300]
    ctx = (context or q)[:4000] if conf == 'detail' else None
    return request_decision(title, opts, ctx, task, ref, free_text=True, subject=subject)


def decide_question(question, options=(), choice=None, context=None, task=None, ref=None, now=None, subject=None):
    """A question the agent decided on its own (PLN0225): the decision has a recommended option inside the autonomy, so
    the agent follows it instead of waiting. /v1 has no way for the agent to answer its own ask (the answer is the
    person's, on /api), so the decision already taken goes to Planou as an agent_decided "Decidi: <question> ->
    <option>" record with the context (Planou turns it into a comment on the task when there is one; without a task it
    stays an alert that expires in 3 days), and no decision stays open in Precisa de você. `choice` is the option key
    (default: the recommended one); Sim/Não without options. The confidentiality applies as in ask_question: "minimum"
    sends a neutral question and "Opção A" (Sim/Não stay), "detail" also sends the context and the options. The ref (a
    hash of the real question, the options, the task and the local date, or `ref`) keeps the same decision from being
    recorded twice."""
    q = ' '.join(str(question or '').split())
    opts = [(str(o['key']), str(o['text']), bool(o.get('recommended'))) if isinstance(o, dict)
            else (str(o[0]), str(o[1]), bool(o[2]) if len(o) > 2 else False) for o in options]
    opts = opts[:8] if len(opts) >= 2 else YES_NO
    key = choice if choice is not None else next((k for k, _t, r in opts if r), None)
    hit = [o for o in opts if key is not None and o[0].upper() == str(key).strip().upper()]
    if not hit: raise ValueError(f'decisao sem opcao escolhida: {key!r} nao e uma das opcoes ({", ".join(o[0] for o in opts)})')
    k, text = hit[0][:2]
    day = (now or datetime.now(timezone.utc)).astimezone().date().isoformat()
    ref = 'q-auto-' + (re.sub(r'[^A-Za-z0-9_.-]', '-', ref)[:60] if ref else
                       hashlib.sha256(json.dumps([q, [o[:2] for o in opts], task, day], ensure_ascii=False).encode()).hexdigest()[:16])
    conf = _S['confidentiality']
    if conf == 'minimum':
        qt = f'pergunta do agente ({hashlib.sha256(ref.encode()).hexdigest()[:6]})'
        shown = [(o[0], o[1] if opts == YES_NO else f'Opção {o[0]}') for o in opts]
    else:
        qt = q
        shown = [(o[0], ' '.join(o[1].split())) for o in opts]
    chosen = dict(shown)[k][:120]
    tail = f' -> {chosen}'
    head = 'Decidi: '
    room = 300 - len(head) - len(tail)
    title = head + (qt if len(qt) <= room else qt[:room - 3].rstrip() + '...') + tail
    ctx = f'decidido pelo agente: {chosen}'
    if conf == 'detail':
        ctx += '\nOpções: ' + '; '.join(f'{ok}{" (escolhida)" if ok == k else ""}: {ot}' for ok, ot in shown)
        if context: ctx += '\n\n' + str(context)
    return raise_alert(title, 'agent_decided', 'low', ctx[:4000], task, ref, subject)


def raise_alert(title, code='agent', severity='medium', context=None, task=None, ref=None, subject=None):
    """subject: see ask_subject (an alert replaces only an open alert of the same subject)."""
    return _ask('alert', {'title': title, 'context': context, 'task': task, 'alert': {'code': code, 'severity': severity}},
                ref, title, task, code, subject=subject)


def cancel_ask(code, reason=None):
    if not active(): return False
    _call('POST', f'/asks/{urllib.parse.quote(code)}/cancel', {'reason': reason})
    return True


def report_result(code, result, reason=None):
    """Closes the cycle of an answered ask: result is 'executed' or 'failed'."""
    if not active(): return False
    _call('POST', f'/asks/{urllib.parse.quote(code)}/result', {'result': result, 'reason': reason})
    return True


ASK_ANSWERS = ('decision_answered', 'approved', 'rejected', 'draft_sent', 'draft_discarded', 'alert_acknowledged',
               'promise_answered')


def _answered(code):
    """An answer arrived: the ask it belongs to is never withdrawn nor opened again by reconcile_asks."""
    if not code: return
    st = _load('open_asks.json', {})
    for v in st.values():
        if v.get('code') == code: v['answered'] = True
    _save('open_asks.json', st)


def ask_ref(event):
    """The agent's ref of the ask an answer belongs to ('' when the ask had none): from the idempotency key
    '<agent>:<kind>:<ref>'."""
    k = str((event.get('payload') or {}).get('idempotency_key') or '')
    parts = k.split(':', 2)
    return parts[2] if len(parts) == 3 and parts[0] == _S['agent'] else ''


ASK_EXPIRED = 'expirou'                     # result_reason of an alert Planou cancelled after its 3 days (PLN0456)
ASK_EXPIRES_AFTER = timedelta(days=3)       # Planou's AlertLifetime
ASK_CHECK_EVERY = timedelta(hours=1)


def _ask_reason(code):
    """result_reason of an ask whose state is cancelled ('' when it has none); None when the ask is not cancelled or
    Planou does not answer."""
    try:
        _, res = _call('GET', f'/asks/{urllib.parse.quote(str(code))}')
    except PlanouError:
        return None
    return str((res or {}).get('result_reason') or '') if (res or {}).get('state') in ('cancelled', 'expired') else None


def ask_not_open_note(res):
    """PLN0755: the line for an ask Planou did not leave open (a cancelled one: PLN0753 joins a repeated credential
    decision to the system notice, with the reason "juntado a al-N"; an answered one when the key was already known), so
    the session does not wait for an answer that never comes. None while it is open (open, in_window) or has no state.
    The reason comes from the reply or, for a cancelled ask, from GET /asks/<code>; the warnings of the reply follow."""
    state = (res or {}).get('state')
    if state in (None, 'open', 'in_window'): return None
    code = res.get('code') or '?'
    if state == 'answered': return f'pedido {code} ja respondido no Planou; a resposta chega como DECISAO'
    reason = str(res.get('result_reason') or '') or (_ask_reason(code) if state == 'cancelled' else None) or ''
    if reason.startswith('juntado'):
        note = f'pedido {code} {reason} no Planou (o aviso do sistema ja cobre); nada a esperar'
    else:
        note = f'pedido {code} nao ficou aberto no Planou (estado {state}' + (f': {reason}' if reason else '') + '); nada a esperar'
    warns = [str(w) for w in (res.get('warnings') or []) if w]
    return note + (' [' + '; '.join(warns) + ']' if warns else '')


def _alert_expired(v, d, now):
    """PLN0487: True when the alert kept in open_asks.json (still wanted) was cancelled by Planou for expiring. Planou
    cancels an agent's alert with nothing to choose after 3 days with the reason "expirou"; asked only once the alert is
    that old and at most once an hour. PLN0505: a cancel by the person (any other reason) is not an expiry: the entry is
    marked `dismissed` (with the date) and never asked about again, nor opened again while the problem lasts."""
    if (d.get('kind') or v.get('kind')) == 'decision' or v.get('answered') or v.get('dismissed') or not v.get('code'):
        return False
    try:
        age = now - datetime.fromisoformat(v.get('at'))
        last = datetime.fromisoformat(v['checked']) if v.get('checked') else None
    except (TypeError, ValueError):
        return False
    if age < ASK_EXPIRES_AFTER or (last and now - last < ASK_CHECK_EVERY): return False
    v['checked'] = now.isoformat()
    reason = _ask_reason(v['code'])
    if reason is not None and reason != ASK_EXPIRED: v['dismissed'] = now.date().isoformat()
    return reason == ASK_EXPIRED


CLOSED_ASKS_KEEP = timedelta(days=30)


def _parse_ts(v, default):
    try:
        t = datetime.fromisoformat(v)
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return default


def reconcile_asks(desired):
    """Keeps the asks that come from the agent state in step with it (heavy tick, after sync).

    desired: {ref: {'kind': 'decision' | 'alert', 'title', 'options' [(key, text, recommended)] and 'free_text'
                    (decision: no options needs free_text), 'context', 'task', 'code' and 'severity' (alert),
                    'subject' (optional, see ask_subject)}}
    A question to the person is always a decision (an alert only has "Ciente"); alerts are for what needs no answer.
    A ref not open yet is opened (the ref is the idempotency key, so a lost local file never duplicates one); an open ref
    that left `desired` is withdrawn (cancel); an answered one is only forgotten. An alert Planou expired (PLN0487) while
    it is still desired is opened again with the key `<ref>@<day>`, once a day at most. An alert the person cancelled
    (PLN0505) is marked `dismissed` and left alone while the problem lasts; when the problem leaves `desired` the entry
    goes (nothing to cancel); every removal of an entry (whatever its state) is counted in closed_asks.json (entries older than 30 days without an active problem are pruned), so that if the problem comes back it is a new alert
    with the key `<ref>@g<n>`. Returns lines for the tick output
    (AVISO for a refused ask, the usual failure lines for Planou down)."""
    if not active(): return []
    st = _load('open_asks.json', {})
    now = datetime.now(timezone.utc)
    # PLN0505: {ref: {'n': how many times an entry of it left, 'at': when}}; the old format was {ref: n}
    closed = {r: (c if isinstance(c, dict) else {'n': c, 'at': now.isoformat()})
              for r, c in _load('closed_asks.json', {}).items()}
    for r in [r for r, c in closed.items() if r not in desired and r not in st and now - _parse_ts(c.get('at'), now) > CLOSED_ASKS_KEEP]:
        closed.pop(r)                                # old, no active problem and no open entry (its removal would count on top): not needed any more
    lines = []
    for ref, d in desired.items():
        dismissed, reopened = None, False
        n = closed.get(ref, {}).get('n')
        key_ref = ref if not n else f'{ref}@g{n}'     # a returned problem is a new alert
        if ref in st:
            if not _alert_expired(st[ref], d, now): continue
            st.pop(ref)                      # PLN0487: Planou expired it; the problem is still there, so open it again
            reopened = True
            key_ref = f'{ref}@{now.date().isoformat()}'
        try:
            if d.get('kind') == 'decision':
                res = request_decision(d['title'], d['options'], d.get('context'), d.get('task'), ref, d.get('free_text', False),
                                       subject=d.get('subject'))
            else:
                res = raise_alert(d['title'], d.get('code') or 'agent', d.get('severity') or 'medium', d.get('context'), d.get('task'), key_ref,
                                  d.get('subject'))
                reason = _ask_reason(res['code']) if res.get('state') == 'cancelled' and not reopened else None
                if reason == ASK_EXPIRED:
                    key_ref = f'{ref}@{now.date().isoformat()}'      # the local file was lost: the old key answers the expired one
                    res = raise_alert(d['title'], d.get('code') or 'agent', d.get('severity') or 'medium', d.get('context'), d.get('task'), key_ref,
                                      d.get('subject'))
                elif reason is not None:
                    dismissed = now.date().isoformat()               # lost file, cancelled by the person: stays closed
        except PlanouError as e:
            lines.append(f'AVISO (planou): pedido {ref} recusado: {e.message}' if 400 <= e.status < 500 else _failed(e.message if e.status else e))
            continue
        _ok()
        st[ref] = {'code': res.get('code'), 'answered': res.get('state') not in (None, 'open', 'in_window'),
                   'kind': d.get('kind'), 'at': now.isoformat()}
        if dismissed: st[ref]['dismissed'] = dismissed
    for ref in [r for r in st if r not in desired]:
        v = st[ref]
        if v.get('dismissed'):
            pass                                     # already cancelled by the person
        elif not v.get('answered'):
            try:
                cancel_ask(v['code'], 'resolvido fora do Planou')
            except PlanouError as e:
                if not 400 <= e.status < 500:       # 404 / 409: gone or already closed on the server
                    lines.append(_failed(e.message if e.status else e)); continue
        st.pop(ref)
        closed[ref] = {'n': closed.get(ref, {}).get('n', 0) + 1, 'at': now.isoformat()}   # a return gets a new key
    _save('open_asks.json', st)
    _save('closed_asks.json', closed)
    return lines


# ---------------------------------------------------------------- tools ("Ferramentas do agente", Planou 0.14)

# The agent's sources and tools, one entry each, shown on the agent's Ferramentas tab. The heavy tick builds the list
# (set_tools) from what it knows: the sources of its config, the broken ones (the `quebrado` state and its `desde`), how
# to fix each one (the `conserto` of watch_core.tasks) and a credential's expiry when it is known. The list stays in
# cache/planou/tools.json and any heartbeat carries it (the runner's CLI ones too) when it changed or an hour went by.
# Planou opens the tool_failing and tool_expiring alerts itself: the agent never raises an alert for that.
TOOLS_EVERY = timedelta(hours=1)           # resend the whole list at least this often (the server marks it stale at 3 h)
TOOLS_MAX_AGE = timedelta(hours=3)         # a list the heavy tick has not rebuilt for this long is not sent any more
MAX_TOOLS = 50
TOOL_KINDS = ('source', 'mcp', 'other')
TOOL_STATUSES = ('ok', 'failing', 'expiring', 'off')
CREDENTIAL_TYPES = ('token', 'session_cookie', 'oauth', 'api_key', 'none', 'other')
_TOOL_KEY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,79}$')
# The server's own detector (Planou.Api/Agents/AgentTools.cs): one hit refuses the whole list, so the text that leaves
# is checked with the same patterns first.
_SECRET_VALUE = re.compile(
    r'\bbearer\s+[A-Za-z0-9._~+/=-]{8,}'
    r'|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bglpat-[A-Za-z0-9_-]{16,}'
    r'|\bxox[abeprs]-[A-Za-z0-9-]{10,}|\bpl_ag_[A-Za-z0-9_]{8,}|\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b'
    r'|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'
    r'|[?&](access_token|token|api_?key|key|password|secret|sig|code)=[^&\s]{6,}'
    r'|\b(password|passwd|secret|api[_-]?key|token|cookie)\s*[:=]\s*(?=\S*[A-Za-z])(?=\S*[0-9])\S{16,}'
    r'|(?-i:\b[a-z2-7]{52}\b)', re.I)
_OPAQUE = re.compile(r'[A-Za-z0-9+_=-]{40,}')


def _mixed(s):
    return any(c.isupper() for c in s) and any(c.islower() for c in s) and any(c.isdigit() for c in s)


def looks_secret(text):
    """True when Planou would take the text for a credential (and refuse the whole list)."""
    if not text: return False
    t = str(text)
    return bool(_SECRET_VALUE.search(t)) or any(_mixed(m.group(0)) for m in _OPAQUE.finditer(t))


def clean_text(text, limit=300):
    """One line, without query strings, tokens or opaque sequences, cut at `limit`; None when nothing safe is left."""
    if text is None: return None
    t = ' '.join(str(text).split()).replace(' — ', ': ').replace('—', '-')
    t = re.sub(r'(https?://[^\s?#]+)[?#]\S*', r'\1', t)
    t = _SECRET_VALUE.sub('[removido]', t)
    t = _OPAQUE.sub(lambda m: '[removido]' if _mixed(m.group(0)) else m.group(0), t)
    t = t[:limit].strip()
    return t if t and not looks_secret(t) else None


def tool_key(text):
    """A valid tool key from a name ('jira diario' -> 'jira-diario', accents dropped)."""
    import unicodedata
    t = unicodedata.normalize('NFKD', str(text or '')).encode('ascii', 'ignore').decode()
    t = re.sub(r'[^A-Za-z0-9._:/@-]+', '-', t).strip('-._:/@')[:80]
    return t or None


def _iso(v):
    if not v: return None
    try:
        d = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def tool(key, status, label=None, kind='source', credential=None, expires_at=None, error=None, failing_since=None,
         fix=None, last_ok_at=None):
    """One entry of the list, only with the fields of the contract. `credential` is the TYPE (token, session_cookie,
    oauth, api_key, none, other), never a value; `expires_at` only when the expiry is really known."""
    t = {'key': key, 'label': label or key, 'kind': kind if kind in TOOL_KINDS else 'other',
         'status': status if status in TOOL_STATUSES else 'failing'}
    if last_ok_at: t['last_ok_at'] = _iso(last_ok_at)
    if t['status'] == 'failing':
        if failing_since and _iso(failing_since): t['failing_since'] = _iso(failing_since)
        if error: t['last_error'] = clean_text(error) or 'erro omitido (o texto parecia ter uma credencial)'
    if credential:
        t['credential'] = {'type': credential if credential in CREDENTIAL_TYPES else 'other'}
        if expires_at and _iso(expires_at): t['credential']['expires_at'] = _iso(expires_at)
    if fix: t['fix'] = fix
    return t


def source_tools(sources, broken=None):
    """Tools from the agent's sources. `sources`: [{'name', 'label'?, 'kind'?, 'credential'?, 'expires_at'?, 'fix'?,
    'off'?}]; `broken`: the state's broken sources, {name: {'erro'|'error', 'desde'|'since'}} (a source missing from it
    ran clean). A broken source is `failing` since its `desde`, with its error cleaned of secrets."""
    broken = broken if isinstance(broken, dict) else {}
    out = []
    for s in sources:
        b = broken.get(s['name'])
        b = b if isinstance(b, dict) else ({} if b is None else {'erro': str(b)})
        status = 'off' if s.get('off') else 'failing' if s['name'] in broken else 'ok'
        out.append(tool(s.get('key') or s['name'], status, s.get('label'), s.get('kind', 'source'), s.get('credential'),
                        s.get('expires_at'), b.get('erro') or b.get('error'), b.get('desde') or b.get('since'), s.get('fix')))
    return out


def _tool_clean(t):
    """The entry as it leaves: valid key, contract fields only, texts cleaned. None when it cannot go."""
    key = t.get('key') if _TOOL_KEY.match(str(t.get('key') or '')) and not looks_secret(t.get('key')) else tool_key(t.get('key'))
    if not key or looks_secret(key): return None
    out = {'key': key, 'label': clean_text(t.get('label'), 80) or key,
           'kind': t.get('kind') if t.get('kind') in TOOL_KINDS else 'other',
           'status': t.get('status') if t.get('status') in TOOL_STATUSES else 'failing'}
    for f in ('last_ok_at', 'failing_since'):
        if _iso(t.get(f)): out[f] = _iso(t[f])
    if t.get('last_error'):
        err = clean_text(t['last_error'])
        out['last_error'] = err or 'erro omitido (o texto parecia ter uma credencial)'
    c = t.get('credential')
    if isinstance(c, dict) and c.get('type'):
        out['credential'] = {'type': c['type'] if c['type'] in CREDENTIAL_TYPES else 'other'}
        if _iso(c.get('expires_at')): out['credential']['expires_at'] = _iso(c['expires_at'])
    fix = clean_text(t.get('fix'))
    if fix: out['fix'] = fix
    return out


def set_tools(tools, now=None):
    """The heavy tick's list of tools: cleaned, unique keys, at most 50, `last_ok_at` kept per key (the last tick the
    tool was ok), saved for the next heartbeat (heartbeat() decides when it goes). Returns the list as it will leave."""
    if not _S['root']: return []
    now = now or datetime.now(timezone.utc)
    last_ok = _load('tools_ok.json', {})
    out, seen = [], set()
    for t in tools or []:
        c = _tool_clean(t or {})
        if not c or c['key'] in seen: continue
        seen.add(c['key'])
        if c['status'] == 'ok': last_ok[c['key']] = c.get('last_ok_at') or now.isoformat()
        if last_ok.get(c['key']): c['last_ok_at'] = last_ok[c['key']]
        out.append(c)
        if len(out) >= MAX_TOOLS: break
    _save('tools_ok.json', {k: v for k, v in last_ok.items() if k in seen})
    _save('tools.json', {'at': now.isoformat(), 'tools': out})
    return out


def _tools_sig(tools):
    """What makes the list 'changed': not the times the tools were last ok nor the error text of a failure that goes on."""
    keep = [{k: v for k, v in t.items() if k not in ('last_ok_at', 'last_error')} for t in tools]
    return hashlib.sha256(json.dumps(keep, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _tools_due(now):
    """(sig, list) when the list must go with this heartbeat: it changed since the last one Planou took, or an hour went
    by. None when there is no list, it is older than 3 h (the heavy tick stopped: Planou shows it stale) or it is the
    same list Planou refused last time (not repeated in a row)."""
    if not _S['root']: return None
    data = _load('tools.json', None)
    if not isinstance(data, dict) or not isinstance(data.get('tools'), list): return None
    at = _date_time(data.get('at'))
    if not at or now - at > TOOLS_MAX_AGE: return None
    sig = _tools_sig(data['tools'])
    sent = _load('tools_sent.json', {})
    if sig == sent.get('refused'): return None
    last = _date_time(sent.get('at'))
    if sig == sent.get('sig') and last and now - last < TOOLS_EVERY: return None
    return sig, data['tools']


def _date_time(v):
    try:
        d = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _log(name, line, now=None):
    try:
        # PLN1048: under the log's lock with an atomic rewrite; heavy.log_mem_death writes warnings.log too
        fileio.append_line(os.path.join(_cache_dir(), name),
                           f'{(now or datetime.now(timezone.utc)).isoformat(timespec="seconds")}\t{line}')
    except OSError:
        pass


def _tools_refused(e, sig, now):
    """422 secret_refused / invalid_tools: the heartbeat counted, the list did not. Logged with the field paths only
    (never a value), and the same list is not sent again until it changes."""
    _ok()
    sent = _load('tools_sent.json', {})
    sent.update(refused=sig, refused_at=now.isoformat())
    _save('tools_sent.json', sent)
    line = f'AVISO (planou): lista de ferramentas recusada ({e.code}: {", ".join(e.fields) or "sem campo"})'
    _log('tools.log', line, now)
    return [line]


# ---------------------------------------------------------------- autolinks ("Links automáticos do agente", Planou with "links")

# The instance's link rules (the same ones its daily page uses: "ABC-123" to the tracker, "repo #12" to the pull request),
# so Planou links the ids the agent writes in its messages, and in the descriptions and comments of its tasks. The rule
# runs on Planou's server (.NET regex with a time limit); here it is checked with Python's re, which reads the simple
# patterns the same way.
MAX_LINKS = 20
MAX_LINK_GROUPS = 3
LINKS_EVERY = timedelta(days=1)            # resend the unchanged rules at least this often (a restored Planou gets them)
LINKS_REFUSED = 'invalid_links'
_PLACEHOLDER = re.compile(r'\{(\d+)\}')


def link_rule(pattern, url, label=None):
    """One rule as it leaves, or None when Planou would refuse it: a pattern of up to 200 characters with 1 to 3 groups,
    no named group, no backreference, that does not match the empty text; an http(s) url of up to 500 with {1} and only
    {1}..{groups}, outside the host; no credential anywhere."""
    if not isinstance(pattern, str) or not isinstance(url, str): return None
    pattern, url = pattern.strip(), url.strip()
    if not pattern or len(pattern) > 200 or not url or len(url) > 500: return None
    if re.search(r'(?<!\\)(?:\\\\)*\\(?:[1-9]|k)', pattern) or '(?P' in pattern or '(?<' in pattern.replace('(?<=', '').replace('(?<!', ''):
        return None
    try:
        rx = re.compile(pattern)
    except re.error:
        return None
    if not 1 <= rx.groups <= MAX_LINK_GROUPS or rx.search('') is not None: return None
    used = {int(n) for n in _PLACEHOLDER.findall(url)}
    if 1 not in used or any(n < 1 or n > rx.groups for n in used): return None
    import urllib.parse
    a, b = (urllib.parse.urlsplit(_PLACEHOLDER.sub(v, url)) for v in ('a1', 'zz9'))
    if a.scheme not in ('http', 'https') or (a.scheme, a.netloc.lower()) != (b.scheme, b.netloc.lower()) or not a.hostname \
            or '@' in a.netloc:
        return None
    label = clean_text(label, 60) if label else None
    if looks_secret(pattern) or looks_secret(url): return None
    out = {'pattern': pattern, 'url': url}
    if label: out['label'] = label
    return out


def set_links(rules, now=None):
    """The heavy tick's link rules: each one checked (link_rule), unique patterns, at most 20, saved for the next
    heartbeat (heartbeat() decides when they go). [] is a list too: it clears Planou's. Returns the rules as they leave."""
    if not _S['root']: return []
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    for r in rules or []:
        c = link_rule((r or {}).get('pattern'), (r or {}).get('url'), (r or {}).get('label')) if isinstance(r, dict) else None
        if not c or c['pattern'] in seen: continue
        seen.add(c['pattern'])
        out.append(c)
        if len(out) >= MAX_LINKS: break
    _save('links.json', {'at': now.isoformat(), 'links': out})
    return out


def _links_due(now):
    """(sig, rules) when the rules must go with this heartbeat: they changed since the last ones Planou took, or a day
    went by. None when there are none saved or they are the ones Planou refused last time."""
    if not _S['root']: return None
    data = _load('links.json', None)
    if not isinstance(data, dict) or not isinstance(data.get('links'), list): return None
    sig = hashlib.sha256(json.dumps(data['links'], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    sent = _load('links_sent.json', {})
    if sig == sent.get('refused'): return None
    last = _date_time(sent.get('at'))
    if sig == sent.get('sig') and last and now - last < LINKS_EVERY: return None
    return sig, data['links']


def _links_refused(e, sig, now):
    """422 invalid_links: the heartbeat counted, the rules did not (Planou keeps the previous ones). Logged with the field
    paths only, and the same rules are not sent again until they change."""
    _ok()
    sent = _load('links_sent.json', {})
    sent.update(refused=sig, refused_at=now.isoformat())
    _save('links_sent.json', sent)
    line = f'AVISO (planou): regras de link recusadas ({e.code}: {", ".join(e.fields) or "sem campo"})'
    _log('links.log', line, now)
    return [line]


# ---------------------------------------------------------------- role ("Papel do agente", Planou with "docs")

# The files the agent's session reads, in order, with size, hash and date, and the result of each behavior's reference
# cases ("evals", Planou 0.49 or later), for the Papel tab. The agent plugin builds the manifest on the heavy tick
# (agent.py docs_manifest): instructions.md and CONTEXT.md editable with their content, and the catalog of behaviors,
# because its runner applies agent_docs_changed (role_edit.py through set_docs_handler) and answers with docs_ack. A
# plugin without a handler sends no manifest, or a read-only one, so Planou offers no edit it would leave unapplied.
DOCS_EVERY = timedelta(days=1)             # resend the unchanged manifest at least this often (a restored Planou gets it)
DOCS_REFUSED = ('invalid_docs', 'secret_refused')
# Fields newer than some Planou, which refuses the whole manifest with a field it does not know, in levels: level 1 is
# the newest (PLN0292, Planou after 0.74.1: the text of this agent's recent lessons in the "lessons" file, which an
# older Planou refuses as content on a read-only file); level 2 adds the autonomy of the Rules layer and the first
# lines of the handoff in the Memory layer (PLN0257, Planou after 0.66.0); level 3 the name and sentence of each
# behavior (frontmatter of its BEHAVIOR.md: title and summary, and layer and kind in the catalog; Planou after 0.64.0).
# A refusal that names only fields of a level sends the manifest without them (and without the newer ones) for a day
# (DOCS_EVERY), then tries them again. "top" keys are keys of the manifest itself; "lessons" keys are dropped from the
# files of kind lessons only.
DOCS_NEW_LEVELS = (
    {'lessons': ('content',)},
    {'top': ('autonomy',), 'files': ('excerpt',)},
    {'catalog': ('title', 'summary', 'layer', 'kind'), 'files': ('title', 'summary')},
)
DOCS_NEW = DOCS_NEW_LEVELS[2]
_DOCS_LESSONS_RX = re.compile(r'^docs\.files\[(\d+)\]\.content$')
_DOCS_NEW_RX = (_DOCS_LESSONS_RX, re.compile(r'^docs\.(autonomy(\..*)?|files\[\d+\]\.excerpt)$'),
                re.compile(r'^docs\.(catalog\[\d+\]\.(title|summary|layer|kind)|files\[\d+\]\.(title|summary))$'))
DOCS_EVENT = 'agent_docs_changed'
_docs_handler = [None]


def set_docs_handler(fn):
    """fn(event) -> bool applies an agent_docs_changed and answers it with docs_ack(); False when the answer did not
    reach Planou (apply_events then stops before the event and a later tick hands it over again). None turns it off."""
    _docs_handler[0] = fn


DOCS_ANSWERED = 'docs_answered.json'      # version_ids whose answer reached Planou (docs_ack done), newest last
DOCS_ANSWERED_KEEP = 200


def _docs_answered_ids():
    """docs_answered.json's list; [] when missing, unreadable or valid JSON that is not a list (PLN0994)."""
    v = _load(DOCS_ANSWERED, [])
    return v if isinstance(v, list) else []


def docs_mark_answered(version_id):
    """Keeps `version_id` as answered (docs_answered.json, the last DOCS_ANSWERED_KEEP), for docs_answered()."""
    vid = str(version_id or '')
    if not vid or not _S['root']: return
    with _locked(DOCS_ANSWERED):
        seen = [str(v) for v in _docs_answered_ids() if str(v) != vid]
        _save(DOCS_ANSWERED, (seen + [vid])[-DOCS_ANSWERED_KEEP:])


def docs_answered(ev):
    """A docs handler for a process that answers no edit itself (job-scout's scout.py, whose agent.py answered them all
    just before it, PLN0993): True when the answer to this agent_docs_changed reached Planou, else False, and
    apply_events stops right before it, as the travel-agent's handler does when docs_ack failed; the next tick answers
    it again and only then it is acknowledged."""
    vid = str((ev.get('payload') or {}).get('version_id') or '')
    return not vid or vid in [str(v) for v in _docs_answered_ids()]


def docs_ack(version_id, result, sha256=None, reason=None):
    """POST /v1/agent/docs/ack: `applied` with the sha256 of the version, or `refused` with the reason (up to 300).
    Returns (done, note): done True when Planou took it (note None) or refused it for good (4xx: note is the error code,
    logged in cache/planou/docs.log; answering again would not change it); done False on a network failure, a 5xx, a
    401 or a 429 (answer again later; Planou takes the same answer twice)."""
    if not active(): return False, None
    body = {'version_id': version_id, 'result': result}
    if sha256: body['sha256'] = sha256
    if result == 'refused': body['reason'] = _one(reason, 300) or 'recusado'
    try:
        _call('POST', '/agent/docs/ack', body)
    except PlanouError as e:
        if e.status and 400 <= e.status < 500 and e.status not in (401, 429):   # a 401 (key swapped): answer later
            _log('docs.log', f'AVISO (planou): resposta do papel {version_id} ({result}) recusada: {e.status} {e.code}',
                 datetime.now(timezone.utc))
            try: docs_mark_answered(version_id)
            except OSError: pass
            return True, e.code or str(e.status)
        return False, None
    try: docs_mark_answered(version_id)
    except OSError: pass                  # answered all the same; the next tick answers again (Planou takes it twice)
    return True, None


def set_docs(manifest, now=None):
    """Saves the manifest ({"files": [...]}) for the next heartbeat (heartbeat() decides when it goes). None or a manifest
    without files saves nothing (Planou keeps the one it has)."""
    if not _S['root'] or not isinstance(manifest, dict) or not manifest.get('files'): return None
    now = now or datetime.now(timezone.utc)
    _save('docs.json', {'at': now.isoformat(), 'docs': manifest})
    return manifest


def _docs_sig(manifest):
    """What makes the manifest 'changed': not when the reference cases ran (they run on every heavy tick)."""
    files = [dict(f, evals={k: v for k, v in f['evals'].items() if k != 'ran_at'}) if isinstance(f.get('evals'), dict) else f
             for f in manifest.get('files') or [] if isinstance(f, dict)]
    return hashlib.sha256(json.dumps(dict(manifest, files=files), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _docs_plain(manifest, level=2):
    """The manifest without the fields of DOCS_NEW_LEVELS up to `level` (for a Planou that does not know them yet)."""
    out = dict(manifest)
    for lv in DOCS_NEW_LEVELS[:level]:
        for k in lv.get('top', ()): out.pop(k, None)
        if lv.get('lessons') and isinstance(out.get('files'), list):
            out['files'] = [{k: v for k, v in x.items() if k not in lv['lessons']}
                            if isinstance(x, dict) and x.get('kind') == 'lessons' else x for x in out['files']]
        for part, keys in lv.items():
            if part not in ('top', 'lessons') and isinstance(out.get(part), list):
                out[part] = [{k: v for k, v in x.items() if k not in keys} if isinstance(x, dict) else x for x in out[part]]
    return out


def _plain_level(sent, now):
    """How many levels of DOCS_NEW_LEVELS go out while `plain_until` holds (0: none). A `plain_until` of before the
    levels counts as the title and summary; a `plain_level` saved before the lessons level (no `plain_v`) is one less."""
    until = _date_time(sent.get('plain_until'))
    if not until or now >= until: return 0
    lv, n = sent.get('plain_level'), len(DOCS_NEW_LEVELS)
    if sent.get('plain_v') != 2: lv = lv + 1 if lv in (1, 2) else n
    return lv if isinstance(lv, int) and 1 <= lv <= n else n


def _docs_due(now):
    """(sig, manifest) when the manifest must go with this heartbeat: it changed since the last one Planou took, or a day
    went by. None when there is none saved or it is the one Planou refused last time. While `plain_until` holds (a
    Planou that refused the title and summary of the behaviors) it goes without them."""
    if not _S['root']: return None
    data = _load('docs.json', None)
    if not isinstance(data, dict) or not isinstance(data.get('docs'), dict): return None
    sent = _load('docs_sent.json', {})
    level = _plain_level(sent, now)
    manifest = _docs_plain(data['docs'], level) if level else data['docs']
    data = {'docs': manifest}
    sig = _docs_sig(manifest)
    if sig == sent.get('refused'): return None
    last = _date_time(sent.get('at'))
    if sig == sent.get('sig') and last and now - last < DOCS_EVERY: return None
    return sig, data['docs']


def _docs_taken(sig, now):
    """Planou took the manifest: remember its sig and when, keeping a `plain_until` that still holds (else the next
    heartbeat would send the title and summary again to a Planou that refuses them)."""
    sent = {'sig': sig, 'at': now.isoformat()}
    old = _load('docs_sent.json', {})
    level = _plain_level(old, now)
    if level: sent.update(plain_until=old['plain_until'], plain_level=level, plain_v=2)
    _save('docs_sent.json', sent)


def _docs_new_field(i, field, level):
    """Whether the refused `field` is one of level i+1 of DOCS_NEW_LEVELS. The content of a file is of the lessons level
    only when that file (in the manifest as it went) is the lessons file: on another file it is a real refusal."""
    m = _DOCS_NEW_RX[i].match(field)
    if not m: return False
    if _DOCS_NEW_RX[i] is not _DOCS_LESSONS_RX: return True
    data = _load('docs.json', None)
    files = (_docs_plain(data['docs'], level) if level else data['docs']).get('files') if isinstance(data, dict) and isinstance(data.get('docs'), dict) else None
    n = int(m.group(1))
    return isinstance(files, list) and n < len(files) and isinstance(files[n], dict) and files[n].get('kind') == 'lessons'


def _docs_refused(e, sig, now):
    """422 invalid_docs / secret_refused on the manifest: the heartbeat counted, the manifest did not (Planou keeps the
    previous one). Logged with the field paths only, and the same manifest is not sent again until it changes. A refusal
    of only the title and summary of the behaviors (DOCS_NEW: a Planou that does not know them yet) is not a refusal of
    the manifest: the next heartbeat sends it without them, for a day."""
    _ok()
    sent = _load('docs_sent.json', {})
    fields = list(e.fields or [])
    level = _plain_level(sent, now)       # already without these: this is a refusal of the manifest
    new = next((i + 1 for i in range(len(_DOCS_NEW_RX)) if fields
                and all(any(_docs_new_field(j, f, level) for j in range(i + 1)) for f in fields)), 0)
    if new > level:
        sent.update(plain_until=(now + DOCS_EVERY).isoformat(), plain_level=new, plain_v=2)
        _save('docs_sent.json', sent)
        what = ('o texto das lições', 'a autonomia e o resumo de passagem', 'o nome e a frase das habilidades')[new - 1]
        _log('docs.log', f'AVISO (planou): o Planou ainda não aceita {what} ({e.code}: '
                         f'{", ".join(fields)}); o papel vai sem eles por um dia', now)
        return []
    sent.update(refused=sig, refused_at=now.isoformat())
    _save('docs_sent.json', sent)
    line = f'AVISO (planou): arquivos do papel recusados ({e.code}: {", ".join(e.fields) or "sem campo"})'
    _log('docs.log', line, now)
    return [line]


# ---------------------------------------------------------------- lessons history (PLN1024)

# Planou keeps each day of an agent's lessons (POST /v1/agent/lessons), so a day is not lost when it leaves the 7 days the
# manifest carries. The first sync sends every past day of this agent in lessons.md, in parts; later ones only the days
# whose text changed (lesson_days.json: {to: Planou and agent, days: {day: sha256 of the text Planou took}}). Only in
# confidentiality "detail": under "title" and "minimum" the text stays on this machine. A Planou without the route
# (404/405) or that refuses the text (409 lessons_stay_local, the level changed on its screen) is asked again after a
# day; the 409, a level below "detail" and another receiving agent forget what was sent, so everything goes again.
# Planou erases the history also when its screen goes below "detail" and back while this runner does not see it (stopped,
# or between two heartbeats): its heartbeat answers lessons_erased_at, kept here as `erased_at`, and a value other than
# the one kept forgets what was sent (an older Planou without the field changes nothing).
LESSON_DAYS_FILE = 'lesson_days.json'
LESSON_DAYS_PER_CALL = 60                 # the route's limit
LESSON_DAYS_PART_BYTES = 64_000           # a part never goes over this much text
LESSON_DAY_MAX_BYTES = 16_000             # the route's limit per day: a longer day stays on the computer
LESSON_DAYS_CALLS = 5                     # parts per tick at most (the rest goes on the next ticks)


def _lesson_parts(days, sent):
    """The changed days in parts: [[(day, text, sha), ...], ...], oldest first."""
    parts, cur, size = [], [], 0
    for day in sorted(days):
        text = days[day]
        raw = len(text.encode('utf-8'))
        sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
        if sent.get(day) == sha or raw > LESSON_DAY_MAX_BYTES: continue
        if cur and (len(cur) >= LESSON_DAYS_PER_CALL or size + raw > LESSON_DAYS_PART_BYTES):
            parts.append(cur); cur, size = [], 0
        cur.append((day, text, sha)); size += raw
    if cur: parts.append(cur)
    return parts


def _lesson_to():
    return f"{_S.get('base_url') or ''}|{_S.get('agent') or ''}"


def lessons_erased_from(res):
    """Takes lessons_erased_at from a heartbeat answer: when it differs from the one kept, Planou lost days this runner
    had sent, so they are all forgotten and the next send_lesson_days sends every day again. Absent (an older Planou,
    or nothing ever erased): nothing changes."""
    mark = res.get('lessons_erased_at') if isinstance(res, dict) else None
    if not isinstance(mark, str) or not mark: return False
    with _locked(LESSON_DAYS_FILE):
        st = _load(LESSON_DAYS_FILE, {})
        to = _lesson_to()
        if not isinstance(st, dict) or st.get('to') != to: st = {'to': to}
        if st.get('erased_at') == mark: return False
        st.update(erased_at=mark, days={})
        _save(LESSON_DAYS_FILE, st)
    return True


def send_lesson_days(days, now=None):
    """Sends the changed days of `days` ({'AAAA-MM-DD': text}, watch_core.lessons.dias) to Planou, at most
    LESSON_DAYS_CALLS parts per call, only under confidentiality "detail" (under "title" and "minimum" the text stays on
    this machine, PLN1024). Returns the number of days Planou took; quiet on any failure (the next tick tries).
    What was sent is forgotten whenever Planou no longer has it: below "detail" (Planou erases the history), on a 409
    lessons_stay_local (its screen went below "detail") and when the receiving agent or Planou changes, so that back
    in "detail" every past day goes again."""
    if not _S['root'] or not active(): return 0
    if _S['confidentiality'] != 'detail':
        st = _load(LESSON_DAYS_FILE, {})
        if not isinstance(st, dict): _save(LESSON_DAYS_FILE, {})
        elif st.get('days') or st.get('retry_at'):           # the mark of the last erase stays
            _save(LESSON_DAYS_FILE, {k: v for k, v in st.items() if k in ('to', 'erased_at')})
        return 0
    if not days: return 0
    now = now or datetime.now(timezone.utc)
    to = _lesson_to()
    st = _load(LESSON_DAYS_FILE, {})
    if not isinstance(st, dict) or st.get('to') != to: st = {}
    st['to'] = to
    wait = _date_time(st.get('retry_at'))
    if wait and now < wait: return 0
    sent = st.get('days') if isinstance(st.get('days'), dict) else {}
    taken = 0
    for part in _lesson_parts(days, sent)[:LESSON_DAYS_CALLS]:
        try:
            _call('POST', '/agent/lessons', {'days': [{'day': d, 'text': x} for d, x, _ in part]})
        except PlanouError as e:
            if e.status in (404, 405, 409):
                st['retry_at'] = (now + timedelta(days=1)).isoformat()
                _log('docs.log', f'AVISO (planou): histórico das lições não aceito ({e.status} {e.code or ""}); de novo amanhã', now)
            if e.status == 409: sent, taken = {}, 0     # Planou erased the history: everything goes again in "detail"
            break
        for d, _, sha in part: sent[d] = sha        # a refused day (looks like a credential) is not asked again either
        taken += len(part)
    if taken: st.pop('retry_at', None)
    st['days'] = sent
    _save(LESSON_DAYS_FILE, st)
    return taken


# ---------------------------------------------------------------- tick interval (PLN0989)

# How often the runner looks at its sources (the heavy tick), for the Computador section of the employee's settings:
# the interval in force, the floor and whether this runner applies a change from Planou (the agent plugin's role_edit,
# kind "tick" of agent_docs_changed). Saved in cache/planou/tick_interval.json by the runner's start (agent.py
# --runner-env) and by each heavy tick, and sent with every heartbeat; an older Planou ignores the field.
TICK_FILE = 'tick_interval.json'
TICK_MIN, TICK_MAX = 60, 604800


def _tick_seconds(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and TICK_MIN <= v <= TICK_MAX else None


def set_tick_interval(interval_s, min_s=None, editable=False, root=None):
    """Saves the interval for the next heartbeats (`root`: an instance's folder, when the module is not configured).
    An interval out of 60..604800 saves nothing."""
    interval_s, min_s = _tick_seconds(interval_s), _tick_seconds(min_s)
    base = os.path.join(os.path.expanduser(root), 'cache', 'planou') if root else (_cache_dir() if _S['root'] else None)
    if not interval_s or not base: return None
    value = {'interval_s': interval_s, 'min_s': min_s, 'editable': editable is True}
    try:
        if _load_at(base, TICK_FILE) != value: fileio.write_json(os.path.join(base, TICK_FILE), value, indent=1)
    except OSError:
        return None
    return value


def _load_at(base, name):
    try:
        with open(os.path.join(base, name)) as f: return json.load(f)
    except (OSError, ValueError):
        return None


def tick_interval():
    """What the heartbeat sends as "tick_interval", or None (never saved, or unreadable)."""
    if not _S['root']: return None
    v = _load(TICK_FILE, None)
    if not isinstance(v, dict) or not _tick_seconds(v.get('interval_s')): return None
    return {'interval_s': v['interval_s'], 'min_s': _tick_seconds(v.get('min_s')), 'editable': v.get('editable') is True}


# A change of the interval takes effect right away: the light loop sees the event (kind "tick"), the `poll` command
# prints TICK_CHANGED first, and the runner applies it there (agent.py --apply-tick: role_edit, the same checks and the
# same answer as any edit of the Papel tab) and takes the new interval for its next heavy tick, without waking the
# session. The heavy tick still hands the event to the docs handler, which answers it only once (role_edits.json).
TICK_CHANGED = '== INTERVALO DAS FONTES MUDOU'
TICK_KIND = 'tick'


def docs_events(kind=None):
    """The agent_docs_changed events waiting in the inbox (of `kind`, when given), oldest first."""
    ib = _inbox()
    return [ib['events'][k] for k in sorted(ib['events'], key=int) if ib['events'][k].get('type') == DOCS_EVENT
            and (kind is None or (ib['events'][k].get('payload') or {}).get('kind') == kind)]


def tick_change_waiting():
    """True once for each new change of the interval in the inbox (its seq is kept in "tick_seen")."""
    ib = _inbox()
    seen = [str(x) for x in ib.get('tick_seen') or []]
    new = [str(e.get('seq')) for e in docs_events(TICK_KIND) if str(e.get('seq')) not in seen]
    if not new: return False
    ib['tick_seen'] = (seen + new)[-50:]
    _save('inbox.json', ib)
    return True


# ---------------------------------------------------------------- attachments ("Anexos da tarefa", Planou 0.15)

ATTACHMENT_TYPES = {'.md': 'text/markdown', '.markdown': 'text/markdown', '.txt': 'text/plain', '.pdf': 'application/pdf',
                    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
                    '.webp': 'image/webp', '.webm': 'video/webm', '.mp4': 'video/mp4',
                    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}
MAX_ATTACHMENT = 10 * 1024 * 1024
MAX_VIDEO_ATTACHMENT = 50 * 1024 * 1024          # Planou 0.75.0 (PLN0280): a video goes up to 50 MB, the rest to 10 MB
VIDEO_KINDS = ('.webm', '.mp4')
UPLOAD_BYTES_PER_S = 256 * 1024                  # the slowest upload the timeout allows for (a 50 MB video: ~260 s)


def max_size(name):
    """Largest attachment Planou takes for a file of this name: by the extension, as the server decides the type."""
    return MAX_VIDEO_ATTACHMENT if os.path.splitext(str(name or ''))[1].lower() in VIDEO_KINDS else MAX_ATTACHMENT


def size_label(name):
    """'50 MB (limite de vídeo)' or '10 MB'."""
    return f'{max_size(name) // (1024 * 1024)} MB' + (' (limite de vídeo)' if max_size(name) == MAX_VIDEO_ATTACHMENT else '')
# A refusal is final (cached: not retried until the file changes) only when the same file would be refused again: the
# codes of the per-task limit, size and type, or a status Planou gives for good (403 scope or not the agent's task, 413,
# 415, 422 validation). Anything else (the 409 `conflict` of two sends of the same source_key at once, a reply with no
# known code) goes again on the next tick (PLN0371).
ATTACH_FINAL_CODES = ('too_many_attachments', 'too_large', 'unsupported_type')
ATTACH_FINAL_STATUS = (403, 413, 415, 422)
ATTACH_NOT_AGAIN = ' Não vai de novo até o arquivo mudar.'
REFUSED_BY_PLANOU = 'recusado pelo Planou'      # what refusal_line's head says; `attach` tells it apart by this
# what to do about each refusal Planou explains (PLN0338); the plugin has no command to delete an attachment
ATTACH_HINTS = {
    'too_many_attachments': 'Apague anexos de rodadas antigas pelo detalhe da tarefa no Planou (o plugin não apaga anexo) '
                            'e envie de novo.',
    'too_large': 'Reduza ou divida o arquivo e envie de novo.',
    'unsupported_type': 'Envie num tipo aceito (confira a extensão e o conteúdo do arquivo).',
}


def final_refusal(status, code):
    """True when Planou would refuse the same file again (see ATTACH_FINAL_CODES)."""
    return code in ATTACH_FINAL_CODES or status in ATTACH_FINAL_STATUS


def refusal_line(source_key, task, name, e):
    """The AVISO for an attachment Planou refused: its own message and code (the /v1 error body), plus what to do. A
    reply without a body (code `http`) says so instead of guessing. It does not say it will not go again: ATTACH_SAID
    does where it is printed, and the log and `attach` add it where it is not."""
    head = f'AVISO (planou): anexo {source_key} de {task} ({name}) {REFUSED_BY_PLANOU} ({e.status} {e.code})'
    if e.code == 'http':
        return f'{head}: o Planou não disse o motivo.'
    hint = ATTACH_HINTS.get(e.code)
    return f'{head}: {e.message}' + (f' {hint}' if hint else '')


def cached_refusal(task, source_key):
    """The AVISO saved with a refusal of this task and key (cache/planou/attachments.json), for `attach` to repeat when the
    same file is sent again by hand: [] when there is none."""
    code, _pid = _task_ref(task)
    line = (_load('attachments.json', {}).get(f'{code}|{source_key}') or {}).get('line')
    return [line] if line else []


def _multipart(fields, filename, data, content_type):
    """multipart/form-data body with the text `fields` and one `file`. The name goes quoted (commas, parentheses and
    `&` are fine there) with an ASCII fallback, plus filename* in UTF-8 and the explicit `name` field."""
    import uuid
    b = uuid.uuid4().hex
    ascii_name = ''.join(c if 32 <= ord(c) < 127 and c not in '"\\' else '_' for c in filename)
    parts = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode() + str(v).encode() + b'\r\n')
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{ascii_name}"; '
                 f"filename*=UTF-8''{urllib.parse.quote(filename, safe='')}\r\n"
                 f'Content-Type: {content_type}\r\n\r\n'.encode() + data + b'\r\n')
    parts.append(f'--{b}--\r\n'.encode())
    return b''.join(parts), f'multipart/form-data; boundary={b}'


def _task_ref(ref):
    """(cache code, id for the URL) of a task: a code of the agent's own sync (its pid once created), a task of the queue
    (pid or task_id) or, passed through, anything shaped like a pid (CAR0012) or a task uuid (the server finds a task by
    pid, id or source_key). (code, None) when the task is not known yet: the sync has not created it."""
    r = str(ref or '').strip()
    known = _load('state.json', {}).get('tasks') or {}
    if r in known: return r, (known[r] or {}).get('pid')
    for c, v in known.items():
        if v.get('pid') and str(v['pid']).upper() == r.upper(): return c, v['pid']
    for v in _queue()['tasks'].values():
        if v.get('left'): continue
        if r.upper() == str(v.get('pid') or '').upper() or r == str(v.get('task_id') or ''):
            return str(v.get('pid') or v.get('task_id')), str(v.get('pid') or v.get('task_id'))
    if _PID.match(r) or _UUID.match(r): return r.upper() if _PID.match(r) else r, r
    return r, None


def _ignored(code, source_key, cache=None):
    """True when the person deleted this attachment of this task in Planou (a 202 `result: ignored` once): the key
    is never sent again. A cache written before PLN0175 has the same `result`, so it counts too."""
    cache = _load('attachments.json', {}) if cache is None else cache
    return (cache.get(f'{_task_ref(code)[0]}|{source_key}') or {}).get('result') == 'ignored'


def _send(code, source_key, path=None, data=None, name=None, now=None):
    """(outcome, lines) of one attachment: sent, unchanged, pending (no pid yet, 404 or network: a later tick sends it),
    inactive (Planou off or "minimum"), missing, refused, ignored (the person deleted it in Planou: never again).
    Planou answering `minimum_confidentiality` also makes "minimum" the level in force, until a heartbeat says otherwise."""
    if not active(): return 'inactive', []
    if _S['confidentiality'] == 'minimum': return 'inactive', []
    now = now or datetime.now(timezone.utc)
    code, pid = _task_ref(code)
    cache = _load('attachments.json', {})
    k = f'{code}|{source_key}'
    if (cache.get(k) or {}).get('result') == 'ignored': return 'ignored', []    # before reading up to 50 MB
    if data is None:
        if not path or not os.path.isfile(path): return 'missing', []
        with open(path, 'rb') as f: data = f.read()
    name = name or os.path.basename(path or '') or f'{source_key}.md'
    sha = hashlib.sha256(data).hexdigest()
    prev = cache.get(k) or {}
    if prev.get('sha') == sha and prev.get('name') == name and (
            not prev.get('refused') or final_refusal(prev.get('status'), prev.get('refused'))):
        # a final refusal holds until the file changes; one that was not final (a 409 cached before PLN0371) goes again
        return ('refused' if prev.get('refused') else 'unchanged'), []
    # the same content already went up under another key of this task (job-scout's `cv` and a `file:` of the same PDF)
    if any(kk.startswith(f'{code}|') and kk != k and v.get('sha') == sha and v.get('id') for kk, v in cache.items()):
        return 'unchanged', []
    if len(data) > max_size(name):          # checked before sending: the limit of the type, by the name's extension
        line = (f'AVISO (planou): anexo {source_key} de {code} ({name}, {len(data) / 1e6:.0f} MB) passa de '
                f'{size_label(name)}; não enviado')
        _cache_put(k, {'sha': sha, 'name': name, 'refused': 'too_large', 'line': line, 'at': now.isoformat()})
        return 'refused', [line]
    ctype = ATTACHMENT_TYPES.get(os.path.splitext(name)[1].lower(), 'application/octet-stream')
    if not pid: return 'pending', []      # the sync has not created the task (or refused it): a later tick sends it
    ref = urllib.parse.quote(pid, safe=':@-._~')
    body, mtype = _multipart({'source_key': source_key, 'name': name}, name, data, ctype)
    try:
        # a video takes longer to go up: the timeout grows with the size (a timeout is retried on the next tick)
        _, res = _call('POST', f'/agent/tasks/{ref}/attachments', raw=body, content_type=mtype,
                       timeout=max(60, 30 + len(data) // UPLOAD_BYTES_PER_S))
    except PlanouError as e:
        if e.status == 404: return 'not_found', []          # not synced yet (the next tick tries again), or gone
        if e.code == MINIMUM_CONF:
            # The agent screen went to "minimum" after the last heartbeat. Taken as the level in force, so nothing else
            # goes while it lasts (the `inactive` above); not cached as a refusal: the file goes once the screen rises.
            confidentiality_from({'confidentiality': 'minimum'}, 'attachment', now)
            return 'inactive', [f'AVISO (planou): anexo {source_key} de {code} ({name}) fica no computador: '
                                f'a ficha do Planou está em Mínimo']
        if final_refusal(e.status, e.code):
            line = refusal_line(source_key, code, name, e)
            _cache_put(k, {'sha': sha, 'name': name, 'refused': e.code, 'status': e.status, 'line': line,
                           'at': now.isoformat()})
            _log('attachments.log', line + ATTACH_NOT_AGAIN, now)      # the tick shows only the log: it says it here
            return 'refused', [line]
        if e.status:        # a 409 of a concurrent send, a 5xx, a code we do not know: the next tick tries again
            why = e.message if e.code != 'http' else 'o Planou não disse o motivo'
            return 'pending', [f'AVISO (planou): anexo {source_key} de {code} ({name}) não entrou agora '
                               f'({e.status} {e.code}): {why}']
        return 'pending', [f'AVISO (planou): anexo {source_key} de {code}: {e}']
    res = res if isinstance(res, dict) else {}
    if res.get('result') == 'ignored':      # 202: the person deleted it; Planou ignores this key on this task from now on
        _cache_put(k, {'sha': sha, 'name': name, 'result': 'ignored', 'reason': res.get('reason'), 'at': now.isoformat()})
        _log('attachments.log', f'{code} {source_key} ignored ({res.get("reason") or "sem motivo"}) {name}', now)
        return 'ignored', []
    _cache_put(k, {'sha': sha, 'name': name, 'id': res.get('id'), 'result': res.get('result'), 'at': now.isoformat()})
    _log('attachments.log', f'{code} {source_key} {res.get("result") or "ok"} {name}', now)
    return ('unchanged' if res.get('result') == 'unchanged' else 'sent'), []


def _cache_put(k, entry):
    """One entry of cache/planou/attachments.json, under its lock (the runner's tick and the CLI may send at once)."""
    with _locked('attachments.json'):
        cache = _load('attachments.json', {})
        cache[k] = entry
        _save('attachments.json', cache)


def attach(code, source_key, path=None, data=None, name=None, now=None):
    """Sends a file to the agent's task `code` (the code of the synced item, its pid, or a task of the queue by pid)
    under the attachment's `source_key` (stable per kind: 'roteiro', 'cv', 'respostas'), only when the content or the
    name changed since the last send (sha256 in cache/planou/attachments.json). Missing file: nothing. 404 (the task
    does not exist yet) and network failures are retried on a later tick; a file over the limit of its type (50 MB for a
    video, 10 MB for the rest) is not sent; a final refusal (too_many_attachments, too_large, unsupported_type, 403, 413,
    415, 422) is not retried until the file changes, any other error (a 409 of a concurrent send) goes again on a later call; an attachment the person deleted (202 ignored) is never sent again under that key, not even
    a new version (if the person restores it from the Lixeira, new versions stay local). Nothing goes under "minimum"
    confidentiality. Returns lines (AVISO on failure; an ignored attachment is not a failure: only attachments.log)."""
    outcome, out = _send(code, source_key, path, data, name, now)    # a 404 is retried on every call (job-scout's tick)
    if outcome == 'refused' and out and REFUSED_BY_PLANOU in out[0]:    # no ATTACH_SAID after these lines
        out = [out[0] + ATTACH_NOT_AGAIN] + out[1:]
    return out


# Files the agent produces for a task, or that a description cites (PLN0052): they go as attachments of the task, and
# the text says "ver anexo" instead of a local path nobody else can open. Only what passes the local gate goes up.
_PID = re.compile(r'^[A-Za-z]{2,10}\d+$')
_UUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
# a local path in text: in backticks, or bare, starting at / or ~/ (not inside a URL or a word) and running to the
# first extension Planou accepts, spaces included ("artifacts/2026-09-28 previsao-horas.md")
_CITED_TICKS = re.compile(r'`(~?/[^`\n]+)`')
_CITED_BARE = re.compile(r'(?<![\w:/.~`-])(~?/[^\n`\'"<>()\[\]{}|]*?\.(?:md|markdown|txt|pdf|png|jpe?g|gif|webp|webm|mp4|docx))(?![\w-]|\.\w)',
                         re.I)
NOT_FOUND_WAIT = timedelta(days=1)  # a registered file whose task Planou does not find is tried again a day later
_DENY_DIRS = {'secrets', '.ssh', '.gnupg', '.aws', '.kube', '.docker', 'cache', '.cache', '.git'}
_DENY_NAME = re.compile(r'(?i)(^\.env|\.env$|token|cookie|credential|secret|passw|senha|\.key$|\.pem$|id_rsa)')
_TEXT_KINDS = ('.md', '.markdown', '.txt')
MAX_PER_TASK = 20                   # this agent's own cap per task; Planou's (Attachments:MaxPerTask, 100 by default) counts
                                    # every live attachment, the person's ones too (PLN1046)
SEEN_TEXT = 'ver anexo'


def attachable(path):
    """(real path, None) when the file may go up as an attachment, else (None, why): a regular file, a type Planou
    accepts, 1 byte to the limit of its type (50 MB for a video, 10 MB for the rest), outside secrets/, .ssh, caches and
    git, no credential-looking name, and a text file without
    a credential in it."""
    try:
        p = os.path.realpath(os.path.expanduser(str(path or '').strip()))
    except (TypeError, ValueError):
        return None, 'caminho inválido'
    if not os.path.isfile(p): return None, 'não existe'
    ext = os.path.splitext(p)[1].lower()
    if ext not in ATTACHMENT_TYPES: return None, f'tipo {ext or "sem extensão"} não aceito pelo Planou'
    parts = [x.lower() for x in p.split(os.sep)]
    if any(x in _DENY_DIRS for x in parts[:-1]) or _DENY_NAME.search(parts[-1]):
        return None, 'caminho de credencial ou de cache: não vai como anexo'
    size = os.path.getsize(p)
    if size == 0: return None, 'arquivo vazio'
    if size > max_size(p): return None, f'passa de {size_label(p)}'
    if ext in _TEXT_KINDS:
        try:
            with open(p, 'rb') as f: text = f.read().decode('utf-8', 'replace')
        except OSError:
            return None, 'não deu para ler'
        if _SECRET_VALUE.search(text): return None, 'o texto parece ter uma credencial'
    return p, None


def file_key(path):
    """source_key of a file attached by path: `file:<name>` (the same file sent by the tick and by hand is one
    attachment; a new version replaces it)."""
    return ('file:' + os.path.basename(path))[:200]


def cited_files(text):
    """[(the text as cited, real path)] of the local files a text cites that pass attachable(), once each. A video
    (.webm, .mp4) is never attached by citation, only by an explicit `attach` (PLN0302): it may be a meeting recording
    with client data. The bare pattern still stops at its extension, so the path stays as written in the text."""
    out, seen = [], set()
    for rx in (_CITED_TICKS, _CITED_BARE):
        for m in rx.finditer(str(text or '')):
            raw = m.group(1).strip()
            real, _why = attachable(raw)
            if real and os.path.splitext(real)[1].lower() in VIDEO_KINDS: continue     # only by an explicit attach
            if real and real not in seen:
                seen.add(real)
                out.append((m.group(0) if rx is _CITED_TICKS else raw, real))
    return out


def without_paths(text, cited=None):
    """(text with each attachable local path replaced by "[ver anexo: <name>]", [real paths])."""
    cited = cited_files(text) if cited is None else cited
    t = str(text or '')
    for raw, real in sorted(cited, key=lambda c: -len(c[0])):
        t = t.replace(raw, f'[{SEEN_TEXT}: {os.path.basename(real)}]')
    return t, [real for _, real in cited]


def _registry():
    r = _load('attach_files.json', {})
    return r if isinstance(r, dict) else {}


def register_files(task, files, now=None):
    """Remembers files of a task (cache/planou/attach_files.json {task: {source_key: path}}): every tick sends them again
    when they change (sha256), or for the first time once the sync created the task."""
    if not files: return
    with _locked('attach_files.json'):
        reg = _registry()
        cur = reg.setdefault(str(task), {})
        changed = False
        for f in files:
            k = file_key(f)
            if cur.get(k) != f and (k in cur or len(cur) < MAX_PER_TASK):
                cur[k] = f; changed = True
        if changed: _save('attach_files.json', reg)


def known_attachments(task):
    """The source_keys this agent knows on `task`: sent (cache/planou/attachments.json) or registered to go
    (attach_files.json). A key the person deleted in Planou (ignored) or that Planou refused is not on the task."""
    code, _pid = _task_ref(task)
    keys = {k.split('|', 1)[1] for k, v in _load('attachments.json', {}).items()
            if k.startswith(f'{code}|') and isinstance(v, dict) and v.get('result') != 'ignored' and not v.get('refused')}
    reg = _registry()
    for t in {str(task), code}: keys |= set((reg.get(t) or {}).keys())
    return keys


def attach_file(task, path, name=None, now=None):
    """Attaches a local file the agent produced for `task` (code, pid or queue task) and registers it, so a later tick
    retries it and sends each new version. Returns (outcome, lines): sent, unchanged, pending, inactive, blocked (the
    local gate said no: the reason is in the lines), missing."""
    real, why = attachable(path)
    if not real: return ('missing' if why == 'não existe' else 'blocked'), [f'anexo não enviado ({why}): {path}']
    if not active() or _S['confidentiality'] == 'minimum': return 'inactive', []
    register_files(task, [real], now)
    out = _send(task, file_key(real), path=real, name=name, now=now)
    if out[0] in ('not_found', 'ignored'): _forget(task, file_key(real))   # a mistyped task, or deleted by the person
    return out


def _forget(task, key):
    with _locked('attach_files.json'):
        reg = _registry()
        (reg.get(task) or {}).pop(key, None)
        if task in reg and not reg[task]: reg.pop(task)
        _save('attach_files.json', reg)


_FLUSHED = {'at': None}
ATTACH_SAID = {                     # what `attach` prints for each outcome
    'sent': 'anexo {name} enviado para {task}',
    'unchanged': 'anexo {name} igual ao que já está em {task}; nada enviado',
    'pending': 'anexo {name} guardado: vai para {task} no próximo tick (a tarefa ainda não existe no Planou, falhou a rede '
               'ou o Planou pediu para tentar de novo)',
    'not_found': 'a tarefa {task} não existe no Planou (ou não é deste agente); nada enviado',
    'inactive': 'nada enviado: Planou desligado para este agente (config, chave, modo teste) ou confidencialidade "minimum"',
    'blocked': 'nada enviado',
    'missing': 'nada enviado',
    'refused': 'o Planou recusou o anexo {name}; só vai de novo quando o arquivo mudar',
    'ignored': 'a pessoa apagou o anexo {name} de {task} no Planou; ele não vai de novo',
}


def flush_attachments(now=None):
    """Sends the registered files that changed or never went up (called by the sync and the tick heartbeat, at most
    once a minute per process). A file that is gone, no longer passes the gate, or that the person deleted in Planou
    (202 ignored) leaves the registry. Prints nothing:
    a failure goes to cache/planou/attachments.log (an AVISO line in the sync output would read as Planou down and hold
    the asks of the tick). Returns []."""
    if not active() or _S['confidentiality'] == 'minimum': return []
    now = now or datetime.now(timezone.utc)
    if _FLUSHED['at'] and timedelta(0) <= now - _FLUSHED['at'] < timedelta(minutes=1): return []
    _FLUSHED['at'] = now
    lines, gone = [], []
    missing = _load('attach_missing.json', {})
    cache = _load('attachments.json', {})
    waits = {}
    for task, files in list(_registry().items()):
        for k, f in list((files or {}).items()):
            real, _why = attachable(f) if not _ignored(task, k, cache) else (None, 'ignored')
            if not real:
                gone.append((task, k))      # gone, no longer passes the gate, or deleted by the person in Planou
                continue
            with open(real, 'rb') as fh: sha = hashlib.sha256(fh.read()).hexdigest()
            m = missing.get(f'{task}|{k}') or {}
            if m.get('sha') == sha and now - datetime.fromisoformat(m['at']) < NOT_FOUND_WAIT:
                waits[f'{task}|{k}'] = m
                continue                # Planou did not find the task a moment ago: no 50 MB upload on every tick
            outcome, out = _send(task, k, path=real, now=now)
            lines += out
            if outcome == 'ignored': gone.append((task, k))
            if outcome == 'not_found': waits[f'{task}|{k}'] = {'sha': sha, 'at': now.isoformat()}
    if waits != missing: _save('attach_missing.json', waits)
    if gone:
        with _locked('attach_files.json'):
            reg = _registry()
            for task, k in gone:
                (reg.get(task) or {}).pop(k, None)
                if task in reg and not reg[task]: reg.pop(task)
            _save('attach_files.json', reg)
    for ln in lines:
        if REFUSED_BY_PLANOU not in ln: _log('attachments.log', ln, now)      # a refusal was logged where it happened
    return []


# ---------------------------------------------------------------- current task (spec 8.3)

def current_task(pid=None, at=None, now=None):
    """Without pid: the task in progress at `at` (default now), or None. With pid: marks it ('-' closes the marker).
    The history (cache/planou/current_task.jsonl, pid@time) lets the cost hook attribute a turn to the task that was
    in progress when it started."""
    if not _S['root']: return None
    f = os.path.join(_cache_dir(), 'current_task.jsonl')
    if pid is not None:
        os.makedirs(_cache_dir(), exist_ok=True)
        with open(f, 'a') as out:
            out.write(json.dumps({'pid': None if pid == '-' else pid.strip().upper(),
                                  'at': (now or datetime.now(timezone.utc)).isoformat()}) + '\n')
        return None if pid == '-' else pid.strip().upper()
    at = at or datetime.now(timezone.utc)
    cur = None
    try:
        for ln in open(f):
            try: m = json.loads(ln)
            except ValueError: continue
            if datetime.fromisoformat(m['at']) <= at: cur = m.get('pid')
    except OSError:
        return None
    return cur


# ---------------------------------------------------------------- CLI

def _key_set():
    print('Cole a chave do Planou (pl_ag_...) e tecle Enter:', file=sys.stderr)
    key = sys.stdin.readline().strip()
    if not key.startswith('pl_ag_'):
        print('Isso não parece uma chave do Planou (começa com pl_ag_).', file=sys.stderr)
        return 2
    d = os.path.dirname(_key_file())
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(_key_file(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(f'PLANOU_AGENT_KEY={key}\n')
    os.chmod(_key_file(), stat.S_IRUSR | stat.S_IWUSR)
    print(f'Chave gravada em {_key_file()} (0600).')
    return 0


def agent_root(agent):
    """Folder of an agent (watch_core.config.agent_root): ~/.config/agent/<agent> when it exists, else the legacy folder,
    ~/.config/work-watch/<instance> for work-watch-<instance> and ~/.config/<agent> otherwise."""
    return config.agent_root(agent)


def _work_watch(agent):
    return str(agent or '').startswith('work-watch-')


def _strict_live(agent, root):
    """Agents that are live only with `"live": true`: work-watch instances and every agent of the agent plugin."""
    return _work_watch(agent) or config.is_agent_layout(root)


def agent_settings(root, agent=None):
    """The "planou" block of the agent's own config (config/config.json or config.json in its folder), or None.
    `"live": false`, `"test": true` or `"mode": "test"` in that config mean test mode: nothing is sent. A work-watch
    instance and an agent of the agent plugin are live only with `"live": true` (a new one starts in test mode)."""
    for rel in ('config/config.json', 'config.json'):
        try:
            with open(os.path.join(root, rel)) as f:
                c = json.load(f)
        except (OSError, ValueError):
            continue
        pc = c.get('planou') if isinstance(c, dict) else None
        if not isinstance(pc, dict): return None
        test = c.get('test') is True or c.get('mode') == 'test' or pc.get('live') is False
        if _strict_live(agent, root) and c.get('live') is not True: test = True
        return {**pc, 'live': not test}
    return None


def planou_name(instance, pc=None):
    """The agent's name in Planou: "planou.agent" of the instance config (PLN0282: the planou-dev instance renamed to
    planou keeps talking to Planou as planou-dev until the person renames it there too), else the instance name."""
    v = (pc or {}).get('agent') if isinstance(pc, dict) else None
    v = v.strip() if isinstance(v, str) else ''
    return v if AGENT_NAME_RE.fullmatch(v) else instance


AGENT_NAME_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,60}')


def configure_agent(agent, root=None, plugin_version=None):
    """configure() from the agent's own config: what the runner, the CLI and the cost hook use. Without a "planou"
    block the module stays off. Draft text: "drafts_in_planou" in the block (default true, false for work-watch).
    `agent` is the instance; the name in Planou is planou_name() ("planou.agent", default the instance)."""
    root = os.path.expanduser(root) if root else agent_root(agent)
    pc = agent_settings(root, agent)
    default_conf = 'minimum' if _work_watch(agent) else 'title'
    configure(planou_name(agent, pc), root, instance=agent, project=(pc or {}).get('project'), confidentiality=(pc or {}).get('confidentiality') or default_conf,
              publish=bool(pc) and pc.get('publish', True) is not False, live=(pc or {}).get('live', True),
              plugin_version=plugin_version, drafts_text=(pc or {}).get('drafts_in_planou', not _work_watch(agent)) is True)
    return pc


def _text_arg(value):
    """'-' reads the text from stdin (no quoting trouble in the shell, and it never lands in the shell history)."""
    return sys.stdin.read().strip() if value == '-' else value


def _queue_list():
    """GET /agent/queue: everything still in the agent's queue in Planou (waiting, handed out, started, in review,
    blocked). PlanouError when unreachable or older than the route."""
    _, res = _call('GET', '/agent/queue')
    if not isinstance((res or {}).get('tasks'), list): raise PlanouError(0, 'no_queue', 'sem a lista da fila')
    return res


def _gone(remote, asked):
    """(queue task_ids, changes task_ids) noted here before `asked` whose task Planou's list does not have."""
    pids = {str(v.get('pid') or '').upper() for v in remote.values()} - {''}
    out = lambda tid, v: tid not in remote and str(v.get('pid') or '').upper() not in pids
    q = [tid for tid, v in _queue()['tasks'].items() if not v.get('left') and out(tid, v) and (v.get('received_at') or '') < asked]
    c = [tid for tid, v in changes_open().items() if out(tid, v) and (v.get('noted_at') or '') < asked]
    return q, c


def _forget_gone(remote, asked, now=None):
    """`fila ver` with Planou's list (PLN0925): a local queue entry or an open adjustment whose task is not in it any more
    (concluded, taken out, or events the runner applied after the agent concluded it) is tombstoned here, with the high
    water as its seq, so neither `fila ver` nor `fila done` (ESPERE) shows it again and an older event applied later never
    brings it back. This also covers the events the agent had not fetched when it concluded the task (the runner down),
    which its own mark (_high_water(), local only) cannot know of.

    Only what was noted before the list was asked. The high water is read first and the list asked again: a task that
    came back meanwhile is in the second list. The runner may still note a new round while this writes (no lock over
    HTTP): under each lock an entry noted after the list was asked or above the high water stays as it is."""
    q, c = _gone(remote, asked)
    if not q and not c: return
    hw = _high_water()
    try:
        again = {str(r.get('task_id') or r.get('pid')): r for r in _queue_list().get('tasks') or []}
    except PlanouError:
        return
    q, c = _gone({**remote, **again}, asked)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    for tid in c: _clear_change(tid, 'not_in_queue', now, seq=hw, upto=hw)
    if not q: return
    with _locked('queue.json'):
        qq = _queue()
        for tid in q:
            v = qq['tasks'].get(tid)
            if not v or v.get('left') or int(v.get('seq') or 0) > hw or (v.get('received_at') or '') >= asked: continue
            qq['tasks'][tid] = _left_entry(v, 'not_in_queue', stamp, seq=hw)
        _save('queue.json', qq)


# fields the contract marks nullable on purpose: a null from GET /agent/queue means "none", not "unknown"
QUEUE_NULLABLE = ('deadline', 'due', 'held', 'mark', 'epic')


def queue_view():
    """fila ver: the local queue (whole payloads) merged with Planou's GET /agent/queue, which says what is released
    (within the limit "Ao mesmo tempo") and what waits. Each task gets `status`: "liberada" or "na fila". Planou
    unreachable, or older than the route: the local copy alone ("source": "cache")."""
    tasks = {str(v.get('task_id') or v.get('pid')): dict(v) for v in queue_tasks()}
    out = {'task_queue': queue_enabled(), 'source': 'cache'}
    if active():
        asked = datetime.now(timezone.utc).isoformat()
        try:
            res = _queue_list()
            remote = {}
            for r in res.get('tasks') or []:
                tid = str(r.get('task_id') or r.get('pid'))
                # a null is Planou's answer for QUEUE_NULLABLE (Prazo, date, hold, mark or epic taken off the task): it beats
                # the local copy; the other nulls and the keys it did not send (an older Planou) keep what the copy has
                remote[tid] = {**tasks.get(tid, {}), **{k: v for k, v in r.items() if v is not None or k in QUEUE_NULLABLE}}
            out.update(source='planou', wip=res.get('wip'), busy=res.get('busy'))
            _forget_gone(remote, asked)
            tasks = remote
        except PlanouError:
            pass
    # an adjustment asked goes with its task (the brief of the rework), and a task that waits for one is listed even when
    # neither list has it (with Planou's list, only one noted after the list was asked: _forget_gone ended the others)
    for tid, chg in changes_open().items():
        row = tasks.get(tid) or next((v for v in tasks.values() if chg.get('pid') and v.get('pid') == chg.get('pid')), None)
        if row is None:
            row = tasks[tid] = {'task_id': tid, 'pid': chg.get('pid'), 'title': chg.get('title'), 'released': False,
                                'state': 'changes_requested', 'pr_url': chg.get('pr_url')}
        if chg.get('phase') == 'pending' and out['source'] == 'planou' and released(row) and row.get('state') in ('sent', 'started'):
            # Planou already handed it out again (the event is on its way): the rework may start
            with _locked('changes.json'):
                c = _changes()
                if (c['tasks'].get(tid) or {}).get('phase') == 'pending':
                    c['tasks'][tid]['phase'] = chg['phase'] = 'rework'
                    _save('changes.json', c)
        last = (chg.get('asks') or [{}])[-1]
        row['ajuste_pedido'] = {'fase': 'esperando a fila' if chg.get('phase') == 'pending' else 'retrabalho',
                                'textos': [a.get('text') for a in chg.get('asks') or []],
                                'pr_url': chg.get('pr_url') or row.get('pr_url'),
                                'pedido_em': last.get('at'),
                                'pedido_por': requested_by(last.get('by'), last.get('by_kind'), last.get('by_role'),
                                                           last.get('in'))}
        br = None if row['ajuste_pedido']['pr_url'] else own_branch(row)
        if br: row['ajuste_pedido']['branch'] = br
    rows = list(tasks.values())
    for v in rows:
        v['status'] = 'liberada' if released(v) else 'na fila'
        own = None if v.get('left') or v.get('state') == 'changes_requested' else own_handoff(v)
        if own and own.get('role'):
            # handed to itself (PLN0281, PLN0286): the column's part goes to a new worker
            v['mesma_instancia'] = {'coluna': own.get('column'), 'papel': own.get('role'), 'nota': own.get('note')}
    if out['source'] == 'cache': rows.sort(key=lambda v: (not released(v), int(v.get('seq') or 0)))
    out['tasks'] = rows
    pause = paused()
    if pause:
        # cost-cap pause: nothing new starts; the ones in progress finish (or block with a note)
        held = _pause()['held']
        out['pausado'] = {**{k: pause.get(k) for k in ('reason', 'label', 'since', 'until')},
                          'em_andamento': [r.get('pid') for r in pause.get('in_progress') or []],
                          'travadas_pela_pausa': [h.get('pid') for h in held]}
    moving = move_requested()
    if moving:
        out['mudanca'] = {k: moving.get(k) for k in ('move_id', 'computer', 'host', 'confirmed_at')}
    return out


def declared():
    """What the next heartbeat declares: the capabilities (the server replaces its list with this one) and the optional
    lists it carries when due (tools, links), with how many items each one has saved locally (None = none saved)."""
    tools = _load('tools.json', None) if _S['root'] else None
    links = _load('links.json', None) if _S['root'] else None
    count = lambda d, k: len(d[k]) if isinstance(d, dict) and isinstance(d.get(k), list) else None
    caps = capabilities()
    return {'capabilities': caps, 'roles': roles() if caps else None, 'tools': count(tools, 'tools'), 'links': count(links, 'links')}


def queue_limit():
    """The limit "Ao mesmo tempo" of the Fila tab as Planou has it now (GET /agent/queue): {wip, busy, source}. With the
    queue off: None. Planou unreachable or older than the route: wip and busy None, source "cache"."""
    if not queue_enabled(): return None
    out = {'wip': None, 'busy': None, 'source': 'cache'}
    if active():
        try:
            _, res = _call('GET', '/agent/queue')
            if isinstance(res, dict): out.update(wip=res.get('wip'), busy=res.get('busy'), source='planou')
        except PlanouError:
            pass
    return out


def _fila(a, ap):
    """fila ver: the queue tasks with the agent (JSON, whole payload, liberada or na fila). fila STATE [PID]: progress."""
    sub = (a.arg or ['ver'])[0]
    if sub == 'ver':
        print(json.dumps(queue_view(), ensure_ascii=False, indent=1))
        return 0
    if sub == 'refinar':
        if not a.note: ap.error('use: fila refinar [PID] --note "o que precisa acertar" (ou --note - para ler do stdin)')
        opts = [(o.split('=', 1)[0].strip(), o.split('=', 1)[1].strip(), False) for o in a.option if '=' in o]
        try:
            res = refine(_text_arg(a.note), a.arg[1] if len(a.arg) > 1 else None, opts)
        except PlanouError as e:
            print(f'AVISO (planou): {e.message}', file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False))
        print('ESPERE: a tarefa aguarda a resposta do usuario; ela volta pela fila (-- FILA) quando ele responder.')
        return 0
    if sub == 'worker-start':
        if len(a.arg) < 2 or not a.role or not a.label:
            ap.error("use: fila worker-start PID [--task PID2 ...] --role dev|integrator|review|other --label '<uma linha>'")
        return _worker_start_cli(a.arg[1:] + (a.task or []), a)
    if sub == 'worker':
        if len(a.arg) < 2 or None in (a.role, a.tokens, a.steps, a.duration_ms, a.result):
            ap.error('use: fila worker PID --role dev|integrator --tokens N --steps N --duration-ms N --result feito|parcial|falhou [--model M] [--key K] [--phases-from ARQ]')
        measured = used = None
        if a.phases_from:
            from . import phases as _phases
            measured, used, why = _phases.measure(a.phases_from)
            if why: print(f'AVISO (planou): tempo por fase e uso nao medidos ({why}); a entrega vai sem eles.', file=sys.stderr)
            else:
                if not measured: print('AVISO (planou): tempo por fase nao medido (registro do worker sem tempo medido); a entrega vai sem ele.', file=sys.stderr)
                if not used: print('AVISO (planou): uso do worker nao medido (registro sem respostas com uso); a entrega vai sem custo.', file=sys.stderr)
        try:
            res = worker_delivery(a.arg[1], a.role, a.tokens, a.steps, a.duration_ms, a.result, a.model, key=a.key, phases=measured,
                                  usage=used)
        except PlanouError as e:
            print(f'AVISO (planou): {e.message}', file=sys.stderr)
            return 1
        if res is None:
            print('AVISO (planou): este Planou ainda nao tem a rota de entregas (versao antiga); nada gravado, siga o trabalho.',
                  file=sys.stderr)
            return 0
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if sub == 'ajuste':
        if len(a.arg) < 2 or not a.text: ap.error('use: fila ajuste PID --text "o que ajustar" (ou --text -) [--pr-url URL] [--to author|previous]')
        if a.to is not None and a.to not in CHANGES_TO: ap.error(f'fila ajuste --to: {" ou ".join(CHANGES_TO)}')
        try:
            text = _text_arg(a.text)
            res = request_changes(text, a.arg[1], a.pr_url, to=a.to)
        except PlanouError as e:
            if e.code == 'not_in_queue':
                print(f'PARE: a tarefa nao esta mais com o agente ({e.message}). Nada foi devolvido.')
                return 3
            if e.code == 'not_released':
                print(f'ESPERE: a tarefa ainda nao foi liberada ({e.message}). Revise so quando vier -- FILA LIBERADA.')
                return 4
            if e.code == 'held_manual':
                print(f'ESPERE: {HELD_MANUAL_MSG} ({e.message}). Nao revise: a pessoa tem de passar a tarefa.')
                return 4
            if e.code == 'no_previous_owner':
                print(f'SEM DEV: a tarefa nao chegou pelo handoff de outro agente ({e.message}); nao ha a quem devolver. '
                      f'Peca a pessoa: printf \'%s\' "<ajuste>" | fila blocked {a.arg[1]} --note -')
                return 5
            print(f'AVISO (planou): {e.message}', file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False))
        who = (res.get('assignee') or {}).get('name') or 'o dev'
        ps = res.get('project_state')
        ps = ps.get('name') if isinstance(ps, dict) else ps
        pid = res.get('pid') or a.arg[1]
        br = None if res.get('pr_url') else own_branch({'task_id': res.get('task_id'), 'pid': pid})
        pr = f'na mesma PR ({res["pr_url"]})' if res.get('pr_url') else f'na mesma branch ({br})' if br else 'na mesma PR'
        if (res.get('assignee') or {}).get('kind', 'agent') == 'agent' and is_me(who):
            # PLN0286: the own review or QA sends it back to this same agent's dev column, like between agents
            print(f'DEVOLVIDA: {pid} voltou para {ps or "a coluna do dev"} ({who}, este mesmo agente) como retrabalho, {pr}: '
                  f'nao comecar agora; vem -- AJUSTE PEDIDO {pid} e, com a vaga, -- FILA LIBERADA {pid} -> RETRABALHO '
                  '(worker de dev na mesma branch, depois `fila handoff` e a revisao de novo por um worker NOVO).')
            return 0
        print(f'DEVOLVIDA: {pid} voltou para {ps or "a coluna do dev"} ({who}) como retrabalho, {pr}; nao esta mais com o agente.')
        return 0
    if a.resolution and (sub != 'done' or a.resolution not in DONE_RESOLUTIONS):
        ap.error('--resolution (done|no_action|discarded) so vale com `fila done`')
    if a.no_code and sub != 'done': ap.error('--no-code so vale com `fila done`')
    if a.final and sub != 'done': ap.error('--final so vale com `fila done`')
    if a.self_review and sub not in SELF_REVIEW_STATES:
        ap.error('--self-review so vale com `fila in_review|done|handoff`')
    if a.changes and sub not in delivery_changes.STATES:
        ap.error('--changes so vale com `fila in_review|handoff`')
    if (a.repo or a.base or a.head) and not a.changes: ap.error('--repo, --base e --head so valem com --changes')
    if a.self_review == '-' and a.note == '-':
        ap.error('--note e --self-review nao podem ler os dois da entrada padrao: passe um deles no comando')
    if sub not in PROGRESS_STATES + ('tempo',):
        ap.error('use: fila ver | fila started|in_review|done|blocked|handoff|refinar [PID] [--pr-url URL] [--note TEXTO] '
                 '[--estimate-h H] [--remaining-h H] [--pr-checks passed|failed|running] [--self-review TEXTO] '
                 '[--changes ARQ [--repo DIR] [--base REF] [--head REF]] | fila tempo [PID] --remaining-h H [--estimate-h H] [--pr-checks passed|failed|running] | '
                 'fila worker PID --role dev|integrator --tokens N --steps N --duration-ms N --result feito|parcial|falhou [--key K] [--phases-from ARQ] | '
                 'fila worker-start PID [--task PID2 ...] --role dev|integrator|review|other --label TEXTO | '
                 'fila ajuste PID --text TEXTO [--pr-url URL] [--to author|previous]')
    ref = a.arg[1] if len(a.arg) > 1 else None
    if sub == 'started':
        wait = _pause_gate(ref)
        if wait:
            print(wait)
            return PAUSED_EXIT
        wait = move_gate(ref)
        if wait:
            print(wait)
            return MOVING_EXIT
        wait = pace_gate_started(ref)
        if wait:
            print(wait)
            return PACE_EXIT
    note = _text_arg(a.note) if a.note else None
    if sub == 'blocked' and not note and paused(): note = PAUSE_NOTE
    tid = entry = None
    if sub in ('done', 'handoff', 'in_review'):
        try: tid, entry = _queue_entry(ref)
        except PlanouError: tid, entry = None, None
    if sub == 'done':
        own = own_handoff(entry) if entry else None
        role = (own or {}).get('role')
        if role in INDEPENDENT_ROLES and not review_worker_after((tid, (entry or {}).get('pid'), ref), (entry or {}).get('received_at')):
            what = INDEPENDENT_ROLES[role]
            wrole = 'review' if role == 'code-review' else 'other'      # the QA worker stays `other`
            print(f'AVISO (planou): {(entry or {}).get("pid") or ref} esta na {what} desta mesma instancia e nenhum worker '
                  f'NOVO de {what} foi aberto depois que ela chegou na coluna (`fila worker-start <PID> --role {wrole}`). A {what} e de um '
                  'worker novo, nunca da sessao nem do worker que entregou', file=sys.stderr)
    changes_line = None                          # the O QUE MUDOU line, printed once the delivery went with the field
    try:
        if sub == 'tempo':
            res = update_time(ref, a.remaining_h, a.estimate_h, pr_checks=a.pr_checks)
        else:
            checks = _pr_checks(a.pr_checks) or (discover_pr_checks(a.pr_url) if a.pr_url else None)
            changes, changes_line = _changes_cli(a) if a.changes else (None, None)
            res = progress(sub, ref, a.pr_url, note, estimate_h=a.estimate_h, remaining_h=a.remaining_h,
                           ask_first=a.ask_first, resolution=a.resolution if sub == 'done' else None, pr_checks=checks,
                           self_review=_text_arg(a.self_review) if a.self_review else None,
                           no_code=bool(a.no_code), changes=changes, final=bool(a.final))
            if changes: changes_line = _changes_line(changes_sent())
            if sub == 'blocked' and paused():
                tid, entry = _queue_entry(res.get('pid') or ref)
                pause_hold(res.get('task_id') or tid, res.get('pid') or (entry or {}).get('pid'), (entry or {}).get('title'))
    except PlanouError as e:
        if e.code == 'refining':
            print(f'ESPERE: {e.message}. Nao comece nem pare nada por ela; ela volta pela fila (-- FILA) com a resposta.')
            return 0
        if e.code == 'changes_pending':
            print(f'ESPERE: {e.message}. Nao pare o que ja existe (branch, PR); o texto do ajuste esta em `fila ver`.')
            return 0
        if e.code == 'not_in_queue':
            print(f'PARE: a tarefa nao esta mais com o agente ({e.message}). Pare o worker e nao abra nem atualize PR por ela.')
            return 3
        if e.code == 'not_released':
            print(f'ESPERE: a tarefa ainda nao foi liberada ({e.message}). Nao comece; ela chega como -- FILA LIBERADA.')
            return 4
        if e.code == 'held_manual':
            print(f'ESPERE: {HELD_MANUAL_MSG} ({e.message}). Nao comece.')
            return 4
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False))
    if changes_line: print(changes_line)
    if res.get('state') == 'handoff':
        pid, col = res.get('pid') or ref or 'a tarefa', res.get('project_state') or 'o proximo estado'
        waits = waiting_for_role(entry, res)
        own = (mine(_state_of(entry, res.get('project_state'))) if waits else _handed_to_me(entry, res))
        if waits:
            # PLN0284: nobody with the column's role was free; the task waits in the column with nobody assigned
            print(f'ESPERANDO PAPEL: {pid} foi para {col}, coluna do papel {waits}, e ninguem com esse papel estava livre: '
                  f'a tarefa espera na coluna sem responsavel e vai para o primeiro agente com o papel {waits} que tiver vaga'
                  + (' (pode ser este mesmo, que tambem tem o papel: entao a parte da coluna vai para um worker NOVO)'
                     if own else '') + '. Nao esta mais com o agente. Diga ao usuario que passou adiante e espera alguem '
                  f'com o papel {waits}, nao que foi concluida.')
        else:
            who = res.get('assignee') or {}
            who = who.get('name') or ('o usuario' if who.get('kind') == 'person' else 'sem responsavel')
            if own:
                # PLN0281/PLN0284: this same agent owns the next column, or is the only one with its role
                print(f'PASSOU: {pid} foi para {col} ({who}), este mesmo agente (dono da coluna ou unico com o papel dela): '
                      'a parte da coluna volta pela fila (-- FILA) e vai para um worker NOVO, nunca o que entregou. Diga '
                      'ao usuario que passou adiante, nao que foi concluida.')
            else:
                print(f'PASSOU: {pid} foi para {col} ({who}); nao esta mais com o agente. Diga ao usuario que passou '
                      'adiante, nao que foi concluida.')
    if sub == 'started' and a.estimate_h is None and not (_queue_entry(ref)[1] or {}).get('estimate_h'):
        print('AVISO (planou): sem estimativa; mande --estimate-h H no started (ou `fila tempo <PID> --estimate-h H`)',
              file=sys.stderr)
    return 0


def _changes_cli(a):
    """(changes, the line to print once the delivery went: only the one of "minimum") of `fila in_review|handoff
    --changes ARQ`. The delivery matters more than the list: a list that cannot be built is an AVISO and the delivery
    goes without the field (the list Planou keeps stays). Under "minimum" git is not even run: nothing of it would go up."""
    level = _S['confidentiality']
    if level == 'minimum':
        return None, 'O QUE MUDOU: nao enviado (confidencialidade minimum: nem caminho, nem frase, nem diff)'
    try:
        changes, warns = delivery_changes.build(a.changes, a.repo, a.base, a.head)
    except delivery_changes.ChangesError as e:
        print(f'AVISO (planou): {e}; a entrega vai sem o O que mudou', file=sys.stderr)
        return None, None
    for w in warns: print(f'AVISO (planou): O que mudou: {w}', file=sys.stderr)
    return changes or None, None


def _changes_line(sent):
    """The O QUE MUDOU line of what the delivery carried (changes_sent()): None when the field did not go (the AVISO of
    the refusal is on stderr). The count is of the list as it went: the 256 KB cut may have left patches as their size."""
    if not sent: return None
    sized = sum(1 for c in sent if 'patch' not in c)
    how = ('so caminho, frase e tamanho (confidencialidade title)' if _S['confidentiality'] != 'detail'
           else f'{sized} so com o tamanho (diff grande ou sem linhas)' if sized else 'todos com o diff')
    return f'O QUE MUDOU: {len(sent)} arquivo(s) na entrega, {how}'


def _worker_start_cli(tasks, a):
    wait = pace_gate_worker(tasks, a.role)
    if wait:
        print(wait)
        return PACE_EXIT
    try:
        key, warning = worker_start(tasks, a.role, a.label)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    if warning: print(f'AVISO (planou): {warning}; siga o trabalho', file=sys.stderr)
    print(key)
    return 0


# ---------------------------------------------------------------- comments with @ (task_comment_mentioned, PLN0240)

def _comment_task(ref):
    """The id for /agent/tasks/{id}/comments: a pid (Planou finds a task by pid, id or source_key), a task uuid, or the
    agent's own sync code turned into its pid."""
    code, tid = _task_ref(ref)
    if not tid: raise PlanouError(0, 'task', f'tarefa {one_line(ref, 40) or "?"} desconhecida: use o PID (ex.: CAR0007)')
    return tid


MINIMUM_CONF = 'minimum_confidentiality'
MINIMUM_COMMENT_MSG = 'em Minimo o comentario nao sai por aqui: a resposta vai pela sessao, nao pelo Planou'


def _comment_error(e, pid):
    if e.status == 422 and e.code == MINIMUM_CONF:       # the server refuses before the local config says minimum
        return PlanouError(e.status, MINIMUM_CONF, MINIMUM_COMMENT_MSG)
    if e.code == 'not_your_task':
        return PlanouError(e.status, e.code, f'{pid} nao e tarefa deste agente, ninguem o chamou nos comentarios dela e '
                                             'nao ha pedido dele aberto sobre ela (ou passou o prazo depois da resposta)')
    if e.status == 404 and e.code in ('not_found', 'http_404'):
        return PlanouError(e.status, e.code, f'{pid}: tarefa nao encontrada ({e.message})')
    return e


def task_comments(ref):
    """`comentario PID --ver`: the task's comments, oldest first (GET /agent/tasks/{id}/comments). Raises PlanouError
    (403 not_your_task: not the agent's task and nobody called it there)."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid = _comment_task(ref)
    try:
        _, res = _call('GET', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/comments')
    except PlanouError as e:
        raise _comment_error(e, tid) from None
    return res or {}


def post_comment(ref, text, reply_to=None):
    """`comentario PID --text T [--reply-to ID]`: the agent's answer in the task's comments, as its author (POST
    /agent/tasks/{id}/comments {"text", "reply_to"?}). A comment is seen by people in Planou: the session writes it under
    the usual rules (no client data where it does not belong, no attribution). Returns the comment (201). Raises
    PlanouError: text empty or over COMMENT_TEXT_MAX, reply_to not a comment id (checked here first); 403 not_your_task;
    422 reply_to of another task."""
    text = str(text or '').strip()
    if not text: raise PlanouError(0, 'text', 'diga a resposta (--text, ou --text - para ler do stdin)')
    if len(text) > COMMENT_TEXT_MAX: raise PlanouError(0, 'text', f'comentario acima de {COMMENT_TEXT_MAX} caracteres: resuma')
    if reply_to and not _UUID.match(str(reply_to).strip()):
        raise PlanouError(0, 'reply_to', '--reply-to: o id do comentario (o comment_id da linha -- COMENTARIO)')
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    if _S['confidentiality'] == 'minimum': raise PlanouError(0, MINIMUM_CONF, MINIMUM_COMMENT_MSG)
    tid = _comment_task(ref)
    body = {'text': text, **({'reply_to': str(reply_to).strip()} if reply_to else {})}
    try:
        _, res = _call('POST', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/comments', body)
    except PlanouError as e:
        raise _comment_error(e, tid) from None
    return res or {}


def _stamp(raw):
    """YYYY-MM-DD HH:MM (local) of a timestamp of Planou, or '?'."""
    raw = re.sub(r'(\.\d{6})\d+', r'\1', str(raw or '').replace('Z', '+00:00'))
    try:
        return datetime.fromisoformat(raw).astimezone().strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return '?'


def _comentario(a, ap):
    """comentario PID --text TEXT|- [--reply-to ID] | comentario PID --ver."""
    if len(a.arg) != 1 or (not a.ver and a.text is None):
        ap.error('use: comentario PID --text - [--reply-to COMMENT_ID] | comentario PID --ver')
    try:
        if a.ver:
            res = task_comments(a.arg[0])
            rows = res.get('comments') or []
            print(f'{one_line(res.get("pid"), 20) or a.arg[0]}: {len(rows)} comentario(s)')
            for c in rows:
                who = _author(c.get('author')) + (' (agente)' if (c.get('author') or {}).get('kind') == 'agent' else '')
                print(f'- {c.get("id")} {who} ({_stamp(c.get("created_at"))}'
                      + (', editado' if c.get('edited_at') else '')
                      + (f', resposta a {c["reply_to"]}' if c.get('reply_to') else '') + f'): {message_text(c.get("text"))}')
            return 0
        res = post_comment(a.arg[0], _text_arg(a.text), a.reply_to)
    except PlanouError as e:
        if e.code == MINIMUM_CONF:
            print(f'ESPERE: {e.message}. Nada foi enviado; responda a pessoa na conversa desta sessao.')
            return 0
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    print(f'comentario enviado em {one_line(res.get("pid"), 20) or a.arg[0]} ({res.get("id")})'
          + (f', resposta a {res["reply_to"]}' if res.get('reply_to') else ''))
    return 0


# ---------------------------------------------------------------- the project's references (Planou PLN1023, PLN1036)
# Products worth keeping an eye on, kept by Planou per project: the weekly competitor review reads the list and seeds it.
# The person removes on the screen and a removed item never comes back through the agent (200 removed_by_person).

REF_NAME_MAX, REF_WHY_MAX, REF_URL_MAX = 120, 280, 2048      # the server's ReferenceLimits (NameMax, WhyMax, UrlMax)
_SPACES = re.compile(r'\s+')


def _ref_project(project):
    """The project of `referencia`: --project, else the instance's, else Planou's default for this employee."""
    p = str(project or '').strip() or _S['project'] or (allocation() or {}).get('default')
    if not p: raise PlanouError(0, 'project', 'diga o projeto (--project SIGLA): a instancia nao tem projeto padrao')
    return p


def _ref_error(e, project):
    """A refusal of the references routes, in words."""
    if e.code == 'project_not_allocated':
        return PlanouError(e.status, e.code, f'o agente nao esta alocado no projeto {project}: aloque o funcionario no Planou')
    if e.status == 404 and e.code in ('not_found', 'http_404'):
        return PlanouError(e.status, e.code, f'projeto {project} nao encontrado (ou Planou sem Referencias): {e.message}')
    if e.code == 'forbidden_scope':
        return PlanouError(e.status, e.code, f'a chave deste agente nao tem o escopo tasks:own ({e.message})')
    if e.status == 422:
        return PlanouError(e.status, e.code, f'o Planou recusou a referencia: {e.message}')
    return e


def project_references(project=None):
    """`referencia ver [--project P]`: the project's live references, in the order they came in (GET
    /agent/projects/{key}/references). Raises PlanouError."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    p = _ref_project(project)
    try:
        _, res = _call('GET', f'/agent/projects/{urllib.parse.quote(p, safe="")}/references')
    except PlanouError as e:
        raise _ref_error(e, p) from None
    return res or {}


def add_reference(name, url=None, why=None, project=None):
    """`referencia nova --name N [--url U] [--why W] [--project P]` (POST /agent/projects/{key}/references). Returns the
    answer with `why_kept` when the why stayed here: the why is the agent's free text, so under "minimum" it never goes
    up (the name and the link are the reference itself, a public product). The server answers created (201), unchanged
    (the same name, any case, or the same link is already there: `name` is the one on the list) or removed_by_person (the
    person removed it: it does not come back through the agent). Raises PlanouError (checked here first: name, url, why;
    a field that looks like a credential, such as a link with ?token=, is refused without echoing it, PLN1040)."""
    name = _SPACES.sub(' ', str(name or '')).strip()
    url = str(url or '').strip() or None
    why = _SPACES.sub(' ', str(why or '')).strip() or None
    if not name: raise PlanouError(0, 'name', 'diga o nome da referencia (--name)')
    if len(name) > REF_NAME_MAX: raise PlanouError(0, 'name', f'nome acima de {REF_NAME_MAX} caracteres: resuma')
    if url:
        if len(url) > REF_URL_MAX: raise PlanouError(0, 'url', f'--url acima de {REF_URL_MAX} caracteres: use o link curto do produto')
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ('http', 'https') or not u.netloc:
            raise PlanouError(0, 'url', '--url: um link que comece com http:// ou https://')
    if why and len(why) > REF_WHY_MAX: raise PlanouError(0, 'why', f'--why acima de {REF_WHY_MAX} caracteres: uma linha curta')
    for flag, value in (('--name', name), ('--url', url), ('--why', why)):
        if looks_secret(value):         # the value is never printed: it may be the credential itself
            raise PlanouError(0, 'secret', f'{flag} parece ter um segredo (token, chave ou senha, inclusive no link): '
                                           'reescreva sem ele (a referencia e o produto publico, nunca um link com acesso)')
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    p = _ref_project(project)
    kept = bool(why) and _S['confidentiality'] == 'minimum'
    body = {'name': name, **({'url': url} if url else {}), **({'why': why} if why and not kept else {})}
    try:
        status, res = _call('POST', f'/agent/projects/{urllib.parse.quote(p, safe="")}/references', body)
    except PlanouError as e:
        raise _ref_error(e, p) from None
    return {**(res or {}), 'project': p, 'status': status, 'why_kept': kept}


def _referencia(a, ap):
    """referencia ver [--project P] | referencia nova --name N [--url U] [--why W|-] [--project P]."""
    sub = (a.arg or [''])[0]
    if sub not in ('ver', 'nova') or len(a.arg) != 1 or (sub == 'nova' and not a.name):
        ap.error("use: referencia ver [--project SIGLA] | referencia nova --name '<produto>' [--url URL] [--why '<uma linha>'|-] "
                 "[--project SIGLA]")
    try:
        if sub == 'ver':
            res = project_references(a.project)
            rows = res.get('references') or []
            print(f'{one_line(res.get("project"), 20) or a.project}: {len(rows)} referencia(s) de {res.get("max") or 50}')
            for r in rows:
                by = r.get('added_by') or {}
                who = ('este agente' if by.get('is_me') else
                       f'{one_line(by.get("name"), 60) or "?"}{" (agente)" if by.get("kind") == "agent" else ""}') if by else '?'
                print(f'- {one_line(r.get("name"), REF_NAME_MAX)} | {one_line(r.get("url"), REF_URL_MAX) or "sem link"} | '
                      f'{one_line(r.get("why"), REF_WHY_MAX) or "-"} (por {who}, {_stamp(r.get("created_at"))})')
            return 0
        res = add_reference(a.name, a.url, _text_arg(a.why) if a.why else None, a.project)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    p, n = res['project'], one_line(res.get('name'), REF_NAME_MAX) or one_line(a.name, REF_NAME_MAX)
    if res.get('result') == 'removed_by_person':
        print(f'{p}: "{n}" foi removida pela pessoa: nao volta pelo agente (so a pessoa a adiciona de novo pela tela). '
              'Nada foi criado; nao insista')
        return 0
    if res.get('result') == 'unchanged':
        print(f'{p}: ja esta na lista como "{n}" (mesmo nome ou mesmo link): nada foi criado')
        return 0
    print(f'{p}: referencia "{n}" adicionada ({res.get("id")})'
          + ('; o por que ficou aqui (confidencialidade Minimo: so nome e link sobem)' if res.get('why_kept') else ''))
    return 0


# ---------------------------------------------------------------- the project's goal (Planou PLN1209, plugin PLN1223)
# A short text the person writes in the project's "..." menu: what the project is for. The cycle that picks what to
# improve reads it first and puts what serves it ahead. Read only: the person writes it on the screen.

GOAL_MAX = 1000                                              # the server's limit, also sent back as "max"


def project_goal(project=None):
    """`objetivo [--project P]`: {"project", "project_id", "max", "goal"} from GET /agent/projects/{key}/goal, with
    `goal` None when empty (blank text counts as empty). Raises PlanouError (off, network, refusal, older Planou)."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    p = _ref_project(project)
    try:
        _, res = _call('GET', f'/agent/projects/{urllib.parse.quote(p, safe="")}/goal')
    except PlanouError as e:
        if e.code == 'project_not_allocated':
            raise PlanouError(e.status, e.code, f'o agente nao esta alocado no projeto {p}') from None
        if e.status == 404:
            raise PlanouError(e.status, e.code, f'projeto {p} nao encontrado (ou Planou anterior ao Objetivo do projeto)') from None
        if e.code == 'forbidden_scope':
            raise PlanouError(e.status, e.code, f'a chave deste agente nao tem o escopo tasks:own ({e.message})') from None
        raise
    except ValueError:                  # 200 with a body that is not JSON: a proxy or tunnel page, or a cut body
        raise PlanouError(0, 'invalid_json', f'o Planou respondeu algo que nao e JSON ao ler o objetivo de {p} '
                                             '(proxy, tunel ou resposta cortada)') from None
    res = res if isinstance(res, dict) else {}
    goal = str(res.get('goal') or '').strip() or None
    return {**res, 'project': res.get('project') or p, 'goal': goal}


def _objetivo(a, ap):
    """objetivo [--project P]: prints the goal, or one line saying there is none. Never fails the cycle: Planou off,
    network, refusal or an older Planou print a warning on stderr and "siga sem ele" on stdout, exit 0."""
    if a.arg: ap.error('use: objetivo [--project SIGLA]')
    try:
        res = project_goal(a.project)
    except (PlanouError, ValueError) as e:
        print(f'AVISO (planou): {getattr(e, "message", None) or one_line(e, 200)}', file=sys.stderr)
        print('objetivo do projeto nao lido: siga sem ele (escolha como antes)')
        return 0
    p = one_line(res.get('project'), 20) or a.project
    if not res['goal']:
        print(f'{p}: sem objetivo do projeto (a pessoa escreve no menu "..." do projeto): escolha como antes')
        return 0
    print(f'{p}: objetivo do projeto: {message_text(res["goal"][:GOAL_MAX])}')
    return 0


# ---------------------------------------------------------------- the person's promises (Planou PLN1218, plugin PLN1235)
# Something the person (the agent's owner, never a third party) promised in a conversation the agent read ("te mando a
# proposta revisada amanhã"): a kind "promise" ask in Precisa de você, with OK (the person's task), Fazer por mim (a
# task for this agent, through its queue) and Ignorar. The answer comes back as promise_answered (promise_line).

PROMISE_EVENT = 'promise_answered'
PROMISE_QUOTE_MAX, PROMISE_CHANNEL_MAX, PROMISE_WITH_MAX, PROMISE_TITLE_MAX = 1000, 60, 120, 200   # the server's limits
PROMISES_FILE = 'promises.json'             # {key: {code, state, at, ...}}: what went up, so the same one never goes twice
PROMISES_KEEP = timedelta(days=90)
POLICY_DENIED = 'policy_denied'
MINIMUM_PROMISE_MSG = 'em Minimo a promessa nao sobe para o Planou (a frase da conversa fica na maquina)'


def promise_key(source_key=None, quote=None, with_=None, channel=None):
    """The promise's local key, also the ref of its idempotency key: a hash of the stable id of the message (the same
    message read again is the same promise), else of the sentence, with whom and where (case and spaces ignored). A
    hash, never the id itself: a long id cut at the key's 128 characters could collide with another."""
    sk = str(source_key or '').strip()
    if sk: return 'sk-' + hashlib.sha256(sk.encode()).hexdigest()[:32]
    return 'q-' + _input_hash(quote, with_, channel)


def _said_at(v):
    """ISO 8601 of when it was said (a time without offset is local), None when absent; ValueError when not a date."""
    if not str(v or '').strip(): return None
    dt = datetime.fromisoformat(re.sub(r'(\.\d{6})\d+', r'\1', str(v).strip().replace('Z', '+00:00')))
    if dt.tzinfo is None: dt = dt.astimezone()
    return dt.isoformat(timespec='seconds')


def _promise_due(v):
    """YYYY-MM-DD of a real date, None when absent; ValueError otherwise."""
    if not str(v or '').strip(): return None
    return datetime.strptime(str(v).strip(), '%Y-%m-%d').date().isoformat()


def _promises_pruned(store, now):
    cut = now - PROMISES_KEEP
    return {k: v for k, v in store.items() if _parse_ts(v.get('at'), now) >= cut}


def send_promise(quote, title, channel=None, with_=None, said_at=None, due=None, project=None, source_key=None, now=None):
    """`promessa`: opens the person's promise in Planou (POST /asks, kind promise; Planou PLN1218). Returns (outcome, info):
    'sent' (info: Planou's answer, with `repeated` when Planou already had it), 'repeated' (already sent from here: info
    is the local entry, nothing called), 'minimum' (confidentiality "minimum" in effect: nothing sent), 'denied' (Planou
    refused it with policy_denied now: kept as final, never sent again) or 'refused' (refused before: nothing called).

    Checked here before anything goes: the sentence (as said, never cut: over 1000 UTF-16 units or looking like a secret
    is refused), the suggested title (required, cut at 200), --due (a real date), --said-at (ISO 8601). `channel` and
    `with_` are cut at 60 and 120 as Planou does. The project defaults to the instance's (Planou's default without one).
    No subject: two open promises never replace each other. Raises PlanouError for what the session can fix (empty, too
    long, bad date, unknown or archived project, Planou older than promises, network)."""
    now = now or datetime.now(timezone.utc)
    quote = str(quote or '').strip()
    if not quote: raise PlanouError(0, 'quote', 'diga a frase da promessa, como foi dita (--quote, ou --quote - para ler do stdin)')
    if _utf16(quote) > PROMISE_QUOTE_MAX:
        raise PlanouError(0, 'quote', f'a frase passa de {PROMISE_QUOTE_MAX} caracteres: mande so o trecho da promessa '
                                      '(o Planou recusa, nunca corta)')
    if looks_secret(quote): raise PlanouError(0, 'quote', 'a frase parece ter um segredo (token, senha, chave): nao sobe')
    title = one_line(title, 10000)
    if not title: raise PlanouError(0, 'title', 'diga a tarefa sugerida, no infinitivo (--title)')
    try:
        due = _promise_due(due)
    except ValueError:
        raise PlanouError(0, 'due', f'--due {one_line(due, 40)}: use AAAA-MM-DD (data real, so a que a frase disser)') from None
    try:
        said = _said_at(said_at)
    except ValueError:
        raise PlanouError(0, 'said_at', f'--said-at {one_line(said_at, 40)}: use AAAA-MM-DDTHH:MM (ISO 8601)') from None
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    channel, with_ = one_line(channel, 10000), one_line(with_, 10000)
    project = one_line(project, 40) or _S.get('project') or None
    key = promise_key(source_key, quote, with_, channel)
    with _locked(PROMISES_FILE):
        store = _promises_pruned(_load(PROMISES_FILE, {}), now)
        prev = store.get(key)
        if prev and prev.get('state') == 'refused': return 'refused', prev
        if prev and prev.get('code'): return 'repeated', prev
        if _S['confidentiality'] == 'minimum': return 'minimum', None
        promise = {'quote': quote, 'channel': _clip(channel, PROMISE_CHANNEL_MAX) if channel else None,
                   'with': _clip(with_, PROMISE_WITH_MAX) if with_ else None, 'said_at': said,
                   'suggested_title': _clip(title, PROMISE_TITLE_MAX), 'suggested_due': due, 'project': project}
        try:
            res = _ask('promise', {'promise': {k: v for k, v in promise.items() if v is not None}}, key)
        except PlanouError as e:
            if e.code == POLICY_DENIED:
                store[key] = {'state': 'refused', 'at': now.isoformat(), 'reason': one_line(e.message, 300)}
                _save(PROMISES_FILE, store)
                return 'denied', store[key]
            if e.status == 422 and any(f.startswith('promise.project') for f in e.fields):
                raise PlanouError(e.status, e.code, f'projeto {project}: {e.message} (use --project com a sigla de um '
                                                    'projeto aberto, ou sem --project para o padrao)') from None
            if e.status == 400 or (e.status == 422 and 'kind' in e.fields):
                raise PlanouError(e.status, e.code, f'o Planou nao aceitou a promessa ({e.message}): Planou anterior as '
                                                    'promessas (0.198)? Nada foi enviado; mostre a promessa ao usuario na sessao') from None
            raise
        store[key] = {'state': 'open', 'code': res.get('code'), 'at': now.isoformat(), 'title': promise['suggested_title'],
                      'due': due, 'project': project}
        _save(PROMISES_FILE, store)
    return 'sent', res


def _promise_answered(p):
    """Heavy tick: the answer of a promise this agent sent, kept in promises.json (the line goes from promise_line)."""
    code = p.get('code')
    if not code: return
    with _locked(PROMISES_FILE):
        store = _load(PROMISES_FILE, {})
        hit = [v for v in store.values() if v.get('code') == code]
        for v in hit:
            v.update(state='answered', value=p.get('value'), task_pid=p.get('task_pid'), reason=p.get('reason'))
        if hit: _save(PROMISES_FILE, store)


def promise_line(p, who):
    """The `-- PROMESSA` line of a promise_answered: what the person chose, in words, and what it means for the agent."""
    code, pid = one_line(p.get('code'), 20) or '?', one_line(p.get('task_pid'), 20)
    head = f'-- PROMESSA {code}' + (f' {pid}' if pid else '')
    title = one_line(p.get('task_title') or p.get('title'))
    due = _date(p.get('due_date'))
    what = (f' "{title}"' if title else '') + (f' (data {due})' if due else ' (sem data)')
    v = p.get('value')
    if v == 'ignored':
        return f'{head}: ignorada {who} -> o usuario disse que nao era promessa: nada a fazer, nao mandar de novo'
    if v not in ('task', 'delegate'):
        return f'{head}: resposta {one_line(v, 20) or "?"} {who}'
    if p.get('reason') or not pid:
        how = 'OK (tarefa do usuario)' if v == 'task' else 'Fazer por mim'
        return (f'{head}: {how}, mas a tarefa nao foi criada ({one_line(p.get("reason"), 120) or "sem motivo"}) {who} '
                f'-> dizer ao usuario em uma linha; a promessa fica so na conversa')
    if v == 'delegate':
        return (f'{head}: passada para o agente{what} {who} -> so informa: a tarefa chega pela fila de sempre (atribuida ou '
                f'-- FILA); nao comecar por esta linha')
    return f'{head}: virou tarefa do usuario{what} {who} -> nada a fazer: a tarefa e dele'


def _promessa(a, ap):
    """promessa --quote T|- --title T [--channel C] [--with W] [--said-at ISO] [--due AAAA-MM-DD] [--project P]
    [--source-key K]. Exit 0 sent, repeated or held back (Minimo, refused by Planou: ESPERE); 1 when it did not go and
    the session can fix it."""
    if a.arg or a.task or not a.quote or not a.title:
        ap.error("use: promessa --quote '<a frase como foi dita>'|- --title '<tarefa sugerida, no infinitivo>' "
                 "[--channel chat|email|'<reuniao>'] [--with '<com quem>'] [--said-at AAAA-MM-DDTHH:MM] [--due AAAA-MM-DD] "
                 "[--project SIGLA] [--source-key '<id estavel da mensagem>'] (sem --task: a tarefa nasce da resposta)")
    try:
        outcome, info = send_promise(_text_arg(a.quote), a.title, a.channel, a.with_, a.said_at, a.due, a.project,
                                     a.source_key)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    if outcome == 'minimum':
        print(f'ESPERE: {MINIMUM_PROMISE_MSG}. Nada foi enviado; mostre a promessa ao usuario na conversa desta sessao.')
    elif outcome in ('denied', 'refused'):
        print('ESPERE: o Planou recusa promessas deste funcionario (confidencialidade minima na ficha): a frase nao sobe. '
              + ('Nada foi enviado e esta promessa nao vai de novo' if outcome == 'denied'
                 else 'Esta promessa ja foi recusada antes e nao vai de novo; nada foi enviado')
              + '; mostre-a ao usuario na conversa desta sessao.')
    elif outcome == 'repeated' or info.get('repeated'):
        code = info.get('code') or '?'
        print(f'promessa ja enviada ({code}): nada duplicado; a resposta chega como -- PROMESSA {code}')
    else:
        code = info.get('code') or '?'
        for w in info.get('warnings') or []: print(f'AVISO (planou): {one_line(w, 300)}', file=sys.stderr)
        print(f'promessa {code} aberta no Planou (Precisa de voce, grupo Promessas): OK vira tarefa do usuario, Fazer por '
              f'mim vira tarefa sua pela fila, Ignorar descarta; a resposta chega como -- PROMESSA {code}')
    return 0


# ---------------------------------------------------------------- the task an ask grants (Acesso pelo pedido, PLN0334)
# An ask the agent opened about a person's task (pergunta --task PID) lets it comment, change the column and read the
# attachments of that task while the ask is open and up to 24 h after the answer (Planou:AskTaskAccessHours).

STATE_SAID = {
    'not_your_task': '{tid} nao e tarefa deste agente e nao ha pedido dele aberto sobre ela (o acesso do pedido vale '
                     'enquanto ele esta aberto e ate 24 h depois da resposta)',
    'in_queue': '{tid} esta na fila deste agente: mude pelo progresso (fila started|in_review|handoff|done {tid})',
    'close_not_here': 'concluir ou reabrir {tid} nao e por aqui: tarefa da fila com fila done, tarefa da fonte pelo '
                      'sync; tarefa de pessoa quem conclui e ela',
    'backlog_is_the_person': 'so a pessoa poe {tid} no backlog ou tira de la',
    'state_has_owner': 'a coluna "{col}" tem dono: mover {tid} para ela passaria a tarefa adiante; com o acesso do '
                       'pedido, so colunas sem dono',
}


# ---------------------------------------------------------------- the agent's own work as tasks (PLN0396)
# Work the agent does in the session that came from no queue and no source (a MR, an investigation, a merge, a cleanup):
# `tarefa nova` opens it in Planou through the same sync (source_key `<agent>:act:<date>:<slug>`, a partial batch: the
# rest is never touched) and `tarefa concluir` closes it with the evidence. The item lives in cache/planou/actions.json.

ACT_PREFIX = 'act:'
ACT_READY = 'trabalho do agente na sessão, sem fila nem fonte'
ACT_RESOLUTION = {'done': 'Feito', 'feito': 'Feito', 'no_action': 'Sem ação', 'sem_acao': 'Sem ação', 'sem-acao': 'Sem ação',
                  'discarded': 'Descartada', 'descartada': 'Descartada'}
# `tarefa nova --fila` on a task that already exists and is not the agent's: the sync sends no assignee there
NOT_TAKEN_WHY = 'em tarefa que ja existe o responsavel so muda em projeto autonomo; em projeto manual, nunca'
ACT_SAID = {'Feito': 'concluida', 'Sem ação': 'fechada sem acao', 'Descartada': 'descartada', 'Fazendo': 'em andamento'}


ACT_SLUG_MAX = 48


def _act_key(text):
    """The slug of a key from free text: ascii, lowercase, dashes; one cut at ACT_SLUG_MAX keeps a short hash of the
    whole text (two long titles that start the same are two tasks). Under "minimum" only a short hash of the text: the
    key goes up as source_key, source_id, title and description, and the text may name a client."""
    norm = ' '.join(str(text or '').lower().split())
    if not norm: return ''
    if _S['confidentiality'] == 'minimum':
        return hashlib.sha256(norm.encode()).hexdigest()[:8]
    import unicodedata
    t = unicodedata.normalize('NFKD', norm).encode('ascii', 'ignore').decode()
    t = re.sub(r'[^a-z0-9]+', '-', t).strip('-')
    if not t: return hashlib.sha256(norm.encode()).hexdigest()[:8]
    if len(t) > ACT_SLUG_MAX:
        t = t[:ACT_SLUG_MAX - 9].strip('-') + '-' + hashlib.sha256(norm.encode()).hexdigest()[:8]
    return t


def _act_slug(title, slug=None):
    """The slug of the key: --slug, else the title (the same title the same day is the same task)."""
    return _act_key(slug) if slug else _act_key(title)


def _act_item(title, evidence, note, status, now, prev=None, done_at=None):
    """`done_at`: the real close instant (--completed-at, an aware datetime); it goes as completed_at with backfill and
    stays on later calls (a close without --completed-at keeps it)."""
    it = dict(prev or {})
    iso = now.isoformat()
    if title: it.update(titulo=title, curto=title)
    it.update(status=status, origem='agente', prio=2, ready_reason=ACT_READY, ready_reason_min=ACT_READY)
    it.setdefault('entrou', min(iso, done_at.isoformat(), key=_date_time) if done_at else iso)
    it['planou_origin'] = {'type': 'other', 'label': f'Sessão do agente · {when_label(it["entrou"])}', 'url': None,
                           'author': _S['agent'], 'at': it['entrou']}
    if evidence:
        it['evidencia'] = evidence
        if evidence.startswith(('http://', 'https://')): it['link'] = evidence
    if note: it['nota'] = note
    if _S['confidentiality'] == 'minimum':
        it.pop('link', None)        # al-436: the evidence URL may carry the client's name; it stays local (evidencia)
    if it.get('link'): it['planou_origin']['url'] = it['link']
    if status in ('Feito', 'Sem ação', 'Descartada'):
        if done_at: it.update(concluida=done_at.isoformat(), backfill=True)
        elif not (it.get('backfill') and it.get('concluida')): it['concluida'] = iso
    else:
        it.pop('concluida', None); it.pop('backfill', None)
    lines = ['De onde veio: trabalho do agente na sessão (sem fila nem fonte).', f'O que foi feito: {it["titulo"]}']
    if it.get('nota'): lines.append(f'Nota: {it["nota"]}')
    if it.get('evidencia'): lines.append(f'Evidência: {it["evidencia"]}')
    it['planou_description'] = '\n'.join(lines)
    return it


ACT_BACKFILL_DAYS = 30        # Planou records past work up to this far back (backfill)


def _act_done_at(value, now):
    """--completed-at: a day (YYYY-MM-DD, local; today = now, an earlier day = that day at 12:00 local) or an ISO 8601
    instant (without offset = local time). Never in the future, at most ACT_BACKFILL_DAYS back. None when not given."""
    v = str(value or '').strip()
    if not v: return None
    local_now = now.astimezone()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', v):
        try:
            day = date.fromisoformat(v)
        except ValueError:
            raise PlanouError(0, 'completed_at', f'--completed-at {v}: data invalida (use AAAA-MM-DD ou um instante ISO 8601)')
        if day > local_now.date():
            raise PlanouError(0, 'completed_at', f'--completed-at {v} esta no futuro: diga o dia em que o trabalho terminou')
        at = now if day == local_now.date() else datetime(day.year, day.month, day.day, 12, tzinfo=local_now.tzinfo)
    else:
        try:
            at = datetime.fromisoformat(v.replace('Z', '+00:00'))
        except ValueError:
            raise PlanouError(0, 'completed_at', f'--completed-at {v}: data invalida (use AAAA-MM-DD ou um instante ISO 8601)')
        if not at.tzinfo: at = at.replace(tzinfo=local_now.tzinfo)
        if at > now + timedelta(minutes=5):
            raise PlanouError(0, 'completed_at', f'--completed-at {v} esta no futuro: diga quando o trabalho terminou')
    if at < now - timedelta(days=ACT_BACKFILL_DAYS):
        raise PlanouError(0, 'completed_at', f'--completed-at {v}: mais de {ACT_BACKFILL_DAYS} dias atras, o Planou nao '
                                             'registra trabalho tao antigo')
    return at


def _act_code(ref, now=None):
    """The code (act:...) of the agent's own task from its PID, the code (with or without the agent prefix) or its slug
    (as given to --slug, or the title): today's first, else the one still open from an earlier day. None when it is not
    one; PlanouError when the slug names open tasks of more than one day (say the PID)."""
    r = str(ref or '').strip()
    if r.startswith(_S['agent'] + ':'): r = r[len(_S['agent']) + 1:]
    acts = _load('actions.json', {})
    if r in acts: return r
    known = _load('state.json', {}).get('tasks') or {}
    code = next((c for c, v in known.items() if str((v or {}).get('pid') or '').upper() == r.upper()), None)
    if code and code.startswith(ACT_PREFIX): return code
    slugs = {s for s in (r, _act_key(r)) if s}
    today = f'{ACT_PREFIX}{(now or datetime.now(timezone.utc)).astimezone().date().isoformat()}:'
    hit = next((today + s for s in slugs if today + s in acts), None)
    if hit: return hit
    closed = ('Feito', 'Sem ação', 'Descartada')
    older = sorted((c for c, it in acts.items() if c.startswith(ACT_PREFIX) and c.split(':', 2)[-1] in slugs
                    and (it or {}).get('status') not in closed and (known.get(c) or {}).get('state') != 'closed'), reverse=True)
    if len(older) > 1:
        pids = ', '.join(str((known.get(c) or {}).get('pid') or c) for c in older)
        raise PlanouError(0, 'ambiguous', f'{one_line(ref, 60)} esta aberta em mais de um dia ({pids}): diga o PID')
    return older[0] if older else None


def _act_send(code, it, now, take=False):
    """One-task sync of an agent's own task. Returns {"result", "pid", "notes", "lines"}; raises PlanouError when
    Planou is off or the call failed. A sync_conflict lost twice raises the 409 itself (_sync_conflict): not a failure,
    the item is kept in actions.json and the same command sends it again (the tick's full sync never carries these)."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    lines = sync({code: it}, now, only=True, take=(code,) if take else ())
    failed = [l for l in lines if l.startswith('FONTE QUEBRADA (planou)') or (l.startswith('AVISO (planou)') and ' recusada: ' not in l)]
    r = _S.get('results', {}).get(f'{_S["agent"]}:{code}')
    if not r and _S.get('sync_conflict'):
        raise PlanouError(409, SYNC_CONFLICT, f'{code}: gravada aqui, ainda nao subiu: conflito de versao no Planou duas '
                                              f'vezes ({_S["sync_conflict"]}). Nao e falha; a tarefa do agente so sobe por '
                                              'este comando: repita o mesmo comando (nao duplica)')
    if not r:
        raise PlanouError(0, 'sync', '; '.join(failed or lines) or 'o Planou nao respondeu sobre a tarefa')
    notes = list(r.get('warnings') or []) + ([r['reason']] if r.get('reason') else [])
    return {'result': r.get('result'), 'pid': r.get('pid') or ((_load('state.json', {}).get('tasks') or {}).get(code) or {}).get('pid'),
            'notes': notes, 'lines': lines}


def _queue_left(pid, reason, now=None):
    """Tombstones the local queue entry of `pid` (queue.json), when there is one: the task left the agent's queue here."""
    if not pid: return
    same = lambda v: not v.get('left') and str(v.get('pid') or '').upper() == str(pid).upper()
    if not any(same(v) for v in _queue()['tasks'].values()): return
    hw = _high_water()          # closing its own task sends this agent no event
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    with _locked('queue.json'):
        q = _queue()
        for tid, v in q['tasks'].items():
            if same(v):
                q['tasks'][tid] = _left_entry(v, reason, stamp, seq=hw)
                _save('queue.json', q)
                return


def _act_queue(code, res, now):
    """`tarefa nova --fila` after the sync: the row says whether the task is the agent's (it then has a queue entry in
    Planou); if so, `started` goes right away. Returns {"state": started | waiting (the "Ao mesmo tempo" limit is full:
    409 not_released) | paused (cost cap, or a move to another computer in course: the ESPERE line in "why") | not_taken (Planou did not give it to the agent) | not_delivered (409
    not_in_queue: the agent's, but Planou has not delivered it) | error, "why"}. Only an accepted `started` marks the
    task as the current one (progress): in every other outcome the cost marker stays as it was."""
    r = _S.get('results', {}).get(f'{_S["agent"]}:{code}') or {}
    if 'assignee' in (r.get('ignored_fields') or []) or not (r.get('assignee') or {}).get('self'):
        why = next((n for n in res['notes'] if 'assignee' in str(n)), None)
        return {'state': 'not_taken', 'why': why}
    wait = _pause_gate(res['pid']) or move_gate(res['pid'])
    if wait: return {'state': 'paused', 'why': wait}
    try:
        progress('started', res['pid'], now=now)
    except PlanouError as e:
        if e.status == 409 and e.code == 'not_released':
            # no slot yet: the task waits in the queue; the cost marker comes with the `fila started` of the release
            return {'state': 'waiting', 'why': e.message}
        if e.status == 409 and e.code == 'not_in_queue': return {'state': 'not_delivered', 'why': e.message}
        return {'state': 'error', 'why': e.message}
    return {'state': 'started', 'why': None}


def _act_fila_mark(code, on):
    """The "fila" mark of an item of actions.json: the task was opened with `tarefa nova --fila` and is the agent's."""
    with _locked('actions.json'):
        acts = _load('actions.json', {})
        if code in acts and bool(acts[code].get('fila')) != on:
            if on: acts[code]['fila'] = True
            else: acts[code].pop('fila', None)
            _save('actions.json', acts)


def act_queued(pid):
    """The code of the agent's own open task `pid` when it was opened with `tarefa nova --fila` (the "fila" mark in
    actions.json), else None. A task opened without the option never has the mark, whatever happens to it later."""
    p = str(pid or '').upper()
    if not p: return None
    known = _load('state.json', {}).get('tasks') or {}
    code = next((c for c, v in known.items() if c.startswith(ACT_PREFIX) and str((v or {}).get('pid') or '').upper() == p
                 and v.get('state') != 'closed'), None)
    return code if code and (_load('actions.json', {}).get(code) or {}).get('fila') else None


def _act_queue_done(pid, resolution=None, now=None):
    """`fila done` concluded a task opened with `tarefa nova --fila`: Planou sends no task_completed to the agent that
    closed it, so the local item closes here (state.json, then actions.json), else it would stay "Fazendo" forever."""
    code = act_queued(pid)
    if not code: return
    now = now or datetime.now(timezone.utc)
    with _locked('state.json'):
        st = _load('state.json', {})
        with _locked('actions.json'):
            acts = _load('actions.json', {})
            if code in acts:
                acts[code] = _act_item(None, None, None, ACT_RESOLUTION.get(resolution or 'done', 'Feito'), now, acts[code])
                _save('actions.json', acts)
        if code in (st.get('tasks') or {}):
            st['tasks'][code]['state'] = 'closed'
            _save('state.json', st)


def act_new(title, project=None, evidence=None, note=None, done=False, slug=None, area=None, epic=None, now=None,
            completed_at=None, queue=False):
    """`tarefa nova`: opens (or, with `done`, records already closed) a task for the agent's own work. Same title (or
    --slug) the same day = the same task (idempotent). Open: marks it as the current task (the cost of the session goes
    to it until `tarefa concluir`). `completed_at` (--completed-at): work done on an earlier day, recorded closed on that
    day (implies `done`; the key takes that day). `queue` (--fila, PLN0726): the task is born the agent's
    (`"assignee": "self"` at the creation, so Planou gives it a queue entry and it shows in the employee's Fila) and
    `started` goes right after; the answer then has "queue" (_act_queue). Never with `done`: a closed task has no queue.
    Refused before anything is written or sent when the instance does not declare the queue (Planou delivers a queue
    task only to who declares `task_queue`). With `queue` the cost marker is not touched here: the accepted `started`
    sets it, and otherwise (limit full, paused, not taken, error) the task that was the current one stays so. The item
    keeps a "fila" mark while the task is the agent's (line() reads it).
    Returns (code, answer of _act_send)."""
    now = now or datetime.now(timezone.utc)
    done_at = _act_done_at(completed_at, now)
    done = done or done_at is not None
    if queue and done:
        raise PlanouError(0, 'fila', '--fila nao vale com --done nem --completed-at (tarefa ja feita nao entra na fila): tire um dos dois')
    if queue and not (queue_enabled() and 'task_queue' in capabilities()):
        raise PlanouError(0, 'fila', '--fila precisa da fila ligada nesta instancia (`"planou": {"task_queue": true}` no config): '
                                     'sem ela o Planou nao entrega a tarefa e ela ficaria parada na Fila. Nada foi criado: '
                                     'use `tarefa nova` sem --fila, ou ligue a fila e repita')
    title = one_line(title, 200)
    if not title: raise PlanouError(0, 'title', '--title: o que o agente fez ou esta fazendo, numa linha')
    if area and _S['confidentiality'] == 'minimum':
        # the area names the agent's own epic ("Agente: <area>"), and the subject may name a client
        raise PlanouError(0, 'area', '--area nao vale com confidentiality minimum (viraria nome de epico): tire o --area')
    for t in (title, evidence, note):
        if t and looks_secret(t): raise PlanouError(0, 'secret', 'o texto parece ter um segredo: reescreva sem ele')
    code = f'{ACT_PREFIX}{(done_at or now).astimezone().date().isoformat()}:{_act_slug(title, slug)}'
    known = (_load('state.json', {}).get('tasks') or {}).get(code) or {}
    with _locked('actions.json'):
        acts = _load('actions.json', {})
        if not done and ((acts.get(code) or {}).get('status') in ('Feito', 'Sem ação', 'Descartada') or known.get('state') == 'closed'):
            # never reopens a closed one by a repeated title (another MR the same day, or one the person closed)
            raise PlanouError(0, 'closed', f'{known.get("pid") or code} ({code}) ja foi fechada hoje: para outro trabalho '
                                           'com o mesmo titulo, diga --slug')
        it = _act_item(title, one_line(evidence, 2000) or None, one_line(note, 1000) or None, 'Feito' if done else 'Fazendo',
                       now, acts.get(code), done_at)
        if project: it['project'] = str(project)
        if epic: it['epic'] = str(epic)
        it['uid'] = code[len(ACT_PREFIX):]
        it['area'] = area or it.get('area') or 'agente'
        had = bool(it.get('fila'))
        if queue: it['fila'] = True     # before the send: the tick may print the queue line of the task right away
        acts[code] = it
        _save('actions.json', acts)
    if queue:
        taken = False
        try:
            # `take` makes payload() send "assignee": "self" (at the creation; on a task that exists, autonomous only)
            res = _act_send(code, it, now, take=True)
            if res['pid'] and res['result'] in ('created', 'updated', 'unchanged'):
                res['queue'] = _act_queue(code, res, now)
                taken = res['queue']['state'] != 'not_taken'
        finally:
            if not taken and not had: _act_fila_mark(code, False)
        return code, res
    res = _act_send(code, it, now)
    if res['pid'] and res['result'] in ('created', 'updated', 'unchanged'):
        if not done: current_task(res['pid'], now=now)
        elif (current_task(at=now) or '') == str(res['pid']).upper(): current_task('-', now=now)
    return code, res


def act_close(ref, evidence=None, note=None, resolution='done', now=None, completed_at=None):
    """`tarefa concluir`: closes a task `tarefa nova` opened (done, no_action or discarded) with the evidence. Only the
    agent's own (act:) tasks: a queue task closes with `fila done`, a source task at its origin. `completed_at`
    (--completed-at): when it really closed; on a task already closed it corrects the date (Planou takes it when the
    agent closed it). Returns (code, answer)."""
    now = now or datetime.now(timezone.utc)
    done_at = _act_done_at(completed_at, now)
    status = ACT_RESOLUTION.get(str(resolution or 'done').strip().lower())
    if not status: raise PlanouError(0, 'resolution', '--resolution: done, no_action ou discarded')
    for t in (evidence, note):
        if t and looks_secret(t): raise PlanouError(0, 'secret', 'o texto parece ter um segredo: reescreva sem ele')
    code = _act_code(ref, now)
    if not code or code not in _load('actions.json', {}):
        raise PlanouError(0, 'not_act', f'{one_line(ref, 60) or "?"} nao e tarefa aberta por `tarefa nova`: tarefa da fila '
                                        'fecha com `fila done`, tarefa de fonte fecha na origem')
    with _locked('actions.json'):
        acts = _load('actions.json', {})
        it = _act_item(None, one_line(evidence, 2000) or None, one_line(note, 1000) or None, status, now, acts[code], done_at)
        acts[code] = it
        _save('actions.json', acts)
    res = _act_send(code, it, now)
    if res['pid'] and (current_task(at=now) or '') == str(res['pid']).upper(): current_task('-', now=now)
    if res['pid'] and res['result'] in ('created', 'updated', 'unchanged'):
        _queue_left(res['pid'], 'closed', now)      # opened with --fila: no stale entry in the local queue
    return code, res


def act_pids():
    """PIDs of the agent's own open tasks (`tarefa nova`): a worker whose description names one is charged to it."""
    known = _load('state.json', {}).get('tasks') or {}
    return {str(v['pid']).upper() for c, v in known.items()
            if c.startswith(ACT_PREFIX) and (v or {}).get('pid') and v.get('state') != 'closed'}


def _act_person(code, label, pid, now=None):
    """The person closed (`label` Feito, Sem ação, Descartada) or reopened ('A fazer') in Planou one of the agent's own
    tasks: actions.json takes the new status (the next `tarefa concluir` or `tarefa nova` starts from it) and a closed
    one stops being the current task for the cost. Called by apply_events under the state.json lock (state.json, then
    actions.json: act_new and act_close never hold actions.json while they sync). Returns the local state (closed,
    todo) or None when the code is not in actions.json."""
    now = now or datetime.now(timezone.utc)
    if label not in STATE_OF: return None
    with _locked('actions.json'):
        acts = _load('actions.json', {})
        if code not in acts: return None
        acts[code] = _act_item(None, None, None, label, now, acts[code])
        _save('actions.json', acts)
    state = STATE_OF[label][0]
    if state == 'closed' and pid and (current_task(at=now) or '') == str(pid).upper(): current_task('-', now=now)
    return state


def _tarefa_acao(a, ap):
    """tarefa nova --title T [--project P] [--evidence E] [--note N] [--done] [--completed-at D] [--slug S] [--area A]
    [--epic E] [--fila] | tarefa concluir PID|CODIGO [--evidence E] [--note N] [--resolution done|no_action|discarded]
    [--completed-at D]."""
    sub = a.arg[0]
    try:
        if sub == 'nova':
            if len(a.arg) != 1 or not a.title:
                ap.error("use: tarefa nova --title '<o que foi feito>' [--project P] [--evidence URL] [--note T] [--done] "
                         "[--completed-at AAAA-MM-DD] [--slug S] [--fila]")
            code, res = act_new(a.title, a.project, a.evidence, _text_arg(a.note) if a.note else None, a.done, a.slug, a.area, a.epic,
                                completed_at=a.completed_at, queue=a.fila)
        else:
            if a.fila: ap.error('--fila so vale com `tarefa nova`')
            if len(a.arg) != 2:
                ap.error('use: tarefa concluir PID|CODIGO [--evidence URL] [--note T] [--resolution done|no_action|discarded] '
                         '[--completed-at AAAA-MM-DD]')
            code, res = act_close(a.arg[1], a.evidence, _text_arg(a.note) if a.note else None, a.resolution or 'done',
                                  completed_at=a.completed_at)
    except PlanouError as e:
        if _sync_conflict(e):               # passing (PLN0701): no AVISO, no error exit
            print(e.message)
            return 0
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    st = ((_load('state.json', {}).get('tasks') or {}).get(code) or {})
    pid = res['pid'] or '-'
    status = _load('actions.json', {}).get(code, {}).get('status')
    if res['result'] == 'conflict':
        print(f'AVISO (planou): {pid} ({code}) mudou no Planou (a pessoa concluiu, reabriu ou editou): o proximo tick '
              'traz a mudanca dela para o agente; depois dele, veja se o comando ainda faz sentido e repita', file=sys.stderr)
        return 1
    if res['result'] == 'ignored':
        print(f'AVISO (planou): {pid} ({code}): o Planou ignorou ({"; ".join(res["notes"]) or "sem motivo"})', file=sys.stderr)
        return 1
    if res['result'] not in ('created', 'updated', 'unchanged'):
        print(f'AVISO (planou): {code} recusada: {"; ".join(res["notes"] + res["lines"]) or res["result"]}', file=sys.stderr)
        return 1
    head = {'created': 'criada', 'updated': 'atualizada', 'unchanged': 'ja estava assim'}[res['result']]
    said = ACT_SAID.get(status, status)
    if st.get('backlog') and status == 'Fazendo': said = 'no backlog (o Planou manteve: a pessoa aprova)'
    tail = '; o custo da sessao vai para ela ate `tarefa concluir`' if sub == 'nova' and status == 'Fazendo' else ''
    fila = (res.get('queue') or {})
    if a.fila and sub == 'nova' and fila.get('state') != 'started': tail = ''   # only an accepted started moves the cost
    if fila.get('state') == 'waiting':
        # the "Ao mesmo tempo" limit is full: not an error, the task waits for its slot
        print(f'{pid}: {head}, na fila; limite cheio, comeca quando abrir vaga (vem -- FILA LIBERADA {pid}; ai `fila started {pid}`) ({code})')
        return 0
    if fila.get('state') == 'started':
        said, tail = 'em andamento na fila do agente', '; o custo da sessao vai para ela; fecha com `fila handoff|done` (PR ou esteira) ou `tarefa concluir`'
    print(f'{pid}: {head}, {said} ({code}){tail}')
    for n in res['notes']: print(f'  aviso do Planou: {one_line(n, 200)}')
    if fila.get('state') == 'not_taken':
        print(f'  fora da fila: o Planou nao passou a tarefa para o agente ({one_line(fila.get("why"), 200) or NOT_TAKEN_WHY}); '
              'ela segue como tarefa da sessao (repita sem `--fila` para o custo da sessao ir para ela)')
    elif fila.get('state') == 'paused':
        print(f'  {fila["why"]}')
    elif fila.get('state') == 'not_delivered':
        print(f'AVISO (planou): {pid} foi criada e e do agente, mas o Planou ainda nao a entregou pela fila ({fila.get("why")}): '
              f'o `started` nao foi. Quando o tick trouxer `-- FILA {pid}`, mande `fila started {pid}`', file=sys.stderr)
        return 1
    elif fila.get('state') == 'error':
        print(f'AVISO (planou): {pid} esta na fila, mas o `started` falhou ({fila.get("why")}): repita com `fila started {pid}`',
              file=sys.stderr)
        return 1
    return 0


def _state_error(e, tid, column):
    if e.code in STATE_SAID:
        return PlanouError(e.status, e.code, STATE_SAID[e.code].format(tid=tid, col=column))
    if e.status == 422:
        return PlanouError(e.status, e.code, f'a coluna "{column}" nao existe no projeto de {tid} ({e.message})')
    if e.status == 404 and e.code in ('not_found', 'http_404'):
        return PlanouError(e.status, e.code, f'{tid}: tarefa nao encontrada ({e.message})')
    if e.status == 409:
        return PlanouError(e.status, e.code, f'{tid} mudou ao mesmo tempo no Planou: tente de novo ({e.message})')
    return e


def look_again_at(code, until, version, now=None):
    """`tarefa estado PID Aguardando --until AAAA-MM-DD` (Planou 0.110.0, PLN0494): the date to look at the task again
    travels only in the sync (`waiting.until`; the state route has no such field). A one-task sync of the agent's own
    synced task: the kept body (sent.json) without a state, so the column the move chose stays, and the version the move
    returned as base. Returns the sync row's answer; None when the agent never synced the task."""
    body = _load('sent.json', {}).get(code)
    if not body: return None
    w = body.get('waiting') if isinstance(body.get('waiting'), dict) else {}
    t = {k: v for k, v in body.items() if k not in ('state', 'resolution', 'completed_at', 'waiting', 'ready_reason',
                                                    'project_state', 'assignee')}
    t.update(waiting={'who': w.get('who'), 'since': w.get('since'), 'until': until}, base_version=version)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    _, res = _post_sync({'agent': _S['agent'], 'generated_at': stamp, 'tasks': [t]})
    r = next((x for x in (res or {}).get('tasks') or [] if x.get('source_key') == t.get('source_key')), None) or {}
    if r.get('result') in ('created', 'updated', 'unchanged') and r.get('version') is not None:
        with _locked('state.json'):
            st = _load('state.json', {})
            e = (st.get('tasks') or {}).get(code)
            if e is not None:
                e['version'] = r['version']
                _save('state.json', st)
    return r


def move_task_state(ref, column, until=None):
    """`tarefa estado PID "<coluna>" [--until AAAA-MM-DD]`: moves a task to a column of its project by name (POST /agent/tasks/{id}/state
    {"project_state"}): the agent's own task out of its queue, or the person's task an ask of the agent grants. Never
    closes, never touches the backlog, and with the ask's access never into a column with an owner. Returns the
    response ({pid, state, project_state: {name}, version, changed}). Raises PlanouError with the reason in words."""
    column = one_line(column, 200)
    if until is not None:
        if not _deadlines.valid(str(until)) or str(until) <= datetime.now().astimezone().date().isoformat():
            raise PlanouError(0, 'until', '--until: uma data futura AAAA-MM-DD (o dia em que a tarefa volta para A fazer)')
        until = str(until)
    if not column: raise PlanouError(0, 'project_state', 'diga a coluna (o nome do estado do projeto, ex.: "Em andamento")')
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid = _comment_task(ref)
    try:
        _, res = _call('POST', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/state', {'project_state': column})
    except PlanouError as e:
        raise _state_error(e, tid, column) from None
    res = res or {}
    code = None
    if res.get('version') is not None and (res.get('changed') or until):
        # the agent's own synced task: the next sync goes from this version, not a stale one
        with _locked('state.json'):
            st = _load('state.json', {})
            tasks = st.get('tasks') or {}
            pid = str(res.get('pid') or '').upper()
            code = next((c for c, v in tasks.items() if pid and str((v or {}).get('pid') or '').upper() == pid), None)
            if code and res.get('changed'):
                tasks[code].update(version=res['version'], state=res.get('state'),
                                   project_state=(res.get('project_state') or {}).get('name'))
                _save('state.json', st)
    if until:
        # only a task in Aguardando takes the date (Impedida and the other columns have none), and only a task the
        # agent synced can send it
        if res.get('state') != 'waiting':
            res['until_ignored'] = 'a coluna nao e Aguardando: a data de volta so vale la'
        elif not code:
            res['until_ignored'] = 'a tarefa nao vem das fontes deste agente: a data so sobe pelo sync'
        else:
            try:
                r = look_again_at(code, until, res['version']) if res.get('version') is not None else None
            except PlanouError as e:
                r = None
                res['until_ignored'] = e.message
            if r is None and 'until_ignored' not in res: res['until_ignored'] = 'a tarefa ainda nao foi enviada pelo sync'
            elif r is not None and r.get('result') not in ('created', 'updated', 'unchanged'):
                res['until_ignored'] = r.get('reason') or r.get('result') or 'o Planou nao aceitou'
            elif r is not None and 'waiting.until' in (r.get('ignored_fields') or []):
                res['until_ignored'] = 'a pessoa definiu a data: o sync nao a muda mais'
            elif r is not None: res['until'] = until
    return res


def task_attachments(ref):
    """`anexo ver PID`: the task's attachments (GET /agent/tasks/{id}/attachments), for the agent's task or the one an
    ask of it grants. Raises PlanouError."""
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid = _comment_task(ref)
    try:
        _, res = _call('GET', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/attachments')
    except PlanouError as e:
        raise _comment_error(e, tid) from None
    return res or {}


_UNSAFE_NAME = re.compile(r'[\x00-\x1f\x7f/\\]')


def _safe_name(name, fallback):
    """A file name from the server, never a path: the last part, control characters and slashes out."""
    n = _UNSAFE_NAME.sub('_', os.path.basename(str(name or '').replace('\\', '/'))).strip().lstrip('.')
    return n[:200] or fallback


def _disposition_name(value):
    """The filename of a Content-Disposition header (filename* in UTF-8 first), or None."""
    v = str(value or '')
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", v)
    if m: return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]*)"', v) or re.search(r'filename\s*=\s*([^;]+)', v)
    return m.group(1).strip() if m else None


def download_attachment(ref, attachment, out=None):
    """`anexo baixar PID ANEXO [--out CAMINHO]`: saves the content of an attachment (GET
    /agent/tasks/{id}/attachments/{anexo}/content; ANEXO is its id or its source_key). `out`: a folder (the file keeps
    its name) or a file path; default cache/planou/downloads/<PID>/<name>. Returns (path, size). Raises PlanouError."""
    key = str(attachment or '').strip()
    if not key: raise PlanouError(0, 'attachment', 'diga o anexo: o id (anexo ver PID) ou o source_key')
    if not active(): raise PlanouError(0, 'inactive', 'Planou desligado para este agente (config, chave ou modo teste)')
    tid = _comment_task(ref)
    headers = {}
    try:
        _, data = _call('GET', f'/agent/tasks/{urllib.parse.quote(tid, safe="")}/attachments/'
                               f'{urllib.parse.quote(key, safe="")}/content', binary=True, headers=headers)
    except PlanouError as e:
        if e.status == 404 and e.code in ('not_found', 'http_404'):
            raise PlanouError(e.status, e.code, f'anexo {one_line(key, 80)} nao encontrado em {tid} ({e.message}): '
                                                f'veja os anexos com anexo ver {tid}') from None
        raise _comment_error(e, tid) from None
    name = _safe_name(_disposition_name(headers.get('content-disposition')), _safe_name(key, 'anexo'))
    if out:
        dest = os.path.expanduser(out)
        if os.path.isdir(dest) or str(out).endswith(('/', os.sep)): dest = os.path.join(dest, name)
    else:
        dest = os.path.join(_cache_dir(), 'downloads', _safe_name(tid, 'tarefa'), name)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    tmp = dest + '.part'
    with open(tmp, 'wb') as f:
        f.write(data or b'')
    os.replace(tmp, dest)
    return dest, len(data or b'')


def _size(n):
    n = int(n or 0)
    return f'{n} B' if n < 1024 else f'{n / 1024:.0f} KB' if n < 1024 * 1024 else f'{n / 1024 / 1024:.1f} MB'


def _tarefa_estado(a, ap):
    if len(a.arg) < 3: ap.error('use: tarefa estado PID "<coluna>" [--until AAAA-MM-DD]')
    try:
        res = move_task_state(a.arg[1], ' '.join(a.arg[2:]), until=a.until)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    pid = one_line(res.get('pid'), 20) or a.arg[1]
    col = one_line((res.get('project_state') or {}).get('name'), 80) or ' '.join(a.arg[2:])
    print(f'{pid}: movida para {col}' if res.get('changed') else f'{pid}: ja estava em {col}')
    if res.get('until'): print(f'{pid}: volta para A fazer em {res["until"]}')
    if res.get('until_ignored'): print(f'AVISO (planou): --until nao foi enviado: {res["until_ignored"]}', file=sys.stderr)
    return 0


def _anexo_ler(a, ap):
    """anexo ver PID | anexo baixar PID ANEXO [--out CAMINHO]."""
    sub = a.arg[0]
    if (sub == 'ver' and len(a.arg) != 2) or (sub == 'baixar' and len(a.arg) != 3):
        ap.error('use: anexo ver PID | anexo baixar PID ANEXO [--out CAMINHO]')
    try:
        if sub == 'ver':
            res = task_attachments(a.arg[1])
            rows = res.get('attachments') or []
            print(f'{one_line(res.get("task"), 20) or a.arg[1]}: {len(rows)} anexo(s)')
            for x in rows:
                by = x.get('uploaded_by') or {}
                print(f'- {x.get("id")} {one_line(x.get("name"), 120)} ({_size(x.get("size"))}, {one_line(x.get("content_type"), 60)}, '
                      f'{one_line(by.get("name"), 60) or "?"}{" (agente)" if by.get("kind") == "agent" else ""}, '
                      f'{_stamp(x.get("updated_at"))})')
            return 0
        path, n = download_attachment(a.arg[1], a.arg[2], a.out)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    print(f'anexo salvo em {path} ({_size(n)})')
    return 0


def _worker(a, ap):
    """worker start [PID ...] | worker ping KEY | worker end KEY | worker ver."""
    sub = (a.arg or ['ver'])[0]
    if sub == 'ver':
        print(json.dumps(workers_view(), ensure_ascii=False, indent=1))
        return 0
    if sub == 'start':
        if not a.role or not a.label: ap.error("use: worker start [PID ...] [--task PID ...] --role dev|integrator|review|other --label '<uma linha>'")
        return _worker_start_cli(a.arg[1:] + (a.task or []), a)
    if sub not in ('end', 'ping') or len(a.arg) != 2:
        ap.error("use: worker start [PID ...] --role R --label TEXTO | worker end KEY --result feito|parcial|falhou | "
                 "worker ping KEY [--label TEXTO] [--task PID ...] | worker ver")
    try:
        if sub == 'end':
            if not a.result: ap.error('use: worker end KEY --result feito|parcial|falhou')
            res = worker_end(a.arg[1], a.result)
        else:
            warns = []
            res = worker_ping(a.arg[1], a.label, a.task, warnings=warns)
            for w in warns: print(f'AVISO (planou): {w}', file=sys.stderr)
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False) if res is not None else 'ok (so aqui: Planou desligado ou sem o worker)')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python3 -m watch_core.planou')
    ap.add_argument('--agent', required=True)
    ap.add_argument('--root', help='agent folder (default: ~/.config/agent/<agent> when it exists, else ~/.config/<agent> or '
                                   '~/.config/work-watch/<instance>)')
    ap.add_argument('cmd', choices=['key', 'status', 'active', 'heartbeat', 'poll', 'moved', 'cursor-commit', 'ack-delivered', 'ack',
                                    'events', 'draft', 'approval', 'decision', 'pergunta', 'alert', 'cancel', 'result', 'tarefa',
                                    'fila', 'tools', 'anexo', 'attach', 'pronta', 'autonomia', 'sugestao',
                                    'worker', 'comentario', 'referencia', 'objetivo', 'promessa'])
    ap.add_argument('arg', nargs='*')
    ap.add_argument('--next-heavy', help='epoch of the next heavy tick (poll, heartbeat)')
    ap.add_argument('--poll-s', type=int, help='light loop interval, sent with the poll')
    ap.add_argument('--wait', type=int, help=f'poll: long poll, the server holds the request up to N s (<= {MAX_WAIT_S}); '
                                             f'exit {POLL_LONG} honoured, {POLL_SHORT} not supported by the server, '
                                             f'{POLL_FAILED} failure')
    ap.add_argument('--session-id', help='heartbeat: the Claude Code session it is about (the launcher, on close)')
    ap.add_argument('--close-reason', help='heartbeat session_closed: why it closed (' + ', '.join(CLOSE_REASONS) + '); '
                                           'another value is dropped (PLN1305)')
    ap.add_argument('--unless-closed-since', type=int, metavar='EPOCH',
                    help='heartbeat session_closed: send nothing (prints "ja fechada") when a session_closed already '
                         'reached Planou at or after EPOCH (the stop\'s delayed notice, PLN1305)')
    ap.add_argument('--title'); ap.add_argument('--context'); ap.add_argument('--ref')
    ap.add_argument('--task', action='append', help='the task (draft, approval, decision, pergunta, alert: the last one); '
                                                    'fila worker-start, worker start|ping: one more task (repeat)')
    ap.add_argument('--channel', help="draft: the channel; promessa: where it was said (chat, email, '<reuniao>'; cut at 60)")
    ap.add_argument('--subject', help='draft: the message subject (e-mail)')
    ap.add_argument('--assunto', help='draft, approval, decision, pergunta, alert: the subject of the ask, short and stable '
                                      '(plugin-publish, funil-limpeza): the same question asked again replaces the open one; '
                                      'without it (and without --ref or --task) one is derived from --title')
    ap.add_argument('--to', help='draft: the recipient; fila ajuste: author (whoever did the work, Planou\'s default) or '
                                 'previous (whoever passed the task to the current column)')
    ap.add_argument('--text', help="draft text; fila ajuste: what to adjust; comentario: the answer; '-' reads stdin")
    ap.add_argument('--type', help='approval action type (send_application, send_message)')
    ap.add_argument('--verb'); ap.add_argument('--description')
    ap.add_argument('--reversible', action='store_true')
    ap.add_argument('--literal-title', action='store_true',
                    help='alert: the title goes up as written under every level, "minimum" too (no neutral title). Only for a title '
                         'the runner or the plugin writes itself (instance name, time, command), never one with source or client text: '
                         'tick_stuck as written, rollout only its head before ":"')
    ap.add_argument('--option', action='append', default=[], help='decision option "A=text" (repeat)')
    ap.add_argument('--recommended')
    ap.add_argument('--auto', action='store_true', help='pergunta: the agent already decided by --recommended; record it (task comment, or an alert that '
                    'expires in 3 days), open nothing')
    ap.add_argument('--free-text', action='store_true', help='(default) the person may answer in their own words')
    ap.add_argument('--no-free-text', action='store_true', help='options only, no free answer')
    ap.add_argument('--code'); ap.add_argument('--severity'); ap.add_argument('--reason')
    ap.add_argument('--pr-url', help='fila in_review: the draft PR; fila ajuste: the PR to send back (default: the task\'s)')
    ap.add_argument('--pr-checks', help='fila: CI of the PR (passed|failed|running); with --pr-url and without this, read from gh')
    ap.add_argument('--note', help="fila: note for the person (blocked: what the agent needs); '-' reads stdin")
    ap.add_argument('--changes', help='fila in_review|handoff: what changed, a file with one "<path><TAB><sentence>" line per '
                    'file; the patch of each path comes from `git diff <base>...HEAD` (delivery_changes)')
    ap.add_argument('--repo', help='fila --changes: the worktree whose diff is read (default: the current folder)')
    ap.add_argument('--base', help=f'fila --changes: the base of the diff (default: {delivery_changes.DEFAULT_BASE})')
    ap.add_argument('--head', help='fila --changes: the tip of the diff, e.g. the branch when the worktree is gone (default: HEAD)')
    ap.add_argument('--self-review', help='fila in_review|done|handoff: one line "Conferi: ... Não conferi: ..." (cut to 200, '
                    "keeping \"Não conferi\"; not sent under minimum); '-' reads stdin")
    ap.add_argument('--ask-first', action='append', help='fila blocked: the autonomy action(s) that stopped the agent '
                    '(code_on_branch, open_draft_pr, mark_ready_for_review, merge, message_people, touch_production, open_change_request); repeat or use commas')
    ap.add_argument('--estimate-h', help='fila: estimate in hours (with started, or fila tempo)')
    ap.add_argument('--remaining-h', help='fila: hours left (every step; done without it sends 0)')
    ap.add_argument('--role', help='fila worker: dev or integrator; fila worker-start, worker start: also review (code-review) and other')
    ap.add_argument('--tokens', help='fila worker: the subagent tokens')
    ap.add_argument('--steps', help='fila worker: tool uses of the worker')
    ap.add_argument('--duration-ms', help='fila worker: how long the worker ran, in ms')
    ap.add_argument('--result', help='fila worker, worker end: feito, parcial or falhou')
    ap.add_argument('--model', help='fila worker: the model of the worker (optional)')
    ap.add_argument('--key', help='fila worker: the key printed by fila worker-start (default: the one open here for the task and role)')
    ap.add_argument('--phases-from', help="fila worker: the worker's transcript (the Agent tool's output_file) or its agent id: sends the time per phase and the usage per model")
    ap.add_argument('--label', help='fila worker-start, worker start|ping: what the worker is doing, one line')
    ap.add_argument('--name', help='anexo: the file name shown in Planou (default: the file name); referencia nova: the '
                                   'product name (up to 120)')
    ap.add_argument('--url', help='referencia nova: the product link (http or https)')
    ap.add_argument('--why', help="referencia nova: why it is worth watching, one line up to 280 (not sent under minimum); "
                                  "'-' reads stdin")
    ap.add_argument('--out', help='anexo baixar: folder or file to save into (default: cache/planou/downloads/<PID>/)')
    ap.add_argument('--self', dest='take', action='store_true', help='pronta: the agent also takes the task (assignee self)')
    ap.add_argument('--what', help='sugestao: what happened'); ap.add_argument('--expected', help='sugestao: what was expected')
    ap.add_argument('--example', help='sugestao: an example without client data')
    ap.add_argument('--priority', help='sugestao: suggested priority, P1 (urgent) to P4 (low); default P3')
    ap.add_argument('--reply-to', help='comentario: the comment_id it answers (from the -- COMENTARIO line)')
    ap.add_argument('--quote', help="promessa: the person's sentence as it was said (up to 1000, never cut); '-' reads stdin")
    ap.add_argument('--with', dest='with_', help='promessa: to whom it was promised (cut at 120)')
    ap.add_argument('--said-at', help='promessa: when it was said (ISO 8601; without offset, local time)')
    ap.add_argument('--due', help='promessa: the suggested due date (YYYY-MM-DD), only when the sentence says it')
    ap.add_argument('--source-key', help='promessa: a stable id of the message (same id = same promise, never sent twice)')
    ap.add_argument('--ver', action='store_true', help='comentario: list the task comments instead of posting')
    ap.add_argument('--project', help='tarefa nova, referencia, objetivo, promessa: the project (sigla); default the instance\'s, else Planou\'s default')
    ap.add_argument('--evidence', help='tarefa nova|concluir: the evidence (MR/PR link, result in one line)')
    ap.add_argument('--done', action='store_true', help='tarefa nova: the work is already done: record it closed')
    ap.add_argument('--fila', action='store_true', help='tarefa nova: the task is born the agent\'s and started, so it shows '
                                                        'in the employee\'s Fila (not with --done)')
    ap.add_argument('--slug', help='tarefa nova: the key of the task (default: from the title; same day + slug = same task)')
    ap.add_argument('--area', help='tarefa nova: the subject that picks the epic (default: agente)')
    ap.add_argument('--epic', help='tarefa nova: the epic (pid or source_key)')
    ap.add_argument('--until', help='tarefa estado ... Aguardando: the day the task comes back to A fazer by itself (YYYY-MM-DD, a real date, never a guess)')
    ap.add_argument('--no-code', action='store_true', help='fila done: task without branch or PR (investigation): concludes now, no handoff')
    ap.add_argument('--unconfirmed', action='store_true', help='moved: Planou did not answer now (the last "moved" it said, '
                    'and when)')
    ap.add_argument('--final', action='store_true', help='fila done: concludes now, no handoff, only once the delivery is '
                    'over: with a PR only after it is merged (checked with gh, else refused); without one only after '
                    'the release or deploy')
    ap.add_argument('--resolution', help='tarefa concluir: done (default), no_action or discarded')
    ap.add_argument('--completed-at', help='tarefa nova|concluir: when the work really closed (YYYY-MM-DD or ISO 8601; '
                                           'not in the future, up to 30 days back); tarefa nova: implies --done')
    a = ap.parse_args(argv)
    if a.cmd == 'sugestao':
        from . import suggestions
        return suggestions.cli(a.agent, a)
    if a.cmd == 'key':
        configure(a.agent, a.root or agent_root(a.agent))
        if a.arg != ['set']: ap.error('use: key set')
        return _key_set()
    configure_agent(a.agent, a.root)
    task1 = a.task[-1] if a.task else None
    if a.cmd == 'active':
        return 0 if active() else 1
    if a.cmd == 'status':
        print(json.dumps({'agent': _S['agent'], 'instance': _S['instance'], 'root': _S['root'], 'base_url': _S['base_url'], 'enabled': bool(config.get('planou.enabled')),
                          'key': bool(_key()), 'publish': _S['publish'], 'live': _S['live'], 'active': active(),
                          'project': _S['project'], 'confidentiality': _S['confidentiality'], 'drafts_text': _S['drafts_text'],
                          'open_asks': len(_load('open_asks.json', {})),
                          'known_tasks': len(_load('state.json', {}).get('tasks') or {}), 'inbox': len(_inbox()['events']),
                          'health': _load('health.json', {}), 'current_task': current_task(),
                          'heartbeat': declared(), 'queue': queue_limit(), 'paused': paused()}, ensure_ascii=False, indent=1))
        if active():
            try:
                print(json.dumps(_call('GET', '/agent/whoami')[1], ensure_ascii=False))
            except PlanouError as e:
                print(f'AVISO (planou): {e}')
        return 0
    if a.cmd == 'heartbeat':
        nt = datetime.fromtimestamp(int(a.next_heavy), timezone.utc) if a.next_heavy else None
        out = heartbeat((a.arg or ['tick'])[0], next_tick=nt, session_id=a.session_id, close_reason=a.close_reason,
                        unless_closed_since=a.unless_closed_since)
        print('\n'.join(out) or 'ok')
        return 0
    if a.cmd == 'poll':
        block, how = poll_wait(a.next_heavy, a.poll_s, a.wait)
        if how != POLL_FAILED and active() and tick_change_waiting(): print(TICK_CHANGED)   # PLN0989: the runner applies it now
        if block: print(block)
        return how if a.wait else 0          # without --wait, as before: always 0 (runners up to 0.26 read the block only)
    if a.cmd == 'moved':                  # PLN1215: runner.sh asks before starting and when it leaves
        m = moved_info()
        if m is None: return 1
        print('\n'.join(moved_lines(m, unconfirmed=a.unconfirmed)))
        return 0
    if a.cmd == 'cursor-commit':
        cursor_commit()
        return 0
    if a.cmd == 'ack-delivered':
        return 0 if ack_delivered() else 1
    if a.cmd == 'ack':
        return 0 if a.arg and ack(a.arg[0]) else 1
    if a.cmd == 'events':
        print(json.dumps(poll(), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == 'fila':
        return _fila(a, ap)
    if a.cmd == 'worker':
        return _worker(a, ap)
    if a.cmd == 'comentario':
        return _comentario(a, ap)
    if a.cmd == 'referencia':
        return _referencia(a, ap)
    if a.cmd == 'objetivo':
        return _objetivo(a, ap)
    if a.cmd == 'promessa':
        return _promessa(a, ap)
    if a.cmd == 'autonomia':
        print(autonomy() or 'desconhecida (sem projeto, Planou desligado ou antigo): vale semi_autonomous')
        return 0
    if a.cmd == 'pronta':
        if not a.arg: ap.error('use: pronta CODIGO|PID "motivo" [--self] | pronta CODIGO|PID -')
        try:
            code = mark_ready(a.arg[0], ' '.join(a.arg[1:]).strip() or None, a.take)
        except PlanouError as e:
            print(f'AVISO (planou): {e.message}', file=sys.stderr)
            return 1
        m = _load('ready.json', {}).get(code)
        head = f'{code}: ' + (f'pronta ({m["reason"]})' + (' e o agente pega' if m.get('self') else '') if m else 'sem marca')
        known = (_load('state.json', {}).get('tasks') or {}).get(code)
        if not m:
            print(head)
            return 0
        if not known:
            if _PID.match(code):
                # not a task this agent synced: the sync never touches a task the person created
                _save('ready.json', {c: v for c, v in _load('ready.json', {}).items() if c != code})
                print(f'{code}: nao e tarefa deste agente (o sync so mexe nas que ele criou): nada foi marcado. Tarefa da '
                      'pessoa sai do backlog pela pessoa ou, em projeto autonomo, pela vaga livre do Planou', file=sys.stderr)
                return 1
            print(head + '; vai quando a fonte trouxer o item (sync das fontes)')
            return 0
        try:
            r = ready_now(code)
        except PlanouError as e:
            if _sync_conflict(e):           # passing (PLN0701): the mark stays in ready.json, no error exit
                print(head + '; conflito de versao no Planou duas vezes: nao e falha, a marca fica e vai no proximo sync '
                             'das fontes (agente sem fontes: repita o comando)')
                return 0
            print(head + f'; o envio agora falhou ({e.message}): o proximo sync das fontes tenta de novo, se houver')
            return 1
        if r is None:
            print(head + '; Planou desligado: nada foi enviado')
            return 1
        if r['result'] not in ('created', 'updated', 'unchanged'):
            print(head + f'; o Planou recusou ({r["result"]}: {"; ".join(r["notes"]) or "sem motivo"})')
            return 1
        print(head + f'; enviado agora ({r["pid"]})'
              + ('; o Planou manteve onde estava: ' + ('; '.join(r['notes']) or 'estado ignorado') if r['state_ignored'] else '')
              + ('; responsavel nao mudou (so em projeto autonomo, tarefa fora do backlog e ainda com uma pessoa)'
                 if r['assignee_ignored'] else ''))
        return 0
    if a.cmd == 'tools':
        data = _load('tools.json', {})
        sent = _load('tools_sent.json', {})
        print(f'lista de {data.get("at") or "-"}; enviada {sent.get("at") or "nunca"}'
              + (f'; recusada em {sent["refused_at"]}' if sent.get('refused_at') else ''))
        for t in data.get('tools') or []:
            exp = (t.get('credential') or {}).get('expires_at')
            print(f'  {t["key"]}: {t["status"]}' + (f' (vence {exp[:10]})' if exp else '')
                  + (f' desde {t["failing_since"][:16]}' if t.get('failing_since') else ''))
        return 0
    if a.cmd == 'anexo' and a.arg and a.arg[0] in ('ver', 'baixar'):
        return _anexo_ler(a, ap)
    if a.cmd == 'tarefa' and a.arg and a.arg[0] in ('nova', 'concluir'):
        return _tarefa_acao(a, ap)
    if a.cmd == 'tarefa' and a.arg and a.arg[0] == 'estado':
        return _tarefa_estado(a, ap)
    if a.cmd == 'attach' or (a.cmd == 'anexo' and len(a.arg) == 2):
        if len(a.arg) != 2: ap.error('use: attach TAREFA ARQUIVO [--name NOME]  (TAREFA: PID, codigo do agente ou tarefa da fila)')
        outcome, out = attach_file(a.arg[0], a.arg[1], name=a.name)
        if outcome == 'refused' and not out: out = cached_refusal(a.arg[0], file_key(a.arg[1]))   # the reason again
        print('\n'.join(out + [ATTACH_SAID[outcome].format(task=a.arg[0], name=a.name or os.path.basename(a.arg[1]))]))
        return 0 if outcome in ('sent', 'unchanged', 'pending', 'ignored') else 1
    if a.cmd == 'anexo':
        if len(a.arg) != 3: ap.error('use: anexo CODIGO SOURCE_KEY ARQUIVO [--name NOME] | anexo TAREFA ARQUIVO | '
                                     'anexo ver PID | anexo baixar PID ANEXO [--out CAMINHO]')
        out = attach(a.arg[0], a.arg[1], path=os.path.expanduser(a.arg[2]), name=a.name)
        print('\n'.join(out) or 'ok (enviado, ou igual ao que já estava lá)')
        return 1 if out else 0
    if a.cmd == 'tarefa':
        if a.arg: print(current_task(a.arg[0]) or '-')
        else: print(current_task() or '-')
        return 0
    def subj(*extra):
        # PLN0694: without --assunto, a subject derived from the title, so the same question on another day replaces the
        # open one. Not with --ref (the agent's own key already names it) nor with a task (Planou already replaces the
        # open ask of the same task and kind; a derived subject would also replace one of another task).
        if a.assunto or a.ref or task1: return a.assunto
        return derive_subject(a.title, *extra)
    # PLN0741: the free text the session passes (--context, and an approval's --description) goes up only with "detail",
    # as in ask_question: under "title" (Resumo) and "minimum" it may carry the source's own text. So does a draft's
    # --subject ("Re: ..." is the source's subject; PLN0743).
    conf = _S['confidentiality']
    ctx = a.context if conf == 'detail' else None

    def shown(label, *parts, opts=()):
        # PLN0743: under "minimum" the title of decision, approval and alert is neutral, as in ask_question. Returns the
        # title and the ref to send. Without --ref the idempotency key cannot come from what goes up (the neutral title
        # keeps only 6 hex, so two asks could collide and the new one would vanish into the old): it comes from the full
        # hash of the real input (title, task and `parts`, case ignored), the very key _idem gave before PLN0743, kept on
        # this machine as the ref. The neutral title shows a short hash of that ref. The derived subject (subj) stays on
        # the real title: ask_subject already reduces it to a hash under "minimum".
        if conf != 'minimum': return a.title, a.ref
        lit = _literal_title(a.code, a.title) if a.cmd == 'alert' and a.literal_title else None
        if lit: return lit, a.ref
        ref = a.ref or _input_hash(a.title, task1, *parts)
        seed = [a.cmd, ref, task1, [list(o[:2]) for o in opts]]
        return neutral_title(json.dumps(seed, ensure_ascii=False), label), ref
    try:
        if a.cmd == 'draft':
            if not (a.channel and a.to and a.title and a.text): ap.error('draft precisa de --channel, --to, --title e --text')
            # PLN0752: a work-watch draft with no task and no --assunto is linked to the pendência its --ref names (only
            # the ref, never the recipient), so it closes with the pendência (the task closes and Planou cancels the
            # draft); else it goes as before, with one line saying how to link the next one. The linked task, as --task, takes
            # the place of the derived subject (Planou replaces the open draft of the same task).
            linked, cands = None, None
            if _work_watch(_S['instance']) and not task1 and not a.assunto:
                linked, cands = draft_pending(a.ref)
                task1 = linked
            text = _text_arg(a.text)
            msg_subject = a.subject if conf == 'detail' else None
            # PLN0759: under "minimum" the title is neutral too (the recipient and the text are dropped in submit_draft)
            title, ref = shown('Rascunho do agente', a.to, text)
            try:
                try:
                    res = submit_draft(a.channel, a.to, text, title, ctx, task1, msg_subject, ref, subj(a.channel, a.to))
                except PlanouError as e:
                    if not (linked and e.status == 404): raise
                    task1, linked, cands = None, None, [task1]            # Planou does not have it after all: as before
                    title, ref = shown('Rascunho do agente', a.to, text)
                    res = submit_draft(a.channel, a.to, text, title, ctx, None, msg_subject, ref, subj(a.channel, a.to))
            except PlanouError as e:
                # PLN0759 rework: the text stays here (local "minimum", or "drafts_in_planou": false) while Planou, by the
                # agent screen, wants it ("Rascunhos no Planou" on, the screen not in Mínimo): a 422 on draft.text. Sending
                # again cannot help, so say where the draft is and how to align the two sides; still a failure exit
                if not (e.status == 422 and 'draft.text' in e.fields and (conf == 'minimum' or not _S['drafts_text'])): raise
                why = ('a confidencialidade no config deste agente é Mínimo' if conf == 'minimum'
                       else '"drafts_in_planou" está false no config deste agente')
                fix = ('ponha Mínimo também na tela do funcionário no Planou, ou desligue "Rascunhos no Planou" lá'
                       if conf == 'minimum' else
                       'desligue "Rascunhos no Planou" na tela do funcionário, ou ponha "drafts_in_planou": true no config')
                print(f'AVISO (planou): rascunho não aberto no Planou: o Planou pede o texto, mas {why}, então o texto não '
                      f'sai desta máquina. O rascunho fica só na sessão (mostre-o ao usuário aqui); não reenvie, a resposta '
                      f'será a mesma. Para alinhar: {fix}.', file=sys.stderr)
                return 1
            code = res.get('code') or '?'
            if linked:
                print(f'rascunho {code} ligado a pendencia {linked} (pelo --ref): fecha junto com ela; '
                      f'se nao for essa, cancel {code} e publique de novo com --task pN --ref pN', file=sys.stderr)
            elif cands is not None:
                why = (f'--ref bate com {", ".join(cands[:5])}' if len(cands) > 1 else
                       (f'{cands[0]} nao e tarefa aberta no Planou' if _task_known(cands[0]) and cands[0] not in open_codes() else
                        f'{cands[0]} ainda nao e tarefa no Planou') if cands else
                       'o --ref nao nomeia uma pendencia aberta' if a.ref else 'sem --task nem --ref')
                print(f'AVISO: rascunho {code} sem pendencia ligada, nada o fecha sozinho ({why}); no proximo, '
                      f'draft ... --task pN --ref pN (a pendencia que ele responde), ou --assunto <rotulo> se nao ha pendencia',
                      file=sys.stderr)
        elif a.cmd == 'approval':
            if not (a.type and a.verb and a.title): ap.error('approval precisa de --type, --verb e --title')
            desc = a.description if conf == 'detail' else None
            title, ref = shown('Pedido de aprovação do agente', a.type)
            # PLN0759: --type is a fixed label and goes up; --verb is the session's words ("enviar a proposta a ..."):
            # under "minimum" the neutral verb Planou itself uses
            verb = MINIMUM_VERB if conf == 'minimum' else a.verb
            res = request_approval(a.type, verb, title, ctx, task1, ref, desc, not a.reversible, subj(a.type))
        elif a.cmd == 'decision':
            opts = [(o.split('=', 1)[0].strip(), o.split('=', 1)[1].strip(), o.split('=', 1)[0].strip() == a.recommended)
                    for o in a.option if '=' in o]
            free = not a.no_free_text          # a question always offers "Responder" in the person's own words
            if not a.title or (len(opts) < 2 and not (free and not opts)):
                ap.error('decision precisa de --title e de 2 ou mais --option "A=texto" (ou nenhuma, com resposta livre)')
            title, ref = shown(QUESTION_LABEL, *[o[1] for o in opts], opts=opts)
            if conf == 'minimum': opts = [(k, f'Opção {k}', r) for k, _t, r in opts]     # as ask_question does
            res = request_decision(title, opts, ctx, task1, ref, free, subject=subj())
            note = ask_not_open_note(res)
            if note: print(note, file=sys.stderr)
        elif a.cmd == 'pergunta':
            opts = [(o.split('=', 1)[0].strip(), o.split('=', 1)[1].strip(), o.split('=', 1)[0].strip() == a.recommended)
                    for o in a.option if '=' in o]
            if not a.title or len(opts) == 1: ap.error('pergunta precisa de --title (e nenhuma ou 2 ou mais --option "A=texto")')
            if a.recommended and opts and not any(o[2] for o in opts):
                ap.error(f'--recommended {a.recommended}: nenhuma --option com essa letra')
            if a.auto:
                if not a.recommended:
                    ap.error('pergunta --auto precisa de --recommended <letra> (a opcao que o agente seguiu; S ou N sem --option)')
                try:
                    res = decide_question(a.title, opts, a.recommended, a.context, task1, a.ref, subject=a.assunto)
                except ValueError as e:
                    ap.error(f'--recommended {a.recommended}: {e}')
                print(f'decisao registrada no Planou ({res.get("code")}); nenhum pedido esperando resposta',
                      file=sys.stderr)
                print(json.dumps(res, ensure_ascii=False))
                return 0
            res = ask_question(a.title, opts, a.context, task1, a.ref, subject=subj())
            if opts and not a.recommended:
                print('dica: marque a opcao recomendada com --recommended <letra> (o botao sai destacado no Planou)',
                      file=sys.stderr)
            note = ask_not_open_note(res)
            print(note if note else
                  f'pedido {res.get("code")} aberto no Planou; se o usuario responder no terminal antes: cancel {res.get("code")}',
                  file=sys.stderr)
        elif a.cmd == 'alert':
            if not a.title: ap.error('alert precisa de --title')
            title, ref = shown('Aviso do agente', a.code or 'agent')
            res = raise_alert(title, a.code or 'agent', a.severity or 'medium', ctx, task1, ref, subj(a.code or 'agent'))
        elif a.cmd == 'cancel':
            # PLN0759: --reason is free text (it may name who answered outside): it stays here under "minimum"
            res = {'cancelled': cancel_ask(a.arg[0], None if conf == 'minimum' else a.reason)}
        else:
            if len(a.arg) < 2 or a.arg[1] not in ('executed', 'failed'): ap.error('use: result CODE executed|failed [--reason]')
            res = {'reported': report_result(a.arg[0], a.arg[1], None if conf == 'minimum' else a.reason)}
    except PlanouError as e:
        print(f'AVISO (planou): {e.message}', file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
