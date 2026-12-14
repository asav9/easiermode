# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""status lists the best tomograms from the validation report; post can denoise one TS with another method."""

import os

from easiermode import post, status

HEAD = 'tilt_series,mdoc_tilts,used_tilts,res_0deg,motion_med,thickness_A,ts_ctf_res,flags\n'


def test_best_tomograms_skips_flagged_and_sorts(tmp_path):
    os.makedirs(tmp_path / 'validation')
    (tmp_path / 'validation' / 'validation.csv').write_text(
        HEAD + 'A,41,41,5,2.0,3000,4.4,\nB,41,41,5,0.8,3000,4.4,\nC,41,41,5,0.5,3000,3.0,ctf>10\n'
               'D,41,39,5,1.0,3000,6.0,\nE,41,39,5,1.0,3000,,\n')
    best, n = status.best_tomograms(str(tmp_path), n=5)
    assert n == 5 and [r['tilt_series'] for r in best] == ['B', 'A', 'D']


def test_no_report_no_list(tmp_path):
    assert status.best_tomograms(str(tmp_path)) == (None, 0)


def test_post_method_and_ts(tmp_path):
    cfg = {'project': {'work': str(tmp_path)}, 'denoise': {'method': 'iso'}}
    p = post.post_settings(cfg, denoise=True, method='n2n', ts='TS_14_ts_001')
    assert p['denoise']['method'] == 'n2n' and p['denoise']['output'] == 'denoised_n2n'
    cmd = post.denoise_command(p, [0])
    assert '--method n2n' in cmd and 'TS_14_ts_001_10.00Apx.mrc' in cmd and '--output denoised_n2n' in cmd
    p = post.post_settings(cfg, denoise=True)
    assert p['denoise']['method'] == 'iso' and '*_10.00Apx.mrc' in post.denoise_command(p, [0])


def test_post_best_runs_one_command_per_ts(tmp_path, capsys, monkeypatch):
    from easiermode import cli
    w = tmp_path
    os.makedirs(w / 'validation')
    os.makedirs(w / 'warp_tiltseries' / 'reconstruction')
    (w / 'validation' / 'validation.csv').write_text(HEAD + 'A,41,41,5,2.0,3000,4.4,\nB,41,41,5,0.8,3000,4.4,\n'
                                                            'C,41,41,5,0.8,3000,5.4,\n')
    for n in 'ABC':
        (w / 'warp_tiltseries' / 'reconstruction' / ('%s_10.00Apx.mrc' % n)).write_text('x')
    cfgp = w / 'easiermode.yaml'
    cfgp.write_text('site: workstation\nproject: {name: demo, src: /x, work: %s}\n' % w)
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0'])
    monkeypatch.setattr(post, 'resolve_env', lambda e: '/env')
    assert cli.main(['post', '--config', str(cfgp), '--denoise', '--method', 'n2n', '--best', '2']) == 0
    out = capsys.readouterr().out
    assert '--best 2: B A' in out
    assert out.count('[denoise   RUN ]') == 2 and 'B_10.00Apx.mrc' in out and 'C_10.00Apx.mrc' not in out
