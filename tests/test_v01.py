# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Tests for v0.1 (init, link, link --check, status) on a small synthetic raw-data folder."""

import os

import pytest

from easiermode import cli
from easiermode.link import classify_mdoc, frame_basename

MDOC = (
    "PixelSpacing = 0.925\r\n"
    "[T = SerialEM: Tilt axis angle = 84.3, binning = 1]\r\n"
    "{sections}"
)
SECTION = (
    "[ZValue = {z}]\r\n"
    "TiltAngle = {angle}\r\n"
    "ExposureTime = 0.5\r\n"
    "DoseRate = 12.0\r\n"
    "ExposureDose = 0\r\n"
    "NumSubFrames = 20\r\n"
    "SubFramePath = X:\\Krios\\data\\{movie}\r\n\r\n"
)


def make_raw(root, n_ts=2, n_tilts=12, drop_movie=False, numbers=None):
    """Flat raw folder like the Krios one: ts mdocs, junk mdocs, tilt movies, tgt files."""
    os.makedirs(root)
    for t in numbers or range(1, n_ts + 1):
        name = 'TS_%d_ts_%03d' % (t, t)
        secs = ''
        for z in range(n_tilts):
            movie = '%s_tilt_%03d_angle_%s_%.1f.tif' % (name, z + 1, name, z * 3.0)
            if not (drop_movie and t == 1 and z == 0):
                open(os.path.join(root, movie), 'w').close()
            secs += SECTION.format(z=z, angle=z * 3.0, movie=movie)
        with open(os.path.join(root, name + '.mrc.mdoc'), 'w', newline='') as fh:
            fh.write(MDOC.format(sections=secs))
    for junk in ('TS_1_tgt_001.mrc.mdoc', 'TS_1_tgt_001_view.mrc.mdoc', 'full.mrc.mdoc~'):
        open(os.path.join(root, junk), 'w').close()
    open(os.path.join(root, 'TS_1_tgt_001.mrc'), 'w').close()


@pytest.fixture
def project(tmp_path):
    raw = str(tmp_path / 'raw')
    work = str(tmp_path / 'work')
    make_raw(raw)
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation', '--apply']) == 0
    return raw, work, os.path.join(work, 'easiermode.yaml')


def test_helpers():
    assert frame_basename('X:\\a\\b\\m.tif') == 'm.tif'
    assert frame_basename('/a/b/m.tif') == 'm.tif'
    assert classify_mdoc('TS_1_ts_001.mrc.mdoc')[0]
    assert not classify_mdoc('TS_1_tgt_001.mrc.mdoc')[0]
    assert not classify_mdoc('TS_1_ts_001_view.mrc.mdoc')[0]
    assert not classify_mdoc('x_ts_001.mrc.mdoc~')[0]


def test_init_dry_run_writes_nothing(tmp_path):
    raw = str(tmp_path / 'raw')
    make_raw(raw)
    work = str(tmp_path / 'work')
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw]) == 0
    assert not os.path.exists(work)


def test_init_again_same_values_is_ok_new_values_overwrite_with_backup(project, capsys):
    raw, work, cfg = project
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation',
                     '--apply']) == 0
    assert 'already identical' in capsys.readouterr().out
    before = open(cfg).read()
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation',
                     '--dose', '3.7']) == 0                                 # dry-run: shows the change only
    assert open(cfg).read() == before and '+ ' in capsys.readouterr().out
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation',
                     '--dose', '3.7', '--apply']) == 0
    assert '3.7' in open(cfg).read()
    backups = [f for f in os.listdir(work) if f.startswith('easiermode.yaml.bak_')]
    assert len(backups) == 1 and open(os.path.join(work, backups[0])).read() == before


def test_init_refuses_work_inside_raw(tmp_path):
    raw = str(tmp_path / 'raw')
    make_raw(raw)
    assert cli.main(['init', '--src', raw, '--work', os.path.join(raw, 'w'), '--raw-root', raw, '--apply']) == 1


def test_link_dry_run_then_apply_then_check(project):
    raw, work, cfg = project
    raw_before = sorted(os.listdir(raw))
    assert cli.main(['link', '--config', cfg]) == 0
    assert not os.path.exists(os.path.join(work, 'raw_frames'))           # dry-run wrote nothing

    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    frames = sorted(os.listdir(os.path.join(work, 'raw_frames')))
    assert len(frames) == 24
    for f in frames:
        p = os.path.join(work, 'raw_frames', f)
        assert os.path.islink(p) and os.readlink(p) == os.path.join(raw, f)
    mdocs = sorted(os.listdir(os.path.join(work, 'mdoc_clean')))
    assert mdocs == ['TS_1_ts_001.mrc.mdoc', 'TS_2_ts_002.mrc.mdoc']
    text = open(os.path.join(work, 'mdoc_clean', mdocs[0]), newline='').read()
    assert '\r' not in text and 'X:\\' not in text and 'SubFramePath = TS_1_ts_001_tilt_001' in text

    # raw folder untouched
    assert sorted(os.listdir(raw)) == raw_before
    assert cli.main(['link', '--config', cfg, '--check']) == 0
    # second apply is a no-op (everything already correct)
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    assert cli.main(['status', '--config', cfg]) == 0


def test_link_refuses_missing_frames(tmp_path):
    raw = str(tmp_path / 'raw')
    work = str(tmp_path / 'work')
    make_raw(raw, drop_movie=True)
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--apply']) == 0
    cfg = os.path.join(work, 'easiermode.yaml')
    assert cli.main(['link', '--config', cfg, '--apply']) == 1
    assert not os.path.exists(os.path.join(work, 'raw_frames'))
    assert cli.main(['link', '--config', cfg, '--apply', '--skip-incomplete']) == 0
    assert os.listdir(os.path.join(work, 'mdoc_clean')) == ['TS_2_ts_002.mrc.mdoc']


def test_check_detects_broken_and_foreign_links(project):
    raw, work, cfg = project
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    fd = os.path.join(work, 'raw_frames')
    victim = sorted(os.listdir(fd))[0]
    os.remove(os.path.join(fd, victim))                                   # simulate a lost link
    assert cli.main(['link', '--config', cfg, '--check']) == 1


def test_link_conflict_is_not_overwritten(project):
    raw, work, cfg = project
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    fd = os.path.join(work, 'raw_frames')
    name = sorted(os.listdir(fd))[0]
    os.remove(os.path.join(fd, name))
    os.symlink('/somewhere/else.tif', os.path.join(fd, name))
    assert cli.main(['link', '--config', cfg, '--apply']) == 1
    assert os.readlink(os.path.join(fd, name)) == '/somewhere/else.tif'


def test_link_pads_mixed_ts_numbers(tmp_path):
    raw = str(tmp_path / 'raw')
    work = str(tmp_path / 'work')
    make_raw(raw, numbers=(1, 10))
    raw_before = sorted(os.listdir(raw))
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--apply']) == 0
    cfg = os.path.join(work, 'easiermode.yaml')
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    assert sorted(os.listdir(os.path.join(work, 'mdoc_clean'))) == ['TS_01_ts_001.mrc.mdoc', 'TS_10_ts_010.mrc.mdoc']
    fd = os.path.join(work, 'raw_frames')
    for f in os.listdir(fd):
        assert f.startswith(('TS_01_ts_001_tilt_', 'TS_10_ts_010_tilt_'))
        assert os.path.exists(os.path.join(fd, f))                       # link resolves to the raw movie
    one = [f for f in os.listdir(fd) if f.startswith('TS_01')][0]
    assert os.readlink(os.path.join(fd, one)) == os.path.join(raw, one.replace('TS_01_', 'TS_1_'))
    text = open(os.path.join(work, 'mdoc_clean', 'TS_01_ts_001.mrc.mdoc')).read()
    assert 'SubFramePath = TS_01_ts_001_tilt_001_angle_TS_01_ts_001_' in text and 'TS_1_' not in text
    assert sorted(os.listdir(raw)) == raw_before                        # raw names unchanged
    assert cli.main(['link', '--config', cfg, '--check']) == 0


def test_link_pads_with_keep_list_of_raw_or_new_names(tmp_path):
    raw = str(tmp_path / 'raw')
    make_raw(raw, numbers=(1, 2, 10))
    for i, keep_name in enumerate(('TS_1_ts_001', 'TS_01_ts_001')):
        work = str(tmp_path / ('work%d' % i))
        keep = str(tmp_path / ('keep%d.txt' % i))
        open(keep, 'w').write(keep_name + '\n')
        assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--keep', keep, '--apply']) == 0
        assert cli.main(['link', '--config', os.path.join(work, 'easiermode.yaml'), '--apply']) == 0
        assert os.listdir(os.path.join(work, 'mdoc_clean')) == ['TS_01_ts_001.mrc.mdoc']


def test_link_refuses_leftover_mdocs_from_an_earlier_link(project):
    raw, work, cfg = project
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    open(os.path.join(work, 'mdoc_clean', 'TS_9_ts_009.mrc.mdoc'), 'w').write('x')
    assert cli.main(['link', '--config', cfg, '--apply']) == 1


def test_init_finds_gain_reference(tmp_path):
    import time as _t
    from easiermode.init import find_gain
    raw = tmp_path / 'session' / 'grid_8'
    make_raw(str(raw))
    assert find_gain(str(raw))[0] is None
    old = tmp_path / 'session' / 'SuperCDSRef_old.dm4'
    old.write_text('x')
    assert find_gain(str(raw))[0] == str(old)                         # in the parent folder
    new = tmp_path / 'session' / 'SuperCDSRef_new.dm4'
    new.write_text('x')
    os.utime(old, (_t.time() - 1000, _t.time() - 1000))
    g, note, warns = find_gain(str(raw))                              # no dates in the mdocs: the oldest
    assert g == str(old) and 'oldest of 2' in note and 'OLDEST' in warns[0]
    inside = raw / 'CountRef_here.dm4'
    inside.write_text('x')
    assert find_gain(str(raw))[0] == str(inside)                      # the raw folder itself comes first
    work = str(tmp_path / 'work')
    assert cli.main(['init', '--src', str(raw), '--work', work, '--gain', 'none', '--apply']) == 0
    assert 'gain_ref: null' in open(os.path.join(work, 'easiermode.yaml')).read()


def test_init_again_keeps_what_was_set_before(tmp_path, capsys):
    """Seen by a lab user: init again (to add an option) reset --keep, segment.input and slurm.partition."""
    import yaml
    raw, work = str(tmp_path / 'raw'), str(tmp_path / 'work')
    make_raw(raw)
    keep = str(tmp_path / 'keep.txt')
    open(keep, 'w').write('TS_1_ts_001\n')
    base = ['init', '--src', raw, '--work', work, '--apix', '0.925', '--dose', '3.7']
    assert cli.main(base + ['--keep', keep, '--denoise', 'iso', '--segment', 'membrane', '--thickness', '4000',
                            '--apply']) == 0
    cfg = os.path.join(work, 'easiermode.yaml')
    text = open(cfg).read()
    text = text.replace('  input: raw ', '  input: denoised ').replace('  partition: null ', '  partition: gpu_lab ')
    open(cfg, 'w').write(text)                                              # edits by hand
    capsys.readouterr()
    assert cli.main(base + ['--missalignment', 'pretrained', '--apply']) == 0  # only a new option given
    c = yaml.safe_load(open(cfg))
    assert c['missalignment']['mode'] == 'pretrained'
    assert c['link']['keep_list'] == keep and c['acquisition']['thickness'] == 4000
    assert c['denoise']['enabled'] is True and c['denoise']['method'] == 'iso'
    assert c['segment']['features'] == ['membrane'] and c['segment']['input'] == 'denoised'
    assert c['slurm']['partition'] == 'gpu_lab'
    assert 'kept from the existing config' in capsys.readouterr().out
    assert cli.main(base + ['--segment', 'off', '--thickness', '3000', '--apply']) == 0  # given: changed
    c = yaml.safe_load(open(cfg))
    assert c['segment']['enabled'] is False and c['acquisition']['thickness'] == 3000
    assert c['missalignment']['mode'] == 'pretrained' and c['link']['keep_list'] == keep


def test_link_leaves_out_tilt_series_with_too_few_tilts(tmp_path, capsys):
    """Seen on lab data: aborted acquisitions with one tilt each stopped recon at step 4 (AreTomo3 skips them)."""
    raw = str(tmp_path / 'raw')
    make_raw(raw, numbers=(1, 2))
    short = str(tmp_path / 'short')
    make_raw(short, numbers=(3,), n_tilts=1)
    for f in os.listdir(short):
        if f.startswith('TS_3_'):
            os.rename(os.path.join(short, f), os.path.join(raw, f))
    work = str(tmp_path / 'work')
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation', '--apply']) == 0
    cfg = os.path.join(work, 'easiermode.yaml')
    assert 'min_tilts: 10' in open(cfg).read()
    capsys.readouterr()
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    out = capsys.readouterr().out
    assert 'WARNING: 1 tilt series left out: fewer than 10 tilts' in out and 'TS_3_ts_003 (1)' in out
    assert sorted(os.listdir(os.path.join(work, 'mdoc_clean'))) == ['TS_1_ts_001.mrc.mdoc', 'TS_2_ts_002.mrc.mdoc']
    assert not [f for f in os.listdir(os.path.join(work, 'raw_frames')) if f.startswith('TS_3_')]
    assert cli.main(['link', '--config', cfg, '--check']) == 0
    text = open(cfg).read().replace('min_tilts: 10', 'min_tilts: 0')        # 0 = keep all
    work2 = str(tmp_path / 'work2')
    os.makedirs(work2)
    cfg2 = os.path.join(work2, 'easiermode.yaml')
    open(cfg2, 'w').write(text.replace(work, work2))
    assert cli.main(['link', '--config', cfg2, '--apply']) == 0
    assert len(os.listdir(os.path.join(work2, 'mdoc_clean'))) == 3


def test_link_again_moves_aside_short_series_left_from_an_older_link(tmp_path, capsys):
    """Seen on lab data: a project linked before link.min_tilts had 1-tilt series in mdoc_clean; the new rule then
    reported them as conflicts and run stopped at link. They are moved aside instead (nothing deleted)."""
    raw = str(tmp_path / 'raw')
    make_raw(raw, numbers=(1, 2))
    short = str(tmp_path / 'short')
    make_raw(short, numbers=(3,), n_tilts=1)
    for f in os.listdir(short):
        if f.startswith('TS_3_'):
            os.rename(os.path.join(short, f), os.path.join(raw, f))
    work = str(tmp_path / 'work')
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--site', 'workstation', '--apply']) == 0
    cfg = os.path.join(work, 'easiermode.yaml')
    text = open(cfg).read()
    open(cfg, 'w').write(text.replace('min_tilts: 10', 'min_tilts: 0'))      # the older link kept every series
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    os.makedirs(os.path.join(work, 'tomostar'))
    open(os.path.join(work, 'tomostar', 'TS_3_ts_003.tomostar'), 'w').write('x')
    open(cfg, 'w').write(text)                                               # the new default: 10
    capsys.readouterr()
    assert cli.main(['link', '--config', cfg]) == 0                          # dry-run: no conflict, nothing moved
    assert 'NOTE: clean mdocs of 1 tilt series with too few tilts' in capsys.readouterr().out
    assert os.path.isfile(os.path.join(work, 'mdoc_clean', 'TS_3_ts_003.mrc.mdoc'))
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    assert sorted(os.listdir(os.path.join(work, 'mdoc_clean'))) == ['TS_1_ts_001.mrc.mdoc', 'TS_2_ts_002.mrc.mdoc']
    assert os.path.isfile(os.path.join(work, 'mdoc_clean_left_out', 'TS_3_ts_003.mrc.mdoc'))
    assert os.path.isfile(os.path.join(work, 'tomostar_left_out', 'TS_3_ts_003.tomostar'))
    assert cli.main(['link', '--config', cfg, '--check']) == 0
    # its tilt stack and Warp XML from the older run stay; AreTomo, axis and validate no longer count it
    from easiermode import axis, recon, validate
    ts_root = os.path.join(work, 'warp_tiltseries')
    for t in ('TS_1_ts_001', 'TS_3_ts_003'):
        os.makedirs(os.path.join(ts_root, 'tiltstack', t))
        open(os.path.join(ts_root, t + '.xml'), 'w').write('<a/>')
    assert recon._stack_dirs(work) == ['TS_1_ts_001']
    assert [r['tilt_series'] for r in axis.scan(work, -84.2)] == ['TS_1_ts_001']
    assert 'TS_3_ts_003' not in [r['tilt_series'] for r in validate.collect(work)]
