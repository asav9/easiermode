# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode resume: the progress journal decides where a stopped run continues; sbatch --chain."""

import os

import pytest

from easiermode import cli, progress


def _cfg(tmp_path, ma='off', axis=True):
    return {'project': {'work': str(tmp_path)}, 'missalignment': {'mode': ma},
            'recon': {'fix_axis180': axis}, '_path': str(tmp_path / 'easiermode.yaml')}


def _j(*rows):
    return [('2026-12-07 10:00:%02d' % i, ev, name, detail) for i, (ev, name, detail) in enumerate(rows)]


START = ('START', 'recon', 'steps=11111111 engine=easymode job=1 host=n1')


def test_no_journal_means_nothing_to_resume(tmp_path):
    assert progress.plan(_cfg(tmp_path), [])['action'] == 'none'


def test_killed_during_motion_restarts_at_step_1(tmp_path):
    p = progress.plan(_cfg(tmp_path), _j(START, ('START', 'steps', '11110000')))
    assert p['action'] == 'recon' and p['steps'] == '11111111'


def test_killed_after_alignment_before_axis_check(tmp_path):
    p = progress.plan(_cfg(tmp_path), _j(START, ('START', 'steps', '11110000'), ('DONE', 'steps', '11110000')))
    assert p['action'] == 'axis+recon' and p['steps'] == '00001111'


def test_stopped_during_missalignment_resumes_without_step_5(tmp_path):
    rows = [START, ('START', 'steps', '11110000'), ('DONE', 'steps', '11110000'), ('START', 'axis', ''),
            ('DONE', 'axis', ''), ('START', 'steps', '00001000'), ('DONE', 'steps', '00001000'),
            ('START', 'ma', 'train'), ('STOP', 'ma', 'train code=130 (interrupted)')]
    p = progress.plan(_cfg(tmp_path, ma='train'), _j(*rows))
    assert p['action'] == 'recon' and p['steps'] == '00000111' and p['first'] == 'ma'


def test_resume_after_resume_keeps_what_was_done(tmp_path):
    rows = [START, ('START', 'steps', '11110000'), ('DONE', 'steps', '11110000'), ('START', 'axis', ''),
            ('DONE', 'axis', ''), ('START', 'steps', '00001000'), ('DONE', 'steps', '00001000'),
            ('START', 'ma', 'train'),                                     # killed (no closing line)
            ('START', 'recon', 'steps=00000111 engine=easymode'), ('START', 'ma', 'train'),
            ('DONE', 'ma', 'train'), ('START', 'steps', '00000111')]      # killed again during 6-8
    p = progress.plan(_cfg(tmp_path, ma='train'), _j(*rows))
    assert p['steps'] == '00000111' and p['first'] == 'step6'


def test_tomograms_done_only_post_left(tmp_path):
    rows = [START, ('START', 'steps', '11110000'), ('DONE', 'steps', '11110000'), ('START', 'axis', ''),
            ('DONE', 'axis', ''), ('START', 'steps', '00001111'), ('DONE', 'steps', '00001111'),
            ('START', 'post', '')]
    assert progress.plan(_cfg(tmp_path), _j(*rows))['action'] == 'post'


def test_everything_done(tmp_path):
    rows = [START, ('START', 'steps', '11110000'), ('DONE', 'steps', '11110000'), ('START', 'axis', ''),
            ('DONE', 'axis', ''), ('START', 'steps', '00001111'), ('DONE', 'steps', '00001111'),
            ('START', 'post', ''), ('DONE', 'post', ''), ('DONE', 'recon', 'code=0')]
    assert progress.plan(_cfg(tmp_path), _j(*rows))['action'] == 'nothing'


def test_real_failure_is_not_resumed_without_force(tmp_path):
    rows = [START, ('START', 'steps', '11110000'), ('FAIL', 'steps', '11110000 code=1'), ('FAIL', 'recon', 'code=1')]
    assert progress.plan(_cfg(tmp_path), _j(*rows))['action'] == 'refuse'
    p = progress.plan(_cfg(tmp_path), _j(*rows), force=True)
    assert p['action'] == 'recon' and p['steps'] == '11111111'


def test_restart_from_alignment_counts_earlier_steps_as_done(tmp_path):
    rows = [('START', 'recon', 'steps=00011111 engine=easymode'), ('START', 'steps', '00010000')]
    p = progress.plan(_cfg(tmp_path), _j(*rows))
    assert p['steps'] == '00011111'


def test_phase_writes_start_and_close(tmp_path):
    assert progress.phase(str(tmp_path), 'post', lambda: 0) == 0
    assert progress.phase(str(tmp_path), 'ma', lambda: 1, 'train') == 1
    assert progress.phase(str(tmp_path), 'steps', lambda: 130, '00000111') == 130
    ev = [(e, n) for _, e, n, _ in progress.read(str(tmp_path))]
    assert ev == [('START', 'post'), ('DONE', 'post'), ('START', 'ma'), ('FAIL', 'ma'),
                  ('START', 'steps'), ('STOP', 'steps')]


def test_resume_command_dry_run(tmp_path, capsys, monkeypatch):
    cfgp = tmp_path / 'easiermode.yaml'
    cfgp.write_text('site: hpc\nproject: {name: demo, src: /x, work: %s}\nmissalignment:\n  mode: "off"\n' % tmp_path)
    progress.record(str(tmp_path), *START)
    progress.record(str(tmp_path), 'START', 'steps', '11110000')
    assert cli.main(['resume', '--config', str(cfgp)]) == 0
    out = capsys.readouterr().out
    assert 'Next     : easiermode recon' in out and '--steps 11111111' in out and 'dry-run' in out
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    with pytest.raises(SystemExit):                                   # site hpc: never on a submit node
        cli.main(['resume', '--config', str(cfgp), '--apply'])


def test_sbatch_chain_writes_three_files(tmp_path, capsys):
    cfgp = tmp_path / 'easiermode.yaml'
    cfgp.write_text('site: hpc\nproject: {name: demo, src: /x, work: %s}\nslurm:\n  time_recon: "08:00:00"\n'
                    % tmp_path)
    assert cli.main(['sbatch', 'recon', '--config', str(cfgp), '--chain', '3', '--apply']) == 0
    files = sorted(os.listdir(tmp_path / 'slurm'))
    assert [f.split('_')[1] for f in files] == ['chain', 'recon', 'resume']
    chain = open(tmp_path / 'slurm' / [f for f in files if 'chain' in f][0]).read()
    assert chain.count('--dependency=afternotok:$j') == 2 and '--kill-on-invalid-dep=yes' in chain
    resume = open(tmp_path / 'slurm' / [f for f in files if 'resume' in f][0]).read()
    assert ' resume --config ' in resume and '#SBATCH --time=08:00:00' in resume
    assert 'bash %s' % (tmp_path / 'slurm') in capsys.readouterr().out
