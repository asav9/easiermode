# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode status: progress, last log line and failure counts on a fake half-finished project."""

import os
import time

from easiermode import cli
from easiermode.status import count_patterns, last_line
from test_v01 import make_raw


def test_count_patterns_across_blocks(tmp_path, monkeypatch):
    import easiermode.status as st
    monkeypatch.setattr(st, 'CHUNK', 7)                     # force matches across block borders
    p = tmp_path / 'x.log'
    p.write_text('ok\nAreTomo failed for TS_1\nx\nAreTomo failed again\nerror running WarpTools\n')
    c = count_patterns(str(p))
    assert c['AreTomo failed'] == 2 and c['error running'] == 1 and c['Failed to process'] == 0


def test_last_line_strips_colour_and_progress(tmp_path):
    p = tmp_path / 'x.log'
    p.write_text('first\n\x1b[42mWarpTools ts_stack\x1b[0m\n10%\r50%\r90% done\n\n')
    assert last_line(str(p)) == '90% done'


def test_status_half_finished(tmp_path, capsys):
    raw = str(tmp_path / 'raw')
    work = tmp_path / 'work'
    make_raw(raw)
    assert cli.main(['init', '--src', raw, '--work', str(work), '--raw-root', raw, '--apply']) == 0
    cfg = str(work / 'easiermode.yaml')
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    # 12 of 24 movies motion-corrected, TS_1 stacked + aligned, TS_2 stacked with a stale lock
    (work / 'warp_frameseries' / 'average').mkdir(parents=True)
    for i in range(24):
        (work / 'warp_frameseries' / ('m%d.xml' % i)).write_text('')   # Warp writes all XMLs up front
    for i in range(12):
        (work / 'warp_frameseries' / 'average' / ('m%d.mrc' % i)).write_text('')
    for ts, aln in (('TS_1_ts_001', True), ('TS_2_ts_002', False)):
        d = work / 'warp_tiltseries' / 'tiltstack' / ts
        d.mkdir(parents=True)
        (d / (ts + '.st')).write_text('')
        if aln:
            (d / (ts + '.aln')).write_text('')
        else:
            (d / '.lock').write_text('')
    (work / 'recon_align.log').write_text('start\nGPU 0: AreTomo failed for TS_2_ts_002 (exit 5).\nlast step\n')
    os.utime(str(work / 'recon_align.log'), (time.time() + 5, time.time() + 5))   # newest log
    capsys.readouterr()
    assert cli.main(['status', '--config', cfg]) == 0
    out = capsys.readouterr().out
    assert 'movies 12/24 ( 50%)' in out
    assert 'TS 1/2 ( 50%)' in out
    assert 'newest   : recon_align.log' in out
    assert 'last line: last step' in out
    assert 'AreTomo failed     1' in out and 'must be 0' in out
    assert '1 TS have a .lock but no AreTomo3 result' in out


def test_count_patterns_ignores_recon_summary(tmp_path):
    p = tmp_path / 'x.log'
    p.write_text('AreTomo failed for TS_1\n    AreTomo failed     0\n    error running      0\n')
    c = count_patterns(str(p))
    assert c['AreTomo failed'] == 1 and c['error running'] == 0
