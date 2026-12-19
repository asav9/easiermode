# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Several gain references: pick the one in use when the tilt series were collected (by date)."""

import os

from easiermode import cli
from easiermode.init import find_gain

from test_v01 import make_raw


def _mdoc(path, *times):
    with open(path, 'w') as fh:
        for i, t in enumerate(times):
            fh.write('[ZValue = %d]\nTiltAngle = 0\nDateTime = %s\n\n' % (i, t))


def _gain(folder, name):
    p = os.path.join(folder, name)
    open(p, 'w').write('x')
    return p


def test_the_gain_from_before_the_collection_wins(tmp_path):
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    _mdoc(os.path.join(raw, 'TS_1_ts_001.mrc.mdoc'), '16-Oct-2026  11:05:00', '16-Oct-2026  11:20:00')
    _mdoc(os.path.join(raw, 'TS_1_ts_002.mrc.mdoc'), '16-Oct-26  12:00:00')                 # 2-digit year
    ours = _gain(raw, 'SuperCDSRef_full_00001_0.0_Oct16_11.04.53.dm4')
    _gain(raw, 'SuperCDSRef_full_00001_0.0_Nov16_09.40.29.dm4')                           # next user's
    g, note, warns = find_gain(raw)
    assert g == ours and 'in use when the data was collected' in note
    assert len(warns) == 1 and 'chose SuperCDSRef_full_00001_0.0_Oct16_11.04.53.dm4 by date' in warns[0]


def test_gain_saved_seconds_before_the_first_tilt_counts(tmp_path):
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    _mdoc(os.path.join(raw, 'TS_1_ts_001.mrc.mdoc'), '16-Nov-2026  18:00:01')                # 3 s before the gain
    old = _gain(raw, 'SuperCDSRef_x_Oct16_11.04.53.dm4')
    new = _gain(raw, 'SuperCDSRef_TS_1_ts_001_tilt_001_angle_TS_1_ts_001_-0.0_Nov16_18.00.04.dm4')
    assert find_gain(raw)[0] == new and old


def test_gain_changed_during_the_dataset_is_reported(tmp_path):
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    for i in (1, 2):
        _mdoc(os.path.join(raw, 'TS_%d_ts_001.mrc.mdoc' % i), '16-Oct-2026  12:00:00')
    _mdoc(os.path.join(raw, 'TS_3_ts_001.mrc.mdoc'), '17-Oct-2026  09:00:00')
    a = _gain(raw, 'SuperCDSRef_a_Oct16_11.00.00.dm4')
    _gain(raw, 'SuperCDSRef_b_Oct17_08.00.00.dm4')
    g, note, warns = find_gain(raw)
    assert g == a                                                     # used by 2 of the 3 tilt series
    assert len(warns) == 2 and 'changed DURING' in warns[1] and '1 tilt series after SuperCDSRef_b' in warns[1]


def test_all_gains_newer_than_the_data(tmp_path):
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    _mdoc(os.path.join(raw, 'TS_1_ts_001.mrc.mdoc'), '01-Oct-2026  10:00:00')
    a = _gain(raw, 'SuperCDSRef_a_Oct16_11.00.00.dm4')
    _gain(raw, 'SuperCDSRef_b_Nov16_11.00.00.dm4')
    g, _, warns = find_gain(raw)
    assert g == a and 'newer than the data' in warns[0]


def test_year_wrap_december_gain_january_data(tmp_path):
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    _mdoc(os.path.join(raw, 'TS_1_ts_001.mrc.mdoc'), '05-Jan-2027  10:00:00')
    dec = _gain(raw, 'SuperCDSRef_a_Dec20_11.00.00.dm4')                                   # 2026-12-20
    _gain(raw, 'SuperCDSRef_b_Mar01_11.00.00.dm4')                                         # 2027-03-01: later
    assert find_gain(raw)[0] == dec


def test_init_prints_the_gain_warning(tmp_path, capsys):
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    _gain(raw, 'SuperCDSRef_a_Oct16_11.00.00.dm4')
    _gain(raw, 'SuperCDSRef_b_Nov16_11.00.00.dm4')
    assert cli.main(['init', '--src', raw, '--work', work, '--apix', '0.925', '--dose', '3.7']) == 0
    out = capsys.readouterr().out
    assert out.count('WARN: gain:') == 2                              # under [3] and again before RESULT


def test_a_montage_whose_name_contains_gain_is_not_a_gain_reference(tmp_path):
    import mrcfile
    import numpy as np
    raw = str(tmp_path / 'raw')
    os.makedirs(raw)
    _mdoc(os.path.join(raw, 'TS_1_ts_001.mrc.mdoc'), '18-Nov-2026  15:30:00')
    ours = _gain(raw, 'SuperCDSRef_TS_1_ts_001_-0.0_Nov18_15.23.07.dm4')
    montage = os.path.join(raw, 'full_again.mrc')                 # SerialEM atlas: "again" contains "gain"
    mrcfile.new(montage, data=np.zeros((4, 8, 8), np.float32)).close()
    open(montage + '.mdoc', 'w').write('PieceCoordinates = 0 0 0\n')
    stack = os.path.join(raw, 'gain_stack.mrc')                   # several images, no mdoc
    mrcfile.new(stack, data=np.zeros((3, 8, 8), np.float32)).close()
    single = os.path.join(tmp_path, 'single_gain.mrc')
    mrcfile.new(single, data=np.zeros((1, 8, 8), np.float32)).close()
    g, note, warns = find_gain(raw)
    assert g == ours and not warns
    from easiermode.gain import find_reference
    assert find_reference(str(tmp_path)) == [single]              # a one-image gain .mrc is still found
