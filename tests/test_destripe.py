# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode destripe: slow brightness bands along Y (the same in every Z) are removed, structures stay."""

import os

import mrcfile
import numpy as np

from easiermode import cli, destripe

RAW = os.path.join('warp_tiltseries', 'reconstruction')


def _vol(seed=0):
    rng = np.random.default_rng(seed)
    nz, ny, nx = 40, 300, 200
    y = np.arange(ny)
    bands = 2.0 * np.sin(2 * np.pi * y / 150.0)                       # 150 px bands, same in every Z and X
    v = (rng.normal(0, 1, (nz, ny, nx)) + bands[None, :, None]).astype(np.float32)
    v[:, 100:103, :80] += 8.0                                         # a horizontal membrane over part of X
    v[:, :, 150:152] += 8.0                                           # a vertical one
    return v, bands


def _write(path, v):
    with mrcfile.new(path, data=v, overwrite=True) as m:
        m.voxel_size = 10.0


def test_bands_go_structures_stay(tmp_path):
    v, bands = _vol()
    src, dst = str(tmp_path / 'a.mrc'), str(tmp_path / 'b.mrc')
    _write(src, v)
    band_sd, _ = destripe.destripe_file(src, dst)
    assert 1.2 < band_sd < 1.6                                         # sin of amplitude 2: std 1.41
    with mrcfile.open(dst) as m:
        out = m.data.copy()
        assert abs(float(m.voxel_size.x) - 10.0) < 1e-3 and out.dtype == np.float32
    row = out[:, :, 30:140].mean((0, 2))                               # away from both membranes
    assert np.std(row[110:]) < 0.15 and np.std(v[:, 110:, 30:140].mean((0, 2))) > 1.0
    assert out[:, 100:103, :80].mean() - out[:, 90:97, :80].mean() > 7.0   # horizontal membrane kept
    assert out[:, :, 150:152].mean() - out[:, :, 160:170].mean() > 7.0     # vertical membrane kept
    assert abs(out.mean() - v.mean()) < 0.05


def test_command_is_dry_run_first_then_writes_and_resumes(tmp_path):
    work = tmp_path
    (work / 'denoised_cryocare').mkdir()
    (work / RAW).mkdir(parents=True)
    for i in (1, 2):
        _write(str(work / 'denoised_cryocare' / ('TS_%d_10.00Apx.mrc' % i)), _vol(i)[0])
    cfgp = work / 'easiermode.yaml'
    cfgp.write_text('project:\n  name: t\n  src: %s\n  work: %s\n  raw_root: %s\nrecon:\n  tomo_apix: 10.0\n'
                    'denoise:\n  method: cryocare\n' % (work, work, work))
    cfg = {'project': {'work': str(work)}, 'recon': {'tomo_apix': 10.0}, 'denoise': {'method': 'cryocare'}}
    assert destripe.run_destripe(cfg) == 0 and not (work / 'denoised_cryocare_destriped').exists()
    assert destripe.run_destripe(cfg, apply=True) == 0
    assert sorted(os.listdir(work / 'denoised_cryocare_destriped')) == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']
    left, names = destripe.todo(str(work), 'denoised_cryocare', 'denoised_cryocare_destriped', ['*_10.00Apx.mrc'])
    assert not left and len(names) == 2
    assert destripe.folders(cfg, 'raw')[:2] == (RAW, 'raw_destriped')
    assert cli.main(['destripe', '--config', str(cfgp), '--input', 'raw']) == 1   # no raw tomograms here
