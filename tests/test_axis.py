# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode axis: grouping, 180-degree fix round trip, backups, dry-run writes nothing."""

import os

from easiermode import axis, cli

ALN = """# AreTomo Alignment / Priims bprmMn
# RawSize = 2048 2048 3
# SEC     ROT         GMAG       TX          TY      SMEAN     SFIT    SCALE     BASE     TILT
    0    %s    1.00000    12.34     -5.67     1.00     1.00     1.00     0.00    -3.00
    1    %s    1.00000     1.11      2.22     1.00     1.00     1.00     0.00     0.00
    2    %s    1.00000    -3.00      4.00     1.00     1.00     1.00     0.00     3.00
# Local Alignment
    0     0    10.0    20.0    1.0    2.0    1.0
"""
XF = '    0.101    -0.995     0.995     0.101    212.15     69.98\n    0.101    -0.995     0.995     0.101    -1.00     2.00\n'


def _ts(work, name, rot, xf=XF):
    d = work / 'warp_tiltseries' / 'tiltstack' / name
    (d / (name + '_Imod')).mkdir(parents=True)
    (d / (name + '.aln')).write_text(ALN % (rot, rot, rot))
    (d / (name + '_Imod') / (name + '_st.xf')).write_text(xf)
    a = work / 'warp_tiltseries' / 'alignments' / name
    a.mkdir(parents=True)
    (a / (name + '_st.xf')).write_text(xf)


def test_classify():
    assert axis.classify(-84.2, -84.2, 2) == 'same'
    assert axis.classify(95.9, -84.2, 2) == 'flip'
    assert axis.classify(-264.0, -84.2, 2) == 'flip'
    assert axis.classify(-40.0, -84.2, 2) == 'other'
    assert axis.classify(None, -84.2, 2) == 'no_aln'


def test_fix_round_trip(tmp_path):
    _ts(tmp_path, 'TS_1', '-84.2000')
    _ts(tmp_path, 'TS_2', '95.8000', xf=XF.replace('0.101    -0.995     0.995     0.101', '-0.101     0.995    -0.995    -0.101'))
    rows = axis.scan(str(tmp_path), -84.2)
    assert [r['group'] for r in rows] == ['same', 'flip']
    assert abs(rows[1]['xf_angle'] - (84.2 - 180)) < 0.1
    msgs = []
    fixed = axis.fix_flips(str(tmp_path), rows, -84.2, 'T', msgs.append)
    assert fixed == ['TS_2']
    rows = axis.scan(str(tmp_path), -84.2)
    assert [r['group'] for r in rows] == ['same', 'same']
    assert abs(rows[1]['xf_angle'] - 84.2) < 0.1
    # local-alignment rows untouched, backup exists, untouched TS not backed up
    aln = (tmp_path / 'warp_tiltseries/tiltstack/TS_2/TS_2.aln').read_text()
    assert '    0     0    10.0    20.0    1.0    2.0    1.0' in aln
    bdir = tmp_path / 'alignments_before_axis180_T'
    assert (bdir / 'warp_tiltseries/tiltstack/TS_2/TS_2.aln').read_text() == ALN % (('95.8000',) * 3)
    assert (bdir / 'warp_tiltseries/alignments/TS_2/TS_2_st.xf').exists()
    assert not (bdir / 'warp_tiltseries/tiltstack/TS_1').exists()
    xf = (tmp_path / 'warp_tiltseries/alignments/TS_2/TS_2_st.xf').read_text().split()
    assert [round(float(x), 3) for x in xf[:6]] == [0.101, -0.995, 0.995, 0.101, -212.15, -69.98]


def test_cli_dry_run_writes_nothing(tmp_path, capsys):
    _ts(tmp_path, 'TS_2', '95.8000')
    (tmp_path / 'easiermode.yaml').write_text('project: {src: /x, work: %s}\nacquisition: {tilt_axis: -84.2}\n' % tmp_path)
    before = (tmp_path / 'warp_tiltseries/tiltstack/TS_2/TS_2.aln').read_text()
    assert cli.main(['axis', '--config', str(tmp_path / 'easiermode.yaml')]) == 0
    out = capsys.readouterr().out
    assert 'flip (target+180) 1' in out and 'Nothing was changed' in out
    assert (tmp_path / 'warp_tiltseries/tiltstack/TS_2/TS_2.aln').read_text() == before
    assert not (tmp_path / 'validation').exists()
    assert cli.main(['axis', '--config', str(tmp_path / 'easiermode.yaml'), '--apply']) == 0
    assert (tmp_path / 'validation' / 'axis_check.csv').exists()
    assert 'recon --steps 00001111' in capsys.readouterr().out
