# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode recon MissAlignment stage: step split, iteration bookkeeping, XML comparison, commands."""

import os

from easiermode import missalign

XML = '''<TiltSeries DataDirectory="/x">
\t<AxisAngle>-84.2
-84.2</AxisAngle>
\t<AxisOffsetX>%s
1.0</AxisOffsetX>
\t<AxisOffsetY>2.0
3.0</AxisOffsetY>
</TiltSeries>
'''


def _work(tmp_path, names=('TS_1', 'TS_2')):
    wt = tmp_path / 'warp_tiltseries'
    wt.mkdir()
    for n in names:
        (wt / (n + '.xml')).write_text(XML % '0.5')
    return {'project': {'work': str(tmp_path)}, 'missalignment': {'mode': 'pretrained', 'model_cache': '/c'},
            'envs': {}}


def test_split_and_active(tmp_path):
    assert missalign.split_steps('11111111') == ('11111000', '00000111')
    m = missalign.ma_settings(_work(tmp_path))
    assert m['n_iter'] == 8
    assert missalign.active(m, [1, 2, 3, 4, 5])
    assert not missalign.active(m, [1, 2, 3, 4])
    m['mode'] = 'off'
    assert not missalign.active(m, [1, 5, 8])


def test_last_complete_iter(tmp_path):
    madir = tmp_path / 'ma'
    for n, names in ((1, ['TS_1', 'TS_2']), (2, ['TS_1', 'TS_2']), (3, ['TS_1'])):
        d = madir / ('iter%d' % n)
        d.mkdir(parents=True)
        for t in names:
            (d / (t + '.xml')).write_text('')
    assert missalign.last_complete_iter(str(madir), ['TS_1', 'TS_2']) == 2
    assert missalign.last_complete_iter(str(madir), ['TS_1', 'TS_2'], need_ckpt=True) == 0


def test_compare(tmp_path):
    cfg = _work(tmp_path, ('TS_1', 'TS_2', 'TS_3'))
    it = tmp_path / 'missalignment' / 'iter8'
    it.mkdir(parents=True)
    (it / 'TS_1.xml').write_text(XML % '0.5')
    (it / 'TS_2.xml').write_text(XML % '9.5')
    match, differ, missing = missalign.compare(cfg['project']['work'], 8)
    assert match == ['TS_1'] and differ == ['TS_2'] and missing == ['TS_3']


def test_commands(tmp_path):
    m = missalign.ma_settings(_work(tmp_path))
    c = missalign.command(m, '/w/missalignment', [0, 1], 0)
    assert c.startswith('env -u SLURM_NTASKS -u SLURM_NTASKS_PER_NODE MISS_ALIGNMENT_CACHE_DIR=/c '
                        'CUDA_VISIBLE_DEVICES=0,1 miss-alignment infer --data-directory /w/missalignment')
    assert c.endswith('--prepare-stacks 10.0')
    assert missalign.command(m, '/w/missalignment', [0], 3).endswith('--start-at-iteration 3')
    m['mode'] = 'train'
    c = missalign.command(m, '/w/missalignment', [0], 0)
    assert 'miss-alignment train --config-file %s' % os.path.join(str(tmp_path), 'missalignment_config.yaml') in c
    assert '--training-devices 0 --reconstruction-devices 0 --prepare-stacks 10.0' in c


def test_train_config_schedule(tmp_path):
    cfg = _work(tmp_path)
    cfg['missalignment'].update(mode='train', n_iterations=2, max_epochs_per_iteration=1, steps_per_epoch=20)
    m = missalign.ma_settings(cfg)
    t = missalign.train_config(m, '/w/missalignment', checkpoint='/w/missalignment/model_iter1_start.ckpt')
    assert len(t['general']['iteration_settings']) == 2
    assert t['general']['training_directory'] == '/w/missalignment/'
    assert t['model_training']['max_epochs_per_iteration'] == 1 and t['data_loading']['steps_per_epoch'] == 20
    assert t['model_training']['model_checkpoint'].endswith('model_iter1_start.ckpt')


def test_describe_dry_run(tmp_path):
    m = missalign.ma_settings(_work(tmp_path))
    lines = []
    problems = missalign.describe(m, [1, 2, 3, 4, 5, 6, 7, 8], lines.append, [0])
    text = '\n'.join(lines)
    assert '[MissAlign RUN ] mode pretrained, 8 iterations' in text and 'CUDA_VISIBLE_DEVICES=0 ' in text
    assert any('pretrained MissAlignment models not found' in p for p in problems)
