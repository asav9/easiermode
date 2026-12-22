#!/bin/bash
# easiermode from nothing, in ONE command: get easiermode, then install it (conda if missing, env, tools, settings).
# Works from a pipe, so a new user needs nothing downloaded first:
#
#   curl -fsSL https://raw.githubusercontent.com/asav9/easiermode/main/scripts/bootstrap.sh | bash                    # dry-run
#   curl -fsSL https://raw.githubusercontent.com/asav9/easiermode/main/scripts/bootstrap.sh | bash -s -- --apply      # does it
#
# or, with the repo already here:  bash <repo>/scripts/bootstrap.sh [--apply] [options]
#
# Without --apply it only shows what it would do and changes nothing.
#
# Options:
#   --folder <folder>    where easiermode goes (default: ~/easiermode; about 40 GB free, the tools go inside it).
#                        An easiermode folder that exists (e.g. your lab's) is used as it is.
#   --gui                after cloning, open the Setup window (needs a desktop) instead of installing in the terminal
#   --repo-url <url>     clone from here (default: $EASIERMODE_REPO_URL, else https://github.com/asav9/easiermode.git)
#   --branch <name>      branch to clone (default: main)
#   Any other option (--tools <folder>, --site workstation|hpc, --no-missalignment, --no-install-conda, ...) is
#   passed on to scripts/easy_install.sh.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

URL="${EASIERMODE_REPO_URL:-https://github.com/asav9/easiermode.git}"
BRANCH=main; FOLDER="$HOME/easiermode"; APPLY=0; GUI=0; PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --gui) GUI=1 ;;
    --folder) FOLDER="$2"; shift ;;
    --repo-url) URL="$2"; shift ;;
    --branch) BRANCH="$2"; shift ;;
    --tools|--site|--conda) PASS+=("$1" "$2"); shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) PASS+=("$1") ;;
  esac
  shift
done
FOLDER="$(readlink -m "$FOLDER")"
[ $APPLY = 1 ] && PASS+=(--apply)

echo "== easiermode bootstrap"
echo "   mode   : $([ $APPLY = 1 ] && echo APPLY || echo 'dry-run (nothing is changed; add --apply to do it)')"
echo "   folder : $FOLDER"
echo "   source : $URL ($BRANCH)"

if [ -f "$FOLDER/environment.yml" ] && [ -f "$FOLDER/scripts/easy_install.sh" ]; then
  echo "   get    : $FOLDER is an easiermode folder already; using it"
else
  if [ -e "$FOLDER" ] && { [ ! -d "$FOLDER" ] || [ -n "$(ls -A "$FOLDER" 2>/dev/null)" ]; }; then
    echo "STOP: $FOLDER exists, is not empty and is not an easiermode folder. Give a new folder with --folder."
    exit 1
  fi
  PARENT="$(dirname "$FOLDER")"
  while [ ! -d "$PARENT" ]; do PARENT="$(dirname "$PARENT")"; done
  [ -w "$PARENT" ] || { echo "STOP: cannot write in $PARENT"; exit 1; }
  if command -v git >/dev/null 2>&1; then HOW="git clone"
  elif command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1; then HOW="download of the branch as .tar.gz (git is missing, so 'git pull' will not work later)"
  else echo "STOP: git (or curl and tar) is needed to get easiermode."; exit 1; fi
  echo "   get    : $HOW into $FOLDER, free disk there: $(df -BG --output=avail "$PARENT" | tail -1 | tr -d ' ') (needs about 40 GB)"
  if [ $APPLY = 0 ]; then
    echo "   then   : scripts/easy_install.sh: conda (if missing), easiermode env, tools (30-60 min), settings"
    echo
    echo "RESULT: dry-run. Nothing was changed. Run the same with --apply."
    exit 0
  fi
  mkdir -p "$(dirname "$FOLDER")"
  if command -v git >/dev/null 2>&1; then
    git clone --branch "$BRANCH" "$URL" "$FOLDER"
  else
    mkdir -p "$FOLDER"
    curl -fsSL "${URL%.git}/archive/refs/heads/$BRANCH.tar.gz" | tar -xz --strip-components=1 -C "$FOLDER"
  fi
fi

if [ $GUI = 1 ] && [ $APPLY = 1 ]; then
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && [ "$(uname -s)" = Linux ]; then
    echo "   gui    : no desktop here (no DISPLAY); installing in the terminal instead"
  else
    # the Setup window needs a Python with Tkinter: conda's. Install Miniforge first when conda is missing.
    if ! command -v conda >/dev/null 2>&1 && [ ! -x "${MINIFORGE_DIR:-$HOME/miniforge3}/bin/conda" ]; then
      bash "$FOLDER/scripts/install_miniforge.sh" --apply
    fi
    exec bash "$FOLDER/scripts/setup_gui.sh"
  fi
fi
exec bash "$FOLDER/scripts/easy_install.sh" --folder "$FOLDER" --repo-url "$URL" ${PASS[@]+"${PASS[@]}"}
