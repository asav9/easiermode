# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Tools tab of easiermode gui: which tools easiermode uses (folder, versions), and install / connect them.

You give the easiermode folder: a new (empty) folder gets easiermode cloned from GitHub and its tools in
<folder>/tools; an easiermode folder that exists (e.g. your lab's, with tools/ inside) is used as it is. It runs
scripts/easy_install.sh --folder <folder> (a check first, then the same with --apply after you confirm) and shows
each step with its state and the output. Standard library only (no yaml, no easiermode env needed), so it also opens
BEFORE anything is installed: scripts/setup_gui.sh starts it with the conda base Python. A plain Tkinter window:
no web server, no tunnel; the install is a child of the window (closing the window stops it; run it again to
continue).
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import threading

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = 'easiermode'
STEPS = (('get', 'easiermode folder', 'cloned from GitHub if new; seconds'),
         ('env', 'easiermode and its conda environment', 'about 1 GB, 3 min'),
         ('tools', 'tools: WarpTools, easymode, AreTomo3, MissAlignment, cryoCARE, IceCream',
          'about 35 GB, 30-60 min'),
         ('connect', 'write your easiermode settings', 'seconds'))
MARKS = (('== get easiermode', 'get'), ('== 1/3', 'env'), ('== 2/3', 'tools'), ('== 3/3', 'connect'))
SITES = (('workstation', 'Workstation'), ('hpc', 'HPC (Slurm)'))
BADGE = {'done': ('#e3f5e8', '#1a7f37'), 'running': ('#e6ecfb', '#2f55d4'), 'pending': ('#eef0f3', '#555b66'),
         'FAILED': ('#fde8e8', '#c62828'), 'missing': ('#fde8e8', '#c62828'), 'problem': ('#fde8e8', '#c62828')}


def find_conda(environ=None, home=None):
    """conda's base folder (the one with etc/profile.d/conda.sh), or None."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    cands = []
    if environ.get('CONDA_EXE'):
        cands.append(os.path.dirname(os.path.dirname(environ['CONDA_EXE'])))
    exe = shutil.which('conda', path=environ.get('PATH'))
    if exe:
        cands.append(os.path.dirname(os.path.dirname(os.path.realpath(exe))))
    cands += [os.path.join(home, d) for d in ('miniforge3', 'miniconda3', 'anaconda3', 'mambaforge')]
    for c in cands:
        if os.path.isfile(os.path.join(c, 'etc', 'profile.d', 'conda.sh')):
            return c
    return None


def env_path(base, home=None):
    """The easiermode env folder if it exists (base/envs or ~/.conda/envs), else None."""
    home = home or os.path.expanduser('~')
    for d in ([os.path.join(base, 'envs')] if base else []) + [os.path.join(home, '.conda', 'envs')]:
        p = os.path.join(d, ENV)
        if os.path.isdir(os.path.join(p, 'conda-meta')):
            return p
    return None


def settings_tools(home=None):
    """The tools folder named in ~/.easiermode/settings.yaml (read as text: no yaml here), or ''."""
    p = os.path.join(home or os.path.expanduser('~'), '.easiermode', 'settings.yaml')
    try:
        text = open(p).read()
    except OSError:
        return ''
    m = re.search(r'^\s*easymode:\s*(\S+)', text, re.M)
    return os.path.dirname(os.path.dirname(m.group(1).rstrip('/'))) if m else ''


TOOL_NAMES = ('warp', 'easymode', 'AreTomo3', 'miss-alignment', 'cryoCARE', 'IceCream')


def versions(tools):
    """[(tool, version or None)] from <tools>/VERSIONS.txt (None: not in it)."""
    try:
        lines = open(os.path.join(tools, 'VERSIONS.txt')).read().splitlines()
    except OSError:
        return []
    got = {}
    for l in lines:
        w = l.split()
        if len(w) >= 2 and w[0] in TOOL_NAMES:
            got[w[0]] = w[1]
    return [(n, got.get(n)) for n in TOOL_NAMES]


def versions_text(tools):
    v = versions(tools)
    if not v:
        return 'no VERSIONS.txt in %s' % tools
    have = ['%s %s' % (n, x) for n, x in v if x]
    miss = [n for n, x in v if not x]
    return ', '.join(have) + ('   (not installed: %s)' % ', '.join(miss) if miss else '')


def is_easiermode(folder):
    return os.path.isfile(os.path.join(folder, 'environment.yml')) and \
        os.path.isfile(os.path.join(folder, 'scripts', 'easy_install.sh'))


def default_folder(home=None):
    """The easiermode folder whose tools your settings use (if it is one), else the one this file is in."""
    t = settings_tools(home)
    if t and is_easiermode(os.path.dirname(t)):
        return os.path.dirname(t)
    return REPO


def other_tools(folder, home=None):
    """The finished tool install your settings use, when it is NOT <folder>/tools and <folder> (an easiermode folder)
    has no tools of its own (e.g. your lab's install): then Check/Install only re-connect to it. Else None."""
    linked = settings_tools(home)
    folder = os.path.abspath(os.path.expanduser(folder or REPO))
    tools = os.path.join(folder, 'tools')
    if (linked and os.path.isfile(os.path.join(linked, 'VERSIONS.txt')) and is_easiermode(folder)
            and not os.path.isfile(os.path.join(tools, 'VERSIONS.txt'))
            and os.path.realpath(linked) != os.path.realpath(tools)):
        return linked
    return None


def state(folder, environ=None, home=None):
    """{step: (state, detail)} of what is there already; state: done | pending | missing | problem."""
    base = find_conda(environ, home)
    env = env_path(base, home)
    folder = os.path.abspath(os.path.expanduser(folder or REPO))
    tools = os.path.join(folder, 'tools')
    if is_easiermode(folder):
        get = ('done', folder)
    elif os.path.exists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
        get = ('problem', '%s is not empty and not an easiermode folder: give a new folder' % folder)
    else:
        get = ('pending', 'will be cloned from GitHub into %s' % folder)
    linked = settings_tools(home)
    other = other_tools(folder, home)
    if other:                           # connected to another finished install: keep using it
        tools = other
    return {'conda': ('done', 'using the conda in %s' % base) if base else
            ('missing', 'no conda found: install Miniforge first (USER_GUIDE.md 3a), then open this again'),
            'get': get,
            'env': ('done', env) if env else ('pending', 'will be made from environment.yml'),
            'tools': ('done', 'in use: %s (%s)' % (tools, versions_text(tools))) if other else
            ('done', versions_text(tools)) if os.path.isfile(os.path.join(tools, 'VERSIONS.txt'))
            else ('pending', 'installed fresh into %s' % tools),
            'connect': ('done', 'your settings use %s' % linked) if linked and os.path.realpath(linked) ==
            os.path.realpath(tools) else ('pending', 'tells easymode where AreTomo3 is, then easiermode setup')}


def machine(environ=None):
    """(site, gpu text, note or '') for this machine. No GPU is fine: the install does not need one."""
    environ = os.environ if environ is None else environ
    site = 'hpc' if shutil.which('sbatch', path=environ.get('PATH')) else 'workstation'
    gpu = ''
    if shutil.which('nvidia-smi', path=environ.get('PATH')):
        try:
            out = subprocess.run(['nvidia-smi', '-L'], capture_output=True, text=True, timeout=20).stdout
            n = len([l for l in out.splitlines() if l.startswith('GPU ')])
            gpu = '%d GPU%s' % (n, 's' if n > 1 else '') if n else ''
        except (OSError, subprocess.SubprocessError):
            pass
    note = ''
    if not gpu:
        note = ('No GPU on this machine: fine for installing (the GPU builds are installed anyway). The machines '
                'that later RUN the tools need an NVIDIA GPU with driver 570 or newer.')
    return site, gpu or 'no GPU', note


def command(folder, no_ma=False, apply=False, conda_base=None, site=None, tools=None):
    """argv of scripts/easy_install.sh for these settings (tools: a finished tool install to use instead)."""
    a = ['bash', os.path.join(REPO, 'scripts', 'easy_install.sh')]
    if apply:
        a.append('--apply')
    a += ['--folder', os.path.abspath(os.path.expanduser(folder or REPO))]
    if site:
        a += ['--site', site]
    if tools:
        a += ['--tools', tools]
    if no_ma:
        a.append('--no-missalignment')
    if conda_base:
        a += ['--conda', os.path.join(conda_base, 'etc', 'profile.d', 'conda.sh')]
    return a


def step_of(line, current):
    """The step a line of easy_install.sh output starts (or current)."""
    for mark, step in MARKS:
        if line.startswith(mark):
            return step
    return current


def build(root, nb, tk, ttk, messagebox, filedialog):
    """Add the Tools tab to the notebook nb. Returns (stop, busy) for closing the window."""
    page = tk.Frame(nb, bg='#f4f5f7')
    nb.add(page, text='Tools')
    body = tk.Frame(page, bg='#f4f5f7')
    body.pack(fill='both', expand=True, padx=40, pady=10)
    import tkinter.font as tkfont
    fam = tkfont.nametofont('TkDefaultFont').actual('family')     # a tuple ('TkDefaultFont', 10) is no font
    mono = tkfont.nametofont('TkFixedFont').actual('family')
    FONT = (fam, 10)
    BOLD = (fam, 10, 'bold')
    SMALL = (fam, 9)

    def card(title, expand=False):
        c = tk.Frame(body, bg='white', highlightthickness=1, highlightbackground='#d8dbe0')
        c.pack(fill='both' if expand else 'x', expand=expand, pady=6)
        top = tk.Frame(c, bg='white')
        top.pack(fill='x', padx=14, pady=(10, 4))
        tk.Label(top, text=title.upper(), font=BOLD, fg='#4a5160', bg='white').pack(side='left')
        inner = tk.Frame(c, bg='white')
        inner.pack(fill='both', expand=expand, padx=14, pady=(0, 12))
        return top, inner

    # -- card 0: the tools in use now --
    _, c0 = card('Tools in use now')
    inuse = tk.StringVar(value='')
    inuse_v = tk.StringVar(value='')
    tk.Label(c0, textvariable=inuse, font=BOLD, bg='white', anchor='w').pack(fill='x')
    tk.Label(c0, textvariable=inuse_v, font=SMALL, fg='#4a5160', bg='white', anchor='w', justify='left',
             wraplength=900).pack(fill='x')

    def show_inuse():
        t = settings_tools()
        inuse.set(t if t else 'none yet: install or connect them below')
        inuse_v.set(versions_text(t) if t else '')

    # -- card 1: install / connect --
    _, c1 = card('Install or connect')
    tk.Label(c1, text='Give the easiermode folder. A new (empty) folder: easiermode and all tools are installed '
                      'into it (30-60 minutes, about 40 GB, internet; no GPU needed). Your lab\'s easiermode folder '
                      '(with tools/ inside): it is only connected (about 3 minutes). Run it again at any time: '
                      'finished steps are skipped. Keep this window open until it says Done.',
             font=FONT, bg='white', justify='left', wraplength=860).grid(row=0, column=0, columnspan=3, sticky='w',
                                                                         pady=(0, 8))
    c1.columnconfigure(1, weight=1)
    folder = tk.StringVar(value=default_folder())
    no_ma = tk.BooleanVar(value=False)
    tk.Label(c1, text='easiermode folder', font=BOLD, bg='white').grid(row=2, column=0, sticky='w', padx=(0, 10))
    ttk.Entry(c1, textvariable=folder).grid(row=2, column=1, sticky='we', pady=2)

    def browse():
        d = filedialog.askdirectory(initialdir=os.path.dirname(folder.get().rstrip('/')) or REPO)
        if d:
            folder.set(d)
    ttk.Button(c1, text='Browse...', command=browse).grid(row=2, column=2, padx=(6, 0))
    hint = tk.StringVar(value='')
    tk.Label(c1, textvariable=hint, font=SMALL, fg='#6b7280', bg='white', justify='left', wraplength=760).grid(
        row=3, column=1, columnspan=2, sticky='w')
    tk.Checkbutton(c1, text='without MissAlignment (11 GB less; only for a new install)', variable=no_ma,
                   font=SMALL, bg='white', activebackground='white', highlightthickness=0).grid(
        row=4, column=1, sticky='w')
    note = tk.StringVar(value='')
    tk.Label(c1, textvariable=note, font=SMALL, fg='#6b7280', bg='white', justify='left', wraplength=860).grid(
        row=5, column=0, columnspan=3, sticky='w', pady=(4, 0))

    # -- card 2: steps, buttons --
    top2, c2 = card('Steps')
    pct = tk.StringVar(value='0 %')
    tk.Label(top2, textvariable=pct, font=BOLD, fg='#2f55d4', bg='white').pack(side='right')
    pbar = ttk.Progressbar(top2, maximum=100, length=200)
    pbar.pack(side='right', padx=8)
    badges, details = {}, {}
    c2.columnconfigure(0, weight=1)
    for i, (key, title, cost) in enumerate(STEPS):
        r = tk.Frame(c2, bg='white')
        r.grid(row=3 * i, column=0, sticky='we', pady=(6, 0))
        tk.Label(r, text=title, font=BOLD, bg='white').pack(side='left')
        if cost:
            tk.Label(r, text='  ·  ' + cost, font=FONT, fg='#6b7280', bg='white').pack(side='left')
        details[key] = tk.StringVar(value='')
        tk.Label(c2, textvariable=details[key], font=SMALL, fg='#6b7280', bg='white', anchor='w').grid(
            row=3 * i + 1, column=0, sticky='we')
        badges[key] = tk.Label(c2, text='', font=SMALL, width=10, padx=6, pady=2)
        badges[key].grid(row=3 * i, column=1, rowspan=2, sticky='e', padx=(10, 0))
        if i < len(STEPS) - 1:
            ttk.Separator(c2).grid(row=3 * i + 2, column=0, columnspan=2, sticky='we', pady=(6, 0))
    bar = tk.Frame(c2, bg='white')
    bar.grid(row=3 * len(STEPS), column=0, columnspan=2, sticky='w', pady=(12, 0))
    status = tk.StringVar(value='')

    # -- card 3: log --
    _, c3 = card('Install log', expand=True)
    out = tk.Text(c3, height=8, wrap='word', font=(mono, 9), bg='#1e1f24', fg='#e6e6e6',
                  insertbackground='#e6e6e6', relief='flat', padx=8, pady=6)
    out.pack(fill='both', expand=True)
    run = {'proc': None, 'checked': None, 'state': {}}

    def say(text):
        out.insert('end', text)
        out.see('end')

    def mark(step, st, detail=None):
        run['state'][step] = st
        bg, fg = BADGE.get(st, BADGE['pending'])
        badges[step].config(text='● ' + st, bg=bg, fg=fg)
        if detail is not None:
            details[step].set(detail if len(detail) < 130 else detail[:127] + '...')
        done = sum(1 for k, _, _ in STEPS if run['state'].get(k) == 'done') + \
            0.5 * sum(1 for k, _, _ in STEPS if run['state'].get(k) == 'running')
        pbar['value'] = 100.0 * done / len(STEPS)
        pct.set('%d %%' % round(pbar['value']))

    def show_state(*a):
        s = state(folder.get().strip())
        for key, _, _ in STEPS:
            mark(key, *s[key])
        if s['conda'][0] != 'done':             # this window runs on conda's Python, so this is rare
            note.set(s['conda'][1])
        f = os.path.abspath(os.path.expanduser(folder.get().strip() or REPO))
        other = other_tools(f)
        if other:
            hint.set('tools: your settings use %s, so it is kept (Check/Install only re-connect). To install new '
                     'tools instead, give a new (empty) folder.' % other)
        else:
            hint.set('tools: %s  (about 35 GB; on the HPC: storage the compute nodes can see). A new folder: '
                     'easiermode is cloned into it.' % os.path.join(f, 'tools'))
        return s

    def settings():
        return (folder.get().strip(), bool(no_ma.get()))

    def start(apply):
        s = show_state()
        out.delete('1.0', 'end')
        bad = [s[k][1] for k in ('conda', 'get') if s[k][0] in ('missing', 'problem')]   # conda: shown only if missing
        if bad:
            say('\n'.join(bad) + '\n')
            status.set('Fix this first: ' + bad[0])
            return
        argv = command(folder.get().strip(), no_ma.get(), apply, find_conda(),
                       tools=other_tools(folder.get().strip()))   # workstation/hpc: found by itself
        say('$ %s\n' % ' '.join(argv))
        set_busy(True)
        status.set('Installing ... (keep this window open)' if apply else 'Checking ...')

        def job():
            env = dict(os.environ, PYTHONNOUSERSITE='1')
            env.pop('PYTHONPATH', None)
            try:
                pr = subprocess.Popen(argv, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, bufsize=1, env=env,
                                      start_new_session=True)   # its own group: Stop ends conda/pip too
            except OSError as e:
                root.after(0, finish, apply, 1, 'ERROR: %s\n' % e, None)
                return
            run['proc'] = pr
            text, step = '', None
            for line in pr.stdout:
                text += line
                new = step_of(line, step) if apply else step
                if new != step:
                    if step:
                        root.after(0, mark, step, 'done')
                    root.after(0, mark, new, 'running')
                    root.after(0, status.set, 'Running: %s' % new)
                    step = new
                root.after(0, say, line)
            code = pr.wait()
            run['proc'] = None
            root.after(0, finish, apply, code, text, step)
        threading.Thread(target=job, daemon=True).start()

    def finish(apply, code, text, step):
        if apply:
            if code == 0:
                show_state()
                show_inuse()
                status.set('Done. Next: "Open the full easiermode window", or in a terminal: conda activate '
                           'easiermode, then easiermode gui')
            else:
                if step:
                    mark(step, 'FAILED')
                status.set('Stopped with an error (exit %d): read the last lines of the log, fix the cause, then '
                           '"Check" and "Install" again; finished steps are skipped.' % code)
            run['checked'] = None
        elif code == 0 and 'RESULT: dry-run' in text:
            run['checked'] = settings()
            status.set('Check passed: the plan is in the log. "Install" does it.')
        else:
            run['checked'] = None
            status.set('The check found a problem (see the log). Nothing was changed.')
        set_busy(False)

    def install():
        if run['checked'] != settings():
            status.set('The settings changed since the check: press "Check" first.')
            set_busy(False)
            return
        s = show_state()
        todo = [title for key, title, _ in STEPS if s[key][0] != 'done']
        if not messagebox.askokcancel('Install?', 'This does:\n\n  %s\n\n%s\n\nKeep this window open until it says '
                                      'Done (closing it stops the install; run it again to continue).' % (
                                          '\n  '.join(todo) or 'nothing (all done)',
                                          'The tools take 30-60 min and about 35 GB.' if s['tools'][0] != 'done'
                                          else 'About 3 minutes.')):
            return
        start(True)

    def stop():
        pr = run['proc']
        if pr and pr.poll() is None and messagebox.askokcancel('Stop?', 'Stop the install? Finished steps are '
                                                               'kept; run it again later to continue.'):
            os.killpg(pr.pid, signal.SIGTERM)

    def open_full():
        exe = os.path.join(env_path(find_conda()) or '', 'bin', 'easiermode')
        if not os.path.isfile(exe):
            status.set('easiermode is not installed yet.')
            return
        subprocess.Popen([exe, 'gui'], cwd=os.path.expanduser('~'), start_new_session=True)

    def set_busy(b):
        chk_btn.config(state='disabled' if b else 'normal')
        inst_btn.config(state='normal' if (run['checked'] and not b) else 'disabled')
        stop_btn.config(state='normal' if b else 'disabled')
        open_btn.config(state='normal' if (env_path(find_conda()) and not b) else 'disabled')

    chk_btn = ttk.Button(bar, text='Check (changes nothing)', command=lambda: start(False))
    chk_btn.pack(side='left')
    inst_btn = ttk.Button(bar, text='Install', command=install)
    inst_btn.pack(side='left', padx=6)
    stop_btn = ttk.Button(bar, text='Stop', command=stop)
    stop_btn.pack(side='left')
    open_btn = ttk.Button(bar, text='Open the full easiermode window', command=open_full)
    open_btn.pack(side='left', padx=6)
    tk.Label(bar, textvariable=status, font=FONT, fg='#2f55d4', bg='white', justify='left', wraplength=520).pack(
        side='left', padx=8)

    def describe(*a):
        st = show_state()
        if st['conda'][0] == 'done':
            n = machine()[2]
            note.set(n if st['tools'][0] != 'done' else '')
    folder.trace_add('write', describe)
    show_inuse()
    show_state()
    set_busy(False)
    root.after(200, describe)

    def stop_on_close():
        pr = run['proc']
        if pr and pr.poll() is None:
            os.killpg(pr.pid, signal.SIGTERM)
    return stop_on_close, lambda: bool(run['proc'] and run['proc'].poll() is None)


def main():
    """The Tools tab alone, in its own window (also before easiermode is installed)."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError as e:
        print('ERROR: this Python has no Tkinter (%s). Use the Python of your conda base: '
              '<conda>/bin/python %s' % (e, os.path.abspath(__file__)))
        return 1
    if not os.environ.get('DISPLAY') and sys.platform.startswith('linux'):
        print('ERROR: no display. Open this in a desktop session (on the HPC: an Open OnDemand interactive '
              'desktop), or use the terminal: bash %s/scripts/easy_install.sh' % REPO)
        return 1
    root = tk.Tk()
    root.title('easiermode tools')
    root.geometry('1100x900')
    nb = ttk.Notebook(root)
    nb.pack(fill='both', expand=True, padx=6, pady=6)
    stop, busy = build(root, nb, tk, ttk, messagebox, filedialog)

    def on_close():
        if busy() and not messagebox.askokcancel('Quit?', 'The install is still running. Quit and stop it?'):
            return
        stop()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW', on_close)
    root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
