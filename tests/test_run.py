# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode run: all steps in one command, stopping at the first real problem."""

import os

from easiermode import cli, recon, slurm, wrapper

from test_v01 import make_raw


def _args(raw, work, *extra):
    return ['run', '--src', raw, '--work', work, '--apix', '0.925', '--dose', '3.7'] + list(extra)


def _fake_tools(monkeypatch, calls):
    monkeypatch.setattr(wrapper, 'wrapper_state', lambda cfg: ('/x/env', '/x/warp_wrapper.py', True))
    monkeypatch.setattr(wrapper, 'run_wrapper', lambda cfg, apply=False: calls.append('wrapper') or 0)
    monkeypatch.setattr(recon, 'run_recon', lambda cfg, apply=False, **k: calls.append(('recon', apply)) or 0)


def test_dry_run_writes_nothing(tmp_path):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    assert cli.main(_args(raw, work)) == 0
    assert not os.path.exists(work)


def test_apply_runs_every_step_on_a_workstation(tmp_path, monkeypatch, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    calls = []
    _fake_tools(monkeypatch, calls)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert cli.main(_args(raw, work, '--apply')) == 0
    assert calls == ['wrapper', ('recon', True)]
    assert len(os.listdir(os.path.join(work, 'mdoc_clean'))) == 2
    assert 'easiermode run finished' in capsys.readouterr().out
    # same command again: everything already done is fine
    assert cli.main(_args(raw, work, '--apply')) == 0


def test_hpc_submit_node_writes_the_job_chain_instead(tmp_path, monkeypatch, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    calls = []
    _fake_tools(monkeypatch, calls)
    monkeypatch.setattr(slurm, 'run_sbatch', lambda cfg, job, apply, chain: calls.append(('sbatch', chain)) or 0)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert cli.main(_args(raw, work, '--site', 'hpc', '--chain', '2', '--apply')) == 0
    assert calls == ['wrapper', ('recon', False), ('sbatch', 2)]
    out = capsys.readouterr().out
    assert 'Submit the reconstruction' in out and 'Prefer an interactive GPU session' in out


def test_stops_at_the_failing_step(tmp_path, monkeypatch, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw, drop_movie=True)                                       # a missing frame: link refuses
    calls = []
    _fake_tools(monkeypatch, calls)
    assert cli.main(_args(raw, work, '--apply')) == 1
    assert calls == [] and 'stopped at step "link"' in capsys.readouterr().out


def test_shared_unpatched_easymode_stops(tmp_path, monkeypatch, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    calls = []
    _fake_tools(monkeypatch, calls)
    monkeypatch.setattr(wrapper, 'wrapper_state', lambda cfg: ('/x/env', '/x/warp_wrapper.py', False))
    monkeypatch.setattr(wrapper, '_is_shared', lambda p: True)
    assert cli.main(_args(raw, work, '--apply')) == 1
    assert calls == [] and 'stopped at step "wrapper"' in capsys.readouterr().out


def test_thickness_option_goes_into_the_config(tmp_path, capsys):
    import yaml
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    init = ['init'] + _args(raw, work)[1:]
    assert cli.main(init + ['--thickness', '2000', '--apply']) == 0
    with open(os.path.join(work, 'easiermode.yaml')) as fh:
        assert yaml.safe_load(fh)['acquisition']['thickness'] == 2000
    assert '2000 A (given with --thickness)' in capsys.readouterr().out
    assert cli.main(init + ['--thickness', '30']) != 0                  # 30 A: surely a unit mix-up (nm?)


def test_tools_root_does_setup_first(tmp_path, monkeypatch, capsys):
    """A new user: no settings yet; run --tools-root writes them, then goes on."""
    from easiermode import settings
    from test_site import _fake_install
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    s = tmp_path / 'new_user' / 'settings.yaml'
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(s))
    monkeypatch.setattr(settings, 'easymode_aretomo_plan', lambda values: [])
    tools = str(tmp_path / 'lab_tools')
    _fake_install(tools)
    assert cli.main(_args(raw, work, '--tools-root', tools)) == 0              # dry-run: nothing written
    assert not s.exists() and not os.path.exists(work)
    assert 'Plan with --apply: setup' in capsys.readouterr().out
    calls = []
    _fake_tools(monkeypatch, calls)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert cli.main(_args(raw, work, '--tools-root', tools, '--site', 'workstation', '--apply')) == 0
    assert s.exists() and settings.load_settings()['envs']['warp'] == os.path.join(tools, 'envs', 'warp')
    assert calls == ['wrapper', ('recon', True)]


def test_without_settings_the_message_names_tools_root(tmp_path, monkeypatch, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 'none.yaml'))
    assert cli.main(_args(raw, work, '--apply')) == 1
    assert '--tools-root <tools folder>' in capsys.readouterr().out


def test_run_without_settings_uses_the_tools_in_this_folder(tmp_path, monkeypatch, capsys):
    """No setup done, tools installed in <easiermode>/tools (default place): run writes the settings itself."""
    from easiermode import settings
    from test_site import _fake_install
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    s = tmp_path / 'new_user' / 'settings.yaml'
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(s))
    monkeypatch.setattr(settings.config, 'REPO_DIR', str(tmp_path / 'easiermode'))
    monkeypatch.setattr(settings, 'easymode_aretomo_plan', lambda values: [])
    _fake_install(str(tmp_path / 'easiermode' / 'tools'))
    calls = []
    _fake_tools(monkeypatch, calls)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert cli.main(_args(raw, work, '--site', 'workstation', '--apply')) == 0
    assert 'no settings yet: the tools inside this easiermode folder' in capsys.readouterr().out
    assert settings.load_settings()['envs']['warp'] == str(tmp_path / 'easiermode' / 'tools' / 'envs' / 'warp')
    assert calls == ['wrapper', ('recon', True)]
