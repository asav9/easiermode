# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode gain on synthetic data: the test must find the orientation that was applied."""

import os

import mrcfile
import numpy as np
import pytest
import tifffile

from easiermode import cli
from easiermode.gain import orient


def make_project(tmp_path, true_orient):
    rng = np.random.default_rng(0)
    h, w = 256, 384
    # gain with column stripes, a few dead-ish areas and per-pixel variation (mean ~1)
    gain = (1.0 + 0.08 * rng.standard_normal(w)[None, :] + 0.1 * rng.standard_normal((h, w))).astype(np.float32)
    gain[10:40, 300:330] *= 1.5
    gain = np.clip(gain, 0.5, 2.0)
    sens = 1.0 / orient(gain, true_orient)          # detector sensitivity in movie orientation
    raw = tmp_path / 'raw'
    work = tmp_path / 'work'
    (work / 'raw_frames').mkdir(parents=True)
    raw.mkdir()
    for i in range(6):
        frames = rng.poisson(2.0 * sens, size=(10, h, w)).astype(np.uint8)
        p = raw / ('TS_1_ts_001_tilt_%03d_angle_x_%.1f.tif' % (i, i * 3.0))
        tifffile.imwrite(str(p), frames)
        os.symlink(str(p), str(work / 'raw_frames' / p.name))
    mrcfile.new(str(raw / 'SuperCDSRef_test.mrc'), data=gain).close()
    cfg = work / 'easiermode.yaml'
    cfg.write_text('project:\n  src: %s\n  work: %s\n  raw_root: %s\nacquisition:\n  apix: 0.925\n  gain: null\n'
                   % (raw, work, raw))
    return raw, work, str(cfg), gain


@pytest.mark.parametrize('true_orient', ['none', 'flipy', 'rot180'])
def test_gain_finds_orientation(tmp_path, true_orient):
    raw, work, cfg, gain = make_project(tmp_path, true_orient)
    ref = str(raw / 'SuperCDSRef_test.mrc')
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--orientation', 'test']) == 0
    assert not (work / 'gain').exists()                                   # dry-run wrote nothing
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--orientation', 'test', '--apply']) == 0
    with mrcfile.open(str(work / 'gain' / 'gain.mrc')) as m:
        assert np.allclose(m.data, orient(gain, true_orient))
    assert 'gain.mrc' in open(cfg).read()
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--orientation', 'test', '--apply']) == 0  # kept, not an error


def test_gain_skip_test(tmp_path):
    raw, work, cfg, gain = make_project(tmp_path, 'none')
    ref = str(raw / 'SuperCDSRef_test.mrc')
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--apply']) == 0     # none is the default
    with mrcfile.open(str(work / 'gain' / 'gain.mrc')) as m:
        assert np.allclose(m.data, gain)


def test_config_that_lost_the_gain_gets_it_back(tmp_path):
    """Seen on the HPC: easiermode run was started a second time; init wrote acquisition.gain: null again and the
    gain step kept the existing gain.mrc without setting it, so motion correction ran without the gain."""
    raw, work, cfg, gain = make_project(tmp_path, 'none')
    ref = str(raw / 'SuperCDSRef_test.mrc')
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--apply']) == 0
    text = open(cfg).read()
    open(cfg, 'w').write(text.replace(str(work / 'gain' / 'gain.mrc'), 'null'))
    assert cli.main(['gain', '--config', cfg, '--ref', ref, '--apply']) == 0
    assert 'gain: %s' % (work / 'gain' / 'gain.mrc') in open(cfg).read()
    other = raw / 'SuperCDSRef_other.mrc'
    mrcfile.new(str(other), data=gain).close()
    assert cli.main(['gain', '--config', cfg, '--ref', str(other), '--apply']) == 2  # made from another reference


def test_init_again_keeps_the_written_gain():
    from easiermode.init import _keep_written_gain
    old = 'acquisition:\n  gain_ref: /raw/Ref.dm4   # x\n  gain: /w/gain/gain.mrc     # written by easiermode gain\n'
    new = 'acquisition:\n  gain_ref: /raw/Ref.dm4   # x\n  gain: null                  # later\n'
    assert '  gain: /w/gain/gain.mrc' in _keep_written_gain(old, new)
    assert _keep_written_gain(old, new.replace('Ref.dm4', 'Other.dm4')) == new.replace('Ref.dm4', 'Other.dm4')
    assert _keep_written_gain(None, new) == new
