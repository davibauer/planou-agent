#!/usr/bin/env python3
"""The provisioner's side of the hosted move, on the computer the employee leaves (PLN1386, delivery 2 of PLN1374).
Every pass of provisioner.py reads GET /v1/provisioner/moves (Planou's PLN1375) and, for a move the person confirmed:

  1. waits for the handoff: data/handoff.md written in the last 4 h (the agent writes it when Planou asks for the move);
     PROVISIONER_MOVE_HANDOFF_WAIT_S (300) after the move was first seen confirmed, it goes on with --sem-passagem
     (logged: Planou has no step the origin can write, so the page does not show it);
  2. runs `agent.py <inst> --export --to-key <public key> --upload <move>` (export_upload.py) detached, in a session of
     its own (and a systemd scope of its own under systemd): the export stops the runner, packs, sends the parts and
     completes. A pass never waits for it: `provisioner.py once` from the employee window has 170 s, and a restart of
     the service would kill a child in its cgroup; the export's lock (taken first, let go after its result file) or,
     before it took the lock, its pid with the export's command line says whether it still runs, and the result file
     it leaves says how it ended. One move at a time; an export that died without a result (a restart, a reboot) or
     ended with a network failure runs again after PROVISIONER_MOVE_RETRY_S (60), and goes on from the package already
     encrypted in its work folder (the parts Planou has are skipped). After PROVISIONER_MOVE_MAX_ATTEMPTS (5) the move is
     told as failed with the last reason. An export that stopped for want of the handoff (exit 8) is not counted, and
     the next one goes with --sem-passagem once the wait is over;
  3. from the moment the export made its work folder (the runner is stopped by then) until the move ends, the runner
     stays stopped: one turned on meanwhile (by hand, or the employee's window that opened again) is stopped again on
     the next pass, while the package is packed and sent, between tries, and while it is on Planou (uploaded,
     restored); handle() opens nothing for the employee;
  4. a move that ended without going (cancelled, failed, expired; Planou lists them for 24 h) turns the runner back on,
     once, and only when this provisioner started the export of that move: the export is killed if it still runs, its
     work folder goes, data/moved.json of that move goes, runner.stopped goes (unless it was there before), and, when
     the runner was up before and is not now (an export that ended before stopping it changed nothing), the
     employee's window (planou-agent <name>, holding the launcher's lock) gets ~/.config/team/<name>.restart: the
     session closes and opens again, and the new session starts the runner. A runner started outside a session would
     wake nobody (stop_guard.py). Without a window, the runner comes up with the next session. In every phase (also
     while waiting for the handoff, when nothing was stopped) the runner's note of the move (cache/planou/
     move-requested.json, written when move_requested reached the session) is marked as ended: its next heavy tick
     tells the session and the queue holds nothing anymore;
  done: nothing here (the employee is the other computer's; PLN1215 and departed() take it from there).

Bookkeeping in data/state.json, "moves": move id -> name, phase (waiting, exporting, retry, sent, released, done,
refused), whether the runner was up and runner.stopped was there before the export, attempts, the last exit code and
times. Never a key.
"""
import http.client, json, os, shutil, signal, subprocess, sys, time, urllib.error
from datetime import datetime

import export_move as mv

SENDING = ('confirmed', 'uploading')
SENT = ('uploaded', 'restored')
ENDED = ('cancelled', 'failed', 'expired')
HANDOFF_MAX_H = float(os.environ.get('AGENT_EXPORT_HANDOFF_MAX_H') or 4)
HANDOFF_WAIT_S = float(os.environ.get('PROVISIONER_MOVE_HANDOFF_WAIT_S') or 300)
RETRY_S = float(os.environ.get('PROVISIONER_MOVE_RETRY_S') or 60)
MAX_ATTEMPTS = max(1, int(os.environ.get('PROVISIONER_MOVE_MAX_ATTEMPTS') or 5))
KEEP_S = 48 * 3600
MOVING = ('exporting', 'retry', 'sent')
RESTART_WHY = 'mudanca nao terminou: o funcionario segue neste computador'
NO_INSTANCE = ('o funcionário não é uma instância do plugin agent neste computador: mande pelo Drive '
               '(agent.py <instância> --export)')
_CHILDREN = {}          # move id -> Popen of the export (reaped on each pass of the service)


def parse_time(text):
    try: return datetime.fromisoformat(str(text).replace('Z', '+00:00')).timestamp()
    except (TypeError, ValueError): return None


class MoveOrigin:
    def __init__(self, p, pv):
        self.p, self.pv = p, pv          # the Provisioner of this pass and the provisioner module

    def records(self):
        r = self.p.state.get('moves')
        if not isinstance(r, dict):
            r = self.p.state['moves'] = {}
        return r

    def moving(self):
        return {r.get('name') for r in self.records().values() if isinstance(r, dict) and r.get('phase') in MOVING}

    # ------------------------------------------------------------ one pass

    def run(self):
        """One pass. The names of the instances in a move (handle() leaves their sessions alone). Never raises."""
        try:
            return self._run()
        except (self.pv.ApiError, self.pv.Fail, OSError, ValueError, subprocess.SubprocessError,
                http.client.HTTPException) as e:
            self.pv.log(f'aviso: mudancas: {self.pv.one_line(e, 160)}')
            return self.moving()

    def _run(self):
        pv = self.pv
        for mid, child in list(_CHILDREN.items()):
            if child.poll() is not None: _CHILDREN.pop(mid, None)
        recs = self.records()
        try:
            body = self.p.api.moves()
        except pv.ApiError as e:
            if e.status != 404:                  # 404: a Planou without the hosted move
                pv.log(f'aviso: mudancas: o Planou recusou a lista ({e.status} {e.code})')
            return self.moving()
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            return self.moving()
        listed = body.get('moves') if isinstance(body, dict) else None
        if not isinstance(listed, list): return self.moving()
        moves = {m['move_id']: m for m in listed
                 if isinstance(m, dict) and isinstance(m.get('move_id'), str) and mv.UUID_RE.fullmatch(m['move_id'])}
        now = int(time.time())
        for mid, m in moves.items():
            state, rec = m.get('state'), recs.get(mid)
            if state in ENDED:
                self.end_request(mid, state, rec, m)
                self.release(mid, state, m.get('detail'))
            elif state in SENT and isinstance(rec, dict) and rec.get('phase') in MOVING:
                rec['phase'] = 'sent'
                self.hold(rec)
            elif state == 'done' and isinstance(rec, dict) and rec.get('phase') not in ('done', 'released'):
                rec.update(phase='done', ended=now)
                pv.log(f'{rec.get("name")}: mudanca {mid} concluida no outro computador; o runner fica parado aqui')
        for mid, rec in list(recs.items()):
            if not isinstance(rec, dict): recs.pop(mid); continue
            if mid in moves: continue
            # gone from a valid list: ended more than 24 h ago, or Planou lost it. A move whose credential's time is
            # over is over on Planou too; only one that never reached Planou whole turns the runner back on.
            until = rec.get('until') or 0
            if rec.get('phase') in ('exporting', 'retry') and until and now > until:
                self.end_request(mid, 'expired', rec, None)
                self.release(mid, 'sumiu da lista', None)
            elif rec.get('phase') in ('waiting', 'sent', 'refused') and (not until or now > until):
                if rec.get('phase') != 'sent': self.end_request(mid, 'expired', rec, None)
                rec.update(phase='done' if rec.get('phase') == 'sent' else 'released', ended=rec.get('ended') or now)
            if rec.get('ended') and now - rec['ended'] > KEEP_S: recs.pop(mid, None)
        active = sorted((m for m in moves.values() if m.get('state') in SENDING),
                        key=lambda m: (parse_time(m.get('confirmed_at')) or 0, m['move_id']))
        current = next((m for m in active if (recs.get(m['move_id']) or {}).get('phase') in ('exporting', 'retry')), None)
        if current is None:
            current = next((m for m in active if (recs.get(m['move_id']) or {}).get('phase') != 'refused'), None)
        if current is not None: self.send(current)
        return self.moving()

    # ------------------------------------------------------------ sending

    def instance_of(self, m):
        pv = self.pv
        aid, name = m.get('agent_id'), m.get('name')
        for n, a in pv.own_instances():
            if a == aid: return n
        if isinstance(name, str) and pv.NAME_RE.fullmatch(name) and \
                os.path.isfile(os.path.join(pv.instance_root(name), 'config', 'config.json')):
            return name
        return None

    def send(self, m):
        pv, mid = self.pv, m['move_id']
        recs = self.records()
        rec = recs.get(mid)
        if isinstance(rec, dict) and rec.get('phase') == 'refused': return
        name = rec.get('name') if isinstance(rec, dict) else self.instance_of(m)
        if not name:
            recs[mid] = {'name': None, 'phase': 'refused', 'ended': int(time.time())}
            return self.tell_failed(mid, recs[mid], NO_INSTANCE)
        if mv.public_key_of(m.get('public_key')) is None:
            pv.log(f'aviso: mudanca {mid}: o Planou listou uma chave publica fora do formato; espero')
            return
        if not isinstance(rec, dict):
            rec = recs[mid] = {'name': name, 'phase': 'waiting', 'seen_at': int(time.time()), 'attempts': 0}
        until = parse_time(m.get('credential_expires_at'))
        if until: rec['until'] = int(until)
        phase = rec.get('phase')
        if phase in ('exporting', 'retry') and os.path.isdir(mv.upload_dir(mid)):
            self.hold(rec)                       # the export is past stop_runner: a runner turned on meanwhile stops
        if self.alive(mid, rec): return          # the export goes on
        if phase == 'exporting':
            res = pv.read_json(mv.upload_result(mid), {})
            res = res if isinstance(res, dict) and (res.get('at') or 0) >= (rec.get('started_at') or 0) else {}
            code, why = res.get('code'), pv.one_line(res.get('message') or 'o envio parou sem resultado', 200)
            rec['ended_at'] = int(time.time())
            if code == 0:
                rec['phase'] = 'sent'
                pv.log(f'{name}: mudanca {mid}: pacote enviado ao Planou')
                return
            rec['phase'] = 'retry'
            rec['last'], rec['last_code'] = why, code
            if code != 8: rec['attempts'] = int(rec.get('attempts') or 0) + 1
            pv.log(f'aviso: {name}: mudanca {mid}: o envio parou ({code if code is not None else "sem resultado"}: {why})')
            if rec['attempts'] >= MAX_ATTEMPTS:
                return self.tell_failed(mid, rec, f'o envio parou {rec["attempts"]} vezes; a última: {why}')
            return
        if phase == 'retry':
            if rec.get('told_failed') or pv.since(rec.get('ended_at')) < RETRY_S: return
            sem = bool(rec.get('sem_passagem'))
            if not sem and rec.get('last_code') == 8:
                # the export found no fresh handoff (its check and this stat can disagree): once the wait is over,
                # never again without --sem-passagem, or the move would go round until it expires
                if pv.since(self.wait_start(rec, m)) >= HANDOFF_WAIT_S: sem = True
                elif not self.handoff_fresh(name): return
            return self.launch(m, rec, sem)
        if phase != 'waiting': return
        if self.handoff_fresh(name): return self.launch(m, rec, False)
        if pv.since(self.wait_start(rec, m)) < HANDOFF_WAIT_S:
            if not rec.get('told_wait'):
                rec['told_wait'] = True
                pv.log(f'{name}: mudanca {mid} confirmada; espero a passagem (data/handoff.md) antes de exportar')
            return
        self.launch(m, rec, True)

    @staticmethod
    def wait_start(rec, m):
        return min([x for x in (rec.get('seen_at'), parse_time(m.get('confirmed_at'))) if x] or [time.time()])

    def handoff_fresh(self, name):
        try: st = os.stat(os.path.join(self.pv.instance_root(name), 'data', 'handoff.md'))
        except OSError: return False
        return st.st_size > 0 and time.time() - st.st_mtime <= HANDOFF_MAX_H * 3600

    def launch(self, m, rec, sem_passagem):
        pv, mid, name = self.pv, m['move_id'], rec['name']
        if 'runner_was_up' not in rec:
            rec['runner_was_up'] = bool(pv.runner_alive(name))
            rec['mark_before'] = os.path.exists(os.path.join(pv.instance_root(name), 'cache', 'runner', 'runner.stopped'))
        try: os.remove(mv.upload_result(mid))
        except OSError: pass
        argv = [sys.executable, os.path.join(pv.SCRIPTS, 'agent.py'), name, '--export', '--to-key', m['public_key'],
                '--upload', mid] + (['--sem-passagem'] if sem_passagem else [])
        if os.environ.get('INVOCATION_ID') and shutil.which('systemd-run'):
            # a scope of its own: a restart of the service (the exit 75 of a new version) never kills the export
            argv = ['systemd-run', '--user', '--scope', '--quiet', '--collect', f'--unit=agent-move-{mid[:8]}-{int(time.time())}'] + argv
        logdir = pv.prov_dir('data', 'moves')
        os.makedirs(logdir, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(logdir, f'{mid}.log'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        rec.update(phase='exporting', started_at=time.time(), sem_passagem=bool(sem_passagem))
        self.p.save_state()                      # before the export stops the runner: a crash right after still knows
        try:
            child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT,
                                     start_new_session=True, env=dict(os.environ, RUNNER_STOP_NOTICE='0'))
        except OSError as e:
            rec.update(phase='retry', ended_at=int(time.time()), last=e.__class__.__name__)
            pv.log(f'aviso: {name}: mudanca {mid}: o export nao rodou ({e.__class__.__name__})')
            return
        finally:
            os.close(fd)
        _CHILDREN[mid] = child
        rec['pid'] = child.pid
        pv.log(f'{name}: mudanca {mid}: exportando e enviando ao Planou'
               + (' (sem passagem nova: data/handoff.md nao veio a tempo)' if sem_passagem else '')
               + (f' (tentativa {rec["attempts"] + 1})' if rec.get('attempts') else ''))

    def tell_failed(self, mid, rec, why):
        pv = self.pv
        if rec.get('told_failed'): return
        try:
            pv_api = self.p.api
            pv_api.move_failed(mid, pv.one_line(why, 250))
        except pv.ApiError as e:
            # move_changed: a cancel or a restore won the race; the list says what happened on the next pass
            pv.log(f'aviso: mudanca {mid}: o Planou nao registrou a falha ({e.status} {e.code})')
            if e.status != 409: return
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            return                               # tried again on the next pass
        rec['told_failed'] = True
        pv.log(f'{rec.get("name") or mid}: mudanca {mid} falhou aqui: {pv.one_line(why, 200)}')

    def hold(self, rec):
        """The package is on Planou: the runner stays stopped until the move ends (two runners must never be)."""
        pv, name = self.pv, rec.get('name')
        if not name or not pv.runner_alive(name): return
        try:
            subprocess.run(['bash', self.p.cfg['runner'], name, 'stop'], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=120, env=dict(os.environ, RUNNER_STOP_NOTICE='0'))
            pv.log(f'aviso: {name}: o runner voltou no meio da mudanca; parado de novo')
        except (OSError, subprocess.SubprocessError) as e:
            pv.log(f'aviso: {name}: o runner voltou no meio da mudanca e nao parou ({e.__class__.__name__})')

    # ------------------------------------------------------------ is the export running

    @staticmethod
    def export_pid(mid, rec):
        """The pid of this move's export when it is still alive (its command line has --upload and the move), or None.
        Covers the moment between the launch and the export's lock."""
        pid = rec.get('pid') if isinstance(rec, dict) else None
        try:
            with open(f'/proc/{int(pid)}/cmdline', 'rb') as f: argv = f.read().split(b'\0')
        except (OSError, ValueError, TypeError):
            return None
        return int(pid) if b'--upload' in argv and mid.encode() in argv else None

    def alive(self, mid, rec):
        return mv.upload_running(mid) or self.export_pid(mid, rec) is not None

    # ------------------------------------------------------------ the move did not happen

    def stop_child(self, mid, rec):
        pid = self.export_pid(mid, rec)
        if pid is None: return
        try: os.killpg(pid, signal.SIGTERM)
        except OSError: return
        for _ in range(60):
            if not self.alive(mid, rec): break
            time.sleep(0.25)
        child = _CHILDREN.pop(mid, None)
        if child is not None:
            try: child.wait(timeout=5)
            except subprocess.TimeoutExpired: pass

    def end_request(self, mid, state, rec, m):
        """Marks the runner's note of this move (cache/planou/move-requested.json) as ended, so its queue holds nothing
        anymore and its next heavy tick says so. Only the note of this move; idempotent (Planou lists an ended move 24 h)."""
        pv = self.pv
        name = rec.get('name') if isinstance(rec, dict) else None
        if not name and isinstance(m, dict): name = self.instance_of(m)
        if not name: return
        path = os.path.join(pv.instance_root(name), 'cache', 'planou', 'move-requested.json')
        note = pv.read_json(path, None)
        if not isinstance(note, dict) or note.get('move_id') != mid or note.get('ended'): return
        try:
            pv.write_atomic(path, json.dumps({**note, 'ended': state}, ensure_ascii=False, indent=1) + '\n')
        except OSError as e:
            pv.log(f'aviso: {name}: mudanca {mid}: nao consegui marcar o fim para o runner ({e.__class__.__name__})')

    def release(self, mid, state, detail):
        pv = self.pv
        rec = self.records().get(mid)
        if not isinstance(rec, dict) or rec.get('phase') in ('released', 'done'): return
        now = int(time.time())
        if rec.get('phase') in ('waiting', 'refused') or 'runner_was_up' not in rec:
            rec.update(phase='released', ended=now)            # nothing was stopped here
            return
        name = rec['name']
        self.stop_child(mid, rec)
        shutil.rmtree(mv.upload_dir(mid), ignore_errors=True)
        for f in (mv.upload_result(mid), mv.upload_lock(mid)):
            try: os.remove(f)
            except OSError: pass
        root = pv.instance_root(name)
        moved = os.path.join(root, 'data', 'moved.json')
        m = pv.read_json(moved, {})
        if isinstance(m, dict) and m.get('move_id') == mid:
            try: os.remove(moved)
            except OSError: pass
        if not rec.get('mark_before'):
            try: os.remove(os.path.join(root, 'cache', 'runner', 'runner.stopped'))
            except OSError: pass
        how = 'o runner nao estava ligado antes'
        if rec.get('runner_was_up'):
            # an export that ended before stopping it (instance, key, handoff, a drive: exits 1, 2, 8, 9) left it up
            how = 'o runner segue ligado' if pv.runner_alive(name) else self.relaunch(name)
        rec.update(phase='released', ended=now)
        pv.log(f'{name}: mudanca {mid} terminou sem ir ({state}'
               + (f': {pv.one_line(detail, 160)}' if detail else '') + f'); o funcionario segue aqui: {how}')

    def relaunch(self, name):
        pv = self.pv
        if pv.session_held(name):
            try:
                os.makedirs(pv.team_dir(), exist_ok=True)
                pv.write_atomic(os.path.join(pv.team_dir(), f'{name}.restart'), RESTART_WHY + '\n', 0o644)
                return 'a janela do funcionario abre a sessao de novo e liga o runner'
            except OSError as e:
                return f'nao consegui avisar a janela ({e.__class__.__name__}): religue o runner pela sessao'
        return 'sem sessao aberta: o runner liga quando a sessao do funcionario abrir'
