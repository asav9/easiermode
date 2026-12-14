# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Find the external tools (conda envs, executables, GPUs) and report whether they are usable.

Light work only: a few stat calls, `conda env list --json` and `nvidia-smi -L`. Nothing is installed
or changed here.
"""

import glob
import json
import os
import shutil
import subprocess

EASYMODE_SETTINGS = os.path.expanduser('~/easymode/settings.txt')


def conda_env_paths():
    """Absolute paths of all conda envs known to this user (empty list if conda is not found)."""
    exe = os.environ.get('CONDA_EXE') or shutil.which('conda')
    if not exe:
        return []
    try:
        out = subprocess.run([exe, 'env', 'list', '--json'], capture_output=True, text=True, timeout=60)
        return json.loads(out.stdout).get('envs', [])
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def resolve_env(value, env_paths=None):
    """Env name or path -> absolute env folder, or None if not found."""
    if not value:
        return None
    value = os.path.expanduser(str(value))
    if os.sep in value:
        return value if os.path.isdir(value) else None
    if env_paths is None:
        env_paths = conda_env_paths()
    for p in env_paths:
        if os.path.basename(p.rstrip(os.sep)) == value:
            return p
    return None


def find_warp_wrapper(env_dir):
    """Path of easymode/core/warp_wrapper.py inside an env, or None."""
    if not env_dir:
        return None
    hits = glob.glob(os.path.join(env_dir, 'lib', 'python3*', 'site-packages', 'easymode', 'core', 'warp_wrapper.py'))
    # conda envs contain a python3.1 -> python3.10 link; report the real path once
    real = sorted({os.path.realpath(h) for h in hits})
    return real[0] if real else None


def read_easymode_settings():
    try:
        with open(EASYMODE_SETTINGS) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def list_gpus():
    """Lines of `nvidia-smi -L`, or None if nvidia-smi is not available."""
    exe = shutil.which('nvidia-smi')
    if not exe:
        return None
    try:
        out = subprocess.run([exe, '-L'], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [l for l in out.stdout.splitlines() if l.startswith('GPU ')]
    visible = os.environ.get('CUDA_VISIBLE_DEVICES')
    if visible is not None:
        # inside a Slurm job (or a manual limit) CUDA numbers only the visible GPUs 0..n-1
        n = len([x for x in visible.split(',') if x.strip()])
        lines = lines[:n]
    return lines


def check_tools(cfg, log):
    """Print one line per tool. Returns (n_fail, n_warn)."""
    envs = cfg.get('envs') or {}
    env_paths = conda_env_paths()
    n_fail = n_warn = 0

    def line(status, label, detail):
        log('    %-4s  %-30s %s' % (status, label, detail))

    # required for reconstruction
    ma = cfg.get('missalignment') or {}
    mode = ma.get('mode') if ma.get('mode') in ('off', 'pretrained', 'train') else 'off'
    for key, exe, required in (('easymode', 'easymode', True), ('warp', 'WarpTools', True),
                               ('missalignment', 'miss-alignment', mode != 'off')):
        env_dir = resolve_env(envs.get(key), env_paths)
        if env_dir and os.path.exists(os.path.join(env_dir, 'bin', exe)):
            line('OK', 'env %s (%s)' % (key, exe), env_dir)
        elif not required:
            line('SKIP', 'env %s (%s)' % (key, exe), 'not found: %s (not needed: missalignment.mode = off)'
                 % envs.get(key))
        else:
            n_fail += 1
            line('FAIL', 'env %s (%s)' % (key, exe), 'not found: %s' % envs.get(key))

    are = os.path.expanduser(str(envs.get('aretomo3') or ''))
    if are and os.path.isfile(are) and os.access(are, os.X_OK):
        line('OK', 'AreTomo3 executable', are)
    else:
        n_fail += 1
        line('FAIL', 'AreTomo3 executable', 'not found or not executable: %s' % (are or '(not set)'))

    settings = read_easymode_settings()
    if settings is None:
        n_warn += 1
        line('WARN', 'easymode settings', 'not found: %s' % EASYMODE_SETTINGS)
    else:
        sp = settings.get('ARETOMO3_PATH', '')
        if are and os.path.realpath(os.path.expanduser(sp)) != os.path.realpath(are):
            n_warn += 1
            line('WARN', 'easymode ARETOMO3_PATH', '%s (config says %s)' % (sp, are))
        else:
            line('OK', 'easymode ARETOMO3_PATH', sp)
        env_cmd = (settings.get('ARETOMO3_ENV') or '').strip()
        if env_cmd.startswith('module') and not os.environ.get('MODULESHOME') and not shutil.which('modulecmd'):
            n_fail += 1
            line('FAIL', 'easymode ARETOMO3_ENV', "'%s' but no module system here; every AreTomo3 run would "
                 "fail. Fix: easymode set --aretomo3-env true" % env_cmd)
        else:
            line('OK', 'easymode ARETOMO3_ENV', repr(env_cmd))

    line('INFO', 'missalignment.mode', '%s%s' % (mode, {
        'off': ' (MissAlignment is skipped)',
        'pretrained': ' (easymode pretrained models, miss-alignment infer)',
        'train': ' (train own models, miss-alignment train; days of GPU time)'}[mode]))
    if mode == 'pretrained':
        cache = os.path.expanduser(str(ma.get('model_cache') or ''))
        ckpts = glob.glob(os.path.join(cache, 'models', '*', 'iter*', 'model.ckpt')) if cache else []
        if len(ckpts) >= 8:
            line('OK', 'MissAlignment pretrained', '%d checkpoints in %s' % (len(ckpts), cache))
        else:
            n_fail += 1
            line('FAIL', 'MissAlignment pretrained', 'not found in %s (run: MISS_ALIGNMENT_CACHE_DIR=%s '
                 'miss-alignment download-models)' % (cache or '(not set)', cache or '<folder>'))

    ww = find_warp_wrapper(resolve_env(envs.get('easymode'), env_paths))
    if ww:
        line('OK', 'warp_wrapper.py (easymode env)', ww)
    else:
        n_warn += 1
        line('WARN', 'warp_wrapper.py (easymode env)', 'not found')

    gpus = list_gpus()
    if gpus is None:
        n_warn += 1
        line('WARN', 'GPUs (nvidia-smi -L)', 'nvidia-smi not available on this machine (fine on a submit node)')
    else:
        visible = os.environ.get('CUDA_VISIBLE_DEVICES')
        line('OK', 'GPUs (nvidia-smi -L)', '%d found%s' % (
            len(gpus), '' if visible is None else ', CUDA_VISIBLE_DEVICES=%s' % visible))
        for g in gpus:
            log('          %s' % g)
        want = (cfg.get('compute') or {}).get('gpus')
        if want:
            bad = [g for g in want if not isinstance(g, int) or g < 0 or g >= len(gpus)]
            if bad:
                n_fail += 1
                line('FAIL', 'compute.gpus', '%s not all present (only %d GPUs)' % (want, len(gpus)))
    return n_fail, n_warn
