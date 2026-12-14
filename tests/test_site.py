# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Site detection (Slurm present or not), user settings (tools only) required by init, easiermode setup."""
import os

import yaml

from easiermode import cli, config, settings


def test_without_slurm_is_workstation(monkeypatch):
    monkeypatch.setattr(config.shutil, 'which', lambda name: None)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert config.detect_site() == 'workstation'


def test_with_slurm_is_hpc(monkeypatch):
    monkeypatch.setattr(config.shutil, 'which', lambda name: '/usr/bin/sbatch')
    assert config.detect_site() == 'hpc'


def test_no_lab_paths_built_in():
    import re
    src = open(config.__file__).read() + open(settings.__file__).read()
    assert not re.search(r"['\"]/[A-Za-z]", src), 'absolute path built into config.py or settings.py'


def test_init_refuses_without_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 'none.yaml'))
    raw = tmp_path / 'raw'
    raw.mkdir()
    assert cli.main(['init', '--src', str(raw), '--work', str(tmp_path / 'w'), '--apply']) == 1
    assert 'easiermode setup' in capsys.readouterr().out
    assert not (tmp_path / 'w').exists()


def test_init_takes_envs_from_settings_and_raw_data_from_src(tmp_path, monkeypatch):
    raw = tmp_path / 'lab' / 'ds1'
    raw.mkdir(parents=True)
    s = tmp_path / 's.yaml'
    s.write_text('site: hpc\nenvs: {easymode: /t/envs/easymode, warp: /t/envs/warp, '
                 'missalignment: /t/envs/miss-alignment, aretomo3: /t/AreTomo3/AreTomo3}\n')
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(s))
    assert cli.main(['init', '--src', str(raw), '--work', str(tmp_path / 'w'), '--tilt-axis', '90', '--apply']) == 0
    c = yaml.safe_load((tmp_path / 'w' / 'easiermode.yaml').read_text())
    assert c['project']['raw_root'] == str(raw) and c['project']['src'] == str(raw) and c['site'] == 'hpc'
    assert c['envs']['easymode'] == '/t/envs/easymode' and c['acquisition']['tilt_axis'] == 90
    # a second project with another raw folder, same user settings
    raw2 = tmp_path / 'other_lab' / 'ds9'
    raw2.mkdir(parents=True)
    assert cli.main(['init', '--src', str(raw2), '--work', str(tmp_path / 'w2'), '--apply']) == 0
    assert yaml.safe_load((tmp_path / 'w2' / 'easiermode.yaml').read_text())['project']['raw_root'] == str(raw2)
    # work inside the raw data is refused
    assert cli.main(['init', '--src', str(raw2), '--work', str(raw2 / 'w'), '--apply']) == 1


def test_setup_needs_a_tools_folder(tmp_path, monkeypatch):
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 's.yaml'))
    assert cli.main(['setup', '--site', 'hpc', '--apply']) == 1            # no tools given
    assert cli.main(['setup', '--site', 'workstation', '--apply']) == 1    # existing envs are not guessed
    assert cli.main(['setup', '--site', 'workstation', '--easymode', 'easymode', '--apply']) == 1   # one of four
    assert not (tmp_path / 's.yaml').exists()


def test_setup_writes_then_same_is_ok_then_changed_is_replaced(tmp_path, monkeypatch):
    p = tmp_path / 'cfg' / 's.yaml'
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(p))
    are = tmp_path / 'AreTomo3'
    are.write_text('#!/bin/sh\n')
    os.chmod(are, 0o755)
    for k, exe in (('easymode', 'easymode'), ('warp', 'WarpTools'), ('ma', 'miss-alignment')):
        (tmp_path / k / 'bin').mkdir(parents=True)
        (tmp_path / k / 'bin' / exe).write_text('')
    args = ['setup', '--site', 'workstation', '--easymode', str(tmp_path / 'easymode'),
            '--warp', str(tmp_path / 'warp'), '--missalignment-env', str(tmp_path / 'ma'), '--aretomo3', str(are)]
    assert cli.main(args) == 0 and not p.exists()                       # dry-run
    assert cli.main(args + ['--apply']) == 0
    s = settings.load_settings()
    assert 'raw_root' not in s and s['envs']['warp'] == str(tmp_path / 'warp')
    assert cli.main(args + ['--apply']) == 0 and not (tmp_path / 'cfg' / 's.yaml.bak').exists()   # identical
    assert cli.main(['setup', '--site', 'hpc'] + args[3:] + ['--apply']) == 0                     # changed
    assert (tmp_path / 'cfg' / 's.yaml.bak').exists() and settings.load_settings()['site'] == 'hpc'


def test_tools_root_layout():
    e = settings.tools_root_envs('/x/tools')
    assert e == {'easymode': '/x/tools/envs/easymode', 'warp': '/x/tools/envs/warp',
                 'missalignment': '/x/tools/envs/miss-alignment', 'aretomo3': '/x/tools/AreTomo3/AreTomo3'}


def test_setup_finds_default_tools_folder(tmp_path, monkeypatch):
    """install_tools.sh without --root installs into <repo>/tools; setup then needs no --tools-root."""
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 's.yaml'))
    monkeypatch.setattr(settings.config, 'REPO_DIR', str(tmp_path))
    envs = settings.tools_root_envs(tmp_path / 'tools')
    for k, exe in (('easymode', 'easymode'), ('warp', 'WarpTools'), ('missalignment', 'miss-alignment')):
        os.makedirs(os.path.join(envs[k], 'bin'))
        open(os.path.join(envs[k], 'bin', exe), 'w').close()
    os.makedirs(os.path.dirname(envs['aretomo3']))
    with open(envs['aretomo3'], 'w') as fh:
        fh.write('#!/bin/sh\n')
    os.chmod(envs['aretomo3'], 0o755)
    assert cli.main(['setup', '--site', 'hpc', '--apply']) == 1        # no VERSIONS.txt: not a finished install
    (tmp_path / 'tools' / 'VERSIONS.txt').write_text('warp 2.0.0dev41\n')
    assert cli.main(['setup', '--site', 'hpc', '--apply']) == 0
    assert settings.load_settings()['envs']['warp'] == envs['warp']


def _fake_install(root):
    envs = settings.tools_root_envs(root)
    for k, exe in (('easymode', 'easymode'), ('warp', 'WarpTools'), ('missalignment', 'miss-alignment')):
        os.makedirs(os.path.join(envs[k], 'bin'))
        open(os.path.join(envs[k], 'bin', exe), 'w').close()
    os.makedirs(os.path.dirname(envs['aretomo3']))
    with open(envs['aretomo3'], 'w') as fh:
        fh.write('#!/bin/sh\n')
    os.chmod(envs['aretomo3'], 0o755)
    open(os.path.join(root, 'VERSIONS.txt'), 'w').write('warp 2.0.0dev41\n')
    return envs


def test_lab_member_setup_is_one_command(tmp_path, monkeypatch, capsys):
    """Someone else's install (tools in <their easiermode>/tools, models in <their easiermode>/models): one setup
    line finds the models next to the tools and sets the user's own easymode settings to that AreTomo3."""
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 'me' / 's.yaml'))
    monkeypatch.setattr(settings.config, 'DEFAULT_MA_MODELS', str(tmp_path / 'my_copy' / 'models' / 'missalignment'))
    monkeypatch.setattr(settings, 'read_easymode_settings', lambda: None)
    theirs = tmp_path / 'theirs'
    envs = _fake_install(str(theirs / 'tools'))
    ckpt = theirs / 'models' / 'missalignment' / 'models' / 'easymode-x' / 'iter8'
    ckpt.mkdir(parents=True)
    (ckpt / 'model.ckpt').write_text('')
    ran = []
    real_run = settings.subprocess.run

    def fake_run(c, **k):
        if not str(c[0]).endswith('easymode'):
            return real_run(c, **k)                  # e.g. nvidia-smi of the tool check
        ran.append(c)
        return type('R', (), {'returncode': 0, 'stdout': ''})()
    monkeypatch.setattr(settings.subprocess, 'run', fake_run)
    assert cli.main(['setup', '--site', 'hpc', '--tools-root', str(theirs / 'tools')]) == 0
    assert ran == [] and 'would run:' in capsys.readouterr().out                   # dry-run runs nothing
    assert cli.main(['setup', '--site', 'hpc', '--tools-root', str(theirs / 'tools'), '--apply']) == 0
    exe = os.path.join(envs['easymode'], 'bin', 'easymode')
    assert ran == [[exe, 'set', '--aretomo3-path', envs['aretomo3']], [exe, 'set', '--aretomo3-env', 'true']]
    s = settings.load_settings()
    assert s['missalignment_models'] == str(theirs / 'models' / 'missalignment')


def test_easymode_set_failure_is_a_warning_with_the_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 's.yaml'))
    monkeypatch.setattr(settings, 'read_easymode_settings', lambda: None)
    _fake_install(str(tmp_path / 'tools'))                       # its easymode is an empty, non-executable file
    assert cli.main(['setup', '--site', 'hpc', '--tools-root', str(tmp_path / 'tools'), '--apply']) == 0
    out = capsys.readouterr().out
    assert 'WARN: run these two lines yourself' in out and (tmp_path / 's.yaml').exists()


def test_easymode_already_right_runs_nothing(tmp_path, monkeypatch):
    envs = _fake_install(str(tmp_path / 'tools'))
    monkeypatch.setattr(settings, 'read_easymode_settings',
                        lambda: {'ARETOMO3_PATH': envs['aretomo3'], 'ARETOMO3_ENV': 'true'})
    assert settings.easymode_aretomo_plan(envs) == []
