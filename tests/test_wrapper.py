# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode wrapper: the patch applies to the installed easymode warp_wrapper.py and keeps it valid Python."""

import ast
import glob
import os

import pytest

from easiermode import recon, wrapper

ORIG = glob.glob(os.path.expanduser('~/miniforge3/envs/easymode/lib/python3*/site-packages/easymode/core/'
                                    'warp_wrapper.py*' + wrapper.BACKUP_TAG + '*'))
ORIG += glob.glob(os.path.expanduser('~/miniforge3/envs/easymode/lib/python3*/site-packages/easymode/core/'
                                     'warp_wrapper.py'))


def _original():
    for p in ORIG:
        text = open(p).read()
        if not wrapper.is_patched(text):
            return text
    pytest.skip('no unpatched easymode warp_wrapper.py on this machine')


def test_patch_applies_and_parses():
    text = _original()
    new = wrapper.patch_text(text, date='2026-12-11')
    ast.parse(new)
    assert new.count('# EASIERMODE') == len(wrapper.EDITS)
    assert 'MODIFIED by easiermode on 2026-12-11' in new and 'GPL-3.0-or-later' in new
    assert 'def _vt(' in new and '-TiltAxis {axis}{_vt(\'tilt_axis_suffix\')}' in new
    with pytest.raises(ValueError, match='already patched'):
        wrapper.patch_text(new)


def test_patch_refuses_unknown_version():
    with pytest.raises(ValueError):
        wrapper.patch_text('import easymode.core.config as cfg\nprint(1)\n')


def test_easymode_json_and_command(tmp_path):
    cfg = {'project': {'work': str(tmp_path)},
           'acquisition': dict(apix=0.925, dose_per_tilt=1.7, tilt_axis=-84.2, frames_per_tilt=20,
                               thickness=3000, gain='/x/gain.mrc'),
           'recon': {'bin': 1}, 'envs': {'aretomo3': '/opt/A'}, 'compute': {'gpus': None}}
    s = recon.recon_settings(cfg)
    s['image_size'] = (11520, 8184)
    j = wrapper.easymode_json(s)
    assert j['settings_extra'] == '--bin 1 --gain_path /x/gain.mrc'
    assert j['c_range_max'] == 3.7 and j['alignment_angpix'] == 1.85 and j['aretomo_atbin'] == 4
    assert j['motion_extra'] == '--m_grid 1x1x20' and j['tilt_axis_suffix'] == ' -1'
    cmd = recon.easymode_command(s, '.tif', '11111111')
    assert '--shape' not in cmd and '--axis -84.2' in cmd and '--apix 0.925' in cmd
