# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode run - one command from raw data to tomograms: init, link, link check, gain, wrapper, recon
(recon ends with validate, then denoise/segment if switched on).

Every step checks first and refuses on a real problem; run stops at the first step that fails and says which
one. Things that are already done (same config, links already there, gain already written, easymode already
patched) are fine and are skipped by the step itself.

--tools-root <folder>: first runs easiermode setup with that tools folder (once per person; remembered in
~/.easiermode/settings.yaml). Without it and without settings: setup with the tools inside this easiermode
folder (<easiermode>/tools, the default install place), so a new user needs only this one command.

Without --apply: shows the project file that would be written and the plan; nothing is written.
With --apply:
  - workstation, or inside a Slurm job / interactive GPU session: runs every step, the reconstruction included.
  - HPC submit node (site hpc, no Slurm job): runs the light steps, then writes the batch job chain for the
    reconstruction and prints the one line to submit it (easiermode never submits jobs itself).
"""

import os

from .common import Log

STEPS = ('init', 'link', 'link check', 'gain', 'wrapper', 'recon')


def _banner(i, name):
    print('')
    print('=' * 78)
    print('easiermode run: step %d/%d  %s' % (i, len(STEPS), name))
    print('=' * 78)


def _stop(name, code):
    print('')
    print('RESULT: easiermode run stopped at step "%s" (exit code %s). The lines above say why; nothing after '
          'it was run. Fix the cause and run the same command again (finished steps are skipped).' % (name, code))
    return code or 1


def plan_again(cfg):
    """progress.rerun_plan, plus one check it cannot do from its records: the motion correction on disk was made
    with another defect map than the config names (e.g. a project from before defect maps, given one later) ->
    everything again. Read from the warp_frameseries XML, so it works without easiermode_lastrun.json too."""
    from .progress import rerun_plan
    from .recon import defects_value, frameseries_defects
    rp = rerun_plan(cfg)
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    want = defects_value((cfg.get('acquisition') or {}).get('defects'))
    have = frameseries_defects(work)
    norm = lambda p: os.path.abspath(os.path.expanduser(p)) if p else ''
    already = rp.get('steps') == '11111111' and rp.get('force_align')
    if want and have is not None and norm(have) != norm(want) and not already:
        rp = {'action': 'recon', 'steps': '11111111', 'force_align': True,
              'reason': 'the motion correction was made %s, the config now names the defect map %s -> everything '
                        'again (finished movies are redone too)' % ('with ' + have if have else 'without a defect map',
                                                                    want)}
    return rp


def _recon_again(cfg):
    """Reconstruction step of easiermode run: first time all steps; on a project that ran before only what is
    unfinished or what the changed settings need (progress.rerun_plan). Tilt series AreTomo3 cannot align are left
    out by themselves while they are at most 10 % (recon.AUTO_FAILED_MAX)."""
    from .progress import phase
    from .recon import run_recon
    rp = plan_again(cfg)
    print('Reconstruction this time: %s' % rp['reason'])
    if rp['action'] == 'nothing':
        print('Nothing to run. (To redo a part anyway: easiermode recon --steps ..., or easiermode post.)')
        return 0
    if rp['action'] == 'post':
        from .post import run_post
        return run_post(cfg, apply=True)
    if rp['action'] == 'axis+recon':
        import datetime
        from .axis import auto_fix
        work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        axis = float((cfg.get('acquisition') or {}).get('tilt_axis'))
        rc = phase(work, 'axis', lambda: auto_fix(work, axis, 2.0, stamp, print) or 0)
        if rc:
            return rc
    return run_recon(cfg, apply=True, steps=rp['steps'], force_align=rp.get('force_align', False),
                     allow_failed='auto')


def _measure(cfg, cfg_path):
    """run --tilt-axis measure: steps 1-3 (motion/CTF, import, stacks; skipped when the stacks are there), then
    AreTomo3 measures the axis on a few tilt series. The snapshot says tilt_axis 'measure', so the next run with
    the measured --tilt-axis does steps 2-8 (the motion correction is kept)."""
    from . import progress
    from .axis import measure_axis
    from .recon import _stack_dirs, run_recon
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    _banner(6, 'tilt stacks for measuring the tilt axis (recon steps 1-3)')
    tdir = os.path.join(work, 'warp_tiltseries', 'tiltstack')
    if _stack_dirs(work) and all(os.path.isfile(os.path.join(tdir, t, t + '.st')) for t in _stack_dirs(work)):
        print('tilt stacks are there: steps 1-3 skipped')
    else:
        rc = run_recon(cfg, apply=True, steps='11100000', denoise=False, segment=False, allow_failed='auto')
        if rc:
            return _stop('recon steps 1-3', rc)
    _banner(7, 'measure the tilt axis (AreTomo3, full search)')
    rc, res = measure_axis(cfg, apply=True, say=print)
    if rc or not res:
        return _stop('measure', rc or 1)
    progress.write_snapshot(work, cfg, ('full', 'ma', 'tomo'))
    snap = progress.read_snapshot(work)
    snap['full']['acquisition.tilt_axis'] = 'measure'
    import json
    with open(os.path.join(work, progress.SNAPSHOT), 'w') as fh:
        json.dump(snap, fh, indent=1, sort_keys=True)
    print('')
    print('RESULT: measured tilt axis %.1f degrees. Check it (ask your facility if you can), then run the same '
          'easiermode run command again with --tilt-axis %.1f instead of --tilt-axis measure. It keeps the motion '
          'correction and does the rest.' % (res['value'], res['value']))
    return 0


def _defects_now(cfg, given, hpc_guard):
    """run --defects auto on a project that ran before: find the hot/dead pixels now (not at recon step 1, which
    a rerun may not do), so the reconstruction plan sees the new map and redoes everything from motion correction.
    An existing gain/defects.mrc is kept, so asking again changes nothing."""
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    from .recon import frameseries_defects
    if str(given).strip().lower() != 'auto' or frameseries_defects(work) is None:
        return 0                            # no motion correction yet: recon step 1 does it
    if str((cfg.get('acquisition') or {}).get('defects')).strip().lower() != 'auto':
        return 0
    print('')
    print('=' * 78)
    print('easiermode run: defects (--defects auto on a project that ran before)')
    print('=' * 78)
    if hpc_guard(cfg, 'defects'):
        print('ERROR: --defects auto on a project that ran before reads many movies: run this same command in an '
              'interactive GPU session (not on the submit node).')
        return 1
    from .defects import auto_defects
    auto_defects(cfg)
    return 0


def run_all(init_args, apply=False, chain=3, tools_root=None):
    """init_args: keyword arguments of run_init (src, work, apix, dose, ...)."""
    from . import config as cfgmod
    from .init import run_init

    work = os.path.abspath(os.path.expanduser(init_args['work']))
    cfg_path = os.path.join(work, cfgmod.CONFIG_NAME)
    measure = init_args.get('tilt_axis') == 'measure'
    if measure:
        from .init import mdoc_axes
        import statistics
        axes = mdoc_axes(init_args['src'])
        init_args = dict(init_args, tilt_axis=round(statistics.median(axes), 1) if axes else cfgmod.DEFAULT_TILT_AXIS)
        print('--tilt-axis measure: %s is used only for now (from the mdocs); AreTomo3 measures the real one after '
              'the tilt stacks are made.' % init_args['tilt_axis'])

    from .settings import default_tools_root, run_setup, settings_path
    how = 'tools folder from --tools-root'
    if not tools_root and not os.path.isfile(settings_path()) and default_tools_root():
        tools_root, how = default_tools_root(), 'no settings yet: the tools inside this easiermode folder'
    if tools_root:
        _banner(0, 'setup (%s)' % how)
        rc = run_setup(tools_root=tools_root, apply=apply)
        if rc:
            return _stop('setup', rc)
        if not apply and not os.path.isfile(settings_path()):
            print('')
            print('Plan with --apply: setup (above), then %s.' % ', '.join(STEPS))
            print('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply.')
            return 0

    _banner(1, 'init')
    rc = run_init(apply=apply, **init_args)
    if rc:
        return _stop('init', rc)
    if not apply:
        print('')
        print('Plan with --apply: %s.' % ', '.join(STEPS))
        if os.path.isfile(cfg_path):
            try:
                rp = plan_again(cfgmod.load(cfg_path))
                print('Reconstruction this time (project has run before): %s' % rp['reason'])
                if str(init_args.get('defects')).strip().lower() == 'auto':
                    print('--defects auto: hot/dead camera pixels are looked for first (CPU, a few minutes). If a '
                          'defect map is written, everything is done again from motion correction (as long as the '
                          'first run); if none are found, the plan above stays.')
            except Exception as e:          # the plan is only information here
                print('(could not read the earlier runs: %s)' % e)
        print('On an HPC submit node the reconstruction is not run here: a batch job chain of %d jobs is written '
              'and the line to submit it is printed.' % chain)
        print('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply.')
        return 0

    try:
        cfg = cfgmod.load(cfg_path)
    except cfgmod.ConfigError as e:
        print('ERROR: %s' % e)
        return _stop('init', 2)

    from .link import check_link, run_link
    _banner(2, 'link')
    rc = run_link(cfg, apply=True)
    if rc:
        return _stop('link', rc)
    cfg = cfgmod.load(cfg_path)            # link may have filled in values

    _banner(3, 'link check')
    rc = check_link(cfg)
    if rc:
        return _stop('link check', rc)

    _banner(4, 'gain')
    if (cfg.get('acquisition') or {}).get('gain_ref'):
        from .gain import run_gain
        rc = run_gain(cfg, apply=True, orientation='none')
        if rc:
            return _stop('gain', rc)
        cfg = cfgmod.load(cfg_path)
    else:
        print('skipped: no gain reference in the project (acquisition.gain_ref is empty)')

    _banner(5, 'wrapper')
    from .wrapper import _is_shared, run_wrapper, wrapper_state
    env_dir, path, patched = wrapper_state(cfg)
    if path and not patched and _is_shared(path):
        Log()('ERROR: easymode in %s is a SHARED install (other people use it) and is not patched. Ask the '
              'person who maintains it to run: easiermode wrapper --config <a project> --apply' % env_dir)
        return _stop('wrapper', 1)
    rc = run_wrapper(cfg, apply=True)
    if rc:
        return _stop('wrapper', rc)

    from .slurm import hpc_guard
    rc = _defects_now(cfg, init_args.get('defects'), hpc_guard)
    if rc:
        return _stop('defects', rc)
    if measure:
        if hpc_guard(cfg, 'recon'):
            print('ERROR: --tilt-axis measure needs a GPU: run this same command in an interactive GPU session.')
            return _stop('measure', 1)
        return _measure(cfg, cfg_path)
    if hpc_guard(cfg, 'recon'):
        from .slurm import run_sbatch
        _banner(6, 'recon (HPC submit node: batch job chain)')
        from .recon import run_recon
        rc = run_recon(cfg, apply=False, gpu_check=False)  # checks everything (but the GPU) before the job
        if rc:
            return _stop('recon check', rc)
        rc = run_sbatch(cfg, job='recon', apply=True, chain=chain)
        if rc:
            return _stop('recon job', rc)
        print('')
        print('RESULT: everything is prepared. Submit the reconstruction with the "submit" line above, then check '
              'with: easiermode status --config %s' % cfg_path)
        print('Prefer an interactive GPU session (salloc / srun --pty, or a desktop session on a GPU node)? Then do not '
              'submit: open the session and run this same command there; it skips the finished steps and runs the '
              'reconstruction directly.')
        return 0

    _banner(6, 'recon')
    rc = _recon_again(cfg)
    if rc:
        return _stop('recon', rc)
    vdir = os.path.join(work, 'validation')
    print('')
    print('Validation (written after the reconstruction): %s' % os.path.join(vdir, 'report.html'))
    print('  tilt series that passed every check: %s' % os.path.join(vdir, 'pass_list.txt'))
    print('RESULT: easiermode run finished. Results: easiermode status --config %s' % cfg_path)
    return 0
