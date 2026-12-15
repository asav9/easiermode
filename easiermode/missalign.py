# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""MissAlignment stage of easiermode recon (missalignment.mode: off | pretrained | train).

Runs between reconstruction step 5 (AreTomo3 alignment imported into the Warp XMLs) and step 6 (ts_ctf):

  1. copy warp_tiltseries/<TS>.xml into <work>/missalignment/  (real copies: MissAlignment rewrites the
     XMLs in place, so symlinks would change the originals)
  2. pretrained: miss-alignment infer  (easymode models from missalignment.model_cache, no training)
     train     : miss-alignment train  (own models; config written to <work>/missalignment_config.yaml)
     Each iteration N leaves a full snapshot in missalignment/iterN/; a stopped run resumes from the last
     complete iteration (--start-at-iteration, 0-based).
  3. back up warp_tiltseries/<TS>.xml to warp_tiltseries/xml_before_missalignment_<time>/ and copy
     missalignment/iter<last>/<TS>.xml over them
  4. steps 6-8 (ts_ctf, handedness, reconstruct) then build the tomograms from the refined alignment.
     Step 5 must NOT run again after this: it re-imports the AreTomo3 alignment.
  5. check that the final XMLs still hold the MissAlignment alignment (axis angle + offsets == iter<last>).

When steps 1-5 run in the same call, MissAlignment starts fresh (an older missalignment/ folder is renamed,
never deleted). When only steps 6-8 run, a finished MissAlignment is reused and an unfinished one resumed.
"""

import glob
import os
import shlex
import shutil
import xml.etree.ElementTree as ET

import yaml

from .tools import resolve_env

MA_DIR = 'missalignment'
TRAIN_CONFIG = 'missalignment_config.yaml'
SCHEDULE = [
    {'downsample': 3, 'alignment': 'anchoring'},
    {'downsample': 2, 'alignment': 'anchoring'},
    {'downsample': 1, 'alignment': 'global'},
    {'downsample': 1, 'alignment': 'global'},
    {'downsample': 1, 'alignment': [3, 3]},
    {'downsample': 1, 'alignment': [3, 3]},
    {'downsample': 1, 'alignment': [3, 3]},
    {'downsample': 1, 'alignment': [3, 3]},
]
ALIGN_FIELDS = ('AxisAngle', 'AxisOffsetX', 'AxisOffsetY')


def ma_settings(cfg):
    ma = cfg.get('missalignment') or {}
    mode = ma.get('mode', 'off')
    n = 8 if mode == 'pretrained' else int(ma.get('n_iterations') or 8)
    if not 1 <= n <= len(SCHEDULE):
        raise ValueError('missalignment.n_iterations must be 1-%d, not %s' % (len(SCHEDULE), n))
    return {'mode': mode, 'n_iter': n,
            'prep_apix': float(ma.get('prepare_stacks_apix') or 10.0),
            'cache': os.path.expanduser(str(ma.get('model_cache') or '')),
            'max_epochs': int(ma.get('max_epochs_per_iteration') or 30),
            'steps_per_epoch': int(ma.get('steps_per_epoch') or 1000),
            'env': resolve_env((cfg.get('envs') or {}).get('missalignment')),
            'work': cfg['project']['work']}


def active(m, todo):
    """MissAlignment runs in this call: mode on and some step that builds on the alignment (5-8) runs."""
    return m['mode'] != 'off' and any(i >= 5 for i in todo)


def split_steps(steps):
    """'11111111' -> ('11111000', '00000111')."""
    return steps[:5] + '000', '00000' + steps[5:]


def ts_names(work):
    """Tilt series with an XML, except those recon --allow-failed left out (no AreTomo3 alignment; their .tomostar
    is in tomostar_left_out/, recon.LEFT_OUT_DIR): MissAlignment cannot use them."""
    left_out = os.path.join(work, 'tomostar_left_out')
    return sorted(n for n in (os.path.basename(p)[:-4] for p in glob.glob(os.path.join(work, 'warp_tiltseries', '*.xml')))
                  if not os.path.isfile(os.path.join(left_out, n + '.tomostar')))


def last_complete_iter(madir, names, need_ckpt=False):
    """Highest N such that iter1..iterN hold an XML for every TS (and model.ckpt when training)."""
    last = 0
    for n in range(1, len(SCHEDULE) + 1):
        d = os.path.join(madir, 'iter%d' % n)
        ok = os.path.isdir(d) and all(os.path.isfile(os.path.join(d, t + '.xml')) for t in names)
        if ok and need_ckpt:
            ok = os.path.isfile(os.path.join(d, 'model.ckpt'))
        if not ok:
            break
        last = n
    return last


def read_alignment(path):
    """{field: [floats]} for the alignment fields of a Warp tilt-series XML."""
    root = ET.parse(path).getroot()
    out = {}
    for ch in root:
        if ch.tag in ALIGN_FIELDS:
            out[ch.tag] = [float(x) for x in (ch.text or '').split()]
    return out


def same_alignment(a, b, tol=1e-3):
    if set(a) != set(b):
        return False
    return all(len(a[k]) == len(b[k]) and all(abs(x - y) <= tol for x, y in zip(a[k], b[k])) for k in a)


def compare(work, n_iter):
    """Final warp_tiltseries XMLs vs missalignment/iter<n>. Returns (matching, differing, missing) TS lists."""
    madir = os.path.join(work, MA_DIR, 'iter%d' % n_iter)
    match, differ, missing = [], [], []
    for t in ts_names(work):
        ref = os.path.join(madir, t + '.xml')
        if not os.path.isfile(ref):
            missing.append(t)
        elif same_alignment(read_alignment(os.path.join(work, 'warp_tiltseries', t + '.xml')), read_alignment(ref)):
            match.append(t)
        else:
            differ.append(t)
    return match, differ, missing


def train_config(m, madir, checkpoint=None):
    return {
        'general': {'training_directory': madir + os.sep, 'apply_ctf': False,
                    'iteration_settings': SCHEDULE[:m['n_iter']], 'seed': 45132},
        'model_training': {'model_architecture': 'default', 'model_checkpoint': checkpoint, 'loss_margin': 0.5,
                           'learning_rate': 1.0e-3, 'weight_decay': 1.0e-4,
                           'max_epochs_per_iteration': m['max_epochs'], 'warmup_steps': 500,
                           'multistep_lr_scheduler': {'milestones': [5, 15], 'gamma': 0.5}},
        'data_loading': {'batch_size': 32, 'patch_size': 96, 'steps_per_epoch': m['steps_per_epoch']},
        'shift_generation': {'trajectory_probability': .5, 'trajectory_max_shift': 10.0,
                             'jitter_probability': .5, 'jitter_max_std': 2.0, 'outlier_probability': .5,
                             'outlier_max_shift': 20.0, 'fracture_probability': .5, 'fracture_max_shift': 20.0},
        'tilt_series_alignment': {'patch_size': 96, 'patch_overlap': 0.1, 'batch_size': 32},
    }


def command(m, madir, gpus, start):
    """miss-alignment command line. start = number of finished iterations (0 = fresh, stacks prepared)."""
    g = ','.join(str(x) for x in gpus)
    pre = 'env -u SLURM_NTASKS -u SLURM_NTASKS_PER_NODE '      # Lightning must not see a SLURM multi-task job
    tail = (' --prepare-stacks %s' % m['prep_apix']) if start == 0 else (' --start-at-iteration %d' % start)
    if m['mode'] == 'pretrained':
        # keep a CUDA_VISIBLE_DEVICES that Slurm already set (its numbers are the real GPUs; ours are 0..n-1)
        cvd = '' if os.environ.get('CUDA_VISIBLE_DEVICES') is not None else 'CUDA_VISIBLE_DEVICES=%s ' % g
        return (pre + 'MISS_ALIGNMENT_CACHE_DIR=%s %smiss-alignment infer --data-directory %s%s'
                % (shlex.quote(m['cache']), cvd, shlex.quote(madir), tail))
    cfg_path = os.path.join(m['work'], TRAIN_CONFIG)
    return (pre + 'miss-alignment train --config-file %s --training-devices %s --reconstruction-devices %s%s'
            % (shlex.quote(cfg_path), g, g, tail))


def describe(m, todo, log, gpus=None):
    """Dry-run text. Returns a list of problems."""
    problems = []
    if m['mode'] == 'off':
        log('    [MissAlign skip] (missalignment.mode: off)')
        return problems
    if not active(m, todo):
        log('    [MissAlign skip] (no step 5-8 in --steps)')
        return problems
    madir = os.path.join(m['work'], MA_DIR)
    fresh = any(i <= 5 for i in todo)
    log('    [MissAlign RUN ] mode %s, %d iterations, after step 5 and before step 6' % (m['mode'], m['n_iter']))
    log('                     %s' % command(m, madir, gpus or [0], 0))
    if fresh and os.path.isdir(madir):
        log('                     existing %s/ is renamed to %s_old_<time>/ (steps 1-5 run, so it starts fresh)'
            % (MA_DIR, MA_DIR))
    elif not fresh:
        log('                     reuses or resumes the existing %s/ (step 5 is not run)' % MA_DIR)
    log('                     then iter%d/*.xml -> warp_tiltseries/ (old XMLs backed up); steps 6-8 build the '
        'tomograms from the refined alignment' % m['n_iter'])
    if m['mode'] == 'pretrained':
        log('                     cost: GPU, about 3 min per tilt series on 1 RTX 6000 Ada (37 TS: 110 min; pretrained)')
    else:
        # measured 2026-12-05: about 1.45 training steps/s on 1 RTX 6000 Ada (batch 32, patch 96)
        h = m['max_epochs'] * m['steps_per_epoch'] / 1.45 / 3600.0
        log('                     cost: GPU, training about %.1f h per iteration on 1 RTX 6000 Ada (%d epochs x %d '
            'steps), x %d iterations = about %.0f h, plus alignment per TS; more than 24 h needs several '
            'Slurm jobs (it resumes)' % (h, m['max_epochs'], m['steps_per_epoch'], m['n_iter'], h * m['n_iter']))
    if not m['env'] or not os.path.isfile(os.path.join(m['env'], 'bin', 'miss-alignment')):
        problems.append('miss-alignment env/program not found (envs.missalignment)')
    if m['mode'] == 'pretrained' and not glob.glob(os.path.join(m['cache'], 'models', '*', 'iter8', 'model.ckpt')):
        problems.append('pretrained MissAlignment models not found in %s (run: MISS_ALIGNMENT_CACHE_DIR=%s '
                        'miss-alignment download-models)' % (m['cache'], m['cache']))
    return problems


def run(cfg, m, todo, runner_factory, say, gpus, stamp):
    """Run MissAlignment and copy the result into warp_tiltseries/. Returns an exit code."""
    work = m['work']
    madir = os.path.join(work, MA_DIR)
    names = ts_names(work)
    if not names:
        say('ERROR: no warp_tiltseries/*.xml; MissAlignment needs steps 1-5 first')
        return 1
    fresh = any(i <= 5 for i in todo)
    say('')
    say('==== MissAlignment (%s, %d iterations) ====' % (m['mode'], m['n_iter']))
    if fresh and os.path.isdir(madir):
        old = '%s_old_%s' % (madir, stamp)
        os.rename(madir, old)
        say('previous %s/ renamed to %s' % (MA_DIR, os.path.basename(old)))
    if not os.path.isdir(madir):
        os.makedirs(madir)
        for t in names:
            shutil.copy2(os.path.join(work, 'warp_tiltseries', t + '.xml'), os.path.join(madir, t + '.xml'))
        say('copied %d tilt-series XMLs (AreTomo3 alignment) into %s/' % (len(names), MA_DIR))
    need_ckpt = m['mode'] == 'train'
    done = last_complete_iter(madir, names, need_ckpt)
    if done >= m['n_iter']:
        say('MissAlignment already finished (iter%d complete); reusing it' % m['n_iter'])
    else:
        # a half-written iteration folder must go before a resume (it is renamed, not deleted)
        partial = os.path.join(madir, 'iter%d' % (done + 1))
        if done and os.path.isdir(partial):
            os.rename(partial, partial + '_incomplete_' + stamp)
        ckpt = None
        if need_ckpt and done:
            ckpt = os.path.join(madir, 'model_iter%d_start.ckpt' % done)   # outside iterN/ (SameFileError otherwise)
            shutil.copy2(os.path.join(madir, 'iter%d' % done, 'model.ckpt'), ckpt)
        if need_ckpt:
            with open(os.path.join(work, TRAIN_CONFIG), 'w') as fh:
                fh.write('# written by easiermode recon (missalignment.mode: train)\n')
                yaml.safe_dump(train_config(m, madir, ckpt), fh, sort_keys=False)
        if done:
            say('resuming after iteration %d' % done)
        runner = runner_factory(m['env'])
        try:
            code, _ = runner.run(command(m, madir, gpus, done))
        finally:
            runner.close()
        done = last_complete_iter(madir, names, need_ckpt)
        if code or done < m['n_iter']:
            say('ERROR: MissAlignment stopped (exit %d) after %d of %d iterations. Run the same easiermode recon '
                'command with --steps 00000111 to resume.' % (code, done, m['n_iter']))
            return 1
    backup = os.path.join(work, 'warp_tiltseries', 'xml_before_missalignment_%s' % stamp)
    os.makedirs(backup)
    src = os.path.join(madir, 'iter%d' % m['n_iter'])
    n_copied = 0
    for t in names:
        dst = os.path.join(work, 'warp_tiltseries', t + '.xml')
        shutil.copy2(dst, os.path.join(backup, t + '.xml'))
        if os.path.isfile(os.path.join(src, t + '.xml')):
            shutil.copy2(os.path.join(src, t + '.xml'), dst)
            n_copied += 1
    say('iter%d XMLs copied into warp_tiltseries/ for %d of %d TS; previous XMLs backed up in %s'
        % (m['n_iter'], n_copied, len(names), os.path.relpath(backup, work)))
    if n_copied < len(names):
        say('WARNING: %d TS have no MissAlignment result (excluded by MissAlignment); they keep the AreTomo3 '
            'alignment' % (len(names) - n_copied))
    return 0


def report(m, say):
    """After steps 6-8: do the final XMLs still hold the MissAlignment alignment? Returns an exit code."""
    match, differ, missing = compare(m['work'], m['n_iter'])
    say('')
    say('MissAlignment check: final XML == iter%d for %d TS, different for %d, no MissAlignment result for %d'
        % (m['n_iter'], len(match), len(differ), len(missing)))
    if differ:
        say('ERROR: the alignment was overwritten after MissAlignment for: %s' % ', '.join(differ))
        return 1
    return 0
