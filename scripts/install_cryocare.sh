#!/bin/bash
# Add the cryoCARE env (denoise.method: cryocare) to an easiermode tool install: <root>/envs/cryocare.
# scripts/install_tools.sh calls it for a new install; run it alone to add cryoCARE to an install made before.
# Only the person who made the install runs it (a lab's shared install is read-only for everybody else).
#
# Dry-run by default (prints the plan, changes nothing). Real install only with --apply.
#   bash <repo>/scripts/install_cryocare.sh --root <tools folder>            # plan
#   bash <repo>/scripts/install_cryocare.sh --root <tools folder> --apply    # install (internet, about 5 GB, 10 min)
# Options: --conda <conda.sh> (default: the conda active in this shell)
# Nothing else in the install is touched; VERSIONS.txt gets one line. If envs/cryocare exists, it stops.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

CC_VER=0.2.2; TF_VER=2.15.1
ROOT=; CONDA_SH=; APPLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --root) ROOT="$2"; shift ;;
    --conda) CONDA_SH="$2"; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done
unset PYTHONPATH; export PYTHONNOUSERSITE=1
export PIP_CONFIG_FILE=/dev/null     # only pypi.org, as in install_tools.sh
unset PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_FIND_LINKS PIP_NO_INDEX
if [ -z "$CONDA_SH" ]; then
  if [ -n "${CONDA_EXE:-}" ]; then CONDA_SH="$(dirname "$(dirname "$CONDA_EXE")")/etc/profile.d/conda.sh"
  elif command -v conda >/dev/null 2>&1; then CONDA_SH="$(conda info --base)/etc/profile.d/conda.sh"; fi
fi

echo "== install_cryocare.sh: cryoCARE $CC_VER, TensorFlow $TF_VER, python 3.10 -> ${ROOT:-?}/envs/cryocare"
ok=1
if [ -z "$ROOT" ]; then echo "   STOP  give --root <tools folder> (the one with VERSIONS.txt)"; ok=0
else
  ROOT="$(readlink -f "$ROOT")"
  if [ -d "$ROOT/envs" ]; then echo "   OK    tool install: $ROOT"
  else echo "   STOP  $ROOT has no envs/ (not an easiermode tool install)"; ok=0; fi
  if [ -e "$ROOT/envs/cryocare" ]; then echo "   STOP  $ROOT/envs/cryocare exists already; nothing to do"; ok=0; fi
  if [ -w "$ROOT/envs" ]; then echo "   OK    can write in $ROOT/envs"
  else echo "   STOP  cannot write in $ROOT/envs (only the person who made the install adds to it)"; ok=0; fi
fi
if [ -f "$CONDA_SH" ]; then echo "   OK    conda.sh found"; else echo "   STOP  conda.sh not found: ${CONDA_SH:-?} (give --conda)"; ok=0; fi
[ $ok = 1 ] || { echo; echo "Stopped because of the STOP line(s) above. Nothing was changed."; exit 1; }
if [ $APPLY = 0 ]; then echo; echo "Dry-run only. Nothing changed. Now you can run it again with --apply to install."; exit 0; fi

L=$ROOT/logs; mkdir -p "$L"
LOG=$L/cryocare.log
trap 'echo; echo "ERROR: cryoCARE install failed. Last 30 lines of $LOG:"; tail -n 30 "$LOG" | sed "s/^/  /"; exit 1' ERR
source "$CONDA_SH"
export PIP_CACHE_DIR=$ROOT/.pip_cache_cc
echo "== $(date '+%T') conda env (log: $LOG)"
conda create -p "$ROOT/envs/cryocare" python=3.10 --override-channels -c conda-forge -y > "$LOG" 2>&1
echo "== $(date '+%T') tensorflow[and-cuda]==$TF_VER, cryoCARE==$CC_VER"
"$ROOT/envs/cryocare/bin/pip" install "tensorflow[and-cuda]==$TF_VER" "cryoCARE==$CC_VER" >> "$LOG" 2>&1
"$ROOT/envs/cryocare/bin/pip" show cryoCARE | grep -E '^(Name|Version)'
for s in cryoCARE_extract_train_data.py cryoCARE_train.py cryoCARE_predict.py; do
  [ -x "$ROOT/envs/cryocare/bin/$s" ] || { echo "ERROR: $s missing in $ROOT/envs/cryocare/bin"; exit 1; }
done
rm -rf "$PIP_CACHE_DIR"
[ -f "$ROOT/VERSIONS.txt" ] && echo "cryoCARE        $CC_VER  (tensorflow $TF_VER; added $(date '+%F') by $USER)" >> "$ROOT/VERSIONS.txt"
trap - ERR
echo "== done: $ROOT/envs/cryocare. Use it with denoise.method: cryocare (easiermode post --method cryocare)."
