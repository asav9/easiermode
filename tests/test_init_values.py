# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""init values go into the config; tilt axis fixed for Krios; set_if_null fills only empty values."""
import yaml

from easiermode import config

ENVS = {'easymode': 'e', 'warp': 'w', 'missalignment': 'm', 'aretomo3': '/a'}


def test_template_values():
    t = config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS, apix=0.925, dose=3.7,
                               gain_ref='/src/gain.dm4')
    a = yaml.safe_load(t)['acquisition']
    assert a['apix'] == 0.925 and a['dose_per_tilt'] == 3.7 and a['gain_ref'] == '/src/gain.dm4'
    assert a['tilt_axis'] == config.DEFAULT_TILT_AXIS == -84.2
    assert a['frames_per_tilt'] is None and a['gain'] is None


def test_template_without_values():
    a = yaml.safe_load(config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS))['acquisition']
    assert a['apix'] is None and a['dose_per_tilt'] is None and a['gain_ref'] is None and a['tilt_axis'] == -84.2


def test_set_if_null(tmp_path):
    p = tmp_path / 'easiermode.yaml'
    p.write_text(config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS))
    assert 'set frames_per_tilt = 20' in config.set_if_null(str(p), 'frames_per_tilt', '20', 'test')
    assert yaml.safe_load(p.read_text())['acquisition']['frames_per_tilt'] == 20
    assert 'NOT changed' in config.set_if_null(str(p), 'frames_per_tilt', '40', 'test')


def test_template_run_choices():
    t = config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS, keep='/k.txt',
                               denoise='iso', segment=['membrane', 'ribosome'], ma_mode='pretrained')
    c = yaml.safe_load(t)
    assert c['link']['keep_list'] == '/k.txt'
    assert c['denoise']['enabled'] is True and c['denoise']['method'] == 'iso'
    assert c['segment']['enabled'] is True and c['segment']['features'] == ['membrane', 'ribosome']
    assert c['missalignment']['mode'] == 'pretrained'


def test_template_run_choices_off():
    c = yaml.safe_load(config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS, denoise='off'))
    assert c['denoise']['enabled'] is False and c['segment']['enabled'] is False and c['link']['keep_list'] is None


def test_output_folders_default_and_custom(tmp_path):
    from easiermode import post
    c = yaml.safe_load(config.render_template('p', '/src', str(tmp_path), raw_root='/', site='workstation', envs=ENVS,
                                              denoise='iso', segment=['membrane']))
    assert c['denoise']['output'] is None and c['segment']['output'] == 'segmented'
    c['project'] = {'work': str(tmp_path)}
    p = post.post_settings(c)
    assert p['denoise']['output'] == 'denoised_iso' and p['segment']['output'] == 'segmented'
    out_d, out_s = str(tmp_path / 'my_dn'), str(tmp_path / 'my_seg')
    c = yaml.safe_load(config.render_template('p', '/src', str(tmp_path), raw_root='/', site='workstation', envs=ENVS,
                                              denoise='iso', segment=['membrane'], denoise_out=out_d,
                                              segment_out=out_s))
    assert c['denoise']['output'] == out_d and c['segment']['output'] == out_s
    c['project'] = {'work': str(tmp_path)}
    c['segment']['input'] = 'denoised'
    p = post.post_settings(c)
    assert '--output %s ' % out_d in post.denoise_command(p, [0])
    assert "--data '%s/" % out_d in post.segment_command(p, [0]) and '--output %s ' % out_s in post.segment_command(p, [0])


def test_init_rejects_bad_output(tmp_path):
    from easiermode.init import run_init
    raw = tmp_path / 'raw' / 'ds'
    raw.mkdir(parents=True)
    work = tmp_path / 'work'
    assert run_init(str(raw), str(work), raw_root=str(tmp_path / 'raw'), site='workstation',
                    denoise_out=str(tmp_path / 'nope' / 'dn')) == 1
    assert run_init(str(raw), str(work), raw_root=str(tmp_path / 'raw'), site='workstation',
                    segment_out=str(raw / 'seg')) == 1
    assert run_init(str(raw), str(work), raw_root=str(tmp_path / 'raw'), site='workstation',
                    denoise_out=str(tmp_path / 'dn'), segment_out=str(tmp_path / 'seg')) == 0
    assert run_init(str(raw), str(work), raw_root=str(tmp_path / 'raw'), site='workstation') == 0


def test_template_thickness_default_and_custom():
    a = yaml.safe_load(config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS))['acquisition']
    assert a['thickness'] == config.DEFAULT_THICKNESS == 3000
    a = yaml.safe_load(config.render_template('p', '/src', '/work', raw_root='/', site='workstation', envs=ENVS,
                                              thickness=2000))['acquisition']
    assert a['thickness'] == 2000
