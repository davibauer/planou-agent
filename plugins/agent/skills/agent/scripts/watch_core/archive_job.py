#!/usr/bin/env python3
"""Moves a recording to the archive folder, outside the tick (PLN0245). Started by recordings.arquiva_video as a
detached process that nobody waits for: the copy reads the whole .mp4 (gigabytes, often from one Windows drive to
another), and a read that stops answering there would hang whoever waited for it.

  python3 archive_job.py '<json>'    json: ts, src, dst, tam, workdir, novo_workdir, lock, err

Steps, all in this process: take the lock (a local file; a second job for the same recording leaves at once), rename
the ata_ folder to its final name, copy the video to <dst>.part, check the copy, rename it to <dst>, remove the source
and write video.txt in the ata_ folder. A failure goes to `err` (a local file the next tick reports and removes).

The source is only removed after it was read again, in this process, and matches the destination (PLN1297). `tam`, the
size the tick noted, is never a reason to remove anything: it only stops the job when the source no longer has that
size (the file is still growing). A destination that is already there counts only when it is byte for byte the source;
a smaller one (a partial copy left behind) is copied again, a larger one is left alone. In every refusal the source
stays where it is and the first line of `err` says why.
Standard library only.
"""
import fcntl, filecmp, json, os, shutil, sys


class Kept(RuntimeError):
    """The recording was not archived and the source was left untouched."""


def _sig(path):
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def _remove_source(src, dst):
    """The only place that removes the source: sizes read now, never the one that came in the job."""
    s, d = os.path.getsize(src), os.path.getsize(dst)
    if s != d:
        raise Kept(f'origem mantida: a gravação tem {s} bytes e a cópia no arquivo tem {d} bytes ({dst})')
    os.remove(src)


def _move(src, dst, tam):
    antes = _sig(src)
    if antes[0] != tam:
        raise Kept(f'origem mantida: a gravação mudou de tamanho depois do registro ({tam} para {antes[0]} bytes), '
                   'ainda pode estar gravando; nada foi copiado')
    if os.path.exists(dst):
        d = os.path.getsize(dst)
        if d > antes[0]:
            raise Kept(f'origem mantida: já existe no arquivo um vídeo maior ({d} bytes) que a gravação '
                       f'({antes[0]} bytes), e ele não foi trocado ({dst})')
        if d == antes[0] and filecmp.cmp(src, dst, shallow=False):
            if _sig(src) != antes:
                raise Kept('origem mantida: a gravação mudou durante a conferência com a cópia do arquivo')
            _remove_source(src, dst)
            return
        # smaller, or same size with other bytes: a partial copy left behind; copied again below
    part = dst + '.part'
    try:
        shutil.copy2(src, part)
        copiado, depois = os.path.getsize(part), _sig(src)
    except BaseException:
        _drop(part); raise
    if depois != antes or copiado != antes[0]:
        _drop(part)
        raise Kept(f'origem mantida: a gravação mudou durante a cópia ({antes[0]} bytes antes, {depois[0]} depois, '
                   f'{copiado} copiados); a cópia parcial foi descartada')
    os.replace(part, dst)
    _remove_source(src, dst)


def _drop(path):
    try: os.remove(path)
    except OSError: pass


def job(a):
    os.makedirs(os.path.dirname(a['lock']), exist_ok=True)
    lk = open(a['lock'], 'w')
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                                   # another job is moving this recording
    try:
        wd = a['workdir']
        if a.get('novo_workdir') and a['novo_workdir'] != wd and not os.path.exists(a['novo_workdir']):
            os.rename(wd, a['novo_workdir']); wd = a['novo_workdir']
        _move(a['src'], a['dst'], a['tam'])
        with open(os.path.join(wd, 'video.txt'), 'w') as f: f.write(a['dst'] + '\n')
        return 0
    except Exception as e:
        try:
            with open(a['err'], 'w', encoding='utf-8') as f: f.write(f'{e}\n' if isinstance(e, Kept) else f'{type(e).__name__}: {e}\n')
        except OSError:
            pass
        return 1
    finally:
        lk.close()


if __name__ == '__main__':
    sys.exit(job(json.loads(sys.argv[1])))
