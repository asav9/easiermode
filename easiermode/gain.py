# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode gain - convert the camera gain reference to MRC in the same orientation as the movies.

Why: Krios K3 movies are saved as raw counts (uint8 TIFF), so motion correction needs a gain
reference. The DigitalMicrograph reference (SuperCDSRef_*.dm4) can be stored flipped or rotated
relative to the TIFF frames written by SerialEM. Warp then needs --gain_flip_x / --gain_flip_y,
and a wrong guess leaves a detector pattern in every image.

What it does (CPU only, no GPU)
  1. Reads the gain reference (.dm4, .mrc or .tif).
  2. Sums all frames of N movies spread over the dataset -> raw mean image M (counts).
  3. Each orientation of the gain that keeps the image shape (none, flipx, flipy, rot180) is
     compared with M. A multiplicative gain is ~1/sensitivity and M is ~sensitivity, so for the
     right orientation the fine detail of M and of 1/gain must correlate, and M x gain must be
     flatter than M. Numbers printed per orientation:
       corr_bin2   : correlation of high-passed M with high-passed 1/gain, both binned 2x2 to the
                     counting pixel (DECIDES; the right one is clearly highest)
       corr_full   : same at super-resolution (all orientations share the K3 super-res pattern,
                     so this one is high for every orientation; shown for reference)
       col_left    : column pattern left after M x gain, relative to M alone (lower is better)
       row_left    : same for rows
  4. Dry-run (default): prints the table and the decision. Nothing is written.
     --apply: writes <work>/gain/gain.mrc (already in movie orientation, so no Warp flip flags are
     needed), gain_test.csv and a log, and sets acquisition.gain in easiermode.yaml if it is empty.

Check on a new detector: a short WarpTools motion correction with this gain.mrc and no flip flags should
show no detector pattern (Warp reads TIFF and MRC rows in the same order).
"""

import csv
import glob
import os
import re
import time

import numpy as np

from .common import Log

GAIN_DIR = 'gain'
GAIN_NAME = 'gain.mrc'
ORIENTATIONS = ('none', 'flipx', 'flipy', 'rot180')
REF_PATTERNS = ('*SuperCDSRef*.dm4', '*CDSRef*.dm4', '*CountRef*.dm4', '*Ref*.dm4', '*.gain', '*gain*.mrc')


def orient(a, o):
    """Return a view of a in orientation o. flipx = mirror left-right, flipy = mirror up-down."""
    if o == 'none':
        return a
    if o == 'flipx':
        return a[:, ::-1]
    if o == 'flipy':
        return a[::-1, :]
    if o == 'rot180':
        return a[::-1, ::-1]
    raise ValueError(o)


def read_image(path):
    """2D float32 array from .dm4/.dm3, .mrc or .tif."""
    low = path.lower()
    if low.endswith(('.dm4', '.dm3')):
        import ncempy.io.dm as dm
        with dm.fileDM(path) as f:
            a = f.getDataset(0)['data']
    elif low.endswith(('.mrc', '.gain', '.mrcs')):
        import mrcfile
        with mrcfile.open(path, permissive=True) as m:
            a = np.asarray(m.data)
    elif low.endswith(('.tif', '.tiff')):
        import tifffile
        a = tifffile.imread(path)
    else:
        raise ValueError('unknown gain file type: %s' % path)
    a = np.asarray(a, dtype=np.float32)
    if a.ndim == 3 and a.shape[0] == 1:
        a = a[0]
    if a.ndim != 2:
        raise ValueError('gain reference is not a 2D image: shape %s' % (a.shape,))
    return a


def _not_a_gain(path):
    """True for images that only match a pattern by name, such as a SerialEM montage called full_again.mrc:
    SerialEM writes an .mdoc next to every image it acquires (never next to a gain reference), and a gain
    reference .mrc holds one image (a montage or stack holds many). Only the header is read."""
    if os.path.isfile(path + '.mdoc'):
        return True
    if path.lower().endswith('.mrc'):
        try:
            import mrcfile
            with mrcfile.open(path, header_only=True, permissive=True) as m:
                return int(m.header.nz) > 1
        except Exception:               # unreadable header: keep it, easiermode gain reports the problem
            return False
    return False


def find_reference(src):
    """Gain reference candidates in the top level of src (one listing, no recursive scan)."""
    hits = []
    for pat in REF_PATTERNS:
        for p in sorted(glob.glob(os.path.join(src, pat))):
            if p not in hits and not _not_a_gain(p):
                hits.append(p)
    return hits


def pick_movies(frames_dir, n):
    names = sorted(f for f in os.listdir(frames_dir) if f.lower().endswith(('.tif', '.tiff')))
    if len(names) <= n:
        return [os.path.join(frames_dir, f) for f in names]
    idx = np.linspace(0, len(names) - 1, n).round().astype(int)
    return [os.path.join(frames_dir, names[i]) for i in idx]


def sum_movies(paths, log):
    """Sum of all frames of all movies (uint32), number of frames, frame shape."""
    import tifffile
    acc = None
    n_frames = 0
    t0 = time.time()
    for i, p in enumerate(paths):
        with tifffile.TiffFile(p) as tf:
            for page in tf.pages:
                a = page.asarray()
                if acc is None:
                    acc = np.zeros(a.shape, dtype=np.uint32)
                elif a.shape != acc.shape:
                    raise ValueError('frame shape %s in %s differs from %s' % (a.shape, p, acc.shape))
                acc += a
                n_frames += 1
        if (i + 1) % 5 == 0 or i + 1 == len(paths):
            log('    read %d/%d movies (%d frames, %.0f s)' % (i + 1, len(paths), n_frames, time.time() - t0))
    return acc, n_frames


def highpass(a, sigma):
    from scipy.ndimage import gaussian_filter
    a = a.astype(np.float32, copy=False)
    return a - gaussian_filter(a, sigma)


def line_pattern(img, axis, margin):
    """Relative std of column (axis=0) or row (axis=1) means after removing a smooth trend."""
    from scipy.ndimage import uniform_filter1d
    sub = img[margin:-margin, margin:-margin]
    prof = sub.mean(axis=axis, dtype=np.float64)
    trend = uniform_filter1d(prof, size=101, mode='nearest')
    return float(np.std(prof / trend))


def bin2(a):
    h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
    return a[:h, :w].reshape(h // 2, 2, w // 2, 2).mean((1, 3), dtype=np.float32)


def corr(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


def test_orientations(mean_img, gain, sigma=8.0, margin=16):
    """Table of metrics per orientation (list of dicts)."""
    m = mean_img.astype(np.float32)
    inner = (slice(margin, -margin), slice(margin, -margin))
    inner2 = (slice(margin // 2, -(margin // 2)), slice(margin // 2, -(margin // 2)))
    hp_m = highpass(m, sigma)[inner]
    hp_m2 = highpass(bin2(m), sigma / 2)[inner2]
    inv = np.where(gain > 0, 1.0 / np.maximum(gain, 1e-6), 0).astype(np.float32)
    hp_inv = highpass(inv, sigma)
    col0 = line_pattern(m, 0, margin)
    row0 = line_pattern(m, 1, margin)
    rows = []
    for o in ORIENTATIONS:
        g = orient(gain, o)
        c = corr(hp_m, np.ascontiguousarray(orient(hp_inv, o))[inner])
        c2 = corr(hp_m2, highpass(bin2(np.ascontiguousarray(orient(inv, o))), sigma / 2)[inner2])
        corrected = m * g
        rows.append({
            'orientation': o,
            'corr_bin2': c2,
            'corr_full': c,
            'col_left': line_pattern(corrected, 0, margin) / col0 if col0 > 0 else float('nan'),
            'row_left': line_pattern(corrected, 1, margin) / row0 if row0 > 0 else float('nan'),
        })
    return rows, col0, row0


def decide(rows, min_corr=0.02, min_ratio=1.5, tol=1.02):
    """Best orientation, or None if the test is not clear enough.

    The winner must (1) have the highest counting-pixel correlation, at least min_ratio x the next
    one, (2) make both the column and the row pattern flatter (< 1), and (3) leave the least column
    and row pattern of all orientations (within tol).
    """
    ranked = sorted(rows, key=lambda r: r['corr_bin2'], reverse=True)
    best, second = ranked[0], ranked[1]
    clear = best['corr_bin2'] >= min_corr and best['corr_bin2'] >= min_ratio * max(second['corr_bin2'], 1e-9)
    flat = best['col_left'] < 1.0 and best['row_left'] < 1.0
    least = (best['col_left'] <= tol * min(r['col_left'] for r in rows)
             and best['row_left'] <= tol * min(r['row_left'] for r in rows))
    return (best['orientation'] if clear and flat and least else None), best, second


def write_mrc(path, a, apix):
    import mrcfile
    with mrcfile.new(path, overwrite=False) as m:
        m.set_data(np.ascontiguousarray(a, dtype=np.float32))
        m.voxel_size = apix


def set_config_gain(cfg_path, gain_path):
    """Set acquisition.gain in easiermode.yaml if it is null. Returns a message."""
    with open(cfg_path) as fh:
        text = fh.read()
    m = re.search(r'^(  gain:\s*)(\S+)(.*)$', text, re.M)
    if not m:
        return 'acquisition.gain line not found in %s; set it by hand' % cfg_path
    if m.group(2) not in ('null', '~', "''", '""'):
        if os.path.abspath(os.path.expanduser(m.group(2))) == gain_path:
            return 'acquisition.gain already points to %s' % gain_path
        return 'acquisition.gain is already set to %s; NOT changed (edit by hand if needed)' % m.group(2)
    new = '%s%s     # written by easiermode gain' % (m.group(1), gain_path)
    text = text[:m.start()] + new + text[m.end():]
    with open(cfg_path, 'w') as fh:
        fh.write(text)
    return 'set acquisition.gain = %s in %s' % (gain_path, cfg_path)


def run_gain(cfg, ref=None, n_movies=20, apply=False, orientation=None):
    """orientation=None runs the test; a fixed orientation (e.g. 'none') skips it (no movies are read)."""
    proj = cfg['project']
    acq = cfg.get('acquisition') or {}
    src = os.path.abspath(os.path.expanduser(proj['src']))
    work = os.path.abspath(os.path.expanduser(proj['work']))
    frames_dir = os.path.join(work, 'raw_frames')
    out_dir = os.path.join(work, GAIN_DIR)
    out_gain = os.path.join(out_dir, GAIN_NAME)
    apix = float(acq.get('apix') or 1.0)

    log = Log()
    log.header('gain', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work,
               output=out_gain)

    if ref is None and acq.get('gain_ref'):
        ref = acq['gain_ref']                       # given at easiermode init --gain
    if ref is None:
        cands = find_reference(src)
        if not cands:
            log('ERROR: no gain reference (*Ref*.dm4, *.gain, *gain*.mrc) in %s. Give one with --ref.' % src)
            return 2
        if len(cands) > 1:
            log('ERROR: several gain reference candidates; choose one with --ref:')
            for c in cands:
                log('    %s' % c)
            return 2
        ref = cands[0]
    ref = os.path.abspath(os.path.expanduser(ref))
    if not os.path.isdir(frames_dir):
        log('ERROR: %s not found. Run easiermode link --apply first.' % frames_dir)
        return 2
    if apply and os.path.lexists(out_gain):
        made_from = None
        try:
            with open(os.path.join(out_dir, 'gain_source.txt')) as fh:
                made_from = (re.search(r'^reference:\s*(.+)$', fh.read(), re.M) or [None, None])[1]
        except OSError:
            pass
        if made_from and os.path.abspath(made_from.strip()) != ref:
            log('ERROR: %s was made from another reference (%s), not from %s. Move it away first for a new one.'
                % (out_gain, made_from.strip(), ref))
            return 2
        log('    ' + set_config_gain(cfg['_path'], out_gain))    # the config may have lost it (init run again)
        log('RESULT: %s already exists: kept as it is. Move it away first for a new one.' % out_gain)
        return 0

    log('')
    log('[1] Gain reference: %s' % ref)
    gain = read_image(ref)
    log('    shape %s  min %.4f  max %.4f  mean %.4f  zeros %d  nan %d'
        % (gain.shape, gain.min(), gain.max(), gain.mean(), int((gain == 0).sum()), int(np.isnan(gain).sum())))

    if orientation is not None:
        return _write_without_test(cfg, log, ref, gain, frames_dir, out_dir, out_gain, apix, orientation, apply)

    log('')
    movies = pick_movies(frames_dir, n_movies)
    log('[2] Summing all frames of %d movies spread over the dataset (CPU) ...' % len(movies))
    acc, n_frames = sum_movies(movies, log)
    if acc.shape != gain.shape:
        log('ERROR: movie frames are %s but the gain is %s. Transposed/binned gains are not handled yet.'
            % (acc.shape, gain.shape))
        return 2
    mean_img = acc.astype(np.float32) / n_frames
    log('    frames: %d   frame shape %s   mean counts per pixel per frame: %.4f   summed counts per pixel: %.2f'
        % (n_frames, acc.shape, float(mean_img.mean()), float(acc.mean())))

    log('')
    log('[3] Orientation test')
    rows, col0, row0 = test_orientations(mean_img, gain)
    log('    raw column pattern %.4f, raw row pattern %.4f (relative std of line means)' % (col0, row0))
    log('    %-10s %10s %10s %10s %10s' % ('orient', 'corr_bin2', 'corr_full', 'col_left', 'row_left'))
    for r in rows:
        log('    %-10s %10.4f %10.4f %10.3f %10.3f' % (r['orientation'], r['corr_bin2'], r['corr_full'],
                                                    r['col_left'], r['row_left']))
    log('    right orientation: corr_bin2 clearly highest; col_left and row_left lowest and well below 1.')
    choice, best, second = decide(rows)

    log('')
    if choice is None:
        log('RESULT: test is NOT clear (best %s corr_bin2 %.4f, next %s %.4f). Nothing written. '
            'Try more movies (--n-movies) or check the reference file.'
            % (best['orientation'], best['corr_bin2'], second['orientation'], second['corr_bin2']))
        return 1
    log('Decision: %s (corr_bin2 %.4f vs next best %.4f = %.1fx)' % (
        choice, best['corr_bin2'], second['corr_bin2'], best['corr_bin2'] / max(second['corr_bin2'], 1e-9)))
    if not apply:
        log('RESULT: dry-run. Nothing was written. With --apply: write %s in orientation "%s" '
            '(use it in Warp with NO flip flags), gain_test.csv, and set acquisition.gain if empty.'
            % (out_gain, choice))
        return 0

    os.makedirs(out_dir, exist_ok=True)
    write_mrc(out_gain, orient(gain, choice), apix)
    with open(os.path.join(out_dir, 'gain_test.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    with open(os.path.join(out_dir, 'gain_source.txt'), 'w') as fh:
        fh.write('reference: %s\norientation applied: %s\nmovies used: %d\nframes used: %d\n'
                 % (ref, choice, len(movies), n_frames))
        fh.write('\n'.join(movies) + '\n')
    log('    wrote %s (orientation %s, float32, voxel size %.4f)' % (out_gain, choice, apix))
    log('    ' + set_config_gain(cfg['_path'], out_gain))
    log('RESULT: done. Next: confirm with a short WarpTools motion correction (no flip flags).')
    log.append_to(os.path.join(out_dir, 'easiermode_gain.log'))
    return 0


def _write_without_test(cfg, log, ref, gain, frames_dir, out_dir, out_gain, apix, choice, apply):
    """Convert the reference in a given orientation without the orientation test."""
    import tifffile
    movies = pick_movies(frames_dir, 1)
    if not movies:
        log('ERROR: no movies in %s' % frames_dir)
        return 2
    with tifffile.TiffFile(movies[0]) as tf:          # header only, no decoding
        shape = tf.pages[0].shape
    log('')
    log('[2] Orientation test SKIPPED; orientation given: %s. Movie frame shape %s, gain shape %s.'
        % (choice, shape, gain.shape))
    if tuple(shape) != tuple(gain.shape):
        log('ERROR: movie frames and gain have different shapes. Nothing written.')
        return 2
    if not apply:
        log('RESULT: dry-run. Nothing was written. With --apply: write %s in orientation "%s" '
            '(use it in Warp with NO flip flags) and set acquisition.gain if empty.' % (out_gain, choice))
        return 0
    os.makedirs(out_dir, exist_ok=True)
    write_mrc(out_gain, orient(gain, choice), apix)
    with open(os.path.join(out_dir, 'gain_source.txt'), 'w') as fh:
        fh.write('reference: %s\norientation applied: %s (given; orientation test skipped)\n' % (ref, choice))
    log('    wrote %s (orientation %s, float32, voxel size %.4f)' % (out_gain, choice, apix))
    log('    ' + set_config_gain(cfg['_path'], out_gain))
    log('RESULT: done.')
    log.append_to(os.path.join(out_dir, 'easiermode_gain.log'))
    return 0
