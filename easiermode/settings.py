# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""User settings (~/.easiermode/settings.yaml): where the user's tools are (raw data is given per project).

Nothing lab-specific is built into easiermode. Each user writes this file once with `easiermode setup`; `easiermode init`
refuses to run without it. Projects (easiermode.yaml) copy the values, so later commands do not need it.
EASIERMODE_SETTINGS (environment variable) points to another file (used by the tests).
"""

import datetime
import glob
import os
import subprocess

import yaml

from . import __version__
from . import config
from .common import Log
from .tools import EASYMODE_SETTINGS, check_tools, read_easymode_settings

ENV_KEYS = ('easymode', 'warp', 'missalignment', 'aretomo3')
class SettingsError(Exception):
    pass


def settings_path():
    return os.path.abspath(os.path.expanduser(os.environ.get('EASIERMODE_SETTINGS') or '~/.easiermode/settings.yaml'))


def tools_root_envs(root):
    """Env paths of an install made by scripts/install_tools.sh --root <root>."""
    root = os.path.abspath(os.path.expanduser(root))
    return {'easymode': os.path.join(root, 'envs', 'easymode'), 'warp': os.path.join(root, 'envs', 'warp'),
            'missalignment': os.path.join(root, 'envs', 'miss-alignment'),
            'aretomo3': os.path.join(root, 'AreTomo3', 'AreTomo3')}


def load_settings():
    """Return the user settings dict. Raises SettingsError with what to do if missing or incomplete."""
    path = settings_path()
    how = ('once per person, tell easiermode where the tools are: add --tools-root <tools folder> to the same '
           'easiermode run command (or run: easiermode setup --tools-root <tools folder> --apply). The tools folder '
           'is the one with VERSIONS.txt: your own install, or ask the person who installed the tools for your lab '
           '(QUICKSTART.md)')
    if not os.path.isfile(path):
        raise SettingsError('no user settings file %s: %s' % (path, how))
    try:
        with open(path) as fh:
            s = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError) as e:
        raise SettingsError('user settings file %s cannot be read (%s): fix it or %s' % (path, e, how))
    missing = [k for k in ('site',) if not s.get(k)]
    missing += ['envs.%s' % k for k in ENV_KEYS if not (s.get('envs') or {}).get(k)]
    if missing:
        raise SettingsError('user settings file %s lacks %s: %s' % (path, ', '.join(missing), how))
    if s['site'] not in ('workstation', 'hpc'):
        raise SettingsError('site in %s must be workstation or hpc, not %r' % (path, s['site']))
    s.setdefault('missalignment_models', config.DEFAULT_MA_MODELS)
    s.setdefault('slurm_partition', None)
    s['_path'] = path
    return s


TEMPLATE = """\
# easiermode user settings. Written by easiermode setup ({version}) on {date}. Used by easiermode init.
# Change with: easiermode setup ... --apply (the old file is kept as .bak) (or edit by hand).
site: {site}                 # workstation | hpc (hpc: recon/post run only inside Slurm jobs)
envs:                        # conda env name or absolute env path; aretomo3 = executable
  easymode: {easymode}
  warp: {warp}
  missalignment: {missalignment}
  aretomo3: {aretomo3}
missalignment_models: {models}
slurm_partition: {partition}         # partition of your GPU nodes for sbatch jobs (null: none); easiermode setup --partition
"""


def default_tools_root():
    """<easiermode>/tools if a finished install is there (install_tools.sh without --root), else None."""
    root = os.path.join(config.REPO_DIR, 'tools')
    return root if os.path.isfile(os.path.join(root, 'VERSIONS.txt')) else None


def _has_models(d):
    return bool(glob.glob(os.path.join(d, 'models', '*', 'iter8', 'model.ckpt')))


def find_models(tools_root=None, models=None):
    """MissAlignment pretrained models: given, else this easiermode folder, else next to the tools folder (where the
    person who installed the tools has them: <their easiermode>/models next to <their easiermode>/tools).
    Returns (folder, note)."""
    if models:
        return os.path.abspath(os.path.expanduser(models)), 'given with --models'
    cands = [config.DEFAULT_MA_MODELS]
    if tools_root:
        root = os.path.abspath(os.path.expanduser(str(tools_root)))
        cands += [os.path.join(root, 'models', 'missalignment'),
                  os.path.join(os.path.dirname(root.rstrip(os.sep)), 'models', 'missalignment')]
    for c in cands:
        if _has_models(c):
            return c, 'found'
    return config.DEFAULT_MA_MODELS, ('not found (only needed for missalignment.mode pretrained; '
                                      'give --models <folder> if you want it)')


def easymode_aretomo_plan(values):
    """easymode set commands needed so that YOUR ~/easymode/settings.txt uses the AreTomo3 of this install."""
    env, are = values.get('easymode'), values.get('aretomo3')
    if not env or not are or not os.path.isabs(str(env)):
        return []
    exe = os.path.join(str(env), 'bin', 'easymode')
    s = read_easymode_settings() or {}
    cmds = []
    if os.path.realpath(os.path.expanduser(str(s.get('ARETOMO3_PATH') or ''))) != os.path.realpath(str(are)):
        cmds.append([exe, 'set', '--aretomo3-path', str(are)])
    if str(s.get('ARETOMO3_ENV') or '').strip() != 'true':
        cmds.append([exe, 'set', '--aretomo3-env', 'true'])
    return cmds


def _old_settings(path):
    try:
        with open(path) as fh:
            return yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return {}


def pick_partition(given, old):
    """Slurm partition of the GPU nodes: given, else the one of the Slurm job we run in (an interactive GPU
    session), else the one already in the settings. Returns (value or None, note)."""
    if given:
        return given, 'given with --partition'
    here = os.environ.get('SLURM_JOB_PARTITION')
    if here and os.environ.get('SLURM_JOB_ID'):
        return here, 'the partition of this Slurm job (%s)' % os.environ['SLURM_JOB_ID']
    if old.get('slurm_partition'):
        return old['slurm_partition'], 'kept from the settings file'
    return None, ('sbatch jobs then name no partition; run setup inside a GPU session, or give '
                  '--partition <name>')


def run_setup(site=None, tools_root=None, envs=None, models=None, apply=False, replace=False, partition=None):
    """Write ~/.easiermode/settings.yaml (dry-run unless apply). envs: dict of explicit values (None = not given)."""
    path = settings_path()
    site = site or config.detect_site()
    log = Log()
    log.header('setup', 'APPLY' if apply else 'DRY-RUN', settings=path, site=site)
    problems = []
    given = {k: v for k, v in (envs or {}).items() if v}
    default_root = os.path.join(config.REPO_DIR, 'tools')
    if not tools_root and not given and default_tools_root():
        tools_root = default_root          # made by scripts/install_tools.sh with its default --root
    if tools_root:
        values = tools_root_envs(tools_root)
        source = 'install in %s' % tools_root
    else:
        # no guessing from envs that happen to exist: easiermode uses its own tested install (USER_GUIDE.md 3c)
        values = {}
        source = None
        if set(given) != set(ENV_KEYS):
            problems.append(('no tools in %s: run scripts/install_tools.sh --apply first, or give --tools-root '
                             '<folder made by it> (your own or a shared one); existing envs are not reused on purpose '
                             '(versions). Experts only: all of --easymode --warp --missalignment-env --aretomo3')
                            % default_root)
    values.update(given)
    if given:
        source = (source + ', ' if source else '') + 'given: ' + ', '.join(sorted(given))
    models, models_note = find_models(tools_root, models)
    em_cmds = easymode_aretomo_plan(values) if tools_root else []
    partition, partition_note = pick_partition(partition, _old_settings(path))
    text = TEMPLATE.format(version=__version__, date=datetime.date.today().isoformat(), site=site,
                           models=models, partition=partition or 'null',
                           **{k: values.get(k) for k in ENV_KEYS})
    same = False
    if os.path.exists(path):
        def _strip(t):
            return [l for l in t.splitlines() if not l.startswith('#')]
        with open(path) as fh:
            same = _strip(fh.read()) == _strip(text)
    log('')
    log('[1] Settings that will be written (tools: %s):' % (source or 'not set'))
    log('')
    for l in text.rstrip('\n').split('\n'):
        log('    ' + l)
    if values:
        log('')
        log('[2] Tools:')
        cfg = {'envs': values, 'missalignment': {'mode': 'off'}}   # MissAlignment optional
        n_fail, n_warn = check_tools(cfg, log)
        log('    tools: %d FAIL, %d WARN' % (n_fail, n_warn))
        if n_fail:
            problems.append('%d tool(s) not found; install them first or give their locations' % n_fail)
    log('')
    log('[3] MissAlignment pretrained models: %s (%s)' % (models, models_note))
    log('[4] Slurm partition for sbatch jobs: %s (%s)' % (partition or 'none', partition_note))
    log('[5] easymode settings (%s, your own file):' % EASYMODE_SETTINGS)
    if not tools_root:
        log('    not touched (no tools folder)')
    elif not em_cmds:
        log('    already use the AreTomo3 of this install')
    else:
        old_are = str((read_easymode_settings() or {}).get('ARETOMO3_PATH') or '').strip()
        # only a real, existing AreTomo3 counts (easymode's own default points to a path that does not exist here)
        if old_are and os.path.exists(os.path.expanduser(old_are)) and any('--aretomo3-path' in c for c in em_cmds):
            log('    WARNING: your easymode settings use another AreTomo3 now (%s). easiermode is not meant for '
                'people who use easymode on its own: after this, your own easymode runs use the AreTomo3 of '
                'easiermode. If you use easymode on its own, stop here (do not add --apply).' % old_are)
        for c in em_cmds:
            log('    %s %s' % ('run:' if apply else 'would run:', ' '.join(c)))
    log('')
    for p in problems:
        log('ERROR: %s' % p)
    if problems:
        log('RESULT: problems found. Nothing was written.')
        return 1
    if apply and em_cmds:
        for c in em_cmds:
            try:
                r = subprocess.run(c, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                   timeout=600)
                ok, out = r.returncode == 0, r.stdout
            except (OSError, subprocess.SubprocessError) as e:
                ok, out = False, str(e)
            if not ok:
                log('WARN: this did not work: %s' % ' '.join(c))
                for l in (out or '').strip().splitlines()[-5:]:
                    log('    ' + l)
                log('WARN: run these two lines yourself (USER_GUIDE.md 3d):')
                for cc in em_cmds:
                    log('    %s' % ' '.join(cc))
                break
        else:
            log('easymode settings now use %s' % values.get('aretomo3'))
    if same:
        log('RESULT: %s already has these settings (already identical). Nothing to change.' % path)
        return 0
    if not apply:
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply to write %s%s'
            % (path, ' (the old file is kept as .bak)' if os.path.exists(path) else ''))
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.replace(path, path + '.bak')
        log('old settings kept as %s.bak' % path)
    with open(path, 'w') as fh:
        fh.write(text)
    log('RESULT: wrote %s. Next, per project: easiermode init --src <raw dataset folder> --work <folder> ...' % path)
    return 0
