# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""After each step: did it leave its files, did AreTomo3 really align, did step 5 really import the alignment?"""

import os
import time

import mrcfile
import numpy as np

from easiermode import recon

APIX = 1.85
TILTS = [-6.0, -3.0, 0.0, 3.0, 6.0, 9.0]


def _aln(shifts):
    head = '# AreTomo Alignment / Priims bprmMn\n# RawSize = 100 100 %d\n' % len(TILTS)
    rows = ''.join('%5d %10.4f %10.5f %10.3f %10.3f 1.00 1.00 1.00 0.00 %8.2f\n'
                   % (i + 1, -84.2, 1.0, sx, sy, t) for i, (t, (sx, sy)) in enumerate(zip(TILTS, shifts)))
    return head + rows


def _xml(rot, ox, oy):
    j = lambda v: '\n'.join('%g' % x for x in v)
    return ('<TiltSeries>\n<Angles>%s</Angles>\n<AxisAngle>%s</AxisAngle>\n<AxisOffsetX>%s</AxisOffsetX>\n'
            '<AxisOffsetY>%s</AxisOffsetY>\n</TiltSeries>\n' % (j(TILTS), j(rot), j(ox), j(oy)))


def _project(tmp_path, n_movies=6, stale=False, zero=False, imported=True, tomo=True):
    w = tmp_path
    for d in ('mdoc_clean', 'raw_frames', 'warp_frameseries', 'tomostar', 'warp_tiltseries/tiltstack/TS_1',
              'warp_tiltseries/reconstruction'):
        os.makedirs(w / d, exist_ok=True)
    (w / 'mdoc_clean' / 'TS_1.mrc.mdoc').write_text('x')
    for i in range(6):
        (w / 'raw_frames' / ('TS_1_%03d.tif' % i)).write_text('x')
    for i in range(n_movies):
        (w / 'warp_frameseries' / ('TS_1_%03d.xml' % i)).write_text('x')
    (w / 'tomostar' / 'TS_1.tomostar').write_text('x')
    (w / 'warp_tiltseries' / 'TS_1.xml').write_text('x')
    d = w / 'warp_tiltseries' / 'tiltstack' / 'TS_1'
    shifts = [(0.0, 0.0)] * len(TILTS) if zero else [(1.5 * i - 3, 10.0 - i) for i in range(len(TILTS))]
    (d / 'TS_1.aln').write_text(_aln(shifts))
    with mrcfile.new(str(d / 'TS_1.st')) as m:
        m.set_data(np.zeros((2, 4, 4), np.float32))
        m.voxel_size = APIX
    old, new = time.time() - 100, time.time()
    os.utime(d / 'TS_1.st', (old, old) if not stale else (new, new))
    os.utime(d / 'TS_1.aln', (new, new) if not stale else (old, old))
    if imported:
        (w / 'warp_tiltseries' / 'TS_1.xml').write_text(_xml([-84.2] * 6, [s[0] * APIX for s in shifts],
                                                             [s[1] * APIX for s in shifts]))
    else:
        (w / 'warp_tiltseries' / 'TS_1.xml').write_text(_xml([-84.2] * 6, [0] * 6, [0] * 6))
    if tomo:
        (w / 'warp_tiltseries' / 'reconstruction' / 'TS_1_10.00Apx.mrc').write_text('x')
    return str(w)


def test_everything_there(tmp_path):
    assert recon.check_outputs(_project(tmp_path), '11111111', '.tif') == []


def test_empty_run_is_caught(tmp_path):
    w = tmp_path
    os.makedirs(w / 'mdoc_clean')
    os.makedirs(w / 'raw_frames')
    (w / 'mdoc_clean' / 'TS_1.mrc.mdoc').write_text('x')
    (w / 'raw_frames' / 'TS_1_000.tif').write_text('x')
    probs = ' | '.join(recon.check_outputs(str(w), '11111111', '.tif'))
    for step in ('step 1', 'step 2', 'step 3', 'step 4', 'step 5', 'step 8'):
        assert step in probs


def test_one_bad_tilt_is_harmless_but_many_are_not(tmp_path):
    assert recon.check_outputs(_project(tmp_path / 'a', n_movies=6), '10000000', '.tif') == []
    probs = recon.check_outputs(_project(tmp_path / 'b', n_movies=2), '10000000', '.tif')
    assert len(probs) == 1 and '4 of 6 movies' in probs[0]


def test_old_alignment_is_caught(tmp_path):
    probs = recon.check_outputs(_project(tmp_path, stale=True), '00010000', '.tif')
    assert len(probs) == 1 and 'older than its tilt stack' in probs[0]


def test_zero_shifts_are_caught(tmp_path):
    probs = recon.check_outputs(_project(tmp_path, zero=True), '00010000', '.tif')
    assert len(probs) == 1 and 'did not align' in probs[0]


def test_import_that_did_not_happen_is_caught(tmp_path):
    probs = recon.check_outputs(_project(tmp_path, imported=False), '00001000', '.tif')
    assert len(probs) == 1 and 'import did not happen' in probs[0]


def test_missing_tomogram_is_caught(tmp_path):
    probs = recon.check_outputs(_project(tmp_path, tomo=False), '00000001', '.tif')
    assert len(probs) == 1 and 'tomograms missing' in probs[0]


class _SilentRunner:
    """A tool that exits 0 and prints nothing, without doing anything (the case that used to pass)."""
    def __init__(self):
        self.said = []

    def run(self, cmd, warp=True, capture=False, tag=''):
        return 0, ''

    def say(self, msg=''):
        self.said.append(msg)


def test_step_that_exits_0_without_output_stops_the_run(tmp_path):
    w = tmp_path
    for d in ('mdoc_clean', 'raw_frames'):
        os.makedirs(w / d)
    (w / 'mdoc_clean' / 'TS_1.mrc.mdoc').write_text('x')
    (w / 'raw_frames' / 'TS_1_000.tif').write_text('x')
    r = _SilentRunner()
    s = {'work': str(w), '_settings_done': True}
    c = {i: 'tool step %d' % i for i in range(1, 9)}
    for step in (1, 2, 3):
        assert recon._one_step(s, c, step, r, [0], False, False) == 1
    assert any('output check failed' in x for x in r.said)


def test_few_failed_movies_are_accepted():
    assert recon.few_failed('3977/3977, 2 failed\nFinished: 3975 processed, 2 failed\n') == (3975, 2)
    assert recon.few_failed('Finished: 50 processed, 50 failed') is None      # too many
    assert recon.few_failed('Finished: 0 processed, 3 failed') is None
    assert recon.few_failed('Finished: 10 processed, 0 failed') is None       # exit 1 for another reason
    assert recon.few_failed('Unhandled exception') is None


class _FewFailRunner(_SilentRunner):
    def run(self, cmd, warp=True, capture=False, tag=''):
        return 1, 'Finished: 19 processed, 1 failed\n'


def test_step_with_few_failed_movies_goes_on_to_the_output_check(tmp_path):
    w = _project(tmp_path)
    r = _FewFailRunner()
    s = {'work': w, '_settings_done': True}
    c = {i: 'tool step %d' % i for i in range(1, 9)}
    assert recon._one_step(s, c, 1, r, [0], False, False) == 0
    assert any('1 of 20 items failed' in x for x in r.said)


def test_step2_needs_only_the_tomostar_files(tmp_path):
    """WarpTools ts_import makes tomostar/<ts>.tomostar only; the tilt-series XML comes with ts_stack (step 3)."""
    w = tmp_path
    for d in ('mdoc_clean', 'tomostar'):
        os.makedirs(w / d)
    (w / 'mdoc_clean' / 'TS_1.mrc.mdoc').write_text('x')
    (w / 'tomostar' / 'TS_1.tomostar').write_text('x')
    assert recon.check_outputs(str(w), '01000000', '.tif') == []
    (w / 'tomostar' / 'TS_1.tomostar').unlink()
    assert 'step 2' in ' '.join(recon.check_outputs(str(w), '01000000', '.tif'))
    assert 'tilt-series XMLs' in ' '.join(recon.check_outputs(str(w), '00100000', '.tif'))


def test_allow_failed_leaves_unaligned_ts_out_of_later_checks(tmp_path):
    w = _project(tmp_path)
    (tmp_path / 'mdoc_clean' / 'TS_2.mrc.mdoc').write_text('x')    # AreTomo3 skipped it: no .aln, no tomogram
    assert recon.no_aln(w) == ['TS_2']
    s = {'work': w, '_settings_done': True}
    c = {i: 'tool step %d' % i for i in range(1, 9)}
    assert recon._one_step(s, c, 8, _SilentRunner(), [0], False, False) == 1      # without --allow-failed: stop
    assert recon._one_step(s, c, 8, _SilentRunner(), [0], False, True) == 0       # with it: TS_2 left out


def test_allow_failed_moves_unaligned_tomostar_out_of_warps_input(tmp_path):
    w = _project(tmp_path)
    (tmp_path / 'mdoc_clean' / 'TS_2.mrc.mdoc').write_text('x')
    (tmp_path / 'tomostar' / 'TS_2.tomostar').write_text('x')
    said = []
    assert recon.leave_out_unaligned(w, said.append) == ['TS_2']
    assert not (tmp_path / 'tomostar' / 'TS_2.tomostar').exists()
    assert (tmp_path / recon.LEFT_OUT_DIR / 'TS_2.tomostar').exists()
    assert (tmp_path / 'tomostar' / 'TS_1.tomostar').exists()
    assert recon.leave_out_unaligned(w, said.append) == []     # second time: nothing left to move


def test_missalignment_skips_tilt_series_left_out_by_allow_failed(tmp_path):
    from easiermode import missalign
    w = _project(tmp_path)
    (tmp_path / 'mdoc_clean' / 'TS_2.mrc.mdoc').write_text('x')
    (tmp_path / 'tomostar' / 'TS_2.tomostar').write_text('x')
    (tmp_path / 'warp_tiltseries' / 'TS_2.xml').write_text('x')
    assert missalign.ts_names(w) == ['TS_1', 'TS_2']
    recon.leave_out_unaligned(w, lambda m: None)
    assert missalign.ts_names(w) == ['TS_1']
