# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode defects - find hot (and dead) camera pixels in the movies and write a defect map for WarpTools.

Why: a hot pixel counts far too much in every frame, at the same place on the camera. WarpTools does not
remove such pixels by itself (only pixels listed in a defect map, --defects_path), and the defects file that
SerialEM writes lists only the bad rows/columns at the camera edges, not hot pixels that came later. One hot
pixel is a bright point at the same place in every tilt image; the reconstruction turns it into a fan of
streaks through the whole Z range, seen in every XY slice as a horizontal line of bright dots at one Y
(found 2026-12-16 in a full K3 dataset). AreTomo / MotionCor-type motion correction (e.g. AreTomoLive)
finds such pixels itself, so their tomograms do not show it.

What it does (CPU only, no GPU; reads N movies spread over the dataset, like easiermode gain)
  1. Per movie: sum of all frames S (counts per super-resolution pixel), times the gain (normalized to mean
     1) = flat image; its local mean (box of BOX pixels) divided by the gain = expected counts E per pixel.
  2. A pixel is "hot in this movie" when S > HOT_FACTOR x E + HOT_SIGMA x sqrt(E) + HOT_MIN_EXCESS.
     The threshold is far above anything the specimen gives at a few counts per pixel per movie.
  3. Defect = hot at the same pixel in at least MIN_HITS movies (a cosmic-ray hit is in one movie only).
     Hot pixels can come and go during a session (seen 2026-12-16: hot in 5 or 9 of 20 movies spread over one
     dataset), so "hot in most movies" would miss them. Marking a few good pixels costs nothing: WarpTools
     fills them from their neighbours. Dead pixels: no count at all in all movies together where at least
     DEAD_MIN_EXPECTED counts were expected.
  4. Each defect pixel and its 8 neighbours go into the map (a hot K3 counting pixel spreads over super-res
     pixels). WarpTools replaces every nonzero pixel of the map by its neighbours, in every frame.
  5. Dry-run (default): prints the table. --apply: writes <work>/gain/defects.mrc (same size as the movie
     frames, 1 = defect, 0 = good, stored UPSIDE DOWN relative to the TIFF rows, because that is how WarpTools
     applies it: see write_map), defects.csv (y, x in TIFF rows), defects_source.txt and a log, and
     sets acquisition.defects in easiermode.yaml if it is empty. recon then passes --defects_path to WarpTools.

A changed acquisition.defects counts as a change of the motion correction: easiermode run then redoes
everything from step 1.
"""

import csv
import os
import re
import time

import numpy as np

from .common import Log
from .gain import GAIN_DIR, pick_movies, read_image

DEFECTS_NAME = 'defects.mrc'
BOX = 15                    # local mean box (super-res pixels)
HOT_FACTOR = 3.0            # hot: S > 3 E + 10 sqrt(E) + 10
HOT_SIGMA = 10.0
HOT_MIN_EXCESS = 10.0
MIN_HITS = 2                # hot at the same pixel in at least 2 movies
N_MOVIES = 40               # movies read by default
DEAD_MIN_EXPECTED = 30.0    # dead: 0 counts where >= 30 were expected (all movies together)
MAX_DEFECT_FRACTION = 1e-3  # more than 0.1 % of the pixels flagged = something else is wrong: refuse


def movie_sum(path):
    """Sum of all frames of one TIFF movie (uint32) and the number of frames."""
    import tifffile
    acc = None
    n = 0
    with tifffile.TiffFile(path) as tf:
        for page in tf.pages:
            a = page.asarray()
            if acc is None:
                acc = np.zeros(a.shape, dtype=np.uint32)
            elif a.shape != acc.shape:
                raise ValueError('frame shape %s in %s differs from %s' % (a.shape, path, acc.shape))
            acc += a
            n += 1
    return acc, n


def norm_gain(gain):
    """Gain normalized to mean 1 over its positive pixels; zeros/negatives -> 0 (as WarpTools does)."""
    g = np.asarray(gain, dtype=np.float32)
    good = g > 0
    m = float(g[good].mean()) if good.any() else 1.0
    return np.where(good, g / m, 0).astype(np.float32)


def expected_counts(s, g, box=BOX):
    """Expected raw counts per pixel: local mean of the gain-corrected sum, divided by the gain."""
    from scipy.ndimage import uniform_filter
    flat = uniform_filter(s.astype(np.float32) * g, size=box, mode='reflect')
    return np.where(g > 0, flat / np.maximum(g, 1e-6), 0).astype(np.float32)


def hot_in_movie(s, g, box=BOX):
    """Boolean image: pixels far above their expected counts in this movie sum."""
    e = expected_counts(s, g, box)
    return s > HOT_FACTOR * e + HOT_SIGMA * np.sqrt(e) + HOT_MIN_EXCESS, e


def grow(mask):
    from scipy.ndimage import binary_dilation
    return binary_dilation(mask, structure=np.ones((3, 3), bool))


def find_defects(sums, gain, min_hits=MIN_HITS):
    """sums: iterable of per-movie frame sums (2D arrays, same shape as gain; gain None = all 1). Returns dict with
    hits (uint16 image), hot (bool), dead (bool), n_movies, mean_expected."""
    g = norm_gain(gain) if gain is not None else None
    hits = None
    total = None
    exp_total = None
    n = 0
    for s in sums:
        if g is None:
            g = np.ones(s.shape, np.float32)
        if s.shape != g.shape:
            raise ValueError('movie frames are %s but the gain is %s' % (s.shape, g.shape))
        hot, e = hot_in_movie(s, g)
        if hits is None:
            hits = np.zeros(s.shape, np.uint16)
            total = np.zeros(s.shape, np.uint64)
            exp_total = np.zeros(s.shape, np.float32)
        hits += hot
        total += s
        exp_total += e
        n += 1
    if not n:
        raise ValueError('no movies')
    need = min_hits
    hot = hits >= need
    dead = (total == 0) & (exp_total >= DEAD_MIN_EXPECTED)
    return {'hits': hits, 'hot': hot, 'dead': dead, 'n_movies': n, 'need': need,
            'mean_expected': float(exp_total.mean() / n)}


def clusters(mask, hits, total=None):
    """List of dicts (y, x, pixels, hits) for connected groups of defect pixels, largest hit count first."""
    from scipy.ndimage import label, find_objects
    lab, k = label(mask, structure=np.ones((3, 3), bool))
    out = []
    for i, sl in enumerate(find_objects(lab), start=1):
        sub = lab[sl] == i
        ys, xs = np.nonzero(sub)
        h = hits[sl][sub]
        out.append({'y': int(sl[0].start + ys.mean().round()), 'x': int(sl[1].start + xs.mean().round()),
                    'pixels': int(sub.sum()), 'hits': int(h.max())})
    out.sort(key=lambda c: (-c['hits'], c['y'], c['x']))
    return out


def set_config_defects(cfg_path, path, note='written by easiermode defects'):
    """Set acquisition.defects in easiermode.yaml if it is null, auto, none or missing (inserted after the gain
    line). path may also be the word none."""
    with open(cfg_path) as fh:
        text = fh.read()
    note = '     # ' + note
    m = re.search(r'^(  defects:\s*)(\S+)(.*)$', text, re.M)
    if m:
        if m.group(2) not in ('null', '~', "''", '""', 'auto', 'none'):
            if os.path.abspath(os.path.expanduser(m.group(2))) == path:
                return 'acquisition.defects already points to %s' % path
            return 'acquisition.defects is already set to %s; NOT changed (edit by hand if needed)' % m.group(2)
        text = text[:m.start()] + m.group(1) + path + note + text[m.end():]
    else:
        g = re.search(r'^  gain:.*$', text, re.M)
        if not g:
            return 'acquisition.gain line not found in %s; add "  defects: %s" under acquisition by hand' % (
                cfg_path, path)
        text = text[:g.end()] + '\n  defects: ' + path + note + text[g.end():]
    with open(cfg_path, 'w') as fh:
        fh.write(text)
    return 'set acquisition.defects = %s in %s' % (path, cfg_path)


def write_map(path, mask, apix):
    """mask in movie (TIFF) row order -> MRC as WarpTools reads a defect map: rows reversed (upside down).
    Tested 2026-12-16 with WarpTools 2 on K3 TIFF movies: the map in TIFF row order (like gain.mrc) changed
    nothing; the same map upside down removed all hot pixels. float32 (as tested)."""
    import mrcfile
    with mrcfile.new(path, overwrite=False) as m:
        m.set_data(np.ascontiguousarray(mask[::-1], dtype=np.float32))
        m.voxel_size = apix


def run_defects(cfg, n_movies=N_MOVIES, apply=False):
    proj = cfg['project']
    acq = cfg.get('acquisition') or {}
    work = os.path.abspath(os.path.expanduser(proj['work']))
    frames_dir = os.path.join(work, 'raw_frames')
    out_dir = os.path.join(work, GAIN_DIR)
    out_map = os.path.join(out_dir, DEFECTS_NAME)
    apix = float(acq.get('apix') or 1.0)

    log = Log()
    log.header('defects', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work, output=out_map)
    if acq.get('gain_flags'):
        log('ERROR: acquisition.gain_flags is set (%s): WarpTools flips the defect map like the gain, and this map is '
            'in movie orientation. Not supported; remove gain_flags (easiermode gain writes the gain in movie '
            'orientation) or leave defects off.' % ' '.join(acq['gain_flags']))
        return 2
    if apply and os.path.lexists(out_map):
        if cfg.get('_path'):
            log('    ' + set_config_defects(cfg['_path'], out_map))
        log('RESULT: %s already exists: kept as it is. Move it away first for a new one.' % out_map)
        return 0
    if not os.path.isdir(frames_dir):
        log('ERROR: %s not found. Run easiermode link --apply first.' % frames_dir)
        return 2
    movies = pick_movies(frames_dir, n_movies)
    if len(movies) < 3:
        log('ERROR: only %d movies in %s; at least 3 are needed.' % (len(movies), frames_dir))
        return 2
    gpath = acq.get('gain')
    if gpath:
        gpath = os.path.abspath(os.path.expanduser(gpath))
        log('')
        log('[1] Gain: %s' % gpath)
        gain = read_image(gpath)
    else:
        log('')
        log('[1] No gain (acquisition.gain is empty): counts are compared as they are')
        gain = None

    log('')
    log('[2] Reading %d movies spread over the dataset (CPU, about 5-10 s per movie) ...' % len(movies))
    t0 = time.time()
    state = {'frames': 0}

    def sums():
        for i, p in enumerate(movies):
            s, n = movie_sum(p)
            state['frames'] += n
            if (i + 1) % 5 == 0 or i + 1 == len(movies):
                log('    read %d/%d movies (%d frames, %.0f s)' % (i + 1, len(movies), state['frames'],
                                                                   time.time() - t0))
            yield s

    try:
        r = find_defects(sums(), gain)
    except ValueError as e:
        log('ERROR: %s' % e)
        return 2

    hot, dead = r['hot'], r['dead']
    mask = grow(hot | dead)
    frac = float(mask.mean())
    hc = clusters(hot, r['hits'])
    dc = clusters(dead, r['hits'])
    log('')
    log('[3] Result over %d movies (a pixel counts as hot when it is hot in >= %d of them); mean expected counts '
        'per pixel per movie %.2f' % (r['n_movies'], r['need'], r['mean_expected']))
    log('    hot pixel groups: %d   dead pixel groups: %d   pixels in the map (with neighbours): %d (%.5f %%)'
        % (len(hc), len(dc), int(mask.sum()), 100 * frac))
    if hc:
        log('    %-8s %-8s %-7s %s' % ('y', 'x', 'pixels', 'hot in movies'))
        for c in hc[:15]:
            log('    %-8d %-8d %-7d %d/%d' % (c['y'], c['x'], c['pixels'], c['hits'], r['n_movies']))
        if len(hc) > 15:
            log('    ... %d more (all in defects.csv with --apply)' % (len(hc) - 15))
    if frac > MAX_DEFECT_FRACTION:
        log('ERROR: %.3f %% of the pixels would be marked; that is not a few bad pixels (wrong gain? very uneven '
            'images?). Nothing written.' % (100 * frac))
        if apply:
            os.makedirs(out_dir, exist_ok=True)
            log.append_to(os.path.join(out_dir, 'easiermode_defects.log'))
        return 1
    if not hc and not dc:
        log('RESULT: no hot or dead pixels found. Nothing to write.')
        if apply:
            os.makedirs(out_dir, exist_ok=True)
            log.append_to(os.path.join(out_dir, 'easiermode_defects.log'))
        return 0
    if not apply:
        log('RESULT: dry-run. Nothing was written. With --apply: write %s and set acquisition.defects; the next '
            'reconstruction passes it to WarpTools (--defects_path).' % out_map)
        return 0

    os.makedirs(out_dir, exist_ok=True)
    write_map(out_map, mask, apix)
    with open(os.path.join(out_dir, 'defects.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['kind', 'y', 'x', 'pixels', 'hot_in_movies', 'movies'])
        for kind, cl in (('hot', hc), ('dead', dc)):
            for c in cl:
                w.writerow([kind, c['y'], c['x'], c['pixels'], c['hits'] if kind == 'hot' else '', r['n_movies']])
    with open(os.path.join(out_dir, 'defects_source.txt'), 'w') as fh:
        fh.write('gain: %s\nmovies used: %d\nframes used: %d\nhot groups: %d\ndead groups: %d\n'
                 % (gpath, len(movies), state['frames'], len(hc), len(dc)))
        fh.write('\n'.join(movies) + '\n')
    log('    wrote %s (float32, 1 = defect, shape %s, rows stored upside down for WarpTools)' % (out_map, mask.shape))
    if cfg.get('_path'):
        log('    ' + set_config_defects(cfg['_path'], out_map))
    log('RESULT: done. The next reconstruction uses it (motion correction is redone for a project that ran before).')
    log.append_to(os.path.join(out_dir, 'easiermode_defects.log'))
    return 0


def auto_defects(cfg):
    """acquisition.defects: auto, at the start of recon step 1: find the defects and write the result into the
    config (the map, or none) and into cfg, so the settings record of this run matches the config."""
    acq = cfg.setdefault('acquisition', {})
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    out_map = os.path.join(work, GAIN_DIR, DEFECTS_NAME)
    print('')
    print('acquisition.defects is auto: looking for hot/dead camera pixels before motion correction (CPU, a few '
          'minutes)')
    try:
        rc = run_defects(cfg, apply=True)
    except Exception as e:             # a failed check must not stop the reconstruction
        print('WARNING: the defects check failed (%s)' % e)
        rc = 1
    if os.path.isfile(out_map):
        value, note = out_map, 'written by easiermode defects (auto)'
    elif rc == 0:
        value, note = 'none', 'auto: no hot/dead pixels found'
    else:
        value, note = 'none', 'auto: the defects check failed, see gain/easiermode_defects.log'
        print('WARNING: going on WITHOUT a defect map (hot camera pixels are not removed).')
    if cfg.get('_path'):
        print('    ' + set_config_defects(cfg['_path'], value, note))
    acq['defects'] = value
    return value
