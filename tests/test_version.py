# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode --version shows where easiermode and its tools are."""

import os

import pytest

from easiermode import __version__, cli, config


def _version(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(['--version'])
    assert e.value.code == 0
    return capsys.readouterr().out


def test_version_without_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(tmp_path / 'none.yaml'))
    out = _version(capsys)
    assert out.splitlines()[0] == 'easiermode %s' % __version__
    assert config.REPO_DIR in out and 'none yet' in out


def test_version_shows_the_tools_folder(tmp_path, monkeypatch, capsys):
    root = str(tmp_path / 'tools')
    s = tmp_path / 's.yaml'
    s.write_text('site: hpc\nenvs:\n  easymode: %s\n  warp: x\n  missalignment: x\n  aretomo3: x\n'
                 % os.path.join(root, 'envs', 'easymode'))
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(s))
    assert 'tools folder      : %s' % root in _version(capsys)
