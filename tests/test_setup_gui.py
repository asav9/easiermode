# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Setup tab: what is installed already, and the easy_install.sh command it runs."""

import os

from easiermode import setup_gui as sg


def _conda(home):
    base = home / 'miniforge3'
    (base / 'etc' / 'profile.d').mkdir(parents=True)
    (base / 'etc' / 'profile.d' / 'conda.sh').write_text('')
    return base


def test_state_from_nothing_to_all_done(tmp_path):
    env = {'PATH': ''}
    s = sg.state(str(tmp_path / 'tools'), env, str(tmp_path))
    assert s['conda'][0] == 'missing'
    base = _conda(tmp_path)
    s = sg.state(str(tmp_path / 'tools'), env, str(tmp_path))
    assert [s[k][0] for k in ('conda', 'env', 'tools', 'connect')] == ['done', 'todo', 'todo', 'todo']
    (base / 'envs' / 'easiermode' / 'conda-meta').mkdir(parents=True)
    tools = tmp_path / 'tools'
    tools.mkdir()
    (tools / 'VERSIONS.txt').write_text('x')
    (tmp_path / '.easiermode').mkdir()
    (tmp_path / '.easiermode' / 'settings.yaml').write_text('envs:\n  easymode: %s/envs/easymode\n' % tools)
    s = sg.state(str(tools), env, str(tmp_path))
    assert all(s[k][0] == 'done' for k in s), s


def test_conda_found_from_conda_exe(tmp_path):
    base = _conda(tmp_path / 'x')
    assert sg.find_conda({'CONDA_EXE': str(base / 'bin' / 'conda'), 'PATH': ''}, str(tmp_path)) == str(base)


def test_command():
    c = sg.command(os.path.join(sg.REPO, 'tools'), False, False, None)
    assert c == ['bash', os.path.join(sg.REPO, 'scripts', 'easy_install.sh')]
    c = sg.command('/lab/tools', True, True, '/c')
    assert c[2:] == ['--apply', '--tools', '/lab/tools', '--no-missalignment', '--conda', '/c/etc/profile.d/conda.sh']


def test_step_markers():
    st = None
    for line, want in (('hello\n', None), ('== 1/3 conda env\n', 'env'), ('x\n', 'env'), ('== 2/3 tools\n', 'tools'),
                       ('== 3/3 connect\n', 'connect')):
        st = sg.step_of(line, st)
        assert st == want
