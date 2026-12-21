# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Setup tab of easiermode gui: install easiermode, its tools and connect them, with one button.

It runs scripts/easy_install.sh (a check first, then the same with --apply after you confirm) and shows its steps
and output. Standard library only (no yaml, no easiermode env needed), so it also opens BEFORE anything is
installed: scripts/setup_gui.sh starts it with the conda base Python. A plain Tkinter window: no web server, no
tunnel; the install is a child of the window (closing the window stops it; run the same again to continue).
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
STEPS = (('conda', 'conda', 'finds your conda'),
         ('env', "easiermode's conda env", 'about 1 GB, 3 min'),
         ('tools', 'tools: WarpTools, easymode, AreTomo3, MissAlignment, cryoCARE, IceCream',
          'about 35 GB, 30-60 min; needs a GPU machine'),
         ('connect', 'connect them (easiermode setup)', 'seconds'))
MARKS = (('== 1/3', 'env'), ('== 2/3', 'tools'), ('== 3/3', 'connect'))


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


def state(tools, environ=None, home=None):
    """{step: (state, detail)} of what is installed already; state: done | todo | missing."""
    base = find_conda(environ, home)
    env = env_path(base, home)
    tools = os.path.abspath(os.path.expanduser(tools)) if tools else os.path.join(REPO, 'tools')
    have_tools = os.path.isfile(os.path.join(tools, 'VERSIONS.txt'))
    linked = settings_tools(home)
    return {'conda': ('done', 'using the conda in %s' % base) if base else
            ('missing', 'no conda found: install Miniforge first (USER_GUIDE.md 3a), then open this again'),
            'env': ('done', env) if env else ('todo', 'will be made from environment.yml'),
            'tools': ('done', 'installed in %s' % tools) if have_tools else
            ('todo', 'will be installed into %s' % tools),
            'connect': ('done', 'your settings use %s' % linked) if linked and os.path.realpath(linked) ==
            os.path.realpath(tools) else ('todo', 'writes ~/.easiermode/settings.yaml for %s' % tools)}


def machine(environ=None):
    """(site, gpu text, warning or '') for this machine."""
    environ = os.environ if environ is None else environ
    site = 'hpc' if shutil.which('sbatch', path=environ.get('PATH')) else 'workstation'
    gpu = ''
    if shutil.which('nvidia-smi', path=environ.get('PATH')):
        try:
            out = subprocess.run(['nvidia-smi', '-L'], capture_output=True, text=True, timeout=20).stdout
            n = len([l for l in out.splitlines() if l.startswith('GPU ')])
            gpu = '%d GPU(s)' % n if n else ''
        except (OSError, subprocess.SubprocessError):
            pass
    warn = ''
    if not gpu:
        warn = ('No GPU on this machine: installing the tools needs one. If your lab already has a tool install, '
                'give its folder above (then nothing big is installed). Otherwise open this window in a GPU '
                'session (HPC: an interactive desktop / session with a GPU).')
    elif site == 'hpc' and not environ.get('SLURM_JOB_ID'):
        warn = 'HPC login node: install the tools in an interactive GPU session, not here.'
    return site, gpu or 'no GPU', warn


def command(tools, no_ma=False, apply=False, conda_base=None):
    """argv of scripts/easy_install.sh for these settings."""
    a = ['bash', os.path.join(REPO, 'scripts', 'easy_install.sh')]
    if apply:
        a.append('--apply')
    if tools and os.path.realpath(os.path.expanduser(tools)) != os.path.realpath(os.path.join(REPO, 'tools')):
        a += ['--tools', os.path.abspath(os.path.expanduser(tools))]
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
    """Add the Setup tab to the notebook nb. Returns a function that stops a running install (for closing)."""
    sf = ttk.Frame(nb, padding=8)
    nb.add(sf, text='Setup (first time)')
    sf.columnconfigure(1, weight=1)
    ttk.Label(sf, text='Installs easiermode and its tools and connects them: one button. Steps already done are '
                       'skipped, so you can run it again at any time (also after an error).',
              wraplength=900).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 8))
    tools = tk.StringVar(value=settings_tools() or os.path.join(REPO, 'tools'))   # the one in use, if any
    no_ma = tk.BooleanVar(value=False)
    ttk.Label(sf, text='Tools folder').grid(row=1, column=0, sticky='w')
    ttk.Entry(sf, textvariable=tools).grid(row=1, column=1, sticky='we')

    def browse():
        d = filedialog.askdirectory(initialdir=os.path.dirname(tools.get()) or REPO)
        if d:
            tools.set(d)
    ttk.Button(sf, text='Browse...', command=browse).grid(row=1, column=2, padx=4)
    ttk.Label(sf, text='default: tools/ in the easiermode folder (about 35 GB). Your lab already has a tool install '
                       '(a folder with VERSIONS.txt)? Give that folder: then only the env and the connection are '
                       'made (about 3 min).', foreground='gray40', wraplength=900).grid(
        row=2, column=1, columnspan=2, sticky='w')
    ttk.Checkbutton(sf, text='without MissAlignment (11 GB less; only for a new tool install)',
                    variable=no_ma).grid(row=3, column=1, sticky='w', pady=2)
    info = tk.StringVar(value='')
    warn = tk.StringVar(value='')
    ttk.Label(sf, textvariable=info).grid(row=4, column=0, columnspan=3, sticky='w', pady=(6, 0))
    ttk.Label(sf, textvariable=warn, foreground='#b05000', wraplength=900).grid(row=5, column=0, columnspan=3,
                                                                                sticky='w')
    bar = ttk.Frame(sf)
    bar.grid(row=6, column=0, columnspan=3, sticky='w', pady=(8, 4))
    status = tk.StringVar(value='')
    ttk.Label(sf, textvariable=status, foreground='#204080', wraplength=900).grid(row=7, column=0, columnspan=3,
                                                                                 sticky='w')
    out = tk.Text(sf, height=12, wrap='word', font=('TkFixedFont', 9))
    out.grid(row=8, column=0, columnspan=3, sticky='nsew', pady=4)
    sf.rowconfigure(8, weight=1)
    # progress at the bottom of the tab
    ttk.Label(sf, text='Progress', font=('TkDefaultFont', 10, 'bold')).grid(row=9, column=0, sticky='w',
                                                                            pady=(6, 0))
    pfr = ttk.Frame(sf)
    pfr.grid(row=9, column=1, columnspan=2, sticky='we', pady=(6, 0))
    pbar = ttk.Progressbar(pfr, maximum=len(STEPS), length=300)
    pbar.pack(side='left')
    pct = tk.StringVar(value='0 %')
    ttk.Label(pfr, textvariable=pct, font=('TkDefaultFont', 11, 'bold')).pack(side='left', padx=8)
    tree = ttk.Treeview(sf, columns=('state', 'detail'), height=4)
    tree.heading('#0', text='step')
    tree.heading('state', text='state')
    tree.heading('detail', text='detail')
    tree.column('#0', width=380)
    tree.column('state', width=80)
    tree.column('detail', width=520)
    tree.grid(row=10, column=0, columnspan=3, sticky='we', pady=4)
    for key, title, cost in STEPS:
        tree.insert('', 'end', iid=key, text='%s  (%s)' % (title, cost), values=('', ''))
    run = {'proc': None, 'checked': None}

    def say(text):
        out.insert('end', text)
        out.see('end')

    def mark(step, st, detail=None):
        old = tree.item(step, 'values')
        tree.item(step, values=(st, old[1] if detail is None else detail))
        pbar['value'] = sum(1 for k, _, _ in STEPS if tree.item(k, 'values')[0] == 'done') + \
            0.5 * sum(1 for k, _, _ in STEPS if tree.item(k, 'values')[0] == 'running')
        pct.set('%d %%' % round(100.0 * pbar['value'] / len(STEPS)))

    def show_state(*a):
        s = state(tools.get().strip())
        for key, _, _ in STEPS:
            mark(key, *s[key])
        return s

    def settings():
        return (tools.get().strip(), bool(no_ma.get()))

    def start(apply):
        s = show_state()
        if s['conda'][0] != 'done':
            out.delete('1.0', 'end')
            say(s['conda'][1] + '\n')
            return
        argv = command(tools.get().strip(), no_ma.get(), apply, find_conda())
        out.delete('1.0', 'end')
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
                    step = new
                root.after(0, say, line)
            code = pr.wait()
            run['proc'] = None
            root.after(0, finish, apply, code, text, step)
        threading.Thread(target=job, daemon=True).start()

    def finish(apply, code, text, step):
        set_busy(False)
        if code and step:
            mark(step, 'FAILED')
        if apply:
            if code == 0:
                show_state()
                status.set('Done. Next: open the full easiermode window (button) or, in a terminal: '
                           'conda activate easiermode, then easiermode gui')
                open_btn.config(state='normal')
            else:
                status.set('Stopped with an error (exit %d): read the last lines above, fix the cause, then press '
                           '"Check" and "Install" again; finished steps are skipped.' % code)
            run['checked'] = None
        elif code == 0 and 'RESULT: dry-run' in text:
            run['checked'] = settings()
            status.set('Check passed: the plan is above. "Install" does it.')
        else:
            run['checked'] = None
            status.set('The check found a problem (see above). Nothing was changed.')
        inst_btn.config(state='normal' if run['checked'] else 'disabled')

    def install():
        if run['checked'] != settings():
            status.set('The settings changed since the check: press "Check" first.')
            inst_btn.config(state='disabled')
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
        for x in (chk_btn, inst_btn, open_btn):
            x.config(state='disabled' if b else 'normal')
        stop_btn.config(state='normal' if b else 'disabled')
        if not b:
            inst_btn.config(state='normal' if run['checked'] else 'disabled')
            open_btn.config(state='normal' if env_path(find_conda()) else 'disabled')

    chk_btn = ttk.Button(bar, text='Check (changes nothing)', command=lambda: start(False))
    chk_btn.pack(side='left')
    inst_btn = ttk.Button(bar, text='Install', command=install, state='disabled')
    inst_btn.pack(side='left', padx=6)
    stop_btn = ttk.Button(bar, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left')
    open_btn = ttk.Button(bar, text='Open the full easiermode window', command=open_full)
    open_btn.pack(side='left', padx=6)

    def describe():
        site, gpu, w = machine()
        info.set('This machine: %s (%s), %s' % (os.uname().nodename.split('.')[0], site, gpu))
        need = state(tools.get().strip())['tools'][0] != 'done'
        warn.set(w if need else '')
    tools.trace_add('write', lambda *a: (show_state(), describe()))
    show_state()
    root.after(200, describe)
    open_btn.config(state='normal' if env_path(find_conda()) else 'disabled')

    def stop_on_close():
        pr = run['proc']
        if pr and pr.poll() is None:
            os.killpg(pr.pid, signal.SIGTERM)
    return stop_on_close, lambda: bool(run['proc'] and run['proc'].poll() is None)


def main():
    """The Setup tab alone, in its own window (before easiermode is installed)."""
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
    root.title('easiermode setup')
    root.geometry('1000x720')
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
