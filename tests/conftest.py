# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Every test gets its own user settings file (EASIERMODE_SETTINGS), never the real ~/.easiermode/settings.yaml."""
import pytest

TEST_ENVS = {'easymode': 'easymode', 'warp': 'warp', 'missalignment': 'miss-alignment',
             'aretomo3': '/nonexistent/AreTomo3'}


@pytest.fixture(autouse=True)
def user_settings(tmp_path_factory, monkeypatch):
    d = tmp_path_factory.mktemp('settings')
    p = d / 'settings.yaml'
    p.write_text('site: workstation\nenvs:\n' +
                 ''.join('  %s: %s\n' % kv for kv in TEST_ENVS.items()))
    monkeypatch.setenv('EASIERMODE_SETTINGS', str(p))
    return p
