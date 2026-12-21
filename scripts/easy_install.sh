#!/bin/bash
# easiermode in ONE command, for beginners: (1) your easiermode conda env, (2) the tools into <repo>/tools,
# (3) the connection between them (easiermode setup). Steps already done are skipped, so running it again is safe.
#
#   bash <repo>/scripts/easy_install.sh            # dry-run: checks and shows what it would do, changes nothing
#   bash <repo>/scripts/easy_install.sh --apply    # does it (keep the terminal open; up to about 1 h)
#
# Options (normally none):
#   --tools <folder>    use a tool install that exists already (e.g. your lab's) instead of <repo>/tools
#   --no-missalignment  install the tools without MissAlignment (11 GB less)
#   --conda <conda.sh>  <conda>/etc/profile.d/conda.sh (default: the conda of this terminal)
#
# Needs: conda (conda --version works), internet, about 40 GB free next to the repo, and, only when the tools are
# installed here, a GPU (a workstation, or on an HPC an interactive GPU session). Details: USER_GUIDE.md section 3.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
APPLY=0; TOOLS=; TOOLS_ARGS=(); CONDA_SH=
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --tools) TOOLS="$2"; shift ;;
    --no-missalignment) TOOLS_ARGS+=(--no-missalignment) ;;
    --conda) CONDA_SH="$2"; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see: bash $0 --help)"; exit 2 ;;
  esac
  shift
done
[ -z "$TOOLS" ] && TOOLS="$REPO/tools"
TOOLS="$(readlink -m "$TOOLS")"
ENV=easiermode

echo "== easiermode easy install  ($(date '+%F %T'), host $(hostname -s), user $USER)"
echo "   mode  : $([ $APPLY = 1 ] && echo APPLY || echo 'dry-run (nothing is changed; add --apply to do it)')"
echo "   repo  : $REPO"
echo "   tools : $TOOLS"
echo

# conda
if [ -n "$CONDA_SH" ]; then :
elif [ -n "${CONDA_EXE:-}" ]; then CONDA_SH="$(dirname "$(dirname "$CONDA_EXE")")/etc/profile.d/conda.sh"
elif command -v conda >/dev/null 2>&1; then CONDA_SH="$(conda info --base)/etc/profile.d/conda.sh"; fi
if [ -z "$CONDA_SH" ] || [ ! -f "$CONDA_SH" ]; then
  echo "STOP: conda was not found in this terminal. Install or load it first (USER_GUIDE.md 3a), then run this again."
  exit 1
fi
# shellcheck disable=SC1090
set +u; source "$CONDA_SH"; set -u
echo "   conda : $CONDA_SH"

# what is there already
HAVE_ENV=0
conda env list | awk '{print $1}' | grep -qx "$ENV" && HAVE_ENV=1
HAVE_TOOLS=0
[ -f "$TOOLS/VERSIONS.txt" ] && HAVE_TOOLS=1
SITE=workstation; command -v sbatch >/dev/null 2>&1 && SITE=hpc

echo
echo "== Plan"
if [ $HAVE_ENV = 1 ]; then
  echo "   1. conda env '$ENV'  : exists; only re-links it to this repo (pip install -e, seconds)"
else
  echo "   1. conda env '$ENV'  : create it from environment.yml (about 1 GB, 3 min)"
fi
if [ $HAVE_TOOLS = 1 ]; then
  echo "   2. tools             : installed already ($TOOLS/VERSIONS.txt); skipped"
elif [ -e "$TOOLS" ] && [ "$TOOLS" != "$REPO/tools" ]; then
  echo "   2. tools             : STOP: $TOOLS has no VERSIONS.txt (not a finished tool install)"
else
  echo "   2. tools             : install into $TOOLS with scripts/install_tools.sh (about 35 GB, 30-60 min;"
  echo "                          WarpTools, easymode, AreTomo3, MissAlignment, cryoCARE, IceCream)"
fi
echo "   3. connect           : easiermode setup --site $SITE --tools-root $TOOLS (your ~/.easiermode/settings.yaml)"
echo

if [ $HAVE_TOOLS = 0 ]; then
  if [ -e "$TOOLS" ] && [ "$TOOLS" != "$REPO/tools" ]; then
    echo "Stopped: give the folder of a finished tool install (the one with VERSIONS.txt), or leave --tools out."
    exit 1
  fi
  # the tool installer checks GPU, disk and internet itself and says exactly what is missing
  echo "== Checks of the tool install (scripts/install_tools.sh, dry-run)"
  bash "$REPO/scripts/install_tools.sh" --root "$TOOLS" --conda "$CONDA_SH" "${TOOLS_ARGS[@]}" || {
    echo; echo "Stopped: fix what the tool check says above, then run this script again. Nothing was changed."; exit 1; }
  echo
fi

if [ $APPLY = 0 ]; then
  echo "RESULT: dry-run. Nothing was changed. If the plan looks right, run:"
  echo "    bash $REPO/scripts/easy_install.sh --apply$([ "$TOOLS" != "$REPO/tools" ] && echo " --tools $TOOLS")"
  exit 0
fi

trap 'echo; echo "ERROR: the easy install stopped (see the lines above). Fix the cause and run the same command again: finished steps are skipped."' ERR

echo "== 1/3 conda env '$ENV'"
if [ $HAVE_ENV = 0 ]; then
  conda env create -f "$REPO/environment.yml" -y
fi
conda activate "$ENV"
PYTHONNOUSERSITE=1 pip install -q -e "$REPO"
easiermode --version

echo
echo "== 2/3 tools"
if [ $HAVE_TOOLS = 1 ]; then
  echo "installed already: $TOOLS"
else
  bash "$REPO/scripts/install_tools.sh" --root "$TOOLS" --conda "$CONDA_SH" "${TOOLS_ARGS[@]}" --apply
fi

echo
echo "== 3/3 connect (easiermode setup)"
easiermode setup --site "$SITE" --tools-root "$TOOLS" --apply
trap - ERR

cat <<EOF

== Done. easiermode is installed and connected to its tools.
   In every new terminal first:   conda activate $ENV
   Then the easiest start:        easiermode gui
   (a window for the folders and options; it writes the commands for you. Or see USER_GUIDE.md section 4.)
EOF
