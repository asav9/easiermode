# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Progress journal and resume: where did a run stop, and what has to run next.

Every `easiermode recon` / `easiermode post` run appends one line per event to <work>/easiermode_progress.log:

    2026-12-07 15:00:01  START  recon    steps=11111111 engine=easymode job=12345 host=compute1
    2026-12-07 15:00:02  START  steps    11110000
    2026-12-07 15:40:10  DONE   steps    11110000
    2026-12-07 15:40:11  START  axis
    ...
    2026-12-07 16:02:00  STOP   ma       code=130 (time limit, scancel or Ctrl+C)

START without a later DONE/FAIL/STOP means the process was killed (for example SIGKILL at the Slurm time
limit). STOP means it was interrupted (SIGTERM from Slurm, scancel, Ctrl+C). FAIL means a real error: resume
then refuses to continue on its own, because running it again would fail the same way.

The pipeline runs these items in order; starting an item makes it and every later item "not done":

    step1 step2 step3 step4 axis step5 ma step6 step7 step8 post

`easiermode resume` finds the first item that is not done and runs from there (with the values in
easiermode.yaml). The rules, from tested behaviour of the tools:
- steps 1-4: easymode/WarpTools reuse finished movies; AreTomo3 skips aligned tilt series -> rerun from there.
- axis (180-degree check): run the check alone, then steps 5-8.
- step 5: steps 5-8 (MissAlignment, if on, starts fresh, which is right: it needs the new import).
- ma: steps 6-8 only (MissAlignment resumes after its last finished iteration; step 5 must NOT run again).
- steps 6-8: steps 6-8 again (short; with MissAlignment on, its result is copied in again first).
- post: validate + denoise + segment again (`easiermode post`).
"""

import datetime
import os
import signal
import socket

JOURNAL = 'easiermode_progress.log'
ORDER = ['step1', 'step2', 'step3', 'step4', 'axis', 'step5', 'ma', 'step6', 'step7', 'step8', 'post']
INTERRUPT_CODES = (130, 143)          # Ctrl+C, SIGTERM


def journal_path(work):
    return os.path.join(work, JOURNAL)


def record(work, event, phase, detail=''):
    """Append one event line. Never raises (a full disk must not hide the real error)."""
    line = '%s  %-5s  %-7s  %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), event, phase, detail)
    try:
        with open(journal_path(work), 'a') as fh:
            fh.write(line.rstrip() + '\n')
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass


def where():
    return 'job=%s host=%s' % (os.environ.get('SLURM_JOB_ID', 'none'), socket.gethostname())


def phase(work, name, fn, detail=''):
    """Run fn() as one journal phase: START, then DONE / FAIL code / STOP. Returns fn's exit code."""
    record(work, 'START', name, detail)
    try:
        rc = fn()
    except KeyboardInterrupt:
        record(work, 'STOP', name, (detail + ' ' if detail else '') + 'code=130 (interrupted)')
        raise
    if rc == 0:
        record(work, 'DONE', name, detail)
    elif rc in INTERRUPT_CODES:
        record(work, 'STOP', name, (detail + ' ' if detail else '') + 'code=%d (interrupted)' % rc)
    else:
        record(work, 'FAIL', name, (detail + ' ' if detail else '') + 'code=%s' % rc)
    return rc


def _sigterm(signum, frame):
    raise KeyboardInterrupt


def catch_sigterm():
    """Slurm sends SIGTERM at the time limit (and on scancel) before SIGKILL: turn it into the same clean stop
    as Ctrl+C, so the journal gets a STOP line and the run lock is removed."""
    try:
        signal.signal(signal.SIGTERM, _sigterm)
    except (ValueError, OSError):      # not in the main thread
        pass


def read(work):
    """List of (time, event, phase, detail)."""
    out = []
    try:
        with open(journal_path(work)) as fh:
            for line in fh:
                parts = line.rstrip('\n').split(None, 4)
                if len(parts) >= 4:
                    out.append((parts[0] + ' ' + parts[1], parts[2], parts[3], parts[4] if len(parts) > 4 else ''))
    except OSError:
        pass
    return out


def _items(name, detail):
    """Journal phase -> pipeline items it covers."""
    if name == 'steps':
        bits = (detail.split() or [''])[0]
        return ['step%d' % (i + 1) for i, b in enumerate(bits[:8]) if b == '1']
    if name in ORDER:
        return [name]
    return []


def state(entries):
    """Replay the journal. Returns (done set, last closing event or None, open phase or None, engine)."""
    done = set()
    last_close = None
    open_phase = None
    engine = 'easymode'
    for t, ev, name, detail in entries:
        if name == 'recon' and ev == 'FAIL':
            open_phase = None
            last_close = (ev, name, detail)
            continue
        if name == 'recon' and ev == 'START':
            for word in detail.split():
                if word.startswith('engine='):
                    engine = word.split('=', 1)[1]
                if word.startswith('steps='):
                    bits = word.split('=', 1)[1]
                    first = bits.find('1')
                    if first > 0:               # steps before the first requested one count as done
                        for i in range(first):
                            done.add('step%d' % (i + 1))
            continue
        items = _items(name, detail)
        if not items:
            continue
        if ev == 'START':
            first = min(ORDER.index(i) for i in items)
            for later in ORDER[first:]:
                done.discard(later)
            open_phase = (name, detail)
        elif ev == 'DONE':
            done.update(items)
            open_phase = None
            last_close = (ev, name, detail)
        elif ev in ('FAIL', 'STOP'):
            open_phase = None
            last_close = (ev, name, detail)
    return done, last_close, open_phase, engine


def plan(cfg, entries=None, force=False):
    """Decide the next run. Returns dict: action (nothing|recon|axis+recon|post|refuse|none),
    steps, reason, engine, first (first item not done)."""
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    entries = read(work) if entries is None else entries
    if not any(n == 'recon' for _, _, n, _ in entries):
        return {'action': 'none', 'steps': None, 'engine': 'easymode', 'first': None,
                'reason': 'no easiermode recon run is recorded in %s: start one with easiermode recon' % JOURNAL}
    done, last_close, open_phase, engine = state(entries)
    ma_on = str((cfg.get('missalignment') or {}).get('mode', 'off')).strip().lower() not in ('off', 'false', 'none', '')
    axis_on = str((cfg.get('recon') or {}).get('fix_axis180', True)).strip().lower() in ('true', 'yes', 'on', '1')
    needed = [i for i in ORDER if (i != 'ma' or ma_on) and (i != 'axis' or axis_on)]
    todo = [i for i in needed if i not in done]
    res = {'engine': engine, 'first': todo[0] if todo else None}
    if not force and open_phase is None and last_close and last_close[0] == 'FAIL':
        res.update(action='refuse', steps=None,
                   reason='the last run FAILED in %s (%s): that is an error, not a time limit. Read the log, fix '
                          'the cause, then run easiermode resume --force' % (last_close[1], last_close[2]))
        return res
    if not todo:
        res.update(action='nothing', steps=None, reason='everything is done (%s)' % ', '.join(needed))
        return res
    first = todo[0]
    if first.startswith('step') and int(first[4:]) <= 4:
        k = int(first[4:])
        res.update(action='recon', steps='0' * (k - 1) + '1' * (9 - k),
                   reason='%s is not finished: run from step %d (finished movies and alignments are reused)'
                          % (first, k))
    elif first == 'axis':
        res.update(action='axis+recon', steps='00001111',
                   reason='the 180-degree axis check after AreTomo3 is not finished: run it, then steps 5-8')
    elif first == 'step5':
        res.update(action='recon', steps='00001111', reason='step 5 (import alignments) is not finished: steps 5-8')
    elif first == 'ma':
        res.update(action='recon', steps='00000111',
                   reason='MissAlignment is not finished: steps 6-8 (MissAlignment resumes after its last '
                          'finished iteration; step 5 is not run again)')
    elif first in ('step6', 'step7', 'step8'):
        res.update(action='recon', steps='00000111', reason='%s is not finished: steps 6-8 again (short)' % first)
    else:
        res.update(action='post', steps=None, reason='tomograms are done; validate/denoise/segment is not finished')
    return res


def run_resume(cfg, apply=False, force=False, show=12):
    """easiermode resume: read the journal, say where the last run stopped, and continue from there."""
    from .common import Log
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    log.header('resume', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work)
    entries = read(work)
    log('')
    log('Progress journal %s (last %d of %d lines):' % (JOURNAL, min(show, len(entries)), len(entries)))
    for t, ev, name, detail in entries[-show:]:
        log('    %s  %-5s  %-7s  %s' % (t, ev, name, detail))
    if not entries:
        log('    (empty)')
    p = plan(cfg, entries)
    if p['action'] == 'refuse' and force:
        log('')
        log('--force: the earlier failure is ignored (you fixed its cause)')
        p = plan(cfg, entries, force=True)
    log('')
    log('Decision: %s' % p['reason'])
    if p['action'] in ('none', 'refuse'):
        log('RESULT: nothing was run.')
        return 1
    if p['action'] == 'nothing':
        log('RESULT: nothing to do.')
        return 0
    if p['action'] == 'post':
        cmd = 'easiermode post --config %s --apply' % cfg.get('_path', '<easiermode.yaml>')
    elif p['action'] == 'axis+recon':
        cmd = ('easiermode axis --config <cfg> --apply, then easiermode recon --config <cfg> --steps %s --apply'
               ).replace('<cfg>', cfg.get('_path', '<easiermode.yaml>')) % p['steps']
    else:
        cmd = 'easiermode recon --config %s --steps %s --engine %s --apply' % (
            cfg.get('_path', '<easiermode.yaml>'), p['steps'], p['engine'])
    log('Next     : %s' % cmd)
    if not apply:
        log('RESULT: dry-run. Nothing was run. Re-run with --apply to continue.')
        return 0
    log('')
    from .recon import run_recon
    if p['action'] == 'post':
        from .post import run_post
        return run_post(cfg, apply=True)
    if p['action'] == 'axis+recon':
        from .axis import auto_fix
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        axis = float((cfg.get('acquisition') or {}).get('tilt_axis'))
        rc = phase(work, 'axis', lambda: auto_fix(work, axis, 2.0, stamp, print) or 0)
        if rc:
            return rc
    return run_recon(cfg, apply=True, steps=p['steps'], engine=p['engine'])
