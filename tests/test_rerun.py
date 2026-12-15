# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode run on a project that ran before: only what is unfinished or what changed settings need."""

import copy
import os

from easiermode import progress, recon


def _cfg(tmp_path, **kw):
    c = {'project': {'work': str(tmp_path)},
         'acquisition': {'apix': 0.925, 'dose_per_tilt': 3.7, 'tilt_axis': -84.2, 'thickness': 3000, 'gain': None},
         'recon': {'bin': 1, 'tomo_apix': 10.0, 'fix_axis180': False},
         'missalignment': {'mode': 'off'},
         'denoise': {'enabled': True, 'method': 'iso', 'tta': 4},
         'segment': {'enabled': False, 'features': ['membrane'], 'input': 'raw', 'tta': 2}}
    for k, v in kw.items():
        sec, key = k.split('__')
        c[sec][key] = v
    return c


def _finished(tmp_path, cfg):
    w = str(tmp_path)
    progress.record(w, 'START', 'recon', 'steps=11111111 engine=easiermode')
    progress.record(w, 'START', 'steps', '11111111')
    progress.record(w, 'DONE', 'steps', '11111111')
    progress.record(w, 'START', 'post')
    progress.record(w, 'DONE', 'post')
    progress.record(w, 'DONE', 'recon', 'code=0')
    progress.write_snapshot(w, cfg)


def test_first_run_does_everything(tmp_path):
    assert progress.rerun_plan(_cfg(tmp_path))['steps'] == '11111111'


def test_nothing_changed_runs_nothing(tmp_path):
    c = _cfg(tmp_path)
    _finished(tmp_path, c)
    assert progress.rerun_plan(copy.deepcopy(c))['action'] == 'nothing'


def test_missalignment_turned_on_runs_steps_5_to_8(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, missalignment__mode='pretrained'))
    assert (p['action'], p['steps']) == ('recon', '00001111') and 'MissAlignment' in p['reason']


def test_thickness_runs_step_8_only(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, acquisition__thickness=2000))
    assert (p['action'], p['steps']) == ('recon', '00000001') and 'thickness' in p['reason']


def test_denoise_method_runs_post_only(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, denoise__method='ddw'))
    assert p['action'] == 'post' and 'denoise.method' in p['reason']


def test_dose_runs_everything_with_new_alignment(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, acquisition__dose_per_tilt=3.0))
    assert p['steps'] == '11111111' and p['force_align'] and 'dose_per_tilt' in p['reason']


def test_unfinished_run_continues_where_it_stopped(tmp_path):
    w = str(tmp_path)
    progress.record(w, 'START', 'recon', 'steps=11111111 engine=easiermode')
    progress.record(w, 'START', 'steps', '11110000')
    progress.record(w, 'DONE', 'steps', '11110000')
    progress.record(w, 'START', 'steps', '00001000')
    progress.record(w, 'FAIL', 'steps', '00001000 code=1')
    progress.record(w, 'FAIL', 'recon', 'code=1')
    p = progress.rerun_plan(_cfg(tmp_path))
    assert (p['action'], p['steps']) == ('recon', '00001111') and 'did not finish' in p['reason']


def test_turning_missalignment_on_is_a_change_not_an_unfinished_run(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, missalignment__mode='pretrained'))
    assert 'did not finish' not in p['reason']


class _Runner:
    def __init__(self):
        self.said = []

    def say(self, msg=''):
        self.said.append(msg)

    def run(self, *a, **k):
        return 0, ''


def _stacks(tmp_path, n):
    for i in range(n):
        os.makedirs(tmp_path / 'warp_tiltseries' / 'tiltstack' / ('TS_%d' % i), exist_ok=True)


def test_auto_leaves_out_a_few_failed_tilt_series(tmp_path, monkeypatch):
    _stacks(tmp_path, 20)
    monkeypatch.setattr(recon, 'run_aretomo', lambda *a, **k: (19, ['TS_0']))
    monkeypatch.setattr(recon, 'report_axes', lambda *a, **k: None)
    monkeypatch.setattr(recon, 'check_outputs', lambda *a, **k: [])
    r = _Runner()
    s = {'work': str(tmp_path), '_settings_done': True}
    assert recon._one_step(s, {}, 4, r, [0], False, 'auto') == 0
    assert any('LEFT OUT' in x for x in r.said)
    assert recon._one_step(s, {}, 4, r, [0], False, False) == 1          # recon without --allow-failed: stop


def test_auto_stops_when_many_failed(tmp_path, monkeypatch):
    _stacks(tmp_path, 20)
    monkeypatch.setattr(recon, 'run_aretomo', lambda *a, **k: (15, ['TS_%d' % i for i in range(5)]))
    monkeypatch.setattr(recon, 'report_axes', lambda *a, **k: None)
    r = _Runner()
    s = {'work': str(tmp_path), '_settings_done': True}
    assert recon._one_step(s, {}, 4, r, [0], False, 'auto') == 1
    assert any('setup problem' in x for x in r.said)


def test_after_a_finished_short_run_only_the_settings_decide(tmp_path):
    w = str(tmp_path)
    c = _cfg(tmp_path, missalignment__mode='pretrained', acquisition__thickness=2000)
    _finished(tmp_path, c)
    # a finished step-8-only run with MissAlignment on records 'ma' after step 8's START: not unfinished
    progress.record(w, 'START', 'recon', 'steps=00000001 engine=easiermode')
    progress.record(w, 'START', 'ma', 'pretrained')
    progress.record(w, 'DONE', 'ma', 'pretrained')
    progress.record(w, 'START', 'steps', '00000001')
    progress.record(w, 'DONE', 'steps', '00000001')
    progress.record(w, 'DONE', 'recon', 'code=0')
    assert progress.rerun_plan(copy.deepcopy(c))['action'] == 'nothing'
    p = progress.rerun_plan(_cfg(tmp_path, missalignment__mode='off', acquisition__thickness=2000))
    assert p['steps'] == '00001111'


def test_unfinished_denoise_after_a_finished_recon_runs_post(tmp_path):
    w = str(tmp_path)
    c = _cfg(tmp_path)
    _finished(tmp_path, c)
    progress.record(w, 'START', 'post')
    progress.record(w, 'STOP', 'post', 'code=130')
    assert progress.rerun_plan(copy.deepcopy(c))['action'] == 'post'


def test_tilt_axis_change_keeps_motion_correction(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))
    p = progress.rerun_plan(_cfg(tmp_path, acquisition__tilt_axis=-95.0))
    assert (p['steps'], p['force_align']) == ('01111111', True)
    p = progress.rerun_plan(_cfg(tmp_path, recon__aretomo_axis='refine'))
    assert p['steps'] == '01111111'


def test_new_aretomo_axis_setting_is_no_change_for_old_projects(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))                     # snapshot without recon.aretomo_axis
    assert progress.rerun_plan(_cfg(tmp_path, recon__aretomo_axis='fixed'))['action'] == 'nothing'


def test_axis_consensus_drops_far_from_90_and_averages():
    from easiermode.axis import axis_consensus, fold180, pick_spread
    assert round(fold180(95.8), 1) == -84.2 and round(fold180(-84.2), 1) == -84.2
    r = axis_consensus({'a': -84.0, 'b': 96.0, 'c': -84.5, 'd': -83.5, 'e': -35.7, 'f': 28.7})
    assert r['dropped'] == ['e', 'f'] and not r['all_far']
    assert (r['value'], r['same_dir']) == (-84.0, 3)                   # mean of -84, -84, -84.5, -83.5
    r = axis_consensus({'a': 89.5, 'b': -89.7, 'c': 89.8})             # around +-90: no jump
    assert not r['dropped'] and abs(abs(r['value']) - 89.8) < 0.3
    r = axis_consensus({'a': 2.0, 'b': 3.0, 'c': -84.0})               # most far from 90: nothing dropped, reported
    assert r['all_far'] and not r['dropped']
    picked = pick_spread(list('abcdefghij'), 3)
    assert len(picked) == 3 and picked[0] == 'a' and picked[-1] == 'j'


def test_measured_snapshot_then_measured_axis_runs_steps_2_to_8(tmp_path):
    import json
    c = _cfg(tmp_path, acquisition__tilt_axis=84.3)
    _finished(tmp_path, c)
    p = os.path.join(str(tmp_path), progress.SNAPSHOT)
    snap = json.load(open(p))
    snap['full']['acquisition.tilt_axis'] = 'measure'
    json.dump(snap, open(p, 'w'))
    for axis in (84.3, -95.6):              # also when the measured value equals the temporary one
        assert progress.rerun_plan(_cfg(tmp_path, acquisition__tilt_axis=axis))['steps'] == '01111111'
