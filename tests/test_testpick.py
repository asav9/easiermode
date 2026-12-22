# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode picktest: 2 tilt series with different TS numbers, usable ones only, stable pick."""
import os

from easiermode import cli, link, testpick as tp


def _series(src, name, tilts=12, frames=True):
    """A tilt series name.mrc.mdoc with `tilts` sections and (frames=True) its movie files."""
    lines = ['PixelSpacing = 0.925', '']
    for z in range(tilts):
        fn = '%s_%03d_%.1f_Feb01_00.00.00.tif' % (name, z, -60 + z * 3)
        lines += ['[ZValue = %d]' % z, 'TiltAngle = %.1f' % (-60 + z * 3), 'SubFramePath = X:\\data\\%s' % fn, '']
        if frames:
            (src / fn).write_text('x')
    (src / (name + '.mrc.mdoc')).write_text('\n'.join(lines))


def _dataset(tmp_path, numbers, **kw):
    src = tmp_path / 'raw'
    src.mkdir()
    for n in numbers:
        _series(src, 'TS_%d_ts_001' % n, **kw)
    return src


def test_two_picks_have_different_ts_numbers(tmp_path):
    src = _dataset(tmp_path, range(1, 9))
    r = tp.pick_test_series(str(src))
    nums = [tp.ts_number(x) for x in r['names']]
    assert len(r['names']) == 2 and len(set(nums)) == 2
    assert r['total'] == 8


def test_pick_is_stable_and_seed_changes_it(tmp_path):
    src = _dataset(tmp_path, range(1, 30))
    a = tp.pick_test_series(str(src))['names']
    assert tp.pick_test_series(str(src))['names'] == a          # same dataset, same pick: dry-run == real run
    others = {tuple(tp.pick_test_series(str(src), seed=s)['names']) for s in range(1, 12)}
    assert len(others) > 1


def test_mixed_digit_counts_pick_one_of_each(tmp_path):
    src = _dataset(tmp_path, list(range(1, 10)) + list(range(10, 23)))     # TS_1 ... TS_22
    for seed in range(6):
        r = tp.pick_test_series(str(src), seed=seed)
        assert sorted(tp.ts_width(x) for x in r['names']) == [1, 2], r['names']
    assert any('padding' in n for n in r['notes'])


def test_unusable_series_are_never_picked(tmp_path):
    src = tmp_path / 'raw'
    src.mkdir()
    _series(src, 'TS_1_ts_001', tilts=4)                  # too few tilts (aborted acquisition)
    _series(src, 'TS_2_ts_001', frames=False)             # movie frames missing
    _series(src, 'TS_3_ts_001')
    _series(src, 'TS_4_ts_001')
    r = tp.pick_test_series(str(src), seed=1)
    assert r['names'] == ['TS_3_ts_001', 'TS_4_ts_001']
    assert not set(r['skipped']) - {'TS_1_ts_001', 'TS_2_ts_001'}


def test_same_ts_number_is_not_picked_twice(tmp_path):
    src = tmp_path / 'raw'
    src.mkdir()
    for nm in ('TS_5_ts_001', 'TS_5_ts_002', 'TS_6_ts_001'):
        _series(src, nm)
    for seed in range(8):
        nums = [tp.ts_number(x) for x in tp.pick_test_series(str(src), seed=seed)['names']]
        assert sorted(nums) == [5, 6]


def test_not_enough_usable_series(tmp_path, capsys):
    src = _dataset(tmp_path, [1])
    rc = tp.run_pick(str(src), work=str(tmp_path / 'w'), apply=True)
    out = capsys.readouterr().out
    assert rc == 1 and 'not enough usable' in out and not (tmp_path / 'w.keep_2ts.txt').exists()


def test_dry_run_writes_nothing_and_apply_writes_a_keep_list_link_understands(tmp_path, capsys):
    src = _dataset(tmp_path, range(1, 6))
    work = tmp_path / 'work'
    assert tp.run_pick(str(src), work=str(work)) == 0
    assert 'RESULT: dry-run' in capsys.readouterr().out
    keep = tmp_path / 'work.keep_2ts.txt'
    assert not keep.exists()
    assert tp.run_pick(str(src), work=str(work), apply=True) == 0
    names = keep.read_text().split()
    assert len(names) == 2 and names == tp.pick_test_series(str(src))['names']
    allnames = ['TS_%d_ts_001' % i for i in range(1, 6)]
    assert link.read_keep_list(str(keep), allnames) == set(names)       # the format `easiermode run --keep` reads


def test_keep_list_is_never_written_inside_the_raw_data(tmp_path, capsys):
    src = _dataset(tmp_path, range(1, 5))
    assert tp.run_pick(str(src), out=str(src / 'keep.txt'), apply=True) == 2
    assert 'raw data' in capsys.readouterr().out and not (src / 'keep.txt').exists()


def test_cli_subcommand(tmp_path, capsys):
    src = _dataset(tmp_path, range(1, 5))
    rc = cli.main(['picktest', '--src', str(src), '--work', str(tmp_path / 'w'), '--apply'])
    assert rc == 0 and (tmp_path / 'w.keep_2ts.txt').is_file()
    assert os.path.basename(str(tmp_path / 'w.keep_2ts.txt')) in capsys.readouterr().out
