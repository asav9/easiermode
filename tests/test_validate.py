# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode validate on a fake finished project (tiny Warp/AreTomo text files, no images)."""

import os

from easiermode import validate


def _ts_xml(path, axis, ctf, n=35):
    angles = '\n'.join(str(-51 + 3 * i) for i in range(n))
    use = '\n'.join(['True'] * (n - 1) + ['False'])
    movies = '\n'.join('m_%s_%02d.tif' % (os.path.basename(path)[:-4], i) for i in range(n))
    path.write_text('<TiltSeries CTFResolutionEstimate="%s"><Angles>%s</Angles><UseTilt>%s</UseTilt>'
                    '<AxisAngle>%s</AxisAngle><MoviePath>%s</MoviePath></TiltSeries>'
                    % (ctf, angles, use, '\n'.join([str(axis)] * n), movies))


def _project(tmp_path):
    w = tmp_path
    ts = w / 'warp_tiltseries'
    for d in ('tiltstack', 'reconstruction/odd', 'reconstruction/even'):
        (ts / d).mkdir(parents=True)
    (w / 'warp_frameseries').mkdir()
    for name, rot, ctf in (('TS_a', -84.2, 8.0), ('TS_b', 95.8, 9.0), ('TS_c', -84.0, 12.5)):
        _ts_xml(ts / (name + '.xml'), -84.2, ctf)
        d = ts / 'tiltstack' / name
        d.mkdir()
        (d / (name + '.aln')).write_text('# hdr\n' + ''.join('%d %s 1 0 0 1 1 1 0 %d\n' % (i, rot, i) for i in range(3)))
        (d / 'TiltSeries_Metrics.csv').write_text('Tilt_Series,Thickness(Pix),Global_Shift(Pix),Pix_Size(A)\n'
                                                  '%s.mrc, 1000, 50.0, 1.85\n' % name)
        for i in range(35):
            (w / 'warp_frameseries' / ('m_%s_%02d.xml' % (name, i))).write_text(
                '<Movie CTFResolutionEstimate="%s" MeanFrameMovement="1.0"><Param Name="Defocus" Value="4.5"/></Movie>'
                % (5 + i * 0.1))
        if name != 'TS_c':
            for sub in ('', 'odd/', 'even/'):
                (ts / 'reconstruction' / (sub + name + '_10.00Apx.mrc')).write_text('x')
    (w / 'easiermode_recon_1.log').write_text('Average correlation: 0.050\n    AreTomo failed     0\n')
    return {'project': {'work': str(w), 'name': 't'}, 'acquisition': {'tilt_axis': -84.2},
            'recon': {'tomo_apix': 10.0}, 'validation': {'max_ctf_res': 10.0}}


def test_flags_and_outputs(tmp_path, capsys):
    cfg = _project(tmp_path)
    rows = {r['tilt_series']: r for r in validate.collect(str(tmp_path))}
    assert rows['TS_a']['used_tilts'] == 34 and rows['TS_a']['thickness_A'] == 1850.0
    assert rows['TS_a']['res_0deg'] == 5.0 + 17 * 0.1           # tilt index 17 is 0 deg
    assert validate.run_validate(cfg, apply=False) == 0
    assert not (tmp_path / 'validation').exists()                 # dry-run writes nothing
    assert validate.run_validate(cfg, apply=True) == 0
    out = capsys.readouterr().out
    assert 'axis180' in out and 'no_tomogram' in out and 'ctf>10' in out
    assert 'hand is uncertain' in out and 'AreTomo failed 0' in out
    assert (tmp_path / 'validation' / 'pass_list.txt').read_text() == 'TS_a\n'
    assert 'TS_b' in (tmp_path / 'validation' / 'report.html').read_text()


def test_thin_thickness_note():
    from easiermode.validate import flag_rows
    rows = [{'tilt_series': 'A', 'thickness_A': 18.5, 'aln': 'yes', 'tomogram': 'yes'},
            {'tilt_series': 'B', 'thickness_A': 2400.0, 'aln': 'yes', 'tomogram': 'yes'}]
    notes = flag_rows(rows, -84.2, {'max_ctf_res': 10, 'min_used_tilts': 31, 'max_axis_spread': 2})
    assert any('thickness < 500 A for 1 TS' in n and ': A' in n for n in notes)
    assert rows[0]['flags'] == ''
