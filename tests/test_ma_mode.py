# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""missalignment.mode: default off, choice at init, validation on load, effect on tool checks."""

import os

import pytest

from easiermode import cli, config
from easiermode.common import Log
from easiermode.tools import check_tools
from test_v01 import make_raw


def _init(tmp_path, *extra):
    raw = str(tmp_path / 'raw')
    work = str(tmp_path / 'work')
    make_raw(raw)
    assert cli.main(['init', '--src', raw, '--work', work, '--raw-root', raw, '--apply'] + list(extra)) == 0
    return os.path.join(work, 'easiermode.yaml')


def test_default_is_off(tmp_path):
    cfg = config.load(_init(tmp_path))
    assert cfg['missalignment']['mode'] == 'off'


@pytest.mark.parametrize('mode', ['pretrained', 'train'])
def test_init_choice(tmp_path, mode):
    cfg = config.load(_init(tmp_path, '--missalignment', mode))
    assert cfg['missalignment']['mode'] == mode


@pytest.mark.parametrize('value,expected', [(None, 'off'), (False, 'off'), ('OFF', 'off'), ('Pretrained', 'pretrained')])
def test_normalize(value, expected):
    assert config.normalize_ma_mode(value) == expected


def test_bad_mode_and_old_key(tmp_path):
    with pytest.raises(config.ConfigError):
        config.normalize_ma_mode('own')
    p = tmp_path / 'v.yaml'
    p.write_text('project:\n  src: /a\n  work: /b\nmissalignment:\n  models: pretrained\n')
    with pytest.raises(config.ConfigError):
        config.load(str(p))
    p.write_text('project:\n  src: /a\n  work: /b\nmissalignment:\n  mode: off\n')   # bare YAML off
    assert config.load(str(p))['missalignment']['mode'] == 'off'


def test_checks_depend_on_mode():
    base = {'envs': {'easymode': '/nonexistent/em', 'warp': '/nonexistent/w',
                     'missalignment': '/nonexistent/ma', 'aretomo3': '/nonexistent/at'},
            'missalignment': {'model_cache': '/nonexistent/cache'}}
    fails = {}
    for mode in ('off', 'pretrained', 'train'):
        cfg = dict(base, missalignment=dict(base['missalignment'], mode=mode))
        fails[mode] = check_tools(cfg, Log())[0]
    # off: MissAlignment env and models are not required; pretrained needs env + models; train needs env
    assert fails['pretrained'] == fails['off'] + 2
    assert fails['train'] == fails['off'] + 1
