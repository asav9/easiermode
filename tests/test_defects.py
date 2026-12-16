# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode defects: hot/dead camera pixels -> defect map for WarpTools."""

import copy

import numpy as np

from easiermode import defects, progress, recon, wrapper


def _movies(n=10, shape=(120, 160), seed=0):
    rng = np.random.default_rng(seed)
    return [rng.poisson(0.4, shape).astype(np.uint32) for _ in range(n)]


def test_hot_pixel_in_a_few_movies_is_found_a_cosmic_ray_is_not():
    ms = _movies()
    for m in ms[:3]:                 # hot in 3 of 10 movies (hot pixels come and go)
        m[50, 70] += 370
    ms[5][20, 30] += 200             # one-movie event
    r = defects.find_defects(iter(ms), None)
    assert r['hot'][50, 70] and not r['hot'][20, 30]
    assert int(r['hot'].sum()) == 1
    assert defects.grow(r['hot']).sum() == 9


def test_dead_pixel_needs_enough_expected_counts():
    ms = [np.full((60, 60), 5, np.uint32) for _ in range(10)]
    for m in ms:
        m[10, 10] = 0
    r = defects.find_defects(iter(ms), np.ones((60, 60), np.float32))
    assert r['dead'][10, 10] and int(r['dead'].sum()) == 1


def test_gain_is_used_for_the_expected_counts():
    g = np.ones((60, 60), np.float32)
    g[:, 30:] = 0.1                  # a less sensitive half: 10x fewer counts expected there
    ms = [np.where(g > 0.5, 10, 100).astype(np.uint32) for _ in range(5)]   # raw counts ~ 1/gain
    r = defects.find_defects(iter(ms), g)
    assert not r['hot'].any()


def test_set_config_defects_inserts_after_gain(tmp_path):
    p = tmp_path / 'easiermode.yaml'
    p.write_text('acquisition:\n  gain: /w/gain/gain.mrc\nlink:\n')
    defects.set_config_defects(str(p), '/w/gain/defects.mrc')
    assert '  gain: /w/gain/gain.mrc\n  defects: /w/gain/defects.mrc' in p.read_text()
    p.write_text('acquisition:\n  defects: auto   # x\n')
    defects.set_config_defects(str(p), 'none', 'auto: nothing found')
    assert '  defects: none     # auto: nothing found' in p.read_text()
    p.write_text('acquisition:\n  defects: /my/own.mrc\n')
    assert 'NOT changed' in defects.set_config_defects(str(p), '/w/gain/defects.mrc')


def _s(**kw):
    cfg = {'project': {'work': '/w'},
           'acquisition': dict({'apix': 0.925, 'dose_per_tilt': 3.7, 'tilt_axis': -84.2, 'thickness': 3000,
                                'gain': '/w/gain/gain.mrc'}, **kw)}
    s = recon.recon_settings(cfg)
    s['image_size'] = (8184, 11520)
    return s


def test_defect_map_goes_to_warptools_in_both_engines():
    s = _s(defects='/w/gain/defects.mrc')
    c = recon.warp_commands(s)
    assert '--gain_path /w/gain/gain.mrc --defects_path /w/gain/defects.mrc' in c['settings_fs']
    assert '--defects_path /w/gain/defects.mrc' in wrapper.easymode_json(s)['settings_extra']
    for v in ('auto', 'none', None):
        s = _s(defects=v)
        assert '--defects_path' not in recon.warp_commands(s)['settings_fs']
        assert s['defects_auto'] == (v == 'auto')


def _cfg(tmp_path, **acq):
    c = {'project': {'work': str(tmp_path)},
         'acquisition': dict({'apix': 0.925, 'dose_per_tilt': 3.7, 'tilt_axis': -84.2, 'thickness': 3000,
                              'gain': None}, **acq),
         'recon': {'bin': 1, 'tomo_apix': 10.0, 'fix_axis180': False},
         'missalignment': {'mode': 'off'},
         'denoise': {'enabled': False}, 'segment': {'enabled': False}}
    return c


def _finished(tmp_path, cfg):
    w = str(tmp_path)
    progress.record(w, 'START', 'recon', 'steps=11111111 engine=easiermode')
    progress.record(w, 'START', 'steps', '11111111')
    progress.record(w, 'DONE', 'steps', '11111111')
    progress.record(w, 'DONE', 'recon', 'code=0')
    progress.write_snapshot(w, cfg)


def test_old_project_gets_defects_auto_without_a_rerun(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))                        # snapshot without acquisition.defects
    assert progress.rerun_plan(_cfg(tmp_path, defects='auto'))['action'] == 'nothing'


def test_new_defect_map_redoes_the_motion_correction(tmp_path):
    _finished(tmp_path, _cfg(tmp_path, defects='none'))
    p = progress.rerun_plan(_cfg(tmp_path, defects='/w/gain/defects.mrc'))
    assert (p['steps'], p['force_align']) == ('11111111', True) and 'defects' in p['reason']


def test_auto_result_recorded_in_the_run_is_no_change(tmp_path):
    c = _cfg(tmp_path, defects='/w/gain/defects.mrc')        # auto replaced cfg in memory before the snapshot
    _finished(tmp_path, c)
    assert progress.rerun_plan(copy.deepcopy(c))['action'] == 'nothing'


def test_map_is_written_upside_down_for_warptools(tmp_path):
    import mrcfile
    m = np.zeros((6, 8), bool)
    m[1, 2] = True
    defects.write_map(str(tmp_path / 'd.mrc'), m, 0.925)
    d = mrcfile.open(str(tmp_path / 'd.mrc')).data
    assert d.dtype == np.float32 and d[4, 2] == 1 and d.sum() == 1


def _fs(tmp_path, defects_value):
    d = tmp_path / 'warp_frameseries'
    (d / 'average' / 'odd').mkdir(parents=True)
    (d / 'm1.xml').write_text('<a><Param Name="DefectsPath" Value="%s" /></a>' % defects_value)
    return d


def test_old_averages_are_moved_aside_when_the_defect_map_changes(tmp_path):
    d = _fs(tmp_path, '')
    said = []
    dest = recon.set_aside_averages(str(tmp_path), '/w/gain/defects.mrc', 'S1', said.append)
    assert dest and (d / 'average_before_S1' / 'odd').is_dir() and not (d / 'average').exists() and said


def test_averages_stay_when_the_map_is_the_same_or_there_is_no_motion_correction(tmp_path):
    _fs(tmp_path, '/w/gain/defects.mrc')
    assert recon.set_aside_averages(str(tmp_path), '/w/gain/defects.mrc', 'S1', print) is None
    assert recon.set_aside_averages(str(tmp_path / 'nothing'), '/w/gain/defects.mrc', 'S1', print) is None
    d2 = tmp_path / 'b'
    _fs(d2, '')
    assert recon.set_aside_averages(str(d2), None, 'S1', print) is None


def test_old_project_with_defects_none_is_no_change(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))                        # made before defect maps: no map was used
    assert progress.rerun_plan(_cfg(tmp_path, defects='none'))['action'] == 'nothing'


def test_run_defects_auto_on_a_project_that_ran_finds_them_now(tmp_path, monkeypatch):
    from easiermode import run
    import easiermode.defects as dmod
    called = []

    def fake_auto(cfg):
        called.append(1)
        cfg['acquisition']['defects'] = '/w/gain/defects.mrc'
    monkeypatch.setattr(dmod, 'auto_defects', fake_auto)
    no_guard = lambda cfg, what: None
    c = _cfg(tmp_path, defects='auto')
    assert run._defects_now(c, 'auto', no_guard) == 0 and not called          # no motion correction yet: step 1
    _fs(tmp_path, '')                                                          # motion correction without a map
    assert run._defects_now(c, None, no_guard) == 0 and not called            # not asked for
    assert run._defects_now(c, 'auto', lambda cfg, what: 'submit node') == 1 and not called
    assert run._defects_now(c, 'auto', no_guard) == 0 and called
    p = run.plan_again(c)                       # no easiermode_lastrun.json, as in projects from older versions
    assert (p['steps'], p['force_align']) == ('11111111', True) and 'without a defect map' in p['reason']


def test_plan_again_keeps_the_plan_when_the_motion_correction_used_the_same_map(tmp_path):
    from easiermode import run
    _finished(tmp_path, _cfg(tmp_path, defects='/w/gain/defects.mrc'))
    _fs(tmp_path, '/w/gain/defects.mrc')
    assert run.plan_again(_cfg(tmp_path, defects='/w/gain/defects.mrc'))['action'] == 'nothing'
    assert run.plan_again(_cfg(tmp_path, defects='auto'))['steps'] == '11111111'   # snapshot map vs auto: rerun_plan
