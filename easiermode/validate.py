# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode validate - per-tilt-series quality table after easiermode recon (logic from tomo_validate v1.1.0
and an earlier axis_check script).

Light work: reads the small XML/CSV/.aln text files Warp and AreTomo3 write, the link report and the
recon logs. It never opens a tomogram (the report links Warp's own PNG previews instead).

Per tilt series:
  link     : tilts in the mdoc, missing frames
  motion   : movie CTF fit resolution at ~0 deg and median for |tilt| <= 30, median frame motion, defocus
  align    : AreTomo3 .aln present, axis (ROT), thickness, global shift; Warp axis after import
  ts CTF   : Warp tilt-series CTFResolutionEstimate, used tilts
  recon    : tomogram and odd/even half maps present
Project level: 'AreTomo failed' / 'error running' counts in the logs, handedness correlation,
180-degree axis split, spread of the axis across TS.

Outputs in <work>/validation/: validation.csv (one row per TS), pass_list.txt (TS without flags),
report.html (table + Warp's central-slice PNG per TS), easiermode_validate.log.
"""

import csv
import glob
import html
import os
import re
import statistics
import xml.etree.ElementTree as ET

from .common import Log
from .link import read_report
from .recon import axis_groups, parse_hand, read_aln_rot
from .status import count_patterns

NUM = re.compile(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?')

DEFAULTS = {'max_ctf_res': 10.0, 'max_axis_spread': 2.0, 'min_hand_corr': 0.1, 'min_used_tilts': 31,
            'max_res_0deg': None, 'max_motion': None}

COLUMNS = ['tilt_series', 'mdoc_tilts', 'frames_missing', 'used_tilts', 'res_0deg', 'res_med_le30', 'motion_med',
           'defocus_med_um', 'aln', 'aretomo_axis', 'warp_axis', 'axis_dev', 'thickness_A', 'global_shift_px',
           'ts_ctf_res', 'tomogram', 'halfmaps', 'flags']


def _nums(text):
    return [float(x) for x in NUM.findall(text or '')]


def _med(v):
    v = [x for x in v if x is not None]
    return statistics.median(v) if v else None


def wrap180(d):
    return (d + 90.0) % 180.0 - 90.0


def read_ts_xml(path):
    """Warp tilt-series XML -> dict(angles, use, axis (median), movies, ctf_res)."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    out = {'ctf_res': None}
    try:
        out['ctf_res'] = float(root.attrib.get('CTFResolutionEstimate'))
    except (TypeError, ValueError):
        pass
    ch = {c.tag: (c.text or '') for c in root}
    out['angles'] = _nums(ch.get('Angles'))
    use = [x.strip().lower() in ('true', '1') for x in re.split(r'\s+', ch.get('UseTilt', '').strip()) if x.strip()]
    out['use'] = use if len(use) == len(out['angles']) else [True] * len(out['angles'])
    axes = _nums(ch.get('AxisAngle'))
    out['axis'] = _med(axes)
    out['movies'] = [x.strip() for x in re.split(r'[\r\n]+', ch.get('MoviePath', '')) if x.strip()]
    return out


def read_movie_xml(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return {}
    r = {}
    for k in ('CTFResolutionEstimate', 'MeanFrameMovement'):
        try:
            r[k] = float(root.attrib[k])
        except (KeyError, ValueError):
            pass
    for el in root.iter():
        if el.attrib.get('Name') == 'Defocus' and 'Value' in el.attrib:
            try:
                r['Defocus'] = float(el.attrib['Value'])
            except ValueError:
                pass
            break
    return r


def read_metrics(path):
    """Last row of AreTomo3 TiltSeries_Metrics.csv as a dict (numbers as float)."""
    try:
        with open(path) as fh:
            rows = list(csv.reader(fh))
    except OSError:
        return {}
    if len(rows) < 2:
        return {}
    out = {}
    for h, v in zip(rows[0], rows[-1]):
        try:
            out[h.strip()] = float(v)
        except ValueError:
            out[h.strip()] = v.strip()
    return out


def _stem(p):
    return re.sub(r'\.(tif|tiff|mrc|eer|xml)$', '', os.path.basename(p.replace('\\', '/')), flags=re.I)


def hand_from_logs(logs):
    """Last handedness correlation printed in the recon logs (newest log last)."""
    corr = None
    for p in logs:
        try:
            with open(p, errors='replace') as fh:
                c = parse_hand(fh.read())
        except OSError:
            continue
        if c is not None:
            corr = c
    return corr


def collect(work, tomo_apix=10.0):
    """One dict per tilt series (from the link report, else from the Warp XMLs)."""
    ts_dir = os.path.join(work, 'warp_tiltseries')
    fs_dir = os.path.join(work, 'warp_frameseries')
    rec_dir = os.path.join(ts_dir, 'reconstruction')
    report = read_report(work) or []
    link = {r['ts']: r for r in report if r.get('status') != 'SKIPPED'}
    skipped = {r['ts'] for r in report if r.get('status') == 'SKIPPED'}   # their XMLs are left from an older run
    names = sorted((set(link) | {_stem(x) for x in glob.glob(os.path.join(ts_dir, '*.xml'))}) - skipped)
    rec_files = set(os.listdir(rec_dir)) if os.path.isdir(rec_dir) else set()
    tag = '_%.2fApx.mrc' % tomo_apix
    rows = []
    for name in names:
        r = {'tilt_series': name}
        lr = link.get(name)
        if lr:
            r['mdoc_tilts'] = int(lr['n_tilts'])
            r['frames_missing'] = int(lr['frames_missing'])
        ts = read_ts_xml(os.path.join(ts_dir, name + '.xml'))
        if ts:
            r['used_tilts'] = sum(ts['use'])
            r['ts_ctf_res'] = ts['ctf_res']
            r['warp_axis'] = ts['axis']
            res, mot, dfs, angs = [], [], [], []
            for k, mp in enumerate(ts['movies']):
                if k < len(ts['use']) and not ts['use'][k]:
                    continue
                mx = read_movie_xml(os.path.join(fs_dir, _stem(mp) + '.xml'))
                res.append(mx.get('CTFResolutionEstimate'))
                mot.append(mx.get('MeanFrameMovement'))
                dfs.append(mx.get('Defocus'))
                angs.append(ts['angles'][k] if k < len(ts['angles']) else None)
            pairs = [(abs(a), x) for a, x in zip(angs, res) if a is not None and x is not None]
            if pairs:
                r['res_0deg'] = min(pairs)[1]
                r['res_med_le30'] = _med([x for a, x in pairs if a <= 30])
            r['_res_all'] = [x for x in res if x is not None]
            r['motion_med'] = _med(mot)
            r['defocus_med_um'] = _med(dfs)
        d = os.path.join(ts_dir, 'tiltstack', name)
        aln = os.path.join(d, name + '.aln')
        r['aln'] = 'yes' if os.path.isfile(aln) else 'no'
        r['aretomo_axis'] = read_aln_rot(aln)
        m = read_metrics(os.path.join(d, 'TiltSeries_Metrics.csv'))
        if isinstance(m.get('Thickness(Pix)'), float) and isinstance(m.get('Pix_Size(A)'), float):
            r['thickness_A'] = m['Thickness(Pix)'] * m['Pix_Size(A)']
        if isinstance(m.get('Global_Shift(Pix)'), float):
            r['global_shift_px'] = m['Global_Shift(Pix)']
        r['tomogram'] = 'yes' if (name + tag) in rec_files else 'no'
        r['halfmaps'] = 'yes' if all(os.path.isfile(os.path.join(rec_dir, h, name + tag)) for h in ('odd', 'even')) \
            else 'no'
        r['_png'] = os.path.join('..', 'warp_tiltseries', 'reconstruction', name + tag[:-4] + '.png') \
            if (name + tag[:-4] + '.png') in rec_files else None
        rows.append(r)
    return rows


def flag_rows(rows, axis, th):
    """Add 'flags' to each row; returns project-level notes."""
    notes = []
    axes = {r['tilt_series']: r['aretomo_axis'] for r in rows if r.get('aretomo_axis') is not None}
    near, flipped = axis_groups(axes, axis) if axes else ([], [])
    ref = _med([axes[t] for t in near])
    allres = [x for r in rows for x in r.get('_res_all', [])]
    # Warp reports the worst end of its fit range when a movie's CTF fit fails; when most movies sit at
    # that one value, the movie CTF numbers are not informative (seen: 58 of 82 movies at 6.6 A).
    worst = max(allres) if allres else None
    n_cap = sum(1 for x in allres if worst is not None and abs(x - worst) < 1e-3)
    saturated = len(allres) > 1 and n_cap > len(allres) / 2
    if saturated:
        notes.append('%d of %d movie CTF estimates are at the same worst value %.2f A (fit limit): movie CTF '
                     'numbers are not informative; use the tilt-series CTF' % (n_cap, len(allres), worst))
    for r in rows:
        f = []
        if r.get('frames_missing'):
            f.append('frames_missing')
        if r.get('ts_ctf_res') is None and r.get('used_tilts') is not None:
            f.append('no_ts_ctf')
        elif r.get('ts_ctf_res') is not None and r['ts_ctf_res'] > th['max_ctf_res']:
            f.append('ctf>%g' % th['max_ctf_res'])
        if r.get('used_tilts') is not None and r['used_tilts'] < th['min_used_tilts']:
            f.append('tilts<%d' % th['min_used_tilts'])
        if not saturated and th.get('max_res_0deg') and (r.get('res_0deg') or 0) > th['max_res_0deg']:
            f.append('ctf0>%g' % th['max_res_0deg'])
        if th.get('max_motion') and (r.get('motion_med') or 0) > th['max_motion']:
            f.append('motion>%g' % th['max_motion'])
        if r['aln'] == 'no':
            f.append('no_aln')
        if r['tilt_series'] in flipped:
            f.append('axis180')
        elif r.get('aretomo_axis') is not None and ref is not None:
            r['axis_dev'] = abs(wrap180(r['aretomo_axis'] - ref))
            if r['axis_dev'] > th['max_axis_spread']:
                f.append('axis_dev>%g' % th['max_axis_spread'])
        if r.get('warp_axis') is not None and r.get('aretomo_axis') is not None \
                and abs(wrap180(r['warp_axis'] - r['aretomo_axis'])) > 5:
            f.append('warp_axis_differs')
        if r['tomogram'] == 'no':
            f.append('no_tomogram')
        r['flags'] = ' '.join(f)
    # AreTomo3 reports ~10 px when it cannot find the sample edges; informative only (Warp uses the config
    # thickness for the tomogram), so this is a note, not a flag.
    thin = [r['tilt_series'] for r in rows if r.get('thickness_A') is not None and r['thickness_A'] < 500]
    if thin:
        notes.append('AreTomo3 thickness < 500 A for %d TS (measurement failed, not the real thickness; '
                     'the tomogram is not affected): %s' % (len(thin), ', '.join(thin)))
    if flipped:
        notes.append('180-degree axis split: %d TS near %g+180 (%s); check with axis_check / fix_axis180'
                     % (len(flipped), axis, ', '.join(flipped)))
    return notes


def _fmt(v):
    if isinstance(v, float):
        return '%.2f' % v
    return '' if v is None else str(v)


def write_html(path, rows, summary, project):
    cols = [c for c in COLUMNS if c != 'tilt_series']
    out = ['<!DOCTYPE html><html><head><meta charset="utf-8"><title>easiermode validation - %s</title>' % html.escape(project),
           '<style>body{font-family:sans-serif;margin:20px}table{border-collapse:collapse;font-size:13px}'
           'td,th{border:1px solid #ccc;padding:3px 6px;text-align:right}td:first-child{text-align:left}'
           'tr.flag{background:#fde8e8}img{width:260px;display:block}.s{white-space:pre;font-family:monospace}</style>'
           '</head><body><h2>easiermode validation - %s</h2><div class="s">%s</div>'
           % (html.escape(project), html.escape('\n'.join(summary)))]
    out.append('<table><tr><th>tilt series</th>%s<th>central slice (Warp)</th></tr>'
               % ''.join('<th>%s</th>' % c for c in cols))
    for r in rows:
        img = '<img src="%s">' % html.escape(r['_png']) if r.get('_png') else ''
        out.append('<tr%s><td>%s</td>%s<td>%s</td></tr>' % (
            ' class="flag"' if r['flags'] else '', html.escape(r['tilt_series']),
            ''.join('<td>%s</td>' % html.escape(_fmt(r.get(c))) for c in cols), img))
    out.append('</table></body></html>')
    with open(path, 'w') as fh:
        fh.write('\n'.join(out))


def run_validate(cfg, apply=False, show=40):
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    th = dict(DEFAULTS)
    th.update({k: v for k, v in (cfg.get('validation') or {}).items() if v is not None})
    acq = cfg.get('acquisition') or {}
    axis = float(acq['tilt_axis']) if acq.get('tilt_axis') is not None else None
    tomo_apix = float((cfg.get('recon') or {}).get('tomo_apix') or 10.0)
    out_dir = os.path.join(work, 'validation')

    log = Log()
    log.header('validate', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work, output=out_dir)
    if not os.path.isdir(os.path.join(work, 'warp_tiltseries')):
        log('ERROR: no warp_tiltseries/ in the work folder: run easiermode recon first')
        return 1

    rows = collect(work, tomo_apix)
    notes = flag_rows(rows, axis if axis is not None else 0.0, th)
    logs = sorted(glob.glob(os.path.join(work, 'easiermode_recon_*.log')) + glob.glob(os.path.join(work, '*.log')),
                  key=os.path.getmtime)
    logs = list(dict.fromkeys(logs))
    fails = dict.fromkeys(('AreTomo failed', 'error running', 'Failed to process'), 0)
    for p in logs:
        for k, v in count_patterns(p).items():
            fails[k] += v
    hand = hand_from_logs(logs)

    n = len(rows)
    n_pass = sum(1 for r in rows if not r['flags'])
    summary = ['tilt series: %d   pass: %d   flagged: %d' % (n, n_pass, n - n_pass),
               'thresholds: TS CTF <= %g A, used tilts >= %d, axis spread <= %g deg, |hand corr| >= %g'
               % (th['max_ctf_res'], th['min_used_tilts'], th['max_axis_spread'], th['min_hand_corr'])]
    for lab, key in (('TS CTF resolution (A)', 'ts_ctf_res'), ('movie CTF at ~0 deg (A)', 'res_0deg'),
                     ('used tilts', 'used_tilts'), ('AreTomo thickness (A)', 'thickness_A'),
                     ('median frame motion (A)', 'motion_med'), ('defocus (um)', 'defocus_med_um')):
        v = sorted(r[key] for r in rows if isinstance(r.get(key), (int, float)))
        if v:
            summary.append('%-26s median %8.2f   worst %8.2f   best %8.2f' % (
                lab, statistics.median(v), v[0] if key == 'used_tilts' else v[-1], v[-1] if key == 'used_tilts' else v[0]))
    summary.append('failure messages in logs: ' + ', '.join('%s %d' % kv for kv in fails.items()))
    if fails['AreTomo failed'] or fails['error running']:
        notes.append('failures in the logs: read them before trusting the output (AreTomo failed must be 0)')
    if hand is None:
        notes.append('no handedness correlation found in the logs')
    else:
        summary.append('handedness correlation: %.3f (%s)' % (hand, 'flipped by easymode' if hand < 0 else 'no flip'))
        if abs(hand) < th['min_hand_corr']:
            notes.append('|handedness correlation| %.3f < %g: hand is uncertain; check a tomogram with known '
                         'chirality or the 180-degree axis split' % (abs(hand), th['min_hand_corr']))
    for nt in notes:
        summary.append('NOTE: ' + nt)

    log('')
    for s in summary:
        log(s)
    counts = {}
    for r in rows:
        for f in r['flags'].split():
            counts[f] = counts.get(f, 0) + 1
    if counts:
        log('')
        log('flags:')
        for f, c in sorted(counts.items(), key=lambda x: -x[1]):
            log('    %-18s %d' % (f, c))
    log('')
    shown = ['tilt_series', 'used_tilts', 'ts_ctf_res', 'res_0deg', 'thickness_A', 'aretomo_axis', 'tomogram', 'flags']
    log('  '.join('%-13s' % c[:13] for c in shown))
    key = lambda r: (-len(r['flags'].split()), -(r.get('ts_ctf_res') or 0))
    for r in sorted(rows, key=key)[:show]:
        log('  '.join('%-13s' % _fmt(r.get(c)) for c in shown))
    if n > show:
        log('   ... %d more in validation.csv' % (n - show))

    if not apply:
        log('')
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply to write validation.csv, pass_list.txt '
            'and report.html in %s' % out_dir)
        return 0
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, 'validation.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow({c: (round(r[c], 3) if isinstance(r.get(c), float) else r.get(c, '')) for c in COLUMNS})
    with open(os.path.join(out_dir, 'pass_list.txt'), 'w') as fh:
        fh.write(''.join(r['tilt_series'] + '\n' for r in rows if not r['flags']))
    write_html(os.path.join(out_dir, 'report.html'), rows, log.lines[1:2] + summary, cfg['project'].get('name', work))
    log('')
    log('RESULT: wrote validation.csv, pass_list.txt (%d TS), report.html in %s' % (n_pass, out_dir))
    log.append_to(os.path.join(out_dir, 'easiermode_validate.log'))
    return 0
