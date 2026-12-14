# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode sbatch: script content (cluster rules), 24 h limit, dry-run writes nothing, HPC guard."""

import pytest

from easiermode import cli, slurm


def _yaml(tmp_path, extra=''):
    p = tmp_path / 'easiermode.yaml'
    p.write_text('site: hpc\nproject: {name: demo, src: /x, work: %s}\n%s' % (tmp_path, extra))
    return p


def test_hours():
    assert slurm._hours('12:00:00') == 12
    assert slurm._hours('1-00:00:00') == 24
    assert slurm._hours('1-12') == 36
    assert slurm._hours('90') == 1.5
    assert slurm._hours('soon') is None


def test_script_rules(tmp_path):
    cfg = {'project': {'name': 'demo', 'work': str(tmp_path)}, '_path': str(tmp_path / 'easiermode.yaml')}
    sl = slurm.slurm_settings(cfg)
    text = slurm.script_text(cfg, 'recon', sl, slurm.job_command('recon', cfg['_path'], '00011111', True, None), 'T')
    for line in ('#SBATCH --nodes=1', '#SBATCH --cpus-per-task=16', '#SBATCH --mem=128G', '#SBATCH --time=12:00:00',
                 '#SBATCH --output=%s/slurm/%%x_%%j.out' % tmp_path):
        assert line in text
    assert '--partition' not in text and '--gres' not in text and '--constraint' not in text
    sl['partition'] = 'gpu_lab'
    assert '#SBATCH --partition=gpu_lab' in slurm.script_text(cfg, 'recon', sl, 'true', 'T')
    assert '#SBATCH --exclusive' in text                                  # default: whole node (GPUs are not counted)
    sl['exclusive'] = False
    assert '--exclusive' not in slurm.script_text(cfg, 'recon', sl, 'true', 'T')
    assert 'recon --config %s --steps 00011111 --denoise --apply' % cfg['_path'] in text


def test_dry_run_and_apply(tmp_path, capsys):
    y = _yaml(tmp_path)
    assert cli.main(['sbatch', 'post', '--config', str(y)]) == 0
    assert not (tmp_path / 'slurm').exists()
    assert cli.main(['sbatch', 'recon', '--config', str(y), '--apply']) == 0
    files = list((tmp_path / 'slurm').glob('easiermode_recon_*.sbatch'))
    assert len(files) == 1 and files[0].read_text().startswith('#!/bin/bash')
    assert 'sbatch %s' % files[0] in capsys.readouterr().out


def test_time_limit(tmp_path, capsys):
    y = _yaml(tmp_path, 'slurm: {time_recon: "2-00:00:00"}\n')
    assert cli.main(['sbatch', 'recon', '--config', str(y), '--apply']) == 1
    assert 'allows 24 h' in capsys.readouterr().out
    assert not (tmp_path / 'slurm').exists()


def test_hpc_guard(tmp_path, monkeypatch, capsys):
    y = _yaml(tmp_path)
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    with pytest.raises(SystemExit):
        cli.main(['post', '--config', str(y), '--apply'])
    assert 'easiermode sbatch post' in capsys.readouterr().out
    monkeypatch.setenv('SLURM_JOB_ID', '123')
    assert slurm.hpc_guard({'site': 'hpc'}, 'recon') is None
    assert slurm.hpc_guard({'site': 'workstation'}, 'recon') is None


def test_partition_comes_from_the_settings(tmp_path, monkeypatch):
    """setup inside a GPU session remembers its partition; sbatch uses it when the project config has none."""
    from easiermode import settings
    from test_site import _fake_install
    s = tmp_path / 'settings.yaml'
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(s))
    monkeypatch.setattr(settings, 'easymode_aretomo_plan', lambda values: [])
    tools = str(tmp_path / 'tools')
    _fake_install(tools)
    monkeypatch.setenv('SLURM_JOB_ID', '123')
    monkeypatch.setenv('SLURM_JOB_PARTITION', 'lab_gpu')
    assert settings.run_setup(site='hpc', tools_root=tools, apply=True) == 0
    assert settings.load_settings()['slurm_partition'] == 'lab_gpu'
    monkeypatch.delenv('SLURM_JOB_ID')
    monkeypatch.delenv('SLURM_JOB_PARTITION')
    assert settings.run_setup(site='hpc', tools_root=tools, apply=True) == 0       # outside a job: kept
    assert settings.load_settings()['slurm_partition'] == 'lab_gpu'
    assert slurm.slurm_settings({'slurm': {'partition': None}})['partition'] == 'lab_gpu'
    assert slurm.slurm_settings({'slurm': {'partition': 'other'}})['partition'] == 'other'
    assert settings.run_setup(site='hpc', tools_root=tools, partition='gpu', apply=True) == 0
    assert settings.load_settings()['slurm_partition'] == 'gpu'
