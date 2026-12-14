# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode axis - tilt-axis check and the 180-degree fix (light work: small text files only).

AreTomo3 can pick the 180-degree direction for some tilt series even with a fixed axis:
part of the dataset is then mirrored and the Warp handedness correlation drops to ~0. This module
reads, per tilt series, the AreTomo axis (.aln ROT), the IMOD .xf rotation and the Warp XML AxisAngle,
groups them against acquisition.tilt_axis, and can rotate the 'flip' group back by 180 degrees
(tested on real data):

  .aln  ROT column set to the target axis
  .xf   all 6 numbers negated (= rotation by 180 degrees of matrix and shift)

in warp_tiltseries/tiltstack/<TS>/ (<TS>.aln, <TS>_Imod/*.xf) and warp_tiltseries/alignments/<TS>/*.xf.
Originals are copied first to <work>/alignments_before_axis180_<time>/. Warp only sees the change after
step 5 (ts_import_alignments) runs again, so the fix belongs between step 4 and step 5;
`easiermode recon` does it there automatically (recon.fix_axis180: true).
"""

import csv
import datetime
import glob
import math
import os
import re
import shutil
import statistics

from .common import Log

GROUPS = ('same', 'flip', 'other', 'no_aln')


def wrap180(d):
    """Angle difference folded to [-180, 180)."""
    return (d + 180.0) % 360.0 - 180.0


def aln_rot(path):
    """Median ROT of the global-alignment rows of an AreTomo .aln file, or None."""
    rots = []
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith('#'):
                    if 'Local Alignment' in line:
                        break
                    continue
                p = line.split()
                if len(p) >= 10:
                    try:
                        rots.append(float(p[1]))
                    except ValueError:
                        pass
    except OSError:
        return None
    return statistics.median(rots) if rots else None


def xf_angle(path):
    """Rotation (degrees) of the first row of an IMOD .xf file, or None."""
    try:
        with open(path) as fh:
            for line in fh:
                p = line.split()
                if len(p) == 6:
                    a11, _a12, a21, _a22 = map(float, p[:4])
                    return math.degrees(math.atan2(a21, a11))
    except (OSError, ValueError):
        return None
    return None


def xml_axis(path):
    """Mean AxisAngle of a Warp tilt-series XML, or None."""
    try:
        with open(path) as fh:
            m = re.search(r'<AxisAngle>([^<]*)</AxisAngle>', fh.read())
    except OSError:
        return None
    if not m:
        return None
    v = [float(x) for x in re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?', m.group(1))]
    return sum(v) / len(v) if v else None


def classify(rot, target, tol):
    if rot is None:
        return 'no_aln'
    d = abs(wrap180(rot - target))
    if d <= tol:
        return 'same'
    if abs(d - 180.0) <= tol:
        return 'flip'
    return 'other'


def ts_files(work, ts):
    """(aln path, list of .xf paths) for one tilt series."""
    tsd = os.path.join(work, 'warp_tiltseries', 'tiltstack', ts)
    xfs = sorted(glob.glob(os.path.join(tsd, ts + '_Imod', '*.xf')))
    xfs += sorted(glob.glob(os.path.join(work, 'warp_tiltseries', 'alignments', ts, '*.xf')))
    return os.path.join(tsd, ts + '.aln'), xfs


def scan(work, target, tol=2.0):
    """One row per tilt series that has a tiltstack folder. Reads only a few small text files per TS."""
    root = os.path.join(work, 'warp_tiltseries', 'tiltstack')
    try:
        names = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    except OSError:
        names = []
    rows = []
    for ts in names:
        aln, xfs = ts_files(work, ts)
        rot = aln_rot(aln)
        rows.append({'tilt_series': ts, 'aretomo_axis': rot, 'xf_angle': xf_angle(xfs[0]) if xfs else None,
                     'warp_xml_axis': xml_axis(os.path.join(work, 'warp_tiltseries', ts + '.xml')),
                     'group': classify(rot, target, tol), 'n_xf': len(xfs)})
    return rows


def fix_aln(path, target):
    """Set ROT of every global-alignment row to target. Returns rows changed."""
    out, n, local = [], 0, False
    with open(path) as fh:
        for line in fh:
            if line.startswith('#') and 'Local Alignment' in line:
                local = True
            s = line.strip()
            if not local and s and not s.startswith('#'):
                p = line.split()
                if len(p) >= 10:
                    try:
                        float(p[1])
                        p[1] = '%.4f' % target
                        line = ' '.join(p) + '\n'
                        n += 1
                    except ValueError:
                        pass
            out.append(line)
    with open(path, 'w') as fh:
        fh.writelines(out)
    return n


def fix_xf(path):
    """Negate all 6 numbers of every .xf row (180-degree rotation). Returns rows changed."""
    out, n = [], 0
    with open(path) as fh:
        for line in fh:
            p = line.split()
            if len(p) == 6:
                v = [-float(x) for x in p]
                line = '%12.7f%12.7f%12.7f%12.7f%12.3f%12.3f\n' % tuple(v)
                n += 1
            out.append(line)
    with open(path, 'w') as fh:
        fh.writelines(out)
    return n


def fix_flips(work, rows, target, stamp, say):
    """Rotate the 'flip' group by 180 degrees, originals backed up first. Returns list of fixed TS."""
    flips = [r for r in rows if r['group'] == 'flip']
    if not flips:
        return []
    bdir = os.path.join(work, 'alignments_before_axis180_%s' % stamp)
    fixed = []
    for r in flips:
        aln, xfs = ts_files(work, r['tilt_series'])
        for f in [aln] + xfs:
            dst = os.path.join(bdir, os.path.relpath(f, work))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(f, dst)
        na = fix_aln(aln, target)
        nx = [fix_xf(x) for x in xfs]
        say('    fixed %-20s aln rows %3d   xf files %d (rows %s)' % (r['tilt_series'], na, len(xfs),
                                                                     ', '.join(str(x) for x in nx)))
        fixed.append(r['tilt_series'])
    say('    originals backed up in %s' % bdir)
    return fixed


def _f(x, fmt='%.2f'):
    return fmt % x if isinstance(x, float) else ('-' if x is None else str(x))


def print_table(rows, target, say, show=None):
    say('    %-20s %9s %9s %9s  %s' % ('tilt series', 'AreTomo', 'xf', 'Warp XML', 'group'))
    for r in rows[:show] if show else rows:
        say('    %-20s %9s %9s %9s  %s' % (r['tilt_series'], _f(r['aretomo_axis']), _f(r['xf_angle']),
                                          _f(r['warp_xml_axis']), r['group']))
    if show and len(rows) > show:
        say('    ... (%d more; all rows in the CSV)' % (len(rows) - show))
    counts = {g: sum(1 for r in rows if r['group'] == g) for g in GROUPS}
    say('    target %s: same %d, flip (target+180) %d, other %d, no .aln %d'
        % (_f(target), counts['same'], counts['flip'], counts['other'], counts['no_aln']))
    return counts


def write_csv(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})


def auto_fix(work, target, tol, stamp, say):
    """Called by easiermode recon between step 4 and step 5. Returns 0, or 1 when 'other' TS need a look."""
    rows = scan(work, target, tol)
    if not rows:
        return 0
    say('')
    say('==== tilt-axis check (easiermode axis; between AreTomo3 and import) ====')
    counts = print_table(rows, target, say, show=0 if len(rows) <= 40 else 40)
    if counts['flip']:
        say('    %d TS have the axis at target+180 (would be mirrored): rotating them back' % counts['flip'])
        fix_flips(work, rows, target, stamp, say)
    if counts['other']:
        say('    WARNING: %d TS have an axis far from %s and from %s+180: %s. They are NOT changed; '
            'check them (wrong acquisition.tilt_axis, or a failed alignment).'
            % (counts['other'], _f(target), _f(target), ', '.join(r['tilt_series'] for r in rows
                                                                 if r['group'] == 'other')))
    return 0


def run_axis(cfg, apply=False, tol=2.0, show=40):
    """easiermode axis: report (dry-run) or fix (--apply) the 180-degree axis split."""
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    target = (cfg.get('acquisition') or {}).get('tilt_axis')
    out_csv = os.path.join(work, 'validation', 'axis_check.csv')
    log.header('axis', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work,
               csv=out_csv if apply else '(dry-run: no file written)')
    if target is None:
        log('ERROR: acquisition.tilt_axis is not set in the config.')
        return 2
    target = float(target)
    rows = scan(work, target, tol)
    if not rows:
        log('ERROR: no tilt series in %s (run easiermode recon through step 4 first).'
            % os.path.join(work, 'warp_tiltseries', 'tiltstack'))
        return 1
    log('')
    log('Tilt axis per tilt series (degrees; AreTomo = median .aln ROT, xf = IMOD rotation, '
        'Warp XML = AxisAngle after import; tolerance %.1f):' % tol)
    counts = print_table(rows, target, log, show)
    imported = [r for r in rows if r['warp_xml_axis'] is not None]
    mism = [r['tilt_series'] for r in imported if r['aretomo_axis'] is not None
            and abs(wrap180(r['warp_xml_axis'] - r['aretomo_axis'])) > tol]
    if mism:
        log('    Warp XML axis differs from AreTomo for %d TS (import older than the .aln, or MissAlignment '
            'refined it): %s' % (len(mism), ', '.join(mism[:10]) + (' ...' if len(mism) > 10 else '')))
    log('')
    if counts['other']:
        log('WARNING: %d TS are neither near %s nor near %s+180; they are never changed: %s'
            % (counts['other'], _f(target), _f(target),
               ', '.join(r['tilt_series'] for r in rows if r['group'] == 'other')))
    if not counts['flip']:
        log('RESULT: no 180-degree flips. Nothing to fix.')
        if apply:
            write_csv(out_csv, rows)
            log('table: %s' % out_csv)
        return 0
    flips = [r['tilt_series'] for r in rows if r['group'] == 'flip']
    log('Will rotate by 180 degrees (%d TS): %s' % (len(flips), ', '.join(flips)))
    log('    files: tiltstack/<TS>/<TS>.aln, tiltstack/<TS>/<TS>_Imod/*.xf, alignments/<TS>/*.xf '
        '(originals copied to alignments_before_axis180_<time>/ first)')
    if not apply:
        log('RESULT: dry-run. Nothing was changed. Re-run with --apply to fix.')
        return 0
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    fix_flips(work, rows, target, stamp, log)
    rows = scan(work, target, tol)
    write_csv(out_csv, rows)
    left = sum(1 for r in rows if r['group'] == 'flip')
    log('after the fix: flip group %d TS. table: %s' % (left, out_csv))
    log('RESULT: fixed. Warp has not seen the change yet: run easiermode recon --steps 00001111 --apply '
        '(import alignments again, then CTF, handedness, tomograms; MissAlignment too if it is on).')
    return 0 if left == 0 else 1
