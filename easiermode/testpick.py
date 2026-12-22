# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode picktest: choose a small test set of tilt series (default 2) for a first run.

The pick is made so that a test says something about the whole dataset:
- only tilt series that can really be processed: at least `min_tilts` tilts and every movie frame found;
- every picked tilt series has its own TS number (never two series of the same TS_<n>);
- when the dataset mixes TS numbers of different digit counts (TS_1 ... TS_22), the picks come from the
  smallest and the largest digit count, so the test also covers the padded names (TS_1 -> TS_01).

The pick looks random but is stable: the same dataset gives the same pick every time (so a dry-run and the real
run agree), until you give another --seed.

The result is a plain text file, one tilt-series name per line: the keep list of `easiermode run --keep` / the
"Keep list" field of the GUI. Nothing is read from the raw data except the mdoc files and the file names.
"""

import hashlib
import os
import random

from . import link
from .common import is_under, to_float

DEFAULT_N = 2


def ts_number(name):
    """The TS number of a tilt-series name (TS_12_ts_003 -> 12), or None."""
    m = link.TS_NUM_RE.search(name)
    return int(m.group(1)) if m else None


def ts_width(name):
    """Digit count of the TS number as written (TS_7 -> 1, TS_12 -> 2); 0 when the name has none."""
    m = link.TS_NUM_RE.search(name)
    return len(m.group(1)) if m else 0


def default_seed(names):
    """A seed made from the names themselves: the same dataset always gives the same pick."""
    return int(hashlib.sha1('\n'.join(sorted(names)).encode()).hexdigest()[:8], 16)


def default_keep_path(work, n=DEFAULT_N):
    """<work>.keep_2ts.txt: next to the working folder (the working folder itself must stay new and empty)."""
    return os.path.abspath(os.path.expanduser(work)).rstrip('/') + '.keep_%dts.txt' % n


def width_order(widths):
    """The order in which digit counts are visited: smallest, largest, then the ones in between."""
    ws = sorted(widths)
    if len(ws) <= 2:
        return ws
    return [ws[0], ws[-1]] + ws[1:-1]


def scan_candidates(src):
    """(names, paths, file_index, n_dropped_duplicates) of the tilt-series mdocs under src (one walk)."""
    mdocs, index, _ = link.scan_source(src)
    paths = {}
    dup = set()
    for p in mdocs:
        base = os.path.basename(p)
        if not link.classify_mdoc(base)[0]:
            continue
        name = base[:-len('.mrc.mdoc')]
        if name in paths:
            dup.add(name)
        paths[name] = p
    for name in dup:                           # the same name in two folders: link refuses it, so do not pick it
        del paths[name]
    return sorted(paths), paths, index, len(dup)


def check_series(path, index, min_tilts=link.MIN_TILTS):
    """(ok, n_tilts, why) for one mdoc: enough tilts, and every movie frame found exactly once."""
    try:
        md = link.parse_mdoc(path)
    except OSError as e:
        return False, 0, 'cannot read the mdoc (%s)' % e
    secs = md['sections']
    tilts = [t for t in (to_float(s.get('TiltAngle')) for s in secs) if t is not None]
    if len(tilts) < min_tilts:
        return False, len(tilts), 'only %d tilts (needs %d)' % (len(tilts), min_tilts)
    refs = [link.frame_basename(s['SubFramePath']) for s in secs if s.get('SubFramePath')]
    if not refs:
        return False, len(tilts), 'the mdoc names no movie frames'
    missing = [b for b in refs if b not in index]
    if missing:
        return False, len(tilts), '%d movie frame(s) not found (e.g. %s)' % (len(missing), missing[0])
    if any(len(index[b]) > 1 for b in refs):
        return False, len(tilts), 'a movie frame name occurs in more than one folder'
    return True, len(tilts), ''


def pick_test_series(src, n=DEFAULT_N, seed=None, min_tilts=link.MIN_TILTS):
    """Pick n tilt series from src. Returns a dict:
    names (sorted by TS number), info {name: (TS number, tilts)}, total (tilt series found), skipped
    {name: why} (checked and refused), seed, widths (digit counts present), notes (list of lines)."""
    names, paths, index, n_dup = scan_candidates(src)
    notes = []
    if n_dup:
        notes.append('%d tilt-series name(s) occur in more than one folder and are not used' % n_dup)
    if seed is None:
        seed = default_seed(names)
    rng = random.Random(seed)
    queues = {}
    for nm in names:
        queues.setdefault(ts_width(nm), []).append(nm)
    for q in queues.values():
        rng.shuffle(q)
    order = width_order(queues)
    picked, info, skipped, used = [], {}, {}, set()
    while len(picked) < n and any(queues.values()):
        progressed = False
        for w in order:
            if len(picked) >= n:
                break
            q = queues[w]
            while q:
                nm = q.pop()
                num = ts_number(nm)
                if num is not None and num in used:
                    continue                                   # one tilt series per TS number
                ok, ntilts, why = check_series(paths[nm], index, min_tilts)
                if not ok:
                    skipped[nm] = why
                    continue
                picked.append(nm)
                info[nm] = (num, ntilts)
                if num is not None:
                    used.add(num)
                progressed = True
                break
        if not progressed:
            break
    picked.sort(key=lambda x: (ts_number(x) is None, ts_number(x) or 0, x))
    widths = sorted(queues)
    got = {ts_width(x) for x in picked}
    if len(widths) > 1 and len(got) > 1:
        notes.append('the dataset mixes TS numbers of %s digits; the test covers %s (tests the name padding, '
                     'TS_1 -> TS_01)' % (' and '.join(str(w) for w in widths if w), ' and '.join(
                         str(w) for w in sorted(got) if w)))
    elif len(widths) > 1:
        notes.append('the dataset mixes TS numbers of different digit counts, but only one could be picked')
    if len(picked) < n:
        notes.append('only %d of the %d wanted tilt series could be picked' % (len(picked), n))
    return {'names': picked, 'info': info, 'total': len(names), 'skipped': skipped, 'seed': seed,
            'widths': widths, 'notes': notes}


def write_keep_list(names, path):
    """One name per line. Returns the absolute path."""
    path = os.path.abspath(os.path.expanduser(path))
    with open(path, 'w') as fh:
        fh.write('\n'.join(names) + '\n')
    return path


def run_pick(src, work=None, out=None, n=DEFAULT_N, seed=None, apply=False, min_tilts=link.MIN_TILTS):
    """easiermode picktest. Dry-run: shows the pick and the file it would write. --apply writes the keep list."""
    src = os.path.abspath(os.path.expanduser(src))
    print('== easiermode picktest  (%s)' % ('APPLY' if apply else 'DRY-RUN'))
    print('   src    : %s' % src)
    if not os.path.isdir(src):
        print('ERROR: --src is not a folder: %s' % src)
        return 2
    if n < 1:
        print('ERROR: --n must be at least 1')
        return 2
    if not out and not work:
        print('ERROR: give --work <working folder> (the keep list goes next to it) or --out <file>')
        return 2
    out = os.path.abspath(os.path.expanduser(out)) if out else default_keep_path(work, n)
    if is_under(out, src):
        print('ERROR: the keep list must not be written inside the raw data (%s). Give another --out.' % src)
        return 2
    print('   out    : %s' % out)
    print('')
    print('[1] Scanning %s ...' % src)
    res = pick_test_series(src, n=n, seed=seed, min_tilts=min_tilts)
    print('    tilt series found: %d   seed: %s' % (res['total'], res['seed']))
    if not res['total']:
        print('ERROR: no tilt-series mdocs (*_ts_NNN.mrc.mdoc) under --src.')
        return 1
    for nm, why in sorted(res['skipped'].items()):
        print('    not usable: %s (%s)' % (nm, why))
    print('')
    print('[2] Test set (%d of %d wanted):' % (len(res['names']), n))
    for nm in res['names']:
        num, tilts = res['info'][nm]
        print('    %s   (TS number %s, %d tilts)' % (nm, num if num is not None else '-', tilts))
    for line in res['notes']:
        print('    note: %s' % line)
    if len(res['names']) < n:
        print('')
        print('ERROR: not enough usable tilt series for a test of %d. Nothing was written.' % n)
        return 1
    print('')
    if os.path.exists(out) and apply:
        print('    %s exists and is replaced.' % out)
    if not apply:
        print('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply to write the keep '
              'list; it is the same pick (use --seed <number> for another one).')
        print('Then:   easiermode run --src %s --work <work> ... --keep %s' % (src, out))
        return 0
    try:
        write_keep_list(res['names'], out)
    except OSError as e:
        print('ERROR: cannot write %s: %s' % (out, e))
        return 2
    print('RESULT: wrote %s' % out)
    print('Next:   easiermode run --src %s --work <work> ... --keep %s' % (src, out))
    return 0
